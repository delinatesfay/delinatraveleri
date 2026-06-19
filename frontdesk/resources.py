import logging
from decimal import Decimal, InvalidOperation

import tablib
from import_export import resources, fields
from import_export.widgets import ForeignKeyWidget

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError

from .models import (
    CustomerInfo, Agent, Agency, Order, Rate, Currency,
    ItemId, TicketSale, Visa, OtherServise,
    AgencyDepositTransaction, get_active_rate,
)

logger = logging.getLogger(__name__)


class CustomerInfoResource(resources.ModelResource):
    """Import/Export resource for customers. Uses passport_number as the natural key for dedup on import."""

    class Meta:
        model = CustomerInfo
        fields = ('id', 'passport_number', 'name', 'phone_number')
        export_order = ('id', 'passport_number', 'name', 'phone_number')
        import_id_fields = ('passport_number',)
        skip_unchanged = True
        report_skipped = False


class AgentResource(resources.ModelResource):
    """Import/Export for agents. Uses name as the natural key."""

    class Meta:
        model = Agent
        fields = ('id', 'name', 'phone_number', 'created_at')
        export_order = ('id', 'name', 'phone_number', 'created_at')
        import_id_fields = ('name',)
        skip_unchanged = True
        report_skipped = False


class AgencyResource(resources.ModelResource):
    """Import/Export for agencies. Uses name as the natural key."""

    class Meta:
        model = Agency
        fields = ('id', 'name', 'phone_number', 'deposit_balance', 'created_at')
        export_order = ('id', 'name', 'phone_number', 'deposit_balance', 'created_at')
        import_id_fields = ('name',)
        skip_unchanged = True
        report_skipped = False


