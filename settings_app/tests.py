from django.core.exceptions import ValidationError
from django.test import TestCase, Client
from django.urls import reverse
from django.contrib.auth.models import User

from .models import CompanyInfo


class CompanyInfoSingletonTest(TestCase):
    """Test that only one CompanyInfo record can exist."""

    def setUp(self):
        self.user = User.objects.create_user(username='testuser', password='testpass123', is_staff=True)

    def test_first_company_info_saves_successfully(self):
        """Creating the first CompanyInfo should succeed."""
        company = CompanyInfo(name='Test Co', address='123 St', phone='123456')
        company.save()
        self.assertEqual(CompanyInfo.objects.count(), 1)

    def test_second_company_info_raises_validation_error(self):
        """Creating a second CompanyInfo should raise ValidationError."""
        CompanyInfo.objects.create(name='First', address='A', phone='1')
        second = CompanyInfo(name='Second', address='B', phone='2')
        with self.assertRaises(ValidationError):
            second.save()
        self.assertEqual(CompanyInfo.objects.count(), 1)


class CompanyInfoViewTest(TestCase):
    """Test company info view access and redirect."""

    def setUp(self):
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.staff_user = User.objects.create_user(
            username='staff', password='testpass123', is_staff=True
        )
        self.client = Client()

    def test_company_info_requires_login(self):
        """Unauthenticated users are redirected to login."""
        url = reverse('settings_app:company-info')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)

    def test_company_info_requires_permission(self):
        """Users without change_companyinfo permission get 403."""
        self.client.login(username='testuser', password='testpass123')
        url = reverse('settings_app:company-info')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 403)

    def test_staff_with_permission_can_access(self):
        """Staff with change_companyinfo can access the form."""
        from django.contrib.auth.models import Permission
        from django.contrib.contenttypes.models import ContentType

        ct = ContentType.objects.get_for_model(CompanyInfo)
        perm = Permission.objects.get(codename='change_companyinfo', content_type=ct)
        self.staff_user.user_permissions.add(perm)
        self.client.login(username='staff', password='testpass123')

        url = reverse('settings_app:company-info')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
