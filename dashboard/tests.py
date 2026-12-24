import hashlib
import json
import re
import shutil
import tempfile
from datetime import date, datetime, timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .cusum import CusumParameters, bernoulli_cusum
from .models import (
    CPDClaim,
    CusumEpisode,
    CusumSnapshot,
    DocumentationLog,
    EmotionalReflection,
    HODFeedback,
    InnovationProject,
    MentorshipSession,
    MyPSQFeedback,
    PeerKudos,
    PolicyDeclaration,
    PolicyItemResponse,
    ProcedureLog,
    ProductivityLog,
    UserProfile,
)
from .privacy import (
    hash_patient_ref,
    legacy_sha256_patient_ref,
    normalise_patient_identifier,
    patient_lookup_tokens,
)
from .services import (
    _kkm_hba1c_result,
    build_cpd_trajectory,
    calculate_pri_score,
    get_fms_clinical_score,
    get_fms_new_patient_registrations,
    get_fms_outcome_cusum,
    get_fms_patient_monitoring,
    get_module_scores,
)
from .views import (
    MAX_CPD_CERTIFICATE_SIZE,
    POLICY_MULTI_OPTIONS,
    _average_reflection_domains,
    _build_hod_module_scorecards,
    _parse_datetime_value,
)


class ParseDatetimeValueTests(TestCase):
    def test_naive_datetime_is_made_timezone_aware(self):
        parsed = _parse_datetime_value('2026-10-20T09:30')

        self.assertTrue(timezone.is_aware(parsed))
        self.assertEqual(parsed.utcoffset(), timedelta(hours=8))
        self.assertEqual(parsed.year, 2026)
        self.assertEqual(parsed.hour, 9)
        self.assertEqual(parsed.minute, 30)

    def test_invalid_datetime_returns_default(self):
        self.assertIsNone(_parse_datetime_value('not-a-datetime'))


class DocumentationLogPhase2Tests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='doc_test_user')
        UserProfile.objects.create(
            user=self.user,
            role='STAFF',
            department='CTS',
        )
        self.client.force_login(self.user)

    def test_documentation_persists_phase1_fields(self):
        response = self.client.post(
            reverse('staff_dashboard') + '?section=Documentation',
            {
                'form_type': 'doc',
                'patient_id': 'RN123456',
                'encounter_type': 'Outpatient Consultation',
                'encounter_at': '2026-10-20T09:00',
                'completed_at': '2026-10-20T11:30',
                'reason': 'System/Network down',
                'reason_remarks': 'Server downtime',
            },
        )

        self.assertEqual(response.status_code, 302)
        log = DocumentationLog.objects.get(officer=self.user)
        self.assertEqual(log.encounter_type, 'Outpatient Consultation')
        self.assertEqual(log.encounter_at, datetime(2026, 10, 20, 9, 0, tzinfo=timezone.get_default_timezone()))
        self.assertEqual(log.completed_at, datetime(2026, 10, 20, 11, 30, tzinfo=timezone.get_default_timezone()))
        self.assertTrue(timezone.is_aware(log.encounter_at))
        self.assertTrue(timezone.is_aware(log.completed_at))
        self.assertEqual(log.delay_hours, 2.5)
        self.assertEqual(log.delay_reason_category, 'System/Network down')
        self.assertEqual(log.delay_reason_remarks, 'Server downtime')
        self.assertEqual(
            log.reason_for_delay,
            'System/Network down — Server downtime',
        )
        self.assertTrue(log.is_ontime)
        self.assertTrue(log.patient_id.startswith('REF2-'))

    def test_documentation_uses_null_for_optional_fields(self):
        response = self.client.post(
            reverse('staff_dashboard') + '?section=Documentation',
            {
                'form_type': 'doc',
                'patient_id': 'RN654321',
                'encounter_at': '2026-10-21T08:00',
                'completed_at': '2026-10-21T08:30',
                'encounter_type': '',
                'reason': '',
                'reason_remarks': '',
            },
        )

        self.assertEqual(response.status_code, 302)
        log = DocumentationLog.objects.get(officer=self.user)
        self.assertIsNone(log.encounter_type)
        self.assertIsNone(log.delay_reason_category)
        self.assertIsNone(log.delay_reason_remarks)
        self.assertIsNone(log.reason_for_delay)
        self.assertTrue(log.is_ontime)


class PatientPrivacyTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='privacy_test_user')
        UserProfile.objects.create(
            user=self.user,
            role='STAFF',
            department='CTS',
        )
        self.client.force_login(self.user)

    def test_hash_is_deterministic_hmac_token(self):
        first = hash_patient_ref('680718-01-2337')
        second = hash_patient_ref('680718-01-2337')

        self.assertEqual(first, second)
        self.assertRegex(first, r'^REF2-[0-9A-F]{32}$')

    def test_different_pepper_changes_token(self):
        with self.settings(PATIENT_HASH_PEPPER='pepper-one'):
            first = hash_patient_ref('RN123456')
        with self.settings(PATIENT_HASH_PEPPER='pepper-two'):
            second = hash_patient_ref('RN123456')

        self.assertNotEqual(first, second)

    def test_nric_with_and_without_dashes_normalises_to_same_token(self):
        dashed = '680718-01-2337'
        plain = '680718012337'

        self.assertEqual(
            normalise_patient_identifier(dashed),
            normalise_patient_identifier(plain),
        )
        self.assertEqual(
            hash_patient_ref(dashed),
            hash_patient_ref(plain),
        )

    def test_blank_identifier_uses_unique_case_token(self):
        first = hash_patient_ref('')
        second = hash_patient_ref(None)

        self.assertRegex(first, r'^CASE-[0-9A-F]{24}$')
        self.assertRegex(second, r'^CASE-[0-9A-F]{24}$')
        self.assertNotEqual(first, second)

    def test_lookup_tokens_support_ref2_legacy_ref_and_raw(self):
        raw = 'RN-123456'
        legacy = 'REF-' + hashlib.sha256(
            raw.upper().encode('utf-8')
        ).hexdigest()[:16].upper()

        tokens = patient_lookup_tokens(raw)

        self.assertIn(hash_patient_ref(raw), tokens)
        self.assertIn(legacy, tokens)
        self.assertIn(raw, tokens)
        self.assertEqual(legacy_sha256_patient_ref(raw), legacy)

    def test_documentation_success_message_and_str_do_not_expose_raw_id(self):
        raw = 'RN-SECRET-123'
        response = self.client.post(
            reverse('staff_dashboard') + '?section=Documentation',
            {
                'form_type': 'doc',
                'patient_id': raw,
                'encounter_at': '2026-10-20T09:00',
                'completed_at': '2026-10-20T11:30',
            },
        )

        log = DocumentationLog.objects.get(officer=self.user)
        message_text = ' '.join(
            str(message) for message in get_messages(response.wsgi_request)
        )

        self.assertIn('REF2-', log.patient_id)
        self.assertNotIn(raw, log.patient_id)
        self.assertNotIn(raw, str(log))
        self.assertIn(log.patient_id, message_text)
        self.assertNotIn(raw, message_text)

    def test_legacy_raw_documentation_id_is_redacted_in_str(self):
        log = DocumentationLog(
            officer=self.user,
            patient_id='RN-RAW-LEGACY-999',
        )

        self.assertNotIn('RN-RAW-LEGACY-999', str(log))
        self.assertIn('[REDACTED]', str(log))


class CPDClaimPhase2Tests(TestCase):
    def setUp(self):
        copy_patcher = patch('django.test.client.copy', new=lambda value: value)
        copy_patcher.start()
        self.addCleanup(copy_patcher.stop)

        self.media_root = tempfile.mkdtemp(prefix='myprestasi-cpd-')
        self.media_override = override_settings(MEDIA_ROOT=self.media_root)
        self.media_override.enable()
        self.addCleanup(self.media_override.disable)
        self.addCleanup(
            lambda: shutil.rmtree(self.media_root, ignore_errors=True)
        )

        self.user = User.objects.create_user(username='cpd_test_user')
        UserProfile.objects.create(
            user=self.user,
            role='STAFF',
            department='CTS',
        )
        self.client.force_login(self.user)

    def _post_cpd(self, **overrides):
        data = {
            'form_type': 'cpd',
            'tajuk': 'Advanced Cardiac Life Support',
            'category': 'A2 - Seminar / Workshop',
            'kkm_domain': 'NCD',
            'sub_category': 'ONE AND A HALF DAYS',
            'role': 'ATTENDEE',
            'start_date': '2026-10-10',
            'end_date': '2026-10-12',
        }
        data.update(overrides)
        return self.client.post(
            reverse('staff_dashboard') + '?section=CPD',
            data,
        )

    def _pdf_file(self, name='certificate.pdf'):
        return SimpleUploadedFile(
            name,
            b'%PDF-1.4\n1 0 obj\n<<>>\nendobj\n',
            content_type='application/pdf',
        )

    def test_cpd_persists_end_date_and_certificate(self):
        response = self._post_cpd(proof=self._pdf_file())

        self.assertEqual(response.status_code, 302)
        claim = CPDClaim.objects.get(officer=self.user)
        self.assertEqual(claim.end_date, date(2026, 10, 12))
        self.assertEqual(claim.status, 'PENDING')
        self.assertEqual(claim.kkm_domain, 'NCD')
        self.assertEqual(claim.points, 12)
        self.assertTrue(claim.certificate.name.startswith('cpd_certificates/'))
        self.assertTrue(
            claim.certificate.storage.exists(claim.certificate.name)
        )

    def test_cpd_accepts_supported_certificate_extensions(self):
        supported_files = [
            ('certificate.pdf', b'%PDF-1.4\n...', 'application/pdf'),
            ('certificate.jpg', b'\xff\xd8\xff\xe0\x00\x10JFIF', 'image/jpeg'),
            ('certificate.jpeg', b'\xff\xd8\xff\xe0\x00\x10JFIF', 'image/jpeg'),
            ('certificate.png', b'\x89PNG\r\n\x1a\n\x00\x00', 'image/png'),
        ]

        for name, content, content_type in supported_files:
            with self.subTest(name=name):
                response = self._post_cpd(
                    proof=SimpleUploadedFile(
                        name,
                        content,
                        content_type=content_type,
                    )
                )
                self.assertEqual(response.status_code, 302)

        claims = CPDClaim.objects.filter(officer=self.user)
        self.assertEqual(claims.count(), len(supported_files))
        for claim in claims:
            self.assertTrue(claim.certificate.name)

    def test_cpd_certificate_is_optional(self):
        response = self._post_cpd(end_date='')

        self.assertEqual(response.status_code, 302)
        claim = CPDClaim.objects.get(officer=self.user)
        self.assertFalse(claim.certificate)
        self.assertIsNone(claim.end_date)

    def test_cpd_allows_end_date_equal_to_start_date(self):
        response = self._post_cpd(end_date='2026-10-10')

        self.assertEqual(response.status_code, 302)
        claim = CPDClaim.objects.get(officer=self.user)
        self.assertEqual(claim.end_date, date(2026, 10, 10))

    def test_cpd_rejects_unsupported_extension(self):
        response = self._post_cpd(
            proof=SimpleUploadedFile(
                'certificate.exe',
                b'MZ\x90\x00',
                content_type='application/octet-stream',
            )
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(CPDClaim.objects.filter(officer=self.user).exists())

    def test_cpd_rejects_renamed_non_pdf_file(self):
        response = self._post_cpd(
            proof=SimpleUploadedFile(
                'certificate.pdf',
                b'MZ\x90\x00',
                content_type='application/pdf',
            )
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(CPDClaim.objects.filter(officer=self.user).exists())

    def test_cpd_rejects_empty_certificate(self):
        response = self._post_cpd(
            proof=SimpleUploadedFile(
                'certificate.pdf',
                b'',
                content_type='application/pdf',
            )
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(CPDClaim.objects.filter(officer=self.user).exists())

    def test_cpd_rejects_oversized_certificate(self):
        oversized_pdf = b'%PDF-1.4\n' + b'0' * MAX_CPD_CERTIFICATE_SIZE
        self.assertGreater(len(oversized_pdf), MAX_CPD_CERTIFICATE_SIZE)

        response = self._post_cpd(
            proof=SimpleUploadedFile(
                'oversized.pdf',
                oversized_pdf,
                content_type='application/pdf',
            )
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(CPDClaim.objects.filter(officer=self.user).exists())

    def test_cpd_rejects_end_date_before_start_date(self):
        response = self._post_cpd(end_date='2026-10-09')

        self.assertEqual(response.status_code, 302)
        self.assertFalse(CPDClaim.objects.filter(officer=self.user).exists())

    def test_cpd_rejects_invalid_end_date(self):
        response = self._post_cpd(end_date='not-a-date')

        self.assertEqual(response.status_code, 302)
        self.assertFalse(CPDClaim.objects.filter(officer=self.user).exists())

    def test_cpd_rejects_missing_kkm_domain(self):
        response = self._post_cpd(kkm_domain='')

        self.assertEqual(response.status_code, 302)
        self.assertFalse(CPDClaim.objects.filter(officer=self.user).exists())

    def test_cpd_rejects_unknown_kkm_domain(self):
        response = self._post_cpd(kkm_domain='NOT_A_DOMAIN')

        self.assertEqual(response.status_code, 302)
        self.assertFalse(CPDClaim.objects.filter(officer=self.user).exists())

    def test_cpd_rejects_unknown_duration(self):
        response = self._post_cpd(sub_category='FREEFORM DURATION')

        self.assertEqual(response.status_code, 302)
        self.assertFalse(CPDClaim.objects.filter(officer=self.user).exists())

    def test_cpd_points_are_calculated_server_side(self):
        response = self._post_cpd(
            role='PRESENTER',
            mata='999',
            sub_category='TWO FULL DAYS',
        )

        self.assertEqual(response.status_code, 302)
        claim = CPDClaim.objects.get(officer=self.user)
        self.assertEqual(claim.role, 'PRESENTER')
        self.assertEqual(claim.points, 21)

    def test_staff_cpd_form_renders_domain_duration_and_rare_badges(self):
        response = self.client.get(
            reverse('staff_dashboard') + '?section=Clinical&tab=cpd'
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'KKM Core Domain')
        self.assertContains(response, 'value="WOMENS_HEALTH"')
        self.assertContains(response, 'Rare (1.5x)')
        self.assertContains(response, 'TWO AND A HALF DAYS OR MORE')
        self.assertContains(response, 'Presenter / Speaker (+5 mata)')


class CPDClaimModelTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='cpd_model_user')

    def test_save_calculates_points_from_duration_and_role(self):
        claim = CPDClaim.objects.create(
            officer=self.user,
            topic='Geriatric Update',
            kkm_domain='GERIATRIC_PALLIATIVE',
            sub_category='HALF DAY',
            role='PRESENTER',
            event_date=date(2026, 3, 1),
        )

        self.assertEqual(claim.points, 9)

    def test_rare_domain_does_not_inflate_claim_points(self):
        claim = CPDClaim.objects.create(
            officer=self.user,
            topic='Mental Health Update',
            kkm_domain='MENTAL_HEALTH',
            sub_category='FULL DAY',
            role='ATTENDEE',
            event_date=date(2026, 3, 1),
        )

        self.assertEqual(claim.points, 8)
        self.assertTrue(claim.is_rare_domain)

    def test_legacy_claim_preserves_points_and_is_flagged(self):
        claim = CPDClaim.objects.create(
            officer=self.user,
            topic='Legacy Claim',
            points=7,
            event_date=date(2026, 3, 1),
        )

        self.assertEqual(claim.points, 7)
        self.assertTrue(claim.is_legacy)
        self.assertFalse(claim.is_rare_domain)
        self.assertEqual(claim.kkm_domain_label, 'Legacy — Not Counted')


class CPDCompositeScoringTests(TestCase):
    as_of = date(2026, 6, 30)

    def setUp(self):
        self.user = User.objects.create_user(username='cpd_score_user')

    def _claim(self, domain, points, status='APPROVED', officer=None):
        return CPDClaim.objects.create(
            officer=officer or self.user,
            topic=f'{domain} CPD',
            kkm_domain=domain,
            points=points,
            event_date=date(2026, 3, 1),
            status=status,
        )

    def test_no_claims_returns_no_data(self):
        trajectory = build_cpd_trajectory(self.user, as_of=self.as_of)

        self.assertIsNone(trajectory['score']['final'])
        self.assertEqual(trajectory['status'], 'NO_DATA')
        self.assertFalse(trajectory['has_eligible_claims'])

    def test_points_and_weighted_coverage_form_60_40_composite(self):
        self._claim('NCD', 30)
        self._claim('GERIATRIC_PALLIATIVE', 20)

        trajectory = build_cpd_trajectory(self.user, as_of=self.as_of)

        self.assertEqual(trajectory['points']['approved'], 50)
        self.assertEqual(trajectory['points']['pct'], 100.0)
        self.assertEqual(trajectory['coverage']['weighted_pct'], 31.2)
        self.assertEqual(trajectory['coverage']['unweighted_pct'], 33.3)
        self.assertEqual(trajectory['score']['final'], 72.5)
        self.assertEqual(
            trajectory['score']['points_component'], 60.0
        )
        self.assertEqual(
            trajectory['score']['coverage_component'], 12.5
        )

    def test_rare_domain_weight_applies_only_to_coverage(self):
        internal_user = User.objects.create_user(username='cpd_internal_user')
        rare_user = User.objects.create_user(username='cpd_rare_user')
        internal = self._claim(
            'NCD', 10, officer=internal_user
        )
        rare = self._claim(
            'GERIATRIC_PALLIATIVE', 10, officer=rare_user
        )

        internal_trajectory = build_cpd_trajectory(
            internal_user, as_of=self.as_of
        )
        rare_trajectory = build_cpd_trajectory(
            rare_user, as_of=self.as_of
        )

        self.assertEqual(internal.points, rare.points)
        self.assertEqual(
            internal_trajectory['points']['pct'],
            rare_trajectory['points']['pct'],
        )
        self.assertEqual(
            internal_trajectory['coverage']['weighted_pct'], 12.5
        )
        self.assertEqual(
            rare_trajectory['coverage']['weighted_pct'], 18.8
        )
        self.assertGreater(
            rare_trajectory['score']['final'],
            internal_trajectory['score']['final'],
        )
        rare_domain = next(
            domain for domain in rare_trajectory['per_domain']
            if domain['code'] == 'GERIATRIC_PALLIATIVE'
        )
        self.assertTrue(rare_domain['is_rare'])
        self.assertEqual(rare_domain['weight'], 1.5)

    def test_legacy_claim_is_not_counted(self):
        self._claim('NCD', 10)
        self._claim(None, 50)

        trajectory = build_cpd_trajectory(self.user, as_of=self.as_of)

        self.assertEqual(trajectory['legacy_ignored_count'], 1)
        self.assertEqual(trajectory['legacy_ignored_total'], 1)
        self.assertEqual(trajectory['points']['approved'], 10)
        self.assertEqual(trajectory['score']['final'], 17.0)

    def test_unknown_domain_is_counted_as_legacy_ignored(self):
        self._claim('UNKNOWN_LEGACY_CODE', 15)
        self._claim('NCD', 10)

        trajectory = build_cpd_trajectory(self.user, as_of=self.as_of)

        self.assertEqual(trajectory['legacy_ignored_count'], 1)
        self.assertEqual(trajectory['legacy_ignored_total'], 1)
        self.assertEqual(trajectory['points']['approved'], 10)
        self.assertEqual(trajectory['score']['final'], 17.0)

    def test_pending_only_has_no_final_score(self):
        self._claim('NCD', 20, status='PENDING')

        trajectory = build_cpd_trajectory(self.user, as_of=self.as_of)

        self.assertIsNone(trajectory['score']['final'])
        self.assertEqual(trajectory['status'], 'PENDING_VERIFICATION')
        self.assertEqual(trajectory['points']['pending'], 20)

    def test_pri_excludes_cpd_instead_of_using_zero(self):
        result = calculate_pri_score(self.user)

        self.assertIsNone(result['score_cpd'])
        self.assertEqual(result['score_clinical'], 85)
        self.assertIsNone(result['cpd_trajectory']['score']['final'])


class PolicyDeclarationPhase2Tests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='policy_test_user')
        UserProfile.objects.create(
            user=self.user,
            role='STAFF',
            department='CTS',
        )
        self.client.force_login(self.user)

    def _policy_data(self):
        data = {
            'form_type': 'policy',
            'declaration_confirm': 'Yes',
            'q1': list(POLICY_MULTI_OPTIONS[1]),
            'q2': list(POLICY_MULTI_OPTIONS[2]),
            'q3': list(POLICY_MULTI_OPTIONS[3]),
        }
        data.update({f'q{q}': 'Yes' for q in range(4, 21)})
        return data

    def _post_policy(self, **overrides):
        data = self._policy_data()
        data.update(overrides)
        return self.client.post(
            reverse('staff_dashboard') + '?section=Clinical',
            data,
        )

    def test_policy_persists_item_metrics_and_domain_scores(self):
        response = self._post_policy(
            q2=list(POLICY_MULTI_OPTIONS[2])[:3],
            q8='No',
        )

        self.assertEqual(response.status_code, 302)
        declaration = PolicyDeclaration.objects.get(officer=self.user)
        self.assertEqual(declaration.responses.count(), 20)

        response_map = {
            item.question_number: item
            for item in declaration.responses.all()
        }

        self.assertEqual(response_map[1].selected_count, 6)
        self.assertEqual(response_map[1].max_count, 6)
        self.assertAlmostEqual(response_map[1].compliance_ratio, 1.0)
        self.assertTrue(response_map[1].is_compliant)

        self.assertEqual(response_map[2].selected_count, 3)
        self.assertEqual(response_map[2].max_count, 4)
        self.assertAlmostEqual(response_map[2].compliance_ratio, 0.75)
        self.assertFalse(response_map[2].is_compliant)

        self.assertEqual(response_map[8].selected_count, 0)
        self.assertEqual(response_map[8].max_count, 1)
        self.assertAlmostEqual(response_map[8].compliance_ratio, 0.0)
        self.assertFalse(response_map[8].is_compliant)

        self.assertAlmostEqual(declaration.score_domain_a, 87.5)
        self.assertAlmostEqual(declaration.score_domain_b, 100.0)
        self.assertAlmostEqual(declaration.score_domain_c, 66.7)
        self.assertAlmostEqual(declaration.score_domain_d, 100.0)
        self.assertAlmostEqual(declaration.score_domain_e, 100.0)

    def test_policy_allows_empty_multi_select_with_zero_metrics(self):
        response = self._post_policy(q1=[], q2=[], q3=[])

        self.assertEqual(response.status_code, 302)
        declaration = PolicyDeclaration.objects.get(officer=self.user)
        response_map = {
            item.question_number: item
            for item in declaration.responses.all()
        }

        for question_number, max_count in ((1, 6), (2, 4), (3, 4)):
            item = response_map[question_number]
            self.assertEqual(item.selected_count, 0)
            self.assertEqual(item.max_count, max_count)
            self.assertAlmostEqual(item.compliance_ratio, 0.0)
            self.assertFalse(item.is_compliant)

        self.assertAlmostEqual(declaration.score_domain_a, 0.0)
        self.assertAlmostEqual(declaration.score_domain_b, 80.0)
        self.assertAlmostEqual(declaration.score_domain_c, 100.0)
        self.assertAlmostEqual(declaration.score_domain_d, 100.0)
        self.assertAlmostEqual(declaration.score_domain_e, 100.0)

    def test_policy_ignores_duplicate_and_unknown_multi_select_values(self):
        response = self._post_policy(
            q1=['ascvd', 'ascvd', 'visual', 'unknown-option'],
        )

        self.assertEqual(response.status_code, 302)
        declaration = PolicyDeclaration.objects.get(officer=self.user)
        q1 = declaration.responses.get(question_number=1)

        self.assertEqual(q1.selected_count, 2)
        self.assertEqual(q1.max_count, 6)
        self.assertAlmostEqual(q1.compliance_ratio, 2 / 6, places=6)
        self.assertFalse(q1.is_compliant)

    def test_policy_rejects_incomplete_radio_answers(self):
        response = self._post_policy(q20='')

        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            PolicyDeclaration.objects.filter(officer=self.user).exists()
        )
        self.assertEqual(PolicyItemResponse.objects.count(), 0)

    def test_policy_rejects_missing_final_declaration(self):
        response = self._post_policy(declaration_confirm='')

        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            PolicyDeclaration.objects.filter(officer=self.user).exists()
        )
        self.assertEqual(PolicyItemResponse.objects.count(), 0)


