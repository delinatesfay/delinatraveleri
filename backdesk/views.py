import logging
from datetime import datetime
from decimal import Decimal
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.contrib.messages.views import SuccessMessageMixin
from django.db import transaction
from django.db.models import Prefetch
from django.forms import modelformset_factory
from django.http import HttpResponse, JsonResponse, HttpResponseRedirect
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse, reverse_lazy
from django.utils.dateparse import parse_date
from django.views.generic import ListView, CreateView, DetailView, FormView
from django.contrib.auth.mixins import LoginRequiredMixin
from .models import (
    BankAccount, BankBalance, Payment, TransactionHistory, ExpenseType,
    Expense, CashTransfer, Deposit, CurrencyExchange, LoanTransaction,
    PettyCashLimit,
)
from frontdesk.models import (
    Currency, Agency, AgencyDepositTransaction, TicketSale, Visa,
    OtherServise, ItemId, ItemTransaction, OrderTransaction,
)
from .forms import (
    CashTransferCreateForm, ExpenseForm, PaymentForm, DepositForm,
    BankAccountForm, BankBalanceForm, ExpenseTypeForm, CurrencyExchangeForm,
    LoanTransactionForm, AgencyDepositTopUpForm,
)
from .owner import OwnerCreateView, OwnerListView, OwnerDetailView, OwnerUpdateView, OwnerDeleteView

logger = logging.getLogger(__name__)


class CashTransferListView(PermissionRequiredMixin, ListView):
    model = CashTransfer
    fields = '__all__'
    template_name = 'backdesk/cashtransfer_list.html'
    context_object_name = 'cashtransfer'
    permission_required = ['backdesk.view_cashtransfer']


class CashTransferCreateView(SuccessMessageMixin, PermissionRequiredMixin, OwnerCreateView):
    model = CashTransfer
    form_class = CashTransferCreateForm
    template_name = 'backdesk/cashtransfer_form.html'
    context_object_name = 'transfer'
    permission_required = 'backdesk.add_cashtransfer'
    success_message = "Transfer Completed Successfully!"

    def get_success_url(self):
        return reverse_lazy('cashtransfer-list')

    def form_valid(self, form):
        with transaction.atomic():
            self.object = form.save(commit=False)
            self.object.created_by = self.request.user
            self.object.save()

            bankfrom = self.object.from_account
            bankto = self.object.to_account
            if bankfrom != bankto:
                bankfrom.balance = bankfrom.balance - self.object.amount
                bankto.balance = bankto.balance + self.object.amount
                bankfrom.save()
                bankto.save()

            return super().form_valid(form)


class CashTransferDetailView(PermissionRequiredMixin, OwnerDetailView):
    model = CashTransfer
    template_name = 'backdesk/cashtransfer_detail.html'
    permission_required = 'backdesk.view_cashtransfer'


# Fix #5: Fixed missing return path and decorator order
@login_required
@permission_required('backdesk.void_transfer', raise_exception=True)
def void_transfer(request, transfer_id):
    transfer = get_object_or_404(CashTransfer, id=transfer_id)
    if transfer.is_void:
        messages.warning(request, 'This transfer is already voided.')
        return HttpResponseRedirect(reverse_lazy('cashtransfer-list'))
    try:
        with transaction.atomic():
            transfer.is_void = True
            transfer.save()
            bankfrom = BankBalance.objects.get(id=transfer.from_account.id)
            bankto = BankBalance.objects.get(id=transfer.to_account.id)
            if bankfrom != bankto:
                bankfrom.balance = bankfrom.balance + transfer.amount
                bankto.balance = bankto.balance - transfer.amount
                bankfrom.save()
                bankto.save()
            messages.success(request, "Transfer voided successfully.")
            return HttpResponseRedirect(reverse_lazy('cashtransfer-list'))
    except Exception as e:
        logger.exception("Error voiding transfer: %s", e)
        messages.error(request, f"Error voiding transfer: {str(e)}")
        return HttpResponseRedirect(reverse_lazy('cashtransfer-list'))


