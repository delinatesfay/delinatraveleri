from django.db.models import Sum, Count, Q, Case, When, F
from django.db.models.fields import DecimalField
from datetime import timedelta, datetime
import datetime
from decimal import Decimal
from django.db.models.functions import TruncDay
from django.utils import timezone
import json
from django.contrib import messages
from django.contrib.auth import authenticate, logout, login
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.contrib.auth.views import PasswordChangeView
from django.contrib.messages.views import SuccessMessageMixin
from django.core.exceptions import MultipleObjectsReturned, ValidationError
from django.db import IntegrityError, transaction
from django.http import JsonResponse, HttpResponseRedirect, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect
from django.shortcuts import render
from django.urls import reverse, reverse_lazy
from django.views import View

from backdesk.models import *
from .forms import *
from .models import *  # noqa: F401, F403
from .models import get_active_rate, get_sales_currency, AgencyDepositTransaction
from .owner import *


def _order_has_payments(order):
    """True if order has at least one non-void payment (used to restrict edit/delete)."""
    return OrderTransaction.objects.filter(order=order, isvoid=False).exists()


def _get_order_items(order):
    """
    Return ticket, visa, and other service items for an order plus a combined row count.
    Used by multiple order views to build item tables.
    """
    tickets_qs = TicketSale.objects.filter(item_id__order=order)
    visas_qs = Visa.objects.filter(item_id__order=order)
    others_qs = OtherServise.objects.filter(item_id__order=order)

    tickets = list(tickets_qs)
    visas = list(visas_qs)
    others = list(others_qs)

    table_row_count = len(tickets) + len(visas) + len(others)
    return tickets, visas, others, table_row_count


def _ensure_item_transactions_for_order(order, rate):
    """
    Ensure there is an ItemTransaction for each service item in an order.
    Used when recording order payments so reporting stays in sync.
    """
    tickets = TicketSale.objects.filter(item_id__order=order)
    visas = Visa.objects.filter(item_id__order=order)
    others = OtherServise.objects.filter(item_id__order=order)

    for t in tickets:
        if not ItemTransaction.objects.filter(item_id=t.item_id).exists():
            ItemTransaction.objects.create(item_id=t.item_id, rate=rate, amount=t.payment)
    for v in visas:
        if not ItemTransaction.objects.filter(item_id=v.item_id).exists():
            ItemTransaction.objects.create(item_id=v.item_id, rate=rate, amount=v.payment)
    for o in others:
        if not ItemTransaction.objects.filter(item_id=o.item_id).exists():
            ItemTransaction.objects.create(item_id=o.item_id, rate=rate, amount=o.payment)


def _delete_order_item_and_update_financials(item, empty_flag):
    """
    Core logic for deleting a single order item (ticket/visa/other):
    - Reverse related airline payments and agency deposit transactions
    - Decrease order.amount by the item's payment
    - Delete the service instance and its ItemId

    Returns (order_id, should_void_order_bool) so callers can decide how to respond.
    """
    order = item.item_id.order
    order_id = order.id

    # Reverse airline payment financials before deleting (Payment references item_id)
    for payment in Payment.objects.filter(item_number=item.item_id, status='paid'):
        if item.payment_source == 'deposit':
            agency = payment.agency
            agency.deposit_balance += payment.amount
            agency.save(update_fields=['deposit_balance', 'updated_at'])
            payment.status = 'voided'
            payment.save(update_fields=['status'])
            TransactionHistory.objects.create(payment=payment, status='voided')
        elif payment.bank_balance:
            payment.bank_balance.balance += payment.amount
            payment.bank_balance.save(update_fields=['balance', 'updated_at'])
            payment.status = 'voided'
            payment.save(update_fields=['status'])
            TransactionHistory.objects.create(payment=payment, status='voided')
    AgencyDepositTransaction.objects.filter(
        reference_item=item.item_id, transaction_type='debit', is_void=False
    ).update(is_void=True)

    # Update order amount and delete records
    order.amount -= item.payment
    order.save()
    item_id_obj = item.item_id
    item.delete()
    item_id_obj.delete()

    should_void = int(empty_flag) == 1
    return order_id, should_void


def _get_service_summary_for_item(item):
    """
    Return a dict with customer_name, amount, and a human-readable details string
    for a given ItemId (ticket/visa/other). Used by agent/order helper views.
    """
    data = {}
    if item.item_type == 'TICKET':
        ticket = TicketSale.objects.filter(item_id=item).first()
        if ticket:
            data['customer_name'] = ticket.customer.name
            data['amount'] = ticket.payment
            data['details'] = f"{ticket.sector} ({ticket.travel_date.strftime('%Y-%m-%d')})"
    elif item.item_type == 'VISA':
        visa = Visa.objects.filter(item_id=item).first()
        if visa:
            data['customer_name'] = visa.customer.name
            data['amount'] = visa.payment
            data['details'] = f"{visa.country} - {visa.visa_type}"
    elif item.item_type == 'OTHER':
        other = OtherServise.objects.filter(item_id=item).first()
        if other:
            data['customer_name'] = other.customer.name
            data['amount'] = other.payment
            data['details'] = other.service
    return data


def _reverse_deposit_for_item(item_id):
    """
    Reverse agency deposit for an order item: restore balance, void Payment and
    AgencyDepositTransaction, set is_paid=False on the service.
    item_id: ItemId instance or id.
    """
    from backdesk.models import Payment, TransactionHistory
    if hasattr(item_id, 'pk'):
        item_id = item_id.pk
    for payment in Payment.objects.filter(item_number_id=item_id, status='paid', bank_balance__isnull=True):
        agency = payment.agency
        agency.deposit_balance += payment.amount
        agency.save(update_fields=['deposit_balance', 'updated_at'])
        payment.status = 'voided'
        payment.save(update_fields=['status'])
        TransactionHistory.objects.create(payment=payment, status='voided')
    AgencyDepositTransaction.objects.filter(
        reference_item_id=item_id, transaction_type='debit', is_void=False
    ).update(is_void=True)
    TicketSale.objects.filter(item_id_id=item_id).update(is_paid=False)
    Visa.objects.filter(item_id_id=item_id).update(is_paid=False)
    OtherServise.objects.filter(item_id_id=item_id).update(is_paid=False)


def _void_deposit_payment_and_adt_only(item_id):
    """Void Payment and AgencyDepositTransaction for this item without changing agency balance."""
    from backdesk.models import Payment
    if hasattr(item_id, 'pk'):
        item_id = item_id.pk
    for payment in Payment.objects.filter(item_number_id=item_id, status='paid', bank_balance__isnull=True):
        payment.status = 'voided'
        payment.save(update_fields=['status'])
        TransactionHistory.objects.create(payment=payment, status='voided')
    AgencyDepositTransaction.objects.filter(
        reference_item_id=item_id, transaction_type='debit', is_void=False
    ).update(is_void=True)


def _sync_deposit_after_item_edit(item, old_payment_source, request):
    """
    After saving an order item (ticket/visa/other), sync agency deposit when
    payment_source or (for deposit) value changed. Call inside transaction.atomic().
    When both old and new are deposit, only the amount difference (delta) is applied.
    """
    from backdesk.models import Payment
    new_source = item.payment_source
    if old_payment_source == 'deposit' and new_source != 'deposit':
        _reverse_deposit_for_item(item.item_id)
    elif old_payment_source != 'deposit' and new_source == 'deposit':
        amount = Decimal(str(item.value))
        agency = item.agency
        agency.deposit_balance -= amount
        agency.save(update_fields=['deposit_balance', 'updated_at'])
        AgencyDepositTransaction.objects.create(
            agency=agency,
            amount=-amount,
            transaction_type='debit',
            description=f"Order payment - {item.__class__.__name__}",
            reference_item=item.item_id,
            created_by=request.user,
        )
        Payment.objects.create(
            item_number=item.item_id,
            agency=agency,
            payment_method='TRANSFER',
            bank_balance=None,
            amount=amount,
            description=f"From agency deposit - {item.__class__.__name__}",
            status='paid',
            created_by=request.user,
        )
        item.is_paid = True
        item.save(update_fields=['is_paid'])
    elif old_payment_source == 'deposit' and new_source == 'deposit':
        # Apply only the amount difference (delta), not full reverse + full new debit
        new_value = Decimal(str(item.value))
        paid_deposit = Payment.objects.filter(
            item_number=item.item_id, status='paid', bank_balance__isnull=True
        ).first()
        old_value = paid_deposit.amount if paid_deposit else new_value
        _void_deposit_payment_and_adt_only(item.item_id)
        delta = old_value - new_value
        agency = item.agency
        agency.deposit_balance += delta
        agency.save(update_fields=['deposit_balance', 'updated_at'])
        AgencyDepositTransaction.objects.create(
            agency=agency,
            amount=delta,
            transaction_type='credit' if delta >= 0 else 'debit',
            description=f"Order edit adjustment - {item.__class__.__name__}",
            reference_item=item.item_id,
            created_by=request.user,
        )
        Payment.objects.create(
            item_number=item.item_id,
            agency=agency,
            payment_method='TRANSFER',
            bank_balance=None,
            amount=new_value,
            description=f"From agency deposit - {item.__class__.__name__}",
            status='paid',
            created_by=request.user,
        )
        item.is_paid = True
        item.save(update_fields=['is_paid'])


