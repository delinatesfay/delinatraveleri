from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase, Client, override_settings
from django.urls import reverse

from frontdesk.models import Currency, TicketSale
from .views import get_currencies, calculate_sales_summary


def create_test_user(username='testuser', **kwargs):
    return User.objects.create_user(username=username, password='testpass123', **kwargs)


def create_currency(user, name='Nakfa'):
    return Currency.objects.create(
        name=name,
        symbol='N',
        is_active=True,
        is_sales_currency=(name == 'Nakfa'),
        created_by=user,
    )


class GetCurrenciesTest(TestCase):
    """Test get_currencies utility."""

    def setUp(self):
        self.user = create_test_user()

    def test_returns_nkf_and_dollar_keys_when_currencies_exist(self):
        create_currency(self.user, name='Nakfa')
        create_currency(self.user, name='Dollar')
        result = get_currencies()
        self.assertIsNotNone(result)
        self.assertIn('nkf', result)
        self.assertIn('dollar', result)
        self.assertEqual(result['nkf'].name, 'Nakfa')
        self.assertEqual(result['dollar'].name, 'Dollar')

    @override_settings(REPORT_BASE_CURRENCIES=['Euro', 'Pound'])
    def test_uses_custom_currencies_from_settings(self):
        create_currency(self.user, name='Euro')
        create_currency(self.user, name='Pound')
        result = get_currencies()
        self.assertIsNotNone(result)
        self.assertEqual(result['nkf'].name, 'Euro')
        self.assertEqual(result['dollar'].name, 'Pound')

    def test_returns_none_when_currencies_missing(self):
        result = get_currencies()
        self.assertIsNone(result)


class CalculateSalesSummaryTest(TestCase):
    """Test calculate_sales_summary utility."""

    def test_empty_queryset_returns_zeros(self):
        from frontdesk.models import TicketSale

        result = calculate_sales_summary(TicketSale.objects.none())
        self.assertEqual(result, [Decimal('0'), Decimal('0'), Decimal('0')])


class SalesReportViewTest(TestCase):
    """Test sales report view access."""

    def setUp(self):
        self.user = create_test_user()
        self.client = Client()

    def test_sales_requires_login(self):
        url = reverse('sales')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)

    def test_sales_requires_permission(self):
        """Users without report.view_sales get 403."""
        self.client.login(username='testuser', password='testpass123')
        url = reverse('sales')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 403)

    def test_sales_accessible_with_permission(self):
        from django.contrib.auth.models import Permission
        from django.contrib.contenttypes.models import ContentType
        from report.models import Report

        ct = ContentType.objects.get_for_model(Report)
        perm = Permission.objects.get(codename='view_sales', content_type=ct)
        self.user.user_permissions.add(perm)
        self.client.login(username='testuser', password='testpass123')
        url = reverse('sales')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