# ##################### Expenses ###################################
class ExpenseListView(OwnerListView):
    model = Expense
    template_name = 'backdesk/expense_list.html'
    context_object_name = 'expenses'
    permission_required = 'backdesk.view_expense'

    def dispatch(self, *args, **kwargs):
        return super().dispatch(*args, **kwargs)

    def get_queryset(self):
        queryset = super().get_queryset()

        start_date_str = self.request.GET.get('start_date')
        end_date_str = self.request.GET.get('end_date')

        if start_date_str and end_date_str:
            try:
                start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date()
                end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date()
                queryset = queryset.filter(created_at__gte=start_date, created_at__lte=end_date)
            except ValueError:
                pass

        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        s_date = self.request.GET.get('start_date', default=datetime.today().date().strftime('%Y-%m-%d'))
        e_date = self.request.GET.get('end_date', default=datetime.today().date().strftime('%Y-%m-%d'))
        context['start_date'] = s_date
        context['end_date'] = e_date
        return context


# Fix #2: Balance deduction happens ONLY here (signal removed below)
class ExpenseCreateView(LoginRequiredMixin, PermissionRequiredMixin, CreateView):
    model = Expense
    form_class = ExpenseForm
    template_name = 'backdesk/expense_form.html'
    permission_required = 'backdesk.add_expense'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['currency'] = Currency.objects.all()
        return context

    def form_valid(self, form):
        try:
            with transaction.atomic():
                self.object = form.save(commit=False)
                self.object.created_by = self.request.user
                self.object.save()

                bank_balance = self.object.bank_balance
                bank_balance.balance -= self.object.paid_amount
                bank_balance.save()

                return redirect('expense-list')
        except Exception as e:
            messages.error(self.request, f"Error creating expense: {e}")
            return self.form_invalid(form)


@login_required
def ConfirmVoidExpense(request, expense_id):
    obj = get_object_or_404(Expense, id=expense_id)
    context = {
        'object': obj.id
    }
    return render(request, 'backdesk/expense_confirm_void.html', context=context)


# Fix #10: Corrected decorator order
@login_required
@permission_required('backdesk.void_expense', raise_exception=True)
def void_expense(request, expense_id):
    expense = get_object_or_404(Expense, id=expense_id)
    if expense.is_void:
        messages.warning(request, 'This expense is already voided.')
        return HttpResponseRedirect(reverse_lazy('expense-list'))

    try:
        with transaction.atomic():
            expense.is_void = True
            expense.save()

            bank_balance = expense.bank_balance
            bank_balance.balance += expense.paid_amount
            bank_balance.save()
            messages.success(request, 'Expense Voided Successfully.')
            return HttpResponseRedirect(reverse_lazy('expense-list'))

    except Exception as e:
        logger.exception("Error voiding expense: %s", e)
        messages.error(request, f"Error voiding expense: {e}")
        return HttpResponseRedirect(reverse_lazy('expense-list'))


class ExpenseDetailView(OwnerDetailView):
    model = Expense
    template_name = 'backdesk/expense_detail.html'
    context_object_name = 'expense'


# Fix #2 & #7: Removed the post_save signal that was double-deducting bank balance
# and had an incorrect @login_required decorator.
# Balance deduction is now handled solely in ExpenseCreateView.form_valid().


# ##################### Payments ###################################

@login_required
@permission_required('backdesk.view_payment', raise_exception=True)
def PaymentList(request):
    agencies = Agency.objects.all()
    start_date = request.GET.get('start_date')
    end_date = request.GET.get('end_date')

    start_date = parse_date(start_date) if start_date else datetime.today()
    end_date = parse_date(end_date) if end_date else datetime.today()

    payment_list = []

    for agency in agencies:
        tickets = TicketSale.objects.filter(agency=agency).select_related('item_id', 'customer').prefetch_related(
            Prefetch('item_id__payment_set', queryset=Payment.objects.select_related('item_number'))
        )
        if start_date:
            tickets = tickets.filter(item_id__order__created_at__gte=start_date)
        if end_date:
            tickets = tickets.filter(item_id__order__created_at__lte=end_date)

        visas = Visa.objects.filter(agency=agency).select_related('item_id', 'customer').prefetch_related(
            Prefetch('item_id__payment_set', queryset=Payment.objects.select_related('item_number'))
        )
        if start_date:
            visas = visas.filter(item_id__order__created_at__gte=start_date)
        if end_date:
            visas = visas.filter(item_id__order__created_at__lte=end_date)

        others = OtherServise.objects.filter(agency=agency).select_related('item_id', 'customer').prefetch_related(
            Prefetch('item_id__payment_set', queryset=Payment.objects.select_related('item_number'))
        )
        if start_date:
            others = others.filter(item_id__order__created_at__gte=start_date)
        if end_date:
            others = others.filter(item_id__order__created_at__lte=end_date)

        agency_data = {
            'name': agency.name,
            'agency_id': agency.id,
            'deposit_balance': agency.deposit_balance,
            'tickets': tickets,
            'visas': visas,
            'others': others,
        }

        payment_list.append(agency_data)

    context = {
        'agencies': agencies,
        'payment_list': payment_list,
        'start_date': start_date,
        'end_date': end_date,
    }
    return render(request, 'backdesk/payment_list.html', context=context)


