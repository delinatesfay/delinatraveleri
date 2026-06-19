from django.db import models
from django.core.exceptions import ValidationError

class CompanyInfo(models.Model):
    name = models.CharField(max_length=100, verbose_name="Company Name")
    address = models.CharField(max_length=200)
    phone = models.CharField(max_length=20)
    email = models.EmailField(blank=True, null=True)
    website = models.URLField(blank=True, null=True)
    logo = models.ImageField(upload_to='company/', blank=True, null=True)
    tin_number = models.CharField(max_length=50, blank=True, null=True, verbose_name="TIN Number")
    registration_number = models.CharField(max_length=50, blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        if not self.pk and CompanyInfo.objects.exists():
            raise ValidationError('Only one company info record can exist.')
        return super().save(*args, **kwargs)

    class Meta:
        verbose_name = "Company Information"
        verbose_name_plural = "Company Information"

    def __str__(self):
        return self.name