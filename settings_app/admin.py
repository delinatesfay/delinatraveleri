from django.contrib import admin

from .models import CompanyInfo


@admin.register(CompanyInfo)
class CompanyInfoAdmin(admin.ModelAdmin):
    list_display = ['name', 'address', 'phone', 'updated_at']
    search_fields = ['name', 'address', 'phone', 'email']