class ClinicalProcedurePhase2Tests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='clinical_test_user')
        UserProfile.objects.create(
            user=self.user,
            role='STAFF',
            department='CTS',
        )
        self.client.force_login(self.user)

    def _cts_data(self):
        return {
            'form_type': 'skills_cts',
            'facility': 'Heart Center IJN',
            'procedure_date': '2026-10-20',
            'procedure_name': 'CABG (Coronary Artery Bypass Graft)',
            'score': '88',
            'primary_diagnosis': 'Coronary Artery Disease (CAD)',
            'previous_intervention': 'Previous PCI / Stenting',
            'comorbidities': [
                'Diabetes (on Insulin)',
                'Hypertension',
                'Active Smoker',
            ],
            'lvef_percent': '45',
            'coronary_anatomy': 'Triple Vessel Disease (TVD)',
            'nyha_class': 'III',
        }

    def _fms_data(self):
        return {
            'form_type': 'skills_fms',
            'facility': 'Klinik Kesihatan Medong',
            'procedure_date': '2026-10-21',
            'patient_nric': 'DEMOONLYCASE1',
            'procedure_name': 'Type 2 Diabetes Mellitus (T2DM)',
            'duration_illness': '> 5 Years',
            'comorbidities': [
                'Active Smoker',
                'Obesity (BMI > 27.5)',
            ],
            'bp': ' 135 / 85 ',
            'hba1c_percent': '7.2',
            'ldl_mmol_l': '2.6',
            'score': '82',
            'target': 'Yes',
        }

    def _post_cts(self, **overrides):
        data = self._cts_data()
        data.update(overrides)
        return self.client.post(
            reverse('staff_dashboard') + '?section=Clinical',
            data,
        )

    def _post_fms(self, **overrides):
        UserProfile.objects.filter(user=self.user).update(department='FMS')
        data = self._fms_data()
        data.update(overrides)
        return self.client.post(
            reverse('staff_dashboard') + '?section=Clinical',
            data,
        )

    def test_cts_persists_all_phase1_procedure_fields(self):
        response = self._post_cts()

        self.assertEqual(response.status_code, 302)
        log = ProcedureLog.objects.get(officer=self.user)
        self.assertEqual(log.clinical_domain, 'CTS')
        self.assertEqual(log.facility, 'Heart Center IJN')
        self.assertEqual(
            log.procedure_name,
            'CABG (Coronary Artery Bypass Graft)',
        )
        self.assertEqual(log.procedure_date, date(2026, 10, 20))
        self.assertEqual(
            log.primary_diagnosis,
            'Coronary Artery Disease (CAD)',
        )
        self.assertEqual(
            log.previous_intervention,
            'Previous PCI / Stenting',
        )
        self.assertEqual(
            log.comorbidities,
            ['Diabetes (on Insulin)', 'Hypertension', 'Active Smoker'],
        )
        self.assertEqual(log.lvef_percent, 45.0)
        self.assertEqual(
            log.coronary_anatomy,
            'Triple Vessel Disease (TVD)',
        )
        self.assertEqual(log.nyha_class, 'III')
        self.assertEqual(log.score, 88.0)
        self.assertTrue(log.is_successful)
        self.assertFalse(log.complication_occurred)
        self.assertIsNone(log.target_achieved)
        self.assertIsNone(log.duration_illness)
        self.assertIsNone(log.systolic_bp)
        self.assertIsNone(log.diastolic_bp)
        self.assertIsNone(log.hba1c_percent)
        self.assertIsNone(log.ldl_mmol_l)
        self.assertIsNone(log.patient_ref)

    def test_anonymous_procedure_creates_case_uuid_token(self):
        response = self._post_cts()

        self.assertEqual(response.status_code, 302)
        log = DocumentationLog.objects.get(officer=self.user)
        self.assertRegex(log.patient_id, r'^CASE-[0-9A-F]{24}$')

    def test_cts_target_achieved_remains_none_and_success_is_true(self):
        response = self._post_cts()

        self.assertEqual(response.status_code, 302)
        log = ProcedureLog.objects.get(officer=self.user)
        self.assertIsNone(log.target_achieved)
        self.assertTrue(log.is_successful)

    def test_fms_persists_vitals_labs_and_clinical_outcome(self):
        response = self._post_fms()

        self.assertEqual(response.status_code, 302)
        log = ProcedureLog.objects.get(officer=self.user)
        self.assertEqual(log.clinical_domain, 'FMS')
        self.assertEqual(log.facility, 'Klinik Kesihatan Medong')
        self.assertEqual(
            log.procedure_name,
            'Type 2 Diabetes Mellitus (T2DM)',
        )
        self.assertEqual(log.procedure_date, date(2026, 10, 21))
        self.assertEqual(log.duration_illness, '> 5 Years')
        self.assertEqual(
            log.comorbidities,
            ['Active Smoker', 'Obesity (BMI > 27.5)'],
        )
        self.assertEqual(log.systolic_bp, 135)
        self.assertEqual(log.diastolic_bp, 85)
        self.assertEqual(log.hba1c_percent, 7.2)
        self.assertEqual(log.ldl_mmol_l, 2.6)
        self.assertEqual(log.score, 82.0)
        self.assertTrue(log.target_achieved)
        self.assertTrue(log.is_successful)
        self.assertFalse(log.complication_occurred)
        self.assertEqual(log.patient_ref, hash_patient_ref('DEMOONLYCASE1'))
        self.assertIsNone(log.primary_diagnosis)
        self.assertIsNone(log.previous_intervention)
        self.assertIsNone(log.lvef_percent)
        self.assertIsNone(log.coronary_anatomy)
        self.assertIsNone(log.nyha_class)

    def test_cts_sets_fms_only_fields_to_none(self):
        response = self._post_cts()

        self.assertEqual(response.status_code, 302)
        log = ProcedureLog.objects.get(officer=self.user)

        fms_only_fields = (
            'serum_creatinine',
            'egfr',
            'ckd_stage',
            'urine_microalbumin',
            'visual_acuity',
            'fundus_result',
            'fundus_date',
            'foot_exam_risk',
            'foot_exam_date',
            'ecg_result',
            'ecg_date',
            'cxr_result',
            'cxr_date',
            'fatty_liver',
            'fatty_liver_date',
            'ed_screening',
            'dietitian_referral_date',
        )
        for field_name in fms_only_fields:
            with self.subTest(field=field_name):
                self.assertIsNone(getattr(log, field_name))

    def test_fms_target_not_achieved_keeps_procedure_successful(self):
        response = self._post_fms(target='No')

        self.assertEqual(response.status_code, 302)
        log = ProcedureLog.objects.get(officer=self.user)
        self.assertFalse(log.target_achieved)
        self.assertTrue(log.is_successful)
        self.assertFalse(log.complication_occurred)

    def test_fms_rejects_malformed_or_out_of_range_bp(self):
        invalid_values = (
            '135',
            '135/',
            'abc/85',
            '85/135',
            '400/85',
            '135/20',
        )

        for bp in invalid_values:
            with self.subTest(bp=bp):
                response = self._post_fms(bp=bp)
                self.assertEqual(response.status_code, 302)
                self.assertFalse(
                    ProcedureLog.objects.filter(officer=self.user).exists()
                )

    def test_comorbidities_are_whitelisted_with_none_as_empty(self):
        self._post_cts(
            comorbidities=[
                'None',
                'Hypertension',
                'Hypertension',
                'unknown-option',
                'Active Smoker',
            ],
        )
        cts_log = ProcedureLog.objects.get(
            officer=self.user,
            clinical_domain='CTS',
        )
        self.assertEqual(
            cts_log.comorbidities,
            ['Hypertension', 'Active Smoker'],
        )

        self._post_fms(comorbidities=['None'])
        fms_log = ProcedureLog.objects.get(
            officer=self.user,
            clinical_domain='FMS',
        )
        self.assertEqual(fms_log.comorbidities, [])

    def test_fms_blank_optional_fields_become_null_or_empty(self):
        response = self._post_fms(
            procedure_name='Hypertension',
            duration_illness='',
            hba1c_percent='',
            ldl_mmol_l='',
            comorbidities=[],
        )

        self.assertEqual(response.status_code, 302)
        log = ProcedureLog.objects.get(officer=self.user)
        self.assertEqual(log.procedure_name, 'Hypertension')
        self.assertIsNone(log.duration_illness)
        self.assertIsNone(log.hba1c_percent)
        self.assertIsNone(log.ldl_mmol_l)
        self.assertEqual(log.comorbidities, [])

    def test_fms_new_t2dm_registration_requires_valid_baseline_hba1c(self):
        for hba1c in ('', '0'):
            with self.subTest(hba1c=hba1c):
                response = self._post_fms(hba1c_percent=hba1c)
                self.assertEqual(response.status_code, 302)
                self.assertFalse(
                    ProcedureLog.objects.filter(officer=self.user).exists()
                )

        response = self._post_fms(
            procedure_name='Hypertension', hba1c_percent='',
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            ProcedureLog.objects.filter(
                officer=self.user, procedure_name='Hypertension',
            ).exists()
        )

        page = self.client.get(reverse('staff_dashboard') + '?section=Clinical')
        self.assertEqual(page.status_code, 200)
        html = page.content.decode('utf-8')
        self.assertIn('id="fms_procedure_name"', html)
        self.assertIn('id="fms_hba1c_required_marker"', html)
        self.assertIn('hba1cEl.required = !existing && t2dmProgramme', html)

    def test_fms_form_limits_and_invalid_input_leave_no_tickets(self):
        for field, value in [('procedure_date', '2026-02-30'), ('procedure_name', ''),
                             ('procedure_date', '2026-10-10x'), ('hba1c_percent', '7.23'),
                             ('serum_creatinine', '88.5'), ('egfr', '12.34'),
                             ('facility', ''), ('bp', ''), ('fundus_date', 'bad'),
                             ('hba1c_percent', 'nan'), ('hba1c_percent', '-1'),
                             ('ldl_mmol_l', '-1'), ('egfr', '201'), ('serum_creatinine', '9')]:
            with self.subTest(field=field, value=value):
                self._post_fms(**{field: value})
                self.assertFalse(ProcedureLog.objects.exists())
                self.assertFalse(DocumentationLog.objects.exists())

    def test_fms_patient_search_followup_history_and_signoff(self):
        data = dict(patient_id='RN-202601', patient_nric='DEMOONLYCASE1',
                    score='', target='', hba1c_percent='12')
        self._post_fms(**data)
        first = ProcedureLog.objects.get()
        ticket = first.doc_logs.get()
        self.assertFalse(ticket.is_completed)
        self.assertIsNone(first.target_achieved)
        url = '/staff/?section=Clinical&tab=delivery'
        page = self.client.get(url, {'patient_q': 'RN202601', 'section': 'Clinical'})
        self.assertEqual(page.context['selected_patient']['visit_count'], 1)
        self._post_fms(**dict(data, patient_id=ticket.patient_id, procedure_date='2026-10-22',
                              hba1c_percent='9', is_followup_visit='1'))
        self._post_fms(**dict(data, procedure_date='2026-10-23', hba1c_percent='10.5'))
        page = self.client.get(url)
        history = page.context['procedure_logs']
        self.assertEqual([p.hba1c_percent for p in history], [10.5, 9, 12])
        self.assertEqual(page.context['patient_total_count'], 1)
        self.assertEqual(page.context['selected_patient']['latest_hba1c_display'], '10.5%')
        self.assertEqual({p.doc_logs.get().patient_id for p in history}, {ticket.patient_id})
        self.assertEqual(_kkm_hba1c_result(self.user, date(2026, 10, 23))['numerator'], 1)
        # Repeated POST is a separate encounter, with one ticket per encounter.
        self._post_fms(**data)
        self.assertEqual(ProcedureLog.objects.count(), 4)
        self.assertEqual(DocumentationLog.objects.count(), 4)
        sign = dict(form_type='sign_ot_note', doc_id=ticket.pk)
        self.client.post(url, sign)
        ticket.refresh_from_db()
        self.assertTrue(ticket.is_completed and ticket.is_ontime)
        self.assertEqual(self.client.session['policy_audit_trigger']['doc_id'], ticket.pk)
        completed = ticket.completed_at
        self.client.post(url, sign)
        ticket.refresh_from_db()
        self.assertEqual(ticket.completed_at, completed)

    def test_fms_exact_reference_and_owner(self):
        self._post_fms(patient_id='RN-1234', patient_nric='DEMOONLYCASE1')
        first = ProcedureLog.objects.get()
        ticket = first.doc_logs.get()
        self._post_fms(patient_id='RN-1234', patient_nric='DEMOONLYCASE2')
        self.assertEqual(ProcedureLog.objects.count(), 1)
        self._post_fms(patient_id='RN-123', patient_nric='DEMOONLYCASE2')
        self.assertEqual(ProcedureLog.objects.values('patient_ref').distinct().count(), 2)
        other = User.objects.create_user('other_fms')
        UserProfile.objects.create(user=other, role='STAFF', department='FMS')
        self.client.force_login(other)
        url = '/staff/?section=Clinical'
        self.client.post(url, dict(form_type='sign_ot_note', doc_id=ticket.pk))
        ticket.refresh_from_db()
        self.assertFalse(ticket.is_completed)
        self._post_fms(patient_id='RN-1234', patient_nric='DEMOONLYCASE1', target='')
        self.assertIsNone(other.procedure_logs.get().target_achieved)
        self.assertEqual(self.client.get(url).context['selected_patient']['visit_count'], 1)

    def test_patient_ref_remains_null_for_cts_and_follows_nric_for_fms(self):
        self._post_cts()
        self._post_fms()

        self.assertEqual(ProcedureLog.objects.count(), 2)
        self.assertIsNone(
            ProcedureLog.objects.get(
                officer=self.user,
                clinical_domain='CTS',
            ).patient_ref
        )
        self.assertEqual(
            ProcedureLog.objects.get(
                officer=self.user,
                clinical_domain='FMS',
            ).patient_ref,
            hash_patient_ref('DEMOONLYCASE1'),
        )

    def test_fms_requires_nric_and_allows_optional_mrn(self):
        response = self._post_fms(patient_nric='')
        self.assertEqual(response.status_code, 302)
        self.assertFalse(ProcedureLog.objects.exists())
        self.assertFalse(DocumentationLog.objects.exists())

        response = self._post_fms(patient_nric='680718012337', patient_id='')
        self.assertEqual(response.status_code, 302)
        log = ProcedureLog.objects.get()
        ticket = log.doc_logs.get()
        self.assertEqual(log.patient_ref, hash_patient_ref('680718012337'))
        self.assertEqual(ticket.patient_id, hash_patient_ref('680718012337'))

        # Follow-up with NRIC only reuses the same identity.
        response = self._post_fms(
            patient_nric='680718-01-2337', patient_id='',
            procedure_date='2026-10-22', is_followup_visit='1',
            hba1c_percent='8.5', target='No',
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(ProcedureLog.objects.count(), 2)
        self.assertEqual(
            ProcedureLog.objects.values('patient_ref').distinct().count(), 1,
        )
        self.assertEqual(DocumentationLog.objects.count(), 2)
        self.assertEqual(
            DocumentationLog.objects.values('patient_id').distinct().count(), 1,
        )

    def test_fms_optional_mrn_links_followup_and_rejects_conflict(self):
        self._post_fms(patient_nric='680718-01-2337', patient_id='RN-9001')
        first = ProcedureLog.objects.get()
        first_ticket = first.doc_logs.get()
        self.assertEqual(first.patient_ref, hash_patient_ref('680718-01-2337'))
        self.assertEqual(first_ticket.patient_id, hash_patient_ref('RN-9001'))

        # Follow-up by NRIC without MRN.
        self._post_fms(
            patient_nric='680718-01-2337', patient_id='',
            procedure_date='2026-10-22', hba1c_percent='9', target='No',
        )
        # Follow-up by MRN plus matching NRIC.
        self._post_fms(
            patient_nric='680718-01-2337', patient_id='RN-9001',
            procedure_date='2026-10-23', hba1c_percent='8', target='No',
        )
        self.assertEqual(ProcedureLog.objects.count(), 3)
        self.assertEqual(
            ProcedureLog.objects.values('patient_ref').distinct().count(), 1,
        )

        # Same MRN with a different NRIC must not merge identities.
        self._post_fms(
            patient_nric='700101-01-5555', patient_id='RN-9001',
            procedure_date='2026-10-24', hba1c_percent='8', target='No',
        )
        self.assertEqual(ProcedureLog.objects.count(), 3)

        # Same NRIC with a new MRN remains one patient identity.
        self._post_fms(
            patient_nric='680718-01-2337', patient_id='RN-9002',
            procedure_date='2026-10-25', hba1c_percent='8', target='No',
        )
        self.assertEqual(ProcedureLog.objects.count(), 4)
        self.assertEqual(
            ProcedureLog.objects.values('patient_ref').distinct().count(), 1,
        )

    def test_fms_ccms_and_tpc_are_not_silently_discarded(self):
        for field in ('patient_ccms_id', 'patient_tpc_id'):
            with self.subTest(field=field):
                response = self._post_fms(**{field: 'ID-001234'})
                self.assertEqual(response.status_code, 302)
                self.assertFalse(ProcedureLog.objects.exists())
                self.assertFalse(DocumentationLog.objects.exists())

    def test_fms_section1_refinements_present(self):
        UserProfile.objects.filter(user=self.user).update(department='FMS')
        page = self.client.get(reverse('staff_dashboard') + '?section=Clinical')
        html = page.content.decode('utf-8')
        self.assertIn(
            'Clinical exclusion reminder: Bedridden, psychiatric and frail '
            'patients may require individual clinical assessment and '
            'justification before KPI inclusion.',
            html,
        )
        self.assertIn('id="fms_ccms_id" name="patient_ccms_id"', html)
        self.assertIn('id="fms_tpc_id" name="patient_tpc_id"', html)
        mrn_input = re.search(
            r'<input type="text" id="fms_mrn_input" name="patient_id"[^>]*>',
            html,
        )
        self.assertIsNotNone(mrn_input)
        self.assertNotIn('required', mrn_input.group(0))
        self.assertRegex(
            html,
            r'id="fms_age" name="patient_age" disabled tabindex="-1"',
        )
        self.assertRegex(
            html,
            r'id="fms_age_group" name="patient_age_group" disabled tabindex="-1"',
        )
        self.assertIn('function isValidFmsNricDate', html)
        self.assertIn('function clearFmsAutoAge', html)

        session = self.client.session
        session['language'] = 'ms'
        session.save()
        page_bm = self.client.get(reverse('staff_dashboard') + '?section=Clinical')
        html_bm = page_bm.content.decode('utf-8')
        self.assertIn('Peringatan pengecualian klinikal:', html_bm)
        self.assertIn('ID CCMS', html_bm)
        self.assertIn('Nama Penuh Pesakit', html_bm)

    def test_fms_anthropometry_refinement_present(self):
        UserProfile.objects.filter(user=self.user).update(department='FMS')
        page = self.client.get(reverse('staff_dashboard') + '?section=Clinical')
        html = page.content.decode('utf-8')

        self.assertNotIn('📐', html)
        self.assertIn('Anthropometry & Vital Signs', html)
        self.assertRegex(html, r'id="fms_height" name="height_cm"[^>]*min="50"[^>]*max="250"')
        self.assertRegex(html, r'id="fms_weight" name="weight_kg"[^>]*min="20"[^>]*max="300"')

        waist = re.search(
            r'<input type="number" id="fms_waist" name="waist_circumference_cm"[^>]*>',
            html,
        )
        self.assertIsNotNone(waist)
        self.assertIn('min="0.1"', waist.group(0))
        self.assertIn('step="0.1"', waist.group(0))
        self.assertNotIn('required', waist.group(0))

        bmi = re.search(
            r'<input type="text" id="fms_bmi_display" name="calculated_bmi"[^>]*>',
            html,
        )
        self.assertIsNotNone(bmi)
        self.assertIn('disabled tabindex="-1" aria-disabled="true"', bmi.group(0))
        self.assertNotIn('readonly', bmi.group(0))

        classification = re.search(
            r'<input type="text" id="fms_bmi_classification" name="bmi_classification"[^>]*>',
            html,
        )
        self.assertIsNotNone(classification)
        self.assertIn('disabled tabindex="-1" aria-disabled="true"', classification.group(0))
        self.assertIn('BMI Classification (Adult)', html)
        self.assertIn('Waist Circumference (cm)', html)

        for threshold in (
            'bmi < 18.5',
            'bmi < 23.0',
            'bmi < 27.5',
            'bmi < 32.5',
            'bmi < 37.5',
        ):
            self.assertIn(threshold, html)
        self.assertIn('function classifyFmsAdultBMI', html)
        self.assertIn('var displayBmi = rawBmi.toFixed(1);', html)
        self.assertIn('else if (age < 18)', html)
        self.assertIn('Obesity Class III', html)
        self.assertIn('Obesity (BMI > 27.5)', html)

        session = self.client.session
        session['language'] = 'ms'
        session.save()
        page_bm = self.client.get(reverse('staff_dashboard') + '?section=Clinical')
        html_bm = page_bm.content.decode('utf-8')
        self.assertIn('Lilitan Pinggang', html_bm)
        self.assertIn('Klasifikasi BMI (Dewasa)', html_bm)
        self.assertIn('Berlebihan Berat Badan', html_bm)
        self.assertIn('Obesiti Kelas III', html_bm)
        self.assertIn('Tidak berkenaan (bawah 18)', html_bm)


    def test_fms_sections_1_to_3_refinement_present(self):
        UserProfile.objects.filter(user=self.user).update(department='FMS')
        page = self.client.get(reverse('staff_dashboard') + '?section=Clinical')
        html = page.content.decode('utf-8')

        self.assertIn('Anthropometry & Vital Signs', html)
        self.assertEqual(html.count('name="bp"'), 1)
        self.assertRegex(
            html,
            r'<input type="text" id="fms_bp_input" name="bp"[^>]*required',
        )
        pulse = re.search(
            r'<input type="number" id="fms_pulse_rate" name="pulse_rate"[^>]*>',
            html,
        )
        self.assertIsNotNone(pulse)
        self.assertIn('min="1"', pulse.group(0))
        self.assertNotIn('required', pulse.group(0))
        self.assertIn('.fms-derived-input { width: 100%; padding: 10px; background: #faf8ff;', html)
        self.assertNotIn('fms-bmi-class--', html)

        self.assertIn('SECTION 2 : COMORBIDITIES & CLINICAL EXCLUSION', html)
        self.assertIn(
            'Clinical exclusions require individual assessment. Selecting a '
            'comorbidity does not automatically establish KPI exclusion.',
            html,
        )
        for label in (
            'Hypertension', 'Coronary Heart Disease (CHD / IHD)',
            'Peripheral Vascular Disease (PVD)', 'History of CVA / Stroke',
            'Chronic Kidney Disease (CKD)', 'Severe Mental Illness',
            'Palliative Care', 'Other Comorbidities', 'Stable Angina',
            'Unstable Angina', 'Previous STEMI', 'Previous NSTEMI',
            'Previous PCI / Stent', 'Previous CABG', 'Other CHD',
            'Peripheral Arterial Disease (PAD)', 'Intermittent Claudication',
            'Chronic Limb-Threatening Ischaemia',
            'Previous Peripheral Revascularisation',
            'Vascular-related Amputation', 'Other PVD',
        ):
            with self.subTest(label=label):
                self.assertIn(label, html)
        self.assertIn('id="fms_chd_details" class="fms-comorbid-sub" hidden', html)
        self.assertIn('id="fms_pvd_details" class="fms-comorbid-sub" hidden', html)
        for field in (
            'chd_subtypes', 'chd_other_specify', 'pvd_subtypes',
            'pvd_other_specify', 'comorbidities_other_specify',
        ):
            self.assertIn(f'name="{field}"', html)
        self.assertIn('Lifestyle Risk Factors', html)
        self.assertIn('name="comorbidities" value="Active Smoker"', html)
        self.assertIn('name="comorbidities" value="Obesity (BMI > 27.5)"', html)
        self.assertIn('function syncFmsComorbidSections', html)
        self.assertIn('function syncFmsComorbidityNone', html)

        self.assertIn('SECTION 3 : CHRONIC DISEASE & DIABETES DIAGNOSIS', html)
        self.assertNotIn('Date of 1st DM Diagnosis', html)
        self.assertNotIn('name="dm_diagnosis_date"', html)
        self.assertIn('Year of DM Diagnosis (YYYY)', html)
        self.assertIn('id="fms_dm_diag_year" name="dm_diagnosis_year"', html)
        self.assertIn('id="fms_dm_type_display" name="dm_type_display"', html)
        self.assertIn('type="hidden" id="fms_dm_type" name="dm_type"', html)
        for field_id in ('fms_dm_diag_age', 'fms_dm_type_display'):
            field = re.search(rf'<input type="text" id="{field_id}"[^>]*>', html)
            self.assertIsNotNone(field)
            self.assertIn('disabled tabindex="-1" aria-disabled="true"', field.group(0))
            self.assertIn('class="fms-derived-input"', field.group(0))
        duration = re.search(
            r'<select id="fms_dm_duration" name="duration_illness"[^>]*>', html,
        )
        self.assertIsNotNone(duration)
        self.assertIn('onchange="markFmsDMYearManual()"', duration.group(0))
        self.assertIn('id="fms_dm_duration_note"', html)
        self.assertNotIn('fms_dm_duration_class', html)
        for value in (
            'Newly Diagnosed (<1 Year)', '1–5 Years',
            'More than 5–10 Years', 'More than 10 Years',
        ):
            with self.subTest(duration_value=value):
                self.assertIn(f'value="{value}"', html)
        for label in (
            'Age at Diagnosis (Approx.)', 'Diabetes Type (Auto)',
            'Duration of Illness', 'Newly Diagnosed (<1 Year)',
                '1–5 Years', 'More than 5–10 Years', 'More than 10 Years',
        ):
            with self.subTest(label=label):
                self.assertIn(label, html)
        self.assertIn('function syncFmsDmType', html)
        self.assertIn('function calculateFmsDMYear', html)
        self.assertIn('function classifyFmsDuration', html)
        self.assertIn('function markFmsDMYearManual', html)
        self.assertIn('diagYear >= birthYear && diagYear <= encounterYear', html)
        self.assertIn('SECTION 4 : CORE LABORATORY PROFILE', html)
        self.assertIn('SECTION 5 : ANNUAL COMPLICATION SCREENING & ORGAN DAMAGE (NDR)', html)

        session = self.client.session
        session['language'] = 'ms'
        session.save()
        page_bm = self.client.get(reverse('staff_dashboard') + '?section=Clinical')
        html_bm = page_bm.content.decode('utf-8')
        for label in (
            'Antropometri & Tanda Vital', 'Tekanan Darah (mmHg)',
            'Kadar Nadi (bpm)', 'SEKSYEN 2 : KOMORBIDITI & PENGECUALIAN KLINIKAL',
            'Tahun Diagnosis DM (YYYY)', 'Umur Semasa Diagnosis (Anggaran)',
            'Jenis Diabetes (Auto)', 'Tempoh Penyakit',
            'Baru Didiagnosis (<1 Tahun)', 'Lebih 5–10 Tahun',
            'Lebih 10 Tahun', 'SEKSYEN 4 : PROFIL MAKMAL TERAS',
        ):
            with self.subTest(label_bm=label):
                self.assertIn(label, html_bm)

    def test_fms_lifestyle_and_renal_refinement_present(self):
        UserProfile.objects.filter(user=self.user).update(department='FMS')
        page = self.client.get(reverse('staff_dashboard') + '?section=Clinical')
        html = page.content.decode('utf-8')

        self.assertIn('Lifestyle Risk Factors', html)
        self.assertNotIn('(Temporary placement)', html)
        for label in (
            'Smoking History', 'Smoking Status', 'Never smoker',
            'Current smoker', 'Former smoker', 'Not assessed',
            'Cigarettes per day', 'Years smoked', 'Calculated Pack Years',
            'Alcohol Consumption', 'Alcohol Status', 'Never drinker',
            'Current drinker', 'Former drinker',
            'Standard drinks per drinking day',
            'Drinking days per week (0–7)',
            'Duration of consumption (years)',
            'Average standard drinks per week',
            'Physical Activity', 'Sedentary lifestyle',
            'Light physical activity', 'Moderate physical activity',
            'Vigorous physical activity',
        ):
            with self.subTest(label=label):
                self.assertIn(label, html)
        self.assertIn('1 standard drink = 10 g of pure alcohol', html)
        self.assertIn('(Cigarettes per day ÷ 20) × Years smoked', html)
        self.assertIn(
            'id="fms_obesity_hidden" name="comorbidities" '
            'value="Obesity (BMI > 27.5)" hidden disabled', html,
        )
        self.assertIn(
            'id="fms_active_smoker_hidden" name="comorbidities" '
            'value="Active Smoker" hidden disabled', html,
        )
        self.assertIn('function syncFmsLifestyleSections', html)
        self.assertIn('function calculateFmsPackYears', html)
        self.assertIn('function calculateFmsAlcoholWeek', html)
        for field_id in ('fms_pack_years', 'fms_alcohol_week'):
            field = re.search(rf'<input type="text" id="{field_id}"[^>]*>', html)
            self.assertIsNotNone(field)
            self.assertIn('disabled tabindex="-1" aria-disabled="true"', field.group(0))
            self.assertIn('class="fms-derived-input"', field.group(0))

        self.assertIn('SECTION 4 : CORE LABORATORY PROFILE', html)
        fms_form = html.split('<div id="form-fms"', 1)[1].split('</form>', 1)[0]
        for emoji in ('🧪', '👁️', '🦶', '🫀', '🩺', '📌'):
            with self.subTest(emoji=emoji):
                self.assertNotIn(emoji, fms_form)
        for label in (
            'Renal Profile & CKD Staging', 'eGFR Category (Auto)',
            'An isolated eGFR result does not automatically establish a CKD diagnosis.',
        ):
            with self.subTest(label=label):
                self.assertIn(label, html)
        self.assertIn('function calculateFmsCKD', html)
        self.assertIn('egfr >= 90', html)
        self.assertIn('egfr >= 45', html)
        self.assertIn('egfr >= 15', html)
        self.assertIn("category = 'G3a'", html)
        self.assertIn("category = 'G5'", html)
        self.assertNotIn('ckdCheckbox', html)

    def test_fms_urine_and_liver_refinement_present(self):
        UserProfile.objects.filter(user=self.user).update(department='FMS')
        page = self.client.get(reverse('staff_dashboard') + '?section=Clinical')
        html = page.content.decode('utf-8')

        for label in (
            'Urine Albumin & Protein Assessment',
            'UACR — Urine Albumin-to-Creatinine Ratio',
            'UPCR — Urine Protein-to-Creatinine Ratio',
            'Urine Dipstick (Protein)', 'Not Done',
            'UACR Classification', 'UPCR Classification',
            'A1: Normal to mildly increased', 'A2 / Microalbuminuria',
            'A3 / Macroalbuminuria', 'Moderately increased proteinuria',
            'Severely increased proteinuria',
            'Liver Profile & Fibrosis Assessment', 'ALT (U/L)', 'AST (U/L)',
            'Platelet Count (×10⁹/L)', 'Calculated FIB-4',
            'Fibrosis Risk Classification', 'Low Risk',
            'Intermediate Risk', 'High Risk',
            'FIB-4 estimates advanced fibrosis risk',
            'not routinely validated for patients below 35 years',
        ):
            with self.subTest(label=label):
                self.assertIn(label, html)
        self.assertIn('name="urine_investigations" value="UACR"', html)
        self.assertIn('name="urine_investigations" value="UPCR"', html)
        self.assertIn('name="urine_investigations" value="Not Done" checked', html)
        self.assertIn('id="fms_uacr_unit" name="uacr_unit"', html)
        self.assertIn('id="fms_upcr_unit" name="upcr_unit"', html)
        self.assertIn('id="fms_dipstick_result" name="urine_dipstick_protein"', html)
        self.assertNotIn('name="urine_microalbumin"', html)
        self.assertIn('function calculateFmsUacr', html)
        self.assertIn('function calculateFmsUpcr', html)
        self.assertIn('function calculateFmsFib4', html)
        self.assertIn('function syncFmsUrineExclusive', html)
        for threshold in (
            'value < 3', 'value <= 30', 'value < 30', 'value <= 300',
            'value < 15', 'value <= 50', 'value < 150', 'value <= 500',
        ):
            with self.subTest(threshold=threshold):
                self.assertIn(threshold, html)
        self.assertIn('Math.sqrt(alt)', html)
        self.assertIn('fib4 < 1.3', html)
        self.assertIn('fib4 < 2.0', html)
        self.assertIn('fib4 <= 2.67', html)
        for field_id in (
            'fms_ckd_display', 'fms_uacr_class', 'fms_upcr_class',
            'fms_fib4', 'fms_fib4_class',
        ):
            field = re.search(rf'<input type="text" id="{field_id}"[^>]*>', html)
            self.assertIsNotNone(field)
            self.assertIn('disabled tabindex="-1" aria-disabled="true"', field.group(0))
            self.assertIn('class="fms-derived-input"', field.group(0))

        session = self.client.session
        session['language'] = 'ms'
        session.save()
        page_bm = self.client.get(reverse('staff_dashboard') + '?section=Clinical')
        html_bm = page_bm.content.decode('utf-8')
        for label in (
            'Faktor Risiko Gaya Hidup', 'Sejarah Merokok',
            'Tahun Pek Dikira', 'Pengambilan Alkohol',
            'Purata minuman standard seminggu', 'Aktiviti Fizikal',
            'Penilaian Albumin & Protein Air Kencing',
            'Profil Hati & Penilaian Fibrosis', 'FIB-4 Dikira',
            'Klasifikasi Risiko Fibrosis', 'Risiko Pertengahan',
        ):
            with self.subTest(label_bm=label):
                self.assertIn(label, html_bm)

    def test_fms_section5_refinement_present(self):
        UserProfile.objects.filter(user=self.user).update(department='FMS')
        page = self.client.get(reverse('staff_dashboard') + '?section=Clinical')
        html = page.content.decode('utf-8')

        self.assertIn(
            'SECTION 5 : ANNUAL COMPLICATION SCREENING & ORGAN DAMAGE (NDR)',
            html,
        )
        self.assertIn(
            'If an assessment has not been performed in the past 12 months, '
            'review and repeat the relevant assessment as clinically indicated.',
            html,
        )
        self.assertIn('role="note" class="fms-section5-reminder"', html)
        for heading in (
            'Eye Assessment (Fundus & Vision)',
            'Cardiovascular & Chest Imaging',
            'Specialty Screenings',
        ):
            with self.subTest(heading=heading):
                self.assertIn(heading, html)
        for removed in (
            'Diabetic Foot Examination',
            'Specialty Screenings & Dietitian',
            'Fatty Liver (Ultrasound)',
            'Date of Ultrasound',
            'name="fatty_liver"',
            'name="fatty_liver_date"',
        ):
            with self.subTest(removed=removed):
                self.assertNotIn(removed, html)

        self.assertIn('class="fms-section5-grid"', html)
        self.assertIn('class="fms-section5-card fms-section5-specialty"', html)
        self.assertIn('class="fms-section5-specialty-grid"', html)
        self.assertIn('grid-template-columns: repeat(4, minmax(0, 1fr))', html)
        self.assertIn('@media (max-width: 1180px)', html)
        self.assertIn('@media (max-width: 900px)', html)
        for field in (
            'name="fundus_result"', 'name="fundus_date"',
            'name="visual_acuity"', 'name="ecg_result"',
            'name="ecg_date"', 'name="cxr_result"', 'name="cxr_date"',
            'name="foot_exam_risk"', 'name="foot_exam_date"',
            'name="ed_screening"', 'name="dietitian_referral_date"',
        ):
            with self.subTest(field=field):
                self.assertEqual(html.count(field), 1)
        self.assertIn('value="Non-Proliferative Retinopathy"', html)
        self.assertIn('value="Cataract / Other"', html)

        for select_id in ('fms_ecg_result', 'fms_cxr_result'):
            select_html = re.search(
                rf'<select id="{select_id}"[^>]*>(.*?)</select>', html, re.S,
            )
            self.assertIsNotNone(select_html)
            options = select_html.group(1)
            self.assertIn('<option value="" selected>', options)
            self.assertIn('value="Normal"', options)
            self.assertIn('value="Abnormal"', options)
            for legacy in (
                'LVH / Ischaemia', 'Old Myocardial Infarction', 'Arrhythmia',
                'Cardiomegaly', 'Pulmonary Congestion',
                'Infection / Consolidation',
            ):
                with self.subTest(select=select_id, legacy=legacy):
                    self.assertNotIn(legacy, options)

        foot_html = re.search(
            r'<select id="fms_foot_exam_risk"[^>]*>(.*?)</select>', html, re.S,
        )
        self.assertIsNotNone(foot_html)
        for value in (
            'Not Assessed', 'Low Risk', 'Moderate Risk',
            'High Risk', 'Active Foot Problem',
        ):
            with self.subTest(foot=value):
                self.assertIn(f'value="{value}"', foot_html.group(1))
        self.assertIn('value="Not Assessed" selected', foot_html.group(1))

        ed_html = re.search(
            r'<select id="fms_ed_screening"[^>]*>(.*?)</select>', html, re.S,
        )
        self.assertIsNotNone(ed_html)
        for value in ('Not Assessed', 'No', 'Yes', 'Not Applicable'):
            with self.subTest(ed=value):
                self.assertIn(f'value="{value}"', ed_html.group(1))
        self.assertIn('value="Not Assessed" selected', ed_html.group(1))
        hidden_ed = re.search(
            r'<input type="hidden" id="fms_ed_screening_hidden"[^>]*>', html,
        )
        self.assertIsNotNone(hidden_ed)
        self.assertIn('disabled', hidden_ed.group(0))
        self.assertNotIn('name="ed_screening"', hidden_ed.group(0))
        for js_func in (
            'function syncFmsEdScreening',
            'function resetFmsEdScreening',
            'function initFmsSection5Controls',
        ):
            with self.subTest(js_func=js_func):
                self.assertIn(js_func, html)

        section5 = html.split(
            'SECTION 5 : ANNUAL COMPLICATION SCREENING & ORGAN DAMAGE (NDR)', 1,
        )[1].split('id="fmsBaselineNoticeBox"', 1)[0]
        ids = re.findall(r'\bid="([^"]+)"', section5)
        self.assertEqual(len(ids), len(set(ids)))

        session = self.client.session
        session['language'] = 'ms'
        session.save()
        page_bm = self.client.get(reverse('staff_dashboard') + '?section=Clinical')
        html_bm = page_bm.content.decode('utf-8')
        for label in (
            'SEKSYEN 5 : SARINGAN KOMPLIKASI TAHUNAN & KEROSAKAN ORGAN (NDR)',
            'Jika sesuatu pemeriksaan belum dilakukan dalam tempoh 12 bulan '
            'yang lalu, sila semak dan ulangi pemeriksaan berkaitan mengikut '
            'keperluan klinikal.',
            'Saringan Kepakaran', 'Pilih keputusan', 'Tidak Normal',
            'Stratifikasi Risiko Kaki', 'Belum Dinilai', 'Risiko Rendah',
            'Risiko Sederhana', 'Risiko Tinggi', 'Masalah Kaki Aktif',
            'Disfungsi Erektil (ED)', 'Tidak', 'Ya', 'Tidak Berkenaan',
            'Tarikh Rujukan Dietitian',
        ):
            with self.subTest(label_bm=label):
                self.assertIn(label, html_bm)

    def test_fms_section5_submission_and_legacy_data_preserved(self):
        response = self._post_fms(
            visual_acuity='6/9', fundus_result='Cataract / Other',
            fundus_date='2026-10-20', ecg_result='', cxr_result='',
            foot_exam_risk='Not Assessed', foot_exam_date='2026-10-21',
            ed_screening='Not Assessed',
            dietitian_referral_date='2026-10-22',
        )
        self.assertEqual(response.status_code, 302)
        log = ProcedureLog.objects.get(officer=self.user)
        self.assertEqual(log.visual_acuity, '6/9')
        self.assertEqual(log.fundus_result, 'Cataract / Other')
        self.assertEqual(log.fundus_date, date(2026, 10, 20))
        self.assertIsNone(log.ecg_result)
        self.assertIsNone(log.cxr_result)
        self.assertEqual(log.foot_exam_risk, 'Not Assessed')
        self.assertEqual(log.foot_exam_date, date(2026, 10, 21))
        self.assertEqual(log.ed_screening, 'Not Assessed')
        self.assertEqual(log.dietitian_referral_date, date(2026, 10, 22))
        self.assertIsNone(log.fatty_liver)
        self.assertIsNone(log.fatty_liver_date)

        ProcedureLog.objects.all().delete()
        response = self._post_fms(
            ecg_result='Abnormal', ecg_date='2026-10-23',
            cxr_result='Abnormal', cxr_date='2026-10-24',
            foot_exam_risk='Active Foot Problem',
            foot_exam_date='2026-10-25',
            ed_screening='Not Applicable',
        )
        self.assertEqual(response.status_code, 302)
        log = ProcedureLog.objects.get(officer=self.user)
        self.assertEqual(log.ecg_result, 'Abnormal')
        self.assertEqual(log.ecg_date, date(2026, 10, 23))
        self.assertEqual(log.cxr_result, 'Abnormal')
        self.assertEqual(log.cxr_date, date(2026, 10, 24))
        self.assertEqual(log.foot_exam_risk, 'Active Foot Problem')
        self.assertEqual(log.foot_exam_date, date(2026, 10, 25))
        self.assertEqual(log.ed_screening, 'Not Applicable')

        ProcedureLog.objects.all().delete()
        first_response = self._post_fms(
            fatty_liver='Grade 2 (Moderate)',
            fatty_liver_date='2026-01-15',
            foot_exam_risk='Normal / Low Risk',
            ed_screening='Optimal',
            ecg_result='LVH / Ischaemia',
            cxr_result='Cardiomegaly',
        )
        self.assertEqual(first_response.status_code, 302)
        historical = ProcedureLog.objects.order_by('id').first()
        historical_id = historical.id
        second_response = self._post_fms(ecg_result='', cxr_result='')
        self.assertEqual(second_response.status_code, 302)
        historical.refresh_from_db()
        self.assertEqual(historical.fatty_liver, 'Grade 2 (Moderate)')
        self.assertEqual(historical.fatty_liver_date, date(2026, 1, 15))
        self.assertEqual(historical.foot_exam_risk, 'Normal / Low Risk')
        self.assertEqual(historical.ed_screening, 'Optimal')
        self.assertEqual(historical.ecg_result, 'LVH / Ischaemia')
        self.assertEqual(historical.cxr_result, 'Cardiomegaly')
        latest = ProcedureLog.objects.order_by('-id').first()
        self.assertNotEqual(latest.id, historical_id)
        self.assertIsNone(latest.fatty_liver)
        self.assertIsNone(latest.fatty_liver_date)
        self.assertIsNone(latest.ecg_result)
        self.assertIsNone(latest.cxr_result)

    def test_fms_duration_illness_accepts_new_and_legacy_labels(self):
        response = self._post_fms(duration_illness='More than 10 Years')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            ProcedureLog.objects.get(officer=self.user).duration_illness,
            'More than 10 Years',
        )
        ProcedureLog.objects.all().delete()
        response = self._post_fms(duration_illness='> 5 Years')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            ProcedureLog.objects.get(officer=self.user).duration_illness,
            '> 5 Years',
        )

    def test_draft_buttons_are_disabled_placeholders(self):
        session = self.client.session
        session['language'] = 'en'
        session.save()
        url = reverse('staff_dashboard') + '?section=Clinical'

        cts_html = self.client.get(url).content.decode('utf-8')
        self.assertNotIn('>Save Draft<', cts_html)
        self.assertIn('Draft unavailable', cts_html)

        UserProfile.objects.filter(user=self.user).update(department='FMS')
        fms_html = self.client.get(url).content.decode('utf-8')
        self.assertNotIn('>Save Draft<', fms_html)
        self.assertIn('Draft unavailable', fms_html)

    def test_rejects_form_for_other_specialty(self):
        url = reverse('staff_dashboard') + '?section=Clinical'
        self.client.post(url, self._fms_data())
        self.assertFalse(ProcedureLog.objects.exists())
        UserProfile.objects.filter(user=self.user).update(department='FMS')
        self.client.post(url, self._cts_data())
        self.assertFalse(ProcedureLog.objects.exists())

