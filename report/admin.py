from django.contrib import admin

from .models import Report

# CashJournalModel is a report helper class, not a Django model.


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = ['name']
    search_fields = ['name']