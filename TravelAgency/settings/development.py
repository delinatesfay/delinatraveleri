import os
from pathlib import Path

from dotenv import load_dotenv

from .base import *  # noqa: F403, F401

BASE_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(BASE_DIR / '.env')

DEBUG = os.environ.get('DJANGO_DEBUG', '1') == '1'

SECRET_KEY = os.environ.get(
    'DJANGO_SECRET_KEY',
    'django-insecure-#&et+#g4hkud75+^$yx8=8%#*r8n65vpdb8u)n4pv49dz9t4xp',
)

ALLOWED_HOSTS = env_list('DJANGO_ALLOWED_HOSTS', ['127.0.0.1', '192.168.1.11', 'localhost'])  # noqa: F405

TEMPLATES[0]['OPTIONS']['context_processors'] = [  # noqa: F405
    'django.template.context_processors.debug',
    *BASE_CONTEXT_PROCESSORS,  # noqa: F405
]

DATABASES = mysql_database()  # noqa: F405