class OrderImportResource(resources.ModelResource):
    """
    Flat-file import/export for orders with all service types: Ticket, Visa, Other.

    Each row creates one Order with one service item (Ticket / Visa / Other).
    Customers: create new when not found; if customer exists, update name/phone from import.
    Agents and Agencies are resolved by name.
    The active rate is assigned automatically.

    Spreadsheet columns
    -------------------
    order_id        : Order ID (export only, for traceability)
    service_type    : TICKET | VISA | OTHER               (required)
    agent           : Agent name                           (required)
    agency          : Agency name                          (required)
    passport_number : Customer passport                    (required)
    customer_name   : Customer full name                   (required)
    customer_phone  : Customer phone                       (optional)
    value           : Service cost (decimal)               (required)
    payment         : Payment / selling price (decimal)    (required)
    payment_source  : purchase_order | deposit             (default: purchase_order)
    remarks         : Free text                            (optional)

    Ticket-only : sector, travel_date, return_date, PNR, ticket_type, ticket_number
    Visa-only   : country, visa_type
    Other-only  : service
    """

    # --- Order model field ---------------------------------------------------
    agent = fields.Field(
        column_name='agent', attribute='agent',
        widget=ForeignKeyWidget(Agent, field='name'),
    )

    # --- Extra spreadsheet columns (attribute=None → not set on Order) -------
    service_type_col = fields.Field(column_name='service_type', attribute=None)
    passport_number_col = fields.Field(column_name='passport_number', attribute=None)
    customer_name_col = fields.Field(column_name='customer_name', attribute=None)
    customer_phone_col = fields.Field(column_name='customer_phone', attribute=None)
    agency_col = fields.Field(column_name='agency', attribute=None)
    value_col = fields.Field(column_name='value', attribute=None)
    payment_col = fields.Field(column_name='payment', attribute=None)
    payment_source_col = fields.Field(column_name='payment_source', attribute=None)
    remarks_col = fields.Field(column_name='remarks', attribute=None)
    # Ticket
    sector_col = fields.Field(column_name='sector', attribute=None)
    travel_date_col = fields.Field(column_name='travel_date', attribute=None)
    return_date_col = fields.Field(column_name='return_date', attribute=None)
    pnr_col = fields.Field(column_name='PNR', attribute=None)
    ticket_type_col = fields.Field(column_name='ticket_type', attribute=None)
    ticket_number_col = fields.Field(column_name='ticket_number', attribute=None)
    # Visa
    country_col = fields.Field(column_name='country', attribute=None)
    visa_type_col = fields.Field(column_name='visa_type', attribute=None)
    # Other
    service_col = fields.Field(column_name='service', attribute=None)

    class Meta:
        model = Order
        fields = (
            'agent',
            'service_type_col', 'passport_number_col', 'customer_name_col',
            'customer_phone_col', 'agency_col', 'value_col', 'payment_col',
            'payment_source_col', 'remarks_col',
            'sector_col', 'travel_date_col', 'return_date_col',
            'pnr_col', 'ticket_type_col', 'ticket_number_col',
            'country_col', 'visa_type_col', 'service_col',
        )
        skip_unchanged = False
        use_bulk = False

    def get_import_id_fields(self):
        return []

    # -- helpers --------------------------------------------------------------

    def _val(self, row, key, default=''):
        """Get a stripped string value from the row."""
        v = row.get(key)
        if v is None:
            return default
        return str(v).strip()

    def _decimal(self, row, key):
        raw = self._val(row, key, '0')
        try:
            return Decimal(raw)
        except InvalidOperation:
            raise ValidationError(f"'{key}' must be a number (got '{raw}').")

    # -- export (flat: one row per service item) ------------------------------

    EXPORT_HEADERS = [
        'order_id', 'service_type', 'agent', 'agency', 'passport_number',
        'customer_name', 'customer_phone', 'value', 'payment', 'payment_source',
        'remarks', 'sector', 'travel_date', 'return_date', 'PNR', 'ticket_type',
        'ticket_number', 'country', 'visa_type', 'service',
    ]

    def _export_service_row(self, order, item_id, service):
        """Build a flat export row from an order + its service item (Ticket, Visa, or Other)."""
        agent_name = order.agent.name if order.agent else ''
        base = {
            'order_id': str(order.id),
            'service_type': item_id.item_type,
            'agent': agent_name,
            'agency': str(service.agency.name) if service.agency else '',
            'passport_number': service.customer.passport_number if service.customer else '',
            'customer_name': service.customer.name if service.customer else '',
            'customer_phone': service.customer.phone_number or '',
            'value': str(service.value),
            'payment': str(service.payment),
            'payment_source': getattr(service, 'payment_source', 'purchase_order') or 'purchase_order',
            'remarks': getattr(service, 'remarks', '') or '',
            'sector': '', 'travel_date': '', 'return_date': '',
            'PNR': '', 'ticket_type': '', 'ticket_number': '',
            'country': '', 'visa_type': '', 'service': '',
        }
        if item_id.item_type == 'TICKET':
            base['sector'] = service.sector
            base['travel_date'] = str(service.travel_date) if service.travel_date else ''
            base['return_date'] = str(service.return_date) if service.return_date else ''
            base['PNR'] = service.PNR or ''
            base['ticket_type'] = service.ticket_type
            base['ticket_number'] = service.ticket_number or ''
        elif item_id.item_type == 'VISA':
            base['country'] = service.country
            base['visa_type'] = service.visa_type
        elif item_id.item_type == 'OTHER':
            base['service'] = service.service
        return [base[h] for h in self.EXPORT_HEADERS]

    def export(self, queryset=None, **kwargs):
        self.before_export(queryset, **kwargs)

        if queryset is None:
            queryset = self.get_queryset()
        queryset = self.filter_export(queryset, **kwargs)

        dataset = tablib.Dataset(headers=self.EXPORT_HEADERS)

        orders = queryset.select_related('agent').prefetch_related(
            'itemid_set__ticketsale_set__customer',
            'itemid_set__ticketsale_set__agency',
            'itemid_set__visa_set__customer',
            'itemid_set__visa_set__agency',
            'itemid_set__otherservise_set__customer',
            'itemid_set__otherservise_set__agency',
        )

        for order in orders:
            for item_id in order.itemid_set.all():
                service = None
                if item_id.item_type == 'TICKET':
                    service = item_id.ticketsale_set.first()
                elif item_id.item_type == 'VISA':
                    service = item_id.visa_set.first()
                elif item_id.item_type == 'OTHER':
                    service = item_id.otherservise_set.first()
                if service:
                    dataset.append(self._export_service_row(order, item_id, service))

        self.after_export(queryset, dataset, **kwargs)
        return dataset

    # -- import hooks ---------------------------------------------------------

    def get_instance(self, instance_loader, row):
        return None

    def before_import(self, dataset, **kwargs):
        self._current_user = kwargs.get('user')
        self._rate = get_active_rate()
        if not self._rate:
            raise ValidationError(
                "No active rate found. Please create and activate a rate before importing orders."
            )

    def init_instance(self, row=None):
        instance = Order()
        instance.rate = self._rate
        instance.created_by = self._current_user
        instance.amount = Decimal('0')
        instance.remaining_amount = Decimal('0')
        return instance

    def before_import_row(self, row, **kwargs):
        service_type = self._val(row, 'service_type').upper()
        if service_type not in ('TICKET', 'VISA', 'OTHER'):
            raise ValidationError(
                f"service_type must be TICKET, VISA, or OTHER (got '{service_type}')."
            )

        if not self._val(row, 'passport_number'):
            raise ValidationError("passport_number is required.")

        customer_name = self._val(row, 'customer_name')
        if not customer_name:
            raise ValidationError("customer_name is required for import.")

        agent_name = self._val(row, 'agent')
        if not agent_name:
            raise ValidationError("agent is required.")
        if not Agent.objects.filter(name=agent_name).exists():
            raise ValidationError(f"Agent '{agent_name}' not found.")

        agency_name = self._val(row, 'agency')
        if not agency_name:
            raise ValidationError("agency is required.")
        if not Agency.objects.filter(name=agency_name).exists():
            raise ValidationError(f"Agency '{agency_name}' not found.")

        if service_type == 'TICKET':
            for fld in ('sector', 'travel_date', 'return_date', 'ticket_type'):
                if not self._val(row, fld):
                    raise ValidationError(f"'{fld}' is required for TICKET rows.")
        elif service_type == 'VISA':
            for fld in ('country', 'visa_type'):
                if not self._val(row, fld):
                    raise ValidationError(f"'{fld}' is required for VISA rows.")
        elif service_type == 'OTHER':
            if not self._val(row, 'service'):
                raise ValidationError("'service' is required for OTHER rows.")

    def after_save_instance(self, instance, row, **kwargs):
        service_type = self._val(row, 'service_type').upper()

        # --- Customer: create new or update existing -------------------------
        passport_number = self._val(row, 'passport_number')
        customer_name = self._val(row, 'customer_name') or passport_number
        customer_phone = self._val(row, 'customer_phone') or None

        customer, created = CustomerInfo.objects.get_or_create(
            passport_number=passport_number,
            defaults={'name': customer_name, 'phone_number': customer_phone},
        )
        if not created:
            # Customer exists: update name and phone from import data
            customer.name = customer_name
            customer.phone_number = customer_phone
            customer.save(update_fields=['name', 'phone_number'])

        # --- Agency ----------------------------------------------------------
        agency = Agency.objects.get(name=self._val(row, 'agency'))

        value = self._decimal(row, 'value')
        payment_amount = self._decimal(row, 'payment')
        payment_source = self._val(row, 'payment_source') or 'purchase_order'
        remarks = self._val(row, 'remarks')

        # --- ItemId ----------------------------------------------------------
        item_id = ItemId.objects.create(order=instance, item_type=service_type)

        # --- Service item ----------------------------------------------------
        if service_type == 'TICKET':
            item = TicketSale.objects.create(
                customer=customer,
                item_id=item_id,
                sector=self._val(row, 'sector'),
                agency=agency,
                payment_source=payment_source,
                travel_date=self._val(row, 'travel_date'),
                return_date=self._val(row, 'return_date'),
                PNR=self._val(row, 'PNR') or None,
                ticket_type=self._val(row, 'ticket_type'),
                ticket_number=self._val(row, 'ticket_number') or None,
                remarks=remarks,
                value=value,
                payment=payment_amount,
            )
        elif service_type == 'VISA':
            item = Visa.objects.create(
                customer=customer,
                item_id=item_id,
                agency=agency,
                payment_source=payment_source,
                country=self._val(row, 'country'),
                visa_type=self._val(row, 'visa_type'),
                remarks=remarks,
                value=value,
                payment=payment_amount,
            )
        elif service_type == 'OTHER':
            item = OtherServise.objects.create(
                customer=customer,
                item_id=item_id,
                agency=agency,
                payment_source=payment_source,
                service=self._val(row, 'service'),
                remarks=remarks,
                value=value,
                payment=payment_amount,
            )

        # --- Deposit payment flow (mirrors CreateOrderView) ------------------
        if payment_source == 'deposit':
            cost = Decimal(str(item.value))
            agency.deposit_balance -= cost
            agency.save(update_fields=['deposit_balance', 'updated_at'])

            AgencyDepositTransaction.objects.create(
                agency=agency,
                amount=-cost,
                transaction_type='debit',
                description=f"Import - {item.__class__.__name__}",
                reference_item=item_id,
                created_by=self._current_user,
            )

            item.is_paid = True
            item.save(update_fields=['is_paid'])

            from backdesk.models import Payment
            Payment.objects.create(
                item_number=item_id,
                agency=agency,
                payment_method='TRANSFER',
                bank_balance=None,
                amount=cost,
                description=f"Import - From agency deposit - {item.__class__.__name__}",
                status='paid',
                created_by=self._current_user,
            )
