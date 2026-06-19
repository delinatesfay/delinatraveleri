
from django.contrib import admin
from .models import *

@admin.register(BankAccount)
class BankAccountAdmin(admin.ModelAdmin):
    list_display = ['name', 'account_number', 'is_active', 'created_at', 'updated_at']
    list_filter = ['is_active', 'created_at']
    search_fields = ['name', 'account_number']

@admin.register(BankBalance)
class BankBalanceAdmin(admin.ModelAdmin):
    list_display = ['bank', 'currency', 'balance', 'created_at']
    list_filter = ['currency', 'bank']
    search_fields = ['bank__name']

@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ['item_number', 'agency', 'amount', 'bank_balance', 'status', 'created_at', 'created_by']
    list_filter = ['status', 'payment_method', 'created_at']
    search_fields = ['agency__name', 'description', 'invoice_number']
    readonly_fields = ['created_at', 'updated_at']

@admin.register(PettyCashLimit)
class PettyCashLimitAdmin(admin.ModelAdmin):
    list_display = ['year', 'month', 'currency', 'amount', 'updated_at']
    list_filter = ['year', 'month', 'currency']
    ordering = ['-year', '-month']


@admin.register(ExpenseType)
class ExpenseTypeAdmin(admin.ModelAdmin):
    list_display = ['name', 'created_at', 'created_by']
    search_fields = ['name']
    readonly_fields = ['created_at']

@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ['name', 'expense_type', 'paid_amount', 'payment_method', 'is_void', 'created_at']
    list_filter = ['is_void', 'payment_method', 'expense_type', 'created_at']
    search_fields = ['name', 'description']
    readonly_fields = ['created_at']

@admin.register(Deposit)
class DepositAdmin(admin.ModelAdmin):
    list_display = ['bank_balance', 'deposit_method', 'amount', 'is_void', 'created_at']
    list_filter = ['is_void', 'deposit_method', 'created_at']
    search_fields = ['purpose']
    readonly_fields = ['created_at']

@admin.register(TransactionHistory)
class TransactionHistoryAdmin(admin.ModelAdmin):
    list_display = ['payment', 'status', 'changed_at']
    list_filter = ['status', 'changed_at']
    readonly_fields = ['changed_at']

@admin.register(CashTransfer)
class CashTransferAdmin(admin.ModelAdmin):
    list_display = ['from_account', 'to_account', 'amount', 'transfer_method', 'is_void', 'created_at']
    list_filter = ['is_void', 'transfer_method', 'created_at']
    search_fields = ['purpose']
    readonly_fields = ['created_at']

@admin.register(LoanTransaction)
class LoanTransactionAdmin(admin.ModelAdmin):
    list_display = ['name', 'transaction_type', 'amount', 'currency', 'bank_balance', 'is_void', 'created_at']
    list_filter = ['is_void', 'transaction_type', 'currency', 'created_at']
    search_fields = ['name', 'description', 'invoice_number']
    readonly_fields = ['created_at', 'updated_at']


@admin.register(CurrencyExchange)
class CurrencyExchangeAdmin(admin.ModelAdmin):
    list_display = [
        'name', 'from_currency', 'to_currency', 'amount', 'rate',
        'exchanged_amount', 'is_void', 'created_at', 'created_by',
    ]
    list_filter = ['is_void', 'from_currency', 'to_currency', 'created_at']
    search_fields = ['name', 'description']
    readonly_fields = ['created_at', 'updated_at']
    fieldsets = (
        ('Exchange', {
            'fields': ('name', 'description', 'rate', 'amount', 'exchanged_amount'),
        }),
        ('Currencies & Accounts', {
            'fields': (
                'from_currency', 'to_currency',
                'from_bank_balance', 'to_bank_balance',
            ),
        }),
        ('Status', {
            'fields': ('is_void',),
        }),
        ('Audit', {
            'fields': ('created_by', 'created_at', 'updated_at'),
            'classes': ('collapse',),
        }),
    )