class OperationalPersistencePhase2Tests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='operational_test_user')
        UserProfile.objects.create(
            user=self.user,
            role='STAFF',
            department='CTS',
        )
        self.client.force_login(self.user)

    def _prod_data(self):
        return {
            'form_type': 'ops_prod',
            'prod_date': '2026-10-19',
            'outpatient_count': '42',
            'ward_count': '9',
            'procedure_count': '3',
            'avg_consult': '14.5',
            'punctuality': 'Slight Delay',
            'prod_notes': 'Klinik dilewatkan oleh kes kecemasan.',
        }

    def _post_prod(self, **overrides):
        data = self._prod_data()
        data.update(overrides)
        return self.client.post(
            reverse('staff_dashboard') + '?section=Operational',
            data,
        )

    def _innovation_data(self, innovation_type, **overrides):
        data = {
            'form_type': 'ops_innov',
            'innovation_type': innovation_type,
            'category': innovation_type,
        }
        data.update(overrides)
        return data

    def _post_innovation(self, data):
        return self.client.post(
            reverse('staff_dashboard') + '?section=Operational',
            data,
        )

    def test_productivity_persists_all_fields(self):
        response = self._post_prod()

        self.assertEqual(response.status_code, 302)
        log = ProductivityLog.objects.get(officer=self.user)
        self.assertEqual(log.record_date, date(2026, 10, 19))
        self.assertEqual(log.patients_cleared, 42)
        self.assertEqual(log.ward_cases, 9)
        self.assertEqual(log.procedures_completed, 3)
        self.assertEqual(log.avg_consult_minutes, 14.5)
        self.assertEqual(log.punctuality_status, 'Slight Delay')
        self.assertEqual(log.punctuality_rate, 85.0)
        self.assertEqual(
            log.operational_notes,
            'Klinik dilewatkan oleh kes kecemasan.',
        )

    def test_productivity_punctuality_mapping(self):
        expected_rates = {
            'On-Time': 100.0,
            'Slight Delay': 85.0,
            'Ward Round Extension': 70.0,
        }

        for status, expected_rate in expected_rates.items():
            with self.subTest(status=status):
                ProductivityLog.objects.all().delete()
                response = self._post_prod(punctuality=status)

                self.assertEqual(response.status_code, 302)
                log = ProductivityLog.objects.get(officer=self.user)
                self.assertEqual(log.punctuality_status, status)
                self.assertEqual(log.punctuality_rate, expected_rate)

    def test_productivity_rejects_invalid_or_missing_date(self):
        for invalid_date in ('', '2026-13-01', '20-10-2026'):
            with self.subTest(prod_date=invalid_date):
                response = self._post_prod(prod_date=invalid_date)

                self.assertEqual(response.status_code, 302)
                self.assertFalse(
                    ProductivityLog.objects.filter(officer=self.user).exists()
                )

        data = self._prod_data()
        data.pop('prod_date')
        response = self.client.post(
            reverse('staff_dashboard') + '?section=Operational',
            data,
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            ProductivityLog.objects.filter(officer=self.user).exists()
        )

    def test_productivity_rejects_invalid_punctuality(self):
        for invalid_status in ('', 'Late'):
            with self.subTest(punctuality=invalid_status):
                response = self._post_prod(punctuality=invalid_status)

                self.assertEqual(response.status_code, 302)
                self.assertFalse(
                    ProductivityLog.objects.filter(officer=self.user).exists()
                )

    def test_productivity_blank_optional_fields(self):
        response = self._post_prod(
            ward_count='',
            procedure_count='',
            avg_consult='',
            prod_notes='',
        )

        self.assertEqual(response.status_code, 302)
        log = ProductivityLog.objects.get(officer=self.user)
        self.assertIsNone(log.ward_cases)
        self.assertIsNone(log.procedures_completed)
        self.assertEqual(log.avg_consult_minutes, 12.0)
        self.assertIsNone(log.operational_notes)


    def test_research_persists_structured_fields(self):
        response = self._post_innovation(
            self._innovation_data(
                'Research',
                title='Prevalence of T2DM in Sarawak',
                nmrr_id='NMRR-25-123',
                res_role='Co-Investigator',
            )
        )

        self.assertEqual(response.status_code, 302)
        project = InnovationProject.objects.get(officer=self.user)
        self.assertEqual(project.project_title, 'Prevalence of T2DM in Sarawak')
        self.assertEqual(project.innovation_type, 'Research')
        self.assertEqual(project.category, 'Research')
        self.assertEqual(project.nmrr_id, 'NMRR-25-123')
        self.assertEqual(project.research_role, 'Co-Investigator')
        self.assertIn('Role: Co-Investigator', project.description)
        self.assertIn('NMRR: NMRR-25-123', project.description)
        self.assertNotIn('Technology:', project.description)
        self.assertNotIn('Details:', project.description)

    def test_clinical_trial_persists_structured_fields(self):
        response = self._post_innovation(
            self._innovation_data(
                'Clinical Trial',
                title='CRC-26-001A',
                phase='Phase III',
                recruitment_count='12',
                trial_stat='Closed',
            )
        )

        self.assertEqual(response.status_code, 302)
        project = InnovationProject.objects.get(officer=self.user)
        self.assertEqual(project.project_title, 'CRC-26-001A')
        self.assertEqual(project.innovation_type, 'Clinical Trial')
        self.assertEqual(project.category, 'Clinical Trial')
        self.assertEqual(project.trial_phase, 'Phase III')
        self.assertEqual(project.recruitment_count, 12)
        self.assertEqual(project.trial_status, 'Closed')
        self.assertIn('Trial Phase: Phase III', project.description)
        self.assertIn('Recruitment: 12', project.description)
        self.assertIn('Trial Status: Closed', project.description)

    def test_technology_adoption_persists_structured_fields(self):
        response = self._post_innovation(
            self._innovation_data(
                'Technology Adoption',
                title='PACS Imaging System',
                adoption_date='2026-10-18',
                tech_lvl='Expert (Trainer)',
                technology_name='Ghost Legacy Value',
            )
        )

        self.assertEqual(response.status_code, 302)
        project = InnovationProject.objects.get(officer=self.user)
        self.assertEqual(project.project_title, 'PACS Imaging System')
        self.assertEqual(project.innovation_type, 'Technology Adoption')
        self.assertEqual(project.category, 'Technology Adoption')
        self.assertEqual(project.adoption_date, date(2026, 10, 18))
        self.assertEqual(project.proficiency_level, 'Expert (Trainer)')
        self.assertIn('Adoption Date: 2026-10-18', project.description)
        self.assertIn('Proficiency: Expert (Trainer)', project.description)
        self.assertNotIn('Ghost Legacy Value', project.description)


    def test_publication_persists_structured_fields_and_title_fallback(self):
        response = self._post_innovation(
            self._innovation_data(
                'Publication',
                journal='MedJ Malaysia',
                doi='10.1234/medj.2026.001',
                title='',
                year='2025',
            )
        )

        self.assertEqual(response.status_code, 302)
        project = InnovationProject.objects.get(officer=self.user)
        self.assertEqual(project.project_title, 'MedJ Malaysia')
        self.assertEqual(project.innovation_type, 'Publication')
        self.assertEqual(project.category, 'Publication')
        self.assertEqual(project.journal_name, 'MedJ Malaysia')
        self.assertEqual(project.doi, '10.1234/medj.2026.001')
        self.assertEqual(project.publication_year, 2025)
        self.assertIn('Journal: MedJ Malaysia', project.description)
        self.assertIn('DOI: 10.1234/medj.2026.001', project.description)
        self.assertIn('Year: 2025', project.description)

    def test_invalid_adoption_date_or_recruitment_count_is_rejected(self):
        response = self._post_innovation(
            self._innovation_data(
                'Technology Adoption',
                title='PACS Imaging System',
                adoption_date='2026-02-30',
            )
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            InnovationProject.objects.filter(officer=self.user).exists()
        )

        response = self._post_innovation(
            self._innovation_data(
                'Clinical Trial',
                title='CRC-26-001A',
                recruitment_count='-5',
            )
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            InnovationProject.objects.filter(officer=self.user).exists()
        )

    def test_optional_innovation_fields_become_null(self):
        self._post_innovation(
            self._innovation_data(
                'Research',
                title='Research Without Optional Fields',
                nmrr_id='',
                res_role='',
            )
        )
        self._post_innovation(
            self._innovation_data(
                'Clinical Trial',
                title='CRC-26-002A',
                phase='',
                recruitment_count='',
                trial_stat='',
            )
        )
        self._post_innovation(
            self._innovation_data(
                'Technology Adoption',
                title='Technology Without Optional Fields',
                adoption_date='',
                tech_lvl='',
            )
        )
        self._post_innovation(
            self._innovation_data(
                'Publication',
                journal='Journal Without Year',
                doi='10.1234/no-year',
                title='',
                year='',
            )
        )

        research = InnovationProject.objects.get(innovation_type='Research')
        self.assertIsNone(research.nmrr_id)
        self.assertIsNone(research.research_role)

        trial = InnovationProject.objects.get(innovation_type='Clinical Trial')
        self.assertIsNone(trial.trial_phase)
        self.assertIsNone(trial.recruitment_count)
        self.assertIsNone(trial.trial_status)

        technology = InnovationProject.objects.get(
            innovation_type='Technology Adoption'
        )
        self.assertIsNone(technology.adoption_date)
        self.assertIsNone(technology.proficiency_level)

        publication = InnovationProject.objects.get(innovation_type='Publication')
        self.assertEqual(publication.project_title, 'Journal Without Year')
        self.assertIsNone(publication.publication_year)


