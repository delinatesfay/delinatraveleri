import datetime
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db import transaction
from django.db.models import Sum, F, Count, DateField, FloatField, Case, When, DecimalField, Q
from django.db.models.functions import TruncDate, Trunc, Coalesce
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import render, get_object_or_404
from django.urls import reverse_lazy
from django.utils import timezone

from backdesk.models import BankBalance, CurrencyExchange, Deposit, Payment, Expense, ExpenseType, LoanTransaction, PettyCashLimit
from frontdesk.models import (
    Currency,
    OrderTransaction,
    TicketSale,
    Visa,
    OtherServise,
    AgencyDepositTransaction,
    Agency,
    get_sales_currency,
)
from .models import CashJournalModel
from .owner import *

# Create a utility function for date handling
def get_date_range(request):
    start_date = request.GET.get('start_date', default=datetime.date.today().strftime('%Y-%m-%d'))
    end_date = request.GET.get('end_date', default=datetime.date.today().strftime('%Y-%m-%d'))
    
    if not start_date:
        start_date = datetime.date.today().strftime('%Y-%m-%d')
    if not end_date:
        end_date = datetime.date.today().strftime('%Y-%m-%d')

    return start_date, end_date


def _parse_report_date(date_value):
    if isinstance(date_value, datetime.date):
        return date_value
    return datetime.datetime.strptime(date_value, '%Y-%m-%d').date()


def _aware_start_of_day(d):
    tz = timezone.get_current_timezone()
    return timezone.make_aware(datetime.datetime.combine(d, datetime.time.min), tz)


def filter_datetime_by_date_range(qs, field_name, start_date, end_date):
    """Inclusive calendar-date filter for DateTimeField (avoids broken MySQL CONVERT_TZ __date lookups)."""
    start = _parse_report_date(start_date)
    end = _parse_report_date(end_date)
    return qs.filter(
        **{
            f'{field_name}__gte': _aware_start_of_day(start),
            f'{field_name}__lt': _aware_start_of_day(end + timedelta(days=1)),
        }
    )


def filter_datetime_as_of_date(qs, field_name, as_of_date):
    """Include all rows on or before as_of_date (inclusive)."""
    d = _parse_report_date(as_of_date)
    return qs.filter(**{f'{field_name}__lt': _aware_start_of_day(d + timedelta(days=1))})


def get_currencies():
    """Get the two reporting currencies used for CashJournal/Expenses/PettyCash.

    By default uses ['Nakfa', 'Dollar'], but can be overridden via
    settings.REPORT_BASE_CURRENCIES = ['CurrencyName1', 'CurrencyName2'].
    """
    names = getattr(settings, 'REPORT_BASE_CURRENCIES', ['Nakfa', 'Dollar'])
    if not isinstance(names, (list, tuple)) or len(names) != 2:
        names = ['Nakfa', 'Dollar']
    try:
        c1 = Currency.objects.get(name=names[0])
        c2 = Currency.objects.get(name=names[1])
        # Keep existing callers working by returning keys 'nkf' and 'dollar'
        return {'nkf': c1, 'dollar': c2}
    except Currency.DoesNotExist:
        return None


def _agency_deposit_credit_filter(currency):
    """Q filter for agency deposit top-ups (cash out) in a reporting currency."""
    sales_currency = get_sales_currency()
    filters = Q(bank_balance__currency=currency)
    if sales_currency and currency.id == sales_currency.id:
        filters |= Q(bank_balance__isnull=True)
    return filters


def agency_deposit_credit_qs(currency, start_date=None, end_date=None, as_of_date=None):
    """Agency deposit top-ups: cash leaves the bank to prepaid agency/airline balance."""
    qs = AgencyDepositTransaction.objects.filter(
        transaction_type='credit',
        is_void=False,
    ).select_related('agency', 'bank_balance', 'bank_balance__bank')
    if as_of_date is not None:
        qs = filter_datetime_as_of_date(qs, 'created_at', as_of_date)
    elif start_date is not None and end_date is not None:
        qs = filter_datetime_by_date_range(qs, 'created_at', start_date, end_date)
    return qs.filter(_agency_deposit_credit_filter(currency))


def sum_agency_deposit_credits(currency, start_date=None, end_date=None, as_of_date=None):
    return agency_deposit_credit_qs(
        currency, start_date=start_date, end_date=end_date, as_of_date=as_of_date
    ).aggregate(total=Sum('amount'))['total'] or Decimal('0')

# Create a service function for calculating sales summaries
def calculate_sales_summary(queryset):
    """Totals exclude voided items and items on voided orders (still listed in the report)."""
    active = queryset.filter(is_void=False).exclude(item_id__order__status='3')
    result = active.aggregate(
        value_sum=Coalesce(Sum('value'), Decimal('0'), output_field=DecimalField(max_digits=20, decimal_places=2)),
        payment_sum=Coalesce(Sum('payment'), Decimal('0'), output_field=DecimalField(max_digits=20, decimal_places=2)),
    )
    value_sum = result['value_sum']
    payment_sum = result['payment_sum']
    return [value_sum, payment_sum, payment_sum - value_sum]

@login_required()
@permission_required('report.view_sales', raise_exception=True)
def sales(request):
    # Get date range
    start_date = request.GET.get('start_date', default=datetime.date.today().strftime('%Y-%m-%d'))
    end_date = request.GET.get('end_date', default=datetime.date.today().strftime('%Y-%m-%d'))

    if not start_date:
        start_date = datetime.date.today().strftime('%Y-%m-%d')
    if not end_date:
        end_date = datetime.date.today().strftime('%Y-%m-%d')
    
    tickets = TicketSale.objects.select_related(
        'customer', 'agency', 'item_id__order__agent', 'item_id__order__created_by',
    ).filter(
        item_id__order__created_at__gte=start_date,
        item_id__order__created_at__lte=end_date,
    )
    visas = Visa.objects.select_related(
        'customer', 'agency', 'item_id__order__agent', 'item_id__order__created_by',
    ).filter(
        item_id__order__created_at__gte=start_date,
        item_id__order__created_at__lte=end_date,
    )
    others = OtherServise.objects.select_related(
        'customer', 'agency', 'item_id__order__agent', 'item_id__order__created_by',
    ).filter(
        item_id__order__created_at__gte=start_date,
        item_id__order__created_at__lte=end_date,
    )

    # Calculate summaries
    ticket_sum = calculate_sales_summary(tickets)
    visa_sum = calculate_sales_summary(visas)
    other_sum = calculate_sales_summary(others)
    
    # Calculate total summary
    summary_sum = [
        sum(x[0] for x in [ticket_sum, visa_sum, other_sum]),
        sum(x[1] for x in [ticket_sum, visa_sum, other_sum]),
        sum(x[2] for x in [ticket_sum, visa_sum, other_sum]),
    ]

    context = {
        'start_date': start_date,
        'end_date': end_date,
        'tickets': tickets,
        'visas': visas,
        'others': others,
        'ticket_sum': ticket_sum,
        'visa_sum': visa_sum,
        'other_sum': other_sum,
        'summary_sum': summary_sum,
    }

    return render(request, 'report/sales.html', context)