class PaymentCreateView(LoginRequiredMixin, PermissionRequiredMixin, CreateView):
    model = Payment
    form_class = PaymentForm
    template_name = 'backdesk/payment_form.html'
    permission_required = 'backdesk.add_payment'

    def get_success_url(self):
        return reverse_lazy('payments')

    def get_form_kwargs(self):
        kwargs = super(PaymentCreateView, self).get_form_kwargs()
        service = self.kwargs.get('service')
        item_id = self.kwargs.get('item')
        amount = Decimal(self.kwargs.get('value', '0'))
        agency = self.kwargs.get('agency')

        kwargs['initial']['item_number'] = item_id
        kwargs['initial']['amount'] = amount
        kwargs['initial']['agency'] = agency
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        item_id = self.kwargs.get('item')
        service = self.kwargs.get('service')

        if service == 'ticket':
            item = TicketSale.objects.get(item_id=item_id)
        elif service == 'visa':
            item = Visa.objects.get(item_id=item_id)
        elif service == 'other':
            item = OtherServise.objects.get(item_id=item_id)
        customer = item.customer
        rate = item.item_id.order.rate.rate
        context['customer_name'] = customer
        context['rate'] = rate
        from frontdesk.models import get_sales_currency
        context['sales_currency'] = get_sales_currency()
        context['currency'] = [context['sales_currency']] if context['sales_currency'] else []
        return context

    def form_valid(self, form):
        with transaction.atomic():
            obj = form.save(commit=False)
            obj.created_by = self.request.user

            payment_source = _get_payment_source_from_service(obj.item_number)

            if payment_source == 'deposit':
                agency = obj.agency
                agency.deposit_balance -= obj.amount
                agency.save(update_fields=['deposit_balance', 'updated_at'])
                AgencyDepositTransaction.objects.create(
                    agency=agency,
                    amount=-obj.amount,
                    transaction_type='debit',
                    description=f"Order payment - {obj.item_number.item_type}",
                    reference_item=obj.item_number,
                    created_by=self.request.user,
                )
                obj.bank_balance = None
            else:
                bank_balance = obj.bank_balance
                bank_balance.balance -= obj.amount
                bank_balance.save()

            obj.save()

            if obj.item_number.item_type == "TICKET":
                TicketSale.objects.filter(item_id=obj.item_number.id).update(is_paid=True)
            elif obj.item_number.item_type == "VISA":
                Visa.objects.filter(item_id=obj.item_number.id).update(is_paid=True)
            elif obj.item_number.item_type == "OTHER":
                OtherServise.objects.filter(item_id=obj.item_number.id).update(is_paid=True)

            if self.request.headers.get('x-requested-with') == 'XMLHttpRequest':
                from django.urls import reverse
                return JsonResponse({
                    'redirect_url': reverse('payments'),
                })

            return HttpResponseRedirect(self.get_success_url())


