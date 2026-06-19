from django.core.management.base import BaseCommand
from django.contrib.auth.models import Group, Permission
from django.db import transaction


class Command(BaseCommand):
    """
    Reset default permissions for core groups:
    - Sales
    - Cashier
    - Accountant
    - Manager

    IMPORTANT:
    This command mirrors the canonical permission setup defined in
    report/migrations/0002_create_groups_and_assign_permissions.py
    (plus follow‑up fixes), so it is safe to re‑run to "reset" groups to
    the intended defaults.
    """

    help = "Setup or reset user groups and permissions for Sales, Cashier, Accountant, and Manager roles"

    def handle(self, *args, **options):
        with transaction.atomic():
            sales_group, _ = Group.objects.get_or_create(name="Sales")
            cashier_group, _ = Group.objects.get_or_create(name="Cashier")
            accountant_group, _ = Group.objects.get_or_create(name="Accountant")
            manager_group, _ = Group.objects.get_or_create(name="Manager")

            self.stdout.write(self.style.SUCCESS("Groups ensured: Sales, Cashier, Accountant, Manager"))

            self._setup_sales_permissions(sales_group)
            self._setup_cashier_permissions(cashier_group)
            self._setup_accountant_permissions(accountant_group)
            self._setup_manager_permissions(manager_group)

            self.stdout.write(self.style.SUCCESS("All group permissions reset to defaults."))

    # --- Internal helpers -------------------------------------------------

    def _assign_codename_permissions(self, group: Group, permissions_spec):
        """
        permissions_spec: iterable of (app_label, codename)
        This will REPLACE the group's permissions with the resolved set.
        """
        perms_to_set = []
        for app_label, codename in permissions_spec:
            perm = Permission.objects.filter(
                content_type__app_label=app_label,
                codename=codename,
            ).first()
            if perm:
                perms_to_set.append(perm)
            else:
                self.stdout.write(
                    self.style.WARNING(f"Permission {app_label}.{codename} not found")
                )

        group.permissions.set(perms_to_set)
        self.stdout.write(self.style.SUCCESS(f"{group.name}: {len(perms_to_set)} permissions assigned"))

    # --- Group-specific setups (mirror report 0002 + follow-ups) ---------

    def _setup_sales_permissions(self, group: Group):
        """
        SALES: create, edit, view – Sales menu + dashboard.
        Order/order item: edit or delete only if no payment.
        Agents/Agencies: create and view only.
        NO Pax Payments (order transaction list).
        """
        permissions = [
            # Dashboard / home (orders)
            ("frontdesk", "view_order"),
            ("frontdesk", "add_order"),
            ("frontdesk", "change_order"),
            ("frontdesk", "delete_order"),

            # Customer
            ("frontdesk", "view_customerinfo"),
            ("frontdesk", "add_customerinfo"),
            ("frontdesk", "change_customerinfo"),
            ("frontdesk", "delete_customerinfo"),

            # Order items (ticket, visa, other)
            ("frontdesk", "view_ticketsale"),
            ("frontdesk", "add_ticketsale"),
            ("frontdesk", "change_ticketsale"),
            ("frontdesk", "delete_ticketsale"),

            ("frontdesk", "view_visa"),
            ("frontdesk", "add_visa"),
            ("frontdesk", "change_visa"),
            ("frontdesk", "delete_visa"),

            ("frontdesk", "view_otherservise"),
            ("frontdesk", "add_otherservise"),
            ("frontdesk", "change_otherservise"),
            ("frontdesk", "delete_otherservise"),

            # Agents: create & view only
            ("frontdesk", "view_agent"),
            ("frontdesk", "add_agent"),

            # Agencies: create & view only
            ("frontdesk", "view_agency"),
            ("frontdesk", "add_agency"),
        ]

        self._assign_codename_permissions(group, permissions)

    def _setup_cashier_permissions(self, group: Group):
        """
        CASHIER: create, view – order payments, airline payments,
        job order/voucher, transfer, deposit, expense, loans.
        View reports (sales, cash journal, petty cash, date report).
        Create rate, expense type; view bank balance.
        """
        permissions = [
            ("frontdesk", "view_order"),
            ("frontdesk", "view_ordertransaction"),
            ("frontdesk", "pay_order"),

            ("frontdesk", "view_rate"),
            ("frontdesk", "add_rate"),

            ("invoice", "view_joborder"),
            ("invoice", "add_joborder"),
            ("invoice", "view_paymentvoucher"),
            ("invoice", "add_paymentvoucher"),

            ("backdesk", "view_payment"),
            ("backdesk", "add_payment"),

            ("backdesk", "view_deposit"),
            ("backdesk", "add_deposit"),

            ("backdesk", "view_expense"),
            ("backdesk", "add_expense"),

            ("backdesk", "view_cashtransfer"),
            ("backdesk", "add_cashtransfer"),

            ("backdesk", "view_currencyexchange"),
            ("backdesk", "add_currencyexchange"),

            ("backdesk", "view_loantransaction"),
            ("backdesk", "add_loantransaction"),

            ("backdesk", "view_bankbalance"),

            ("backdesk", "view_expensetype"),
            ("backdesk", "add_expensetype"),

            ("report", "view_sales"),
            ("report", "view_cash_journal"),
            ("report", "view_expense"),
            ("report", "view_pettycash"),
            ("report", "view_date_report"),
        ]

        self._assign_codename_permissions(group, permissions)

    def _setup_accountant_permissions(self, group: Group):
        """
        ACCOUNTANT: view only – order list, Pax payments, airline payment,
        reports, vouchers and job orders.
        """
        permissions = [
            ("frontdesk", "view_order"),
            ("frontdesk", "view_ordertransaction"),

            ("backdesk", "view_payment"),
            ("backdesk", "view_deposit"),
            ("backdesk", "view_expense"),
            ("backdesk", "view_cashtransfer"),
            ("backdesk", "view_bankbalance"),
            ("backdesk", "view_currencyexchange"),
            ("backdesk", "view_loantransaction"),

            ("invoice", "view_joborder"),
            ("invoice", "view_paymentvoucher"),

            ("report", "view_sales"),
            ("report", "view_cash_journal"),
            ("report", "view_expense"),
            ("report", "view_pettycash"),
            ("report", "view_date_report"),
            ("report", "view_income_statement"),
        ]

        self._assign_codename_permissions(group, permissions)

    def _setup_manager_permissions(self, group: Group):
        """
        MANAGER: full CRUD + void on everything (within the app) except admin.
        Mirrors manager_perms in report 0002, including add_bankbalance.
        """
        permissions = [
            # Frontdesk
            ("frontdesk", "view_order"),
            ("frontdesk", "add_order"),
            ("frontdesk", "change_order"),
            ("frontdesk", "delete_order"),
            ("frontdesk", "void_order"),
            ("frontdesk", "view_ordertransaction"),
            ("frontdesk", "pay_order"),
            ("frontdesk", "void_order_transaction"),

            ("frontdesk", "view_customerinfo"),
            ("frontdesk", "add_customerinfo"),
            ("frontdesk", "change_customerinfo"),
            ("frontdesk", "delete_customerinfo"),

            ("frontdesk", "view_agent"),
            ("frontdesk", "add_agent"),
            ("frontdesk", "change_agent"),
            ("frontdesk", "delete_agent"),

            ("frontdesk", "view_agency"),
            ("frontdesk", "add_agency"),
            ("frontdesk", "change_agency"),
            ("frontdesk", "delete_agency"),

            ("frontdesk", "view_rate"),
            ("frontdesk", "add_rate"),
            ("frontdesk", "deactivate_rate"),
            ("frontdesk", "reactivate_rate"),

            ("frontdesk", "view_ticketsale"),
            ("frontdesk", "add_ticketsale"),
            ("frontdesk", "change_ticketsale"),
            ("frontdesk", "delete_ticketsale"),

            ("frontdesk", "view_visa"),
            ("frontdesk", "add_visa"),
            ("frontdesk", "change_visa"),
            ("frontdesk", "delete_visa"),

            ("frontdesk", "view_otherservise"),
            ("frontdesk", "add_otherservise"),
            ("frontdesk", "change_otherservise"),
            ("frontdesk", "delete_otherservise"),

            # Backdesk
            ("backdesk", "view_payment"),
            ("backdesk", "add_payment"),
            ("backdesk", "void_payment"),

            ("backdesk", "view_deposit"),
            ("backdesk", "add_deposit"),
            ("backdesk", "void_deposit"),

            ("backdesk", "view_expense"),
            ("backdesk", "add_expense"),
            ("backdesk", "void_expense"),

            ("backdesk", "view_cashtransfer"),
            ("backdesk", "add_cashtransfer"),
            ("backdesk", "void_transfer"),

            ("backdesk", "view_bankbalance"),
            ("backdesk", "add_bankbalance"),

            ("backdesk", "view_currencyexchange"),
            ("backdesk", "add_currencyexchange"),
            ("backdesk", "void_exchange"),

            ("backdesk", "view_loantransaction"),
            ("backdesk", "add_loantransaction"),
            ("backdesk", "void_loan"),

            ("backdesk", "view_expensetype"),
            ("backdesk", "add_expensetype"),
            ("backdesk", "change_expensetype"),
            ("backdesk", "delete_expensetype"),

            # Invoice
            ("invoice", "view_joborder"),
            ("invoice", "add_joborder"),
            ("invoice", "void_joborder"),

            ("invoice", "view_paymentvoucher"),
            ("invoice", "add_paymentvoucher"),
            ("invoice", "void_voucher"),

            # Report
            ("report", "view_sales"),
            ("report", "view_cash_journal"),
            ("report", "view_expense"),
            ("report", "view_pettycash"),
            ("report", "view_date_report"),
            ("report", "view_income_statement"),

            # Settings (company info)
            ("settings_app", "view_companyinfo"),
            ("settings_app", "change_companyinfo"),
        ]

        self._assign_codename_permissions(group, permissions)
