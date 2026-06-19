from django.contrib import admin
from import_export.admin import ImportExportModelAdmin

from .models import (
    CustomerInfo, CustomerMiles, Order, Agency, AgencyDepositTransaction, Agent,
    TicketSale, Visa, OtherServise, Currency, Rate,
    OrderTransaction, ItemTransaction, ItemId,
)
from .resources import (
    CustomerInfoResource, AgentResource, AgencyResource, OrderImportResource,
)


class CustomerMilesInline(admin.TabularInline):
    model = CustomerMiles
    extra = 1
    fields = ['program', 'number']


@admin.register(CustomerInfo)
class CustomerInfoAdmin(ImportExportModelAdmin):
    resource_classes = [CustomerInfoResource]
    list_display = ['name', 'passport_number', 'phone_number']
    search_fields = ['name', 'passport_number']
    inlines = [CustomerMilesInline]


@admin.register(Order)
class OrderAdmin(ImportExportModelAdmin):
    resource_classes = [OrderImportResource]
    list_display = ['agent', 'amount', 'status', 'created_at', 'created_by']
    list_filter = ['status', 'created_at', 'agent']
    search_fields = ['agent__name']
    readonly_fields = ['created_at', 'amount']


@admin.register(Agency)
class AgencyAdmin(ImportExportModelAdmin):
    resource_classes = [AgencyResource]
    list_display = ['name', 'phone_number', 'deposit_balance', 'created_at']
    search_fields = ['name']
    readonly_fields = ['created_at']


@admin.register(AgencyDepositTransaction)
class AgencyDepositTransactionAdmin(admin.ModelAdmin):
    list_display = [
        'agency', 'amount', 'transaction_type', 'bank_balance',
        'description', 'reference_item', 'is_void', 'created_at', 'created_by',
    ]
    list_filter = ['transaction_type', 'is_void', 'agency', 'created_at']
    search_fields = ['agency__name', 'description']
    readonly_fields = ['created_at']


@admin.register(CustomerMiles)
class CustomerMilesAdmin(admin.ModelAdmin):
    list_display = ['customer', 'program', 'number']
    list_filter = ['program']
    search_fields = ['customer__name', 'customer__passport_number', 'program', 'number']


@admin.register(Agent)
class AgentAdmin(ImportExportModelAdmin):
    resource_classes = [AgentResource]
    list_display = ['name', 'phone_number', 'created_at']
    search_fields = ['name']
    readonly_fields = ['created_at']


@admin.register(TicketSale)
class TicketSaleAdmin(admin.ModelAdmin):
    list_display = ['customer', 'sector', 'agency', 'travel_date', 'payment', 'is_paid']
    list_filter = ['is_paid', 'is_void', 'travel_date', 'agency']
    search_fields = ['customer__name', 'sector', 'ticket_number']
    readonly_fields = ['created_at']


@admin.register(Visa)
class VisaAdmin(admin.ModelAdmin):
    list_display = ['customer', 'country', 'visa_type', 'payment', 'is_paid']
    list_filter = ['is_paid', 'is_void', 'country', 'agency']
    search_fields = ['customer__name', 'country']
    readonly_fields = ['created_at']


@admin.register(OtherServise)
class OtherServiseAdmin(admin.ModelAdmin):
    list_display = ['customer', 'service', 'payment', 'is_paid']
    list_filter = ['is_paid', 'is_void', 'agency']
    search_fields = ['customer__name', 'service']
    readonly_fields = ['created_at']


@admin.register(Currency)
class CurrencyAdmin(admin.ModelAdmin):
    list_display = ['name', 'symbol', 'is_active', 'is_sales_currency', 'created_at']
    list_filter = ['is_active', 'is_sales_currency', 'created_at']
    search_fields = ['name', 'symbol']


@admin.register(Rate)
class RateAdmin(admin.ModelAdmin):
    list_display = ['rate', 'currency', 'is_active', 'created_at', 'updated_at']
    list_filter = ['is_active', 'currency', 'created_at']
    search_fields = ['rate', 'currency__name']
    readonly_fields = ['created_at', 'updated_at']
    actions = ['activate_rates', 'deactivate_rates']

    def activate_rates(self, request, queryset):
        updated = queryset.update(is_active=True)
        self.message_user(request, f'{updated} rates were successfully activated.')
    activate_rates.short_description = "Activate selected rates"

    def deactivate_rates(self, request, queryset):
        updated = queryset.update(is_active=False)
        self.message_user(request, f'{updated} rates were successfully deactivated.')
    deactivate_rates.short_description = "Deactivate selected rates"


@admin.register(OrderTransaction)
class OrderTransactionAdmin(admin.ModelAdmin):
    list_display = ['order', 'currency', 'amount', 'paymentType', 'created_at', 'created_by']
    list_filter = ['paymentType', 'created_at', 'currency']
    search_fields = ['order__agent__name']
    readonly_fields = ['created_at']


@admin.register(ItemTransaction)
class ItemTransactionAdmin(admin.ModelAdmin):
    list_display = ['item_id', 'rate', 'amount', 'is_void', 'created_at']
    list_filter = ['is_void', 'created_at']
    readonly_fields = ['created_at']


@admin.register(ItemId)
class ItemIdAdmin(admin.ModelAdmin):
    list_display = ['item_type', 'order']
    list_filter = ['item_type']
