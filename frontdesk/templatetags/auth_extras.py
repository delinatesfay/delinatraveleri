from django import template
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType

register = template.Library()

@register.filter
def has_permission(user, permission_string):
    """
    Check if user has a specific permission
    Usage: {% if user|has_permission:"app.model.permission" %}
    """
    if not user.is_authenticated:
        return False
    
    if user.is_superuser:
        return True
    
    try:
        app_label, model, codename = permission_string.split('.')
        content_type = ContentType.objects.get(app_label=app_label, model=model)
        permission = Permission.objects.get(content_type=content_type, codename=codename)
        return user.has_perm(f"{app_label}.{codename}")
    except (ValueError, ContentType.DoesNotExist, Permission.DoesNotExist):
        return False

@register.filter
def has_any_permission(user, permissions):
    """
    Check if user has any of the specified permissions
    Usage: {% if user|has_any_permission:"app.model.permission1,app.model.permission2" %}
    """
    if not user.is_authenticated:
        return False
    
    if user.is_superuser:
        return True
    
    permission_list = [p.strip() for p in permissions.split(',')]
    for permission_string in permission_list:
        if has_permission(user, permission_string):
            return True
    return False

@register.filter
def has_all_permissions(user, permissions):
    """
    Check if user has all of the specified permissions
    Usage: {% if user|has_all_permissions:"app.model.permission1,app.model.permission2" %}
    """
    if not user.is_authenticated:
        return False
    
    if user.is_superuser:
        return True
    
    permission_list = [p.strip() for p in permissions.split(',')]
    for permission_string in permission_list:
        if not has_permission(user, permission_string):
            return False
    return True

@register.filter
def user_role(user):
    """
    Get the primary role of the user based on their groups
    """
    if not user.is_authenticated:
        return "Guest"
    
    if user.is_superuser:
        return "Superuser"
    
    if user.is_staff:
        return "Staff"
    
    # Check groups in order of hierarchy
    if user.groups.filter(name='Manager').exists():
        return "Manager"
    elif user.groups.filter(name='Accountant').exists():
        return "Accountant"
    elif user.groups.filter(name='Cashier').exists():
        return "Cashier"
    elif user.groups.filter(name='Sales').exists():
        return "Sales"
    
    return "User"

@register.filter
def can_edit_or_delete_customer(user, customer):
    """
    True if user may see Edit/Delete for this customer.
    Sales: only when customer has no transactions (ticket/visa/other); Manager/others with perm: always.
    """
    if not user.is_authenticated or customer is None:
        return False
    if user.is_superuser:
        return True
    if user.groups.filter(name='Manager').exists():
        return user.has_perm('frontdesk.change_customerinfo') or user.has_perm('frontdesk.delete_customerinfo')
    # Sales: allow only when customer has no transactions
    if user.groups.filter(name='Sales').exists():
        if not (user.has_perm('frontdesk.change_customerinfo') or user.has_perm('frontdesk.delete_customerinfo')):
            return False
        from frontdesk.models import TicketSale, Visa, OtherServise
        has_trans = (
            TicketSale.objects.filter(customer=customer).exists()
            or Visa.objects.filter(customer=customer).exists()
            or OtherServise.objects.filter(customer=customer).exists()
        )
        return not has_trans
    return user.has_perm('frontdesk.change_customerinfo') or user.has_perm('frontdesk.delete_customerinfo')


@register.simple_tag
def can_void(user, model_name):
    """
    Check if user can void a specific model
    Usage: {% can_void user "order" %}
    """
    if not user.is_authenticated:
        return False
    
    if user.is_superuser:
        return True
    
    # Map model names to their void permissions
    void_permissions = {
        'order': 'frontdesk.void_order',
        'payment': 'backdesk.void_payment',
        'expense': 'backdesk.void_expense',
        'transfer': 'backdesk.void_transfer',
        'deposit': 'backdesk.void_deposit',
        'exchange': 'backdesk.void_exchange',
        'loan': 'backdesk.void_loan',
        'voucher': 'invoice.void_voucher',
    }
    
    permission = void_permissions.get(model_name.lower())
    if permission:
        return user.has_perm(permission)
    
    return False
