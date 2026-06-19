from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase, Client
from django.urls import reverse

from .models import (
    Agency,
    Agent,
    Currency,
    CustomerInfo,
    ItemId,
    ItemTransaction,
    Order,
    OrderTransaction,
    OtherServise,
    Rate,
    TicketSale,
    Visa,
    get_active_rate,
    get_sales_currency,
)
from .views import (
    _get_order_items,
    _ensure_item_transactions_for_order,
    _delete_order_item_and_update_financials,
    _get_service_summary_for_item,
)


def create_test_user(username='testuser', **kwargs):
    return User.objects.create_user(username=username, password='testpass123', **kwargs)


def create_currency(user, name='Nakfa', is_sales=True):
    return Currency.objects.create(
        name=name,
        symbol='N',
        is_active=True,
        is_sales_currency=is_sales,
        created_by=user,
    )


def create_rate(currency):
    return Rate.objects.create(currency=currency, rate=Decimal('15.00'), is_active=True)


def create_agent(name='Test Agent'):
    return Agent.objects.create(name=name)


def create_agency(name='Test Agency', system_balance='0'):
    return Agency.objects.create(name=name, system_balance=system_balance)


def create_customer(name='Test Customer', passport='P001'):
    return CustomerInfo.objects.create(name=name, passport_number=passport)


class GetOrderItemsTest(TestCase):
    """Test _get_order_items helper."""

    def setUp(self):
        self.user = create_test_user()
        self.currency = create_currency(self.user)
        self.rate = create_rate(self.currency)
        self.agent = create_agent()
        self.agency = create_agency()
        self.customer = create_customer()

    def test_empty_order_returns_empty_lists(self):
        order = Order.objects.create(
            agent=self.agent,
            rate=self.rate,
            amount=Decimal('0'),
            remaining_amount=Decimal('0'),
            created_by=self.user,
        )
        tickets, visas, others, count = _get_order_items(order)
        self.assertEqual(tickets, [])
        self.assertEqual(visas, [])
        self.assertEqual(others, [])
        self.assertEqual(count, 0)

    def test_order_with_ticket_visa_other_returns_all(self):
        order = Order.objects.create(
            agent=self.agent,
            rate=self.rate,
            amount=Decimal('300'),
            remaining_amount=Decimal('0'),
            created_by=self.user,
        )
        item_t = ItemId.objects.create(item_type='TICKET', order=order)
        item_v = ItemId.objects.create(item_type='VISA', order=order)
        item_o = ItemId.objects.create(item_type='OTHER', order=order)

        TicketSale.objects.create(
            customer=self.customer,
            item_id=item_t,
            agency=self.agency,
            sector='ASM-JIM',
            travel_date=date.today(),
            return_date=date.today(),
            ticket_type='ISSUE',
            payment=Decimal('100'),
        )
        Visa.objects.create(
            customer=self.customer,
            item_id=item_v,
            agency=self.agency,
            country='Kenya',
            visa_type='Tourist',
            payment=Decimal('100'),
        )
        OtherServise.objects.create(
            customer=self.customer,
            item_id=item_o,
            agency=self.agency,
            service='Hotel',
            payment=Decimal('100'),
        )

        tickets, visas, others, count = _get_order_items(order)
        self.assertEqual(len(tickets), 1)
        self.assertEqual(len(visas), 1)
        self.assertEqual(len(others), 1)
        self.assertEqual(count, 3)