class OperationalDashboardPhase3BTests(TestCase):
    def setUp(self):
        # Django 5.0.3 copies the template context in the test client, which
        # fails under Python 3.14. Keep the rendered context object as-is so
        # response.context remains available for these assertions.
        copy_patcher = patch('django.test.client.copy', new=lambda value: value)
        copy_patcher.start()
        self.addCleanup(copy_patcher.stop)

        self.year = timezone.localdate().year
        self.user = self._staff(
            'ops_dashboard_user',
            first_name='Amir',
            last_name='Hakim',
        )
        self.client.force_login(self.user)
        self.url = reverse('staff_dashboard') + '?section=Operational'

    def _staff(self, username, department='CTS', first_name='', last_name=''):
        user = User.objects.create_user(
            username=username,
            first_name=first_name,
            last_name=last_name,
        )
        UserProfile.objects.create(
            user=user,
            role='STAFF',
            department=department,
        )
        return user

    def _project(
        self,
        user,
        title,
        innovation_type='Research',
        category=None,
        score=80.0,
        is_verified=False,
        submitted_year=None,
        nmrr_id=None,
    ):
        project = InnovationProject.objects.create(
            officer=user,
            project_title=title,
            innovation_type=innovation_type,
            category=(
                category if category is not None
                else (innovation_type or 'System Compliance')
            ),
            nmrr_id=nmrr_id,
            description='Phase 3B test record',
            score=score,
            is_verified=is_verified,
        )
        if submitted_year is not None and submitted_year != self.year:
            InnovationProject.objects.filter(pk=project.pk).update(
                submitted_at=timezone.make_aware(
                    datetime(submitted_year, 6, 1, 12, 0)
                )
            )
            project.refresh_from_db()
        return project

    def test_empty_operational_dashboard_uses_no_data_and_has_no_fake_content(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        context = response.context
        self.assertIsNone(context['prod_cleared_avg'])
        self.assertIsNone(context['prod_consult_avg'])
        self.assertIsNone(context['prod_punctuality_avg'])
        self.assertEqual(context['prod_cleared_avg_display'], 'No data')
        self.assertEqual(context['prod_consult_avg_display'], 'No data')
        self.assertEqual(context['prod_punctuality_avg_display'], 'No data')
        self.assertEqual(context['ops_total_projects'], 0)
        self.assertEqual(context['ops_average_score_display'], 'No data')
        self.assertEqual(context['ops_dept_rank_display'], '#1 of 1')

        self.assertContains(response, 'No data')
        self.assertContains(response, 'No productivity records found.')
        self.assertContains(response, 'No research projects recorded')
        self.assertContains(response, 'No clinical trials recorded')
        self.assertContains(response, 'No technology adoption records')
        self.assertContains(response, 'No publications recorded')
        self.assertNotContains(response, 'WISN Workload')
        self.assertNotContains(response, 'Top 15%')
        self.assertNotContains(response, 'Hospital HIS/EMR')
        self.assertNotContains(response, 'MedJ Malaysia')
        self.assertNotContains(response, 'Dr. Chong Wei')
        self.assertNotContains(response, 'Dr. Siti Fazura')
        self.assertNotContains(response, 'Annual Target')
        self.assertNotContains(response, 'Total Innov. Points')


    def test_productivity_averages_skip_null_ward_and_procedure_values(self):
        today = timezone.localdate()
        ProductivityLog.objects.create(
            officer=self.user,
            record_date=today - timedelta(days=1),
            patients_cleared=40,
            ward_cases=None,
            procedures_completed=None,
            avg_consult_minutes=15.0,
            punctuality_rate=100.0,
            punctuality_status='On-Time',
        )
        ProductivityLog.objects.create(
            officer=self.user,
            record_date=today,
            patients_cleared=20,
            ward_cases=10,
            procedures_completed=4,
            avg_consult_minutes=10.0,
            punctuality_rate=70.0,
            punctuality_status='Ward Round Extension',
        )

        response = self.client.get(self.url)

        context = response.context
        self.assertEqual(context['prod_cleared_avg'], 30.0)
        self.assertEqual(context['prod_ward_avg'], 10.0)
        self.assertEqual(context['prod_procedure_avg'], 4.0)
        self.assertEqual(context['prod_consult_avg'], 12.5)
        self.assertEqual(context['prod_punctuality_avg'], 85.0)
        self.assertEqual(context['prod_punctuality_avg_display'], '85%')
        self.assertTrue(context['prod_has_logs'])
        self.assertEqual(len(context['prod_recent_logs']), 2)
        self.assertEqual(
            context['prod_recent_logs'][1]['ward_cases_display'],
            'Not recorded',
        )
        self.assertEqual(
            context['prod_recent_logs'][1]['procedures_display'],
            'Not recorded',
        )
        self.assertContains(response, 'Not recorded')

    def test_recent_productivity_table_is_limited_to_fourteen_logs(self):
        today = timezone.localdate()
        ProductivityLog.objects.bulk_create([
            ProductivityLog(
                officer=self.user,
                record_date=today - timedelta(days=index),
                patients_cleared=index + 1,
                ward_cases=index,
                procedures_completed=index,
                avg_consult_minutes=10.0 + index,
                punctuality_rate=90.0,
                punctuality_status='On-Time',
            )
            for index in range(16)
        ])

        response = self.client.get(self.url)

        recent_logs = response.context['prod_recent_logs']
        self.assertEqual(len(recent_logs), 14)
        self.assertEqual(
            recent_logs[0]['record_date_display'],
            today.strftime('%d %b %Y'),
        )
        self.assertEqual(
            recent_logs[-1]['record_date_display'],
            (today - timedelta(days=13)).strftime('%d %b %Y'),
        )


    def test_innovation_projects_are_classified_and_summarised(self):
        self._project(
            self.user, 'Local Sepsis Registry',
            innovation_type='Research', score=90.0, is_verified=True,
            nmrr_id='NMRR-26-001',
        )
        self._project(
            self.user, 'CRC-26-001A',
            innovation_type='Clinical Trial', score=70.0,
        )
        self._project(
            self.user, 'Legacy Technology Record',
            innovation_type=None, category='Technology Adaptation', score=80.0,
        )
        self._project(
            self.user, 'Community Screening Paper',
            innovation_type='Publication', score=60.0,
        )
        self._project(
            self.user, 'Legacy Operational Record',
            innovation_type=None, category='System Compliance', score=50.0,
        )
        self._project(
            self.user, 'Prior Year Record',
            innovation_type='Research', score=0.0,
            submitted_year=self.year - 1,
        )

        response = self.client.get(self.url)

        context = response.context
        self.assertEqual(context['ops_total_projects'], 6)
        self.assertEqual(context['ops_verified_projects'], 1)
        self.assertEqual(context['ops_pending_projects'], 5)
        self.assertEqual(context['ops_publication_count'], 1)
        self.assertEqual(context['ops_uncategorised_count'], 1)
        self.assertAlmostEqual(context['ops_average_score'], 58.3333, places=3)
        self.assertFalse(context['ops_average_score_is_provisional'])
        self.assertEqual(len(context['ops_research_projects']), 2)
        self.assertEqual(len(context['ops_trial_projects']), 1)
        self.assertEqual(len(context['ops_technology_projects']), 1)
        self.assertEqual(len(context['ops_publication_projects']), 1)
        self.assertEqual(len(context['ops_uncategorised_projects']), 1)
        self.assertEqual(
            context['ops_research_projects'][0]['status_label'],
            'Verified',
        )
        self.assertEqual(
            context['ops_technology_projects'][0]['proficiency_display'],
            'Not recorded',
        )
        self.assertContains(response, 'Local Sepsis Registry')
        self.assertContains(response, 'NMRR-26-001')
        self.assertContains(response, 'Prior Year Record')
        self.assertContains(response, 'General/Uncategorised')

    def test_average_score_is_provisional_without_verified_projects(self):
        self._project(
            self.user, 'Unverified Research',
            innovation_type='Research', score=82.0,
        )

        response = self.client.get(self.url)

        context = response.context
        self.assertEqual(context['ops_average_score'], 82.0)
        self.assertTrue(context['ops_average_score_is_provisional'])
        self.assertContains(response, 'Provisional')
        self.assertContains(response, 'No verified project yet')

    def test_department_leaderboard_uses_counts_and_tie_breaks(self):
        peer_high = self._staff('rank_high', first_name='Bella')
        peer_verified = self._staff('rank_verified', first_name='Cheng')
        other_department = self._staff(
            'rank_other', department='FMS', first_name='Zara',
        )

        for index in range(2):
            self._project(
                self.user, f'Current User Project {index}',
                innovation_type='Research',
            )
        self._project(
            self.user, 'Prior Year Project',
            innovation_type='Research', submitted_year=self.year - 1,
        )
        for index in range(3):
            self._project(
                peer_high, f'High Performer Project {index}',
                innovation_type='Research',
            )
        self._project(
            peer_verified, 'Verified Peer Project',
            innovation_type='Research', is_verified=True,
        )
        self._project(
            peer_verified, 'Unverified Peer Project',
            innovation_type='Research',
        )
        for index in range(5):
            self._project(
                other_department, f'Other Department Project {index}',
                innovation_type='Research',
            )

        response = self.client.get(self.url)

        context = response.context
        self.assertEqual(context['ops_dept_rank_total'], 3)
        self.assertEqual(context['ops_dept_rank'], 3)
        self.assertEqual(context['ops_dept_rank_display'], '#3 of 3')
        self.assertEqual(context['ops_total_projects'], 3)
        self.assertEqual(
            [row['user_id'] for row in context['ops_leaderboard']],
            [peer_high.id, peer_verified.id, self.user.id],
        )
        self.assertNotIn(
            other_department.id,
            [row['user_id'] for row in context['ops_leaderboard']],
        )
        self.assertContains(response, 'Dept Leaderboard (%s)' % self.year)

    def test_department_leaderboard_breaks_ties_by_publication_then_name(self):
        publication_peer = self._staff(
            'rank_publication', first_name='Zara',
        )
        name_peer = self._staff('rank_name', first_name='Ahmad')

        self._project(
            self.user, 'Current User Research',
            innovation_type='Research',
        )
        self._project(
            publication_peer, 'Peer Publication',
            innovation_type='Publication',
        )
        self._project(
            name_peer, 'Peer Research',
            innovation_type='Research',
        )

        response = self.client.get(self.url)

        context = response.context
        self.assertEqual(context['ops_dept_rank_display'], '#3 of 3')
        self.assertEqual(
            [row['name'] for row in context['ops_leaderboard']],
            ['Zara', 'Ahmad', 'Amir Hakim'],
        )


class InterpersonalDashboardPhase3CTests(TestCase):
    def setUp(self):
        # Keep response.context usable under Django 5.0.3 + Python 3.14.
        copy_patcher = patch('django.test.client.copy', new=lambda value: value)
        copy_patcher.start()
        self.addCleanup(copy_patcher.stop)

        self.year = timezone.localdate().year
        self.user = self._staff(
            'interpersonal_dashboard_user',
            first_name='Aina',
            last_name='Rahman',
        )
        self.client.force_login(self.user)
        self.url = reverse('staff_dashboard') + '?section=Interpersonal'

    def _staff(self, username, department='CTS', first_name='', last_name=''):
        user = User.objects.create_user(
            username=username,
            first_name=first_name,
            last_name=last_name,
        )
        UserProfile.objects.create(
            user=user,
            role='STAFF',
            department=department,
        )
        return user

    def test_empty_interpersonal_dashboard_uses_no_data_and_no_fake_content(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        context = response.context
        self.assertFalse(context['mypsq_has_data'])
        self.assertIsNone(context['mypsq_avg_score'])
        self.assertIsNone(context['mypsq_pct'])
        self.assertEqual(context['mypsq_count'], 0)
        self.assertEqual(context['mypsq_latest_date_display'], 'No data')
        self.assertEqual(context['ei_total_reflections'], 0)
        self.assertEqual(context['ei_domain_count'], 0)
        self.assertIsNone(context['ei_composite'])
        self.assertEqual(context['ei_composite_display'], 'No data')
        self.assertEqual(context['ei_streak_weeks'], 0)
        self.assertEqual(context['kudos_feed_total'], 0)
        self.assertEqual(context['kudos_given_points'], 0)
        self.assertEqual(context['kudos_received_points'], 0)
        self.assertEqual(context['mentorship_mentor_count'], 0)
        self.assertEqual(context['mentorship_mentee_count'], 0)
        self.assertEqual(context['mentorship_mentor_hours'], 0)
        self.assertEqual(context['mentorship_signoff_display'], 'No data')

        self.assertContains(response, 'No data')
        self.assertContains(response, 'No active streak')
        self.assertContains(
            response,
            'No patient feedback recorded yet.',
        )
        self.assertContains(
            response,
            'No emotional reflections recorded yet.',
        )
        self.assertContains(
            response,
            'No personal Kudos activity recorded yet.',
        )
        self.assertContains(
            response,
            'No mentorship sessions recorded yet.',
        )
        self.assertContains(response, 'value="50"')
        self.assertNotContains(response, 'MoH Guidelines')
        self.assertNotContains(response, 'Karma')
        self.assertNotContains(response, 'Dr. Siti Fazura')
        self.assertNotContains(response, 'Dr. Chong Wei')
        self.assertNotContains(response, 'HO Dr. Farhan')
        self.assertNotContains(response, 'Verified by HOD')
        self.assertNotContains(response, 'AI Insight')
        self.assertNotContains(response, 'Burnout Risk Index')
        self.assertNotContains(response, '100% Real-Time')
        self.assertNotContains(response, '4.8 / 5.0')

    def test_ei_uses_all_time_domain_averages_without_zeroing_missing_values(self):
        today = timezone.localdate()
        EmotionalReflection.objects.create(
            officer=self.user,
            record_date=today,
            self_awareness_score=80,
            self_regulation_score=70,
            empathy_score=None,
            deescalation_score=60,
        )
        EmotionalReflection.objects.create(
            officer=self.user,
            record_date=today - timedelta(days=7),
            self_awareness_score=90,
            self_regulation_score=None,
            empathy_score=80,
            deescalation_score=None,
        )

        response = self.client.get(self.url)

        context = response.context
        cards = {
            card['key']: card for card in context['ei_domain_cards']
        }
        self.assertEqual(cards['self_awareness_score']['average'], 85)
        self.assertEqual(cards['self_regulation_score']['average'], 70)
        self.assertEqual(cards['empathy_score']['average'], 80)
        self.assertEqual(cards['deescalation_score']['average'], 60)
        self.assertEqual(cards['self_awareness_score']['recorded_count'], 2)
        self.assertEqual(cards['self_regulation_score']['recorded_count'], 1)
        self.assertEqual(context['ei_domain_count'], 4)
        self.assertEqual(context['ei_composite'], 74)
        self.assertFalse(context['ei_composite_is_provisional'])
        self.assertEqual(
            context['ei_composite_status_display'],
            'Complete (4/4 domains)',
        )
        self.assertEqual(
            [
                score['display']
                for score in context['ei_reflections'][0]['scores']
            ],
            ['80%', '70%', 'Not recorded', '60%'],
        )
        self.assertContains(response, 'Complete (4/4 domains)')
        self.assertContains(response, '85%')

    def test_ei_composite_is_provisional_when_legacy_domains_are_missing(self):
        EmotionalReflection.objects.create(
            officer=self.user,
            self_awareness_score=85,
        )

        response = self.client.get(self.url)

        context = response.context
        self.assertEqual(context['ei_domain_count'], 1)
        self.assertEqual(context['ei_composite'], 85)
        self.assertTrue(context['ei_composite_is_provisional'])
        self.assertEqual(
            context['ei_composite_status_display'],
            'Provisional (1/4 domains)',
        )
        self.assertContains(response, 'Provisional (1/4 domains)')

    def test_ei_weekly_streak_counts_unique_weeks_and_allows_one_week_grace(self):
        today = timezone.localdate()
        current_week_start = today - timedelta(days=today.weekday())
        previous_week_start = current_week_start - timedelta(days=7)
        EmotionalReflection.objects.create(
            officer=self.user,
            record_date=previous_week_start,
        )
        EmotionalReflection.objects.create(
            officer=self.user,
            record_date=previous_week_start + timedelta(days=1),
        )
        EmotionalReflection.objects.create(
            officer=self.user,
            record_date=previous_week_start - timedelta(days=7),
        )

        response = self.client.get(self.url)

        self.assertEqual(response.context['ei_streak_weeks'], 2)
        self.assertContains(response, 'Consecutive Weeks')

        EmotionalReflection.objects.create(
            officer=self.user,
            record_date=today,
        )
        response = self.client.get(self.url)

        self.assertEqual(response.context['ei_streak_weeks'], 3)

    def test_kudos_feed_is_personal_two_way_and_reports_real_points(self):
        peer_one = self._staff(
            'kudos_peer_one',
            first_name='Bella',
            last_name='Lim',
        )
        peer_two = self._staff(
            'kudos_peer_two',
            first_name='Chen',
            last_name='Wei',
        )
        PeerKudos.objects.create(
            sender=peer_one,
            receiver=self.user,
            category='Clinical Knowledge Sharing & CME',
            points=7,
            message='Terima kasih atas perkongsian CME.',
        )
        PeerKudos.objects.create(
            sender=self.user,
            receiver=peer_two,
            category='Shift Cover & Ward Relief',
            points=10,
            message='Bantuan liputan wad yang pantas.',
        )
        PeerKudos.objects.create(
            sender=peer_one,
            receiver=peer_two,
            category='Private',
            points=50,
            message='Private peer message',
        )

        response = self.client.get(self.url)

        context = response.context
        self.assertEqual(context['kudos_feed_total'], 2)
        self.assertEqual(context['kudos_given_count'], 1)
        self.assertEqual(context['kudos_received_count'], 1)
        self.assertEqual(context['kudos_given_points'], 10)
        self.assertEqual(context['kudos_received_points'], 7)
        self.assertEqual(
            {item['direction_label'] for item in context['kudos_feed']},
            {'Sent', 'Received'},
        )
        self.assertContains(response, 'Your Personal Two-Way Kudos Activity')
        self.assertContains(response, 'Dr. Bella Lim awarded you')
        self.assertContains(response, 'You awarded Dr. Chen Wei')
        self.assertContains(response, 'Terima kasih atas perkongsian CME.')
        self.assertContains(response, 'Bantuan liputan wad yang pantas.')
        self.assertNotContains(response, 'Private peer message')
        self.assertNotContains(response, 'Karma')

    def test_mentorship_uses_mentor_hours_active_mentees_and_verified_flags(self):
        verifier = self._staff(
            'mentorship_verifier',
            first_name='Head',
            last_name='Verifier',
        )
        today = timezone.localdate()
        MentorshipSession.objects.create(
            mentor=self.user,
            participant_role='mentor',
            mentee_name=' HO Alice ',
            topic='Bedside Clinical Supervision',
            notes='Sesi pertama.',
            session_date=today,
            duration_hours=2.0,
            is_verified=False,
        )
        MentorshipSession.objects.create(
            mentor=self.user,
            participant_role='mentor',
            mentee_name='ho alice',
            topic='Audit & Research Guidance',
            notes='Sesi kedua tanpa verifier.',
            session_date=today - timedelta(days=1),
            duration_hours=1.5,
            is_verified=True,
            verified_by=None,
        )
        MentorshipSession.objects.create(
            mentor=self.user,
            participant_role='mentor',
            mentee_name='Bob',
            topic='Postgraduate & Parallel Pathway',
            notes='Sesi tahun lepas.',
            session_date=date(self.year - 1, 6, 1),
            duration_hours=4.0,
            is_verified=True,
            verified_by=verifier,
        )
        MentorshipSession.objects.create(
            mentor=self.user,
            participant_role='mentee',
            mentee_name='Dr. Mentor',
            topic='On-Call Coping & Stress Adaptation',
            notes='Sesi sebagai mentee.',
            session_date=today,
            duration_hours=3.0,
            is_verified=True,
        )

        response = self.client.get(self.url)

        context = response.context
        self.assertEqual(context['mentorship_mentor_count'], 3)
        self.assertEqual(context['mentorship_mentee_count'], 1)
        self.assertEqual(context['mentorship_mentor_hours'], 7.5)
        self.assertEqual(context['mentorship_mentor_hours_display'], '7.5')
        self.assertEqual(context['mentorship_mentee_hours'], 3.0)
        self.assertEqual(context['mentorship_mentee_hours_display'], '3')
        self.assertEqual(context['mentorship_active_mentees'], 1)
        self.assertEqual(context['mentorship_mentor_verified_count'], 2)
        self.assertEqual(context['mentorship_signoff_rate'], 67)
        self.assertEqual(context['mentorship_signoff_display'], '67%')

        statuses = [
            (session['participant_name'], session['status_display'])
            for session in context['mentorship_sessions']
        ]
        self.assertIn((' HO Alice ', 'Pending Verification'), statuses)
        self.assertIn(('ho alice', 'Verified'), statuses)
        self.assertIn(
            ('Bob', 'Verified by Dr. Head Verifier'),
            statuses,
        )
        self.assertIn(('Dr. Mentor', 'Verified'), statuses)
        self.assertContains(response, 'Active Mentees (%s)' % self.year)
        self.assertContains(response, 'As Mentee')
        self.assertContains(response, 'Verified by Dr. Head Verifier')
        self.assertNotContains(response, 'Verified by HOD')

    def test_mypsq_uses_recorded_feedback_average_and_comments(self):
        MyPSQFeedback.objects.create(
            doctor=self.user,
            patient_category='Outpatient',
            q1_general=4,
            q2_technical=4,
            q3_interpersonal=4,
            q4_communication=4,
            q5_financial=4,
            q6_time=4,
            q7_accessibility=4,
            patient_comments='Penjelasan doktor sangat jelas.',
        )
        MyPSQFeedback.objects.create(
            doctor=self.user,
            patient_category='Inpatient',
            q1_general=5,
            q2_technical=5,
            q3_interpersonal=5,
            q4_communication=5,
            q5_financial=5,
            q6_time=5,
            q7_accessibility=5,
            patient_comments='',
        )

        response = self.client.get(self.url)

        context = response.context
        self.assertTrue(context['mypsq_has_data'])
        self.assertEqual(context['mypsq_count'], 2)
        self.assertEqual(context['mypsq_avg_score'], 4.5)
        self.assertEqual(context['mypsq_pct'], 90)
        self.assertEqual(
            context['mypsq_latest_date_display'],
            timezone.localdate().strftime('%d %b %Y'),
        )
        self.assertEqual(len(context['mypsq_comments']), 1)
        self.assertContains(response, '4.5')
        self.assertContains(response, 'Penjelasan doktor sangat jelas.')
        self.assertNotContains(
            response,
            'The doctor explained the treatment plan very clearly',
        )


class InterpersonalPersistencePhase2Tests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='interpersonal_test_user')
        UserProfile.objects.create(
            user=self.user,
            role='STAFF',
            department='CTS',
        )
        self.client.force_login(self.user)
        self.url = reverse('staff_dashboard') + '?section=Interpersonal'

    def _ei_data(self):
        return {
            'form_type': 'int_ei',
            'ei_self_awareness': '85',
            'ei_regulation': '80',
            'ei_empathy': '90',
            'ei_deescalation': '82',
            'ei_trigger': 'Aggressive Patient/Attendant',
            'ei_coping': 'De-escalation Protocol Applied',
            'ei_reflection': 'Saya mengawal emosi dan berbincang dengan rakan sekerja.',
        }

    def _post_ei(self, data=None):
        return self.client.post(
            self.url,
            data if data is not None else self._ei_data(),
        )

    def _mentor_data(self):
        return {
            'form_type': 'int_mentor',
            'mentor_role': 'mentee',
            'mentee_name': 'Dr. Azlan Shah',
            'mentor_date': '2026-10-18',
            'mentor_duration': '2 Hours',
            'mentor_domain': 'Postgraduate & Parallel Pathway',
            'mentor_notes': 'Perbincangan tindakan susulan.',
        }

    def _post_mentor(self, data=None):
        return self.client.post(
            self.url,
            data if data is not None else self._mentor_data(),
        )

    def test_ei_persists_four_domain_scores_and_structured_fields(self):
        response = self._post_ei()

        self.assertEqual(response.status_code, 302)
        reflection = EmotionalReflection.objects.get(officer=self.user)
        self.assertEqual(reflection.self_awareness_score, 85)
        self.assertEqual(reflection.self_regulation_score, 80)
        self.assertEqual(reflection.empathy_score, 90)
        self.assertEqual(reflection.deescalation_score, 82)
        self.assertEqual(
            reflection.trigger_event,
            'Aggressive Patient/Attendant',
        )
        self.assertEqual(
            reflection.coping_strategy,
            'De-escalation Protocol Applied',
        )
        self.assertEqual(
            reflection.reflection_notes,
            'Saya mengawal emosi dan berbincang dengan rakan sekerja.',
        )
        self.assertEqual(reflection.record_date, timezone.localdate())

    def test_ei_rejects_missing_or_out_of_range_scores(self):
        for invalid_score in ('', '-1', '101', 'not-a-number'):
            with self.subTest(score=invalid_score):
                EmotionalReflection.objects.filter(officer=self.user).delete()
                data = self._ei_data()
                data['ei_empathy'] = invalid_score

                response = self._post_ei(data)

                self.assertEqual(response.status_code, 302)
                self.assertFalse(
                    EmotionalReflection.objects.filter(officer=self.user).exists()
                )

    def test_ei_rejects_missing_or_invalid_required_choices(self):
        for field_name in ('ei_trigger', 'ei_coping', 'ei_reflection'):
            with self.subTest(missing=field_name):
                EmotionalReflection.objects.filter(officer=self.user).delete()
                data = self._ei_data()
                data.pop(field_name)

                response = self._post_ei(data)

                self.assertEqual(response.status_code, 302)
                self.assertFalse(
                    EmotionalReflection.objects.filter(officer=self.user).exists()
                )

        for field_name in ('ei_trigger', 'ei_coping'):
            with self.subTest(invalid=field_name):
                EmotionalReflection.objects.filter(officer=self.user).delete()
                data = self._ei_data()
                data[field_name] = 'Pilihan Tidak Sah'

                response = self._post_ei(data)

                self.assertEqual(response.status_code, 302)
                self.assertFalse(
                    EmotionalReflection.objects.filter(officer=self.user).exists()
                )

    def test_ei_accepts_boundary_scores(self):
        data = self._ei_data()
        data.update({
            'ei_self_awareness': '0',
            'ei_regulation': '100',
            'ei_empathy': '0',
            'ei_deescalation': '100',
        })

        response = self._post_ei(data)

        self.assertEqual(response.status_code, 302)
        reflection = EmotionalReflection.objects.get(officer=self.user)
        self.assertEqual(reflection.self_awareness_score, 0)
        self.assertEqual(reflection.self_regulation_score, 100)
        self.assertEqual(reflection.empathy_score, 0)
        self.assertEqual(reflection.deescalation_score, 100)

    def test_mentorship_persists_role_and_full_notes_without_truncation(self):
        long_notes = (
            'Perbincangan terperinci mengenai pengurusan pesakit kritikal, '
            'komunikasi dengan keluarga, dan perancangan tindakan susulan. '
        ) * 4
        data = self._mentor_data()
        data['mentor_notes'] = long_notes

        response = self._post_mentor(data)

        self.assertEqual(response.status_code, 302)
        session = MentorshipSession.objects.get(mentor=self.user)
        self.assertEqual(session.participant_role, 'mentee')
        self.assertEqual(session.mentee_name, 'Dr. Azlan Shah')
        self.assertEqual(
            session.topic,
            'Postgraduate & Parallel Pathway',
        )
        self.assertEqual(session.notes, long_notes.strip())
        self.assertGreater(len(session.notes), 200)
        self.assertNotIn('(Mentee)', session.mentee_name)
        self.assertNotIn(session.notes, session.topic)
        self.assertEqual(session.session_date, date(2026, 10, 18))
        self.assertEqual(session.duration_hours, 2.0)

    def test_mentorship_rejects_invalid_or_missing_required_fields(self):
        invalid_cases = (
            ('mentor_role', 'supervisor'),
            ('mentor_domain', 'Unknown Domain'),
            ('mentor_date', '2026-02-30'),
            ('mentor_duration', '3 Hours'),
            ('mentee_name', ''),
            ('mentor_notes', ''),
        )

        for field_name, invalid_value in invalid_cases:
            with self.subTest(field=field_name):
                MentorshipSession.objects.filter(mentor=self.user).delete()
                data = self._mentor_data()
                data[field_name] = invalid_value

                response = self._post_mentor(data)

                self.assertEqual(response.status_code, 302)
                self.assertFalse(
                    MentorshipSession.objects.filter(mentor=self.user).exists()
                )

        for field_name in (
            'mentor_role',
            'mentee_name',
            'mentor_date',
            'mentor_duration',
            'mentor_domain',
            'mentor_notes',
        ):
            with self.subTest(missing=field_name):
                MentorshipSession.objects.filter(mentor=self.user).delete()
                data = self._mentor_data()
                data.pop(field_name)

                response = self._post_mentor(data)

                self.assertEqual(response.status_code, 302)
                self.assertFalse(
                    MentorshipSession.objects.filter(mentor=self.user).exists()
                )

    def test_ei_domain_average_returns_none_for_missing_legacy_domains(self):
        legacy = EmotionalReflection.objects.create(
            officer=self.user,
            self_awareness_score=85,
        )
        current = EmotionalReflection.objects.create(
            officer=self.user,
            self_awareness_score=80,
            self_regulation_score=70,
            empathy_score=90,
            deescalation_score=60,
        )

        self.assertEqual(
            _average_reflection_domains([legacy]),
            [85, None, None, None],
        )
        self.assertEqual(
            _average_reflection_domains([current]),
            [80, 70, 90, 60],
        )


class HODFeedbackAcknowledgmentPhase2Tests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='feedback_receiver')
        UserProfile.objects.create(
            user=self.user,
            role='STAFF',
            department='CTS',
        )
        self.hod = User.objects.create_user(username='feedback_sender')
        UserProfile.objects.create(
            user=self.hod,
            role='HOD',
            department='CTS',
        )
        self.client.force_login(self.user)
        self.url = reverse('staff_dashboard') + '?section=Dashboard'
        self.feedback = HODFeedback.objects.create(
            sender_hod=self.hod,
            receiver_staff=self.user,
            severity='INFO',
            message_text='Sila lengkapkan dokumentasi klinikal.',
        )

    def _post_ack(self, feedback_id):
        return self.client.post(
            self.url,
            {
                'form_type': 'acknowledge_feedback',
                'feedback_id': str(feedback_id),
            },
        )

    def test_acknowledgment_sets_boolean_and_timestamp(self):
        response = self._post_ack(self.feedback.id)

        self.assertEqual(response.status_code, 302)
        self.feedback.refresh_from_db()
        self.assertTrue(self.feedback.is_acknowledged)
        self.assertIsNotNone(self.feedback.acknowledged_at)
        self.assertTrue(timezone.is_aware(self.feedback.acknowledged_at))

    def test_acknowledgment_is_idempotent(self):
        self._post_ack(self.feedback.id)
        self.feedback.refresh_from_db()
        first_acknowledged_at = self.feedback.acknowledged_at

        response = self._post_ack(self.feedback.id)

        self.assertEqual(response.status_code, 302)
        self.feedback.refresh_from_db()
        self.assertTrue(self.feedback.is_acknowledged)
        self.assertEqual(self.feedback.acknowledged_at, first_acknowledged_at)

    def test_staff_cannot_acknowledge_another_staff_feedback(self):
        other_staff = User.objects.create_user(username='other_feedback_receiver')
        UserProfile.objects.create(
            user=other_staff,
            role='STAFF',
            department='CTS',
        )
        other_feedback = HODFeedback.objects.create(
            sender_hod=self.hod,
            receiver_staff=other_staff,
            severity='WARNING',
            message_text='Maklum balas untuk staf lain.',
        )

        response = self._post_ack(other_feedback.id)

        self.assertEqual(response.status_code, 302)
        other_feedback.refresh_from_db()
        self.assertFalse(other_feedback.is_acknowledged)
        self.assertIsNone(other_feedback.acknowledged_at)

    def test_invalid_or_missing_feedback_id_is_ignored(self):
        for invalid_id in ('abc', '', '999999'):
            with self.subTest(feedback_id=invalid_id):
                self.feedback.refresh_from_db()
                self.feedback.is_acknowledged = False
                self.feedback.acknowledged_at = None
                self.feedback.save(
                    update_fields=['is_acknowledged', 'acknowledged_at']
                )

                response = self._post_ack(invalid_id)

                self.assertEqual(response.status_code, 302)
                self.feedback.refresh_from_db()
                self.assertFalse(self.feedback.is_acknowledged)
                self.assertIsNone(self.feedback.acknowledged_at)


class PRIScoreCompatibilityPhase2Tests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='pri_compatibility_user')

    def test_new_ei_record_uses_average_of_four_domains(self):
        EmotionalReflection.objects.create(
            officer=self.user,
            self_awareness_score=80,
            self_regulation_score=70,
            empathy_score=90,
            deescalation_score=60,
        )

        result = calculate_pri_score(self.user)

        self.assertEqual(result['score_interpersonal'], 83)

    def test_legacy_ei_record_keeps_self_awareness_contribution(self):
        EmotionalReflection.objects.create(
            officer=self.user,
            self_awareness_score=85,
        )

        result = calculate_pri_score(self.user)

        self.assertEqual(result['score_interpersonal'], 86)

    def test_mixed_legacy_and_new_ei_records_average_available_domains(self):
        EmotionalReflection.objects.create(
            officer=self.user,
            self_awareness_score=85,
        )
        EmotionalReflection.objects.create(
            officer=self.user,
            self_awareness_score=80,
            self_regulation_score=70,
            empathy_score=90,
            deescalation_score=60,
        )

        result = calculate_pri_score(self.user)

        self.assertEqual(result['score_interpersonal'], 85)


class ModuleScoreEngineTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='module_score_user',
            password='test-pass',
        )
        self.today = timezone.localdate()

    def _aware(self, day_offset=0, hour=9, minute=0):
        day = self.today + timedelta(days=day_offset)
        naive = datetime.combine(day, datetime.min.time())
        naive += timedelta(hours=hour, minutes=minute)
        return timezone.make_aware(naive)

    def _assert_module(self, result, key, score, status='OK', n=None):
        module = result['by_key'][key]
        self.assertEqual(module['status'], status)
        if score is None:
            self.assertIsNone(module['score'])
        else:
            self.assertAlmostEqual(module['score'], score, places=1)
        if n is not None:
            self.assertEqual(module['n'], n)
        return module

    def test_all_module_formulas_and_return_contract(self):
        for offset, verified, successful in (
            (0, True, True),
            (1, True, True),
            (2, True, False),
            (3, False, True),
        ):
            ProcedureLog.objects.create(
                officer=self.user,
                procedure_date=self.today - timedelta(days=offset),
                is_verified=verified,
                is_successful=successful,
            )

        for offset, start_hour, end_hour, on_time in (
            (0, 9, 11, True),
            (1, 9, 12, True),
            (2, 9, 14, False),
        ):
            DocumentationLog.objects.create(
                officer=self.user,
                patient_id=f'DOC-{offset}',
                encounter_at=self._aware(-offset, start_hour),
                completed_at=self._aware(-offset, end_hour),
                delay_hours=end_hour - start_hour,
                is_ontime=on_time,
                is_completed=True,
            )
        DocumentationLog.objects.create(
            officer=self.user,
            patient_id='DOC-PENDING',
            encounter_at=self._aware(0, 8),
            completed_at=None,
            is_completed=False,
        )

        for domain in (
            'NCD',
            'CHILD_ADOLESCENT',
            'GERIATRIC_PALLIATIVE',
            'MENTAL_HEALTH',
            'WOMENS_HEALTH',
            'COMMUNICABLE_DISEASE',
        ):
            CPDClaim.objects.create(
                officer=self.user,
                topic=f'Approved CPD {domain}',
                kkm_domain=domain,
                points=10,
                event_date=self.today,
                status='APPROVED',
            )
        CPDClaim.objects.create(
            officer=self.user,
            topic='Pending CPD',
            kkm_domain='NCD',
            points=20,
            event_date=self.today,
            status='PENDING',
        )
        CPDClaim.objects.create(
            officer=self.user,
            topic='Rejected CPD',
            kkm_domain='NCD',
            points=10,
            event_date=self.today,
            status='REJECTED',
        )

        declaration = PolicyDeclaration.objects.create(
            officer=self.user,
            year=self.today.year,
        )
        for question_number in range(1, 21):
            PolicyItemResponse.objects.create(
                declaration=declaration,
                question_number=question_number,
                compliance_ratio=0.9,
            )

        for offset in range(30):
            ProductivityLog.objects.create(
                officer=self.user,
                record_date=self.today - timedelta(days=offset),
                patients_cleared=40,
            )


        InnovationProject.objects.create(
            officer=self.user,
            project_title='Verified innovation',
            description='Test',
            final_points=10,
            score=80,
            is_verified=True,
        )
        InnovationProject.objects.create(
            officer=self.user,
            project_title='Pending innovation',
            description='Test',
            final_points=5,
            score=80,
            is_verified=False,
        )

        MyPSQFeedback.objects.create(
            doctor=self.user,
            q1_general=4,
            q2_technical=4,
            q3_interpersonal=4,
            q4_communication=4,
            q5_financial=4,
            q6_time=4,
            q7_accessibility=4,
        )
        EmotionalReflection.objects.create(
            officer=self.user,
            record_date=self.today,
            self_awareness_score=90,
            self_regulation_score=80,
            empathy_score=70,
            deescalation_score=60,
        )

        sender = User.objects.create_user(username='kudos_sender')
        for points in (6, 9, 0):
            PeerKudos.objects.create(
                sender=sender,
                receiver=self.user,
                points=points,
            )

        MentorshipSession.objects.create(
            mentor=self.user,
            participant_role='mentor',
            mentee_name='Mentee A',
            topic='Topic A',
            session_date=self.today,
            duration_hours=2,
            is_verified=True,
        )
        MentorshipSession.objects.create(
            mentor=self.user,
            participant_role='mentor',
            mentee_name='Mentee B',
            topic='Topic B',
            session_date=self.today,
            duration_hours=3,
            is_verified=True,
        )
        MentorshipSession.objects.create(
            mentor=self.user,
            participant_role='mentor',
            mentee_name='Mentee C',
            topic='Topic C',
            session_date=self.today,
            duration_hours=10,
            is_verified=False,
        )
        MentorshipSession.objects.create(
            mentor=self.user,
            participant_role='mentee',
            mentee_name='Mentee D',
            topic='Topic D',
            session_date=self.today,
            duration_hours=10,
            is_verified=True,
        )

        result = get_module_scores(self.user, as_of=self.today)

        self.assertEqual(len(result['modules']), 10)
        self.assertEqual(result['recorded_count'], 10)
        self.assertEqual(result['scorable_count'], 10)
        self.assertEqual(
            set(result['by_key']),
            {module['key'] for module in result['modules']},
        )

        clinical = self._assert_module(
            result, 'clinical_delivery', 66.7, n=3
        )
        self.assertEqual(clinical['raw_value'], 2.0)
        self.assertEqual(clinical['display'], '66.7%')

        documentation = self._assert_module(
            result, 'documentation', 66.7, n=3
        )
        self.assertEqual(documentation['raw_value'], 2.0)

        cpd = self._assert_module(result, 'cpd', 100.0, n=6)
        self.assertEqual(cpd['breakdown']['points']['approved'], 60)
        self.assertEqual(cpd['breakdown']['coverage']['covered_count'], 6)
        self.assertEqual(cpd['breakdown']['coverage']['weighted_pct'], 100.0)
        self._assert_module(result, 'policies', 90.0, n=20)
        productivity = self._assert_module(
            result, 'productivity', 52.3, n=30
        )
        self.assertEqual(productivity['raw_value'], 40.0)

        innovation = self._assert_module(
            result, 'innovation', 75.0,
            status='PENDING_VERIFICATION', n=2,
        )
        self.assertTrue(innovation['is_provisional'])
        self.assertEqual(innovation['raw_value'], 15.0)

        self._assert_module(result, 'mypsq', 80.0, n=1)
        self._assert_module(result, 'emotional_intelligence', 75.0, n=1)
        self._assert_module(result, 'teamwork', 50.0, n=3)
        self._assert_module(result, 'mentorship', 50.0, n=2)


    def test_no_data_is_none_while_real_zero_is_zero(self):
        empty = get_module_scores(self.user, as_of=self.today)
        empty_productivity = empty['by_key']['productivity']
        self.assertIsNone(empty_productivity['score'])
        self.assertEqual(empty_productivity['status'], 'NO_DATA')
        self.assertFalse(empty_productivity['has_records'])
        self.assertEqual(empty['recorded_count'], 0)
        self.assertEqual(empty['scorable_count'], 0)

        ProductivityLog.objects.create(
            officer=self.user,
            record_date=self.today,
            patients_cleared=0,
        )
        zero = get_module_scores(self.user, as_of=self.today)
        zero_productivity = zero['by_key']['productivity']
        self.assertEqual(zero_productivity['score'], 0.0)
        self.assertEqual(zero_productivity['status'], 'ZERO')
        self.assertTrue(zero_productivity['has_records'])
        self.assertEqual(zero['recorded_count'], 1)
        self.assertEqual(zero['scorable_count'], 1)

    def test_invalid_documentation_timestamp_is_not_scored(self):
        DocumentationLog.objects.create(
            officer=self.user,
            patient_id='INVALID-TIMESTAMP',
            encounter_at=None,
            completed_at=self._aware(0, 10),
            is_completed=True,
        )
        result = get_module_scores(self.user, as_of=self.today)
        documentation = result['by_key']['documentation']
        self.assertIsNone(documentation['score'])
        self.assertEqual(documentation['status'], 'INVALID_DATA')
        self.assertTrue(documentation['has_records'])

    def test_pending_documentation_and_unverified_procedure_are_pending(self):
        DocumentationLog.objects.create(
            officer=self.user,
            patient_id='PENDING',
            encounter_at=self._aware(0, 9),
            completed_at=None,
            is_completed=False,
        )
        ProcedureLog.objects.create(
            officer=self.user,
            procedure_date=self.today,
            is_verified=False,
            is_successful=True,
        )
        result = get_module_scores(self.user, as_of=self.today)
        self.assertEqual(
            result['by_key']['documentation']['status'],
            'PENDING_VERIFICATION',
        )
        self.assertEqual(
            result['by_key']['clinical_delivery']['status'],
            'PENDING_VERIFICATION',
        )

    def test_policy_domain_fallback_is_provisional(self):
        PolicyDeclaration.objects.create(
            officer=self.user,
            year=self.today.year,
            score_domain_a=80,
            score_domain_b=80,
            score_domain_c=80,
            score_domain_d=80,
            score_domain_e=80,
        )
        result = get_module_scores(self.user, as_of=self.today)
        policies = result['by_key']['policies']
        self.assertAlmostEqual(policies['score'], 80.0, places=1)
        self.assertEqual(policies['status'], 'PROVISIONAL')
        self.assertTrue(policies['is_provisional'])
        self.assertEqual(policies['n'], 5)

    def test_productivity_window_and_duplicate_dates(self):
        ProductivityLog.objects.create(
            officer=self.user,
            record_date=self.today - timedelta(days=40),
            patients_cleared=60,
        )
        ProductivityLog.objects.create(
            officer=self.user,
            record_date=self.today,
            patients_cleared=40,
        )
        ProductivityLog.objects.create(
            officer=self.user,
            record_date=self.today,
            patients_cleared=50,
        )
        result = get_module_scores(self.user, as_of=self.today)
        productivity = result['by_key']['productivity']
        self.assertEqual(productivity['n'], 1)
        self.assertEqual(productivity['raw_value'], 50.0)

    def test_productivity_ewma_detects_burnout_drift(self):
        from .services import get_productivity_ewma_profile

        for i in range(10):
            day = self.today - timedelta(days=9 - i)
            cleared = 42 if i < 5 else 18
            consult = 12.0 if i < 5 else 19.0
            ProductivityLog.objects.create(
                officer=self.user,
                record_date=day,
                patients_cleared=cleared,
                avg_consult_minutes=consult,
            )

        profile = get_productivity_ewma_profile(self.user, as_of=self.today)
        self.assertTrue(profile['has_data'])
        self.assertEqual(profile['status'], 'ALERT')
        self.assertLess(profile['ewma_latest'], profile['lcl_latest'])



