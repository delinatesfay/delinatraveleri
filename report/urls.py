from django.conf import settings
from django.conf.urls.static import static
from django.urls import path
from .views import sales, CashJournal, expenses, PettyCash, DateReport, income_statement, agency_deposit_transactions

urlpatterns = [
    path('sales', sales, name='sales'),
    path('cash-journal', CashJournal, name='cash-journal'),
    path('expense', expenses, name='expense'),
    path('pettycash', PettyCash, name='pettycash'),
    path('date-report', DateReport, name='date-report'),
    path('income-statement', income_statement, name='income-statement'),
    path('agency-deposit-transactions', agency_deposit_transactions, name='agency-deposit-transactions'),

    # ------------------- Cash Management ----------- #
    # path('cash/', CashManagementListView.as_view(), name='cashmanagement-list'),
    # path('cash/create/', CashManagementCreateView.as_view(), name='cashmanagement-create'),
    # path('cash/void/<int:cash_id>/', void_cash, name='cash-void'),
    # path('get_account/<pk>', get_account, name='get_account'),

    #------------------- Account ------------------------ #
    # path('account', AccountListView.as_view(), name='account-list'),
    # path('create/', AccountCreateView.as_view(), name='account-create'),

]
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