@login_required()
@permission_required('report.view_cash_journal', raise_exception=True)
def CashJournal(request):
    start_date, end_date = get_date_range(request)
    
    # Get currencies with error handling
    currencies = get_currencies()
    if not currencies:
        messages.error(request, "Required currencies (Nakfa/Dollar) not found in system.")
        return render(request, 'report/cash_journal.html', {
            'start_date': start_date,
            'end_date': end_date,
            'error': 'Currency not found'
        })

    # Get previous day balances
    prev_date = datetime.datetime.strptime(start_date, '%Y-%m-%d').date() - timedelta(days=1)
    opening_balances = {}
    for currency_key, currency in currencies.items():
        # Calculate opening balance
        order_collections = OrderTransaction.objects.filter(
            created_at__lte=prev_date,
            currency=currency,
            isvoid=False
        ).aggregate(total=Sum('amount'))['total'] or Decimal('0')
        
        deposit_collections = Deposit.objects.filter(
            created_at__lte=prev_date,
            bank_balance__currency=currency,
            is_void=False
        ).aggregate(total=Sum('amount'))['total'] or Decimal('0')

        agency_deposit_topups = sum_agency_deposit_credits(currency, as_of_date=prev_date)

        payment_paid = Payment.objects.filter(
            created_at__lte=prev_date,
            bank_balance__currency=currency,
            status='paid'
        ).aggregate(total=Sum('amount'))['total'] or Decimal('0')
        
        expense_paid = Expense.objects.filter(
            created_at__lte=prev_date,
            bank_balance__currency=currency,
            is_void=False
        ).aggregate(total=Sum('paid_amount'))['total'] or Decimal('0')

        loan_borrowing_opening = LoanTransaction.objects.filter(
            created_at__lte=prev_date,
            bank_balance__currency=currency,
            transaction_type='BORROWING',
            is_void=False,
        ).aggregate(total=Sum('amount'))['total'] or Decimal('0')

        loan_lending_opening = LoanTransaction.objects.filter(
            created_at__lte=prev_date,
            bank_balance__currency=currency,
            transaction_type='LENDING',
            is_void=False,
        ).aggregate(total=Sum('amount'))['total'] or Decimal('0')

        exchange_in_opening = CurrencyExchange.objects.filter(
            created_at__lte=prev_date,
            to_bank_balance__currency=currency,
            is_void=False,
        ).aggregate(total=Sum('exchanged_amount'))['total'] or Decimal('0')

        exchange_out_opening = CurrencyExchange.objects.filter(
            created_at__lte=prev_date,
            from_bank_balance__currency=currency,
            is_void=False,
        ).aggregate(total=Sum('amount'))['total'] or Decimal('0')

        prev_collections = (
            order_collections + deposit_collections
            + loan_borrowing_opening + exchange_in_opening
        )
        prev_payments = (
            payment_paid + expense_paid + loan_lending_opening + exchange_out_opening
            + agency_deposit_topups
        )

        opening_balances[currency_key] = prev_collections - prev_payments

    currency_nkf = currencies['nkf']
    currency_dollar = currencies['dollar']

    order_trans = OrderTransaction.objects.filter(
        created_at__gte=start_date, created_at__lte=end_date, isvoid=False
    ).order_by('-created_at')
    order_trans_nkf = order_trans.filter(currency=currency_nkf)
    order_trans_dollar = order_trans.filter(currency=currency_dollar)

    deposit_trans = Deposit.objects.filter(
        created_at__gte=start_date, created_at__lte=end_date, is_void=False
    ).order_by('-created_at')
    deposit_trans_nkf = deposit_trans.filter(bank_balance__currency=currency_nkf)
    deposit_trans_dollar = deposit_trans.filter(bank_balance__currency=currency_dollar)

    payment_trans = Payment.objects.filter(
        status='paid', created_at__gte=start_date, created_at__lte=end_date
    ).order_by('-created_at')
    paid_trans_nkf = payment_trans.filter(bank_balance__currency=currency_nkf)
    paid_trans_dollar = payment_trans.filter(bank_balance__currency=currency_dollar)

    expences_trans = Expense.objects.filter(
        created_at__gte=start_date, created_at__lte=end_date, is_void=False
    ).order_by('-created_at')
    expence_trans_nkf = expences_trans.filter(bank_balance__currency=currency_nkf)
    expence_trans_dollar = expences_trans.filter(bank_balance__currency=currency_dollar)

    loan_trans = LoanTransaction.objects.filter(
        created_at__gte=start_date, created_at__lte=end_date, is_void=False
    ).order_by('-created_at')
    loan_trans_nkf = loan_trans.filter(bank_balance__currency=currency_nkf)
    loan_trans_dollar = loan_trans.filter(bank_balance__currency=currency_dollar)

    exchange_trans = CurrencyExchange.objects.filter(
        created_at__gte=start_date, created_at__lte=end_date, is_void=False
    ).order_by('-created_at')

    # Helper to get bank/account name for order transactions (no longer have job_order; use currency)
    def get_bank_name_for_order_trans(order_trans):
        bb = BankBalance.objects.filter(currency=order_trans.currency).first()
        if bb and getattr(bb, "bank", None):
            return bb.bank.name
        return ""

    def get_bank_name_from_balance(obj_with_balance):
        bb = getattr(obj_with_balance, "bank_balance", None)
        if bb and getattr(bb, "bank", None):
            return bb.bank.name
        return ""

    def get_bank_name_from_bb(bb):
        if bb and getattr(bb, "bank", None):
            return bb.bank.name
        return ""

    # Order transactions (cash collections)
    order_nkf = [
        CashJournalModel(
            name=obj.order,
            trans_date=obj.created_at,
            reciept_num=getattr(obj, "invoice_number", "") or "",
            collected=obj.amount,
            bank=get_bank_name_for_order_trans(obj),
        )
        for obj in order_trans_nkf
    ]
    order_dollar = [
        CashJournalModel(
            name=obj.order,
            trans_date=obj.created_at,
            reciept_num=getattr(obj, "invoice_number", "") or "",
            collected=obj.amount,
            bank=get_bank_name_for_order_trans(obj),
        )
        for obj in order_trans_dollar
    ]

    # Deposits (cash in)
    deposit_nkf = [
        CashJournalModel(
            name=f"Deposit - {obj.purpose}",
            trans_date=obj.created_at,
            voucher_num=getattr(obj, "invoice_number", "") or "",
            collected=obj.amount,
            bank=get_bank_name_from_balance(obj),
        )
        for obj in deposit_trans_nkf
    ]
    deposit_dollar = [
        CashJournalModel(
            name=f"Deposit - {obj.purpose}",
            trans_date=obj.created_at,
            voucher_num=getattr(obj, "invoice_number", "") or "",
            collected=obj.amount,
            bank=get_bank_name_from_balance(obj),
        )
        for obj in deposit_trans_dollar
    ]

    # Agency prepaid deposits (cash out — bank debited to fund agency/airline prepaid balance)
    def _agency_deposit_entry(obj):
        bb = getattr(obj, 'bank_balance', None)
        bank_name = bb.bank.name if bb and getattr(bb, 'bank', None) else ""
        return CashJournalModel(
            name=f"Agency deposit - {obj.agency}",
            trans_date=obj.created_at.date(),
            voucher_num=(obj.description or "")[:50],
            paid=obj.amount,
            bank=bank_name,
        )

    agency_deposit_nkf = [
        _agency_deposit_entry(obj)
        for obj in agency_deposit_credit_qs(currency_nkf, start_date, end_date).order_by('-created_at')
    ]
    agency_deposit_dollar = [
        _agency_deposit_entry(obj)
        for obj in agency_deposit_credit_qs(currency_dollar, start_date, end_date).order_by('-created_at')
    ]

    # Payments (cash out)
    payment_nkf = [
        CashJournalModel(
            name=obj.agency,
            trans_date=obj.created_at,
            voucher_num=getattr(obj, "invoice_number", "") or "",
            paid=obj.amount,
            bank=get_bank_name_from_balance(obj),
        )
        for obj in paid_trans_nkf
    ]
    payment_dollar = [
        CashJournalModel(
            name=obj.agency,
            trans_date=obj.created_at,
            voucher_num=getattr(obj, "invoice_number", "") or "",
            paid=obj.amount,
            bank=get_bank_name_from_balance(obj),
        )
        for obj in paid_trans_dollar
    ]

    # Expenses (cash out)
    expence_nkf = [
        CashJournalModel(
            name=obj.name,
            trans_date=obj.created_at,
            paid=obj.paid_amount,
            bank=get_bank_name_from_balance(obj),
        )
        for obj in expence_trans_nkf
    ]
    expence_dollar = [
        CashJournalModel(
            name=obj.name,
            trans_date=obj.created_at,
            paid=obj.paid_amount,
            bank=get_bank_name_from_balance(obj),
        )
        for obj in expence_trans_dollar
    ]

    # Loans: BORROWING = cash in (collected), LENDING = cash out (paid)
    def _loan_entry(obj):
        is_borrow = obj.transaction_type == 'BORROWING'
        return CashJournalModel(
            name=obj.name,
            trans_date=obj.created_at,
            voucher_num=getattr(obj, "invoice_number", "") or "",
            collected=obj.amount if is_borrow else "",
            paid=obj.amount if not is_borrow else "",
            bank=get_bank_name_from_balance(obj),
        )

    loan_nkf = [_loan_entry(obj) for obj in loan_trans_nkf]
    loan_dollar = [_loan_entry(obj) for obj in loan_trans_dollar]

    # Currency exchanges: leaving this currency = paid; arriving into this currency = collected
    exchange_out_nkf = [
        CashJournalModel(
            name=f"Fx Exchange - {obj.name}",
            trans_date=obj.created_at,
            paid=obj.amount,
            bank=get_bank_name_from_bb(obj.from_bank_balance),
        )
        for obj in exchange_trans.filter(from_bank_balance__currency=currency_nkf)
    ]
    exchange_in_nkf = [
        CashJournalModel(
            name=f"Fx Exchange - {obj.name}",
            trans_date=obj.created_at,
            collected=obj.exchanged_amount,
            bank=get_bank_name_from_bb(obj.to_bank_balance),
        )
        for obj in exchange_trans.filter(to_bank_balance__currency=currency_nkf)
    ]
    exchange_out_dollar = [
        CashJournalModel(
            name=f"Fx Exchange - {obj.name}",
            trans_date=obj.created_at,
            paid=obj.amount,
            bank=get_bank_name_from_bb(obj.from_bank_balance),
        )
        for obj in exchange_trans.filter(from_bank_balance__currency=currency_dollar)
    ]
    exchange_in_dollar = [
        CashJournalModel(
            name=f"Fx Exchange - {obj.name}",
            trans_date=obj.created_at,
            collected=obj.exchanged_amount,
            bank=get_bank_name_from_bb(obj.to_bank_balance),
        )
        for obj in exchange_trans.filter(to_bank_balance__currency=currency_dollar)
    ]

    # Loan lists are mixed (some collected, some paid); split before calling getSum
    loan_borrow_nkf = [x for x in loan_nkf if x.collected not in ("", None)]
    loan_lend_nkf = [x for x in loan_nkf if x.paid not in ("", None)]
    loan_borrow_dollar = [x for x in loan_dollar if x.collected not in ("", None)]
    loan_lend_dollar = [x for x in loan_dollar if x.paid not in ("", None)]

    total_paid_nkf = (
        CashJournalModel.getSum(payment_nkf)
        + CashJournalModel.getSum(expence_nkf)
        + CashJournalModel.getSum(loan_lend_nkf)
        + CashJournalModel.getSum(exchange_out_nkf)
        + CashJournalModel.getSum(agency_deposit_nkf)
    )
    total_paid_dollar = (
        CashJournalModel.getSum(payment_dollar)
        + CashJournalModel.getSum(expence_dollar)
        + CashJournalModel.getSum(loan_lend_dollar)
        + CashJournalModel.getSum(exchange_out_dollar)
        + CashJournalModel.getSum(agency_deposit_dollar)
    )

    total_collected_nkf = (
        CashJournalModel.getSum(order_nkf)
        + CashJournalModel.getSum(deposit_nkf)
        + CashJournalModel.getSum(loan_borrow_nkf)
        + CashJournalModel.getSum(exchange_in_nkf)
    )
    total_collected_dollar = (
        CashJournalModel.getSum(order_dollar)
        + CashJournalModel.getSum(deposit_dollar)
        + CashJournalModel.getSum(loan_borrow_dollar)
        + CashJournalModel.getSum(exchange_in_dollar)
    )

    nkf = CashJournalModel.sortList(
        order_nkf + deposit_nkf
        + loan_nkf + exchange_in_nkf + exchange_out_nkf
        + payment_nkf + expence_nkf + agency_deposit_nkf
    )
    dollar = CashJournalModel.sortList(
        order_dollar + deposit_dollar
        + loan_dollar + exchange_in_dollar + exchange_out_dollar
        + payment_dollar + expence_dollar + agency_deposit_dollar
    )

    def apply_running_balance(entries, opening_balance):
        balance = Decimal(str(opening_balance))
        for e in entries:
            collected = Decimal(str(e.collected or 0))
            paid = Decimal(str(e.paid or 0))
            balance += collected - paid
            e.balance = balance

    apply_running_balance(nkf, opening_balances['nkf'])
    apply_running_balance(dollar, opening_balances['dollar'])
    context = {
        'start_date': start_date,
        'end_date': end_date,

        'deposit_trans_nkf': deposit_trans_nkf,
        'deposit_trans_dollar': deposit_trans_dollar,
        'total_collected_nkf': total_collected_nkf,
        'total_collected_dollar': total_collected_dollar,

        'total_paid_nkf': total_paid_nkf,
        'total_paid_dollar': total_paid_dollar,

        'nkf': nkf,
        'dollar': dollar,
        'opening_balances': {
            'nkf': opening_balances['nkf'],
            'dollar': opening_balances['dollar']
        },
        'closing_balances': {
            'nkf': Decimal(str(opening_balances['nkf'])) + total_collected_nkf - total_paid_nkf,
            'dollar': Decimal(str(opening_balances['dollar'])) + total_collected_dollar - total_paid_dollar,
        }
    }

    return render(request, 'report/cash_journal.html', context)

