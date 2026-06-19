from django import forms
from django.forms import TextInput, CharField, BaseInlineFormSet

from .models import *


class TicketSaleCreateForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super(TicketSaleCreateForm, self).__init__(*args, **kwargs)
        for f in self.fields:
            field = self.fields[f]
            field.widget.attrs['class'] = 'form-control'

            if f == "customer":
                field.widget.attrs['disabled'] = 'true'
            if f == "original_ticket":
                field.required = False
                field.queryset = TicketSale.objects.filter(
                    is_void=False, ticket_type__in=[TicketSale.ISSUE, TicketSale.REISSUE]
                ).select_related('customer').order_by('-created_at')
                field.widget.attrs['class'] = 'form-control d-none'  # hidden until REISSUE/REFUND selected

    class Meta:
        model = TicketSale
        exclude = ['order', 'item_id', 'is_paid', 'is_void', 'created_at', 'created_by']
        labels = {'payment_source': 'Payment', 'original_ticket': 'Original Ticket'}
        widgets = {
            'agency': forms.Select(attrs={'class': 'form-control'}),
            'agent': forms.Select(attrs={'class': 'form-control'}),
            'travel_date': TextInput(attrs={'type': 'date'}),
            'return_date': TextInput(attrs={'type': 'date'}),
        }


class TicketSaleUpdateForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super(TicketSaleUpdateForm, self).__init__(*args, **kwargs)
        for f in self.fields:
            self.fields[f].widget.attrs['class'] = 'form-control'

    class Meta:
        model = TicketSale
        exclude = ['customer', 'order', 'item_id', 'is_paid', 'is_void', 'created_at', 'created_by']
        widgets = {
            'agency': forms.Select(attrs={'class': 'form-control'}),
            'agent': forms.Select(attrs={'class': 'form-control'}),
            'travel_date': TextInput(attrs={'type': 'date'}),
            'return_date': TextInput(attrs={'type': 'date'}),
        }


class VisaCreateForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super(VisaCreateForm, self).__init__(*args, **kwargs)
        for f in self.fields:
            field = self.fields[f]
            field.widget.attrs['class'] = 'form-control'

            if (f == "customer"):
                field.widget.attrs['disabled'] = 'true'

    class Meta:
        model = Visa
        exclude = ['order', 'item_id', 'created_at', 'created_by', 'is_void', 'is_paid']
        labels = {'payment_source': 'Payment'}


class OtherServiceCreateForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super(OtherServiceCreateForm, self).__init__(*args, **kwargs)
        for f in self.fields:
            field = self.fields[f]
            field.widget.attrs['class'] = 'form-control'

            if (f == "customer"):
                field.widget.attrs['disabled'] = 'true'

    class Meta:
        model = OtherServise
        exclude = ['order', 'item_id', 'created_at', 'is_void', 'created_by', 'is_paid']
        labels = {'payment_source': 'Payment'}


class CustomerCreateForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super(CustomerCreateForm, self).__init__(*args, **kwargs)
        for f in self.fields:
            field = self.fields[f]
            field.widget.attrs['class'] = 'form-control'

            if (f == "passport_number"):

                field.widget.attrs['onchange'] = 'checkCustomer(this)'
            else:
                field.widget.attrs['disabled'] = 'true'

    class Meta:
        model = CustomerInfo
        exclude = ['passport_img']


class CustomerForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super(CustomerForm, self).__init__(*args, **kwargs)
        for f in self.fields:
            field = self.fields[f]
            field.widget.attrs['class'] = 'form-control'

    class Meta:
        model = CustomerInfo
        fields = "__all__"


class OrderCreateForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super(OrderCreateForm, self).__init__(*args, **kwargs)
        for f in self.fields:
            self.fields[f].widget.attrs['class'] = 'form-control'

            if (f == "amount"):
                self.fields[f].widget.attrs['disabled'] = 'true'

    class Meta:
        model = Order
        exclude = ['created_by', 'created_at', 'ref_num', 'rate', 'status', 'remaining_amount']


class OrderDetailForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super(OrderDetailForm, self).__init__(*args, **kwargs)
        for f in self.fields:
            self.fields[f].widget.attrs['class'] = 'form-control'
            self.fields[f].widget.attrs['disabled'] = 'true'

    class Meta:
        model = Order
        exclude = ['created_by', 'ref_num', 'amount', 'status', 'remaining_amount']


class OrderUpdateForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super(OrderUpdateForm, self).__init__(*args, **kwargs)
        for f in self.fields:
            self.fields[f].widget.attrs['class'] = 'form-control'

    class Meta:
        model = Order
        exclude = ['created_by', 'ref_num', 'amount', 'status', 'remaining_amount']


class VisaUpdateForm(forms.ModelForm):
    class Meta:
        model = Visa
        exclude = ['created_at', 'created_by']


class OrderTransactionForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super(OrderTransactionForm, self).__init__(*args, **kwargs)
        from .models import get_sales_currency
        sales_currency = get_sales_currency()
        for f in self.fields:
            self.fields[f].widget.attrs['class'] = 'form-control'
            if f == "currency":
                # Sales and order payments use only the sales currency
                if sales_currency:
                    self.fields[f].queryset = Currency.objects.filter(pk=sales_currency.pk)
                    self.fields[f].initial = sales_currency
                    self.fields[f].widget.attrs['onchange'] = 'calculateAmount(this);'
                else:
                    self.fields[f].queryset = Currency.objects.none()
        if 'invoice_number' in self.fields:
            self.fields['invoice_number'].required = True

    class Meta:
        model = OrderTransaction
        exclude = ['isvoid']


class BulkPaymentForm(forms.Form):
    """Form for bulk order payment - shared payment details for multiple orders."""
    PAYMENT_TYPE = [
        ("CASH", "CASH"),
        ("CHEQUE", "CHEQUE"),
        ('TRANSFER', 'TRANSFER'),
    ]
    paymentType = forms.ChoiceField(choices=PAYMENT_TYPE, label="Payment Type", widget=forms.Select(attrs={'class': 'form-control'}))
    check_num = forms.IntegerField(required=False, label="Cheque Number", widget=forms.NumberInput(attrs={'class': 'form-control', 'placeholder': 'If cheque'}))
    invoice_prefix = forms.CharField(required=False, max_length=30, label="Invoice Prefix (optional)", widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. BLK-001'}))


class RateForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super(RateForm, self).__init__(*args, **kwargs)
        from .models import get_sales_currency
        sales_currency = get_sales_currency()
        for f in self.fields:
            self.fields[f].widget.attrs['class'] = 'form-control'
        # Rates are used for orders; only sales currency is allowed
        if sales_currency and 'currency' in self.fields:
            self.fields['currency'].queryset = Currency.objects.filter(pk=sales_currency.pk)

    class Meta:
        model = Rate
        exclude = ['is_active','created_at']


class AgencyForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super(AgencyForm, self).__init__(*args, **kwargs)
        for f in self.fields:
            self.fields[f].widget.attrs['class'] = 'form-control'

    class Meta:
        model = Agency
        exclude=['created_at']


class AgentForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super(AgentForm, self).__init__(*args, **kwargs)
        for f in self.fields:
            self.fields[f].widget.attrs['class'] = 'form-control'

    class Meta:
        model = Agent
        exclude=['created_at']


class PaxPaymentForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for f in self.fields:
            self.fields[f].widget.attrs['class'] = 'form-control'
        # Only REFUND tickets can have a pax payout
        self.fields['ticket'].queryset = TicketSale.objects.filter(
            ticket_type=TicketSale.REFUND, is_void=False
        ).select_related('customer').order_by('-created_at')
        self.fields['amount'].help_text = "Enter as a positive number — will be stored as negative (cash out)."

    def clean_amount(self):
        amount = self.cleaned_data['amount']
        # Always store as negative regardless of what the user enters
        from decimal import Decimal
        return -abs(amount)

    class Meta:
        model = PaxPayment
        exclude = ['created_at', 'created_by']
