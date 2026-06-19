from datetime import date

from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Sum
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.contrib.auth.models import User


class Currency(models.Model):
    """Currency for the system. One currency can be marked as sales currency for all sales and airline payments."""
    name = models.CharField(max_length=50)
    symbol = models.CharField(max_length=10)
    is_active = models.BooleanField(default=True)
    is_sales_currency = models.BooleanField(
        default=False,
        help_text="Use this currency for all sales payments and airline payments. Only one currency should be marked."
    )
    created_at = models.DateField(default=date.today)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name_plural = "Currencies"


def get_sales_currency():
    """Return the currency used for sales and airline payments. Used for OrderTransaction, JobOrder, Payment (airline)."""
    currency = Currency.objects.filter(is_active=True, is_sales_currency=True).first()
    if currency:
        return currency
    return Currency.objects.filter(is_active=True).first()


def get_active_rate():
    """Return the active rate for orders; prefers the rate in sales currency."""
    sales = get_sales_currency()
    if sales:
        rate = Rate.objects.filter(is_active=True, currency=sales).first()
        if rate:
            return rate
    return Rate.objects.filter(is_active=True).first()


class Rate(models.Model):
    currency = models.ForeignKey(Currency, on_delete=models.PROTECT)
    rate = models.DecimalField(blank=True, null=True, decimal_places=2, max_digits=7)
    is_active = models.BooleanField(default=True)
    created_at = models.DateField(default=date.today)
    updated_at = models.DateField(auto_now=True)

    class Meta:
        permissions = [
            ("deactivate_rate", "Can deactivate rate"),
            ("reactivate_rate", "Can reactivate rate"),
        ]

    def __str__(self):
        return str(self.rate)

    def can_delete(self):
        from django.apps import apps

        Order = apps.get_model('frontdesk', 'Order')
        ItemTransaction = apps.get_model('frontdesk', 'ItemTransaction')
        OrderTransaction = apps.get_model('frontdesk', 'OrderTransaction')

        has_orders = Order.objects.filter(rate=self).exists()
        has_item_transactions = ItemTransaction.objects.filter(rate=self).exists()
        has_order_transactions = OrderTransaction.objects.filter(rate=self).exists()

        return not (has_orders or has_item_transactions or has_order_transactions)

    def get_related_counts(self):
        from django.apps import apps

        Order = apps.get_model('frontdesk', 'Order')
        ItemTransaction = apps.get_model('frontdesk', 'ItemTransaction')
        OrderTransaction = apps.get_model('frontdesk', 'OrderTransaction')

        return {
            'orders': Order.objects.filter(rate=self).count(),
            'item_transactions': ItemTransaction.objects.filter(rate=self).count(),
            'order_transactions': OrderTransaction.objects.filter(rate=self).count(),
        }


class Agency(models.Model):
    name = models.CharField(max_length=20)
    phone_number = models.CharField(max_length=20, validators=[RegexValidator('^[0-9](?:[ -]?[0-9]){0,14}$')], blank=True, null=True)
    deposit_balance = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0,
        help_text="Prepaid balance for this agency. Deducted when orders are paid from deposit."
    )
    system_balance = models.CharField(max_length=20)

    created_at = models.DateField(default=date.today)
    updated_at = models.DateField(auto_now=True)

    def __str__(self):
        return str(self.name)


class AgencyDepositTransaction(models.Model):
    """Tracks additions to and deductions from an agency's deposit balance."""
    TRANSACTION_TYPE = [
        ('credit', 'Credit (top-up)'),
        ('debit', 'Debit (order payment)'),
    ]
    agency = models.ForeignKey(Agency, on_delete=models.PROTECT, related_name='deposit_transactions')
    amount = models.DecimalField(max_digits=12, decimal_places=2, help_text="Positive for credit, negative for debit")
    transaction_type = models.CharField(max_length=10, choices=TRANSACTION_TYPE)
    description = models.CharField(max_length=200, blank=True)
    reference_item = models.ForeignKey(
        'ItemId',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='deposit_deductions',
        help_text="Item (ticket/visa/other) when this is a debit for an order"
    )
    bank_balance = models.ForeignKey(
        'backdesk.BankBalance',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='agency_deposit_transactions',
        help_text="Bank account debited when depositing prepaid balance to the agency/airline"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT)
    is_void = models.BooleanField(
        default=False,
        help_text="If True, this transaction is voided (reversed). Only credits (top-ups) can be voided."
    )

    class Meta:
        ordering = ['-created_at']
        permissions = [
            ('void_agencydeposittransaction', 'Can void agency deposit (top-up)'),
        ]

    def __str__(self):
        return f"{self.agency.name} {self.transaction_type} {self.amount}"


class Agent(models.Model):
    name = models.CharField(max_length=20)
    phone_number = models.CharField(max_length=20, validators=[RegexValidator('^[0-9](?:[ -]?[0-9]){0,14}$')], blank=True, null=True)
    created_at = models.DateField(default=date.today)
    updated_at = models.DateField(auto_now=True)

    def __str__(self):
        return self.name


