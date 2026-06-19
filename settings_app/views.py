import os
import datetime
import logging
import subprocess
import sys

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required, user_passes_test
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.contrib.auth.models import Group, Permission
from django.core.management import call_command
from django.db.models import Q
from django.http import FileResponse, HttpResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse_lazy
from django.views.generic import UpdateView

from .forms import CompanyInfoForm
from .models import CompanyInfo
from .mysql_finder import find_mysql_installations, mysql_client_paths


def _mysql_cli_name(base: str) -> str:
    return f'{base}.exe' if sys.platform == 'win32' else base


def staff_required(user):
    return user.is_authenticated and user.is_staff


@login_required
@user_passes_test(staff_required)
def group_permissions(request):
    """Manage group permissions: list groups and their permissions; allow adding/removing permissions."""
    groups = Group.objects.prefetch_related('permissions').order_by('name')
    all_permissions = Permission.objects.select_related('content_type').order_by('content_type__app_label', 'content_type__model', 'codename')

    if request.method == 'POST':
        group_id = request.POST.get('group_id')
        if group_id:
            group = get_object_or_404(Group, id=group_id)
            selected = request.POST.getlist('permissions')
            group.permissions.set(Permission.objects.filter(pk__in=selected))
            messages.success(request, f'Permissions updated for group "{group.name}".')
            return redirect('settings_app:group-permissions')

    # Group permissions by app for display
    perms_by_app = {}
    for p in all_permissions:
        key = f"{p.content_type.app_label}.{p.content_type.model}"
        if key not in perms_by_app:
            perms_by_app[key] = []
        perms_by_app[key].append(p)

    context = {
        'groups': groups,
        'all_permissions': all_permissions,
        'perms_by_app': perms_by_app,
    }
    return render(request, 'settings_app/group_permissions.html', context)

class CompanyInfoUpdateView(LoginRequiredMixin, PermissionRequiredMixin, UpdateView):
    model = CompanyInfo
    form_class = CompanyInfoForm
    template_name = 'settings_app/company_info_form.html'
    success_url = reverse_lazy('settings_app:company-info')
    permission_required = 'settings_app.change_companyinfo'

    def get_object(self, queryset=None):
        return CompanyInfo.objects.first() or CompanyInfo()

    def form_valid(self, form):
        messages.success(self.request, 'Company information updated successfully.')
        return super().form_valid(form)

logger = logging.getLogger(__name__)


@login_required
@permission_required('auth.view_user')
def backup_database(request):
    try:
        # Create backups directory if it doesn't exist
        backup_dir = os.path.join(settings.BASE_DIR, 'backups')
        os.makedirs(backup_dir, exist_ok=True)

        # Generate backup filename with timestamp
        timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
        backup_file = os.path.join(backup_dir, f'backup_{timestamp}.sql')

        # Get database settings
        db_settings = settings.DATABASES['default']
        
        # Collect candidate mysqldump paths from mysql_finder and system PATH
        installations = find_mysql_installations()
        mysqldump_paths = [path for path, exists in installations if exists]
        mysqldump_paths.append(_mysql_cli_name('mysqldump'))

        mysqldump_path = None
        for path in mysqldump_paths:
            if os.path.isfile(path) or path in (_mysql_cli_name('mysqldump'), 'mysqldump'):
                try:
                    subprocess.run([path, '--version'], capture_output=True, check=False)
                    mysqldump_path = path
                    break
                except FileNotFoundError:
                    continue

        if not mysqldump_path:
            raise Exception("mysqldump not found. Please ensure MySQL is installed and added to PATH")

        # Use environment variable for password instead of passing on command line
        env = os.environ.copy()
        env['MYSQL_PWD'] = db_settings['PASSWORD']

        # Construct mysqldump command
        command = [
            mysqldump_path,
            '--user=' + db_settings['USER'],
            '--host=' + db_settings['HOST'],
            '--port=' + str(db_settings['PORT']),
            '--databases',
            db_settings['NAME'],
            '--result-file=' + backup_file,
            '--skip-comments',
            '--skip-extended-insert',
            '--set-charset',
            '--default-character-set=utf8mb4',
            '--single-transaction',
            '--add-drop-database',
            '--add-drop-table'
        ]

        # Execute mysqldump
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        output, error = process.communicate()

        if process.returncode != 0:
            raise Exception(f"mysqldump failed: {error.decode()}")

        # Serve the file for download
        response = FileResponse(open(backup_file, 'rb'))
        response['Content-Type'] = 'application/sql'
        response['Content-Disposition'] = f'attachment; filename="backup_{timestamp}.sql"'
        
        messages.success(request, 'Database backup created successfully.')
        return response

    except Exception as e:
        messages.error(request, f'Error creating backup: {str(e)}')
        return redirect('settings_app:company-info')

@login_required
@permission_required('auth.view_user')
def restore_database(request):
    if request.method == 'POST' and request.FILES.get('backup_file'):
        try:
            backup_file = request.FILES['backup_file']
            
            # Save the uploaded file temporarily
            backups_dir = os.path.join(settings.BASE_DIR, 'backups')
            os.makedirs(backups_dir, exist_ok=True)
            temp_path = os.path.join(backups_dir, 'temp_restore.sql')
            with open(temp_path, 'wb+') as destination:
                for chunk in backup_file.chunks():
                    destination.write(chunk)

            # Get database settings
            db_settings = settings.DATABASES['default']
            
            # Derive possible mysql client paths from detected MySQL installations
            mysql_paths = mysql_client_paths()

            # Find working mysql path
            mysql_path = None
            for path in mysql_paths:
                if os.path.isfile(path) or path in (_mysql_cli_name('mysql'), 'mysql'):
                    try:
                        subprocess.run([path, '--version'], capture_output=True, check=False)
                        mysql_path = path
                        break
                    except FileNotFoundError:
                        continue

            if not mysql_path:
                raise Exception("mysql not found. Please ensure MySQL is installed and added to PATH")

            # Use environment variable for password instead of passing on command line
            env = os.environ.copy()
            env['MYSQL_PWD'] = db_settings['PASSWORD']

            # Construct mysql command
            command = [
                mysql_path,
                '--user=' + db_settings['USER'],
                '--host=' + db_settings['HOST'],
                '--port=' + str(db_settings['PORT']),
                db_settings['NAME'],
            ]

            # Execute mysql command
            with open(temp_path, 'r') as f:
                process = subprocess.Popen(
                    command,
                    stdin=f,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    env=env,
                )
                output, error = process.communicate()

            # Clean up temporary file
            os.remove(temp_path)

            if process.returncode != 0:
                raise Exception(f"mysql restore failed: {error.decode()}")

            messages.success(request, 'Database restored successfully.')
            return redirect('settings_app:company-info')

        except Exception as e:
            messages.error(request, f'Error restoring database: {str(e)}')
            return redirect('settings_app:company-info')

    return render(request, 'settings_app/restore_database.html')