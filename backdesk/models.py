from datetime import date

from django.db import models
from django.utils import timezone
from django.contrib.auth.models import User

PAYMENT_TYPE = [
    ('CASH', 'CASH'),
    ('CHEQUE', 'CHEQUE'),
    ('TRANSFER', 'TRANSFER'),
]


class BankAccount(models.Model):
    name = models.CharField(max_length=50)
    account_number = models.CharField(max_length=50, default="0")
    is_active = models.BooleanField(default=True)
    created_at = models.DateField(default=date.today)
    updated_at = models.DateField(auto_now=True)

    def __str__(self):
        return self.name


class BankBalance(models.Model):
    bank = models.ForeignKey(BankAccount, on_delete=models.PROTECT)
    currency = models.ForeignKey('frontdesk.Currency', on_delete=models.PROTECT)
    balance = models.DecimalField(decimal_places=2, max_digits=10, default=0)
    created_at = models.DateField(default=date.today)
    updated_at = models.DateField(auto_now=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT)

    class Meta:
        unique_together = [['bank', 'currency']]

    def __str__(self):
        return self.bank.name


def get_cashier_balance(currency, created_by=None):
    """
    Return (bank_balance, created) for the Cashier ledger in the given currency.

    Reuses any existing Cashier+balance row for this currency (even when multiple
    BankAccount rows are named "Cashier") so order payments do not spawn duplicates.
    """
    existing = (
        BankBalance.objects.filter(bank__name='Cashier', currency=currency)
        .select_related('bank')
        .order_by('pk')
        .first()
    )
    if existing:
        return existing, False

    cashier_bank, _ = BankAccount.objects.get_or_create(
        name='Cashier',
        defaults={'account_number': 'CASH001', 'is_active': True},
    )
    defaults = {'balance': 0}
    if created_by is not None:
        defaults['created_by'] = created_by
    return BankBalance.objects.get_or_create(
        bank=cashier_bank,
        currency=currency,
        defaults=defaults,
    )


def find_cashier_balance(currency):
    """Return the Cashier BankBalance for currency, or None (never creates)."""
    return (
        BankBalance.objects.filter(bank__name='Cashier', currency=currency)
        .order_by('pk')
        .first()
    )


def adjust_cashier_balance(currency, delta, created_by=None):
    """
    Adjust the Cashier ledger for a currency.
    Positive delta = cash collected (e.g. order payment); negative = reversal (void).
    """
    if not delta:
        return None
    bb, _ = get_cashier_balance(currency, created_by=created_by)
    bb.balance += delta
    bb.save(update_fields=['balance', 'updated_at'])
    return bb


class Payment(models.Model):
    STATUS_CHOICES = [
        ('unpaid', 'Unpaid'),
        ('paid', 'Paid'),
        ('voided', 'Voided'),
    ]
    item_number = models.ForeignKey('frontdesk.ItemId', on_delete=models.CASCADE)
    agency = models.ForeignKey('frontdesk.Agency', on_delete=models.PROTECT)
    payment_method = models.CharField(max_length=30, choices=PAYMENT_TYPE, null=False)
    bank_balance = models.ForeignKey(BankBalance, on_delete=models.PROTECT, null=True, blank=True,
                                     help_text="Null when paid from agency deposit")
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    description = models.CharField(max_length=100)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='paid')
    invoice_number = models.CharField(max_length=50, unique=True, null=True, blank=True)
    created_at = models.DateField(default=date.today)
    updated_at = models.DateField(auto_now=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT)

    class Meta:
        permissions = [
            ('void_payment', 'Can void payment'),
            ('pay_payment', 'Can pay payment'),
        ]

    def __str__(self):
        return str(self.item_number)


class TransactionHistory(models.Model):
    payment = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name='history')
    status = models.CharField(max_length=10, choices=Payment.STATUS_CHOICES)
    changed_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return f'{self.payment.invoice_number} - {self.status} - {self.changed_at}'


class ExpenseType(models.Model):
    name = models.CharField(max_length=100, blank=True, null=True)
    created_at = models.DateField(default=date.today)
    updated_at = models.DateField(auto_now=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT)

    def __str__(self):
        return str(self.name)


class Expense(models.Model):
    name = models.CharField(max_length=100, blank=True, null=True)
    expense_type = models.ForeignKey(ExpenseType, on_delete=models.PROTECT)
    paid_amount = models.DecimalField(default=0, decimal_places=2, max_digits=20)
    bank_balance = models.ForeignKey(BankBalance, on_delete=models.PROTECT)
    payment_method = models.CharField(max_length=30, choices=PAYMENT_TYPE, null=False)
    cheque_number = models.CharField(max_length=30, blank=True, null=True)
    description = models.CharField(max_length=100, blank=True, null=True)
    invoice_number = models.CharField(max_length=50, blank=True, null=True)
    is_void = models.BooleanField(default=False)
    created_at = models.DateField(default=date.today)
    updated_at = models.DateField(auto_now=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT)

    def __str__(self):
        return str(self.name)

    class Meta:
        permissions = [
            ("void_expense", "Can void expense"),
        ]


