from django.urls import path
from . import views

app_name = 'settings_app'

urlpatterns = [
    path('company-info/', views.CompanyInfoUpdateView.as_view(), name='company-info'),
    path('backup-database/', views.backup_database, name='backup-database'),
    path('restore-database/', views.restore_database, name='restore-database'),
    path('group-permissions/', views.group_permissions, name='group-permissions'),
]
