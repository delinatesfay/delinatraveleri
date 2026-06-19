from django.contrib import admin
from .models import *

@admin.register(JobOrder)
class JobOrderAdmin(admin.ModelAdmin):
    list_display = ['invoice_number', 'payer_name', 'amount', 'status', 'is_void', 'created_at', 'created_by']
    list_filter = ['status', 'is_void', 'created_at', 'currency']
    search_fields = ['invoice_number', 'payer_name', 'description']
    readonly_fields = ['invoice_number', 'created_at']
    fieldsets = (
        ('Basic Information', {
            'fields': ('invoice_number', 'payer_name', 'description')
        }),
        ('Financial Details', {
            'fields': ('amount', 'currency', 'bank_balance', 'payment_method', 'cheque_number')
        }),
        ('Status', {
            'fields': ('status', 'is_void')
        }),
        ('Audit', {
            'fields': ('created_by', 'created_at'),
            'classes': ('collapse',)
        }),
    )

@admin.register(PaymentVoucher)
class PaymentVoucherAdmin(admin.ModelAdmin):
    list_display = ['voucher_number', 'payee_name', 'amount', 'status', 'is_void', 'created_at', 'created_by']
    list_filter = ['status', 'is_void', 'created_at', 'currency']
    search_fields = ['voucher_number', 'payee_name', 'description']
    readonly_fields = ['voucher_number', 'created_at']
    fieldsets = (
        ('Basic Information', {
            'fields': ('voucher_number', 'payee_name', 'description')
        }),
        ('Financial Details', {
            'fields': ('amount', 'currency', 'bank_balance', 'payment_method', 'cheque_number')
        }),
        ('Authorization', {
            'fields': ('authorized_by',)
        }),
        ('Status', {
            'fields': ('status', 'is_void')
        }),
        ('Audit', {
            'fields': ('created_by', 'created_at'),
            'classes': ('collapse',)
        }),
    )

@admin.register(InvoiceAttachment)
class InvoiceAttachmentAdmin(admin.ModelAdmin):
    list_display = ['file', 'job_order', 'payment_voucher', 'uploaded_at', 'uploaded_by']
    list_filter = ['uploaded_at']
    search_fields = ['file', 'job_order__invoice_number', 'payment_voucher__voucher_number']
    readonly_fields = ['uploaded_at']