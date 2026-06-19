from .models import CompanyInfo


def company_info(request):
    """Make company info available to all templates."""
    try:
        company = CompanyInfo.objects.first()
        return {
            'company_info': company
        }
    except Exception:
        return {
            'company_info': None
        }


def report_menu_permissions(request):
    """Expose report menu visibility so Reports dropdown shows for Cashier, Accountant, Manager."""
    if not getattr(request, 'user', None) or not request.user.is_authenticated:
        return {'can_see_reports_menu': False}
    user = request.user
    can_see = (
        user.has_perm('report.view_sales')
        or user.has_perm('report.view_cash_journal')
        or user.has_perm('report.view_expense')
        or user.has_perm('report.view_pettycash')
        or user.has_perm('report.view_date_report')
        or user.has_perm('report.view_income_statement')
    )
    return {'can_see_reports_menu': can_see}