def _customer_has_transactions(customer):
    """True if customer is used in any ticket, visa, or other service (Sales cannot edit/delete then)."""
    return (
        TicketSale.objects.filter(customer=customer).exists()
        or Visa.objects.filter(customer=customer).exists()
        or OtherServise.objects.filter(customer=customer).exists()
    )


def _user_is_sales_only(user):
    """True if user is in Sales and not Manager/superuser (for customer edit/delete restriction)."""
    if user.is_superuser:
        return False
    in_sales = user.groups.filter(name='Sales').exists()
    in_manager = user.groups.filter(name='Manager').exists()
    return in_sales and not in_manager



def _user_sees_real_dashboard(user):
    """Only Manager and Cashier see real dashboard data; Sales and Accountant see placeholder."""
    if user.is_superuser:
        return True
    return user.groups.filter(name__in=['Manager', 'Cashier']).exists()


@login_required
def home(request):
    show_real_dashboard = _user_sees_real_dashboard(request.user)

    if not show_real_dashboard:
        # Sales, Accountant: no real data – placeholder chart data for JS, empty lists
        placeholder_chart = {
            'services': [1, 1, 1, 1],
            'daily_labels': [],
            'daily_values': [],
        }
        context = {
            'show_real_dashboard': False,
            'agents_with_unpaid_orders': [],
            'agencies_with_deposits': [],
            'chart_data_json': json.dumps(placeholder_chart),
        }
        return render(request, 'home.html', context=context)

    # Manager, Cashier: full dashboard with real data
    filter_type = request.GET.get('filter', 'all')
    today = timezone.now().date()

    if filter_type == 'week':
        start_date = today - timedelta(days=today.weekday())
        end_date = today
    elif filter_type == 'month':
        start_date = today.replace(day=1)
        end_date = today
    elif filter_type == 'today':
        start_date = today
        end_date = today
    else:
        start_date = None
        end_date = None

    orders_qs = Order.objects
    if start_date and end_date:
        orders_qs = orders_qs.filter(created_at__range=[start_date, end_date])

    if filter_type != 'all':
        customers_count = CustomerInfo.objects.filter(
            models.Q(ticketsale__created_at__range=[start_date, end_date]) |
            models.Q(visa__created_at__range=[start_date, end_date]) |
            models.Q(otherservise__created_at__range=[start_date, end_date])
        ).distinct().count()
        tickets_count = TicketSale.objects.filter(created_at__range=[start_date, end_date]).count()
        visas_count = Visa.objects.filter(created_at__range=[start_date, end_date]).count()
        other_services_count = OtherServise.objects.filter(created_at__range=[start_date, end_date]).count()
    else:
        customers_count = CustomerInfo.objects.count()
        tickets_count = TicketSale.objects.count()
        visas_count = Visa.objects.count()
        other_services_count = OtherServise.objects.count()

    active_rate = get_active_rate()

    order_status_counts = {
        'unpaid': orders_qs.filter(status="0").count(),
        'pending': orders_qs.filter(status="1").count(),
        'paid': orders_qs.filter(status="2").count(),
        'voided': orders_qs.filter(status="3").count()
    }

    total_unpaid_orders = orders_qs.filter(status="0").count()
    pending_orders = orders_qs.filter(status="1").count()
    u1 = orders_qs.filter(status="0").aggregate(Sum('amount'))['amount__sum'] or 0
    u2 = orders_qs.filter(status="1").aggregate(Sum('remaining_amount'))['remaining_amount__sum'] or 0
    unpaid_payments = u1 + u2

    bank_balances = BankBalance.objects.all()

    agents_with_unpaid_orders = orders_qs.filter(status__in=['0', '1']).values(
        'agent__id', 'agent__name'
    ).annotate(
        unpaid_orders_count=Count('id'),
        unpaid_amount=Sum(
            Case(
                When(status='0', then=F('amount')),
                When(status='1', then=F('remaining_amount')),
                default=0,
                output_field=DecimalField(max_digits=19, decimal_places=2),
            )
        ),
    ).order_by('-unpaid_orders_count')

    agencies_with_deposits = Agency.objects.all().order_by('name')

    # Customers with unpaid/pending orders older than N days
    overdue_days = int(request.GET.get('overdue_days', 30))
    overdue_cutoff = today - timedelta(days=overdue_days)
    overdue_customers = CustomerInfo.objects.filter(
        Q(ticketsale__item_id__order__status__in=['0', '1']) |
        Q(visa__item_id__order__status__in=['0', '1']) |
        Q(otherservise__item_id__order__status__in=['0', '1'])
    ).filter(
        Q(ticketsale__item_id__order__created_at__lte=overdue_cutoff) |
        Q(visa__item_id__order__created_at__lte=overdue_cutoff) |
        Q(otherservise__item_id__order__created_at__lte=overdue_cutoff)
    ).distinct().prefetch_related(
        'ticketsale_set__item_id__order',
        'visa_set__item_id__order',
        'otherservise_set__item_id__order',
    )

    if filter_type == 'all':
        date_range = [today - timedelta(days=i) for i in range(30)]
        daily_orders = Order.objects.filter(
            created_at__gte=today - timedelta(days=30)
        ).annotate(date=TruncDay('created_at')).values('date').annotate(total=Count('id')).order_by('date')
    else:
        if filter_type == 'today':
            date_range = [today]
        else:
            date_range = [start_date + timedelta(days=i) for i in range((end_date - start_date).days + 1)]
        daily_orders = orders_qs.annotate(
            date=TruncDay('created_at')
        ).values('date').annotate(total=Count('id')).order_by('date')

    daily_orders_data = {date: 0 for date in date_range}
    for order in daily_orders:
        daily_orders_data[order['date']] = order['total']

    sorted_dates = sorted(daily_orders_data.keys())
    chart_data = {
        'services': [tickets_count, customers_count, visas_count, other_services_count],
        'daily_labels': [str(d) for d in sorted_dates],
        'daily_values': [daily_orders_data[d] for d in sorted_dates],
    }
    chart_data_json = json.dumps(chart_data)

    context = {
        'show_real_dashboard': True,
        'order_status_counts': order_status_counts,
        'bank_balances': bank_balances,
        'agents_with_unpaid_orders': agents_with_unpaid_orders,
        'agencies_with_deposits': agencies_with_deposits,
        'customers_count': customers_count,
        'tickets_count': tickets_count,
        'visas_count': visas_count,
        'other_services_count': other_services_count,
        'active_rate': active_rate,
        'total_unpaid_orders': total_unpaid_orders,
        'pending_orders': pending_orders,
        'unpaid_payments': unpaid_payments,
        'daily_orders': daily_orders_data,
        'chart_data_json': chart_data_json,
        'overdue_customers': overdue_customers,
        'overdue_days': overdue_days,
    }

    return render(request, 'home.html', context=context)


@login_required
def ConfirmDeleteOrder(request, order_id):

    ticket_form = TicketSaleCreateForm(prefix="ticket")
    visa_form = VisaCreateForm(prefix="visa")
    customer_form = CustomerCreateForm()
    other_servirce_form = OtherServiceCreateForm()

    order = get_object_or_404(Order, id=order_id)
    rate = order.rate
    order_form = OrderDetailForm(instance=order)

    tickets, visas, others, table_row_count = _get_order_items(order)
    items = {"ticket_form": tickets, "visa_form": visas, "other_form": others}

    context = {"customer_form": customer_form, "Ticket": ticket_form, "Visa": visa_form,
               "Other": other_servirce_form, "order_form": order_form, "order_id": order.id,
               "items": items, "table_row_count": table_row_count, 'rate': rate}

    return render(request, 'frontdesk/order_confirm_delete.html', context=context)


class CustomerInfoListView(PermissionRequiredMixin, OwnerListView):
    model = CustomerInfo
    template_name = 'frontdesk/customerinfo_list.html'
    context_object_name = 'customer_list'
    permission_required = 'frontdesk.view_customerinfo'

class CustomerInfoDetailView(PermissionRequiredMixin, OwnerDetailView):
    model = CustomerInfo
    template_name = 'frontdesk/customerinfo_detail.html'
    context_object_name = 'customer'
    permission_required = 'frontdesk.view_customerinfo'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        customer = context['customer']
        
        # Get all services associated with the customer
        tickets = TicketSale.objects.select_related('item_id', 'item_id__order').filter(customer=customer).order_by('-created_at')
        visas = Visa.objects.select_related('item_id', 'item_id__order').filter(customer=customer).order_by('-created_at')
        others = OtherServise.objects.select_related('item_id', 'item_id__order').filter(customer=customer).order_by('-created_at')
        
        # Calculate total spent on each service type
        ticket_total = sum(ticket.payment for ticket in tickets)
        visa_total = sum(visa.payment for visa in visas)
        other_total = sum(other.payment for other in others)
        total_spent = ticket_total + visa_total + other_total
        
        # Add service history to context
        context.update({
            'tickets': tickets,
            'visas': visas,
            'others': others,
            'ticket_total': ticket_total,
            'visa_total': visa_total,
            'other_total': other_total,
            'total_spent': total_spent,
            'total_services': len(tickets) + len(visas) + len(others),
            'miles': customer.miles.all(),
        })
        return context

