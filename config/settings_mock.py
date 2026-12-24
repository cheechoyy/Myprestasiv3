"""Explicit local profile for an allowlisted, synthetic development workspace."""

from django.core.exceptions import ImproperlyConfigured as _ConfigurationError

from .mock_storage import check_tree as _check_tree
from .settings_base import *


CLINIC_DIRECTORY_SOURCE = "synthetic"

_root = BASE_DIR / ".local-dev"
if _root.exists(follow_symlinks=False):
    _check_tree(_root)
    if not _root.is_dir():
        raise _ConfigurationError("Mock storage must be a directory.")

DEBUG = True
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]"]
SECRET_KEY = "synthetic-local-development-only-never-use-in-production"
PATIENT_HASH_PEPPER = "synthetic-local-references-only"
PATIENT_HASH_LEGACY_READ = False
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": _root / "db.mock.sqlite3",
        "TEST": {"NAME": ":memory:"},
    }
}
MEDIA_ROOT = _root / "media"
STATIC_ROOT = _root / "staticfiles"
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
SESSION_COOKIE_NAME = "myprestasi_mock_session"
CSRF_COOKIE_NAME = "myprestasi_mock_csrf"


def preview_asset_policy(get_response):
    """Limit mock pages to local assets and the sources used by the templates."""
    def middleware(request):
        response = get_response(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'self'; form-action 'self'; object-src 'none'; "
            "script-src 'self' 'unsafe-inline' https://cdn.plot.ly/plotly-2.27.0.min.js "
            "https://cdn.tailwindcss.com https://cdn.jsdelivr.net/npm/jsqr@1.4.0/dist/jsQR.min.js; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; "
            "img-src 'self' data: blob: https://upload.wikimedia.org/wikipedia/commons/2/26/Coat_of_arms_of_Malaysia.svg; "
            "worker-src 'self' blob:"
        )
        response.headers["Referrer-Policy"] = "same-origin"
        return response

    return middleware


MIDDLEWARE = ["config.settings_mock.preview_asset_policy", *MIDDLEWARE]