class CashTransfer(models.Model):
    currency = models.ForeignKey('frontdesk.Currency', on_delete=models.PROTECT)
    from_account = models.ForeignKey(BankBalance, on_delete=models.PROTECT, related_name='from_account')
    to_account = models.ForeignKey(BankBalance, on_delete=models.PROTECT, related_name='to_account')
    transfer_method = models.CharField(max_length=100, choices=PAYMENT_TYPE)
    amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    purpose = models.CharField(max_length=100, blank=True, null=True)
    invoice_number = models.CharField(max_length=50, blank=True, null=True)
    is_void = models.BooleanField(default=False)
    created_at = models.DateField(default=date.today)
    updated_at = models.DateField(auto_now=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT)

    def __str__(self):
        return 'From ' + self.from_account.bank.name + ' To ' + self.to_account.bank.name

    class Meta:
        permissions = [
            ("void_transfer", "Can void transfer"),
        ]


class Deposit(models.Model):
    bank_balance = models.ForeignKey(BankBalance, on_delete=models.PROTECT)
    deposit_method = models.CharField(max_length=100, choices=PAYMENT_TYPE)
    amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    purpose = models.CharField(max_length=100, blank=True, null=True)
    invoice_number = models.CharField(max_length=50, blank=True, null=True)
    is_void = models.BooleanField(default=False)
    created_at = models.DateField(default=date.today)
    updated_at = models.DateField(auto_now=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT)

    def __str__(self):
        return self.bank_balance.bank.name

    class Meta:
        permissions = [
            ("void_deposit", "Can void deposit"),
        ]


class CurrencyExchange(models.Model):
    name = models.CharField(max_length=100)
    from_currency = models.ForeignKey('frontdesk.Currency', on_delete=models.PROTECT, related_name='exchanges_from')
    to_currency = models.ForeignKey('frontdesk.Currency', on_delete=models.PROTECT, related_name='exchanges_to')
    from_bank_balance = models.ForeignKey(BankBalance, on_delete=models.PROTECT, related_name='exchanges_from')
    to_bank_balance = models.ForeignKey(BankBalance, on_delete=models.PROTECT, related_name='exchanges_to')
    amount = models.DecimalField(decimal_places=2, max_digits=20)
    rate = models.DecimalField(decimal_places=2, max_digits=10)
    exchanged_amount = models.DecimalField(decimal_places=2, max_digits=20)
    description = models.CharField(max_length=200, blank=True, null=True)
    is_void = models.BooleanField(default=False)
    created_at = models.DateField(default=date.today)
    updated_at = models.DateField(auto_now=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT)

    def __str__(self):
        return f"{self.name} - {self.from_currency} to {self.to_currency}"

    class Meta:
        permissions = [
            ("void_exchange", "Can void exchange"),
        ]


class PettyCashLimit(models.Model):
    """Monthly petty cash limit per currency. Expenses labeled 'Petty Cash' reduce from this limit."""
    year = models.PositiveIntegerField()
    month = models.PositiveSmallIntegerField()  # 1-12
    currency = models.ForeignKey('frontdesk.Currency', on_delete=models.CASCADE)
    amount = models.DecimalField(max_digits=12, decimal_places=2, help_text="Monthly limit amount")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [['year', 'month', 'currency']]
        ordering = ['-year', '-month']

    def __str__(self):
        return f"{self.year}-{self.month:02d} {self.currency.name}: {self.amount}"


class LoanTransaction(models.Model):
    TRANSACTION_TYPE = [
        ('BORROWING', 'Borrowing'),
        ('LENDING', 'Lending'),
    ]

    name = models.CharField(max_length=100)
    currency = models.ForeignKey('frontdesk.Currency', on_delete=models.PROTECT)
    bank_balance = models.ForeignKey(BankBalance, on_delete=models.PROTECT)
    transaction_type = models.CharField(max_length=10, choices=TRANSACTION_TYPE)
    amount = models.DecimalField(decimal_places=2, max_digits=20)
    description = models.CharField(max_length=200, blank=True, null=True)
    invoice_number = models.CharField(max_length=50, blank=True, null=True)
    is_void = models.BooleanField(default=False)
    created_at = models.DateField(default=date.today)
    updated_at = models.DateField(auto_now=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT)

    def __str__(self):
        return f"{self.name} - {self.transaction_type}"

    class Meta:
        permissions = [
            ("void_loan", "Can void loan transaction")
        ]
