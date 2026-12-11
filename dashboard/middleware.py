"""Request language resolution for session-backed English/Bahasa Melayu."""

from .i18n import LANGUAGE_SESSION_KEY, get_request_language, normalize_language


class LanguageSessionMiddleware:
    """Expose the active language to Django and normalise legacy values.

    The session remains the single source of truth so the preference survives
    redirects, form submissions, logins and role changes.  Legacy labels such
    as ``English (UK)`` and ``Bahasa Melayu`` are upgraded in place.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        stored = (
            request.session.get(LANGUAGE_SESSION_KEY)
            if hasattr(request, 'session') else None
        )
        language = normalize_language(stored)

        if stored is not None and stored != language:
            request.session[LANGUAGE_SESSION_KEY] = language

        request.current_lang = language
        request.LANGUAGE_CODE = language

        response = self.get_response(request)
        if 'Content-Language' not in response:
            response['Content-Language'] = language
        if 'Vary' not in response:
            response['Vary'] = 'Cookie'
        return response
