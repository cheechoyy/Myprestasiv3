"""Regression tests for additive synthetic data and the existing role redirects."""
from django.contrib.auth.models import User
from django.core.management.base import CommandError
from django.test import TestCase
from django.urls import reverse

from .fms_demo import REFERENCE_DATE, observations
from .management.commands.extend_fms_demo import extend_dataset
from .management.commands.seed_fms_demo import _populate, validate_target
from .models import CPDClaim, PolicyDeclaration, ProcedureLog, UserProfile
from .services import get_module_scores


class MockReadinessTests(TestCase):
    def test_role_redirects(self):
        for name, role, route in (('test_admin', 'HPU_ADMIN', 'hpu_dashboard'),
                                  ('test_hod', 'HOD', 'hod_dashboard'),
                                  ('test_staff', 'STAFF', 'staff_dashboard')):
            with self.subTest(role=role):
                user = User.objects.create_user(name, password='test-only-phrase')
                UserProfile.objects.create(user=user, role=role, department='FMS',
                                           assigned_state='Test State', assigned_facility='Test Clinic')
                response = self.client.post(reverse('login'), dict(username=name, password='test-only-phrase'))
                self.assertRedirects(response, reverse(route))
                self.client.logout()

    def test_persistent_command_guard_and_additive_fixture(self):
        with self.assertRaises(CommandError):
            validate_target()
        _populate(REFERENCE_DATE, list(observations(REFERENCE_DATE)))
        self.assertEqual(extend_dataset(REFERENCE_DATE, 'test-only-phrase'), 'created')
        self.assertEqual(extend_dataset(REFERENCE_DATE, 'ignored'), 'already present')
        user = User.objects.get(username='dr_mail')
        self.assertTrue(user.check_password('test-only-phrase'))
        for username, role in (('dr_azlan', 'HOD'), ('hpu_admin', 'HPU_ADMIN')):
            account = User.objects.get(username=username)
            self.assertEqual(account.profile.role, role)
            self.assertTrue(account.check_password('test-only-phrase'))
        self.assertEqual(user.procedure_logs.count(), 25)
        self.assertEqual(set(user.doc_logs.values_list('is_completed', 'is_ontime')), {
            (False, True), (True, True), (True, False),
        })
        self.assertEqual(user.cpd_claims.count(), 3)
        self.assertEqual(user.policy_declarations.count(), 2)
        self.assertEqual(user.mypsq_feedbacks.count(), 4)
        self.assertEqual(user.emotional_reflections.count(), 4)
        self.assertEqual(user.received_kudos.count(), 4)
        self.assertEqual(user.mentorship_sessions.count(), 4)
        self.assertEqual(user.productivity_logs.count(), 35)
        self.assertEqual(user.innovation_projects.count(), 2)
        modules = get_module_scores(user, REFERENCE_DATE)
        self.assertEqual(len(modules['by_key']), 10)
        self.assertTrue(all(module['score'] is not None for module in modules['by_key'].values()))
        self.assertEqual(modules['by_key']['clinical_delivery']['score'], 18.2)

    def test_explicit_cts_record_excluded_from_fms_cohort(self):
        _populate(REFERENCE_DATE, list(observations(REFERENCE_DATE)))
        user = User.objects.get(username='demo_fms_a')
        first = user.procedure_logs.order_by('procedure_date').first()
        fields = dict(officer=user, patient_ref=first.patient_ref, procedure_name=first.procedure_name,
                      procedure_date=REFERENCE_DATE, clinical_domain='CTS', hba1c_percent=5)
        ProcedureLog.objects.create(**fields)
        counts = get_module_scores(user, REFERENCE_DATE)['by_key']['clinical_delivery']
        self.assertEqual((counts['score'], counts['denominator']), (18.2, 11))

    def test_finalized_review_is_preserved(self):
        _populate(REFERENCE_DATE, list(observations(REFERENCE_DATE)))
        staff = User.objects.get(username='demo_fms_a')
        self.client.force_login(User.objects.get(username='demo_hod_a'))
        claim = CPDClaim.objects.create(officer=staff, topic='Synthetic CPD', event_date=REFERENCE_DATE)
        declaration = PolicyDeclaration.objects.create(officer=staff)
        cases = (
            (claim, dict(form_type='review_cpd_claim', claim_id=claim.pk, decision='APPROVED'),
             dict(decision='REJECTED')),
            (declaration, dict(form_type='verify_policy_declaration', declaration_id=declaration.pk,
                               hod_remarks='First review'), dict(hod_remarks='Second review')),
        )
        for obj, initial, repeated in cases:
            with self.subTest(form=initial['form_type']):
                url = reverse('cts_module')
                self.assertEqual(self.client.post(url, initial).status_code, 302)
                rows = type(obj).objects.values()
                finalized = rows.get(pk=obj.pk)
                if obj is claim:
                    self.assertEqual(finalized['status'], 'APPROVED')
                else:
                    self.assertTrue(finalized['is_verified'])
                self.assertEqual(self.client.post(url, {**initial, **repeated}).status_code, 302)
                self.assertEqual(rows.get(pk=obj.pk), finalized)