class SimulationSeederTests(TestCase):
    username = 'sim_test_doctor'

    def _run(self, *args):
        output = StringIO()
        call_command(
            'seed_simulation_data',
            *args,
            stdout=output,
        )
        return output.getvalue()

    @override_settings(DEBUG=False)
    def test_dry_run_does_not_write(self):
        output = self._run(
            '--dry-run',
            '--force',
            '--username', self.username,
        )
        self.assertIn('[DRY RUN]', output)
        self.assertFalse(
            User.objects.filter(username=self.username).exists()
        )
        self.assertEqual(DocumentationLog.objects.count(), 0)
        self.assertEqual(ProductivityLog.objects.count(), 0)
        self.assertEqual(CPDClaim.objects.count(), 0)

    @override_settings(DEBUG=False)
    def test_refuses_to_run_with_debug_false_without_force(self):
        with self.assertRaises(CommandError):
            self._run(
                '--dry-run',
                '--username', self.username,
            )

    @override_settings(DEBUG=False)
    def test_seed_creates_complete_data_and_scores(self):
        User.objects.create_user(username='dr_mail')
        real_user = User.objects.create_user(username='real_seed_user')
        real_log = ProductivityLog.objects.create(
            officer=real_user,
            record_date=timezone.localdate(),
            patients_cleared=99,
            operational_notes='REAL-RECORD',
        )

        output = self._run(
            '--force',
            '--username', self.username,
            '--days', '14',
            '--seed', '7',
        )
        user = User.objects.get(username=self.username)

        docs = DocumentationLog.objects.filter(
            officer=user,
            patient_id__startswith='SIM-DOC-',
        )
        self.assertTrue(docs.exists())
        for log in docs:
            self.assertIsNotNone(log.encounter_at)
            if log.is_completed:
                self.assertIsNotNone(log.completed_at)
            else:
                self.assertIsNone(log.completed_at)

        productivity = ProductivityLog.objects.filter(
            officer=user,
            operational_notes__startswith='SIM-PROD-',
        )
        self.assertEqual(productivity.count(), 14)
        self.assertEqual(
            productivity.values('record_date').distinct().count(),
            14,
        )

        cpd = CPDClaim.objects.filter(
            officer=user,
            topic__startswith='[SIM]',
        )
        self.assertEqual(cpd.count(), 6)
        self.assertEqual(
            sum(
                claim.points for claim in cpd
                if claim.status == 'APPROVED'
            ),
            48,
        )
        self.assertEqual(
            cpd.filter(kkm_domain__isnull=True).count(),
            0,
        )

        scores = get_module_scores(user, as_of=timezone.localdate())
        self.assertEqual(scores['recorded_count'], 3)
        self.assertEqual(scores['scorable_count'], 3)
        self.assertIsNotNone(
            scores['by_key']['documentation']['score']
        )
        self.assertIsNotNone(
            scores['by_key']['productivity']['score']
        )
        self.assertEqual(scores['by_key']['cpd']['score'], 77.6)

        self.assertIn('SEEDED', output)
        self.assertIn('Module scores', output)
        self.assertTrue(
            ProductivityLog.objects.filter(pk=real_log.pk).exists()
        )
        self.assertEqual(
            ProductivityLog.objects.filter(officer=real_user).count(),
            1,
        )

    @override_settings(DEBUG=False)
    def test_existing_simulation_records_require_reset(self):
        self._run(
            '--force',
            '--username', self.username,
            '--days', '10',
            '--seed', '3',
        )
        with self.assertRaises(CommandError):
            self._run(
                '--force',
                '--username', self.username,
                '--days', '10',
                '--seed', '3',
            )

    @override_settings(DEBUG=False)
    def test_reset_replaces_only_simulation_records(self):
        self._run(
            '--force',
            '--username', self.username,
            '--days', '10',
            '--seed', '3',
        )
        user = User.objects.get(username=self.username)
        before_docs = DocumentationLog.objects.filter(
            officer=user,
            patient_id__startswith='SIM-DOC-',
        ).count()

        other_user = User.objects.create_user(username='other_real_user')
        real_log = DocumentationLog.objects.create(
            officer=other_user,
            patient_id='REAL-1',
            encounter_at=timezone.now(),
            completed_at=timezone.now(),
            is_completed=True,
        )

        output = self._run(
            '--force',
            '--reset',
            '--username', self.username,
            '--days', '10',
            '--seed', '3',
        )

        self.assertEqual(
            DocumentationLog.objects.filter(
                officer=user,
                patient_id__startswith='SIM-DOC-',
            ).count(),
            before_docs,
        )
        self.assertTrue(
            DocumentationLog.objects.filter(pk=real_log.pk).exists()
        )
        self.assertIn('Dipadam', output)


class StaffDataSeederTests(TestCase):
    def test_seed_staff_data_creates_domain_scored_cpd_claims(self):
        call_command(
            'seed_staff_data',
            username='seeded_staff_user',
            stdout=StringIO(),
        )

        user = User.objects.get(username='seeded_staff_user')
        claims = CPDClaim.objects.filter(officer=user).order_by('event_date')

        self.assertEqual(claims.count(), 4)
        self.assertEqual(
            {claim.kkm_domain for claim in claims},
            {'NCD', 'CHILD_ADOLESCENT', 'GERIATRIC_PALLIATIVE'},
        )
        self.assertTrue(all(claim.sub_category for claim in claims))
        self.assertEqual(
            [claim.points for claim in claims],
            [20, 12, 8, 13],
        )
        self.assertEqual(
            sum(
                claim.points for claim in claims
                if claim.status == 'APPROVED'
            ),
            40,
        )


class CusumEngineTests(TestCase):
    def test_default_parameters_match_documentation_contract(self):
        parameters = CusumParameters()

        self.assertEqual(parameters.p0, 0.20)
        self.assertEqual(parameters.p1, 0.35)
        self.assertEqual(parameters.h, 4.5)
        self.assertAlmostEqual(
            parameters.late_increment,
            0.559616,
            places=6,
        )
        self.assertAlmostEqual(
            parameters.on_time_increment,
            -0.207639,
            places=6,
        )
        self.assertEqual(parameters.watch_threshold, 2.25)

    def test_six_late_out_of_twenty_does_not_alert(self):
        outcomes = [True] * 6 + [False] * 14

        result = bernoulli_cusum(outcomes)

        self.assertEqual(result.observation_count, 20)
        self.assertEqual(result.alert_count, 0)
        self.assertEqual(result.state, 'IN_CONTROL')
        self.assertLess(max(step.cusum_value for step in result.steps), 4.5)
        self.assertAlmostEqual(
            max(step.cusum_value for step in result.steps),
            3.357695,
            places=6,
        )

    def test_nine_consecutive_late_notes_trigger_alert(self):
        result = bernoulli_cusum([True] * 9)

        self.assertEqual(result.observation_count, 9)
        self.assertEqual(result.alert_count, 1)
        self.assertEqual(result.state, 'ALERT')
        self.assertEqual(len(result.alerts), 1)
        self.assertEqual(result.alerts[0].sequence, 9)
        self.assertFalse(result.steps[7].alert_triggered)
        self.assertTrue(result.steps[8].alert_triggered)
        self.assertAlmostEqual(result.cusum_value, 5.036542, places=6)

    def test_alert_resets_on_the_next_observation(self):
        result = bernoulli_cusum([True] * 9 + [False])

        self.assertEqual(result.alert_count, 1)
        self.assertEqual(result.observation_count, 10)
        self.assertEqual(result.steps[9].cusum_before, 0.0)
        self.assertEqual(result.steps[9].cusum_value, 0.0)
        self.assertEqual(result.state, 'IN_CONTROL')

    def test_five_late_notes_enter_watch_band(self):
        result = bernoulli_cusum([True] * 5)

        self.assertEqual(result.alert_count, 0)
        self.assertEqual(result.state, 'WATCH')
        self.assertAlmostEqual(result.cusum_value, 2.798079, places=6)

    def test_ten_on_time_notes_stay_in_control(self):
        result = bernoulli_cusum([False] * 10)

        self.assertEqual(result.alert_count, 0)
        self.assertEqual(result.state, 'IN_CONTROL')
        self.assertEqual(result.cusum_value, 0.0)

    def test_empty_history_is_insufficient_data(self):
        result = bernoulli_cusum([])

        self.assertEqual(result.observation_count, 0)
        self.assertEqual(result.alert_count, 0)
        self.assertEqual(result.state, 'INSUFFICIENT_DATA')
        self.assertEqual(result.steps, ())
        self.assertEqual(result.cusum_value, 0.0)

    def test_multiple_alerts_are_counted_with_reset(self):
        result = bernoulli_cusum([True] * 9 + [False] + [True] * 9)

        self.assertEqual(result.alert_count, 2)
        self.assertEqual(
            [alert.sequence for alert in result.alerts],
            [9, 19],
        )
        self.assertEqual(
            [alert.alert_number for alert in result.alerts],
            [1, 2],
        )

    def test_invalid_parameters_are_rejected(self):
        invalid_cases = (
            {'p0': 0.0},
            {'p1': 1.0},
            {'p0': 0.35, 'p1': 0.20},
            {'h': 0.0},
        )

        for parameters in invalid_cases:
            with self.subTest(parameters=parameters):
                with self.assertRaises(ValueError):
                    CusumParameters(**parameters)


class RecomputeCusumCommandTests(TestCase):
    AUTO = object()

    def setUp(self):
        self.as_of = date(2026, 6, 30)
        self.user = User.objects.create_user(username='cusum_doctor')
        self.other_user = User.objects.create_user(
            username='cusum_other_doctor'
        )

    def _run(self, *args):
        output = StringIO()
        call_command('recompute_cusum', *args, stdout=output)
        return output.getvalue()

    def _make_log(
        self,
        officer=None,
        index=0,
        late=False,
        encounter_at=None,
        completed_at=AUTO,
        is_completed=True,
    ):
        officer = officer or self.user
        if encounter_at is None:
            encounter_at = timezone.make_aware(
                datetime(2026, 1, 1, 9, 0)
            ) + timedelta(days=index)
        if completed_at is self.AUTO:
            completed_at = encounter_at + timedelta(
                hours=5 if late else 2
            )
        delay_hours = 0.0
        if completed_at is not None:
            delay_hours = (
                (completed_at - encounter_at).total_seconds() / 3600.0
            )
        return DocumentationLog.objects.create(
            officer=officer,
            patient_id=f'CUSUM-{officer.username}-{index}',
            encounter_type='Outpatient Consultation',
            encounter_at=encounter_at,
            completed_at=completed_at,
            delay_hours=delay_hours,
            is_ontime=not late,
            is_completed=is_completed,
        )

    def _make_sequence(self, outcomes, officer=None):
        logs = []
        for index, late in enumerate(outcomes):
            logs.append(self._make_log(
                officer=officer,
                index=index,
                late=late,
            ))
        return logs

    def test_nine_late_notes_create_snapshot_and_open_episode(self):
        logs = self._make_sequence([True] * 9)

        output = self._run(
            '--username', self.user.username,
            '--as-of', self.as_of.isoformat(),
        )

        snapshot = CusumSnapshot.objects.get(
            officer=self.user,
            module='documentation',
        )
        self.assertEqual(snapshot.state, 'ALERT')
        self.assertEqual(snapshot.observation_count, 9)
        self.assertEqual(snapshot.skipped_count, 0)
        self.assertEqual(snapshot.alert_count, 1)
        self.assertEqual(snapshot.last_sequence, 9)
        self.assertEqual(snapshot.last_source_id, logs[-1].id)
        self.assertEqual(snapshot.last_alert_number, 1)
        self.assertIsNotNone(snapshot.last_alert_at)
        self.assertAlmostEqual(snapshot.cusum_value, 5.036542, places=6)

        episode = CusumEpisode.objects.get(officer=self.user)
        self.assertEqual(episode.status, 'OPEN')
        self.assertEqual(episode.alert_number, 1)
        self.assertEqual(episode.trigger_sequence, 9)
        self.assertEqual(episode.source_id, logs[-1].id)
        self.assertEqual(episode.triggered_at, logs[-1].completed_at)
        self.assertAlmostEqual(episode.cusum_value, 5.036542, places=6)
        self.assertIn('state=ALERT', output)
        self.assertIn('alerts=1', output)

    def test_six_late_notes_out_of_twenty_do_not_create_alert(self):
        self._make_sequence([True] * 6 + [False] * 14)

        self._run(
            '--username', self.user.username,
            '--as-of', self.as_of.isoformat(),
        )

        snapshot = CusumSnapshot.objects.get(officer=self.user)
        self.assertEqual(snapshot.state, 'IN_CONTROL')
        self.assertEqual(snapshot.observation_count, 20)
        self.assertEqual(snapshot.alert_count, 0)
        self.assertLess(snapshot.cusum_value, 4.5)
        self.assertFalse(CusumEpisode.objects.exists())

    def test_pending_previous_year_and_invalid_logs_are_handled(self):
        self._make_log(index=0, late=False)
        self._make_log(index=1, late=False)

        previous_year_encounter = timezone.make_aware(
            datetime(2025, 12, 31, 9, 0)
        )
        self._make_log(
            index=2,
            encounter_at=previous_year_encounter,
            completed_at=previous_year_encounter + timedelta(hours=2),
        )
        self._make_log(
            index=3,
            encounter_at=timezone.make_aware(datetime(2026, 2, 1, 9, 0)),
            completed_at=None,
            is_completed=True,
        )
        reversed_encounter = timezone.make_aware(
            datetime(2026, 2, 2, 9, 0)
        )
        self._make_log(
            index=4,
            encounter_at=reversed_encounter,
            completed_at=reversed_encounter - timedelta(hours=1),
        )
        self._make_log(
            index=5,
            encounter_at=timezone.make_aware(datetime(2026, 2, 3, 9, 0)),
            completed_at=timezone.make_aware(datetime(2026, 7, 2, 9, 0)),
        )
        DocumentationLog.objects.create(
            officer=self.user,
            patient_id='PENDING-1',
            encounter_at=timezone.make_aware(datetime(2026, 2, 4, 9, 0)),
            completed_at=None,
            is_completed=False,
        )

        self._run(
            '--username', self.user.username,
            '--as-of', self.as_of.isoformat(),
        )

        snapshot = CusumSnapshot.objects.get(officer=self.user)
        self.assertEqual(snapshot.observation_count, 2)
        self.assertEqual(snapshot.skipped_count, 2)
        self.assertEqual(snapshot.alert_count, 0)
        self.assertEqual(snapshot.state, 'IN_CONTROL')

    def test_exact_four_hour_completion_is_on_time(self):
        encounter = timezone.make_aware(datetime(2026, 3, 1, 9, 0))
        self._make_log(
            encounter_at=encounter,
            completed_at=encounter + timedelta(hours=4),
        )

        self._run(
            '--username', self.user.username,
            '--as-of', self.as_of.isoformat(),
        )

        snapshot = CusumSnapshot.objects.get(officer=self.user)
        self.assertEqual(snapshot.observation_count, 1)
        self.assertEqual(snapshot.cusum_value, 0.0)
        self.assertEqual(snapshot.state, 'IN_CONTROL')
        self.assertEqual(snapshot.alert_count, 0)

    def test_completion_after_four_hours_is_late(self):
        encounter = timezone.make_aware(datetime(2026, 3, 2, 9, 0))
        self._make_log(
            encounter_at=encounter,
            completed_at=encounter + timedelta(hours=4, seconds=1),
        )

        self._run(
            '--username', self.user.username,
            '--as-of', self.as_of.isoformat(),
        )

        snapshot = CusumSnapshot.objects.get(officer=self.user)
        self.assertEqual(snapshot.observation_count, 1)
        self.assertAlmostEqual(snapshot.cusum_value, 0.559616, places=6)
        self.assertEqual(snapshot.state, 'IN_CONTROL')

    def test_dry_run_json_does_not_write(self):
        self._make_sequence([True] * 9)

        output = self._run(
            '--username', self.user.username,
            '--as-of', self.as_of.isoformat(),
            '--dry-run',
            '--json',
        )
        payload = json.loads(output)
        result = payload['results'][0]

        self.assertTrue(payload['dry_run'])
        self.assertEqual(result['state'], 'ALERT')
        self.assertEqual(result['observation_count'], 9)
        self.assertEqual(result['alert_count'], 1)
        self.assertEqual(result['alert_sequences'], [9])
        self.assertIsNone(result['snapshot_written'])
        self.assertFalse(CusumSnapshot.objects.exists())
        self.assertFalse(CusumEpisode.objects.exists())

    def test_recompute_is_idempotent(self):
        self._make_sequence([True] * 9)
        args = (
            '--username', self.user.username,
            '--as-of', self.as_of.isoformat(),
        )

        self._run(*args)
        snapshot_id = CusumSnapshot.objects.get(officer=self.user).id
        output = self._run(*args)

        self.assertEqual(CusumSnapshot.objects.count(), 1)
        self.assertEqual(CusumEpisode.objects.count(), 1)
        self.assertEqual(
            CusumSnapshot.objects.get(officer=self.user).id,
            snapshot_id,
        )
        self.assertIn('snapshot_created=False', output)
        self.assertIn('episodes_updated=1', output)

    def test_reset_clears_stale_snapshot_and_episodes(self):
        self._make_sequence([True] * 9)
        args = (
            '--username', self.user.username,
            '--as-of', self.as_of.isoformat(),
        )
        self._run(*args)
        self.assertEqual(CusumEpisode.objects.count(), 1)

        DocumentationLog.objects.filter(officer=self.user).delete()
        self._run(*args, '--reset')

        snapshot = CusumSnapshot.objects.get(officer=self.user)
        self.assertEqual(snapshot.state, 'INSUFFICIENT_DATA')
        self.assertEqual(snapshot.observation_count, 0)
        self.assertEqual(snapshot.alert_count, 0)
        self.assertIsNone(snapshot.last_source_id)
        self.assertFalse(CusumEpisode.objects.exists())

    def test_all_processes_every_officer_with_documentation(self):
        self._make_sequence([True] * 9)
        self._make_log(officer=self.other_user, index=0, late=True)

        output = self._run(
            '--all',
            '--as-of', self.as_of.isoformat(),
        )

        self.assertEqual(CusumSnapshot.objects.count(), 2)
        self.assertEqual(
            CusumSnapshot.objects.get(officer=self.user).state,
            'ALERT',
        )
        self.assertEqual(
            CusumSnapshot.objects.get(officer=self.other_user).state,
            'IN_CONTROL',
        )
        self.assertIn(self.user.username, output)
        self.assertIn(self.other_user.username, output)

    def test_parameter_override_is_persisted(self):
        self._make_sequence([True] * 6)

        self._run(
            '--username', self.user.username,
            '--as-of', self.as_of.isoformat(),
            '--h', '3.0',
        )

        snapshot = CusumSnapshot.objects.get(officer=self.user)
        self.assertEqual(snapshot.h, 3.0)
        self.assertEqual(snapshot.state, 'ALERT')
        self.assertEqual(snapshot.alert_count, 1)
        self.assertEqual(CusumEpisode.objects.count(), 1)

    def test_shadow_mode_does_not_change_module_scores(self):
        self._make_sequence([True] * 9)
        before = get_module_scores(self.user, as_of=self.as_of)

        self._run(
            '--username', self.user.username,
            '--as-of', self.as_of.isoformat(),
        )

        after = get_module_scores(self.user, as_of=self.as_of)
        self.assertEqual(
            before['by_key']['documentation'],
            after['by_key']['documentation'],
        )
        self.assertEqual(before, after)

    def test_metadata_includes_late_on_time_and_pending_counts(self):
        self._make_sequence([False, False, True, True, True])
        self._make_log(index=5, is_completed=False, completed_at=None)

        output = self._run(
            '--username', self.user.username,
            '--as-of', self.as_of.isoformat(),
        )

        snapshot = CusumSnapshot.objects.get(officer=self.user)
        self.assertEqual(snapshot.metadata['late_count'], 3)
        self.assertEqual(snapshot.metadata['on_time_count'], 2)
        self.assertEqual(snapshot.metadata['pending_count'], 1)
        self.assertEqual(snapshot.observation_count, 5)
        self.assertIn('late=3 on_time=2 pending=1', output)

    def test_all_processes_officer_with_only_pending_notes(self):
        self._make_log(
            officer=self.other_user,
            index=0,
            is_completed=False,
            completed_at=None,
        )

        self._run('--all', '--as-of', self.as_of.isoformat())

        snapshot = CusumSnapshot.objects.get(officer=self.other_user)
        self.assertEqual(snapshot.observation_count, 0)
        self.assertEqual(snapshot.state, 'INSUFFICIENT_DATA')
        self.assertEqual(snapshot.metadata['late_count'], 0)
        self.assertEqual(snapshot.metadata['on_time_count'], 0)
        self.assertEqual(snapshot.metadata['pending_count'], 1)

    def test_requires_exactly_one_officer_selector(self):
        with self.assertRaises(CommandError):
            self._run('--as-of', self.as_of.isoformat())

        with self.assertRaises(CommandError):
            self._run(
                '--all',
                '--username', self.user.username,
                '--as-of', self.as_of.isoformat(),
            )

    def test_unknown_username_and_invalid_module_raise(self):
        with self.assertRaises(CommandError):
            self._run(
                '--username', 'not-a-real-user',
                '--as-of', self.as_of.isoformat(),
            )

        with self.assertRaises(CommandError):
            self._run(
                '--username', self.user.username,
                '--module', 'productivity',
                '--as-of', self.as_of.isoformat(),
            )

    def test_since_must_stay_within_as_of_year(self):
        with self.assertRaises(CommandError):
            self._run(
                '--username', self.user.username,
                '--as-of', self.as_of.isoformat(),
                '--since', '2025-12-31',
            )


class StaffCusumPerformanceCardTests(TestCase):
    """The staff Performance card must not show a false green CUSUM state."""

    def setUp(self):
        copy_patcher = patch('django.test.client.copy', new=lambda value: value)
        copy_patcher.start()
        self.addCleanup(copy_patcher.stop)

        self.user = User.objects.create_user(
            username='staff_cusum_card',
            first_name='Siti',
            last_name='Aminah',
        )
        UserProfile.objects.create(
            user=self.user,
            role='STAFF',
            department='CTS',
        )
        self.client.force_login(self.user)
        self.url = reverse('staff_dashboard') + '?section=Performance'

    def _snapshot(self, state='IN_CONTROL', metadata=None):
        return CusumSnapshot.objects.create(
            officer=self.user,
            module='documentation',
            state=state,
            cusum_value=1.0,
            alert_count=0,
            observation_count=5,
            metadata=metadata if metadata is not None else {},
        )

    def _cusum_card(self, response):
        html = response.content.decode('utf-8')
        self.assertIn('data-testid="cusum-card"', html)
        card = html.split('data-testid="cusum-card"', 1)[1]
        return card.split('<!-- POLICY COMPLIANCE BAR -->', 1)[0]

    def test_in_control_with_late_and_pending_notes_is_not_green(self):
        self._snapshot(metadata={'late_count': 1, 'pending_count': 2})
        session = self.client.session
        session['language'] = 'ms'
        session.save()

        response = self.client.get(self.url)
        card = self._cusum_card(response)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['cusum_late_count'], 1)
        self.assertEqual(response.context['cusum_pending_count'], 2)
        self.assertIn('Perlu Perhatian', card)
        self.assertNotIn('Needs Attention', card)
        self.assertIn('Anda ada <b>1</b> nota lewat SLA 4 jam.', card)
        self.assertIn('nota masih belum ditandatangani.', card)
        self.assertIn('background: #d97706; width:', card)
        self.assertNotIn('#dcfce7', card)

    def test_snapshot_without_metadata_keys_defaults_to_zero(self):
        self._snapshot(metadata={'as_of': '2026-06-30'})

        response = self.client.get(self.url)
        card = self._cusum_card(response)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['cusum_late_count'], 0)
        self.assertEqual(response.context['cusum_pending_count'], 0)
        self.assertIn('● In Control', card)
        self.assertIn('#dcfce7', card)
        self.assertNotIn('nota lewat SLA 4 jam', card)
        self.assertNotIn('belum ditandatangani', card)

    def test_clean_in_control_remains_green(self):
        self._snapshot(metadata={'late_count': 0, 'pending_count': 0})

        response = self.client.get(self.url)
        card = self._cusum_card(response)

        self.assertIn('● In Control', card)
        self.assertIn('#dcfce7', card)
        self.assertIn('background: #16a34a; width:', card)
        self.assertNotIn('Perlu Perhatian', card)

    def test_alert_state_remains_red(self):
        self._snapshot(state='ALERT', metadata={
            'late_count': 0,
            'pending_count': 0,
        })

        response = self.client.get(self.url)
        card = self._cusum_card(response)

        self.assertIn('● Alert', card)
        self.assertIn('#fee2e2', card)
        self.assertNotIn('Perlu Perhatian', card)

    def test_watch_state_remains_yellow(self):
        self._snapshot(state='WATCH', metadata={
            'late_count': 0,
            'pending_count': 0,
        })

        response = self.client.get(self.url)
        card = self._cusum_card(response)

        self.assertIn('● Watch', card)
        self.assertIn('background: #d97706; width:', card)


