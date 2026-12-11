"""
Django settings for config project.
"""

from decouple import config
from django.core.exceptions import ImproperlyConfigured

from .settings_base import *

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = config('SECRET_KEY', default='django-insecure-your-secret-key-change-in-production')

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = config('DEBUG', default=True, cast=bool)

# PDPA pseudonymisation key. Keep this separate from SECRET_KEY in production.
PATIENT_HASH_PEPPER = config('PATIENT_HASH_PEPPER', default='').strip()
PATIENT_HASH_LEGACY_READ = config(
    'PATIENT_HASH_LEGACY_READ',
    default=True,
    cast=bool,
)
if not PATIENT_HASH_PEPPER:
    if DEBUG:
        # Development-only fallback. Production must provide an explicit
        # PATIENT_HASH_PEPPER environment variable.
        PATIENT_HASH_PEPPER = f'dev-patient-pepper::{SECRET_KEY}'
    else:
        raise ImproperlyConfigured(
            'PATIENT_HASH_PEPPER mesti ditetapkan apabila DEBUG=False.'
        )

ALLOWED_HOSTS = config('ALLOWED_HOSTS', default='127.0.0.1,localhost,cheechoyy.pythonanywhere.com', cast=lambda v: [s.strip() for s in v.split(',')])

CSRF_TRUSTED_ORIGINS = [
    'https://cheechoyy.pythonanywhere.com',
    'http://cheechoyy.pythonanywhere.com',
]

WSGI_APPLICATION = 'config.wsgi.application'

# Database

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}

STATIC_ROOT = BASE_DIR / 'staticfiles'
MEDIA_ROOT = BASE_DIR / 'media'