class Order(models.Model):
    STATUS = [
        ("0", "UNPAID"),
        ("1", "PENDING"),
        ("2", "PAID"),
        ("3", "VOIDED"),
    ]
    agent = models.ForeignKey(Agent, on_delete=models.PROTECT)
    rate = models.ForeignKey(Rate, on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=19, decimal_places=2, default=0)
    remaining_amount = models.DecimalField(max_digits=19, decimal_places=2, default=0)
    status = models.CharField(max_length=10, choices=STATUS, default="0")
    created_by = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at = models.DateField(default=date.today)
    updated_at = models.DateField(auto_now=True)

    class Meta:
        permissions = [
            ("void_order", "Can void order"),
            ("pay_order", "Can pay order"),
        ]

    def __str__(self):
        return str(self.agent)


class ItemId(models.Model):
    ITEM_TYPES = [
        ("TICKET", "Ticket"),
        ("VISA", "Visa"),
        ("OTHER", "Other"),
    ]
    item_type = models.CharField(max_length=30, choices=ITEM_TYPES)
    order = models.ForeignKey(Order, on_delete=models.CASCADE)

    def __str__(self):
        return str(self.item_type)


class CustomerInfo(models.Model):
    passport_number = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=100, verbose_name="Full Name")
    phone_number = models.CharField(max_length=30, validators=[RegexValidator('^[0-9](?:[ -]?[0-9]){0,14}$')], blank=True, null=True)
    passport_img = models.ImageField(upload_to='media/', null=True, blank=True)

    class Meta:
        permissions = [
            ("export_customerinfo", "Can export customer information"),
            ("bulk_edit_customerinfo", "Can bulk edit customer information"),
        ]

    def __str__(self):
        return str(self.name)


class CustomerMiles(models.Model):
    """Stores frequent-flyer / loyalty programme numbers for a customer."""
    customer = models.ForeignKey(CustomerInfo, on_delete=models.CASCADE, related_name='miles')
    program = models.CharField(max_length=100, verbose_name="Programme Name",
                               help_text="e.g. EgyptAir Miles, FlyDubai Rewards")
    number = models.CharField(max_length=100, verbose_name="Miles / Member Number")

    class Meta:
        ordering = ['program']
        verbose_name = "Frequent Flyer Number"
        verbose_name_plural = "Frequent Flyer Numbers"

    def __str__(self):
        return f"{self.program}: {self.number}"


PAYMENT_SOURCE_CHOICES = [
    ('deposit', 'From Deposit'),
    ('purchase_order', 'Purchase Order'),
]


class TicketSale(models.Model):
    ISSUE = "ISSUE"
    REISSUE = "REISSUE"
    REFUND = "REFUND"

    TICKET_TYPE = [
        (ISSUE, "Issue"),
        (REISSUE, "Reissue"),
        (REFUND, "Refund"),
    ]

    customer = models.ForeignKey(CustomerInfo, on_delete=models.PROTECT)
    item_id = models.ForeignKey(ItemId, on_delete=models.CASCADE)

    sector = models.CharField(max_length=30)
    agency = models.ForeignKey(Agency, on_delete=models.PROTECT)
    payment_source = models.CharField(
        max_length=20,
        choices=PAYMENT_SOURCE_CHOICES,
        default='purchase_order',
        help_text="Pay from agency deposit or record as purchase order for manual payment"
    )
    travel_date = models.DateField()
    return_date = models.DateField()
    PNR = models.CharField(max_length=30, blank=True, null=True)
    ticket_type = models.CharField(max_length=10, choices=TICKET_TYPE)
    ticket_number = models.CharField(max_length=100, blank=True, null=True)
    original_ticket = models.ForeignKey(
        'self',
        null=True, blank=True,
        on_delete=models.PROTECT,
        related_name='follow_up_tickets',
        help_text="Required for REISSUE and REFUND — the ticket being replaced or cancelled"
    )
    value = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    payment = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        help_text="Charge to customer. Negative for REFUND (money returned to customer)."
    )
    remarks = models.CharField(max_length=30, blank=True)
    is_paid = models.BooleanField(default=False)
    is_void = models.BooleanField(default=False)
    created_at = models.DateField(default=date.today)
    updated_at = models.DateField(auto_now=True)

    class Meta:
        permissions = [
            ("export_ticketsale", "Can export ticket sales"),
            ("bulk_edit_ticketsale", "Can bulk edit ticket sales"),
        ]

    def __str__(self):
        return self.customer.name

    def getCommision(self):
        return self.payment - self.value