class KKMHba1cClinicalDeliveryTests(TestCase):
    """KKM Indicator-1 HbA1c logic for the FMS Clinical Delivery module."""

    def setUp(self):
        self.today = timezone.localdate()
        self.user = User.objects.create_user(username='kkm_fms_doctor')
        UserProfile.objects.create(
            user=self.user,
            role='STAFF',
            department='FMS',
        )

    def _visit(self, patient_ref, days_ago, hba1c, **overrides):
        values = {
            'officer': self.user,
            'patient_ref': patient_ref,
            'clinical_domain': 'FMS',
            'procedure_name': 'Type 2 Diabetes Mellitus (T2DM)',
            'primary_diagnosis': 'Type 2 Diabetes Mellitus',
            'procedure_date': self.today - timedelta(days=days_ago),
            'hba1c_percent': hba1c,
        }
        values.update(overrides)
        return ProcedureLog.objects.create(**values)

    def _not_met_cycle(
        self, patient_ref, baseline_days_ago=200, followup_days_ago=100,
    ):
        self._visit(patient_ref, baseline_days_ago, 12.0)
        self._visit(patient_ref, followup_days_ago, 11.5)

    def test_first_valid_reading_per_day_controls_cycle_and_cusum(self):
        start = date(2026, 1, 1)
        for day, value in [(0, 12), (1, None), (1, 11.5), (1, 7), (184, 11)]:
            self._visit('D', 0, value, procedure_date=start + timedelta(days=day))
        due = start + timedelta(days=183)
        self.assertIsNone(get_fms_clinical_score(self.user, due - timedelta(days=1))['score'])
        self.assertEqual(get_fms_clinical_score(self.user, due)['score'], 0)
        result = get_fms_outcome_cusum(self.user, due + timedelta(days=1))
        self.assertEqual([o['status'] for o in result['observations']], ['NOT_MET'])
        self.assertEqual(result['pending_cohort'][0]['baseline_date'], due + timedelta(days=1))

    def test_later_t2dm_diagnosis_cannot_create_pre_diagnosis_outcomes(self):
        for day, value in [(1, 13), (2, 7)]:
            self._visit('L', 0, value, procedure_date=date(2026, 1, day),
                        procedure_name='Hypertension', primary_diagnosis='')
        self._visit('L', 0, 12, procedure_date=date(2026, 2, 1))
        cutoff = date(2026, 2, 2)
        self.assertEqual(get_fms_new_patient_registrations(self.user, cutoff)['monthly_count'], 1)
        self.assertIsNone(get_fms_clinical_score(self.user, cutoff)['score'])
        self.assertEqual(get_fms_outcome_cusum(self.user, cutoff)['observation_count'], 0)

    def test_year_end_overdue_and_late_target_do_not_create_day_zero_success(self):
        self._visit('Y', 0, 12, procedure_date=date(2026, 7, 1))
        self._visit('Y', 0, 7, procedure_date=date(2027, 1, 1))
        end = get_fms_clinical_score(self.user, date(2026, 12, 31))
        self.assertEqual(end['counts']['pending'], 1)
        self.assertIsNone(end['score'])
        cutoff = date(2027, 1, 1)
        report = get_fms_clinical_score(self.user, cutoff)
        self.assertEqual((report['counts']['overdue'], report['denominator'], report['score']), (1, 1, 0))
        self.assertTrue(self._monitoring('Y', as_of=cutoff)['target_reached'])
        self.assertEqual(get_fms_outcome_cusum(self.user, cutoff)['observation_count'], 0)

    def test_independent_monthly_and_yearly_cycle_ledger(self):
        start = date(2026, 1, 1)
        for ref, readings in {
            'A': [(0, 13), (0, 13), (1, 12), (184, 7)],
            'B': [(0, 12), (183, 11.1)],
            'C': [(0, 12)],
            'D': [(0, 12), (183, 11)],
            'E': [(0, 12), (184, 12)],
            'F': [(0, 11.9), (1, 13)],
        }.items():
            for day, value in readings:
                self._visit(ref, 0, value, procedure_date=start + timedelta(days=day))
        jan = date(2026, 1, 31)
        regs = get_fms_new_patient_registrations(self.user, jan)
        self.assertEqual((regs['monthly_count'], regs['monthly_pct']), (5, 100))
        with override_settings(HBA1C_KPI_ELIGIBILITY_THRESHOLD=12.5):
            self.assertEqual(get_fms_new_patient_registrations(self.user, jan)['monthly_count'], 1)
        cutoff = start + timedelta(days=184)
        result = get_fms_clinical_score(self.user, cutoff)
        self.assertEqual(result['counts'], dict(achieved=3, not_met=1, overdue=2,
                                                completed=6, pending=2))
        self.assertEqual(result['score'], 50)
        self.assertEqual(get_module_scores(self.user, as_of=cutoff)['by_key']['clinical_delivery']['score'], 50)
        cusum = get_fms_outcome_cusum(self.user, cutoff)
        self.assertEqual([s['is_failure'] for s in cusum['steps']], [False, True, False, False])
        self.assertAlmostEqual(cusum['cusum_value'], 0.14433705, places=6)

    def test_hod_and_staff_cusum_use_same_scoped_observations(self):
        from .views import _compute_hba1c_cusum_surveillance

        self._visit('ACH', 200, 13.0)
        self._visit('ACH', 100, 10.0)      # Achieved cycle.
        self._visit('FAIL', 200, 12.0)
        self._visit('FAIL', 100, 11.5)     # Valid follow-up fails by deadline.
        self._visit('OVD', 200, 12.0)      # Overdue: excluded.
        self._visit('PND', 10, 12.5)       # Pending: excluded.
        self._visit('REG', 0, 12.0)        # Registration alone: pending.

        staff = get_fms_outcome_cusum(self.user, as_of=self.today)
        hod = _compute_hba1c_cusum_surveillance(
            self.user, 'FMS', 'Demo', as_of=self.today,
        )
        for key in (
            'numerator', 'denominator', 'observation_count',
            'cusum_value', 'cusum_state', 'historical_alert_count',
            'historical_peak', 'last_alert_date',
            'reporting_period_start', 'reporting_period_end',
            'evaluated_cohort', 'pending_cohort',
        ):
            self.assertEqual(hod[key], staff[key], key)
        self.assertEqual(
            [item['patient_ref'] for item in staff['observations']],
            ['ACH', 'FAIL'],
        )
        self.assertTrue(staff['observations'][0]['achieved'])
        self.assertTrue(staff['observations'][1]['is_failure'])
        self.assertEqual((staff['numerator'], staff['denominator']), (1, 2))
        self.assertEqual(staff['attainment_rate'], 50.0)
        self.assertEqual(staff['overdue_count'], 1)
        # ACH continues monitoring, plus PND and REG.
        self.assertEqual(staff['pending_count'], 3)
        self.assertAlmostEqual(staff['cusum_value'], 0.559616, places=5)
        self.assertEqual(staff['cusum_state'], 'IN_CONTROL')
        self.assertEqual(staff['historical_alert_count'], 0)
        self.assertIsNone(staff['last_alert_date'])
        self.assertEqual(hod['status_text'], 'IN CONTROL')

    def test_fms_dashboard_pending_zero_and_verification_queue(self):
        hod = User.objects.create_user('cohort_lead')
        UserProfile.objects.create(user=hod, role='HOD', department='FMS', hod_scope='NATIONAL')
        self.client.force_login(self.user)
        for i in range(11):
            self._visit(f'DEMO{i}', 1, 12)
        performance = self.client.get('/staff/?section=Performance')
        clinical = next(m for m in performance.context['module_results']
                        if m['key'] == 'clinical_delivery')
        self.assertIsNone(clinical['score'])
        self.assertEqual(clinical['status_label'], 'Awaiting follow-up')
        self.client.force_login(hod)
        url = '/cts-module/?tab=Skills&officer=kkm_fms_doctor'
        page = self.client.get(url)
        self.assertContains(page, 'No evaluated cases')
        self.assertEqual(len(page.context['pending_procedures']), 10)
        self.assertEqual(page.context['pending_procedure_count'], 11)
        self._visit('DONE', 200, 12.0)
        self._visit('DONE', 100, 11.5)   # Completed as Not Met at deadline.
        page = self.client.get(url)
        self.assertContains(page, '0.0%')
        self.assertNotContains(page, 'No evaluated cases')
        self.assertNotContains(page, '--1.0%')
        self.assertEqual(page.context['hba1c_cusum_data']['denominator'], 1)
        self.assertEqual(page.context['hba1c_cusum_data']['observation_count'], 1)

    def test_strict_baseline_reduction_is_counted_as_success(self):
        self._visit('P1', 120, 12.0)
        self._visit('P1', 30, 9.8)

        result = _kkm_hba1c_result(self.user, as_of=self.today)

        self.assertEqual(result['denominator'], 1)
        self.assertEqual(result['numerator'], 1)
        self.assertEqual(result['score'], 100.0)
        self.assertEqual(
            result['cohort_mode_label'],
            'Indicator-1 Cohort (Baseline HbA1c >= 12.0%)',
        )
        self.assertEqual(result['eligibility_threshold'], 12.0)
        self.assertTrue(result['evaluated_cohort'][0]['achieved'])

        module = get_module_scores(
            self.user, as_of=self.today
        )['by_key']['clinical_delivery']
        self.assertEqual(module['score'], 100.0)
        self.assertEqual(module['raw_value'], 1.0)
        self.assertEqual(module['denominator'], 1)
        self.assertIn('KKM Indicator-1', module['source'])

    def test_fallback_cohort_requires_explicit_enable_and_default_off(self):
        from django.test import override_settings

        self._visit('P2', 100, 8.0)
        self._visit('P2', 20, 7.0)

        result = _kkm_hba1c_result(self.user, as_of=self.today)

        self.assertEqual(result['denominator'], 0)
        self.assertIsNone(result['score'])
        self.assertEqual(result['status'], 'NO_DATA')
        self.assertIn('>= 12.0%', result['reason'])

        with override_settings(HBA1C_FALLBACK_COHORT_ENABLED=True):
            fallback = _kkm_hba1c_result(self.user, as_of=self.today)
        self.assertEqual(
            fallback['cohort_mode_label'],
            'T2DM Uncontrolled Cohort (Baseline HbA1c > 7.0%)',
        )
        self.assertEqual(fallback['denominator'], 1)
        self.assertEqual(fallback['score'], 100.0)
        self.assertEqual(
            fallback['evaluated_cohort'][0]['status_label'],
            'Achieved (-1.0%)',
        )

    def test_overdue_patient_without_followup_counts_as_failure(self):
        self._visit('P3', 200, 12.0)

        result = _kkm_hba1c_result(self.user, as_of=self.today)

        self.assertEqual(result['denominator'], 1)
        self.assertEqual(result['numerator'], 0)
        self.assertEqual(result['score'], 0.0)
        self.assertEqual(
            result['evaluated_cohort'][0]['status_label'],
            'Overdue (>183 Days No 6M HbA1c)',
        )

    def test_followup_outside_183_day_window_counts_as_failure(self):
        self._visit('P3-LATE', 300, 12.0)
        self._visit('P3-LATE', 100, 7.0)

        result = _kkm_hba1c_result(self.user, as_of=self.today)

        self.assertEqual(result['denominator'], 1)
        self.assertEqual(result['numerator'], 0)
        self.assertEqual(result['score'], 0.0)
        self.assertEqual(
            result['evaluated_cohort'][0]['status_label'],
            'Overdue (>183 Days No 6M HbA1c)',
        )

    def test_excluded_cohorts_do_not_reduce_score(self):
        self._visit(
            'P4',
            120,
            12.0,
            procedure_name='Type 1 Diabetes Mellitus (T1DM)',
            primary_diagnosis='Type 1 Diabetes Mellitus',
        )
        self._visit(
            'P5',
            120,
            12.0,
            primary_diagnosis='Gestational Diabetes Mellitus (GDM)',
        )

        result = _kkm_hba1c_result(self.user, as_of=self.today)

        self.assertEqual(result['excluded_count'], 2)
        self.assertEqual(result['denominator'], 0)
        self.assertIsNone(result['score'])
        self.assertEqual(result['status'], 'NO_DATA')

    def test_hba1c_eligibility_threshold_boundaries(self):
        # 11.9%: below the default 12.0% threshold, not KPI eligible.
        self._visit('B119', 100, 11.9)
        self._visit('B119', 30, 10.0)
        # 12.0%: exactly at threshold, eligible.
        self._visit('B120', 100, 12.0)
        self._visit('B120', 30, 10.9)
        # 12.1%: above threshold, eligible.
        self._visit('B121', 100, 12.1)
        self._visit('B121', 30, 11.0)

        result = _kkm_hba1c_result(self.user, as_of=self.today)

        self.assertEqual(
            [item['patient_ref'] for item in result['evaluated_cohort']],
            ['B120', 'B121'],
        )
        self.assertEqual(result['denominator'], 2)
        self.assertEqual(result['numerator'], 2)
        self.assertEqual(result['score'], 100.0)

    def test_fms_registrations_count_unique_eligible_new_patients_only(self):
        month_start = self.today.replace(day=1)
        last_year = self.today.replace(year=self.today.year - 1, month=6, day=15)

        # N1: kira sekali walaupun ada pendua dan susulan.
        self._visit('N1', 0, 12.5, procedure_date=month_start)
        self._visit('N1', 0, 12.5, procedure_date=month_start)
        self._visit('N1', 0, 9.0, procedure_date=month_start)
        # B119: di bawah ambang; masih boleh mendaftar dan menerima susulan.
        self._visit('B119', 0, 11.9, procedure_date=month_start)
        self._visit('B119', 0, 8.0, procedure_date=self.today)
        # B120/B121: sempadan tepat dan atas ambang layak KPI.
        self._visit('B120', 0, 12.0, procedure_date=month_start)
        self._visit('B121', 0, 12.1, procedure_date=month_start)
        # N4: kohort dikecualikan (T1DM).
        self._visit(
            'N4', 0, 12.0, procedure_date=month_start,
            procedure_name='Type 1 Diabetes Mellitus (T1DM)',
            primary_diagnosis='Type 1 Diabetes Mellitus',
        )
        # N5: CTS bukan domain FMS.
        self._visit('N5', 0, 12.0, procedure_date=month_start, clinical_domain='CTS')
        # N6: lawatan pertama tanpa HbA1c; bacaan >=12% kemudian ialah susulan.
        self._visit('N6', 0, None, procedure_date=month_start)
        self._visit('N6', 0, 12.5, procedure_date=self.today)
        # N7: pendaftaran baharu layak dalam bulan semasa.
        self._visit('N7', 0, 12.4, procedure_date=self.today)
        # Pesakit tahun lepas kekal untuk susulan tetapi bukan pendaftaran YTD.
        self._visit('OLD', 0, 12.0, procedure_date=last_year)
        self._visit('OLD', 0, 9.0, procedure_date=month_start)

        result = get_fms_new_patient_registrations(self.user, as_of=self.today)

        self.assertEqual(result['eligibility_threshold'], 12.0)
        self.assertEqual(
            [item['patient_ref'] for item in result['registrations']],
            ['OLD', 'N1', 'B119', 'B120', 'B121', 'N6', 'N7'],
        )
        self.assertEqual(
            [item['patient_ref'] for item in result['eligible_registrations']],
            ['OLD', 'N1', 'B120', 'B121', 'N6', 'N7'],
        )
        by_ref = {
            item['patient_ref']: item for item in result['registrations']
        }
        self.assertFalse(by_ref['B119']['kpi_eligible'])
        self.assertTrue(by_ref['N6']['kpi_eligible'])
        self.assertEqual(by_ref['N6']['registered_on'], self.today)
        self.assertEqual(by_ref['N6']['baseline_hba1c'], 12.5)
        self.assertTrue(by_ref['B120']['kpi_eligible'])
        self.assertEqual(result['target_per_month'], 5)
        self.assertEqual(result['annual_target'], 60)
        self.assertEqual(result['monthly_count'], 5)
        self.assertEqual(result['monthly_registration_count'], 6)
        self.assertEqual(result['monthly_target'], 5)
        self.assertEqual(result['monthly_pct'], 100)
        self.assertEqual(result['ytd_count'], 5)
        self.assertEqual(result['annual_count'], 5)
        self.assertEqual(result['ytd_target'], 5 * self.today.month)
        self.assertEqual(len(result['ytd_months']), self.today.month)
        self.assertEqual(
            result['ytd_months'][self.today.month - 1]['count'], 5,
        )
        # Pesakit bawah ambang masih boleh mendaftar dan ada susulan, tetapi
        # tidak masuk kohort KPI.
        cohort = _kkm_hba1c_result(self.user, as_of=self.today)
        cohort_refs = {
            item['patient_ref'] for item in (
                cohort['evaluated_cohort'] + cohort['pending_cohort']
            )
        }
        self.assertNotIn('B119', cohort_refs)
        # N6 tiada HbA1c pada lawatan pertama: tidak layak KPI untuk Roadmap,
        # tetapi kohort outcome kekal menggunakan HbA1c pertama tersedia.
        self.assertIn('N6', cohort_refs)

    def test_threshold_config_updates_all_consumers_consistently(self):
        from django.test import override_settings
        from .views import _compute_hba1c_cusum_surveillance

        self._visit('C-LOWER', 200, 11.9)
        self._visit('C-LOWER', 100, 10.5)
        self._visit('C-UPPER', 200, 12.5)
        self._visit('C-UPPER', 100, 12.0)

        def snapshot():
            staff = _kkm_hba1c_result(self.user, self.today)
            hod = _compute_hba1c_cusum_surveillance(self.user, 'FMS', 'Demo')
            regs = get_fms_new_patient_registrations(self.user, self.today)
            return staff, hod, regs

        staff, hod, regs = snapshot()
        self.assertEqual(staff['eligibility_threshold'], 12.0)
        self.assertEqual(
            [i['patient_ref'] for i in staff['evaluated_cohort']],
            ['C-UPPER'],
        )
        self.assertEqual((staff['numerator'], staff['denominator']), (0, 1))
        self.assertEqual((hod['numerator'], hod['denominator']), (0, 1))
        self.assertEqual(
            [i['patient_ref'] for i in hod['evaluated_cohort']],
            ['C-UPPER'],
        )
        self.assertEqual(
            [i['patient_ref'] for i in regs['eligible_registrations']],
            ['C-UPPER'],
        )

        with override_settings(HBA1C_KPI_ELIGIBILITY_THRESHOLD=11.0):
            staff, hod, regs = snapshot()
        self.assertEqual(staff['eligibility_threshold'], 11.0)
        self.assertEqual(
            [i['patient_ref'] for i in staff['evaluated_cohort']],
            ['C-LOWER', 'C-UPPER'],
        )
        self.assertEqual((staff['numerator'], staff['denominator']), (1, 2))
        self.assertEqual((hod['numerator'], hod['denominator']), (1, 2))
        self.assertEqual(
            [i['patient_ref'] for i in hod['evaluated_cohort']],
            ['C-LOWER', 'C-UPPER'],
        )
        self.assertEqual(regs['eligibility_threshold'], 11.0)
        self.assertEqual(
            [i['patient_ref'] for i in regs['eligible_registrations']],
            ['C-LOWER', 'C-UPPER'],
        )

    def test_new_registration_alone_does_not_create_cusum_observation(self):
        from .views import _compute_hba1c_cusum_surveillance

        self._visit('NEW1', 0, 12.5, procedure_date=self.today)

        regs = get_fms_new_patient_registrations(self.user, self.today)
        cohort = _kkm_hba1c_result(self.user, self.today)
        hod = _compute_hba1c_cusum_surveillance(self.user, 'FMS', 'Demo')

        self.assertEqual(regs['monthly_count'], 1)
        self.assertEqual(cohort['evaluated_cohort'], [])
        self.assertEqual(len(cohort['pending_cohort']), 1)
        self.assertEqual((cohort['numerator'], cohort['denominator']), (0, 0))
        self.assertIsNone(cohort['score'])
        self.assertEqual(hod['evaluated_cohort'], [])
        self.assertEqual(hod['denominator'], 0)
        self.assertEqual(hod['observation_count'], 0)
        self.assertEqual(hod['cusum_value'], 0.0)
        self.assertEqual(hod['status_text'], 'NO EVALUATED COHORT')
        self.assertIsNone(hod['historical_peak'])
        self.assertIsNone(hod['last_alert_date'])
        self.assertEqual(len(hod['pending_cohort']), 1)
        outcome = get_fms_outcome_cusum(self.user, as_of=self.today)
        self.assertEqual(outcome['observation_count'], 0)
        self.assertEqual(outcome['cusum_state'], 'INSUFFICIENT_DATA')

    def _monitoring(self, patient_ref, **kwargs):
        visits = list(
            ProcedureLog.objects.filter(
                patient_ref=patient_ref
            ).order_by('procedure_date', 'id')
        )
        return get_fms_patient_monitoring(visits, **kwargs)

    def test_monitoring_multiple_cycles_and_continuous_monitoring(self):
        self._visit('MC1', 250, 13.0)
        self._visit('MC1', 190, 10.0)
        self._visit('MC1', 130, 8.5)
        self._visit('MC1', 30, 7.0)

        mid = self._monitoring('MC1', as_of=self.today - timedelta(days=100))
        self.assertEqual(
            [c['status'] for c in mid['cycles']],
            ['ACHIEVED', 'ACHIEVED', 'PENDING'],
        )
        self.assertTrue(mid['continuous_monitoring'])
        self.assertTrue(mid['has_achievement'])
        self.assertEqual(mid['monitoring_status'], 'CONTINUOUS_MONITORING')
        self.assertEqual(mid['cycles'][0]['reduction'], 3.0)
        self.assertEqual(mid['cycles'][1]['reduction'], 1.5)

        final = self._monitoring('MC1', as_of=self.today)
        self.assertEqual(
            [c['status'] for c in final['cycles']],
            ['ACHIEVED', 'ACHIEVED', 'TARGET_REACHED'],
        )
        self.assertEqual(final['cycles'][0]['baseline_hba1c'], 13.0)
        self.assertEqual(final['cycles'][0]['latest_hba1c'], 10.0)
        self.assertEqual(
            final['cycles'][0]['deadline_date'],
            (self.today - timedelta(days=250)) + timedelta(days=183),
        )
        self.assertEqual(final['cycles'][1]['baseline_hba1c'], 10.0)
        self.assertEqual(final['cycles'][1]['baseline_date'],
                         self.today - timedelta(days=190))
        self.assertEqual(final['cycles'][2]['baseline_hba1c'], 8.5)
        self.assertEqual(final['cycles'][2]['latest_hba1c'], 7.0)
        self.assertTrue(final['cycles'][2]['target_reached'])
        self.assertEqual(final['cycles'][2]['reduction'], 1.5)
        self.assertEqual(final['monitoring_status'], 'TARGET_REACHED')
        self.assertFalse(final['continuous_monitoring'])

    def test_monitoring_exact_seven_percent_target_after_overdue_history(self):
        # Baseline 12.0 with no follow-up within 183 days -> Overdue.
        self._visit('T7', 400, 12.0)
        # First reading after the deadline (day 200) starts a new cycle at 7.8%.
        self._visit('T7', 200, 7.8)
        # Exact 7.0% target with only 0.8 pp reduction still counts as target.
        self._visit('T7', 100, 7.0)

        result = self._monitoring('T7', as_of=self.today)
        self.assertEqual(
            [c['status'] for c in result['cycles']],
            ['OVERDUE', 'TARGET_REACHED'],
        )
        self.assertEqual(result['cycles'][0]['baseline_hba1c'], 12.0)
        self.assertIsNone(result['cycles'][0]['latest_hba1c'])
        self.assertEqual(
            result['cycles'][0]['deadline_date'],
            (self.today - timedelta(days=400)) + timedelta(days=183),
        )
        self.assertEqual(result['cycles'][1]['baseline_hba1c'], 7.8)
        self.assertEqual(result['cycles'][1]['latest_hba1c'], 7.0)
        self.assertEqual(result['cycles'][1]['reduction'], 0.8)
        self.assertTrue(result['cycles'][1]['target_reached'])
        self.assertEqual(result['monitoring_status'], 'TARGET_REACHED')
        self.assertFalse(result['continuous_monitoring'])

    def test_monitoring_not_met_history_and_day_183_boundary(self):
        self._visit('OV1', 250, 12.0)
        self._visit('OV1', 100, 11.5)  # Day 150: invalid target.
        self._visit('OV1', 30, 9.0)    # After deadline: new cycle baseline.

        deadline_day = self._monitoring(
            'OV1', as_of=self.today - timedelta(days=67)
        )
        self.assertEqual(deadline_day['cycles'][0]['status'], 'NOT_MET')
        self.assertEqual(deadline_day['cycles'][0]['reduction'], 0.5)
        self.assertEqual(
            deadline_day['cycles'][0]['deadline_date'],
            self.today - timedelta(days=67),
        )

        failed = self._monitoring(
            'OV1', as_of=self.today - timedelta(days=66)
        )
        self.assertEqual(failed['cycles'][0]['status'], 'NOT_MET')
        self.assertEqual(failed['cycles'][0]['latest_hba1c'], 11.5)
        self.assertEqual(failed['monitoring_status'], 'NOT_MET')

        resumed = self._monitoring('OV1', as_of=self.today)
        self.assertEqual(
            [c['status'] for c in resumed['cycles']],
            ['NOT_MET', 'PENDING'],
        )
        # Failed cycle outcome is preserved, not erased by the next cycle.
        self.assertEqual(resumed['cycles'][0]['latest_hba1c'], 11.5)
        self.assertEqual(resumed['cycles'][1]['baseline_hba1c'], 9.0)
        self.assertEqual(resumed['cycles'][1]['baseline_date'],
                         self.today - timedelta(days=30))
        self.assertEqual(resumed['monitoring_status'], 'PENDING')

    def test_monitoring_cross_year_follow_up_and_no_duplicate_registration(self):
        baseline_date = date(self.today.year - 1, 12, 20)
        followup_date = date(self.today.year, 2, 15)
        later_date = date(self.today.year, 11, 1)
        self._visit('XY1', 0, 12.5, procedure_date=baseline_date)
        # Duplicate record on the same baseline date must not double register.
        self._visit('XY1', 0, 12.4, procedure_date=baseline_date)
        self._visit('XY1', 0, 11.0, procedure_date=followup_date)
        self._visit('XY1', 0, 10.0, procedure_date=later_date)

        result = self._monitoring('XY1', as_of=self.today)
        self.assertEqual(
            [c['status'] for c in result['cycles']],
            ['ACHIEVED', 'OVERDUE', 'PENDING'],
        )
        self.assertEqual(result['cycles'][0]['baseline_hba1c'], 12.5)
        self.assertEqual(result['cycles'][0]['baseline_date'], baseline_date)
        self.assertEqual(result['cycles'][0]['latest_date'], followup_date)
        self.assertEqual(result['cycles'][1]['baseline_date'], followup_date)
        self.assertEqual(result['cycles'][2]['baseline_date'], later_date)
        self.assertTrue(result['continuous_monitoring'])
        self.assertEqual(result['monitoring_status'], 'CONTINUOUS_MONITORING')

        regs = get_fms_new_patient_registrations(self.user, self.today)
        self.assertEqual(len(regs['registrations']), 1)
        self.assertEqual(regs['registrations'][0]['patient_ref'], 'XY1')
        self.assertEqual(regs['registrations'][0]['registered_on'], baseline_date)
        self.assertEqual(regs['registrations'][0]['baseline_hba1c'], 12.5)
        self.assertEqual(regs['monthly_registration_count'], 0)
        self.assertEqual(regs['monthly_count'], 0)
        self.assertEqual(regs['ytd_count'], 0)

    def test_monitoring_missing_baseline_duplicates_future_and_threshold(self):
        self._visit('MISS', 5, None)
        self._visit('DUP', 10, 12.5)
        self._visit('DUP', 10, 12.4)   # Same-date duplicate.
        self._visit('DUP', 5, 11.8)    # Day 5, not yet achieved.
        self._visit('DUP', -10, 6.0)   # Future record must be ignored.
        self._visit('FUT', -10, 13.0)  # Future-only baseline.
        self._visit('LOW', 5, 11.9)    # Below default 12.0% threshold.

        missing = self._monitoring('MISS', as_of=self.today)
        self.assertEqual(missing['monitoring_status'], 'NO_BASELINE')
        self.assertFalse(missing['has_baseline'])
        self.assertEqual(missing['cycles'], [])

        duplicate = self._monitoring('DUP', as_of=self.today)
        self.assertEqual([c['status'] for c in duplicate['cycles']], ['PENDING'])
        self.assertEqual(duplicate['cycles'][0]['baseline_hba1c'], 12.5)
        self.assertEqual(duplicate['cycles'][0]['latest_hba1c'], 11.8)
        self.assertEqual(duplicate['monitoring_status'], 'PENDING')

        future = self._monitoring('FUT', as_of=self.today)
        self.assertEqual(future['monitoring_status'], 'NO_BASELINE')

        low = self._monitoring('LOW', as_of=self.today)
        self.assertEqual(low['monitoring_status'], 'NOT_ELIGIBLE')
        self.assertFalse(low['eligible'])
        self.assertEqual(low['cycles'], [])

        regs = get_fms_new_patient_registrations(self.user, self.today)
        by_ref = {item['patient_ref']: item for item in regs['registrations']}
        self.assertEqual(len(regs['registrations']), 2)
        self.assertNotIn('FUT', by_ref)
        self.assertNotIn('MISS', by_ref)
        self.assertEqual(
            [item['patient_ref'] for item in regs['awaiting_baseline']],
            ['MISS'],
        )
        self.assertTrue(by_ref['DUP']['kpi_eligible'])
        self.assertFalse(by_ref['LOW']['kpi_eligible'])

    def test_patients_ui_displays_monitoring_cycles_en_and_bm(self):
        self._visit('UIP', 100, 13.0)
        self._visit('UIP', 30, 10.0)
        self.client.force_login(self.user)
        session = self.client.session
        session['language'] = 'en'
        session.save()
        url = '/staff/?section=Clinical&tab=delivery'
        page = self.client.get(url, {'patient_q': 'UIP', 'section': 'Clinical'})
        self.assertEqual(page.status_code, 200)
        monitoring = page.context['selected_patient']['monitoring']
        self.assertEqual(
            [c['status'] for c in monitoring['cycles']],
            ['ACHIEVED', 'PENDING'],
        )
        self.assertEqual(monitoring['monitoring_status'], 'CONTINUOUS_MONITORING')
        self.assertContains(page, 'HbA1c Monitoring Cycles')
        self.assertContains(page, 'Continuous Monitoring')
        self.assertContains(page, 'Achieved')
        self.assertContains(page, 'Deadline')

        session = self.client.session
        session['language'] = 'ms'
        session.save()
        page_bm = self.client.get(url, {'patient_q': 'UIP', 'section': 'Clinical'})
        self.assertContains(page_bm, 'Kitaran Pemantauan HbA1c')
        self.assertContains(page_bm, 'Pemantauan Berterusan')
        self.assertContains(page_bm, 'Tarikh Akhir')

    def test_clinical_score_mixed_cycles_and_pending_excluded(self):
        self._visit('A1', 200, 13.0)
        self._visit('A1', 100, 10.0)   # Achieved (-3.0 pp).
        self._visit('A2', 190, 12.5)
        self._visit('A2', 80, 7.0)     # Target reached.
        self._visit('A3', 180, 12.0)
        self._visit('A3', 60, 10.5)    # Achieved (-1.5 pp).
        self._visit('N1', 250, 12.0)
        self._visit('N1', 100, 11.5)   # Valid follow-up fails by deadline.
        self._visit('O1', 250, 12.0)   # No valid follow-up in window.
        self._visit('P1', 10, 12.5)    # Pending, excluded from scores.

        result = get_fms_clinical_score(self.user, as_of=self.today)

        self.assertEqual(result['counts'], {
            'achieved': 3,
            'not_met': 1,
            'overdue': 1,
            'completed': 5,
            # A1 and A3 continue monitoring (>7.0%) plus pending P1.
            'pending': 3,
        })
        self.assertEqual((result['numerator'], result['denominator']), (3, 5))
        self.assertEqual(result['score'], 60.0)
        self.assertEqual(result['outcome_attainment'], 75.0)
        self.assertEqual(result['followup_completion'], 80.0)
        self.assertEqual(result['status'], 'OK')

        module = get_module_scores(
            self.user, as_of=self.today
        )['by_key']['clinical_delivery']
        self.assertEqual(module['score'], 60.0)
        self.assertEqual((module['raw_value'], module['denominator']), (3, 5))
        self.assertEqual(module['breakdown']['outcome_attainment'], 75.0)
        self.assertEqual(module['breakdown']['followup_completion'], 80.0)
        self.assertIn('KKM Indicator-1', module['source'])

        cards, _ = _build_hod_module_scorecards([self.user])
        card = next(c for c in cards if c['key'] == 'clinical_delivery')
        self.assertEqual(card['score'], 60.0)
        self.assertEqual(card['n'], 5)
        self.assertIn('3/5', card['hint'])

        self.client.force_login(self.user)
        response = self.client.get(
            reverse('staff_dashboard') + '?section=Performance'
        )
        radar_module = next(
            item for item in response.context['module_results']
            if item['key'] == 'clinical_delivery'
        )
        self.assertEqual(radar_module['score'], 60.0)
        self.assertEqual(
            response.context['clinical_score'],
            get_module_scores(self.user, as_of=self.today)['by_key'][
                'clinical_delivery'
            ]['score'],
        )

    def test_clinical_score_zero_denominator_is_no_data(self):
        self._visit('PONLY', 10, 12.0)
        result = get_fms_clinical_score(self.user, as_of=self.today)
        self.assertEqual(result['denominator'], 0)
        self.assertIsNone(result['score'])
        self.assertIsNone(result['outcome_attainment'])
        self.assertIsNone(result['followup_completion'])
        self.assertEqual(result['counts']['pending'], 1)
        module = get_module_scores(
            self.user, as_of=self.today
        )['by_key']['clinical_delivery']
        self.assertIsNone(module['score'])
        self.assertEqual(module['display'], 'No Data')

        empty_user = User.objects.create_user(username='fms_no_data')
        UserProfile.objects.create(
            user=empty_user, role='STAFF', department='FMS',
        )
        empty = get_fms_clinical_score(empty_user, as_of=self.today)
        self.assertIsNone(empty['score'])
        self.assertEqual(empty['status'], 'NO_DATA')

    def test_clinical_score_multiple_cycles_not_double_counted(self):
        self._visit('MC', 250, 13.0)
        self._visit('MC', 190, 10.0)   # Cycle 1 achieved.
        self._visit('MC', 130, 8.5)    # Cycle 2 achieved from 10.0.
        result = get_fms_clinical_score(self.user, as_of=self.today)
        self.assertEqual(result['denominator'], 2)
        self.assertEqual(result['numerator'], 2)
        self.assertEqual(result['score'], 100.0)
        self.assertEqual(result['counts']['pending'], 1)
        self.assertEqual(len(result['completed_cycles']), 2)
        self.assertEqual(
            [c['status'] for c in result['completed_cycles']],
            ['ACHIEVED', 'ACHIEVED'],
        )
        self.assertEqual(
            len({(c['patient_ref'], c['cycle_no'])
                 for c in result['completed_cycles']}),
            2,
        )

    def test_clinical_score_cross_year_reporting_boundary(self):
        self._visit('X', 0, 13.0, procedure_date=date(2026, 12, 20))
        self._visit('X', 0, 10.0, procedure_date=date(2027, 1, 20))
        self._visit('Y', 0, 12.0, procedure_date=date(2026, 10, 1))
        self._visit('Y', 0, 10.0, procedure_date=date(2026, 12, 1))
        self._visit('Z', 0, 12.0, procedure_date=date(2026, 8, 1))
        result = get_fms_clinical_score(self.user, as_of=date(2027, 3, 1))
        self.assertEqual(result['reporting_year'], 2027)
        self.assertEqual(result['counts']['achieved'], 1)
        self.assertEqual(result['counts']['overdue'], 1)
        self.assertEqual(result['counts']['not_met'], 0)
        self.assertEqual(result['score'], 50.0)
        self.assertEqual(result['outcome_attainment'], 100.0)
        self.assertEqual(result['followup_completion'], 50.0)
        self.assertEqual(
            {c['patient_ref'] for c in result['completed_cycles']},
            {'X', 'Z'},
        )

    def test_registration_monitoring_and_eligibility_use_first_valid_baseline(self):
        self._visit('MISS-BASE', 20, None)
        self._visit('MISS-BASE', 5, 12.5)
        self._visit('LOW', 20, 11.9)
        self._visit('LOW', 5, 10.0)
        self._visit('NOBASE', 10, None)
        self._visit('MISS-FUTURE', 20, None)
        self._visit('MISS-FUTURE', -5, 12.5)
        self._visit(
            'HTN', 20, 13.0,
            procedure_name='Hypertension', primary_diagnosis='Hypertension',
        )
        self._visit(
            'T1', 20, 13.0,
            procedure_name='Type 1 Diabetes Mellitus (T1DM)',
            primary_diagnosis='Type 1 Diabetes Mellitus',
        )

        regs = get_fms_new_patient_registrations(self.user, self.today)
        by_ref = {item['patient_ref']: item for item in regs['registrations']}
        self.assertEqual(set(by_ref), {'MISS-BASE', 'LOW'})
        self.assertEqual(by_ref['MISS-BASE']['registered_on'],
                         self.today - timedelta(days=5))
        self.assertEqual(by_ref['MISS-BASE']['baseline_hba1c'], 12.5)
        self.assertTrue(by_ref['MISS-BASE']['kpi_eligible'])
        self.assertEqual(by_ref['LOW']['registered_on'],
                         self.today - timedelta(days=20))
        self.assertFalse(by_ref['LOW']['kpi_eligible'])
        awaiting = {
            item['patient_ref'] for item in regs['awaiting_baseline']
        }
        self.assertEqual(awaiting, {'NOBASE', 'MISS-FUTURE'})

        def monitoring(ref):
            visits = list(ProcedureLog.objects.filter(
                patient_ref=ref
            ).order_by('procedure_date', 'id'))
            return get_fms_patient_monitoring(visits, as_of=self.today)

        self.assertTrue(monitoring('MISS-BASE')['eligible'])
        self.assertEqual(
            monitoring('MISS-BASE')['cycles'][0]['baseline_date'],
            self.today - timedelta(days=5),
        )
        self.assertEqual(monitoring('LOW')['monitoring_status'], 'NOT_ELIGIBLE')
        self.assertEqual(monitoring('NOBASE')['monitoring_status'], 'NO_BASELINE')
        self.assertEqual(monitoring('HTN')['monitoring_status'], 'NOT_ELIGIBLE')
        self.assertEqual(monitoring('T1')['monitoring_status'], 'NOT_ELIGIBLE')

        clinical = get_fms_clinical_score(self.user, as_of=self.today)
        self.assertEqual(clinical['denominator'], 0)
        self.assertIsNone(clinical['score'])
        self.assertEqual(clinical['counts']['pending'], 1)

    def test_clinical_score_respects_configurable_threshold(self):
        self._visit('T12', 100, 12.0)
        self._visit('T12', 30, 11.5)   # Fails target, still pending.
        self._visit('T11', 100, 11.9)
        self._visit('T11', 30, 10.5)   # Achieved, below default threshold.

        default = get_fms_clinical_score(self.user, as_of=self.today)
        self.assertEqual(default['eligibility_threshold'], 12.0)
        self.assertEqual(default['eligible_patient_count'], 1)
        self.assertEqual(default['counts']['completed'], 0)
        self.assertIsNone(default['score'])

        with override_settings(HBA1C_KPI_ELIGIBILITY_THRESHOLD=11.0):
            lowered = get_fms_clinical_score(self.user, as_of=self.today)
        self.assertEqual(lowered['eligibility_threshold'], 11.0)
        self.assertEqual(lowered['eligible_patient_count'], 2)
        self.assertEqual(lowered['counts']['achieved'], 1)
        # T12 remains pending; T11 continues monitoring from its achievement.
        self.assertEqual(lowered['counts']['pending'], 2)
        self.assertEqual(lowered['score'], 100.0)

    def test_fms_roadmap_tracker_uses_five_new_patients_per_month(self):
        month_start = self.today.replace(day=1)
        last_year = self.today.replace(year=self.today.year - 1, month=6, day=15)
        self._visit('R1', 0, 12.5, procedure_date=month_start)
        self._visit('R2', 0, 11.9, procedure_date=month_start)
        self._visit('ROLD', 0, 12.0, procedure_date=last_year)
        for _ in range(4):
            self._visit('ROLD', 0, 9.0, procedure_date=month_start)

        self.client.force_login(self.user)
        response = self.client.get(reverse('staff_dashboard') + '?section=Performance')

        self.assertEqual(response.status_code, 200)
        tracker_groups = response.context['update_tracker_groups']
        clinical = next(
            item
            for group in tracker_groups
            for item in group['items']
            if item['module']['key'] == 'clinical_delivery'
        )
        self.assertEqual(clinical['pct'], 20)
        self.assertEqual(
            clinical['detail'],
            f'1/5 new eligible patients this month · 1/{5 * self.today.month} YTD',
        )

    def test_outcome_cusum_mapping_and_exclusions(self):
        self._visit('ACH', 200, 13.0)
        self._visit('ACH', 100, 10.0)   # Achieved (>7.0, continues monitoring).
        self._visit('NOT', 200, 12.0)
        self._visit('NOT', 100, 11.5)   # Not Met at deadline.
        self._visit('OVD', 200, 12.0)   # Overdue, excluded.
        self._visit('PND', 10, 12.5)    # Pending, excluded.
        self._visit('REG', 0, 12.0)     # Registration alone, pending.
        self._visit('LOW', 200, 11.9)   # Below threshold, excluded.
        self._visit('LOW', 100, 9.0)

        result = get_fms_outcome_cusum(self.user, as_of=self.today)

        self.assertEqual(
            [item['patient_ref'] for item in result['observations']],
            ['ACH', 'NOT'],
        )
        self.assertEqual(
            [item['status'] for item in result['observations']],
            ['ACHIEVED', 'NOT_MET'],
        )
        self.assertEqual(
            [item['is_failure'] for item in result['observations']],
            [False, True],
        )
        self.assertTrue(result['observations'][0]['achieved'])
        self.assertEqual(
            (result['numerator'], result['denominator'],
             result['observation_count']),
            (1, 2, 2),
        )
        self.assertEqual(result['success_count'], 1)
        self.assertEqual(result['failure_count'], 1)
        self.assertEqual(result['attainment_rate'], 50.0)
        self.assertEqual(result['overdue_count'], 1)
        # ACH continues monitoring plus PND and REG are pending.
        self.assertEqual(result['pending_count'], 3)
        self.assertEqual(result['excluded_cycle_count'], 1)
        self.assertAlmostEqual(result['cusum_value'], 0.559616, places=5)
        self.assertEqual(result['cusum_state'], 'IN_CONTROL')
        self.assertEqual(result['historical_alert_count'], 0)
        self.assertIsNone(result['last_alert_date'])

    def test_outcome_cusum_multiple_cycles_counted_once_each(self):
        self._visit('MC', 300, 13.0)
        self._visit('MC', 250, 10.5)    # Cycle 1 achieved.
        self._visit('MC', 200, 9.4)     # Cycle 2 achieved.
        self._visit('MC', 100, 9.3)     # Cycle 3 Not Met at deadline.

        result = get_fms_outcome_cusum(self.user, as_of=self.today)

        self.assertEqual(result['observation_count'], 3)
        self.assertEqual(len(result['observations']), 3)
        self.assertEqual(
            [item['status'] for item in result['observations']],
            ['ACHIEVED', 'ACHIEVED', 'NOT_MET'],
        )
        self.assertEqual(
            [item['cycle_no'] for item in result['observations']],
            [1, 2, 3],
        )
        self.assertEqual(
            len({
                (item['patient_ref'], item['cycle_no'])
                for item in result['observations']
            }),
            3,
        )
        self.assertEqual(
            (result['numerator'], result['denominator']), (2, 3),
        )
        self.assertEqual(result['attainment_rate'], 66.7)

    def test_outcome_cusum_chronology_cross_year_and_tie_breaker(self):
        as_of = date(self.today.year, 12, 31)
        old_baseline = date(self.today.year - 1, 1, 10)
        old_followup = date(self.today.year - 1, 2, 15)
        cur_baseline = date(self.today.year, 1, 5)
        cur_followup = date(self.today.year, 2, 20)
        tie_baseline = date(self.today.year, 3, 1)
        tie_followup = date(self.today.year, 4, 1)
        self._visit('OLD', 0, 13.0, procedure_date=old_baseline)
        self._visit('OLD', 0, 10.0, procedure_date=old_followup)
        self._visit('CUR', 0, 13.0, procedure_date=cur_baseline)
        self._visit('CUR', 0, 6.5, procedure_date=cur_followup)
        # Create B before A on identical dates; tie-break must sort by ref.
        self._visit('TIE-B', 0, 12.0, procedure_date=tie_baseline)
        self._visit('TIE-B', 0, 11.5, procedure_date=tie_followup)
        self._visit('TIE-A', 0, 12.0, procedure_date=tie_baseline)
        self._visit('TIE-A', 0, 11.5, procedure_date=tie_followup)

        result = get_fms_outcome_cusum(self.user, as_of=as_of)

        self.assertEqual(
            [item['patient_ref'] for item in result['observations']],
            ['OLD', 'CUR', 'TIE-A', 'TIE-B'],
        )
        self.assertEqual(
            [item['completed_date'] for item in result['observations']],
            [
                old_followup,
                cur_followup,
                tie_baseline + timedelta(days=183),
                tie_baseline + timedelta(days=183),
            ],
        )
        self.assertEqual(result['reporting_period_start'], old_followup)
        self.assertEqual(result['reporting_period_end'], as_of)
        self.assertEqual(
            result['reporting_period_start_display'],
            old_followup.strftime('%d %b %Y'),
        )
        self.assertAlmostEqual(
            result['cusum_value'], 2 * 0.559616, places=5,
        )
        clinical = get_fms_clinical_score(self.user, as_of=as_of)
        self.assertEqual(clinical['reporting_year'], self.today.year)
        self.assertEqual(clinical['counts']['completed'], 3)
        self.assertEqual(
            {item['patient_ref'] for item in clinical['completed_cycles']},
            {'CUR', 'TIE-A', 'TIE-B'},
        )
        self.assertEqual(clinical['score'], 33.3)

    def test_outcome_cusum_eight_failures_below_alert_threshold(self):
        for index in range(8):
            self._not_met_cycle(f'F{index + 1:02d}')

        result = get_fms_outcome_cusum(self.user, as_of=self.today)

        self.assertEqual(result['observation_count'], 8)
        self.assertEqual(result['failure_count'], 8)
        self.assertEqual(result['historical_alert_count'], 0)
        self.assertEqual(result['cusum_state'], 'WATCH')
        self.assertAlmostEqual(
            result['cusum_value'], 8 * 0.5596158, places=5,
        )
        self.assertAlmostEqual(
            result['historical_peak'], 8 * 0.5596158, places=5,
        )
        self.assertLess(result['cusum_value'], 4.5)
        self.assertIsNone(result['last_alert_date'])

    def test_outcome_cusum_nine_failures_trigger_alert(self):
        for index in range(9):
            self._not_met_cycle(f'G{index + 1:02d}')

        result = get_fms_outcome_cusum(self.user, as_of=self.today)

        expected_deadline = self.today - timedelta(days=17)
        self.assertEqual(result['observation_count'], 9)
        self.assertEqual(result['historical_alert_count'], 1)
        self.assertEqual(result['alert_count'], 1)
        self.assertEqual(result['cusum_state'], 'ALERT')
        self.assertAlmostEqual(
            result['cusum_value'], 9 * 0.5596158, places=5,
        )
        self.assertGreaterEqual(result['cusum_value'], 4.5)
        self.assertAlmostEqual(
            result['historical_peak'], 9 * 0.5596158, places=5,
        )
        self.assertEqual(result['last_alert_date'], expected_deadline)
        self.assertEqual(len(result['alerts']), 1)
        self.assertEqual(result['alerts'][0]['sequence'], 9)

    def test_outcome_cusum_historical_alert_survives_reset(self):
        for index in range(9):
            self._not_met_cycle(f'H{index + 1:02d}')
        # Later success after the alert resets the current CUSUM value.
        self._visit('S01', 10, 12.0)
        self._visit('S01', 1, 9.0)

        result = get_fms_outcome_cusum(self.user, as_of=self.today)

        expected_deadline = self.today - timedelta(days=17)
        self.assertEqual(result['observation_count'], 10)
        self.assertEqual(result['cusum_value'], 0.0)
        self.assertEqual(result['cusum_state'], 'IN_CONTROL')
        self.assertEqual(result['historical_alert_count'], 1)
        self.assertGreaterEqual(result['historical_peak'], 4.5)
        self.assertEqual(result['last_alert_date'], expected_deadline)
        self.assertEqual(result['last_alert_date_display'],
                         expected_deadline.strftime('%d %b %Y'))
        self.assertEqual(len(result['alerts']), 1)

    def test_outcome_cusum_hod_page_exposes_period_and_metrics(self):
        self._not_met_cycle('UI1')
        self._visit('UI2', 200, 13.0)
        self._visit('UI2', 100, 10.0)
        hod = User.objects.create_user('outcome_cusum_hod')
        UserProfile.objects.create(
            user=hod, role='HOD', department='FMS', hod_scope='NATIONAL',
        )
        self.client.force_login(hod)
        session = self.client.session
        session['language'] = 'en'
        session.save()

        page = self.client.get(
            '/cts-module/?tab=Skills&officer=kkm_fms_doctor'
        )

        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'Surveillance period')
        self.assertContains(page, 'all years')
        self.assertContains(page, 'Observations')
        self.assertContains(page, 'Historical alerts')
        self.assertContains(page, 'Historical peak')
        self.assertContains(page, 'Last alert date')
        self.assertContains(page, 'Completed 183-day cycles')
        self.assertContains(
            page,
            'does not mean the 80% clinical benchmark has been achieved',
        )
        data = page.context['hba1c_cusum_data']
        self.assertEqual(data['observation_count'], 2)
        self.assertEqual((data['numerator'], data['denominator']), (1, 2))

        session = self.client.session
        session['language'] = 'ms'
        session.save()
        page_bm = self.client.get(
            '/cts-module/?tab=Skills&officer=kkm_fms_doctor'
        )
        self.assertContains(page_bm, 'Tempoh pengawasan')
        self.assertContains(page_bm, 'Alert sejarah')
        self.assertContains(page_bm, 'Puncak sejarah')
        self.assertContains(page_bm, 'semua tahun')