class AgencyDepositTopUpView(LoginRequiredMixin, PermissionRequiredMixin, FormView):
    """Add balance to an agency's deposit (top-up)."""
    form_class = AgencyDepositTopUpForm
    template_name = 'backdesk/agency_deposit_topup.html'
    success_url = reverse_lazy('payments')
    permission_required = 'backdesk.add_deposit'

    def get_initial(self):
        initial = super().get_initial()
        agency_id = self.kwargs.get('agency_id')
        if agency_id:
            try:
                agency = Agency.objects.get(pk=agency_id)
                initial['agency'] = agency
            except Agency.DoesNotExist:
                pass
        return initial

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        agency_id = self.kwargs.get('agency_id')
        if agency_id:
            try:
                kwargs['initial_agency'] = Agency.objects.get(pk=agency_id)
            except Agency.DoesNotExist:
                pass
        return kwargs

    def form_valid(self, form):
        agency = form.cleaned_data['agency']
        bank_balance = form.cleaned_data['bank_balance']
        amount = form.cleaned_data['amount']
        description = form.cleaned_data.get('description') or 'Deposit top-up'
        with transaction.atomic():
            bank_balance.balance -= amount
            bank_balance.save(update_fields=['balance'])
            AgencyDepositTransaction.objects.create(
                agency=agency,
                amount=amount,
                transaction_type='credit',
                description=description,
                bank_balance=bank_balance,
                created_by=self.request.user,
            )
            agency.deposit_balance += amount
            agency.save(update_fields=['deposit_balance', 'updated_at'])
        messages.success(
            self.request,
            f'Deposited {amount} to {agency.name} from bank. Agency prepaid balance: {agency.deposit_balance}.',
        )
        return redirect(self.get_success_url())


def _get_payment_source_from_service(item_number):
    """Get payment_source from the service (TicketSale/Visa/OtherServise), not from bank_balance."""
    item_type = item_number.item_type
    if item_type == "TICKET":
        item = TicketSale.objects.filter(item_id=item_number).first()
    elif item_type == "VISA":
        item = Visa.objects.filter(item_id=item_number).first()
    elif item_type == "OTHER":
        item = OtherServise.objects.filter(item_id=item_number).first()
    else:
        return None
    return item.payment_source if item else None


# Fix #8 & #10: Corrected decorator order, fixed messages.success -> messages.error
@login_required
@permission_required('backdesk.void_payment', raise_exception=True)
def void_payment(request, payment_id):
    payment = get_object_or_404(Payment, id=payment_id)

    if payment.status == 'voided':
        messages.warning(request, 'This payment is already voided.')
        return HttpResponseRedirect(reverse_lazy('payments'))

    if payment.status == 'paid':
        try:
            with transaction.atomic():
                payment.status = 'voided'
                payment.save()
                TransactionHistory.objects.create(payment=payment, status='voided')

                if payment.item_number.item_type == "TICKET":
                    TicketSale.objects.filter(item_id=payment.item_number.id).update(is_paid=False)
                if payment.item_number.item_type == "VISA":
                    Visa.objects.filter(item_id=payment.item_number.id).update(is_paid=False)
                if payment.item_number.item_type == "OTHER":
                    OtherServise.objects.filter(item_id=payment.item_number.id).update(is_paid=False)

                payment_source = _get_payment_source_from_service(payment.item_number)

                if payment_source == 'deposit':
                    agency = payment.agency
                    agency.deposit_balance += payment.amount
                    agency.save(update_fields=['deposit_balance', 'updated_at'])
                elif payment.bank_balance:
                    bank_balance = payment.bank_balance
                    bank_balance.balance += payment.amount
                    bank_balance.save()

                messages.success(request, 'Payment Voided Successfully.')
                return HttpResponseRedirect(reverse_lazy('payments'))
        except Exception as e:
            logger.exception("Error voiding payment: %s", e)
            messages.error(request, f"Error voiding payment: {e}")
            return HttpResponseRedirect(reverse_lazy('payments'))


@login_required
@permission_required('backdesk.view_bankbalance', raise_exception=True)
def get_bankbalance(request, pk):
    a = get_object_or_404(Currency, id=pk)
    data = BankBalance.objects.filter(currency=a)
    cr = {}

    for c in data:
        cr[str(c.bank)] = c.id

    return JsonResponse(cr)


# ##################### Deposits ###################################
class DepositListView(OwnerListView):
    model = Deposit
    template_name = 'backdesk/deposit_list.html'
    context_object_name = 'deposits'
    permission_required = 'backdesk.view_deposit'

    def dispatch(self, *args, **kwargs):
        return super().dispatch(*args, **kwargs)

    def get_queryset(self):
        queryset = super().get_queryset()

        start_date_str = self.request.GET.get('start_date')
        end_date_str = self.request.GET.get('end_date')

        if start_date_str and end_date_str:
            try:
                start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date()
                end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date()
                queryset = queryset.filter(created_at__gte=start_date, created_at__lte=end_date)
            except ValueError:
                pass

        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        s_date = self.request.GET.get('start_date', default=datetime.today().date().strftime('%Y-%m-%d'))
        e_date = self.request.GET.get('end_date', default=datetime.today().date().strftime('%Y-%m-%d'))
        context['start_date'] = s_date
        context['end_date'] = e_date
        return context