class CustomerInfoCreateView(PermissionRequiredMixin, SuccessMessageMixin, OwnerCreateView):
    model = CustomerInfo
    template_name = 'frontdesk/customerinfo_form.html'
    form_class = CustomerForm
    success_url = reverse_lazy('customerinfo-list')
    success_message = "%(name)s Created Successfully !"
    permission_required = 'frontdesk.add_customerinfo'


class CustomerInfoUpdateView(PermissionRequiredMixin, SuccessMessageMixin, OwnerUpdateView):
    model = CustomerInfo
    template_name = 'frontdesk/customerinfo_update_form.html'
    form_class = CustomerForm
    success_url = reverse_lazy('customerinfo-list')
    context_object_name = 'customer'
    success_message = "%(name)s Updated Successfully !"
    permission_required = 'frontdesk.change_customerinfo'

    def dispatch(self, request, *args, **kwargs):
        obj = self.get_object()
        if _user_is_sales_only(request.user) and _customer_has_transactions(obj):
            return HttpResponseForbidden(
                "You cannot edit a customer who already has transactions (ticket, visa, or other service)."
            )
        return super().dispatch(request, *args, **kwargs)


class CustomerInfoDeleteView(PermissionRequiredMixin, SuccessMessageMixin, OwnerDeleteView):
    model = CustomerInfo
    template_name = 'frontdesk/customerinfo_confirm_delete.html'
    context_object_name = 'customer'
    success_url = reverse_lazy('customerinfo-list')
    success_message = "Customer Deleted Successfully !"
    permission_required = 'frontdesk.delete_customerinfo'

    def dispatch(self, request, *args, **kwargs):
        obj = self.get_object()
        if _user_is_sales_only(request.user) and _customer_has_transactions(obj):
            return HttpResponseForbidden(
                "You cannot delete a customer who already has transactions (ticket, visa, or other service)."
            )
        return super().dispatch(request, *args, **kwargs)


@login_required
@permission_required('frontdesk.add_order', raise_exception=True)
def order(request):
    ticket_form = TicketSaleCreateForm(prefix="ticket")
    visa_form = VisaCreateForm(prefix="visa")
    order_form = OrderCreateForm()
    customer_form = CustomerCreateForm()
    other_servirce_form = OtherServiceCreateForm()
    rate = get_active_rate() or get_object_or_404(Rate, is_active=True)

    context = {"customer_form": customer_form, "ticket_form": ticket_form, "visa_form": visa_form,
               "other_form": other_servirce_form, "order_form": order_form, "rate": rate}
    return render(request, 'frontdesk/order.html', context=context)


@login_required
@permission_required('frontdesk.change_order', raise_exception=True)
def editOrder(request, order_id):
    order = get_object_or_404(Order, id=order_id)
    if _order_has_payments(order):
        messages.error(request, 'Cannot edit order that has payments.')
        return redirect('orderlist')
    ticket_form = TicketSaleCreateForm(prefix="ticket")
    visa_form = VisaCreateForm(prefix="visa")
    customer_form = CustomerCreateForm()
    other_servirce_form = OtherServiceCreateForm()
    rate = order.rate
    order_form = OrderDetailForm(instance=order)

    tickets, visas, others, table_row_count = _get_order_items(order)
    items = {"ticket_form": tickets, "visa_form": visas, "other_form": others}

    context = {"customer_form": customer_form, "Ticket": ticket_form, "Visa": visa_form,
               "Other": other_servirce_form, "order_form": order_form, "order_id": order.id,
               "items": items, "table_row_count": table_row_count, 'rate': rate}

    return render(request, 'frontdesk/order_edit.html', context=context)


@login_required
@permission_required('frontdesk.view_order', raise_exception=True)
def OrderDetail(request, order_id):
    ticket_form = TicketSaleCreateForm(prefix="ticket")
    visa_form = VisaCreateForm(prefix="visa")
    customer_form = CustomerCreateForm()
    other_servirce_form = OtherServiceCreateForm()

    order = get_object_or_404(Order, id=order_id)
    rate = order.rate
    order_form = OrderDetailForm(instance=order)

    tickets, visas, others, table_row_count = _get_order_items(order)
    items = {"ticket_form": tickets, "visa_form": visas, "other_form": others}

    context = {"customer_form": customer_form, "Ticket": ticket_form, "Visa": visa_form,
               "Other": other_servirce_form, "order_form": order_form, "order_id": order.id,
               "items": items, "table_row_count": table_row_count, 'rate': rate}

    return render(request, 'frontdesk/order_detail.html', context=context)


def _void_order(order, currency_id=None):
    """
    Void an order: set status to VOIDED, void order transactions and all items,
    reverse agency deposit for items, optionally adjust cashier bank balance.
    Does not delete the order or any related records.
    No-op if order is already voided.
    """
    if order.status == "3":
        return
    with transaction.atomic():
        order.status = "3"
        order.save(update_fields=['status'])
        for order_txn in OrderTransaction.objects.filter(order=order, isvoid=False):
            adjust_cashier_balance(order_txn.currency, -order_txn.amount)
            order_txn.isvoid = True
            order_txn.save(update_fields=['isvoid'])
        for i in ItemId.objects.filter(order=order):
            _reverse_deposit_for_item(i)
            ItemTransaction.objects.filter(item_id=i, is_void=False).update(is_void=True)
            TicketSale.objects.filter(item_id=i).update(is_void=True)
            Visa.objects.filter(item_id=i).update(is_void=True)
            OtherServise.objects.filter(item_id=i).update(is_void=True)


@login_required
@permission_required('frontdesk.void_order', raise_exception=True)
def voidOrderView(request, order_id):
    sales_currency = get_sales_currency()
    order = get_object_or_404(Order, id=order_id)

    order_form = OrderCreateForm(instance=order)

    tickets = TicketSale.objects.filter(item_id__order=order)
    visas = Visa.objects.filter(item_id__order=order)
    others = OtherServise.objects.filter(item_id__order=order)

    item_transc = ItemTransaction.objects.filter(is_void=True, item_id__order=order)

    def exits(item_id):
        for item in item_transc:
            if (item_id == item.item_id):
                return True
        return False

    t = []
    v = []
    o = []

    for row in tickets:
        if (exits(row.item_id)):
            pass
        else:
            t.append(row)
    for row in visas:
        if (exits(row.item_id)):
            pass
        else:
            v.append(row)

    for row in others:
        if (exits(row.item_id)):
            pass
        else:
            o.append(row)

    items = {"Ticket": t, "Visa": v, "Other": o}

    context = {
        "order_form": order_form,
        "order_id": order.id,
        "rate": order.rate,
        "items": items,
        "sales_currency": sales_currency,
        "currency": [sales_currency] if sales_currency else [],
    }
    return render(request, 'frontdesk/order_void.html', context=context)


# add permission required in the template
# @permission_required('frontdesk.void_order')
@login_required
def voidOrder(request, order_id, c_id):
    order = get_object_or_404(Order, id=order_id)
    _void_order(order, currency_id=c_id)
    return redirect(reverse('orderlist'))


@login_required
@permission_required('frontdesk.view_ordertransaction', raise_exception=True)
def OrderTransactionList(request):
    start_date = request.GET.get('start_date', default=datetime.date.today().strftime('%Y-%m-%d'))
    end_date = request.GET.get('end_date', default=datetime.date.today().strftime('%Y-%m-%d'))
    if (start_date == ""):
        start_date = datetime.date.today().strftime('%Y-%m-%d')
    if (end_date == ""):
        end_date = datetime.date.today().strftime('%Y-%m-%d')

    all_data = OrderTransaction.objects.filter(created_at__gte=start_date, created_at__lte=end_date)
    order_detail = []
    for x in all_data:
        counter = 0
        visa = Visa.objects.filter(item_id__order=x.order)
        ticket = TicketSale.objects.filter(item_id__order=x.order)
        others = OtherServise.objects.filter(item_id__order=x.order)
        counter = len(visa) + len(ticket) + len(others)
        order_detail.append({'detail': x, 'counter': counter, 'item': [visa, ticket, others]})

    context = {"list": order_detail, "start_date": start_date, "end_date": end_date}
    return render(request, 'frontdesk/order_transaction_list.html', context=context)