class HODAggregationAndPickerTests(TestCase):
    """HOD aggregation must pool clinical data and ignore NO_DATA values."""

    def _module(self, key, score, denominator=0, raw_value=None, status='OK'):
        return {
            'key': key,
            'score': score,
            'denominator': denominator,
            'raw_value': raw_value,
            'status': status,
            'has_records': status != 'NO_DATA',
        }

    @patch('dashboard.views.get_module_scores')
    def test_clinical_delivery_is_pooled_by_numerator_and_denominator(self, mocked):
        first = User.objects.create_user(username='agg_first')
        second = User.objects.create_user(username='agg_second')

        def fake_scores(user):
            if user.pk == first.pk:
                return {'modules': [
                    self._module('clinical_delivery', 50.0, 2, 1),
                    self._module('documentation', 80.0),
                    self._module('cpd', 90.0),
                    self._module('policies', None, status='NO_DATA'),
                ]}
            return {'modules': [
                self._module('clinical_delivery', 66.7, 3, 2),
                self._module('documentation', None, status='NO_DATA'),
                self._module('cpd', None, status='NO_DATA'),
                self._module('policies', 70.0),
            ]}

        mocked.side_effect = fake_scores
        cards, summaries = _build_hod_module_scorecards([first, second])
        by_key = {card['key']: card for card in cards}

        self.assertEqual(by_key['clinical_delivery']['score'], 60.0)
        self.assertEqual(by_key['clinical_delivery']['n'], 5)
        self.assertTrue(by_key['clinical_delivery']['is_pooled'])
        # NO_DATA is not treated as zero for averaged modules.
        self.assertEqual(by_key['documentation']['score'], 80.0)
        self.assertEqual(by_key['cpd']['score'], 90.0)
        self.assertEqual(by_key['policies']['score'], 70.0)
        self.assertEqual(len(summaries), 2)
        self.assertEqual(summaries[0]['scorable_modules'], 3)

    def test_picker_returns_real_staff_only_and_disambiguates_names(self):
        from .hod_access import _build_hod_staff_picker, authorized_staff
        lead = User.objects.create_user('state_lead')
        UserProfile.objects.create(user=lead, role='HOD', department='FMS',
                                   hod_scope='STATE', assigned_state='Selangor')
        first = User.objects.create_user(
            username='same_one', first_name='Same', last_name='Name'
        )
        second = User.objects.create_user(
            username='same_two', first_name='Same', last_name='Name'
        )
        other_department = User.objects.create_user(
            username='cts_only', first_name='Cts', last_name='Only'
        )
        UserProfile.objects.create(
            user=first, role='STAFF', department='FMS',
            assigned_state='Selangor',
        )
        UserProfile.objects.create(
            user=second, role='STAFF', department='FMS',
            assigned_state='Selangor',
        )
        unassigned = User.objects.create_user('unassigned')
        UserProfile.objects.create(user=unassigned, role='STAFF', department='FMS')
        UserProfile.objects.create(
            user=other_department, role='STAFF', department='CTS',
            assigned_state='Selangor',
        )

        labels, staff_by_label = _build_hod_staff_picker(authorized_staff(lead))
        self.assertNotIn(unassigned, staff_by_label.values())

        self.assertEqual(len(labels), 2)
        self.assertEqual(
            {staff.username for staff in staff_by_label.values()},
            {'same_one', 'same_two'},
        )
        self.assertTrue(any('[same_two]' in label for label in labels))
        self.assertNotIn('cts_only', {
            staff.username for staff in staff_by_label.values()
        })