class PaxPayment(models.Model):
    """Records money paid out to a customer (negative = refund to customer)."""
    ticket = models.ForeignKey(
        TicketSale,
        on_delete=models.PROTECT,
        related_name='pax_payments',
        help_text="The REFUND ticket this payout is for"
    )
    amount = models.DecimalField(
        max_digits=12, decimal_places=2,
        help_text="Amount returned to customer — store as negative"
    )
    bank_balance = models.ForeignKey(
        'backdesk.BankBalance',
        on_delete=models.PROTECT,
        help_text="Cash source the payout came from"
    )
    description = models.CharField(max_length=200, blank=True)
    created_at = models.DateField(default=date.today)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT)

    def __str__(self):
        return f"Pax refund {self.amount} for {self.ticket.customer.name}"


class Visa(models.Model):
    customer = models.ForeignKey(CustomerInfo, on_delete=models.PROTECT)
    item_id = models.ForeignKey(ItemId, on_delete=models.CASCADE)

    agency = models.ForeignKey(Agency, on_delete=models.PROTECT)
    payment_source = models.CharField(
        max_length=20,
        choices=PAYMENT_SOURCE_CHOICES,
        default='purchase_order',
        help_text="Pay from agency deposit or record as purchase order for manual payment"
    )
    country = models.CharField(max_length=30)
    visa_type = models.CharField(max_length=30)
    value = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    payment = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    remarks = models.CharField(max_length=30, blank=True, null=True)
    is_paid = models.BooleanField(default=False)
    is_void = models.BooleanField(default=False)
    created_at = models.DateField(default=date.today)
    updated_at = models.DateField(auto_now=True)

    def getCommision(self):
        return self.payment - self.value

    def __str__(self):
        return self.customer.name


class OtherServise(models.Model):
    customer = models.ForeignKey(CustomerInfo, on_delete=models.PROTECT)
    item_id = models.ForeignKey(ItemId, on_delete=models.CASCADE)

    agency = models.ForeignKey(Agency, on_delete=models.PROTECT)
    payment_source = models.CharField(
        max_length=20,
        choices=PAYMENT_SOURCE_CHOICES,
        default='purchase_order',
        help_text="Pay from agency deposit or record as purchase order for manual payment"
    )
    service = models.CharField(max_length=30)
    remarks = models.CharField(max_length=30, blank=True, null=True)

    value = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    payment = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    is_paid = models.BooleanField(default=False)
    is_void = models.BooleanField(default=False)
    created_at = models.DateField(default=date.today)
    updated_at = models.DateField(auto_now=True)

    def getCommision(self):
        return self.payment - self.value

    def __str__(self):
        return self.customer.name


class ItemTransaction(models.Model):
    item_id = models.ForeignKey(ItemId, on_delete=models.CASCADE)
    rate = models.ForeignKey(Rate, on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=19, decimal_places=2)
    is_void = models.BooleanField(default=False)
    created_at = models.DateField(default=date.today)
    updated_at = models.DateField(auto_now=True)


class OrderTransaction(models.Model):
    PAYMENT_TYPE = [
        ("CASH", "CASH"),
        ("CHEQUE", "CHEQUE"),
        ('TRANSFER', 'TRANSFER'),
    ]
    order = models.ForeignKey(Order, on_delete=models.PROTECT)
    rate = models.ForeignKey(Rate, on_delete=models.PROTECT)
    currency = models.ForeignKey(Currency, on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=19, decimal_places=2)
    paymentType = models.CharField(max_length=10, choices=PAYMENT_TYPE, verbose_name="Payment Type")
    check_num = models.PositiveIntegerField(blank=True, null=True, verbose_name="Cheque Number")
    isvoid = models.BooleanField(default=False)
    invoice_number = models.CharField(max_length=50, null=True, blank=True)
    created_at = models.DateField(default=date.today)
    updated_at = models.DateField(auto_now=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT)

    def get_customer_name(self):
        item = self.order.itemid_set.first()
        if item:
            if item.item_type == 'TICKET':
                ticket = item.ticketsale_set.first()
                return ticket.customer.name if ticket else None
            elif item.item_type == 'VISA':
                visa = item.visa_set.first()
                return visa.customer.name if visa else None
            elif item.item_type == 'OTHER':
                other = item.otherservise_set.first()
                return other.customer.name if other else None
        return None

    def __str__(self):
        return f"Order Transaction #{self.id} - {self.order}"

    class Meta:
        permissions = [
            ("void_order_transaction", "Can void order transaction"),
        ]


@receiver(post_save, sender=TicketSale)
@receiver(post_save, sender=Visa)
@receiver(post_save, sender=OtherServise)
def update_order_amount(sender, instance, **kwargs):
    """Update order amount when any item is saved"""
    order = instance.item_id.order
    ticket_total = TicketSale.objects.filter(item_id__order=order).aggregate(Sum('payment'))['payment__sum'] or 0
    visa_total = Visa.objects.filter(item_id__order=order).aggregate(Sum('payment'))['payment__sum'] or 0
    other_total = OtherServise.objects.filter(item_id__order=order).aggregate(Sum('payment'))['payment__sum'] or 0

    total_amount = ticket_total + visa_total + other_total
    order.amount = total_amount
    order.save()