@login_required
@permission_required('frontdesk.void_order_transaction', raise_exception=True)
def voidOrderTransaction(request, trans_id):
    trans = get_object_or_404(OrderTransaction, id=trans_id)

    if trans.isvoid:
        messages.warning(request, "This transaction is already voided.")
        return HttpResponseRedirect(reverse_lazy('order-trans-list'))

    with transaction.atomic():
        adjust_cashier_balance(trans.currency, -trans.amount)
        trans.isvoid = True
        trans.invoice_number = None
        trans.save()

        order = trans.order
        order.remaining_amount += trans.amount
        if order.remaining_amount >= order.amount:
            order.status = "0"
        elif order.amount > order.remaining_amount > 0:
            order.status = "1"
        elif order.remaining_amount == 0:
            order.status = "2"
        order.save()

    messages.success(request, "Transaction voided successfully.")
    return HttpResponseRedirect(reverse_lazy('order-trans-list'))


@login_required
@permission_required('frontdesk.view_order', raise_exception=True)
def orderlist(request):
    # Get filter parameters
    start_date = request.GET.get('start_date', '')
    end_date = request.GET.get('end_date', '')
    status = request.GET.get('status', '')

    # Base queryset
    orders = Order.objects.all()

    # Apply date filters if provided
    if start_date and end_date:
        try:
            # Parse dates
            start_date = datetime.datetime.strptime(start_date, '%Y-%m-%d').date()
            end_date = datetime.datetime.strptime(end_date, '%Y-%m-%d').date()
            orders = orders.filter(created_at__range=[start_date, end_date])
        except ValueError:
            # If date parsing fails, use today's date
            today = datetime.date.today()
            start_date = today
            end_date = today
            orders = orders.filter(created_at=today)
    else:
        # Default to today if no dates provided
        today = datetime.date.today()
        start_date = today
        end_date = today
        orders = orders.filter(created_at=today)

    # Apply status filter if provided
    if status:
        orders = orders.filter(status=status)

    # Order by most recent first
    orders = orders.order_by('-created_at')

    # Build order details with paid/remaining for each order
    order_detail = []
    for order in orders:
        visa = Visa.objects.filter(item_id__order=order)
        ticket = TicketSale.objects.filter(item_id__order=order)
        others = OtherServise.objects.filter(item_id__order=order)
        counter = len(visa) + len(ticket) + len(others)
        paid_amount = OrderTransaction.objects.filter(order=order, isvoid=False).aggregate(
            total=Sum('amount')
        )['total'] or 0
        remaining = order.amount - paid_amount
        status_label = dict(Order.STATUS).get(order.status, order.status)
        order_detail.append({
            'order': order,
            'counter': counter,
            'item': [visa, ticket, others],
            'paid_amount': paid_amount,
            'remaining': remaining,
            'status_label': status_label,
        })

    STATUS = [
        ("0", "UNPAID"),
        ("1", "PENDING"),
        ("2", "PAID"),
        ("3", "VOIDED"),
    ]

    context = {
        'order_detail': order_detail,
        'start_date': start_date.strftime('%Y-%m-%d') if isinstance(start_date, datetime.date) else start_date,
        'end_date': end_date.strftime('%Y-%m-%d') if isinstance(end_date, datetime.date) else end_date,
        'status': STATUS,
    }
    return render(request, 'frontdesk/order_list.html', context=context)


@login_required
@permission_required('frontdesk.delete_order', raise_exception=True)
def deleteOrder(request, order_id):
    """Void the order instead of deleting it (orders are voided, not deleted)."""
    order = get_object_or_404(Order, id=order_id)
    if order.status == "3":
        messages.warning(request, 'Order is already voided.')
        return HttpResponseRedirect("/orderlist")
    if _order_has_payments(order):
        messages.error(request, 'Cannot void order that has non-voided payments.')
        return HttpResponseRedirect("/orderlist")
    try:
        sales_currency = get_sales_currency()
        currency_id = sales_currency.id if sales_currency else None
        _void_order(order, currency_id=currency_id)
        messages.success(request, 'Order voided successfully.')
    except Exception:
        messages.error(request, 'Order could not be voided.')
    return HttpResponseRedirect("/orderlist")


@login_required
@permission_required('frontdesk.view_customerinfo', raise_exception=True)
def getCustomer(request, passport):
    obj = get_object_or_404(CustomerInfo, passport_number=passport)
    return JsonResponse(
        {"id": obj.id, 'name': obj.name, 'passport_number': obj.passport_number, 'phone_number': obj.phone_number or ''})


@login_required
@permission_required('frontdesk.view_customerinfo', raise_exception=True)
def search_customers(request):
    """Return up to 10 customers matching a name or passport substring."""
    q = request.GET.get('q', '').strip()
    if len(q) < 2:
        return JsonResponse({'results': []})
    qs = CustomerInfo.objects.filter(
        Q(name__icontains=q) | Q(passport_number__icontains=q)
    ).values('id', 'name', 'passport_number', 'phone_number')[:10]
    results = [
        {**r, 'phone_number': r['phone_number'] or ''}
        for r in qs
    ]
    return JsonResponse({'results': results})


@login_required
@permission_required('frontdesk.view_ticketsale', raise_exception=True)
def search_tickets(request):
    """Return up to 10 non-void ISSUE/REISSUE tickets matching ticket number, PNR, or customer name."""
    q = request.GET.get('q', '').strip()
    if len(q) < 2:
        return JsonResponse({'results': []})
    qs = TicketSale.objects.filter(
        is_void=False,
        ticket_type__in=[TicketSale.ISSUE, TicketSale.REISSUE],
    ).filter(
        Q(ticket_number__icontains=q) | Q(PNR__icontains=q) | Q(customer__name__icontains=q)
    ).select_related('customer', 'agency')[:10]
    results = [_ticket_detail_dict(t) for t in qs]
    return JsonResponse({'results': results})


def _ticket_detail_dict(t):
    return {
        'id': t.id,
        'label': f"{t.customer.name} — {t.ticket_number or t.PNR or 'No ref'} ({t.sector})",
        'sector': t.sector,
        'agency': t.agency_id,
        'PNR': t.PNR or '',
        'ticket_number': t.ticket_number or '',
        'travel_date': t.travel_date.strftime('%Y-%m-%d') if t.travel_date else '',
        'return_date': t.return_date.strftime('%Y-%m-%d') if t.return_date else '',
        'remarks': t.remarks or '',
    }


@login_required
@permission_required('frontdesk.view_ticketsale', raise_exception=True)
def get_ticket(request, ticket_id):
    """Return full details of a single ticket by id."""
    t = get_object_or_404(
        TicketSale.objects.select_related('customer', 'agency'),
        pk=ticket_id,
        is_void=False,
        ticket_type__in=[TicketSale.ISSUE, TicketSale.REISSUE],
    )
    return JsonResponse(_ticket_detail_dict(t))


@login_required
@permission_required('frontdesk.add_customerinfo', raise_exception=True)
def create_customer_ajax(request):
    """Create a new CustomerInfo record and return its data as JSON."""
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)
    passport = request.POST.get('passport_number', '').strip()
    name = request.POST.get('name', '').strip()
    phone = request.POST.get('phone_number', '').strip() or None
    if not passport or not name:
        return JsonResponse({'error': 'Passport number and full name are required.'}, status=400)
    if CustomerInfo.objects.filter(passport_number=passport).exists():
        return JsonResponse(
            {'error': f'A customer with passport number "{passport}" already exists.'}, status=400)
    customer = CustomerInfo.objects.create(passport_number=passport, name=name, phone_number=phone)
    return JsonResponse({
        'id': customer.id,
        'name': customer.name,
        'passport_number': customer.passport_number,
        'phone_number': customer.phone_number or '',
    })


@login_required
@permission_required('frontdesk.change_customerinfo', raise_exception=True)
def add_customer_miles(request, pk):
    """POST: add a frequent-flyer entry for a customer. Returns the new entry as JSON."""
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)
    customer = get_object_or_404(CustomerInfo, pk=pk)
    program = request.POST.get('program', '').strip()
    number = request.POST.get('number', '').strip()
    if not program or not number:
        return JsonResponse({'error': 'Programme name and number are both required.'}, status=400)
    entry = CustomerMiles.objects.create(customer=customer, program=program, number=number)
    return JsonResponse({'id': entry.id, 'program': entry.program, 'number': entry.number})


@login_required
@permission_required('frontdesk.change_customerinfo', raise_exception=True)
def delete_customer_miles(request, pk):
    """POST: delete a CustomerMiles entry by its own PK."""
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)
    entry = get_object_or_404(CustomerMiles, pk=pk)
    entry.delete()
    return JsonResponse({'ok': True})


@login_required
@permission_required('frontdesk.view_order', raise_exception=True)
def get_agent_unpaid_orders(request, agent_name):
    agent = get_object_or_404(Agent, name=agent_name)

    orders = Order.objects.filter(agent=agent, status="0")
    orders_data = []

    for order in orders:
        for item in ItemId.objects.filter(order=order):
            summary = _get_service_summary_for_item(item)
            if not summary:
                continue
            item_data = {
                'id': order.id,
                'service_type': item.item_type,
                **summary,
            }
            orders_data.append(item_data)

    return JsonResponse({'orders': orders_data})


