"""Settings for isolated checks and tests selected explicitly via --settings."""

from pathlib import Path as _Path
from tempfile import TemporaryDirectory as _TemporaryDirectory

from .settings_base import *


DEBUG = False
CLINIC_DIRECTORY_SOURCE = "test"
SECRET_KEY = "myprestasi-test-only-django-signing-key"
PATIENT_HASH_PEPPER = "myprestasi-test-only-patient-reference-pepper"
PATIENT_HASH_LEGACY_READ = True
ALLOWED_HOSTS = ["testserver"]
CSRF_TRUSTED_ORIGINS = []

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
        "TEST": {"NAME": ":memory:"},
    },
}

# Keep the directory owner alive until this process exits.
_test_directory = _TemporaryDirectory(prefix="myprestasi-test-")
_test_root = _Path(_test_directory.name)
MEDIA_ROOT = _test_root / "media"
STATIC_ROOT = _test_root / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
CACHES = {
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"},
}
SESSION_ENGINE = "django.contrib.sessions.backends.db"
