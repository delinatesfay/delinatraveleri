# Vouchers - commented out for now
# from django.contrib import messages
# from django.contrib.auth.mixins import PermissionRequiredMixin
# from django.contrib.messages.views import SuccessMessageMixin
# from django.shortcuts import redirect, get_object_or_404
# from django.urls import reverse_lazy
# from django.views.generic import ListView, CreateView, DetailView, TemplateView
# from django.db import transaction
# from django.contrib.auth.decorators import login_required, permission_required
#
#
# from .models import JobOrder, PaymentVoucher
# from .forms import JobOrderForm, PaymentVoucherForm
#
# class JobOrderListView(PermissionRequiredMixin, ListView):
#     model = JobOrder
#     template_name = 'invoice/joborder_list.html'
#     context_object_name = 'joborders'
#     permission_required = 'invoice.view_joborder'
#
# class JobOrderCreateView(SuccessMessageMixin, PermissionRequiredMixin, CreateView):
#     model = JobOrder
#     form_class = JobOrderForm
#     template_name = 'invoice/joborder_form.html'
#     success_url = reverse_lazy('invoice:joborder-list')
#     permission_required = 'invoice.add_joborder'
#     success_message = "Job Order created successfully!"
#
#     def form_valid(self, form):
#         with transaction.atomic():
#             form.instance.created_by = self.request.user
#             response = super().form_valid(form)
#             bank_balance = form.instance.bank_balance
#             bank_balance.balance += form.instance.amount
#             bank_balance.save()
#             return response
#
# class JobOrderDetailView(PermissionRequiredMixin, DetailView):
#     model = JobOrder
#     template_name = 'invoice/joborder_detail.html'
#     context_object_name = 'joborder'
#     permission_required = 'invoice.view_joborder'
#
# class PaymentVoucherListView(PermissionRequiredMixin, ListView):
#     model = PaymentVoucher
#     template_name = 'invoice/paymentvoucher_list.html'
#     context_object_name = 'vouchers'
#     permission_required = 'invoice.view_paymentvoucher'
#
# class PaymentVoucherCreateView(SuccessMessageMixin, PermissionRequiredMixin, CreateView):
#     model = PaymentVoucher
#     form_class = PaymentVoucherForm
#     template_name = 'invoice/paymentvoucher_form.html'
#     success_url = reverse_lazy('invoice:voucher-list')
#     permission_required = 'invoice.add_paymentvoucher'
#     success_message = "Payment Voucher created successfully!"
#
#     def form_valid(self, form):
#         with transaction.atomic():
#             form.instance.created_by = self.request.user
#             response = super().form_valid(form)
#             bank_balance = form.instance.bank_balance
#             bank_balance.balance -= form.instance.amount
#             bank_balance.save()
#             return response
#
# class PaymentVoucherDetailView(PermissionRequiredMixin, DetailView):
#     model = PaymentVoucher
#     template_name = 'invoice/paymentvoucher_detail.html'
#     context_object_name = 'voucher'
#     permission_required = 'invoice.view_paymentvoucher'
#
#
# @login_required
# @permission_required('invoice.void_joborder')
# def void_joborder(request, pk):
#     joborder = get_object_or_404(JobOrder, pk=pk)
#     if joborder.is_void:
#         messages.warning(request, "Job Order is already voided!")
#     else:
#         with transaction.atomic():
#             bank_balance = joborder.bank_balance
#             bank_balance.balance -= joborder.amount
#             bank_balance.save()
#             joborder.status = 'void'
#             joborder.is_void = True
#             joborder.save()
#             messages.success(request, "Job Order voided successfully!")
#     return redirect('invoice:joborder-list')
#
# @login_required
# @permission_required('invoice.void_voucher')
# def void_voucher(request, pk):
#     voucher = get_object_or_404(PaymentVoucher, pk=pk)
#     if voucher.is_void:
#         messages.warning(request, "Payment Voucher is already voided!")
#     else:
#         with transaction.atomic():
#             bank_balance = voucher.bank_balance
#             bank_balance.balance += voucher.amount
#             bank_balance.save()
#             voucher.status = 'void'
#             voucher.is_void = True
#             voucher.save()
#             messages.success(request, "Payment Voucher voided successfully!")
#     return redirect('invoice:voucher-list')
#
# @login_required
# def print_joborder(request, pk):
#     joborder = get_object_or_404(JobOrder, pk=pk)
#     context = {'joborder': joborder}
#     return render(request, 'invoice/print_templates/joborder_print.html', context)
#
# class PrintVoucherView(PermissionRequiredMixin, TemplateView):
#     template_name = 'invoice/print_templates/paymentvoucher_print.html'
#     permission_required = 'invoice.view_paymentvoucher'
#
#     def get_context_data(self, **kwargs):
#         context = super().get_context_data(**kwargs)
#         voucher = get_object_or_404(PaymentVoucher, pk=self.kwargs['pk'])
#         context['voucher'] = voucher
#         return context