class HODDashboardDynamicDataTests(TestCase):
    """HOD dashboard and action center must use real staff and live counts."""

    def setUp(self):
        # Keep response.context usable under Django 5.0.3 + Python 3.14.
        copy_patcher = patch('django.test.client.copy', new=lambda value: value)
        copy_patcher.start()
        self.addCleanup(copy_patcher.stop)

        self.today = timezone.localdate()
        self.hod = User.objects.create_user(
            username='hod_live', first_name='Hod', last_name='Live'
        )
        UserProfile.objects.create(
            user=self.hod,
            role='HOD',
            department='FMS',
            hod_scope='NATIONAL',
        )
        self.staff_a = User.objects.create_user(
            username='live_a', first_name='Alpha', last_name='One'
        )
        self.staff_b = User.objects.create_user(
            username='live_b', first_name='Beta', last_name='Two'
        )
        for staff in (self.staff_a, self.staff_b):
            UserProfile.objects.create(
                user=staff, role='STAFF', department='FMS'
            )

        # Staff A: one KKM success.
        self._visit(self.staff_a, 'A1', 90, 12.0)
        self._visit(self.staff_a, 'A1', 30, 9.5)
        # B1 reaches its deadline today. Before day 183 it would be pending.
        self._visit(self.staff_b, 'B1', 183, 12.0)
        self._visit(self.staff_b, 'B1', 30, 11.5)
        self._visit(self.staff_b, 'B2', 90, 12.0)
        self._visit(self.staff_b, 'B2', 30, 10.0)

        self.client.force_login(self.hod)

    def _visit(self, officer, patient_ref, days_ago, hba1c):
        return ProcedureLog.objects.create(
            officer=officer,
            patient_ref=patient_ref,
            clinical_domain='FMS',
            procedure_name='Type 2 Diabetes Mellitus (T2DM)',
            primary_diagnosis='Type 2 Diabetes Mellitus',
            procedure_date=self.today - timedelta(days=days_ago),
            hba1c_percent=hba1c,
            is_verified=False,
        )


    def test_knowledge_tab_renders_weighted_cpd_metrics_and_legacy_notice(self):
        for staff in (self.staff_a, self.staff_b):
            CPDClaim.objects.create(
                officer=staff,
                topic='Internal Medicine CME',
                kkm_domain='NCD',
                points=30,
                event_date=self.today,
                status='APPROVED',
            )
            CPDClaim.objects.create(
                officer=staff,
                topic='Geriatric CME',
                kkm_domain='GERIATRIC_PALLIATIVE',
                points=20,
                event_date=self.today,
                status='APPROVED',
            )
            CPDClaim.objects.create(
                officer=staff,
                topic='Legacy CME',
                points=50,
                event_date=self.today,
                status='APPROVED',
            )

        session = self.client.session
        session['language'] = 'ms'
        session.save()

        response = self.client.get(
            reverse('cts_module') + '?tab=Knowledge'
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['cpd_metrics']['approved_pts'], 50)
        self.assertEqual(response.context['cpd_metrics']['covered_count'], 2)
        self.assertEqual(response.context['cpd_metrics']['core_total'], 6)
        self.assertEqual(response.context['cpd_metrics']['coverage_pct'], 31.2)
        self.assertEqual(response.context['cpd_metrics']['legacy_count'], 1)
        self.assertEqual(response.context['cpd_score'], 72.5)
        self.assertContains(response, 'Liputan Domain:')
        self.assertContains(response, '60% Mata + 40% Coverage')
        self.assertContains(response, 'Legacy — Not Counted')

    def test_dashboard_uses_real_roster_pooled_scores_and_live_counts(self):
        response = self.client.get(reverse('hod_dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['total_staff'], 2)
        self.assertEqual(len(response.context['senarai_doktor']), 2)
        self.assertIsNotNone(response.context['selected_hod_staff'])
        self.assertEqual(response.context['pending_validation_count'], 6)
        self.assertEqual(response.context['action_urgent_count'], 0)

        clinical = next(
            card for card in response.context['hod_module_scorecards']
            if card['key'] == 'clinical_delivery'
        )
        self.assertEqual(clinical['score'], 66.7)
        self.assertEqual(clinical['n'], 3)
        self.assertTrue(clinical['is_pooled'])

        self.assertNotContains(response, '24 MOs Eligible')
        self.assertNotContains(response, '8 Pending')
        self.assertNotContains(response, 'Dr. dr_abu')
        self.assertContains(response, 'Alpha One')
        self.assertContains(response, '6 Pending')
        self.assertEqual(response.context['hod_facility_label'], 'All Facilities')
        self.assertNotContains(response, 'HOD | All Facilities')
        self.assertNotContains(response, 'HPU Putrajaya')

    def test_action_center_red_flags_use_live_pending_counts(self):
        response = self.client.get(reverse('action_center_insight'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['pending_validation_count'], 6)
        pending_flags = [
            flag for flag in response.context['red_flags']
            if flag['type'] == 'Pending Approval Log'
        ]
        self.assertEqual(len(pending_flags), 1)
        self.assertIn('6 item(s)', pending_flags[0]['detail'])
        self.assertNotContains(response, '24 Staffs')

    def test_hod_feedback_uses_selected_real_staff_username(self):
        response = self.client.get(reverse('cts_module'))

        self.assertEqual(response.status_code, 200)
        selected_username = response.context['pilihan_doktor_username']
        self.assertIn(
            selected_username,
            {self.staff_a.username, self.staff_b.username},
        )
        self.assertContains(
            response,
            f'name="target_username" value="{selected_username}"',
        )

        response = self.client.post(
            reverse('cts_module'),
            {
                'form_type': 'send_hod_feedback',
                'target_username': selected_username,
                'message_text': 'Semak susulan HbA1c pesakit.',
                'module_ref': 'Clinical Delivery (CUSUM)',
                'severity': 'INFO',
            },
        )

        self.assertEqual(response.status_code, 302)
        feedback = HODFeedback.objects.get()
        self.assertEqual(feedback.sender_hod, self.hod)
        self.assertEqual(feedback.receiver_staff.username, selected_username)

    def test_dashboard_calendar_only_includes_staff_in_hod_scope(self):
        outsider = User.objects.create_user(
            username='cts_outsider', first_name='Outside', last_name='Scope'
        )
        UserProfile.objects.create(
            user=outsider, role='STAFF', department='CTS'
        )
        CPDClaim.objects.create(
            officer=self.staff_a,
            topic='IN-SCOPE CPD',
            kkm_domain='NCD',
            points=10,
            event_date=self.today,
            status='PENDING',
        )
        CPDClaim.objects.create(
            officer=outsider,
            topic='OUT-OF-SCOPE CPD',
            kkm_domain='NCD',
            points=10,
            event_date=self.today,
            status='PENDING',
        )
        DocumentationLog.objects.create(
            officer=outsider,
            patient_id='OUT-OF-SCOPE DOC',
            is_ontime=False,
        )

        response = self.client.get(reverse('hod_dashboard'))

        self.assertEqual(response.status_code, 200)
        calendar_events = response.context['calendar_events_json']
        self.assertIn('IN-SCOPE CPD', calendar_events)
        self.assertNotIn('OUT-OF-SCOPE CPD', calendar_events)
        self.assertNotIn('OUT-OF-SCOPE DOC', calendar_events)

    def test_hod_profile_section_uses_signed_in_identity_and_scope(self):
        response = self.client.get(
            reverse('hod_dashboard'), {'section': 'Profile'}
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Dr. Hod Live')
        self.assertContains(response, 'All Facilities')
        self.assertNotContains(response, 'Dr. Azlan Shah')
        self.assertNotContains(response, 'HPU Putrajaya')

    def test_action_center_header_exposes_real_cusum_alert(self):
        CusumSnapshot.objects.create(
            officer=self.staff_a,
            module='documentation',
            state='ALERT',
            cusum_value=5.2,
            alert_count=2,
            last_alert_at=timezone.now(),
        )

        response = self.client.get(reverse('action_center_insight'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['action_urgent_count'], 1)
        self.assertEqual(
            response.context['cusum_top_alerts'][0]['officer_name'],
            'Dr. Alpha One',
        )
        self.assertContains(response, 'CUSUM Alert')

    def test_overall_analytics_uses_real_roster_and_live_feedback(self):
        HODFeedback.objects.create(
            sender_hod=self.hod,
            receiver_staff=self.staff_a,
            module_reference='Clinical Delivery (CUSUM)',
            severity='KUDOS',
            message_text='Susulan HbA1c yang baik.',
        )

        response = self.client.get(reverse('overall_analytics'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['total_staff'], 2)
        self.assertEqual(response.context['evaluations_completed'], 2)
        self.assertEqual(response.context['tier_distribution']['no_data_count'], 0)
        self.assertEqual(response.context['tier_distribution']['tier_1_count'], 1)
        self.assertEqual(response.context['tier_distribution']['tier_3_count'], 1)
        self.assertEqual(
            [row['username'] for row in response.context['senarai_doktor_lengkap']],
            ['live_a', 'live_b'],
        )
        self.assertEqual(
            len(response.context['recent_evaluations']),
            1,
        )
        self.assertEqual(
            response.context['recent_evaluations'][0]['receiver_name'],
            'Dr. Alpha One',
        )
        roster_response = self.client.get(
            reverse('overall_analytics'), {'type': 'staff'}
        )
        self.assertContains(roster_response, 'Dr. Alpha One')
        self.assertNotContains(roster_response, 'Dr. Siti Nurhaliza')
        evaluation_response = self.client.get(
            reverse('overall_analytics'), {'type': 'evaluations'}
        )
        self.assertContains(evaluation_response, 'Kudos')
        self.assertNotContains(evaluation_response, 'Load More Audit Logs')

    def test_overall_analytics_without_staff_is_explicitly_empty(self):
        empty_hod = User.objects.create_user(
            username='hod_empty', first_name='Empty', last_name='Scope'
        )
        UserProfile.objects.create(
            user=empty_hod,
            role='HOD',
            department='CTS',
            hod_scope='NATIONAL',
        )
        self.client.force_login(empty_hod)

        response = self.client.get(
            reverse('overall_analytics'), {'type': 'staff'}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['total_staff'], 0)
        self.assertIsNone(response.context['avg_performance'])
        self.assertEqual(response.context['evaluations_completed'], 0)
        self.assertEqual(response.context['tier_distribution']['tier_1_rate'], 0)
        self.assertEqual(response.context['recent_evaluations'], [])
        self.assertContains(response, 'No Staffs found for this filter.')
        self.assertNotContains(response, 'Dr. Alpha One')
        self.assertNotContains(response, 'Dr. dr_abu')



    def test_unscored_staff_surfaces_as_no_data(self):
        no_data_staff = User.objects.create_user(
            username='live_c', first_name='Gamma', last_name='Three'
        )
        UserProfile.objects.create(
            user=no_data_staff,
            role='STAFF',
            department='FMS',
            assigned_state='Selangor',
            assigned_facility='Klinik Kesihatan Shah Alam',
        )
        response = self.client.get(
            reverse('overall_analytics'), {'type': 'staff'}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['total_staff'], 3)
        self.assertEqual(response.context['tier_distribution']['no_data_count'], 1)
        self.assertContains(response, 'No Data')
        self.assertContains(response, 'Dr. Gamma Three')
        directory_response = self.client.get(reverse('officers_directory_insight'))
        self.assertContains(directory_response, 'Dr. Gamma Three')
        self.assertContains(directory_response, 'No Data')

    def test_officers_directory_uses_real_roster_only(self):
        response = self.client.get(reverse('officers_directory_insight'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [row['username'] for row in response.context['senarai_doktor_lengkap']],
            ['live_a', 'live_b'],
        )
        self.assertContains(response, 'Alpha One')
        self.assertContains(response, 'Beta Two')
        self.assertNotContains(response, 'Dr. dr_abu')
        self.assertNotContains(response, 'Klinik Kesihatan Medong')

    def test_innovation_milestone_profile_and_hod_verification(self):
        from .services import get_innovation_milestone_profile

        empty_prof = get_innovation_milestone_profile(self.staff_a)
        self.assertFalse(empty_prof['has_data'])
        self.assertEqual(empty_prof['status'], 'NO_DATA')

        p_verified = InnovationProject.objects.create(
            officer=self.staff_a,
            project_title='Klinik Diabetes Dashboard',
            innovation_type='Technology Adoption',
            final_points=10.0,
            score=10.0,
            is_verified=True,
        )
        p_pending = InnovationProject.objects.create(
            officer=self.staff_a,
            project_title='Audit HbA1c Kohort',
            innovation_type='Research',
            final_points=10.0,
            score=10.0,
            is_verified=False,
        )

        prof = get_innovation_milestone_profile(self.staff_a)
        self.assertTrue(prof['has_data'])
        self.assertEqual(prof['verified_points'], 10.0)
        self.assertEqual(prof['pending_points'], 10.0)
        self.assertEqual(prof['verified_pct'], 50)
        self.assertEqual(prof['pending_pct'], 50)
        self.assertEqual(prof['status'], 'PENDING_VERIFICATION')

        # HOD mengesahkan projek kedua melalui operational_view
        resp = self.client.post(
            reverse('operational_module') + '?tab=Innovation',
            {
                'form_type': 'verify_innovation_project',
                'project_id': p_pending.id,
            },
        )
        self.assertEqual(resp.status_code, 302)
        p_pending.refresh_from_db()
        self.assertTrue(p_pending.is_verified)

        updated_prof = get_innovation_milestone_profile(self.staff_a)
        self.assertEqual(updated_prof['verified_points'], 20.0)
        self.assertEqual(updated_prof['verified_pct'], 100)
        self.assertEqual(updated_prof['status'], 'TARGET_MET')

    def test_fms_kudos_categories_qr_scan_and_30_point_ceiling(self):
        from .services import get_teamwork_recognition_profile

        self.client.force_login(self.staff_b)

        # 1. Imbas QR Kudos milik staff_a mempra-pilih penerima pada borang
        qr_resp = self.client.get(
            reverse('staff_dashboard')
            + f'?section=Interpersonal&tab=teamwork&kudos_to={self.staff_a.username}'
        )
        self.assertEqual(qr_resp.status_code, 200)
        self.assertEqual(qr_resp.context['kudos_qr_target_id'], self.staff_a.id)
        self.assertContains(qr_resp, 'QR Scan Verified')
        self.assertNotContains(qr_resp, 'api.qrserver.com')
        self.assertContains(qr_resp, 'src="data:image/svg+xml;base64,', count=2)

        # 2. Hantar Kudos aktiviti rasmi FMS (+5 pts) melalui QR
        post_qr = self.client.post(
            reverse('staff_dashboard') + '?section=Interpersonal',
            {
                'form_type': 'int_team',
                'via_qr': '1',
                'peer_id': self.staff_a.id,
                'kudos_category': 'Consultation based on subspecialty/AOI',
                'kudos_note': 'Konsultasi subkepakaran kes T2DM',
            },
        )
        self.assertEqual(post_qr.status_code, 302)
        self.assertEqual(
            PeerKudos.objects.filter(receiver=self.staff_a).first().points,
            5,
        )

        # 3. Imbasan QR kedua dalam tempoh 24 jam disekat (anti-gaming cooldown)
        self.client.post(
            reverse('staff_dashboard') + '?section=Interpersonal',
            {
                'form_type': 'int_team',
                'via_qr': '1',
                'peer_id': self.staff_a.id,
                'kudos_category': 'Accepting referrals from other FMS',
                'kudos_note': 'Cuba imbas kali kedua dalam 24 jam',
            },
        )
        self.assertEqual(PeerKudos.objects.filter(receiver=self.staff_a).count(), 1)

        # 4. Uji had siling maksimum (Ceiling = 30 mata)
        for _ in range(7):
            self.client.post(
                reverse('staff_dashboard') + '?section=Interpersonal',
                {
                    'form_type': 'int_team',
                    'via_qr': '0',
                    'peer_id': self.staff_a.id,
                    'kudos_category': 'Covering inter / intrafacility FMS',
                    'kudos_note': 'Liputan klinik FMS',
                },
            )

        prof = get_teamwork_recognition_profile(self.staff_a, as_of=self.today)
        self.assertEqual(prof['received_points'], 30)
        self.assertEqual(prof['attainment_pct'], 100)
        self.assertEqual(prof['status'], 'TARGET_MET')

    def test_mentorship_trajectory_and_hod_verification(self):
        from .services import get_mentorship_trajectory_profile

        empty_m = get_mentorship_trajectory_profile(self.staff_a, as_of=self.today)
        self.assertFalse(empty_m['has_data'])
        self.assertEqual(empty_m['status'], 'NO_DATA')

        # Staff menghantar sesi baharu (Post-grad students & SWE) -> berstatus pending HOD
        self.client.force_login(self.staff_a)
        self.client.post(
            reverse('staff_dashboard') + '?section=Interpersonal',
            {
                'form_type': 'int_mentor',
                'mentor_role': 'mentor',
                'mentee_name': 'Dr. Farhan (Post-grad)',
                'mentor_date': self.today.isoformat(),
                'mentor_duration': '2 Hours',
                'mentor_domain': 'Post-grad students',
                'mentor_notes': 'Bimbingan kes T2DM & persediaan peperiksaan.',
            },
        )
        sess = MentorshipSession.objects.get(mentor=self.staff_a)
        self.assertFalse(sess.is_verified)

        pending_prof = get_mentorship_trajectory_profile(self.staff_a, as_of=self.today)
        self.assertEqual(pending_prof['pending_hours'], 2.0)
        self.assertEqual(pending_prof['verified_hours'], 0.0)
        self.assertEqual(pending_prof['individual_trainees_count'], 1)
        self.assertEqual(pending_prof['status'], 'PENDING_VERIFICATION')

        # HOD mengesahkan sesi tersebut di interpersonal_view
        self.client.force_login(self.hod)
        resp_verify = self.client.post(
            reverse('interpersonal_module') + '?tab=Mentorship',
            {
                'form_type': 'verify_mentorship_session',
                'session_id': sess.id,
            },
        )
        self.assertEqual(resp_verify.status_code, 302)
        sess.refresh_from_db()
        self.assertTrue(sess.is_verified)

        verified_prof = get_mentorship_trajectory_profile(self.staff_a, as_of=self.today)
        self.assertEqual(verified_prof['verified_hours'], 2.0)
        self.assertEqual(verified_prof['verified_pct'], 20)
        self.assertEqual(verified_prof['status'], 'IN_PROGRESS')

    def test_strict_pri_data_honesty_and_unified_pending_counts(self):
        empty_user = User.objects.create_user(username='empty_honest_staff')
        UserProfile.objects.create(user=empty_user, role='STAFF', department='FMS')

        honest_pri = calculate_pri_score(empty_user, strict_data_honesty=True)
        self.assertFalse(honest_pri['has_scorable_modules'])
        self.assertEqual(honest_pri['pri_score'], 0)
        self.assertEqual(honest_pri['promotion_tier'], 'No Data')

        # Tambah 1 projek inovasi & 1 sesi mentorship belum disahkan
        InnovationProject.objects.create(
            officer=self.staff_a,
            project_title='Pending Innovation Audit',
            innovation_type='Research',
            final_points=10.0,
            is_verified=False,
        )
        MentorshipSession.objects.create(
            mentor=self.staff_a,
            participant_role='mentor',
            mentee_name='Dr. Junior Test',
            topic='SWE',
            session_date=self.today,
            duration_hours=2.0,
            is_verified=False,
        )

        # setUp sudah ada 6 ProcedureLog belum sah -> jumlah mesti 6 + 1 + 1 = 8
        resp_hod = self.client.get(reverse('hod_dashboard'))
        self.assertEqual(resp_hod.status_code, 200)
        self.assertEqual(resp_hod.context['pending_validation_count'], 8)

    def test_insight_pages_and_all_modules_seeder(self):
        # 1. Semak halaman KPI Deep-Dive & Competency Matrix bebas nama palsu
        resp_kpi = self.client.get(reverse('kpi_analytics_insight'))
        self.assertEqual(resp_kpi.status_code, 200)
        self.assertNotContains(resp_kpi, '87.3%')

        resp_comp = self.client.get(reverse('competency_matrix_insight'))
        self.assertEqual(resp_comp.status_code, 200)
        self.assertNotIn('Dr. Ramesh Lee', resp_comp.context['heatmap_html'])
        self.assertIn('Dr. Alpha One', resp_comp.context['heatmap_html'])
        self.assertIn('No Data', resp_comp.context['heatmap_html'])

        # 2. Semak seeder simulasi 10 modul lengkap
        call_command(
            'seed_simulation_data',
            '--force',
            '--all-modules',
            '--username', 'sim_full_10_doc',
            '--days', '14',
            stdout=StringIO(),
        )
        sim_doc = User.objects.get(username='sim_full_10_doc')
        full_scores = get_module_scores(sim_doc, as_of=self.today)
        self.assertEqual(full_scores['recorded_count'], 10)
        self.assertGreaterEqual(full_scores['scorable_count'], 9)
        for mod_key in (
            'productivity',
            'innovation',
            'mypsq',
            'emotional_intelligence',
            'teamwork',
            'mentorship',
        ):
            self.assertIsNotNone(full_scores['by_key'][mod_key]['score'])

    def test_staff_topbar_calendar_inbox_and_notifications_are_live(self):
        # 1. Keadaan kosong: tiada mesej atau amaran palsu
        self.client.force_login(self.staff_a)
        resp_empty = self.client.get(reverse('staff_dashboard'))
        self.assertEqual(resp_empty.status_code, 200)
        self.assertNotContains(resp_empty, 'Dr. Siti Nurhaliza')
        self.assertNotContains(resp_empty, 'Dr. Ahmad Kamil')
        self.assertNotContains(resp_empty, 'Main Hospital Lab')
        self.assertEqual(resp_empty.context['inbox_unread_count'], 0)
        self.assertEqual(resp_empty.context['notification_alert_count'], 0)

        # 2. Cipta interaksi sebenar: mesej HOD, Peer Kudos & kes dokumentasi SLA 4-jam
        HODFeedback.objects.create(
            sender_hod=self.hod,
            receiver_staff=self.staff_a,
            module_reference='Teamwork & Kudos',
            message_text='Tahniah atas kerjasama konsultasi FMS minggu ini.',
        )
        PeerKudos.objects.create(
            sender=self.staff_b,
            receiver=self.staff_a,
            category='Consultation based on subspecialty/AOI',
            points=5,
            message='Terima kasih bantu rujukan kes T2DM.',
        )
        DocumentationLog.objects.create(
            officer=self.staff_a,
            patient_id='RN-SLA-8899',
            encounter_at=timezone.now() - timedelta(hours=1),
            is_completed=False,
        )

        resp_live = self.client.get(reverse('staff_dashboard'))
        self.assertEqual(resp_live.status_code, 200)
        self.assertEqual(resp_live.context['inbox_unread_count'], 2)
        self.assertEqual(resp_live.context['notification_alert_count'], 1)
        self.assertGreaterEqual(resp_live.context['calendar_events_count'], 2)
        self.assertContains(resp_live, f'data-today="{timezone.localdate().isoformat()}"')
        self.assertContains(resp_live, 'id="staff-events"')
        self.assertContains(resp_live, 'Tahniah atas kerjasama konsultasi FMS minggu ini.')
        self.assertContains(resp_live, 'Terima kasih bantu rujukan kes T2DM.')
        self.assertContains(resp_live, 'RN-SLA-8899')

    def test_mypsq_rolling_three_month_profile_and_hod_surveillance(self):
        from .services import get_mypsq_rolling_profile

        # 1. Keadaan tanpa data mesti NO_DATA (tiada komen palsu Dr. Ramesh)
        empty_mypsq = get_mypsq_rolling_profile(self.staff_a, as_of=self.today)
        self.assertFalse(empty_mypsq['has_data'])
        self.assertEqual(empty_mypsq['status'], 'NO_DATA')

        resp_empty = self.client.get(reverse('interpersonal_module') + '?tab=Patient')
        self.assertEqual(resp_empty.status_code, 200)
        self.assertNotContains(resp_empty, 'Dr. Ramesh was exceptionally clear')
        self.assertContains(resp_empty, 'Tiada maklum balas MyPSQ direkodkan')

        # 2. Maklum balas lama (> 90 hari) tidak termasuk dalam purata rolling 3 bulan
        old_fb = MyPSQFeedback.objects.create(
            doctor=self.staff_a,
            q1_general=2, q2_technical=2, q3_interpersonal=2,
            q4_communication=2, q5_financial=2, q6_time=2, q7_accessibility=2,
        )
        MyPSQFeedback.objects.filter(pk=old_fb.pk).update(
            created_at=timezone.now() - timedelta(days=120)
        )

        # 3. Maklum balas dalam 90 hari terakhir (purata 4.6 / 5.0 = 92%)
        MyPSQFeedback.objects.create(
            doctor=self.staff_a,
            q1_general=5, q2_technical=5, q3_interpersonal=5,
            q4_communication=5, q5_financial=4, q6_time=4, q7_accessibility=4,
            patient_comments='Penjelasan doktor sangat jelas dan mesra.',
        )

        prof = get_mypsq_rolling_profile(self.staff_a, as_of=self.today)
        self.assertTrue(prof['has_data'])
        self.assertEqual(prof['response_count'], 1)
        self.assertEqual(prof['all_time_count'], 2)
        self.assertAlmostEqual(prof['avg_score'], 4.6, places=1)
        self.assertEqual(prof['status'], 'OPTIMAL')
        self.assertIn('Penjelasan doktor sangat jelas', self.client.get(
            reverse('interpersonal_module') + '?tab=Patient'
        ).content.decode('utf-8'))

    def test_ei_wellness_profile_and_hod_privacy_surveillance(self):
        from .services import get_ei_wellness_profile

        empty_ei = get_ei_wellness_profile(self.staff_a, as_of=self.today)
        self.assertFalse(empty_ei['has_data'])
        self.assertEqual(empty_ei['status'], 'NO_DATA')

        secret_diary_note = 'SULIT_PERIBADI_REFLEKSI_DOKTOR_9988'
        EmotionalReflection.objects.create(
            officer=self.staff_a,
            record_date=self.today - timedelta(days=7),
            self_awareness_score=55,
            self_regulation_score=50,
            empathy_score=60,
            deescalation_score=55,
            reflection_notes=secret_diary_note,
        )
        EmotionalReflection.objects.create(
            officer=self.staff_a,
            record_date=self.today,
            self_awareness_score=50,
            self_regulation_score=52,
            empathy_score=58,
            deescalation_score=50,
            reflection_notes=secret_diary_note,
        )

        prof = get_ei_wellness_profile(self.staff_a, as_of=self.today)
        self.assertTrue(prof['has_data'])
        self.assertEqual(prof['status'], 'ALERT')
        self.assertLess(prof['ewma_latest'], 60.0)

        # Pastikan paparan HOD tidak mendedahkan nota refleksi peribadi staf
        resp_hod = self.client.get(reverse('interpersonal_module') + '?tab=EI')
        self.assertEqual(resp_hod.status_code, 200)
        self.assertNotContains(resp_hod, secret_diary_note)
        self.assertContains(resp_hod, 'Privacy-Protected Surveillance')

    def test_teamwork_rolling_recognition_and_hod_leaderboard(self):
        from .services import get_teamwork_recognition_profile

        empty_tw = get_teamwork_recognition_profile(self.staff_a, as_of=self.today)
        self.assertFalse(empty_tw['has_data'])
        self.assertEqual(empty_tw['status'], 'NO_DATA')

        # Rekod Kudos lama (> 365 hari) dikecualikan daripada tetingkap 12 bulan
        old_kudos = PeerKudos.objects.create(
            sender=self.staff_b,
            receiver=self.staff_a,
            category='Shift Cover & Ward Relief',
            points=10,
        )
        PeerKudos.objects.filter(pk=old_kudos.pk).update(
            sent_at=timezone.now() - timedelta(days=400)
        )

        # Rekod Kudos dalam 365 hari terakhir (30 mata penuh = 100%)
        for _ in range(3):
            PeerKudos.objects.create(
                sender=self.staff_b,
                receiver=self.staff_a,
                category='Emergency & On-Call Assistance',
                points=10,
                message='Terima kasih bantu kes kecemasan.',
            )

        prof = get_teamwork_recognition_profile(self.staff_a, as_of=self.today)
        self.assertTrue(prof['has_data'])
        self.assertEqual(prof['received_points'], 30)
        self.assertEqual(prof['attainment_pct'], 100)
        self.assertEqual(prof['status'], 'TARGET_MET')

        resp_hod = self.client.get(reverse('interpersonal_module') + '?tab=Teamwork')
        self.assertEqual(resp_hod.status_code, 200)
        self.assertContains(resp_hod, 'Department Kudos Leaderboard')
        self.assertEqual(resp_hod.context['kudos_leaderboard'][0]['username'], 'live_a')


class LanguagePreferenceTests(TestCase):
    """English and Bahasa Melayu must share one session-backed setting."""

    def setUp(self):
        self.staff = User.objects.create_user(
            username='lang_staff', first_name='Language', last_name='Staff'
        )
        UserProfile.objects.create(
            user=self.staff, role='STAFF', department='FMS'
        )
        self.hod = User.objects.create_user(
            username='lang_hod', first_name='Language', last_name='Hod'
        )
        UserProfile.objects.create(
            user=self.hod,
            role='HOD',
            department='FMS',
            hod_scope='NATIONAL',
        )
        self.hpu = User.objects.create_user(username='lang_hpu')
        UserProfile.objects.create(
            user=self.hpu, role='HPU_ADMIN', department='HQ'
        )
        self.auditor = User.objects.create_user(username='lang_auditor')
        UserProfile.objects.create(
            user=self.auditor, role='AUDITOR', department='HQ'
        )

    def _login_hpu(self):
        self.client.force_login(self.hpu)
        session = self.client.session
        session['role'] = 'admin_hpu'
        session.save()

    def test_hod_system_settings_normalises_legacy_label_to_malay(self):
        self.client.force_login(self.hod)

        response = self.client.post(
            reverse('hod_dashboard'),
            {
                'form_type': 'system_settings',
                'language': 'Bahasa Melayu',
                'timezone': 'Asia/Kuala_Lumpur (MYT +08:00)',
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.session['language'], 'ms')

        page = self.client.get(reverse('hod_dashboard'), {'section': 'Settings'})
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context['current_lang'], 'ms')
        self.assertTrue(page.context['is_bm'])
        self.assertEqual(page.headers['Content-Language'], 'ms')
        self.assertContains(page, 'Tetapan Sistem')
        self.assertContains(page, 'Simpan Keutamaan')
        self.assertContains(page, '<option value="ms" selected>')
        self.assertNotContains(page, 'English (UK)')

    def test_staff_system_settings_normalises_english_label_and_persists(self):
        self.client.force_login(self.staff)

        response = self.client.post(
            reverse('staff_dashboard'),
            {
                'form_type': 'system_settings',
                'language': 'English (UK)',
                'timezone': 'Asia/Kuala_Lumpur (MYT +08:00)',
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.session['language'], 'en')

        page = self.client.get(reverse('staff_dashboard'), {'section': 'Settings'})
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context['current_lang'], 'en')
        self.assertFalse(page.context['is_bm'])
        self.assertContains(page, 'System Settings')
        self.assertContains(page, 'Save Preferences')
        self.assertContains(page, '<option value="en" selected>')
        self.assertNotContains(page, 'Tetapan Sistem')
        self.assertNotContains(page, 'Simpan Keutamaan')

    def test_hpu_system_settings_switches_the_whole_portal_to_malay(self):
        self._login_hpu()

        response = self.client.post(
            reverse('hpu_dashboard'),
            {
                'form_type': 'system_settings',
                'language': 'Bahasa Melayu',
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.session['language'], 'ms')

        page = self.client.get(reverse('hpu_dashboard'))
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context['current_lang'], 'ms')
        self.assertContains(page, 'Tetapan Sistem')
        self.assertContains(page, 'Pengurusan Pengguna')
        self.assertContains(page, '<option value="ms" selected>')
        self.assertNotContains(page, 'English (UK)')

    def test_auditor_portal_uses_same_language_setting(self):
        self.client.force_login(self.auditor)

        page = self.client.get(reverse('audit_dashboard'))
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context['current_lang'], 'en')
        self.assertContains(page, 'Quality Auditor Portal')

        response = self.client.post(
            reverse('audit_dashboard'),
            {
                'form_type': 'system_settings',
                'language': 'Bahasa Melayu',
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.session['language'], 'ms')

        page = self.client.get(reverse('audit_dashboard'))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'Portal Audit Kualiti')
        self.assertContains(page, 'Tetapan Sistem')
        self.assertContains(page, '<option value="ms" selected>')
        self.assertNotContains(page, 'English (UK)')

    def test_public_language_switch_updates_landing_page_and_session(self):
        response = self.client.post(
            reverse('set_language'),
            {'language': 'ms', 'next': reverse('home')},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.session['language'], 'ms')

        page = self.client.get(reverse('home'))
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context['current_lang'], 'ms')
        self.assertContains(page, 'lang="ms"')
        self.assertContains(page, 'data-lang="ms"')
        self.assertContains(page, 'Terokai MyPrestasi')

    def test_language_preference_survives_logout(self):
        self.client.force_login(self.staff)
        session = self.client.session
        session['language'] = 'ms'
        session.save()

        response = self.client.get(reverse('logout'))

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.session['language'], 'ms')

    def test_login_defaults_to_english_and_exposes_only_two_languages(self):
        page = self.client.get(reverse('login'))

        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context['current_lang'], 'en')
        self.assertEqual(
            list(page.context['language_options']),
            [('en', 'English'), ('ms', 'Bahasa Melayu')],
        )
        self.assertContains(page, 'Sign in to MyPrestasi')
        self.assertContains(page, 'value="en"')
        self.assertContains(page, 'value="ms"')
        self.assertNotContains(page, 'English (UK)')


class TranslationCatalogueMarkerTests(SimpleTestCase):
    """Dynamic catalogue entries must survive the browser substitution pass."""

    MARKER = '{#}'

    def test_dynamic_entries_keep_number_markers_consistent(self):
        from .i18n_catalog import LEGACY_MS_TO_EN, UI_TRANSLATIONS

        pairs = dict(UI_TRANSLATIONS)
        pairs.update(LEGACY_MS_TO_EN)
        dynamic = {
            source: target
            for source, target in pairs.items()
            if self.MARKER in source or self.MARKER in target
        }

        self.assertTrue(dynamic)
        for source, target in dynamic.items():
            with self.subTest(source=source):
                self.assertIn(self.MARKER, source)
                self.assertIn(self.MARKER, target)
                self.assertEqual(source.count(self.MARKER), target.count(self.MARKER))
                # A literal digit can never match a marker normalised sentence.
                self.assertNotRegex(source, r'\d')
                self.assertNotRegex(target, r'\d')

    def test_browser_runtime_normalises_numbers_before_lookup(self):
        import pathlib

        runtime = (
            pathlib.Path(__file__).resolve().parent.parent
            / 'static'
            / 'js'
            / 'i18n.js'
        ).read_text(encoding='utf-8')

        self.assertIn("var NUMBER_MARKER = '{#}';", runtime)
        self.assertIn('translateNumbered', runtime)


class DynamicSentenceTranslationTests(TestCase):
    """Sentences with live counts or years still reach the catalogue."""

    MARKER = '{#}'
    NUMBER_PATTERN = re.compile(r'\d+(?:[.,]\d+)*')

    def setUp(self):
        self.staff = User.objects.create_user(
            username='dyn_staff', first_name='Dynamic', last_name='Staff'
        )
        UserProfile.objects.create(
            user=self.staff, role='STAFF', department='FMS'
        )

    def _normalise(self, text):
        return self.NUMBER_PATTERN.sub(self.MARKER, text)

    def _assert_translatable(self, text):
        from .i18n import translation_catalog

        catalog = translation_catalog('en')
        self.assertTrue(
            text in catalog or self._normalise(text) in catalog,
            msg=f'No English counterpart in the catalogue: {text}',
        )

    def test_mentorship_empty_state_message_is_translatable(self):
        from .services import get_mentorship_trajectory_profile

        profile = get_mentorship_trajectory_profile(self.staff)

        self.assertEqual(profile['status'], 'NO_DATA')
        self._assert_translatable(profile['coaching_msg'])

    def test_innovation_empty_state_message_is_translatable(self):
        from .services import get_innovation_milestone_profile

        profile = get_innovation_milestone_profile(self.staff)

        self.assertFalse(profile['has_data'])
        self._assert_translatable(profile['coaching_msg'])

    def test_hod_scorecard_badges_and_hints_are_translatable(self):
        cards, _summaries = _build_hod_module_scorecards([self.staff])

        self.assertTrue(cards)
        for card in cards:
            with self.subTest(key=card['key']):
                self._assert_translatable(card['badge_label'])
                self._assert_translatable(card['hint'])
