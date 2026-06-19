from django.conf import settings
from django.conf.urls.static import static
from django.urls import path
from .views import *

urlpatterns = [
    path('', home, name='home'),
    # Authentication URL patterns
    path('accounts/login/', user_login, name='login'),
    path('accounts/logout/', user_logout, name='logout'),
    path('accounts/change-password/', ChangePasswordView.as_view(), name='change-password'),

    # ## ####Order
    path('order/', order, name='order'),
    path('edit-order/<int:order_id>/', editOrder, name='edit-order'),
    path('delete-order/<int:order_id>/', deleteOrder, name='delete-order'),
    path('confirm-delete-order/<int:order_id>/', ConfirmDeleteOrder, name='confirm-delete-order'),
    path('order-detail/<int:order_id>/', OrderDetail, name='order-detail'),
    path('update-order/<int:pk>/', OrderUpdateView.as_view(), name='update-order'),

    path('update-ticket/<int:pk>/', TicketOrderUpdateView.as_view(), name='update-ticket'),
    path('update-visa/<int:pk>/', VisaOrderUpdateView.as_view(), name='update-visa'),
    path('update-other/<int:pk>/', OtherOrderUpdateView.as_view(), name='update-other'),

    path('delete-ticket/<int:pk>/', TicketsaleDeleteView.as_view(), name='delete-ticket'),
    path('delete-visa/<int:pk>/', VisaDeleteView.as_view(), name='delete-visa'),
    path('delete-other/<int:pk>/', OtherDeleteView.as_view(), name='delete-other'),


    path('void-order-view/<int:order_id>/', voidOrderView, name='void-order-view'),
    path('void-order/<int:order_id>/<int:c_id>/', voidOrder, name='void-order'),
    # path('void-item/<int:item_id>/', voidItem, name='void-item'),
    path('order-trans-list/', OrderTransactionList, name='order-trans-list'),
    path('void-order-trans/<int:trans_id>/', voidOrderTransaction, name='void-order-trans'),
    # ################################### Customer Info ########################

    path('get-customer/<str:passport>/', getCustomer, name='get_customer'),
    path('customer-search/', search_customers, name='customer-search'),
    path('ticket-search/', search_tickets, name='ticket-search'),
    path('get-ticket/<int:ticket_id>/', get_ticket, name='get-ticket'),
    path('customer-create-ajax/', create_customer_ajax, name='customer-create-ajax'),
    path('customerinfo/<int:pk>/miles/add/', add_customer_miles, name='customer-miles-add'),
    path('customerinfo/miles/<int:pk>/delete/', delete_customer_miles, name='customer-miles-delete'),
    path('get-agent-unpaid-orders/<str:agent_name>/', get_agent_unpaid_orders, name='get-agent-unpaid-orders'),
    path('agent/<int:agent_id>/orders/', agent_orders_detail, name='agent-orders-detail'),
    path('customerinfo/', CustomerInfoListView.as_view(), name='customerinfo-list'),
    path('customerinfo/<int:pk>/', CustomerInfoDetailView.as_view(), name='customerinfo-detail'),
    path('customerinfo/create/', CustomerInfoCreateView.as_view(), name='customerinfo-create'),
    path('customerinfo/update/<int:pk>/', CustomerInfoUpdateView.as_view(), name='customerinfo-update'),
    path('customerinfo/delete/<int:pk>/', CustomerInfoDeleteView.as_view(), name='customerinfo-delete'),

    # ################################### Agent ########################

    path('agent/', AgentListView.as_view(), name='agent-list'),
    path('agent/create/', AgentCreateView.as_view(), name='agent-create'),
    path('agent/update/<int:pk>/', AgentUpdateView.as_view(), name='agent-update'),
    path('agent/delete/<int:pk>/', AgentDeleteView.as_view(), name='agent-delete'),

    # ################################### Agency ########################

    path('agency/', AgencyListView.as_view(), name='agency-list'),
    path('agency/create/', AgencyCreateView.as_view(), name='agency-create'),
    path('agency/update/<int:pk>/', AgencyUpdateView.as_view(), name='agency-update'),
    path('agency/delete/<int:pk>/', AgencyDeleteView.as_view(), name='agency-delete'),

    # ################################### Rate ########################

    path('rate/', RateListView.as_view(), name='rate-list'),
    path('rate/create/', RateCreateView.as_view(), name='rate-create'),
    path('rate/delete/<int:pk>/', RateDeleteView.as_view(), name='rate-delete'),
    path('rate/deactivate/<int:pk>/', deactivate_rate, name='rate-deactivate'),
    path('rate/reactivate/<int:pk>/', reactivate_rate, name='rate-reactivate'),

    # ################################### place order ############################
    path('create-order/', CreateOrderView, name='create-order'),
    path('update-item/', UpdateItemView, name='update-item'),
    path('delete-item1/<int:item_id>/<str:form_id>/<int:empty>/', DeleItem1View, name='delete-item1'),
    path('delete-item/<int:item_id>/<str:form_id>/<int:empty>/', DeleItemView, name='delete-item'),

    # ################################### Pax Payments############################

    path('orderlist/', orderlist, name='orderlist'),
    path('paxpayment/', PaxPaymentListView.as_view(), name='paxpayment-list'),
    path('paxpayment/<int:pk>/', PaxPaymentDetailView.as_view(), name='paxpayment-detail'),
    path('paxpayment/create/', PaxPaymentCreateView.as_view(), name='paxpayment-create'),
    path('paxpayment/create/<int:ticket_id>/', PaxPaymentCreateView.as_view(), name='paxpayment-create-for-ticket'),
    path('orderpayment/create/<int:order_id>', PayOrder.as_view(), name='order-payment'),
    path('orderpayment/bulk/', BulkPayOrder.as_view(), name='order-payment-bulk'),
]
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
