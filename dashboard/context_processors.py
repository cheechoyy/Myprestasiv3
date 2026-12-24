"""Template context shared by every portal and public page."""

import base64
import json
from functools import lru_cache

from .mock_data import directory_source

from .i18n import (
    SUPPORTED_LANGUAGES,
    get_request_language,
    language_label,
    translation_catalog,
)


@lru_cache(maxsize=2)
def _catalog_b64(language):
    catalog_json = json.dumps(
        translation_catalog(language),
        ensure_ascii=False,
        separators=(',', ':'),
    ).encode('utf-8')
    return base64.b64encode(catalog_json).decode('ascii')


def language_context(request):
    language = getattr(request, 'current_lang', None)
    if language not in {'en', 'ms'}:
        language = get_request_language(request)

    # Base64 keeps the catalogue out of the visible HTML source, so English
    # pages do not contain stray Malay UI copy (and vice versa) merely because
    # the browser-side fallback dictionary is embedded in the document.
    return {
        'clinic_directory_source': directory_source(),
        'current_lang': language,
        'is_bm': language == 'ms',
        'html_lang': language,
        'language_options': SUPPORTED_LANGUAGES,
        'language_label': language_label(language),
        'i18n_catalog_b64': _catalog_b64(language),
    }