@login_required()
@permission_required('report.view_date_report', raise_exception=True)
def DateReport(request):
    start_date, end_date = get_date_range(request)

    currencies = Currency.objects.all()
    final_report = {}
    summary_total = {}

    _DECIMAL_FIELD = DecimalField(max_digits=20, decimal_places=2)

    start_dt = datetime.datetime.strptime(start_date, '%Y-%m-%d').date()
    end_dt = datetime.datetime.strptime(end_date, '%Y-%m-%d').date()

    # Build the full date range once
    date_range = []
    d = start_dt
    while d <= end_dt:
        date_range.append(d)
        d += timedelta(days=1)

    for currency in currencies:
        # One aggregate query per source, grouped by date (7 queries per currency)
        def _by_date(qs_values):
            return {row['created_at']: row['total'] for row in qs_values}

        orders_by_date = _by_date(
            OrderTransaction.objects.filter(
                created_at__gte=start_date, created_at__lte=end_date,
                currency=currency, isvoid=False,
            ).values('created_at').annotate(
                total=Coalesce(Sum('amount'), Decimal('0'), output_field=_DECIMAL_FIELD)
            )
        )

        deposits_by_date = _by_date(
            Deposit.objects.filter(
                created_at__gte=start_date, created_at__lte=end_date,
                bank_balance__currency=currency, is_void=False,
            ).values('created_at').annotate(
                total=Coalesce(Sum('amount'), Decimal('0'), output_field=_DECIMAL_FIELD)
            )
        )

        borrowing_by_date = _by_date(
            LoanTransaction.objects.filter(
                created_at__gte=start_date, created_at__lte=end_date,
                bank_balance__currency=currency, transaction_type='BORROWING', is_void=False,
            ).values('created_at').annotate(
                total=Coalesce(Sum('amount'), Decimal('0'), output_field=_DECIMAL_FIELD)
            )
        )

        # Agency deposit top-ups: cash out (group by local date in Python — TruncDate/CONVERT_TZ fails on MySQL)
        agency_by_date = {}
        for row in agency_deposit_credit_qs(currency, start_date, end_date):
            day = timezone.localtime(row.created_at).date()
            agency_by_date[day] = agency_by_date.get(day, Decimal('0')) + row.amount

        expenses_by_date = _by_date(
            Expense.objects.filter(
                created_at__gte=start_date, created_at__lte=end_date,
                bank_balance__currency=currency, is_void=False,
            ).values('created_at').annotate(
                total=Coalesce(Sum('paid_amount'), Decimal('0'), output_field=_DECIMAL_FIELD)
            )
        )

        payments_by_date = _by_date(
            Payment.objects.filter(
                created_at__gte=start_date, created_at__lte=end_date,
                bank_balance__currency=currency, status='paid',
            ).values('created_at').annotate(
                total=Coalesce(Sum('amount'), Decimal('0'), output_field=_DECIMAL_FIELD)
            )
        )

        loans_by_date = _by_date(
            LoanTransaction.objects.filter(
                created_at__gte=start_date, created_at__lte=end_date,
                bank_balance__currency=currency, transaction_type='LENDING', is_void=False,
            ).values('created_at').annotate(
                total=Coalesce(Sum('amount'), Decimal('0'), output_field=_DECIMAL_FIELD)
            )
        )

        # CurrencyExchange: arriving into this currency = income; leaving this currency = expense
        exchange_in_by_date = _by_date(
            CurrencyExchange.objects.filter(
                created_at__gte=start_date, created_at__lte=end_date,
                to_bank_balance__currency=currency, is_void=False,
            ).values('created_at').annotate(
                total=Coalesce(Sum('exchanged_amount'), Decimal('0'), output_field=_DECIMAL_FIELD)
            )
        )
        exchange_out_by_date = _by_date(
            CurrencyExchange.objects.filter(
                created_at__gte=start_date, created_at__lte=end_date,
                from_bank_balance__currency=currency, is_void=False,
            ).values('created_at').annotate(
                total=Coalesce(Sum('amount'), Decimal('0'), output_field=_DECIMAL_FIELD)
            )
        )

        # Build daily data from the pre-aggregated lookups
        daily_data = {}
        running_balance = Decimal('0')
        for current_date in date_range:
            z = Decimal('0')
            daily_income = (
                orders_by_date.get(current_date, z)
                + deposits_by_date.get(current_date, z)
                + borrowing_by_date.get(current_date, z)
                + exchange_in_by_date.get(current_date, z)
            )
            daily_expense = (
                expenses_by_date.get(current_date, z)
                + payments_by_date.get(current_date, z)
                + loans_by_date.get(current_date, z)
                + exchange_out_by_date.get(current_date, z)
                + agency_by_date.get(current_date, z)
            )
            net_amount = daily_income - daily_expense
            running_balance += net_amount
            daily_data[current_date] = {
                'collected': daily_income,
                'paid': daily_expense,
                'net': net_amount,
                'running_balance': running_balance,
            }

        total_income = sum(day['collected'] for day in daily_data.values())
        total_expense = sum(day['paid'] for day in daily_data.values())
        net_total = total_income - total_expense

        final_report[currency] = {
            'daily_transactions': daily_data,
            'totals': {'collected': total_income, 'paid': total_expense, 'net': net_total},
        }
        summary_total[currency.name] = {
            'income': total_income,
            'expense': total_expense,
            'net': net_total,
        }

    context = {
        'start_date': start_date,
        'end_date': end_date,
        'final_report': final_report,
        'summary': summary_total,
    }

    return render(request, 'report/date_report.html', context)