# -----------------------------------------------------------------------------------------
# Agent orders detail page (unpaid/pending) – replaces popup with full page
# -----------------------------------------------------------------------------------------
@login_required
@permission_required('frontdesk.view_order', raise_exception=True)
def agent_orders_detail(request, agent_id):
    """Show all unpaid and pending orders for an agent with paid/remaining and Pay action."""
    agent = get_object_or_404(Agent, pk=agent_id)
    orders = Order.objects.filter(agent=agent).filter(status__in=['0', '1']).order_by('-created_at')

    order_rows = []
    for order in orders:
        paid_amount = OrderTransaction.objects.filter(order=order, isvoid=False).aggregate(
            total=Sum('amount')
        )['total'] or 0
        remaining = order.amount - paid_amount
        status_label = dict(Order.STATUS).get(order.status, order.status)

        # Customer names from order items
        customers = []
        for item in order.itemid_set.all():
            summary = _get_service_summary_for_item(item)
            name = summary.get('customer_name')
            if name:
                customers.append(name)
        order_rows.append({
            'order': order,
            'paid_amount': paid_amount,
            'remaining': remaining,
            'status_label': status_label,
            'customers': ', '.join(customers) if customers else '—',
        })

    context = {
        'agent': agent,
        'order_rows': order_rows,
    }
    return render(request, 'frontdesk/agent_orders_detail.html', context)


# -----------------------------------------------------------------------------------------
# Delete Order Item
# -----------------------------------------------------------------------------------------
@login_required
@permission_required('frontdesk.change_order', raise_exception=True)
def DeleItemView(request, item_id, form_id, empty):
    if (form_id == "other_form"):
        item = get_object_or_404(OtherServise, item_id=item_id)
    elif (form_id == "visa_form"):
        item = get_object_or_404(Visa, item_id=item_id)
    elif (form_id == "ticket_form"):
        item = get_object_or_404(TicketSale, item_id=item_id)
    else:
        return JsonResponse({"error": "something"}, status=500)
    order_id, should_void = _delete_order_item_and_update_financials(item, empty)

    if should_void:
        order = get_object_or_404(Order, id=order_id)
        sales_currency = get_sales_currency()
        _void_order(order, currency_id=sales_currency.id if sales_currency else None)
        m = "Order and item successfully deleted. Order voided."
        return JsonResponse({'status': 0, 'msg': m})

    return JsonResponse({'status': 1})


@transaction.atomic()
@login_required
@permission_required('frontdesk.change_order', raise_exception=True)
def DeleItem1View(request, item_id, form_id, empty):
    with transaction.atomic():
        if (form_id == "other_form"):
            item = get_object_or_404(OtherServise, item_id=item_id)
        elif (form_id == "visa_form"):
            item = get_object_or_404(Visa, item_id=item_id)
        elif (form_id == "ticket_form"):
            item = get_object_or_404(TicketSale, item_id=item_id)
        else:
            messages.error(request, "No Item Found")
            return redirect(reverse('orderlist'))
        order_id, should_void = _delete_order_item_and_update_financials(item, empty)

        if should_void:
            order = get_object_or_404(Order, id=order_id)
            sales_currency = get_sales_currency()
            _void_order(order, currency_id=sales_currency.id if sales_currency else None)
            messages.success(request, "Order and item successfully deleted. Order voided.")
            return HttpResponseRedirect(reverse_lazy('orderlist'))
        else:
            order = get_object_or_404(Order, id=order_id)
            messages.success(request, "Item successfully deleted. Redirecting to order edit page.")
            return redirect(reverse('edit-order', args=[order.id]))



# -----------------------------------------------------------------------------------------
# Update Order Item
# -----------------------------------------------------------------------------------------
@login_required
@permission_required('frontdesk.change_order', raise_exception=True)
def UpdateItemView(request):
    from backdesk.models import Payment
    response_json = request.POST
    response_json = json.dumps(response_json)
    data = json.loads(response_json)

    item_data = json.loads(data['item_data'])
    item_id = data['item_id']
    form_id = data['form_id']

    if form_id == "other_form":
        customer = get_object_or_404(CustomerInfo, id=item_data['id_customer'])
        item = get_object_or_404(OtherServise, item_id=item_id)
        old_payment_source = item.payment_source
        item.customer = customer
        item.service = item_data['id_service']
        item.remarks = item_data['id_remarks']
        item.value = item_data['id_value']
        item.payment = item_data.get('id_payment', item.payment)
        item.payment_source = item_data.get('id_payment_source', 'purchase_order')

    elif (form_id == "visa_form"):
        customer = get_object_or_404(CustomerInfo, id=item_data['id_visa-customer'])
        item = get_object_or_404(Visa, item_id=item_id)
        old_payment_source = item.payment_source
        item.customer = customer
        item.country = item_data['id_visa-country']
        item.visa_type = item_data['id_visa-visa_type']
        item.remarks = item_data['id_visa-remarks']
        item.value = item_data['id_visa-value']
        item.payment = item_data['id_visa-payment']
        item.payment_source = item_data.get('id_visa-payment_source', 'purchase_order')

    elif (form_id == "ticket_form"):
        customer = get_object_or_404(CustomerInfo, id=item_data['id_ticket-customer'])
        agency = get_object_or_404(Agency, id=item_data['id_ticket-agency'])
        item = get_object_or_404(TicketSale, item_id=item_id)
        old_payment_source = item.payment_source
        item.customer = customer
        item.sector = item_data['id_ticket-sector']
        item.agency = agency
        item.payment_source = item_data.get('id_ticket-payment_source', 'purchase_order')
        item.travel_date = item_data['id_ticket-travel_date']
        item.return_date = item_data['id_ticket-return_date']
        item.PNR = item_data['id_ticket-PNR']
        item.ticket_type = item_data['id_ticket-ticket_type']
        item.ticket_number = item_data['id_ticket-ticket_number']
        original_ticket_id = item_data.get('id_ticket-original_ticket') or None
        item.original_ticket = get_object_or_404(TicketSale, id=original_ticket_id) if original_ticket_id else None
        item.remarks = item_data['id_ticket-remarks']
        item.value = item_data['id_ticket-value']
        raw_payment = item_data['id_ticket-payment']
        if item.ticket_type == TicketSale.REFUND:
            item.payment = -abs(Decimal(str(raw_payment)))
        else:
            item.payment = Decimal(str(raw_payment))
    else:
        return JsonResponse({"error": "something"}, status=500)

    with transaction.atomic():
        item.save()
        # Keep deposit in sync when payment_source or (for deposit) value changes
        if old_payment_source == 'deposit' and item.payment_source != 'deposit':
            _reverse_deposit_for_item(item.item_id)
        elif old_payment_source != 'deposit' and item.payment_source == 'deposit':
            amount = Decimal(str(item.value))
            agency = item.agency
            agency.deposit_balance -= amount
            agency.save(update_fields=['deposit_balance', 'updated_at'])
            AgencyDepositTransaction.objects.create(
                agency=agency,
                amount=-amount,
                transaction_type='debit',
                description=f"Order payment - {item.__class__.__name__}",
                reference_item=item.item_id,
                created_by=request.user,
            )
            Payment.objects.create(
                item_number=item.item_id,
                agency=agency,
                payment_method='TRANSFER',
                bank_balance=None,
                amount=amount,
                description=f"From agency deposit - {item.__class__.__name__}",
                status='paid',
                created_by=request.user,
            )
            item.is_paid = True
            item.save(update_fields=['is_paid'])
        elif old_payment_source == 'deposit' and item.payment_source == 'deposit':
            # Apply only the amount difference (delta)
            _sync_deposit_after_item_edit(item, old_payment_source, request)

    return JsonResponse({
        'item_id': item.item_id.id,
    })


