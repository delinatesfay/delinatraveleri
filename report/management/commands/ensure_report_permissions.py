"""
Ensure Cashier, Accountant, and Manager groups have report permissions.
Run: python manage.py ensure_report_permissions
Use this if the Reports menu does not show for those roles (e.g. after DB restore or manual group edits).
"""
from django.core.management.base import BaseCommand
from django.contrib.auth.models import Group, Permission


REPORT_CODENAMES = [
    'view_sales',
    'view_cash_journal',
    'view_expense',
    'view_pettycash',
    'view_date_report',
    'view_income_statement',
]

GROUPS_AND_REPORTS = {
    'Cashier': ['view_sales', 'view_cash_journal', 'view_expense', 'view_pettycash', 'view_date_report'],
    'Accountant': REPORT_CODENAMES,
    'Manager': REPORT_CODENAMES,
}


class Command(BaseCommand):
    help = 'Ensure Cashier, Accountant, and Manager groups have report view permissions so the Reports menu shows.'

    def handle(self, *args, **options):
        perms = list(
            Permission.objects.filter(
                content_type__app_label='report',
                codename__in=REPORT_CODENAMES
            )
        )
        if not perms:
            self.stderr.write(
                self.style.ERROR(
                    'No report permissions found. Run: python manage.py migrate report'
                )
            )
            return

        self.stdout.write(f'Found {len(perms)} report permissions: {[p.codename for p in perms]}')

        for group_name, codenames in GROUPS_AND_REPORTS.items():
            group, created = Group.objects.get_or_create(name=group_name)
            to_add = [p for p in perms if p.codename in codenames]
            added = 0
            for p in to_add:
                if not group.permissions.filter(pk=p.pk).exists():
                    group.permissions.add(p)
                    added += 1
            self.stdout.write(
                self.style.SUCCESS(
                    f'Group "{group_name}": {"created" if created else "exists"}, added {added} report permission(s).'
                )
            )

        self.stdout.write(
            self.style.SUCCESS(
                'Done. Users in Cashier/Accountant/Manager may need to log out and log in again to see the Reports menu.'
            )
        )
