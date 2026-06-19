from django import forms
from django.forms import TextInput, CharField, inlineformset_factory, BaseInlineFormSet

from .models import *
from frontdesk.models import Agency, get_sales_currency


class CashTransferCreateForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super(CashTransferCreateForm, self).__init__(*args, **kwargs)
        for f in self.fields:
            field = self.fields[f]
            field.widget.attrs['class'] = 'form-control'

            if f == "currency":
                self.fields[f].widget.attrs['onchange'] = 'currency_selected(this)'

    class Meta:
        model = CashTransfer
        exclude = ['created_at', 'created_by', 'is_void']


class ExpenseForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super(ExpenseForm, self).__init__(*args, **kwargs)
        for f in self.fields:
            field = self.fields[f]
            field.widget.attrs['class'] = 'form-control'

    class Meta:
        model = Expense
        exclude = ['created_at', 'created_by', 'is_void']


class PaymentForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super(PaymentForm, self).__init__(*args, **kwargs)
        from frontdesk.models import get_sales_currency
        sales_currency = get_sales_currency()
        for f in self.fields:
            field = self.fields[f]
            field.widget.attrs['class'] = 'form-control'
            if f == "item_number":
                self.fields[f].widget.attrs['disabled'] = 'true'
            if f == "agency":
                self.fields[f].widget.attrs['disabled'] = 'true'
            if f == "amount":
                self.fields[f].widget.attrs['disabled'] = 'true'
        # Airline/agency payments use only the sales currency (bank balances in that currency)
        if sales_currency and 'bank_balance' in self.fields:
            self.fields['bank_balance'].queryset = BankBalance.objects.filter(currency=sales_currency)
            self.fields['bank_balance'].required = False  # Optional when paid from deposit
        if 'invoice_number' in self.fields:
            self.fields['invoice_number'].required = True

    class Meta:
        model = Payment
        exclude = ['status', 'created_by']


class DepositForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super(DepositForm, self).__init__(*args, **kwargs)
        for f in self.fields:
            field = self.fields[f]
            field.widget.attrs['class'] = 'form-control'

    class Meta:
        model = Deposit
        exclude = ['created_at', 'created_by', 'is_void']


class BankAccountForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super(BankAccountForm, self).__init__(*args, **kwargs)
        for f in self.fields:
            field = self.fields[f]
            field.widget.attrs['class'] = 'form-control'

    class Meta:
        model = BankAccount
        fields = ['name', 'account_number']

class BankBalanceForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super(BankBalanceForm, self).__init__(*args, **kwargs)
        for f in self.fields:
            field = self.fields[f]
            field.widget.attrs['class'] = 'form-control'

    class Meta:
        model = BankBalance
        fields = ['currency', 'balance']

class ExpenseTypeForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super(ExpenseTypeForm, self).__init__(*args, **kwargs)
        for f in self.fields:
            self.fields[f].widget.attrs['class'] = 'form-control'

    class Meta:
        model = ExpenseType

        fields = ['name']


# ############################ Curency Exchange #########################
class CurrencyExchangeForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields:
            self.fields[field].widget.attrs['class'] = 'form-control'
            if field in ['from_bank_balance', 'to_bank_balance', 'exchanged_amount']:
                self.fields[field].widget.attrs['readonly'] = True

    class Meta:
        model = CurrencyExchange
        exclude = ['created_at', 'created_by', 'is_void']
# ############################ Loans & Borowings #########################

class LoanTransactionForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields:
            self.fields[field].widget.attrs['class'] = 'form-control'
        self.fields['bank_balance'].widget.attrs['readonly'] = True

    class Meta:
        model = LoanTransaction
        exclude = ['created_at', 'created_by', 'is_void']


class AgencyDepositTopUpForm(forms.Form):
    """Form to deposit prepaid balance to an agency/airline (debited from a bank account)."""
    agency = forms.ModelChoiceField(queryset=Agency.objects.all(), widget=forms.Select(attrs={'class': 'form-control'}))
    bank_balance = forms.ModelChoiceField(
        queryset=BankBalance.objects.none(),
        widget=forms.Select(attrs={'class': 'form-control'}),
        label='Bank account',
    )
    amount = forms.DecimalField(min_value=0.01, max_digits=12, decimal_places=2, widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}))
    description = forms.CharField(required=False, max_length=200, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Prepaid deposit to airline'}))

    def __init__(self, *args, **kwargs):
        self.initial_agency = kwargs.pop('initial_agency', None)
        super().__init__(*args, **kwargs)
        for f in self.fields:
            self.fields[f].widget.attrs.setdefault('class', 'form-control')
        if self.initial_agency:
            self.fields['agency'].initial = self.initial_agency
        sales_currency = get_sales_currency()
        if sales_currency:
            self.fields['bank_balance'].queryset = BankBalance.objects.filter(currency=sales_currency).select_related('bank')