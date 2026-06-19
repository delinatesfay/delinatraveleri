from django import forms
from django.core.exceptions import ValidationError
from .models import JobOrder, PaymentVoucher, InvoiceAttachment


def get_sales_currency():
    from frontdesk.models import get_sales_currency as _get
    return _get()


class JobOrderForm(forms.ModelForm):
    class Meta:
        model = JobOrder
        exclude = ['invoice_number', 'status', 'created_by', 'created_at']
        widgets = {
            'invoice_date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'description': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        sales_currency = get_sales_currency()
        for field in self.fields:
            if not isinstance(self.fields[field].widget, (forms.CheckboxInput, forms.RadioSelect)):
                self.fields[field].widget.attrs['class'] = 'form-control'
        # Job orders (sales) use only the sales currency and its bank balances
        if sales_currency:
            from frontdesk.models import Currency
            from backdesk.models import BankBalance
            if 'currency' in self.fields:
                self.fields['currency'].queryset = Currency.objects.filter(pk=sales_currency.pk)
                self.fields['currency'].initial = sales_currency
            if 'bank_balance' in self.fields:
                self.fields['bank_balance'].queryset = BankBalance.objects.filter(currency=sales_currency)

    def clean_amount(self):
        amount = self.cleaned_data.get('amount')
        if amount and amount <= 0:
            raise ValidationError("Amount must be greater than zero.")
        return amount

class PaymentVoucherForm(forms.ModelForm):
    class Meta:
        model = PaymentVoucher
        exclude = ['voucher_number', 'status', 'created_by', 'created_at']
        widgets = {
            'invoice_date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'description': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields:
            if not isinstance(self.fields[field].widget, (forms.CheckboxInput, forms.RadioSelect)):
                self.fields[field].widget.attrs['class'] = 'form-control'

    def clean_amount(self):
        amount = self.cleaned_data.get('amount')
        if amount and amount <= 0:
            raise ValidationError("Amount must be greater than zero.")
        return amount

class InvoiceAttachmentForm(forms.ModelForm):
    class Meta:
        model = InvoiceAttachment
        fields = ['file']