@login_required()
@permission_required('report.view_income_statement', raise_exception=True)
def income_statement(request):
    """
    Income statement report: Revenue (order collections) vs Expenses
    (agency payments, operating expenses, agency deposit top-ups). Per currency only (no conversion).
    """
    start_date, end_date = get_date_range(request)
    currencies = list(Currency.objects.filter(is_active=True).order_by('name'))
    sales_currency_is = get_sales_currency()

    # Revenue: order collections (sales) by currency
    revenue_by_currency = {}
    for c in currencies:
        total = OrderTransaction.objects.filter(
            created_at__gte=start_date,
            created_at__lte=end_date,
            currency=c,
            isvoid=False,
        ).aggregate(total=Coalesce(Sum('amount'), 0, output_field=DecimalField(max_digits=14, decimal_places=2)))['total']
        revenue_by_currency[c] = total or Decimal('0')

    agency_deposit_by_currency = {
        c: sum_agency_deposit_credits(c, start_date=start_date, end_date=end_date)
        for c in currencies
    }

    total_revenue_by_currency = dict(revenue_by_currency)

    # Expenses: Agency payments, operating expenses, and agency deposit top-ups by currency
    payments_by_currency = {}
    expense_by_currency = {}
    for c in currencies:
        payments_by_currency[c] = Payment.objects.filter(
            created_at__gte=start_date,
            created_at__lte=end_date,
            bank_balance__currency=c,
            status='paid',
        ).aggregate(total=Coalesce(Sum('amount'), 0, output_field=DecimalField(max_digits=14, decimal_places=2)))['total'] or Decimal('0')

        expense_by_currency[c] = Expense.objects.filter(
            created_at__gte=start_date,
            created_at__lte=end_date,
            bank_balance__currency=c,
            is_void=False,
        ).aggregate(total=Coalesce(Sum('paid_amount'), 0, output_field=DecimalField(max_digits=14, decimal_places=2)))['total'] or Decimal('0')

    # Totals per currency
    total_expense_by_currency = {
        c: payments_by_currency[c] + expense_by_currency[c] + agency_deposit_by_currency[c]
        for c in currencies
    }
    net_by_currency = {c: total_revenue_by_currency[c] - total_expense_by_currency[c] for c in currencies}

    # Expense breakdown by type (for display), per currency
    expense_types = ExpenseType.objects.all()
    expense_type_by_currency = {}  # { currency: { expense_type: amount } }
    for c in currencies:
        expense_type_by_currency[c] = {}
        for e_type in expense_types:
            amt = Expense.objects.filter(
                created_at__gte=start_date,
                created_at__lte=end_date,
                bank_balance__currency=c,
                expense_type=e_type,
                is_void=False,
            ).aggregate(total=Coalesce(Sum('paid_amount'), 0, output_field=DecimalField(max_digits=14, decimal_places=2)))['total'] or Decimal('0')
            if amt:
                expense_type_by_currency[c][e_type] = amt

    # Build table rows as (label, values_list, total_in_report) for easy template iteration
    def row_values(mapping):
        return [mapping.get(c, Decimal('0')) for c in currencies]

    def expense_type_row(e_type):
        return [expense_type_by_currency.get(c, {}).get(e_type, Decimal('0')) for c in currencies]

    table_rows = [
        ('Revenue', row_values(total_revenue_by_currency), True),
        ('Sales (order collections)', row_values(revenue_by_currency), False),
        ('Expenses', row_values(total_expense_by_currency), True),
        ('Agency payments', row_values(payments_by_currency), False),
        ('Agency deposit top-ups', row_values(agency_deposit_by_currency), False),
    ]
    for e_type in expense_types:
        table_rows.append((e_type.name, expense_type_row(e_type), False))
    table_rows.append(('Net income', row_values(net_by_currency), True))

    summary_per_currency = [
        (c, total_revenue_by_currency[c], total_expense_by_currency[c], net_by_currency[c])
        for c in currencies
    ]

    context = {
        'start_date': start_date,
        'end_date': end_date,
        'currencies': currencies,
        'revenue_by_currency': total_revenue_by_currency,
        'payments_by_currency': payments_by_currency,
        'expense_by_currency': expense_by_currency,
        'total_expense_by_currency': total_expense_by_currency,
        'net_by_currency': net_by_currency,
        'expense_types': expense_types,
        'expense_type_by_currency': expense_type_by_currency,
        'table_rows': table_rows,
        'summary_per_currency': summary_per_currency,
    }
    return render(request, 'report/income_statement.html', context)