# -----------------------------------------------------------------------------------------
# Create Order
# -----------------------------------------------------------------------------------------
@transaction.atomic
@login_required
@permission_required('frontdesk.add_order', raise_exception=True)
def CreateOrderView(request):
    try:
        response_json = request.POST
        response_json = json.dumps(response_json)
        data = json.loads(response_json)
        item_data = json.loads(data['item_data'])
        order_data = json.loads(data['order_data'])
        form_id = data['form_id']
        sum = None
        order = None
        with transaction.atomic():
            if (order_data["same"] == "True"):
                order = get_object_or_404(Order, id=order_data['order_id'])
                sum = order.amount


            else:
                # create order
                rate = get_active_rate() or get_object_or_404(Rate, is_active=True)
                agent = get_object_or_404(Agent, id=order_data['agent'])
                order = Order.objects.create(agent=agent, rate=rate, created_by=request.user)
                sum = 0



            payment_source = 'purchase_order'
            if (form_id == "other_form"):
                payment_source = item_data.get('id_payment_source', 'purchase_order')
                item_id = ItemId.objects.create(order=order, item_type="OTHER")
                customer = get_object_or_404(CustomerInfo, id=item_data['id_customer'])
                agency = get_object_or_404(Agency, id=item_data['id_agency'])

                item = OtherServise.objects.create(
                    customer=customer, item_id=item_id,
                    agency=agency,
                    payment_source=payment_source,
                    service=item_data['id_service'], remarks=item_data['id_remarks'],
                    value=item_data['id_value'], payment=item_data['id_payment']
                )

            elif (form_id == "visa_form"):
                payment_source = item_data.get('id_visa-payment_source', 'purchase_order')
                item_id = ItemId.objects.create(order=order, item_type="VISA")

                customer = get_object_or_404(CustomerInfo, id=item_data['id_visa-customer'])
                agency = get_object_or_404(Agency, id=item_data['id_visa-agency'])

                item = Visa.objects.create(customer=customer, item_id=item_id,
                                           agency=agency,
                                           payment_source=payment_source,
                                           country=item_data['id_visa-country'],
                                           visa_type=item_data['id_visa-visa_type'],
                                           remarks=item_data['id_visa-remarks'],
                                           value=item_data['id_visa-value'], payment=item_data['id_visa-payment'],
                                           )
            elif (form_id == "ticket_form"):
                payment_source = item_data.get('id_ticket-payment_source', 'purchase_order')
                ticket_type = item_data['id_ticket-ticket_type']
                item_id = ItemId.objects.create(order=order, item_type="TICKET")
                customer = get_object_or_404(CustomerInfo, id=item_data['id_ticket-customer'])
                agency = get_object_or_404(Agency, id=item_data['id_ticket-agency'])

                original_ticket_id = item_data.get('id_ticket-original_ticket') or None
                original_ticket = None
                if original_ticket_id:
                    original_ticket = get_object_or_404(TicketSale, id=original_ticket_id)

                # For REFUND the customer payment must be negative (money going back)
                raw_payment = item_data['id_ticket-payment']
                if ticket_type == TicketSale.REFUND:
                    payment_val = -abs(Decimal(str(raw_payment)))
                else:
                    payment_val = Decimal(str(raw_payment))

                item = TicketSale.objects.create(
                    customer=customer,
                    item_id=item_id,
                    sector=item_data['id_ticket-sector'],
                    agency=agency,
                    payment_source=payment_source,
                    travel_date=item_data['id_ticket-travel_date'],
                    return_date=item_data['id_ticket-return_date'],
                    PNR=item_data['id_ticket-PNR'],
                    ticket_type=ticket_type,
                    ticket_number=item_data['id_ticket-ticket_number'],
                    original_ticket=original_ticket,
                    remarks=item_data['id_ticket-remarks'],
                    value=item_data['id_ticket-value'],
                    payment=payment_val,
                )

            # Deposit handling — skip for purchase_order REFUND (no money owed to airline)
            is_refund_purchase_order = (
                form_id == "ticket_form"
                and ticket_type == TicketSale.REFUND
                and payment_source == 'purchase_order'
            )

            if payment_source == 'deposit':
                agency = item.agency
                if form_id == "ticket_form" and ticket_type == TicketSale.REFUND:
                    # Airline returns money: credit deposit back by the refund value
                    refund_value = Decimal(str(item.value))
                    agency.deposit_balance += refund_value
                    agency.save(update_fields=['deposit_balance', 'updated_at'])
                    AgencyDepositTransaction.objects.create(
                        agency=agency,
                        amount=refund_value,
                        transaction_type='credit',
                        description=f"Airline refund credit - TicketSale",
                        reference_item=item.item_id,
                        created_by=request.user,
                    )
                    item.is_paid = True
                    item.save(update_fields=['is_paid'])
                else:
                    # Normal deposit debit (ISSUE or REISSUE)
                    amount = Decimal(str(item.value))
                    agency.deposit_balance -= amount
                    agency.save(update_fields=['deposit_balance', 'updated_at'])
                    AgencyDepositTransaction.objects.create(
                        agency=agency,
                        amount=-amount,
                        transaction_type='debit',
                        description=f"Order payment - {item.__class__.__name__}",
                        reference_item=item.item_id,
                        created_by=request.user,
                    )
                    item.is_paid = True
                    item.save(update_fields=['is_paid'])
                    Payment.objects.create(
                        item_number=item.item_id,
                        agency=agency,
                        payment_method='TRANSFER',
                        bank_balance=None,
                        amount=amount,
                        description=f"From agency deposit - {item.__class__.__name__}",
                        status='paid',
                        created_by=request.user,
                    )
            elif not is_refund_purchase_order:
                # purchase_order ISSUE/REISSUE: Payment record created as unpaid (handled in backdesk)
                # purchase_order REFUND: no Payment record — airline credit settled on next batch
                pass

            order.amount = Decimal(str(sum)) + Decimal(str(item.payment))
            order.save()

        # Return a JSON response with the order details
        return JsonResponse({
            'id': order.id,
            'agent': order.agent.id,
            'amount': order.amount,
            'item_id': item.item_id.id,
        })
    except IntegrityError as e:
        err_msg = str(e)
        import logging
        logging.getLogger(__name__).exception("CreateOrder IntegrityError: %s", err_msg)
        return JsonResponse({
            "error": f"Integrity Error: {err_msg}"
        }, status=400)
    except MultipleObjectsReturned:

        return JsonResponse({"error": "Multiple Object Returned "}, status=404)
    except ValidationError:
        return JsonResponse({"error": "Invalid Input"}, status=404)
    except Exception as e:
        import traceback
        return JsonResponse({
            "error": str(e),
            "detail": traceback.format_exc()
        }, status=400)

# -----------------------------------------------------------------------------------------
# Pay Order (single sales currency for all order payments)
# -----------------------------------------------------------------------------------------

class PayOrder(PermissionRequiredMixin, LoginRequiredMixin, View):
    permission_required = 'frontdesk.pay_order'

    def dispatch(self, request, *args, **kwargs):
        self.sales_currency = get_sales_currency()
        if not self.sales_currency:
            messages.error(request, "Sales currency is not configured. Please mark one currency as 'Sales currency' in Currencies.")
            return redirect('orderlist')
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, order_id):
        order = get_object_or_404(Order, id=order_id)
        instance = OrderTransaction(order=order, rate=order.rate, amount=order.amount, created_by=request.user)
        transaction_form = OrderTransactionForm(instance=instance)

        # All order payments are in sales currency
        paid_amount = OrderTransaction.objects.filter(
            order=order, currency=self.sales_currency, isvoid=False
        ).aggregate(Sum('amount'))['amount__sum'] or 0
        unpaid_amount = order.amount - paid_amount

        context = {
            "transaction_form": transaction_form,
            "order": order,
            "paid_amount": paid_amount,
            "remaining": order.remaining_amount,
            "unpaid_amount": unpaid_amount,
            "sales_currency": self.sales_currency,
        }
        return render(request, 'frontdesk/order_payment.html', context=context)

    def post(self, request, order_id):
        transaction_form = OrderTransactionForm(request.POST)
        if transaction_form.is_valid():
            instance = transaction_form.save(commit=False)
            instance.created_by = request.user
            instance.save()

            _ensure_item_transactions_for_order(instance.order, instance.order.rate)

            # All payments in sales currency
            paid_amount = OrderTransaction.objects.filter(
                order=instance.order, currency=instance.currency, isvoid=False
            ).aggregate(Sum('amount'))['amount__sum'] or 0
            remaining = instance.order.amount - paid_amount

            instance.order.remaining_amount = remaining
            if paid_amount >= instance.order.amount:
                instance.order.status = "2"
            elif paid_amount < instance.order.amount:
                instance.order.status = "1"
            else:
                instance.order.status = "0"

            instance.order.save()
            # add amount to the cashier balance
            try:
                _, created = get_cashier_balance(instance.currency, created_by=request.user)
                if created:
                    messages.info(request, f'Cashier balance for {instance.currency} created automatically.')
                adjust_cashier_balance(instance.currency, instance.amount)
                
            except Exception as e:
                # Log the error but don't break the payment flow
                import logging
                logger = logging.getLogger(__name__)
                logger.error(f"Error updating cashier balance: {str(e)}")
                messages.warning(request, f'Payment processed but cashier balance could not be updated: {str(e)}')
            messages.success(request, 'Payment processed successfully')
            
            response_data = {
                'redirect_url': reverse_lazy('orderlist'),
            }
            return JsonResponse(response_data)


