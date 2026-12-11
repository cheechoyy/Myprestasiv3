"""Lightweight English/Bahasa Melayu language support for MyPrestasi.

The project intentionally does not depend on compiled GNU gettext ``.mo``
files.  Both language profiles must work immediately on Windows development
machines and on PythonAnywhere, so translations are kept in a small Python
catalogue and exposed through a context processor and a ``{% t %}`` tag.
"""

from __future__ import annotations

from .i18n_catalog import LEGACY_MS_TO_EN, UI_TRANSLATIONS

LANGUAGE_SESSION_KEY = 'language'
DEFAULT_LANGUAGE = 'en'
SUPPORTED_LANGUAGES = (
    ('en', 'English'),
    ('ms', 'Bahasa Melayu'),
)
SUPPORTED_LANGUAGE_CODES = frozenset(code for code, _label in SUPPORTED_LANGUAGES)

# Values written by older versions of the portal.  Keep these readable so a
# user does not lose their preference when this feature is deployed.
LEGACY_LANGUAGE_VALUES = {
    'english': 'en',
    'english (uk)': 'en',
    'english (us)': 'en',
    'en-gb': 'en',
    'en-us': 'en',
    'bahasa melayu': 'ms',
    'melayu': 'ms',
    'ms-my': 'ms',
    'malay': 'ms',
}

_MS_TO_EN = {malay: english for english, malay in UI_TRANSLATIONS.items()}
_MS_TO_EN.update(LEGACY_MS_TO_EN)


def normalize_language(value, default=DEFAULT_LANGUAGE):
    """Return a supported language code for *value*.

    Empty, unsupported and legacy values all resolve deterministically.  The
    normaliser is deliberately case/whitespace tolerant because old settings
    forms posted human-readable labels rather than ISO codes.
    """

    if value is None:
        return default
    candidate = str(value).strip().lower()
    if not candidate:
        return default
    if candidate in SUPPORTED_LANGUAGE_CODES:
        return candidate
    if candidate in LEGACY_LANGUAGE_VALUES:
        return LEGACY_LANGUAGE_VALUES[candidate]
    return default


def get_request_language(request):
    """Read and normalise the active language from the request session."""

    session = getattr(request, 'session', None)
    value = session.get(LANGUAGE_SESSION_KEY) if session is not None else None
    return normalize_language(value)


def set_request_language(request, value):
    """Persist a normalised language code in the session and return it."""

    language = normalize_language(value)
    request.session[LANGUAGE_SESSION_KEY] = language
    return language


def is_bahasa_melayu(language):
    return normalize_language(language) == 'ms'


def translate(text, language=DEFAULT_LANGUAGE):
    """Translate a known UI string without touching unknown/user content."""

    if not text:
        return text
    language = normalize_language(language)
    if language == 'ms':
        return UI_TRANSLATIONS.get(text, text)
    return _MS_TO_EN.get(text, text)


def translation_catalog(language=DEFAULT_LANGUAGE):
    """Return the exact-match catalogue consumed by the tiny browser runtime."""

    language = normalize_language(language)
    if language == 'ms':
        return dict(UI_TRANSLATIONS)
    return dict(_MS_TO_EN)


def language_label(language):
    language = normalize_language(language)
    return dict(SUPPORTED_LANGUAGES).get(language, 'English')
