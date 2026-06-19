# +++++++++++ DJANGO +++++++++++
# Copy this into your PythonAnywhere WSGI file (Web tab → WSGI configuration).
# Replace YOUR_USERNAME and secret values before saving.

import os
import sys

path = '/home/YOUR_USERNAME/delinatraveleri'
if path not in sys.path:
    sys.path.insert(0, path)

os.environ['DJANGO_SETTINGS_MODULE'] = 'TravelAgency.settings.production'

os.environ['DJANGO_SECRET_KEY'] = 'replace-with-a-long-random-secret'
os.environ['DJANGO_DEBUG'] = '0'
os.environ['DJANGO_ALLOWED_HOSTS'] = 'YOUR_USERNAME.pythonanywhere.com'
os.environ['DJANGO_CSRF_TRUSTED_ORIGINS'] = 'https://YOUR_USERNAME.pythonanywhere.com'

os.environ['DB_NAME'] = 'YOUR_USERNAME$travel'
os.environ['DB_USER'] = 'YOUR_USERNAME'
os.environ['DB_PASSWORD'] = 'your-mysql-password'
os.environ['DB_HOST'] = 'YOUR_USERNAME.mysql.pythonanywhere-services.com'
os.environ['DB_PORT'] = '3306'

from django.core.wsgi import get_wsgi_application
application = get_wsgi_application()