class EnsureItemTransactionsTest(TestCase):
    """Test _ensure_item_transactions_for_order."""

    def setUp(self):
        self.user = create_test_user()
        self.currency = create_currency(self.user)
        self.rate = create_rate(self.currency)
        self.agent = create_agent()
        self.agency = create_agency()
        self.customer = create_customer()

    def test_creates_item_transactions_for_ticket_visa_other(self):
        order = Order.objects.create(
            agent=self.agent,
            rate=self.rate,
            amount=Decimal('300'),
            remaining_amount=Decimal('0'),
            created_by=self.user,
        )
        item_t = ItemId.objects.create(item_type='TICKET', order=order)
        item_v = ItemId.objects.create(item_type='VISA', order=order)
        item_o = ItemId.objects.create(item_type='OTHER', order=order)

        TicketSale.objects.create(
            customer=self.customer,
            item_id=item_t,
            agency=self.agency,
            sector='ASM-JIM',
            travel_date=date.today(),
            return_date=date.today(),
            ticket_type='ISSUE',
            payment=Decimal('100'),
        )
        Visa.objects.create(
            customer=self.customer,
            item_id=item_v,
            agency=self.agency,
            country='Kenya',
            visa_type='Tourist',
            payment=Decimal('50'),
        )
        OtherServise.objects.create(
            customer=self.customer,
            item_id=item_o,
            agency=self.agency,
            service='Hotel',
            payment=Decimal('25'),
        )

        self.assertEqual(ItemTransaction.objects.count(), 0)
        _ensure_item_transactions_for_order(order, self.rate)
        self.assertEqual(ItemTransaction.objects.count(), 3)

        amounts = list(ItemTransaction.objects.values_list('amount', flat=True))
        self.assertIn(Decimal('100'), amounts)
        self.assertIn(Decimal('50'), amounts)
        self.assertIn(Decimal('25'), amounts)

    def test_does_not_duplicate_existing_item_transactions(self):
        order = Order.objects.create(
            agent=self.agent,
            rate=self.rate,
            amount=Decimal('100'),
            remaining_amount=Decimal('0'),
            created_by=self.user,
        )
        item_t = ItemId.objects.create(item_type='TICKET', order=order)
        TicketSale.objects.create(
            customer=self.customer,
            item_id=item_t,
            agency=self.agency,
            sector='ASM-JIM',
            travel_date=date.today(),
            return_date=date.today(),
            ticket_type='ISSUE',
            payment=Decimal('100'),
        )
        ItemTransaction.objects.create(item_id=item_t, rate=self.rate, amount=Decimal('100'))

        _ensure_item_transactions_for_order(order, self.rate)
        self.assertEqual(ItemTransaction.objects.count(), 1)


class GetServiceSummaryForItemTest(TestCase):
    """Test _get_service_summary_for_item."""

    def setUp(self):
        self.user = create_test_user()
        self.currency = create_currency(self.user)
        self.rate = create_rate(self.currency)
        self.agent = create_agent()
        self.agency = create_agency()
        self.customer = create_customer(name='John Doe')

    def test_ticket_returns_correct_summary(self):
        order = Order.objects.create(
            agent=self.agent,
            rate=self.rate,
            amount=Decimal('100'),
            remaining_amount=Decimal('0'),
            created_by=self.user,
        )
        item = ItemId.objects.create(item_type='TICKET', order=order)
        TicketSale.objects.create(
            customer=self.customer,
            item_id=item,
            agency=self.agency,
            sector='ASM-JIM',
            travel_date=date(2025, 3, 15),
            return_date=date(2025, 3, 20),
            ticket_type='ISSUE',
            payment=Decimal('150'),
        )
        data = _get_service_summary_for_item(item)
        self.assertEqual(data['customer_name'], 'John Doe')
        self.assertEqual(data['amount'], Decimal('150'))
        self.assertIn('ASM-JIM', data['details'])
        self.assertIn('2025-03-15', data['details'])

    def test_visa_returns_correct_summary(self):
        order = Order.objects.create(
            agent=self.agent,
            rate=self.rate,
            amount=Decimal('100'),
            remaining_amount=Decimal('0'),
            created_by=self.user,
        )
        item = ItemId.objects.create(item_type='VISA', order=order)
        Visa.objects.create(
            customer=self.customer,
            item_id=item,
            agency=self.agency,
            country='Kenya',
            visa_type='Tourist',
            payment=Decimal('80'),
        )
        data = _get_service_summary_for_item(item)
        self.assertEqual(data['customer_name'], 'John Doe')
        self.assertEqual(data['amount'], Decimal('80'))
        self.assertIn('Kenya', data['details'])
        self.assertIn('Tourist', data['details'])

    def test_other_returns_correct_summary(self):
        order = Order.objects.create(
            agent=self.agent,
            rate=self.rate,
            amount=Decimal('100'),
            remaining_amount=Decimal('0'),
            created_by=self.user,
        )
        item = ItemId.objects.create(item_type='OTHER', order=order)
        OtherServise.objects.create(
            customer=self.customer,
            item_id=item,
            agency=self.agency,
            service='Hotel Booking',
            payment=Decimal('200'),
        )
        data = _get_service_summary_for_item(item)
        self.assertEqual(data['customer_name'], 'John Doe')
        self.assertEqual(data['amount'], Decimal('200'))
        self.assertEqual(data['details'], 'Hotel Booking')


