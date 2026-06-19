import datetime
from decimal import Decimal
from django.contrib.auth.models import User
from django.db import models
from frontdesk.models import Currency, OrderTransaction, TicketSale, Visa, OtherServise


class Report(models.Model):
    """
    Placeholder model to attach report-view permissions.
    Used only for permission codenames: view_sales, view_cash_journal, view_expense,
    view_pettycash, view_date_report, view_income_statement.
    """
    name = models.CharField(max_length=50, blank=True)

    class Meta:
        verbose_name = "Report"
        verbose_name_plural = "Reports"
        permissions = [
            ("view_sales", "Can view sales report"),
            ("view_cash_journal", "Can view cash journal"),
            ("view_expense", "Can view expense report"),
            ("view_pettycash", "Can view petty cash report"),
            ("view_date_report", "Can view date report"),
            ("view_income_statement", "Can view income statement"),
            ("view_agency_deposit_report", "Can view agency deposit transaction report"),
        ]

    def __str__(self):
        return self.name or "Report"


class CashJournalModel:
    """
    Lightweight helper object used to render the cash journal.
    Not a Django model.
    """
    trans_date = ""
    name = ""
    reciept_num = ""
    voucher_num = ""
    collected = ""
    paid = ""
    isvoid = False
    bank = ""
    balance = ""

    def __init__(
        self,
        trans_date="",
        name="",
        reciept_num="",
        voucher_num="",
        collected="",
        paid="",
        isvoid=False,
        bank="",
        balance="",
    ):
        self.trans_date = trans_date
        self.name = name
        self.reciept_num = reciept_num
        self.voucher_num = voucher_num
        self.collected = collected
        self.paid = paid
        self.isvoid = isvoid
        self.bank = bank
        self.balance = balance

    @staticmethod
    def getSum(myObject):
        total = Decimal('0')
        for obj in myObject:
            if obj.collected not in ("", None):
                total += Decimal(str(obj.collected))
            if obj.paid not in ("", None):
                total += Decimal(str(obj.paid))
        return total

    @staticmethod
    def sortList(myList):
        """
        Sort a list of CashJournalModel entries by transaction date.
        """
        return sorted(myList, key=lambda x: x.trans_date)