class BulkPayOrder(PermissionRequiredMixin, LoginRequiredMixin, View):
    """Pay multiple orders at once with shared payment details."""
    permission_required = 'frontdesk.pay_order'

    def dispatch(self, request, *args, **kwargs):
        self.sales_currency = get_sales_currency()
        if not self.sales_currency:
            messages.error(request, "Sales currency is not configured.")
            return redirect('orderlist')
        return super().dispatch(request, *args, **kwargs)

    def get(self, request):
        order_ids = request.GET.getlist('orders')
        if not order_ids:
            messages.warning(request, "No orders selected.")
            return redirect('orderlist')
        orders = Order.objects.filter(id__in=order_ids, status__in=['0', '1']).order_by('id')
        if not orders.exists():
            messages.warning(request, "No payable orders found.")
            return redirect('orderlist')
        order_details = []
        total_remaining = Decimal('0')
        for order in orders:
            paid = OrderTransaction.objects.filter(order=order, isvoid=False).aggregate(
                total=Sum('amount'))['total'] or Decimal('0')
            remaining = order.amount - paid
            if remaining > 0:
                order_details.append({'order': order, 'paid': paid, 'remaining': remaining})
                total_remaining += remaining
        form = BulkPaymentForm()
        context = {
            'order_details': order_details,
            'total_remaining': total_remaining,
            'form': form,
            'sales_currency': self.sales_currency,
        }
        return render(request, 'frontdesk/order_payment_bulk.html', context)

    def post(self, request):
        order_ids = request.POST.getlist('orders')
        if not order_ids:
            messages.warning(request, "No orders selected.")
            return redirect('orderlist')
        form = BulkPaymentForm(request.POST)
        if not form.is_valid():
            orders = Order.objects.filter(id__in=order_ids, status__in=['0', '1'])
            order_details = []
            total_remaining = Decimal('0')
            for order in orders:
                paid = OrderTransaction.objects.filter(order=order, isvoid=False).aggregate(
                    total=Sum('amount'))['total'] or Decimal('0')
                remaining = order.amount - paid
                if remaining > 0:
                    order_details.append({'order': order, 'paid': paid, 'remaining': remaining})
                    total_remaining += remaining
            return render(request, 'frontdesk/order_payment_bulk.html', {
                'order_details': order_details, 'total_remaining': total_remaining,
                'form': form, 'sales_currency': self.sales_currency,
            })
        payment_type = form.cleaned_data['paymentType']
        check_num = form.cleaned_data.get('check_num')
        invoice_prefix = form.cleaned_data.get('invoice_prefix') or 'BLK'
        import time
        ts = int(time.time())
        orders = Order.objects.filter(id__in=order_ids, status__in=['0', '1']).select_related('rate')
        total_added_to_cashier = Decimal('0')
        with transaction.atomic():
            for order in orders:
                paid_amount = OrderTransaction.objects.filter(
                    order=order, currency=self.sales_currency, isvoid=False
                ).aggregate(Sum('amount'))['amount__sum'] or 0
                remaining = order.amount - paid_amount
                if remaining <= 0:
                    continue
                invoice_number = f"{invoice_prefix}-{order.id}-{ts}" if invoice_prefix else None
                trans = OrderTransaction.objects.create(
                    order=order,
                    rate=order.rate,
                    currency=self.sales_currency,
                    amount=remaining,
                    paymentType=payment_type,
                    check_num=check_num,
                    invoice_number=invoice_number,
                    created_by=request.user,
                )
                _ensure_item_transactions_for_order(order, order.rate)
                payment_amount = remaining
                paid_amount = OrderTransaction.objects.filter(
                    order=order, currency=self.sales_currency, isvoid=False
                ).aggregate(Sum('amount'))['amount__sum'] or 0
                remaining = order.amount - paid_amount
                order.remaining_amount = remaining
                order.status = "2" if paid_amount >= order.amount else "1"
                order.save()
                total_added_to_cashier += payment_amount
            try:
                adjust_cashier_balance(
                    self.sales_currency, total_added_to_cashier, created_by=request.user
                )
            except Exception as e:
                import logging
                logging.getLogger(__name__).error("Cashier balance update failed: %s", e)
        messages.success(request, f'Payment processed for {orders.count()} order(s).')
        return redirect('orderlist')


class OrderUpdateView(LoginRequiredMixin, PermissionRequiredMixin, SuccessMessageMixin, UpdateView):
    model = Order
    template_name = 'frontdesk/order_update_form.html'
    form_class = OrderUpdateForm
    success_url = reverse_lazy('orderlist')
    success_message = "Order Updated Successfully !"
    permission_required = 'frontdesk.change_order'

    def dispatch(self, request, *args, **kwargs):
        obj = self.get_object()
        if _order_has_payments(obj):
            messages.error(request, 'Cannot edit order that has payments.')
            return redirect('orderlist')
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        object = form.save(commit=False)
        object.created_by = self.request.user
        order_date = object.created_at

        for item in ItemId.objects.filter(order=object.id):
            if item.item_type == "TICKET":
                TicketSale.objects.filter(item_id=item).update(created_at=order_date)
            elif item.item_type == "VISA":
                Visa.objects.filter(item_id=item).update(created_at=order_date)
            elif item.item_type == "OTHER":
                OtherServise.objects.filter(item_id=item).update(created_at=order_date)

        return super(UpdateView, self).form_valid(form)


class TicketOrderUpdateView(LoginRequiredMixin, PermissionRequiredMixin, UpdateView):
    model = TicketSale
    template_name = 'frontdesk/ticketsale_update_form.html'
    form_class = TicketSaleCreateForm
    success_url = reverse_lazy('orderlist')
    permission_required = 'frontdesk.change_ticketsale'

    def dispatch(self, request, *args, **kwargs):
        obj = self.get_object()
        if _order_has_payments(obj.item_id.order):
            messages.error(request, 'Cannot edit order item when order has payments.')
            return redirect('orderlist')
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        old_payment_source = self.object.payment_source
        with transaction.atomic():
            object = form.save(commit=False)
            object.created_by = self.request.user
            item = get_object_or_404(ItemId, id=object.item_id.id)
            order = get_object_or_404(Order, id=item.order.id)
            order.amount = object.payment
            order.save()
            object.save()
            _sync_deposit_after_item_edit(object, old_payment_source, self.request)
        return super(UpdateView, self).form_valid(form)



class VisaOrderUpdateView(LoginRequiredMixin, PermissionRequiredMixin, UpdateView):
    model = Visa
    template_name = 'frontdesk/visa_update_form.html'
    form_class = VisaCreateForm
    success_url = reverse_lazy('orderlist')
    permission_required = 'frontdesk.change_visa'

    def dispatch(self, request, *args, **kwargs):
        obj = self.get_object()
        if _order_has_payments(obj.item_id.order):
            messages.error(request, 'Cannot edit order item when order has payments.')
            return redirect('orderlist')
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        old_payment_source = self.object.payment_source
        with transaction.atomic():
            object = form.save(commit=False)
            object.created_by = self.request.user
            item = get_object_or_404(ItemId, id=object.item_id.id)
            order = get_object_or_404(Order, id=item.order.id)
            order.amount = object.payment
            order.save()
            object.save()
            _sync_deposit_after_item_edit(object, old_payment_source, self.request)
        return super(UpdateView, self).form_valid(form)
class OtherOrderUpdateView(PermissionRequiredMixin, OwnerUpdateView):
    model = OtherServise
    template_name = 'frontdesk/other_update_form.html'
    form_class = OtherServiceCreateForm
    success_url = reverse_lazy('orderlist')
    permission_required = 'frontdesk.change_otherservise'

    def dispatch(self, request, *args, **kwargs):
        obj = self.get_object()
        if _order_has_payments(obj.item_id.order):
            messages.error(request, 'Cannot edit order item when order has payments.')
            return redirect('orderlist')
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        old_payment_source = self.object.payment_source
        with transaction.atomic():
            object = form.save(commit=False)
            object.created_by = self.request.user
            item = get_object_or_404(ItemId, id=object.item_id.id)
            order = get_object_or_404(Order, id=item.order.id)
            order.amount = object.payment
            order.save()
            object.save()
            _sync_deposit_after_item_edit(object, old_payment_source, self.request)
        return super(UpdateView, self).form_valid(form)


class TicketsaleDeleteView(PermissionRequiredMixin, SuccessMessageMixin, OwnerDeleteView):
    model = TicketSale
    template_name = 'frontdesk/ticketsale_confirm_delete.html'
    context_object_name = 'ticketsale'
    success_url = reverse_lazy('orderlist')
    success_message = "Service Deleted Successfully !"
    permission_required = 'frontdesk.delete_ticketsale'

    def dispatch(self, request, *args, **kwargs):
        obj = self.get_object()
        if _order_has_payments(obj.item_id.order):
            messages.error(request, 'Cannot delete order item when order has payments.')
            return redirect('orderlist')
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        with transaction.atomic():
            _reverse_deposit_for_item(self.object.item_id)
            return super().form_valid(form)


class VisaDeleteView(PermissionRequiredMixin, SuccessMessageMixin, OwnerDeleteView):
    model = Visa
    template_name = 'frontdesk/visa_confirm_delete.html'
    context_object_name = 'visa'
    success_url = reverse_lazy('orderlist')
    success_message = "Service Deleted Successfully !"
    permission_required = 'frontdesk.delete_visa'

    def dispatch(self, request, *args, **kwargs):
        obj = self.get_object()
        if _order_has_payments(obj.item_id.order):
            messages.error(request, 'Cannot delete order item when order has payments.')
            return redirect('orderlist')
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        with transaction.atomic():
            _reverse_deposit_for_item(self.object.item_id)
            return super().form_valid(form)


class OtherDeleteView(PermissionRequiredMixin, SuccessMessageMixin, OwnerDeleteView):
    model = OtherServise
    template_name = 'frontdesk/other_confirm_delete.html'
    context_object_name = 'other'
    success_url = reverse_lazy('orderlist')
    success_message = "Service Deleted Successfully !"
    permission_required = 'frontdesk.delete_otherservise'

    def dispatch(self, request, *args, **kwargs):
        obj = self.get_object()
        if _order_has_payments(obj.item_id.order):
            messages.error(request, 'Cannot delete order item when order has payments.')
            return redirect('orderlist')
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        with transaction.atomic():
            _reverse_deposit_for_item(self.object.item_id)
            return super().form_valid(form)