class DeleteOrderItemAndUpdateFinancialsTest(TestCase):
    """Test _delete_order_item_and_update_financials for purchase_order items (no Payment)."""

    def setUp(self):
        self.user = create_test_user()
        self.currency = create_currency(self.user)
        self.rate = create_rate(self.currency)
        self.agent = create_agent()
        self.agency = create_agency()
        self.customer = create_customer()

    def test_deletes_item_and_updates_order_amount(self):
        order = Order.objects.create(
            agent=self.agent,
            rate=self.rate,
            amount=Decimal('100'),
            remaining_amount=Decimal('0'),
            created_by=self.user,
        )
        item_id = ItemId.objects.create(item_type='OTHER', order=order)
        other = OtherServise.objects.create(
            customer=self.customer,
            item_id=item_id,
            agency=self.agency,
            payment_source='purchase_order',
            service='Hotel',
            payment=Decimal('100'),
        )

        order_id, should_void = _delete_order_item_and_update_financials(other, 0)

        self.assertEqual(order_id, order.id)
        self.assertFalse(should_void)
        order.refresh_from_db()
        self.assertEqual(order.amount, Decimal('0'))
        self.assertFalse(OtherServise.objects.filter(pk=other.pk).exists())
        self.assertFalse(ItemId.objects.filter(pk=item_id.pk).exists())

    def test_empty_flag_one_returns_should_void_true(self):
        order = Order.objects.create(
            agent=self.agent,
            rate=self.rate,
            amount=Decimal('100'),
            remaining_amount=Decimal('0'),
            created_by=self.user,
        )
        item_id = ItemId.objects.create(item_type='OTHER', order=order)
        other = OtherServise.objects.create(
            customer=self.customer,
            item_id=item_id,
            agency=self.agency,
            payment_source='purchase_order',
            service='Hotel',
            payment=Decimal('100'),
        )

        _, should_void = _delete_order_item_and_update_financials(other, 1)
        self.assertTrue(should_void)


class GetSalesCurrencyTest(TestCase):
    """Test get_sales_currency and get_active_rate."""

    def setUp(self):
        self.user = create_test_user()

    def test_get_sales_currency_returns_marked_currency(self):
        c1 = create_currency(self.user, name='Nakfa', is_sales=True)
        c2 = create_currency(self.user, name='Dollar', is_sales=False)
        result = get_sales_currency()
        self.assertEqual(result.id, c1.id)

    def test_get_sales_currency_falls_back_to_first_active(self):
        c1 = create_currency(self.user, name='Nakfa', is_sales=False)
        c2 = create_currency(self.user, name='Dollar', is_sales=False)
        result = get_sales_currency()
        self.assertIsNotNone(result)
        self.assertIn(result.name, ['Nakfa', 'Dollar'])

    def test_get_active_rate_returns_rate_in_sales_currency(self):
        c = create_currency(self.user)
        r = create_rate(c)
        result = get_active_rate()
        self.assertEqual(result.id, r.id)
        self.assertEqual(result.currency.id, c.id)


class OrderViewPermissionTest(TestCase):
    """Test order-related view permissions."""

    def setUp(self):
        self.user = create_test_user()
        self.currency = create_currency(self.user)
        self.rate = create_rate(self.currency)
        self.agent = create_agent()
        self.agency = create_agency()
        self.customer = create_customer()
        self.order = Order.objects.create(
            agent=self.agent,
            rate=self.rate,
            amount=Decimal('100'),
            remaining_amount=Decimal('0'),
            created_by=self.user,
        )
        self.client = Client()

    def test_order_detail_requires_login(self):
        url = reverse('order-detail', kwargs={'order_id': self.order.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)

    def test_order_detail_accessible_with_permission(self):
        from django.contrib.auth.models import Permission
        from django.contrib.contenttypes.models import ContentType

        ct = ContentType.objects.get_for_model(Order)
        perm = Permission.objects.get(codename='view_order', content_type=ct)
        self.user.user_permissions.add(perm)
        self.client.login(username='testuser', password='testpass123')
        url = reverse('order-detail', kwargs={'order_id': self.order.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