@login_required()
@permission_required('report.view_expense', raise_exception=True)
def expenses(request):
    start_date, end_date = get_date_range(request)
    expence_type = request.GET.get('expence_type', default="")

    # Get currencies with error handling
    currencies = get_currencies()
    if not currencies:
        messages.error(request, "Required currencies (Nakfa/Dollar) not found in system.")
        return render(request, 'report/expences.html', {
            'start_date': start_date,
            'end_date': end_date,
            'error': 'Currency not found'
        })
    
    currency_nkf = currencies['nkf']
    currency_dollar = currencies['dollar']

    # Base queryset
    base_expenses = Expense.objects.filter(
        created_at__gte=start_date,
        created_at__lte=end_date,
        is_void=False
    )

    # Filter by expense type if specified
    if expence_type:
        base_expenses = base_expenses.filter(expense_type_id=int(expence_type))

    # Get expense types and their summaries
    expense_types = ExpenseType.objects.all()
    expense_summary = {}
    nkf_name = currency_nkf.name
    dollar_name = currency_dollar.name
    currency_summary = {
        nkf_name: Decimal('0'),
        dollar_name: Decimal('0'),
    }

    # Calculate summaries by expense type and currency
    for e_type in expense_types:
        type_expenses = base_expenses.filter(expense_type=e_type)

        nkf_sum = type_expenses.filter(
            bank_balance__currency=currency_nkf
        ).aggregate(total=Sum('paid_amount'))['total'] or Decimal('0')

        dollar_sum = type_expenses.filter(
            bank_balance__currency=currency_dollar
        ).aggregate(total=Sum('paid_amount'))['total'] or Decimal('0')

        expense_summary[e_type] = {
            'nkf': nkf_sum,
            'dollar': dollar_sum,
            'total_transactions': type_expenses.count()
        }

        currency_summary[nkf_name] += nkf_sum
        currency_summary[dollar_name] += dollar_sum

    # Daily totals grouped in Python (TruncDate/CONVERT_TZ unreliable on MySQL)
    daily_totals_map = {}
    for exp in base_expenses.select_related('bank_balance__currency'):
        day = exp.created_at
        if day not in daily_totals_map:
            daily_totals_map[day] = {
                'date': day,
                'nkf_total': Decimal('0'),
                'dollar_total': Decimal('0'),
                'transaction_count': 0,
            }
        row = daily_totals_map[day]
        row['transaction_count'] += 1
        if exp.bank_balance.currency_id == currency_nkf.id:
            row['nkf_total'] += exp.paid_amount
        elif exp.bank_balance.currency_id == currency_dollar.id:
            row['dollar_total'] += exp.paid_amount
    daily_totals = sorted(daily_totals_map.values(), key=lambda x: x['date'])

    context = {
        'start_date': start_date,
        'end_date': end_date,
        'expenses': base_expenses.order_by('-created_at'),
        'expense_types': expense_types,
        'expense_type': expence_type,
        'expense_summary': expense_summary,
        'currency_summary': currency_summary,
        'nkf_total': currency_summary[nkf_name],
        'dollar_total': currency_summary[dollar_name],
        'daily_totals': daily_totals,
        'currency_nkf': currency_nkf,
        'currency_dollar': currency_dollar,
    }

    return render(request, 'report/expences.html', context)