class DepositCreateView(SuccessMessageMixin, PermissionRequiredMixin, OwnerCreateView):
    model = Deposit
    form_class = DepositForm
    template_name = 'backdesk/deposit_form.html'
    success_message = "Deposit Created Successfully!"
    permission_required = 'backdesk.add_deposit'

    def get_success_url(self):
        return reverse_lazy('deposit-list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['currency'] = Currency.objects.all()
        return context

    def form_valid(self, form):
        with transaction.atomic():
            self.object = form.save(commit=False)
            self.object.created_by = self.request.user
            self.object.save()

            bank_balance = self.object.bank_balance
            bank_balance.balance += self.object.amount
            bank_balance.save()

            return super().form_valid(form)


# Fix #10: Corrected decorator order
@login_required
@permission_required('backdesk.void_deposit', raise_exception=True)
def void_deposit(request, deposit_id):
    deposit = get_object_or_404(Deposit, id=deposit_id)
    if deposit.is_void:
        messages.warning(request, 'This deposit is already voided.')
        return HttpResponseRedirect(reverse_lazy('deposit-list'))
    try:
        with transaction.atomic():
            deposit.is_void = True
            deposit.save()

            bank_balance = deposit.bank_balance
            bank_balance.balance -= deposit.amount
            bank_balance.save()
            messages.success(request, 'Deposit voided successfully.')
            return HttpResponseRedirect(reverse_lazy('deposit-list'))

    except Exception as e:
        logger.exception("Error voiding deposit: %s", e)
        messages.error(request, f"Error voiding deposit: {e}")
        return HttpResponseRedirect(reverse_lazy('deposit-list'))


class DepositDetailView(OwnerDetailView):
    model = Deposit
    template_name = 'backdesk/deposit_detail.html'
    context_object_name = 'deposit'


class AgencyDetailView(LoginRequiredMixin, PermissionRequiredMixin, DetailView):
    """Agency detail page listing all deposit transactions with option to void credits."""
    model = Agency
    template_name = 'backdesk/agency_detail.html'
    context_object_name = 'agency'
    permission_required = 'frontdesk.view_agency'

    def get_queryset(self):
        return Agency.objects.prefetch_related(
            'deposit_transactions__reference_item',
            'deposit_transactions__reference_item__order',
            'deposit_transactions__created_by',
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        agency = self.object
        transactions = list(
            agency.deposit_transactions.select_related(
                'reference_item', 'reference_item__order', 'created_by'
            ).order_by('-created_at')
        )
        item_ids = [txn.reference_item_id for txn in transactions if txn.reference_item_id]
        payment_invoices = {}
        if item_ids:
            for p in Payment.objects.filter(
                item_number_id__in=item_ids,
                description__startswith='From agency deposit',
            ).values('item_number_id', 'invoice_number'):
                payment_invoices[p['item_number_id']] = p.get('invoice_number') or ''
        context['transactions'] = [
            {'txn': txn, 'payment_invoice': payment_invoices.get(txn.reference_item_id, '') if txn.reference_item_id else ''}
            for txn in transactions
        ]
        context['can_void_agency_deposit'] = self.request.user.has_perm(
            'frontdesk.void_agencydeposittransaction'
        )
        return context


@login_required
@permission_required('frontdesk.void_agencydeposittransaction', raise_exception=True)
def void_agency_deposit(request, transaction_id):
    """Void an agency deposit top-up (credit). Reverses the agency's deposit balance."""
    txn = get_object_or_404(AgencyDepositTransaction, id=transaction_id)
    if txn.transaction_type != 'credit':
        messages.error(request, 'Only deposit top-ups (credits) can be voided.')
        return _redirect_after_void(request, txn.agency_id)
    if txn.is_void:
        messages.warning(request, 'This deposit is already voided.')
        return _redirect_after_void(request, txn.agency_id)
    try:
        with transaction.atomic():
            txn.is_void = True
            txn.save(update_fields=['is_void'])
            agency = txn.agency
            agency.deposit_balance -= txn.amount
            agency.save(update_fields=['deposit_balance', 'updated_at'])
            if txn.bank_balance_id:
                bank_balance = txn.bank_balance
                bank_balance.balance += txn.amount
                bank_balance.save(update_fields=['balance'])
        messages.success(request, f'Agency deposit top-up of {txn.amount} voided. {agency.name} balance adjusted.')
        return _redirect_after_void(request, agency.id)
    except Exception as e:
        logger.exception("Error voiding agency deposit: %s", e)
        messages.error(request, f"Error voiding agency deposit: {e}")
        return _redirect_after_void(request, txn.agency_id)


def _redirect_after_void(request, agency_id):
    """Redirect to agency detail page, or next URL if provided."""
    next_url = request.GET.get('next')
    if next_url:
        return redirect(next_url)
    return redirect(reverse('agency-detail', kwargs={'pk': agency_id}))


@login_required
@permission_required('backdesk.add_bankbalance', raise_exception=True)
def create_bank_and_balance(request):
    BankBalanceFormSet = modelformset_factory(BankBalance, form=BankBalanceForm, extra=1)

    if request.method == 'POST':
        bank_account_form = BankAccountForm(request.POST)
        balance_formset = BankBalanceFormSet(request.POST)
        with transaction.atomic():
            if bank_account_form.is_valid() and balance_formset.is_valid():
                bank_account = bank_account_form.save()
                for balance_form in balance_formset:
                    balance = balance_form.save(commit=False)
                    balance.bank = bank_account
                    balance.created_by = request.user
                    balance.save()
                messages.success(request, "Bank Balance Created Successfully.")
            return redirect('bankbalance-list')

    else:
        bank_account_form = BankAccountForm()
        balance_formset = BankBalanceFormSet(queryset=BankBalance.objects.none())

    return render(request, 'backdesk/create_bank_and_balance.html', {
        'bank_account_form': bank_account_form,
        'balance_formset': balance_formset,
    })


class BankBalanceListView(OwnerListView):
    model = BankBalance
    template_name = 'backdesk/bankbalance_list.html'
    context_object_name = 'bankbalance_list'
    permission_required = 'backdesk.view_bankbalance'


class ExpenseTypeListView(OwnerListView):
    model = ExpenseType
    template_name = 'backdesk/expense_type_list.html'
    context_object_name = 'expensetype_list'


class ExpenseTypeCreateView(SuccessMessageMixin, OwnerCreateView):
    model = ExpenseType
    template_name = 'backdesk/expense_type_form.html'
    form_class = ExpenseTypeForm
    success_url = reverse_lazy('expense-type-list')
    success_message = "%(name)s Created Successfully !"


class ExpenseTypeUpdateView(SuccessMessageMixin, OwnerUpdateView):
    model = ExpenseType
    template_name = 'backdesk/expense_type_update_form.html'
    form_class = ExpenseTypeForm
    success_url = reverse_lazy('expense-type-list')
    context_object_name = 'expensetype'
    success_message = "%(name)s Updated Successfully !"


class ExpenseTypeDeleteView(SuccessMessageMixin, OwnerDeleteView):
    model = ExpenseType
    template_name = 'backdesk/expense_type_confirm_delete.html'
    context_object_name = 'expensetype'
    success_url = reverse_lazy('expense-type-list')
    success_message = "ExpenseType Deleted Successfully !"


# ########################## Currency Exchange ################################
class CurrencyExchangeListView(PermissionRequiredMixin, ListView):
    model = CurrencyExchange
    template_name = 'backdesk/currency_exchange_list.html'
    context_object_name = 'exchanges'
    permission_required = 'backdesk.view_currencyexchange'

    def get_queryset(self):
        queryset = super().get_queryset()
        start_date = self.request.GET.get('start_date')
        end_date = self.request.GET.get('end_date')

        if start_date and end_date:
            queryset = queryset.filter(created_at__range=[start_date, end_date])
        return queryset


# Fix #6: from_balance should be SUBTRACTED (selling that currency), not added
class CurrencyExchangeCreateView(SuccessMessageMixin, PermissionRequiredMixin, CreateView):
    model = CurrencyExchange
    form_class = CurrencyExchangeForm
    template_name = 'backdesk/currency_exchange_form.html'
    success_url = reverse_lazy('currency-exchange-list')
    permission_required = 'backdesk.add_currencyexchange'
    success_message = "Currency Exchange completed successfully!"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['currencies'] = Currency.objects.all()
        return context

    def form_valid(self, form):
        with transaction.atomic():
            exchange = form.save(commit=False)
            exchange.created_by = self.request.user

            from_balance = exchange.from_bank_balance
            to_balance = exchange.to_bank_balance

            from_balance.balance -= exchange.amount
            to_balance.balance += exchange.exchanged_amount

            from_balance.save()
            to_balance.save()
            exchange.save()

            return super().form_valid(form)


class CurrencyExchangeDetailView(PermissionRequiredMixin, DetailView):
    model = CurrencyExchange
    template_name = 'backdesk/currency_exchange_detail.html'
    context_object_name = 'exchange'
    permission_required = 'backdesk.view_currencyexchange'


# Fix #6 & #10: Corrected void to match new create direction, fixed decorator order
@login_required
@permission_required('backdesk.void_exchange', raise_exception=True)
def void_exchange(request, pk):
    exchange = get_object_or_404(CurrencyExchange, pk=pk)
    if not exchange.is_void:
        with transaction.atomic():
            from_balance = exchange.from_bank_balance
            to_balance = exchange.to_bank_balance

            from_balance.balance += exchange.amount
            to_balance.balance -= exchange.exchanged_amount

            from_balance.save()
            to_balance.save()

            exchange.is_void = True
            exchange.save()

            messages.success(request, "Exchange voided successfully!")
    return redirect('currency-exchange-list')


@login_required
@permission_required('backdesk.view_bankbalance', raise_exception=True)
def get_bank_balances(request, currency_id):
    bank_balances = BankBalance.objects.filter(currency_id=currency_id)
    data = {balance.bank.name: balance.id for balance in bank_balances}
    return JsonResponse(data)


# ############################# Loans & Borrowings ###################

class LoanTransactionListView(PermissionRequiredMixin, ListView):
    model = LoanTransaction
    template_name = 'backdesk/loan_transaction_list.html'
    context_object_name = 'loans'
    permission_required = 'backdesk.view_loantransaction'

    def get_queryset(self):
        queryset = super().get_queryset()
        start_date = self.request.GET.get('start_date')
        end_date = self.request.GET.get('end_date')

        if start_date and end_date:
            queryset = queryset.filter(created_at__range=[start_date, end_date])
        return queryset


class LoanTransactionCreateView(SuccessMessageMixin, PermissionRequiredMixin, CreateView):
    model = LoanTransaction
    form_class = LoanTransactionForm
    template_name = 'backdesk/loan_transaction_form.html'
    permission_required = 'backdesk.add_loantransaction'
    success_message = "Loan transaction recorded successfully!"

    def get_success_url(self):
        return reverse_lazy('loan-transaction-list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['currencies'] = Currency.objects.all()
        return context

    def form_valid(self, form):
        with transaction.atomic():
            loan = form.save(commit=False)
            loan.created_by = self.request.user

            bank_balance = loan.bank_balance
            if loan.transaction_type == 'BORROWING':
                bank_balance.balance += loan.amount
            else:  # LENDING
                bank_balance.balance -= loan.amount

            bank_balance.save()
            loan.save()

            return super().form_valid(form)


class LoanTransactionDetailView(PermissionRequiredMixin, DetailView):
    model = LoanTransaction
    template_name = 'backdesk/loan_transaction_detail.html'
    context_object_name = 'loan'
    permission_required = 'backdesk.view_loantransaction'


# Fix #10: Corrected decorator order
@login_required
@permission_required('backdesk.void_loan', raise_exception=True)
def void_loan_transaction(request, pk):
    loan = get_object_or_404(LoanTransaction, pk=pk)
    if not loan.is_void:
        with transaction.atomic():
            bank_balance = loan.bank_balance
            if loan.transaction_type == 'BORROWING':
                bank_balance.balance -= loan.amount
            else:  # LENDING
                bank_balance.balance += loan.amount

            bank_balance.save()
            loan.is_void = True
            loan.save()

            messages.success(request, "Loan transaction voided successfully!")
    return redirect('loan-transaction-list')
