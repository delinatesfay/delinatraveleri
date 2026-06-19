from django.conf import settings
from django.conf.urls.static import static
from django.urls import path
from .views import *



urlpatterns = [
    # ------------------------ Cash Transfer ---------------------------------

    path('cashtransfer/', CashTransferListView.as_view(), name='cashtransfer-list'),
    path('cashtransfer/<int:pk>/', CashTransferDetailView.as_view(), name='cashtransfer-detail'),
    path('cashtransfer/create/', CashTransferCreateView.as_view(), name='cashtransfer-create'),
    path('void-transfer/<int:transfer_id>/', void_transfer, name='void-transfer'),

    # ------------------------ Expense ---------------------------------

    path('expense/', ExpenseListView.as_view(), name='expense-list'),
    path('expense/<int:pk>/', ExpenseDetailView.as_view(), name='expense-detail'),
    path('expense/create/', ExpenseCreateView.as_view(), name='expense-create'),
    path('expense/confirm/void/<int:expense_id>/', ConfirmVoidExpense, name='confirm-void-expense'),
    path('expense/void/<int:expense_id>/', void_expense, name='void-expense'),

   # ------------------------ Expense Type ---------------------------------

    path('expense/type/', ExpenseTypeListView.as_view(), name='expense-type-list'),
    path('expense/type/delete/<int:pk>/', ExpenseTypeDeleteView.as_view(), name='expense-type-delete'),
    path('expense/type/update/<int:pk>/', ExpenseTypeUpdateView.as_view(), name='expense-type-update'),
    path('expense/type/create/', ExpenseTypeCreateView.as_view(), name='expense-type-create'),

    # ------------------------ Payments ---------------------------------

    path('payments/', PaymentList, name='payments'),
    path('create_payment/<str:item>/<str:value>/<str:service>/<int:agency>/', PaymentCreateView.as_view(), name='create_payment'),
    path('void-payment/<int:payment_id>/', void_payment, name='void_payment'),
    path('agency/<int:pk>/', AgencyDetailView.as_view(), name='agency-detail'),
    path('agency-deposit/topup/', AgencyDepositTopUpView.as_view(), name='agency_deposit_topup'),
    path('agency-deposit/topup/<int:agency_id>/', AgencyDepositTopUpView.as_view(), name='agency_deposit_topup_for_agency'),
    path('agency-deposit/void/<int:transaction_id>/', void_agency_deposit, name='void_agency_deposit'),
    path('get_bankbalance/<pk>', get_bankbalance, name='get_bankbalance'),
#     path('print-purchase-invoice/<int:pk>/', print_purchase_invoice, name='print-purchase-invoice'),


    # ------------------------ Deposit ---------------------------------
    path('deposit/', DepositListView.as_view(), name='deposit-list'),
    path('deposit/<int:pk>/', DepositDetailView.as_view(), name='deposit-detail'),
    path('deposit/create/', DepositCreateView.as_view(), name='deposit-create'),
    path('deposit/void/<int:deposit_id>/', void_deposit, name='void-deposit'),
    # ------------------------ Bank Balance ---------------------------------
    path('bank/create/', create_bank_and_balance, name='create_bank_and_balance'),
    path('banks/', BankBalanceListView.as_view(), name='bankbalance-list'),
     # ------------------------ Currency Exchange ---------------------------------
     path('currency-exchange/', CurrencyExchangeListView.as_view(), name='currency-exchange-list'),
     path('currency-exchange/create/', CurrencyExchangeCreateView.as_view(), name='currency-exchange-create'),
     path('currency-exchange/<int:pk>/', CurrencyExchangeDetailView.as_view(), name='currency-exchange-detail'),
     path('currency-exchange/<int:pk>/void/', void_exchange, name='void-exchange'),
     path('get-bank-balances/<int:currency_id>/', get_bank_balances, name='get-bank-balances'),

     # ------------------------ Loans and Borrowings Exchange ---------------------------------

     path('loan-transaction/', LoanTransactionListView.as_view(), name='loan-transaction-list'),
     path('loan-transaction/create/', LoanTransactionCreateView.as_view(), name='loan-transaction-create'),
     path('loan-transaction/<int:pk>/', LoanTransactionDetailView.as_view(), name='loan-transaction-detail'),
     path('loan-transaction/<int:pk>/void/', void_loan_transaction, name='void-loan-transaction'),
     ]