@login_required()
@permission_required('report.view_agency_deposit_report', raise_exception=True)
def agency_deposit_transactions(request):
    """Report of agency deposit transactions (credits and debits) within a date range."""
    start_date, end_date = get_date_range(request)
    agency_id = request.GET.get('agency', '')

    transactions = filter_datetime_by_date_range(
        AgencyDepositTransaction.objects.all(),
        'created_at',
        start_date,
        end_date,
    ).select_related('agency', 'reference_item', 'reference_item__order', 'created_by')

    if agency_id:
        transactions = transactions.filter(agency_id=int(agency_id))

    transactions_qs = transactions.order_by('-created_at')
    transactions = list(transactions_qs)

    # For automatic deductions: get linked Payment records (airline payments from deposit)
    item_ids = [txn.reference_item_id for txn in transactions if txn.reference_item_id]
    payment_invoices = {}
    if item_ids:
        for p in Payment.objects.filter(
            item_number_id__in=item_ids,
            description__startswith='From agency deposit',
        ).values('item_number_id', 'invoice_number'):
            payment_invoices[p['item_number_id']] = p.get('invoice_number') or ''

    # Legacy automatic deductions: Payment records "From agency deposit" without matching AgencyDepositTransaction
    deposit_payment_qs = Payment.objects.filter(
        description__startswith='From agency deposit',
        created_at__gte=start_date,
        created_at__lte=end_date,
        status__in=['paid', 'voided'],
    ).select_related('item_number', 'item_number__order', 'agency', 'created_by')
    if agency_id:
        deposit_payment_qs = deposit_payment_qs.filter(agency_id=int(agency_id))
    deposit_payments_list = list(deposit_payment_qs)
    deposit_item_ids = [p.item_number_id for p in deposit_payments_list]
    adt_item_ids = set(
        AgencyDepositTransaction.objects.filter(
            reference_item_id__in=deposit_item_ids
        ).values_list('reference_item_id', flat=True)
    )
    legacy_deposit_payments = [p for p in deposit_payments_list if p.item_number_id not in adt_item_ids]

    # Summary: total credits and debits per agency (exclude voided)
    summary_raw = transactions_qs.values('agency__name', 'agency_id').annotate(
        total_credit=Sum('amount', filter=Q(transaction_type='credit', is_void=False)),
        total_debit=Sum('amount', filter=Q(transaction_type='debit', is_void=False)),
    ).order_by('agency__name')
    summary = [
        {
            'agency__name': r['agency__name'],
            'total_credit': r['total_credit'] or Decimal('0'),
            'total_debit': r['total_debit'] or Decimal('0'),
            'net': (r['total_credit'] or Decimal('0')) + (r['total_debit'] or Decimal('0')),
        }
        for r in summary_raw
    ]

    agencies = Agency.objects.all().order_by('name')

    selected_agency = None
    if agency_id:
        try:
            selected_agency = Agency.objects.get(pk=int(agency_id))
        except (ValueError, Agency.DoesNotExist):
            pass

    # Attach payment invoice to each transaction for template
    transactions_with_invoice = [
        {
            'txn': txn,
            'payment_invoice': payment_invoices.get(txn.reference_item_id, '') if txn.reference_item_id else '',
        }
        for txn in transactions
    ]

    context = {
        'start_date': start_date,
        'end_date': end_date,
        'transactions': transactions_with_invoice,
        'legacy_deposit_payments': legacy_deposit_payments,
        'summary': summary,
        'agencies': agencies,
        'agency_id': agency_id,
        'selected_agency': selected_agency,
    }
    return render(request, 'report/agency_deposit_transactions.html', context)


