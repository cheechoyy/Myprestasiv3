"""
Pseudonimisation identifier pesakit untuk MyPrestasi.

Token baharu menggunakan HMAC-SHA256 dengan pepper yang berasingan daripada
SECRET_KEY. Nilai asal (MRN/NRIC) tidak disimpan oleh fungsi ini.
"""

import hashlib
import hmac
import re
import uuid

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


_ALPHANUMERIC_RE = re.compile(r'[^A-Z0-9]+')
_REF2_PREFIX = 'REF2-'
_LEGACY_REF_PREFIX = 'REF-'
_CASE_PREFIX = 'CASE-'


def _pepper_bytes():
    pepper = getattr(settings, 'PATIENT_HASH_PEPPER', '')
    if isinstance(pepper, bytes):
        pepper = pepper.decode('utf-8', errors='strict')
    pepper = (pepper or '').strip()
    if not pepper:
        raise ImproperlyConfigured(
            'PATIENT_HASH_PEPPER mesti ditetapkan apabila DEBUG=False.'
        )
    return pepper.encode('utf-8')


def normalise_patient_identifier(value):
    """Uppercase dan kekalkan aksara alfanumerik ASCII sahaja."""
    raw = str(value or '').strip().upper()
    return _ALPHANUMERIC_RE.sub('', raw)


def hash_patient_ref(value):
    """
    Hasilkan token REF2-<32 hex uppercase> menggunakan HMAC-SHA256.

    Input kosong menghasilkan CASE-<24 hex uppercase> yang unik dan tidak
    bergantung pada tarikh, mengelakkan collision UNKNOWN-{date}.
    """
    normalised = normalise_patient_identifier(value)
    if not normalised:
        return f"{_CASE_PREFIX}{uuid.uuid4().hex[:24].upper()}"

    digest = hmac.new(
        _pepper_bytes(),
        normalised.encode('utf-8'),
        hashlib.sha256,
    ).hexdigest()[:32].upper()
    return f'{_REF2_PREFIX}{digest}'


def legacy_sha256_patient_ref(value):
    """Jana token REF-<16 hex> lama untuk bacaan/carian dual-read sahaja."""
    raw = (str(value or '')).strip().upper()
    if not raw:
        return ''
    digest = hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16].upper()
    return f'{_LEGACY_REF_PREFIX}{digest}'


def patient_lookup_tokens(value):
    """
    Pulangkan token carian dual-read: REF2, REF lama (jika dibenarkan), raw.

    Raw uppercase dikekalkan untuk padanan tepat rekod legacy yang belum
    dimigrasikan. Ia tidak disimpan semula oleh fungsi ini.
    """
    raw = (str(value or '')).strip().upper()
    if not raw:
        return []

    tokens = [hash_patient_ref(value), raw]
    if getattr(settings, 'PATIENT_HASH_LEGACY_READ', True):
        legacy_token = legacy_sha256_patient_ref(value)
        if legacy_token:
            tokens.insert(1, legacy_token)
    return tokens
