from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase, Client
from django.urls import reverse

from frontdesk.models import Currency, Agency
from .models import (
    BankAccount,
    BankBalance,
    CashTransfer,
    Deposit,
    Expense,
    ExpenseType,
)


def create_test_user(username='testuser', **kwargs):
    return User.objects.create_user(username=username, password='testpass123', **kwargs)


def create_currency(user, name='Nakfa'):
    return Currency.objects.create(
        name=name,
        symbol='N',
        is_active=True,
        is_sales_currency=True,
        created_by=user,
    )


def create_bank_account(name='Main Bank'):
    return BankAccount.objects.create(name=name, account_number='12345')


def create_bank_balance(bank, currency, user, balance=Decimal('1000')):
    return BankBalance.objects.create(
        bank=bank,
        currency=currency,
        balance=balance,
        created_by=user,
    )


def create_expense_type(user, name='Office'):
    return ExpenseType.objects.create(name=name, created_by=user)


class CashTransferTest(TestCase):
    """Test cash transfer creation and void."""

    def setUp(self):
        self.user = create_test_user()
        self.currency = create_currency(self.user)
        self.bank1 = create_bank_account('Bank A')
        self.bank2 = create_bank_account('Bank B')
        self.bb1 = create_bank_balance(self.bank1, self.currency, self.user, Decimal('1000'))
        self.bb2 = create_bank_balance(self.bank2, self.currency, self.user, Decimal('500'))
        self.client = Client()

    def test_transfer_create_requires_permission(self):
        """Users without add_cashtransfer get 403."""
        self.client.login(username='testuser', password='testpass123')
        url = reverse('cashtransfer-create')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 403)

    def test_transfer_create_requires_login(self):
        url = reverse('cashtransfer-create')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)

    def test_transfer_create_updates_balances(self):
        from django.contrib.auth.models import Permission
        from django.contrib.contenttypes.models import ContentType

        ct = ContentType.objects.get_for_model(CashTransfer)
        for codename in ('add_cashtransfer', 'view_cashtransfer'):
            perm = Permission.objects.get(codename=codename, content_type=ct)
            self.user.user_permissions.add(perm)
        self.client.login(username='testuser', password='testpass123')

        url = reverse('cashtransfer-create')
        data = {
            'currency': self.currency.id,
            'from_account': self.bb1.id,
            'to_account': self.bb2.id,
            'transfer_method': 'CASH',
            'amount': '100',
            'purpose': 'Test transfer',
        }
        response = self.client.post(url, data, follow=True)

        self.assertEqual(response.status_code, 200)
        transfer = CashTransfer.objects.filter(amount=Decimal('100')).first()
        self.assertIsNotNone(transfer)
        self.bb1.refresh_from_db()
        self.bb2.refresh_from_db()
        self.assertEqual(self.bb1.balance, Decimal('900'))
        self.assertEqual(self.bb2.balance, Decimal('600'))


class ExpenseTest(TestCase):
    """Test expense creation and void."""

    def setUp(self):
        self.user = create_test_user()
        self.currency = create_currency(self.user)
        self.bank = create_bank_account()
        self.bank_balance = create_bank_balance(self.bank, self.currency, self.user, Decimal('1000'))
        self.expense_type = create_expense_type(self.user)
        self.client = Client()

    def test_expense_create_requires_permission(self):
        """Users without add_expense get 403."""
        self.client.login(username='testuser', password='testpass123')
        url = reverse('expense-create')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 403)

    def test_expense_create_requires_login(self):
        url = reverse('expense-create')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)

    def test_expense_create_saves_correctly(self):
        from django.contrib.auth.models import Permission
        from django.contrib.contenttypes.models import ContentType

        ct = ContentType.objects.get_for_model(Expense)
        perm = Permission.objects.get(codename='add_expense', content_type=ct)
        self.user.user_permissions.add(perm)
        self.client.login(username='testuser', password='testpass123')

        url = reverse('expense-create')
        data = {
            'name': 'Office supplies',
            'expense_type': self.expense_type.id,
            'paid_amount': '50',
            'bank_balance': self.bank_balance.id,
            'payment_method': 'CASH',
            'description': 'Test expense',
        }
        response = self.client.post(url, data, follow=True)

        self.assertEqual(response.status_code, 200)
        expense = Expense.objects.filter(name='Office supplies').first()
        self.assertIsNotNone(expense)
        self.assertEqual(expense.paid_amount, Decimal('50'))
        self.assertFalse(expense.is_void)


class DepositTest(TestCase):
    """Test deposit creation and void."""

    def setUp(self):
        self.user = create_test_user()
        self.currency = create_currency(self.user)
        self.bank = create_bank_account()
        self.bank_balance = create_bank_balance(self.bank, self.currency, self.user, Decimal('500'))
        self.client = Client()

    def test_deposit_create_requires_permission(self):
        """Users without add_deposit get 403."""
        self.client.login(username='testuser', password='testpass123')
        url = reverse('deposit-create')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 403)

    def test_deposit_create_requires_login(self):
        url = reverse('deposit-create')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)

    def test_deposit_create_updates_balance(self):
        from django.contrib.auth.models import Permission
        from django.contrib.contenttypes.models import ContentType

        ct = ContentType.objects.get_for_model(Deposit)
        perm = Permission.objects.get(codename='add_deposit', content_type=ct)
        self.user.user_permissions.add(perm)
        self.client.login(username='testuser', password='testpass123')

        url = reverse('deposit-create')
        data = {
            'bank_balance': self.bank_balance.id,
            'deposit_method': 'CASH',
            'amount': '200',
            'purpose': 'Test deposit',
        }
        response = self.client.post(url, data, follow=True)

        self.assertEqual(response.status_code, 200)
        deposit = Deposit.objects.filter(amount=Decimal('200')).first()
        self.assertIsNotNone(deposit)
        self.bank_balance.refresh_from_db()
        self.assertEqual(self.bank_balance.balance, Decimal('700'))


class BankBalanceViewTest(TestCase):
    """Test bank balance view permissions."""

    def setUp(self):
        self.user = create_test_user()
        self.currency = create_currency(self.user)
        self.bank = create_bank_account()
        self.bank_balance = create_bank_balance(self.bank, self.currency, self.user)
        self.client = Client()

    def test_bank_list_requires_login(self):
        url = reverse('bankbalance-list')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)

    def test_bank_list_accessible_with_permission(self):
        """Users with view_bankbalance can access the list."""
        from django.contrib.auth.models import Permission
        from django.contrib.contenttypes.models import ContentType

        ct = ContentType.objects.get_for_model(BankBalance)
        perm = Permission.objects.get(codename='view_bankbalance', content_type=ct)
        self.user.user_permissions.add(perm)
        self.client.login(username='testuser', password='testpass123')
        url = reverse('bankbalance-list')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