@login_required()
@permission_required('report.view_pettycash', raise_exception=True)
def PettyCash(request):
    start_date, end_date = get_date_range(request)

    # Get currencies with error handling
    currencies = get_currencies()
    if not currencies:
        messages.error(request, "Required currencies (Nakfa/Dollar) not found in system.")
        return render(request, 'report/petty_cash.html', {
            'start_date': start_date,
            'end_date': end_date,
            'error': 'Currency not found'
        })

    currency_nkf = currencies['nkf']
    currency_dollar = currencies['dollar']

    # Parse month/year from date range (use start_date as reference)
    try:
        start_dt = datetime.datetime.strptime(start_date, '%Y-%m-%d')
        report_year = start_dt.year
        report_month = start_dt.month
    except (ValueError, TypeError):
        report_year = datetime.date.today().year
        report_month = datetime.date.today().month

    # Handle POST: set/update monthly limit
    if request.method == 'POST':
        limit_nkf = request.POST.get('limit_nkf', '').strip()
        limit_dollar = request.POST.get('limit_dollar', '').strip()
        try:
            with transaction.atomic():
                if limit_nkf:
                    amt = Decimal(limit_nkf)
                    PettyCashLimit.objects.update_or_create(
                        year=report_year, month=report_month, currency=currency_nkf,
                        defaults={'amount': amt}
                    )
                if limit_dollar:
                    amt = Decimal(limit_dollar)
                    PettyCashLimit.objects.update_or_create(
                        year=report_year, month=report_month, currency=currency_dollar,
                        defaults={'amount': amt}
                    )
            messages.success(request, "Petty cash limit updated.")
        except (ValueError, Exception) as e:
            messages.error(request, f"Invalid limit: {e}")
        return HttpResponseRedirect(request.path + f'?start_date={start_date}&end_date={end_date}')

    # Get petty cash expenses
    expences = Expense.objects.filter(
        created_at__gte=start_date, created_at__lte=end_date,
        expense_type__name="Petty Cash"
    ).order_by('-created_at')
    expenses_for_sum = expences.filter(is_void=False)

    # Spent per currency
    spent_nkf = expenses_for_sum.filter(bank_balance__currency=currency_nkf).aggregate(
        s=Sum('paid_amount'))['s'] or Decimal('0')
    spent_dollar = expenses_for_sum.filter(bank_balance__currency=currency_dollar).aggregate(
        s=Sum('paid_amount'))['s'] or Decimal('0')

    # Limits for this month
    limit_nkf_obj = PettyCashLimit.objects.filter(
        year=report_year, month=report_month, currency=currency_nkf
    ).first()
    limit_dollar_obj = PettyCashLimit.objects.filter(
        year=report_year, month=report_month, currency=currency_dollar
    ).first()

    limit_nkf = limit_nkf_obj.amount if limit_nkf_obj else None
    limit_dollar = limit_dollar_obj.amount if limit_dollar_obj else None

    # Remaining and alert level per currency
    # Alert: 'ok' | 'warning' (>=80% used) | 'critical' (>=95% or over)
    def get_limit_status(limit, spent):
        if limit is None or limit <= 0:
            return None, None, 'ok'
        remaining = limit - spent
        pct_used = (spent / limit * 100) if limit else 0
        if spent >= limit:
            alert = 'over'
        elif pct_used >= 95:
            alert = 'critical'
        elif pct_used >= 80:
            alert = 'warning'
        else:
            alert = 'ok'
        return remaining, pct_used, alert

    remaining_nkf, pct_nkf, alert_nkf = get_limit_status(limit_nkf, spent_nkf)
    remaining_dollar, pct_dollar, alert_dollar = get_limit_status(limit_dollar, spent_dollar)

    # Expense summary by name (all currencies combined for display)
    name_list = list(expenses_for_sum.values_list('name', flat=True).distinct())
    expense_summary = {
        name: expenses_for_sum.filter(name=name).aggregate(Sum('paid_amount'))['paid_amount__sum'] or Decimal('0')
        for name in name_list
    }
    total = expenses_for_sum.aggregate(Sum('paid_amount'))['paid_amount__sum'] or Decimal('0')

    context = {
        'start_date': start_date,
        'end_date': end_date,
        'expences': expences,
        'expense_summary': expense_summary,
        'total': total,
        'report_year': report_year,
        'report_month': report_month,
        'report_month_name': datetime.date(report_year, report_month, 1).strftime('%B %Y'),
        'limit_nkf': limit_nkf,
        'limit_dollar': limit_dollar,
        'spent_nkf': spent_nkf,
        'spent_dollar': spent_dollar,
        'remaining_nkf': remaining_nkf,
        'remaining_dollar': remaining_dollar,
        'pct_nkf': pct_nkf,
        'pct_dollar': pct_dollar,
        'alert_nkf': alert_nkf,
        'alert_dollar': alert_dollar,
        'currency_nkf': currency_nkf,
        'currency_dollar': currency_dollar,
    }
    return render(request, 'report/petty_cash.html', context)


