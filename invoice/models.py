from django.db import models
from django.contrib.auth.models import User
from datetime import date

class BaseInvoice(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('paid', 'Paid'),
        ('void', 'Void'),
    ]
    PAYMENT_METHODS = [
        ('cash', 'Cash'),
        ('cheque', 'Cheque'),
        ('transfer', 'Transfer'),
    ]

    invoice_date = models.DateField(default=date.today)
    currency = models.ForeignKey('frontdesk.Currency', on_delete=models.PROTECT)
    bank_balance = models.ForeignKey('backdesk.BankBalance', on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    payment_method = models.CharField(max_length=10, choices=PAYMENT_METHODS)
    cheque_number = models.CharField(max_length=50, blank=True, null=True)
    description = models.TextField()
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='pending')
    created_by = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True

class JobOrder(BaseInvoice):
    invoice_number = models.CharField(max_length=20, unique=True)
    payer_name = models.CharField(max_length=100)
    is_void = models.BooleanField(default=False)
    def __str__(self):
        return self.invoice_number
    def save(self, *args, **kwargs):
        if not self.invoice_number:
            from django.db.models import Max
            year = str(date.today().year)
            last_invoice = JobOrder.objects.filter(
                invoice_number__startswith=f'JO-{year}'
            ).aggregate(Max('invoice_number'))['invoice_number__max']
            
            if last_invoice:
                last_number = int(last_invoice.split('-')[-1])
                new_number = str(last_number + 1).zfill(6)
            else:
                new_number = '000001'
            
            self.invoice_number = f'JO-{year}-{new_number}'
        super().save(*args, **kwargs)

    class Meta:
        permissions = [
            ('void_joborder', 'Can void job order'),
        ]

    def get_detailed_description(self):
        # Get the related transaction using reverse relation
        order_transaction = self.transactions.first()
        if not order_transaction:
            return self.description

        # Get the first item from the order
        item = order_transaction.order.itemid_set.first()
        if not item:
            return self.description

        base_desc = f"Order Payment - #{order_transaction.order.id}"
        
        if item.item_type == 'TICKET':
            ticket = item.ticketsale_set.first()
            if ticket:
                return f"{base_desc} - Flight: {ticket.sector}"
        elif item.item_type == 'VISA':
            visa = item.visa_set.first()
            if visa:
                return f"{base_desc} - {visa.country} {visa.visa_type} Visa"
        elif item.item_type == 'OTHER':
            other = item.otherservise_set.first()
            if other:
                return f"{base_desc} - Service: {other.service}"

        return self.description
        
class PaymentVoucher(BaseInvoice):
    voucher_number = models.CharField(max_length=20, unique=True)
    payee_name = models.CharField(max_length=100)
    authorized_by = models.ForeignKey(User, related_name='authorized_vouchers', on_delete=models.PROTECT)
    is_void = models.BooleanField(default=False)

    def save(self, *args, **kwargs):
        if not self.voucher_number:
            from django.db.models import Max
            year = str(date.today().year)
            last_voucher = PaymentVoucher.objects.filter(
                voucher_number__startswith=f'PV-{year}'
            ).aggregate(Max('voucher_number'))['voucher_number__max']
            
            if last_voucher:
                last_number = int(last_voucher.split('-')[-1])
                new_number = str(last_number + 1).zfill(5)
            else:
                new_number = '00001'
            
            self.voucher_number = f'PV-{year}-{new_number}'
        super().save(*args, **kwargs)

    def __str__(self):
        return self.voucher_number

    class Meta:
        permissions = [
            ('void_voucher', 'Can void payment voucher'),
        ]

class InvoiceAttachment(models.Model):
    job_order = models.ForeignKey(JobOrder, on_delete=models.CASCADE, null=True, blank=True)
    payment_voucher = models.ForeignKey(PaymentVoucher, on_delete=models.CASCADE, null=True, blank=True)
    file = models.FileField(upload_to='invoice_attachments/')
    uploaded_at = models.DateTimeField(auto_now_add=True)
    uploaded_by = models.ForeignKey(User, on_delete=models.PROTECT)

    def __str__(self):
        return f"Attachment for {self.job_order or self.payment_voucher}"