# -----------------------------------------------------------------------------------------
# PaxPayment — cash payout to customer for a REFUND ticket (purchase order source)
# -----------------------------------------------------------------------------------------

class PaxPaymentListView(LoginRequiredMixin, PermissionRequiredMixin, View):
    permission_required = 'frontdesk.view_ticketsale'

    def get(self, request):
        pax_payments = PaxPayment.objects.select_related(
            'ticket__customer', 'bank_balance__bank', 'created_by'
        ).order_by('-created_at')
        return render(request, 'frontdesk/paxpayment_list.html', {'paxpayment_list': pax_payments})


class PaxPaymentDetailView(LoginRequiredMixin, PermissionRequiredMixin, View):
    permission_required = 'frontdesk.view_ticketsale'

    def get(self, request, pk):
        paxpayment = get_object_or_404(
            PaxPayment.objects.select_related('ticket__customer', 'bank_balance__bank'), pk=pk
        )
        return render(request, 'frontdesk/paxpayment_detail.html', {'paxpayment': paxpayment})


class PaxPaymentCreateView(LoginRequiredMixin, PermissionRequiredMixin, View):
    permission_required = 'frontdesk.add_ticketsale'

    def get(self, request, ticket_id=None):
        initial = {}
        if ticket_id:
            ticket = get_object_or_404(TicketSale, pk=ticket_id, ticket_type=TicketSale.REFUND)
            initial['ticket'] = ticket
            # Pre-fill amount with the absolute value of the ticket payment
            from decimal import Decimal
            initial['amount'] = abs(ticket.payment)
        form = PaxPaymentForm(initial=initial)
        return render(request, 'frontdesk/paxpayment_form.html', {'form': form})

    def post(self, request, ticket_id=None):
        form = PaxPaymentForm(request.POST)
        if form.is_valid():
            pax = form.save(commit=False)
            pax.created_by = request.user
            with transaction.atomic():
                pax.save()
                # Deduct the payout amount from the selected bank balance
                pax.bank_balance.balance += pax.amount  # amount is already negative
                pax.bank_balance.save(update_fields=['balance', 'updated_at'])
            messages.success(request, f'Pax refund of {abs(pax.amount)} recorded for {pax.ticket.customer.name}.')
            return redirect('paxpayment-list')
        return render(request, 'frontdesk/paxpayment_form.html', {'form': form})


# -----------------------------agent-views--------------------


class AgentListView(PermissionRequiredMixin, OwnerListView):
    model = Agent
    template_name = 'frontdesk/agent_list.html'
    context_object_name = 'agent_list'
    permission_required = 'frontdesk.view_agent'


class AgentCreateView(PermissionRequiredMixin, SuccessMessageMixin, OwnerCreateView):
    model = Agent
    template_name = 'frontdesk/agent_form.html'
    form_class = AgentForm
    success_url = reverse_lazy('agent-list')
    success_message = "%(name)s Created Successfully !"
    permission_required = 'frontdesk.add_agent'


class AgentUpdateView(PermissionRequiredMixin, SuccessMessageMixin, OwnerUpdateView):
    model = Agent
    template_name = 'frontdesk/agent_update_form.html'
    form_class = AgentForm
    success_url = reverse_lazy('agent-list')
    context_object_name = 'agent'
    success_message = "%(name)s Updated Successfully !"
    permission_required = 'frontdesk.change_agent'


class AgentDeleteView(PermissionRequiredMixin, SuccessMessageMixin, OwnerDeleteView):
    model = Agent
    template_name = 'frontdesk/agent_confirm_delete.html'
    context_object_name = 'agent'
    success_url = reverse_lazy('agent-list')
    success_message = "Agent Deleted Successfully !"
    permission_required = 'frontdesk.delete_agent'


# -----------------------------agency-views--------------------


class AgencyListView(PermissionRequiredMixin, OwnerListView):
    model = Agency
    template_name = 'frontdesk/agency_list.html'
    context_object_name = 'agency_list'
    permission_required = 'frontdesk.view_agency'


class AgencyCreateView(PermissionRequiredMixin, OwnerCreateView):
    model = Agency
    template_name = 'frontdesk/agency_form.html'
    form_class = AgencyForm
    success_url = reverse_lazy('agency-list')
    success_message = "%(name)s Created Successfully !"
    permission_required = 'frontdesk.add_agency'


class AgencyUpdateView(PermissionRequiredMixin, SuccessMessageMixin, OwnerUpdateView):
    model = Agency
    template_name = 'frontdesk/agency_update_form.html'
    form_class = AgencyForm
    success_url = reverse_lazy('agency-list')
    context_object_name = 'agency'
    success_message = "%(name)s Updated Successfully !"
    permission_required = 'frontdesk.change_agency'


class AgencyDeleteView(PermissionRequiredMixin, OwnerDeleteView):
    model = Agency
    template_name = 'frontdesk/agency_confirm_delete.html'
    context_object_name = 'agency'
    success_url = reverse_lazy('agency-list')
    success_message = "Agency Deleted Successfully !"
    permission_required = 'frontdesk.delete_agency'


#-----------------------------Rate-views--------------------

class RateListView(PermissionRequiredMixin, OwnerListView):
    model = Rate
    template_name = 'frontdesk/rate_list.html'
    context_object_name = 'rate_list'
    permission_required = 'frontdesk.view_rate'


class RateCreateView(LoginRequiredMixin, PermissionRequiredMixin, CreateView):
    model = Rate
    template_name = 'frontdesk/rate_form.html'
    form_class = RateForm
    success_url = reverse_lazy('rate-list')
    permission_required = 'frontdesk.add_rate'

    def get_form_kwargs(self):
        kwargs = super(RateCreateView, self).get_form_kwargs()
        c = get_sales_currency()
        if c:
            kwargs['initial']['currency'] = c
        return kwargs

    def form_valid(self, form):
        bulk = Rate.objects.filter().update(is_active=False)

        object = form.save(commit=False)
        object.created_by = self.request.user
        object.save()
        return super(CreateView, self).form_valid(form)


class RateDeleteView(OwnerDeleteView):
    model = Rate
    template_name = 'frontdesk/rate_confirm_delete.html'
    context_object_name = 'rate'
    success_url = reverse_lazy('rate-list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['related_counts'] = self.object.get_related_counts()
        context['can_delete'] = self.object.can_delete()
        return context

    def delete(self, request, *args, **kwargs):
        """
        Override delete method to handle foreign key constraints
        """
        self.object = self.get_object()
        
        # Check if rate can be safely deleted
        if not self.object.can_delete():
            related_counts = self.object.get_related_counts()
            messages.error(
                request, 
                f"Cannot delete rate '{self.object.rate}' because it is being used by "
                f"{related_counts['orders']} orders, "
                f"{related_counts['item_transactions']} item transactions, and "
                f"{related_counts['order_transactions']} order transactions. "
                f"Please deactivate the rate instead or reassign related records."
            )
            return HttpResponseRedirect(self.success_url)
        
        # If no related records, proceed with deletion
        messages.success(request, f"Rate '{self.object.rate}' deleted successfully.")
        return super().delete(request, *args, **kwargs)


@login_required
@permission_required('frontdesk.deactivate_rate', raise_exception=True)
def deactivate_rate(request, pk):
    """
    Deactivate a rate instead of deleting it
    """
    rate = get_object_or_404(Rate, pk=pk)
    
    if rate.is_active:
        rate.is_active = False
        rate.save()
        messages.success(request, f"Rate '{rate.rate}' has been deactivated successfully.")
    else:
        messages.warning(request, f"Rate '{rate.rate}' is already inactive.")
    
    return HttpResponseRedirect(reverse_lazy('rate-list'))


@login_required
@permission_required('frontdesk.reactivate_rate', raise_exception=True)
def reactivate_rate(request, pk):
    """
    Reactivate a deactivated rate
    """
    rate = get_object_or_404(Rate, pk=pk)
    
    if not rate.is_active:
        rate.is_active = True
        rate.save()
        messages.success(request, f"Rate '{rate.rate}' has been reactivated successfully.")
    else:
        messages.warning(request, f"Rate '{rate.rate}' is already active.")
    
    return HttpResponseRedirect(reverse_lazy('rate-list'))


# -----------------------------------------------------------------------------------------
# User Management View
# -----------------------------------------------------------------------------------------

def user_login(request):
    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')
        user = authenticate(request, username=username, password=password)
        if user is not None:
            login(request, user)
            return redirect('home')
        else:
            messages.error(request, 'Invalid username or password. Please try again.')
            return render(request, 'login.html')
    return render(request, 'login.html')


def user_logout(request):
    logout(request)
    return render(request, 'logout.html')


class ChangePasswordView(PasswordChangeView):
    template_name = 'change_password.html'
    success_url = reverse_lazy('home')