# -------------------------------------Cash Management--------------------------------------- #


# class CashManagementListView(OwnerListView):
#     model = CashManagement
#     template_name = 'report/cashmanagement_list.html'
#     context_object_name = 'cash_mgmt'

#     def get_queryset(self):
#         queryset = super().get_queryset()
#         start_date = self.request.GET.get('start_date')
#         end_date = self.request.GET.get('end_date')
#         account = self.request.GET.get('account')

#         if start_date and end_date:
#             queryset = queryset.filter(date__gte=start_date, date__lte=end_date)
#         else:
#             today = timezone.now().date()
#             queryset = queryset.filter(date=today)

#         if account:
#             queryset = queryset.filter(cash_account__name=account)
#             queryset = queryset.annotate(
#                 account_balance=Sum(
#                     Case(
#                         When(cash_account__name=account, is_void=False, then=F('debit') - F('credit')),
#                         default=0,
#                         output_field=DecimalField(),
#                     )
#                 )
#             )

#             queryset = queryset.annotate(
#                 voided_account_balance=Sum(
#                     Case(
#                         When(cash_account__name=account, is_void=True, then=F('debit') - F('credit')),
#                         default=0,
#                         output_field=DecimalField(),
#                     )
#                 )
#             )

#         return queryset

#     def get_context_data(self, **kwargs):
#         context = super().get_context_data(**kwargs)
#         start_date = date.fromisoformat(self.request.GET.get('start_date', timezone.now().date().isoformat()))
#         end_date = date.fromisoformat(self.request.GET.get('end_date', timezone.now().date().isoformat()))
#         context['start_date'] = start_date.strftime('%Y-%m-%d')
#         context['end_date'] = end_date.strftime('%Y-%m-%d')
#         context['account'] = self.request.GET.get('account')
#         context['all_accounts'] = Account.objects.values_list('name', flat=True)
#         context['selected_account'] = context['account']

#         if context['account']:
#             queryset = self.get_queryset().filter(date__gte=start_date, date__lte=end_date)
#             # # Calculates the today's  total balance
#             context['total_balance'] = queryset.aggregate(
#                 total_balance=Sum('account_balance')
#             )['total_balance'] or 0

#             context['voided_total_balance'] = queryset.aggregate(
#                 total_balance=Sum('voided_account_balance')
#             )['total_balance'] or 0

#             # # Calculates the previous date's total balance
#             # prev_date = start_date - timedelta(days=1)
#             # prev_queryset = self.model.objects.filter(date=prev_date, cash_account__name=context['account'])
#             # print('prev date', prev_queryset)
#             # prev_total_debit = prev_queryset.aggregate(
#             #     total_debit=Sum('debit')
#             # )['total_debit'] or 0
#             # prev_total_credit = prev_queryset.aggregate(
#             #     total_credit=Sum('credit')
#             # )['total_credit'] or 0
#             # context['prev_total_balance'] = prev_total_debit - prev_total_credit
#             x = get_object_or_404(Account, name=context['account'])
#             context['total_total_balance'] = x.balance
#         else:
#             context['total_balance'] = None
#             # context['prev_total_balance'] = None
#             context['voided_total_balance'] = None
#             context['total_total_balance'] = None

#         return context

# class CashManagementCreateView(CreateView):
#     model = CashManagement
#     template_name = 'report/cashmanagement_form.html'
#     form_class = CashManagementForm
#     success_url = reverse_lazy('cashmanagement-list')

#     def form_valid(self, form):
#         object = form.save(commit=False)
#         object.created_by = self.request.user
#         account = object.cash_account
#         if object.credit != 0:
#             account.balance -= object.credit
#         if object.debit != 0:
#             account.balance += object.debit
#         account.save()
#         object.save()
#         return super(CreateView, self).form_valid(form)


# def ConfirmVoidCashManagement(request, cash_id):
#     obj = get_object_or_404(CashManagement, id=cash_id)
#     context = {
#         'object': obj.id
#     }
#     return render(request, 'report/cashmanagement_void.html', context=context)


# @login_required
# def void_cash(request, cash_id):
#     cash = get_object_or_404(CashManagement, id=cash_id)

#     try:
#         with transaction.atomic():
#             cash.is_void = True
#             cash.save()

#             account = cash.cash_account
#             # Update the balance
#             if cash.credit != 0:
#                 account.balance += cash.credit
#             if cash.debit != 0:
#                 account.balance -= cash.debit
#             account.save()
#             messages.success(request, 'Cash Voided Successfully.')
#             return HttpResponseRedirect(reverse_lazy('cashmanagement-list'))

#     except Exception as e:
#         # Optionally log the error or take other actions
#         messages.warning(request, 'Cash Void Not Successful.')
#         return HttpResponseRedirect(reverse_lazy('cashmanagement-list'))


# # ------------------------ Account ------------------------

# class AccountListView(LoginRequiredMixin, ListView):
#     model = Account
#     template_name = 'report/account_list.html'
#     context_object_name = 'accounts'


# class AccountCreateView(LoginRequiredMixin, CreateView):
#     model = Account
#     form_class = AccountForm
#     template_name = 'report/account_form.html'
#     success_url = reverse_lazy('account-list')

#     def form_valid(self, form):
#         form.instance.created_by = self.request.user
#         return super().form_valid(form)


# @login_required
# def get_account(request, pk):
#     a = get_object_or_404(Currency, id=pk)
#     data = Account.objects.filter(currency=a)
#     cr = {}

#     for c in data:
#         cr[str(c.name)] = c.id

#     # print(adm)
#     # data = serializers.serialize("json",)

#     return JsonResponse(cr)