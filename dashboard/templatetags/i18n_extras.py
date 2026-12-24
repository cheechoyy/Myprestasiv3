"""Small bilingual template helpers (no GNU gettext ``.mo`` dependency)."""

from django import template

from ..i18n import normalize_language, translate

register = template.Library()


@register.simple_tag(takes_context=True, name='t')
def translate_tag(context, english, malay=None):
    """Render *english* or its Malay counterpart for the active session.

    ``{% t "System Settings" %}`` uses the shared catalogue.  An optional
    second argument provides an explicit Malay string for copy that is easier
    to keep beside the template:
    ``{% t "Save Preferences" "Simpan Keutamaan" %}``.
    """

    language = normalize_language(context.get('current_lang'))
    if malay is not None:
        return malay if language == 'ms' else english
    return translate(english, language)


@register.filter
def location_label(value):
    """Translate synthetic scope keys for display only, never for lookups."""
    from django.conf import settings

    if getattr(settings, 'CLINIC_DIRECTORY_SOURCE', '') != 'synthetic':
        return value
    return {
        'Demo State A (State)': 'Sarawak',
        'Demo State B (State)': 'Sabah',
        'Demo State A': 'Sarawak',
        'Demo State B': 'Sabah',
        'Demo Clinic A': 'Klinik Kesihatan Seri Harmoni',
        'Demo Clinic B': 'Klinik Kesihatan Seri Murni',
    }.get(value, value)
