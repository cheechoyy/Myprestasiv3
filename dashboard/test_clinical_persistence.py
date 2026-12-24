"""4F.5A clinical justification and prospective exclusion persistence tests."""
from datetime import timedelta

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from .hod_access import HODAccess
from .models import (
    ClinicalExclusion,
    ClinicalJustification,
    ProcedureLog,
    UserProfile,
)
from .services import (
    get_fms_clinical_score,
    get_fms_outcome_cusum,
    get_fms_patient_monitoring,
)


class ClinicalPersistenceTests(TestCase):
    @staticmethod
    def _account(name, role='STAFF', state='North', site='Blue', scope='FACILITY'):
        user = User.objects.create_user(name)
        UserProfile.objects.create(
            user=user, role=role, department='FMS', hod_scope=scope,
            assigned_state=state, assigned_facility=site,
        )
        return user

    def setUp(self):
        self.today = timezone.localdate()
        self.staff = self._account('persist_staff')
        self.hod = self._account('persist_hod', role='HOD')
        self.other_hod = self._account('persist_other_hod', role='HOD', site='Green')
        self.other_staff = self._account('persist_other_staff', site='Green')

    def _visit(self, patient_ref, days_ago, hba1c, officer=None, **overrides):
        values = dict(
            officer=officer or self.staff,
            patient_ref=patient_ref,
            clinical_domain='FMS',
            procedure_name='Type 2 Diabetes Mellitus (T2DM)',
            primary_diagnosis='Type 2 Diabetes Mellitus',
            procedure_date=self.today - timedelta(days=days_ago),
            hba1c_percent=hba1c,
        )
        values.update(overrides)
        return ProcedureLog.objects.create(**values)

    def _justification(self, baseline, **overrides):
        values = dict(
            officer=self.staff,
            patient_ref=baseline.patient_ref,
            baseline_visit=baseline,
            cycle_no=1,
            reason_factors='Faktor sosial dan kos ubat.',
            intervention_taken='Penyesuaian terapi dan kaunseling.',
            follow_up_plan='Susulan HbA1c dalam 3 bulan.',
        )
        values.update(overrides)
        return ClinicalJustification.objects.create(**values)

    def _exclusion(self, patient_ref, effective_from, **overrides):
        values = dict(
            officer=self.staff,
            patient_ref=patient_ref,
            reason='T1DM',
            effective_from=effective_from,
            recorded_by=self.staff,
            verified_by=self.hod,
            verified_at=timezone.now(),
        )
        values.update(overrides)
        return ClinicalExclusion.objects.create(**values)

    def test_justification_uses_stable_cycle_and_keeps_outcome_and_score(self):
        baseline = self._visit('P-JUST', 200, 12.0)
        followup = self._visit('P-JUST', 100, 11.5)
        monitoring = get_fms_patient_monitoring(
            [baseline, followup], as_of=self.today,
        )
        cycle = monitoring['cycles'][0]
        self.assertEqual(
            (cycle['baseline_visit_id'], cycle['cycle_no'], cycle['status']),
            (baseline.pk, 1, 'NOT_MET'),
        )
        before = get_fms_clinical_score(self.staff, self.today)
        cusum_before = get_fms_outcome_cusum(self.staff, self.today)

        justification = self._justification(baseline)
        self.assertEqual(justification.review_status, 'PENDING')
        justification.review_status = 'ACCEPTED'
        justification.reviewed_by = self.hod
        justification.reviewed_at = timezone.now()
        justification.review_comment = 'Alasan klinikal diterima.'
        justification.save()
        justification.refresh_from_db()

        self.assertEqual(
            (justification.reviewed_by, justification.review_comment),
            (self.hod, 'Alasan klinikal diterima.'),
        )
        self.assertEqual(
            (justification.baseline_visit_id, justification.cycle_no),
            (baseline.pk, 1),
        )
        self.assertFalse(ClinicalExclusion.objects.exists())
        monitoring_after = get_fms_patient_monitoring(
            [baseline, followup], as_of=self.today,
        )
        self.assertEqual(
            monitoring_after['cycles'][0]['status'], cycle['status'],
        )
        after = get_fms_clinical_score(self.staff, self.today)
        cusum_after = get_fms_outcome_cusum(self.staff, self.today)
        for field in ('score', 'denominator', 'numerator'):
            self.assertEqual(after[field], before[field], field)
        for field in (
            'observation_count', 'historical_alert_count', 'historical_peak',
        ):
            self.assertEqual(cusum_after[field], cusum_before[field], field)

    def test_justification_rejects_self_approval_and_invalid_review(self):
        baseline = self._visit('P-SELF', 200, 12.0)
        justification = self._justification(baseline)

        justification.review_status = 'ACCEPTED'
        justification.reviewed_at = timezone.now()
        justification.reviewed_by = self.staff
        with self.assertRaises(ValidationError):
            justification.save()

        justification.reviewed_by = self.hod
        justification.reviewed_at = None
        with self.assertRaises(ValidationError):
            justification.save()

        justification.review_status = 'PENDING'
        justification.reviewed_at = timezone.now()
        with self.assertRaises(ValidationError):
            justification.save()

        justification.review_status = 'ACCEPTED'
        justification.reviewed_by = self.hod
        justification.reviewed_at = timezone.now()
        justification.patient_ref = 'OTHER'
        with self.assertRaises(ValidationError):
            justification.save()

    def test_justification_cycle_identity_is_unique(self):
        baseline = self._visit('P-UNIQ', 200, 12.0)
        self._justification(baseline)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self._justification(baseline, reason_factors='Duplikat.')

    def test_hod_scope_resolves_justification_only_in_scope(self):
        baseline = self._visit('P-SCOPE', 200, 12.0)
        justification = self._justification(baseline)

        def record(actor):
            request = RequestFactory().post(
                '/cts-module/', {'justification_id': justification.pk},
            )
            request.user = actor
            return HODAccess(request).record(
                ClinicalJustification, 'justification_id',
            )

        self.assertEqual(record(self.hod), justification)
        with self.assertRaises(Http404):
            record(self.other_hod)

    def test_exclusion_requires_valid_reason_date_and_audit(self):
        invalid = (
            dict(patient_ref='P-EX', reason='JUSTIFICATION'),
            dict(patient_ref='P-EX', reason='T1DM', effective_from=None),
            dict(patient_ref='', reason='GDM'),
            dict(patient_ref='P-EX', reason='PALLIATIVE', verified_at=None),
        )
        for overrides in invalid:
            with self.subTest(overrides=overrides):
                values = dict(
                    officer=self.staff, recorded_by=self.staff,
                    effective_from=self.today, verified_by=self.hod,
                    verified_at=timezone.now(),
                )
                values.update(overrides)
                with self.assertRaises(ValidationError):
                    ClinicalExclusion.objects.create(**values)

        exclusion = self._exclusion('P-EX', self.today)
        self.assertEqual(
            (exclusion.recorded_by, exclusion.verified_by,
             exclusion.reason, exclusion.effective_from),
            (self.staff, self.hod, 'T1DM', self.today),
        )
        self.assertIsNotNone(exclusion.created_at)

    def _failure_cycle(self, patient_ref, baseline_days, followup_days):
        self._visit(patient_ref, baseline_days, 12.0)
        self._visit(patient_ref, followup_days, 11.5)

    def test_verified_exclusion_is_prospective_and_preserves_history(self):
        for index in range(9):
            self._failure_cycle(f'F{index}', 500, 400)
        self._failure_cycle('P-POST', 240, 100)
        effective_from = self.today - timedelta(days=57)

        before = get_fms_clinical_score(self.staff, self.today)
        cusum_before = get_fms_outcome_cusum(self.staff, self.today)
        self.assertEqual((before['numerator'], before['denominator']), (0, 10))
        self.assertEqual(cusum_before['observation_count'], 10)
        self.assertEqual(cusum_before['historical_alert_count'], 1)
        self.assertEqual(cusum_before['steps'][8]['state'], 'ALERT')

        post_visits = list(ProcedureLog.objects.filter(
            officer=self.staff, patient_ref='P-POST',
        ).order_by('procedure_date', 'id'))
        monitoring_before = get_fms_patient_monitoring(
            post_visits, as_of=self.today,
        )

        self._exclusion('P-POST', effective_from)

        monitoring_after = get_fms_patient_monitoring(
            post_visits, as_of=self.today,
        )
        self.assertEqual(monitoring_after['cycles'], monitoring_before['cycles'])
        self.assertEqual(monitoring_after['cycles'][0]['status'], 'NOT_MET')

        after = get_fms_clinical_score(self.staff, self.today)
        cusum_after = get_fms_outcome_cusum(self.staff, self.today)
        self.assertEqual((after['numerator'], after['denominator']), (0, 9))
        self.assertEqual(cusum_after['observation_count'], 9)
        self.assertTrue(all(
            item['patient_ref'] != 'P-POST'
            for item in cusum_after['observations']
        ))
        for field in (
            'historical_alert_count', 'historical_peak', 'last_alert_date',
        ):
            self.assertEqual(cusum_after[field], cusum_before[field], field)

    def test_unverified_or_future_exclusion_does_not_apply(self):
        self._failure_cycle('P-HOLD', 240, 100)
        effective_from = self.today - timedelta(days=57)
        unverified = self._exclusion(
            'P-HOLD', effective_from,
            verified_by=None, verified_at=None,
        )
        before = get_fms_clinical_score(self.staff, self.today)
        self.assertEqual(before['denominator'], 1)

        future = self.today + timedelta(days=1)
        unverified.verified_by = self.hod
        unverified.verified_at = timezone.now()
        unverified.effective_from = future
        unverified.save()
        self.assertEqual(
            get_fms_clinical_score(self.staff, self.today)['denominator'], 1,
        )

        unverified.effective_from = effective_from
        unverified.save()
        self.assertEqual(
            get_fms_clinical_score(self.staff, self.today)['denominator'], 0,
        )

    def test_staff_submits_justification_for_valid_cycle_without_changing_outcome(self):
        baseline = self._visit('P-WF', 200, 12.0)
        self._visit('P-WF', 100, 11.5)
        before = get_fms_clinical_score(self.staff, self.today)
        cusum_before = get_fms_outcome_cusum(self.staff, self.today)
        self.client.force_login(self.staff)
        url = (
            reverse('staff_dashboard')
            + '?section=Clinical&subview=patients&patient_q=P-WF'
        )
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        cycle = page.context['selected_patient']['monitoring']['cycles'][0]
        self.assertIsNone(cycle['justification'])
        self.assertEqual(cycle['status'], 'NOT_MET')
        self.assertContains(page, 'Actual HbA1c outcome')

        data = {
            'form_type': 'clinical_justification',
            'baseline_visit_id': baseline.pk,
            'cycle_no': 1,
            'reason_factors': 'Faktor sosial dan kos ubat.',
            'intervention_taken': 'Penyesuaian terapi dan kaunseling.',
            'follow_up_plan': 'Susulan HbA1c dalam 3 bulan.',
            'review_status': 'ACCEPTED',
            'reviewed_by': self.hod.pk,
        }
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302)
        justification = ClinicalJustification.objects.get(
            baseline_visit=baseline, cycle_no=1,
        )
        self.assertEqual(justification.officer, self.staff)
        self.assertEqual(justification.review_status, 'PENDING')
        self.assertIsNone(justification.reviewed_by)
        self.assertIsNone(justification.reviewed_at)

        # Duplicate submission and invalid cycle do not create/alter records.
        self.client.post(url, data)
        self.assertEqual(ClinicalJustification.objects.count(), 1)
        invalid = dict(data, cycle_no=99)
        self.client.post(url, invalid)
        self.assertEqual(ClinicalJustification.objects.count(), 1)

        page = self.client.get(url)
        cycle = page.context['selected_patient']['monitoring']['cycles'][0]
        self.assertEqual(cycle['status'], 'NOT_MET')
        self.assertEqual(cycle['justification'].pk, justification.pk)
        self.assertContains(page, 'Pending Review')
        after = get_fms_clinical_score(self.staff, self.today)
        cusum_after = get_fms_outcome_cusum(self.staff, self.today)
        for field in ('score', 'denominator', 'numerator'):
            self.assertEqual(after[field], before[field], field)
        for field in (
            'observation_count', 'historical_alert_count', 'historical_peak',
        ):
            self.assertEqual(cusum_after[field], cusum_before[field], field)

    def test_hod_reviews_justification_with_scope_and_staff_cannot_self_review(self):
        baseline = self._visit('P-REV', 200, 12.0)
        self._visit('P-REV', 100, 11.5)
        justification = self._justification(baseline)
        before = get_fms_clinical_score(self.staff, self.today)
        cusum_before = get_fms_outcome_cusum(self.staff, self.today)
        url = reverse('cts_module') + '?tab=Skills&officer=persist_staff'

        self.client.force_login(self.staff)
        response = self.client.post(url, {
            'form_type': 'review_clinical_justification',
            'justification_id': justification.pk,
            'decision': 'ACCEPTED',
            'review_comment': 'Cubaan semakan sendiri.',
        })
        self.assertIn(response.status_code, (403, 404))
        justification.refresh_from_db()
        self.assertEqual(justification.review_status, 'PENDING')

        self.client.force_login(self.hod)
        response = self.client.post(url, {
            'form_type': 'review_clinical_justification',
            'justification_id': justification.pk,
            'decision': 'NEEDS_MORE_INFO',
            'review_comment': 'Sila jelaskan pematuhan ubat.',
        })
        self.assertEqual(response.status_code, 302)
        justification.refresh_from_db()
        self.assertEqual(justification.review_status, 'NEEDS_MORE_INFO')
        self.assertEqual(justification.reviewed_by, self.hod)
        self.assertIsNotNone(justification.reviewed_at)
        self.assertEqual(justification.review_comment, 'Sila jelaskan pematuhan ubat.')

        # Staff resubmits clarification; review fields reset to PENDING.
        self.client.force_login(self.staff)
        staff_url = (
            reverse('staff_dashboard')
            + '?section=Clinical&subview=patients&patient_q=P-REV'
        )
        self.client.post(staff_url, {
            'form_type': 'clinical_justification',
            'baseline_visit_id': baseline.pk,
            'cycle_no': 1,
            'reason_factors': 'Faktor sosial dikemas kini.',
            'intervention_taken': 'Kaunseling tambahan.',
            'follow_up_plan': 'Susulan 2 bulan.',
        })
        justification.refresh_from_db()
        self.assertEqual(justification.review_status, 'PENDING')
        self.assertIsNone(justification.reviewed_by)
        self.assertIsNone(justification.reviewed_at)
        self.assertEqual(justification.review_comment, '')

        self.client.force_login(self.hod)
        response = self.client.post(url, {
            'form_type': 'review_clinical_justification',
            'justification_id': justification.pk,
            'decision': 'ACCEPTED',
            'review_comment': 'Diterima selepas penjelasan.',
        })
        self.assertEqual(response.status_code, 302)
        justification.refresh_from_db()
        self.assertEqual(justification.review_status, 'ACCEPTED')
        self.assertEqual(justification.reviewed_by, self.hod)
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        row = next(
            item for item in page.context['clinical_justifications']
            if item.pk == justification.pk
        )
        self.assertEqual(row.actual_outcome_status, 'NOT_MET')
        self.assertContains(page, 'Clinical Justification Review')
        self.assertContains(page, 'Actual outcome')

        # Cross-scope HOD is denied and cannot change the record.
        self.client.force_login(self.other_hod)
        response = self.client.post(url, {
            'form_type': 'review_clinical_justification',
            'justification_id': justification.pk,
            'decision': 'REJECTED',
            'review_comment': 'Cubaan luar skop.',
        })
        self.assertEqual(response.status_code, 404)
        justification.refresh_from_db()
        self.assertEqual(justification.review_status, 'ACCEPTED')

        after = get_fms_clinical_score(self.staff, self.today)
        cusum_after = get_fms_outcome_cusum(self.staff, self.today)
        for field in ('score', 'denominator', 'numerator'):
            self.assertEqual(after[field], before[field], field)
        for field in (
            'observation_count', 'historical_alert_count', 'historical_peak',
        ):
            self.assertEqual(cusum_after[field], cusum_before[field], field)

    def test_hod_records_and_verifies_exclusion_with_scope_and_dates(self):
        self._visit('P-EXH', 10, 12.0)
        url = reverse('cts_module') + '?tab=Skills&officer=persist_staff'
        self.client.force_login(self.hod)
        response = self.client.post(url, {
            'form_type': 'record_clinical_exclusion',
            'target_username': self.staff.username,
            'patient_ref': 'P-EXH',
            'reason': 'PALLIATIVE',
            'effective_from': (self.today - timedelta(days=30)).isoformat(),
        })
        self.assertEqual(response.status_code, 302)
        exclusion = ClinicalExclusion.objects.get(patient_ref='P-EXH')
        self.assertEqual(exclusion.officer, self.staff)
        self.assertEqual(exclusion.recorded_by, self.hod)
        self.assertEqual(exclusion.reason, 'PALLIATIVE')
        self.assertIsNone(exclusion.verified_by)
        self.assertIsNone(exclusion.verified_at)
        self.assertEqual(
            get_fms_clinical_score(self.staff, self.today)['denominator'], 0,
        )

        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'Clinical Exclusion Registry')
        self.assertContains(page, 'Pending HOD verification')

        response = self.client.post(url, {
            'form_type': 'verify_clinical_exclusion',
            'exclusion_id': exclusion.pk,
        })
        self.assertEqual(response.status_code, 302)
        exclusion.refresh_from_db()
        self.assertEqual(exclusion.verified_by, self.hod)
        self.assertIsNotNone(exclusion.verified_at)

        self.client.force_login(self.other_hod)
        response = self.client.post(url, {
            'form_type': 'verify_clinical_exclusion',
            'exclusion_id': exclusion.pk,
        })
        self.assertEqual(response.status_code, 404)
        exclusion.refresh_from_db()
        self.assertEqual(exclusion.verified_by, self.hod)

        self.client.force_login(self.hod)
        count = ClinicalExclusion.objects.count()
        self.client.post(url, {
            'form_type': 'record_clinical_exclusion',
            'target_username': self.staff.username,
            'patient_ref': 'NO-SUCH',
            'reason': 'T1DM',
            'effective_from': self.today.isoformat(),
        })
        self.client.post(url, {
            'form_type': 'record_clinical_exclusion',
            'target_username': self.staff.username,
            'patient_ref': 'P-EXH',
            'reason': 'INVALID',
            'effective_from': self.today.isoformat(),
        })
        self.assertEqual(ClinicalExclusion.objects.count(), count)
        response = self.client.post(url, {
            'form_type': 'record_clinical_exclusion',
            'target_username': self.other_staff.username,
            'patient_ref': 'P-EXH',
            'reason': 'T1DM',
            'effective_from': self.today.isoformat(),
        })
        self.assertEqual(response.status_code, 404)
        self.assertEqual(ClinicalExclusion.objects.count(), count)

    def test_later_legacy_text_preserves_history_and_reports_unresolved(self):
        self._visit('P-LEG', 250, 12.0)
        self._visit('P-LEG', 100, 11.5)
        visits = list(ProcedureLog.objects.filter(
            officer=self.staff, patient_ref='P-LEG',
        ).order_by('procedure_date', 'id'))
        monitoring_before = get_fms_patient_monitoring(
            visits, as_of=self.today,
        )
        score_before = get_fms_clinical_score(self.staff, self.today)
        self.assertEqual(
            (score_before['denominator'], score_before['numerator']), (1, 0),
        )

        self._visit('P-LEG', 10, None, comorbidities=['Palliative care'])
        visits = list(ProcedureLog.objects.filter(
            officer=self.staff, patient_ref='P-LEG',
        ).order_by('procedure_date', 'id'))
        monitoring_after = get_fms_patient_monitoring(
            visits, as_of=self.today,
        )
        self.assertEqual(monitoring_after['cycles'], monitoring_before['cycles'])
        self.assertEqual(monitoring_after['cycles'][0]['status'], 'NOT_MET')
        self.assertTrue(monitoring_after['legacy_exclusion_unresolved'])
        self.assertFalse(monitoring_after['legacy_exclusion_baseline'])
        self.assertEqual(monitoring_after['legacy_exclusion_reason'], 'PALLIATIVE')

        score_after = get_fms_clinical_score(self.staff, self.today)
        self.assertEqual(
            (score_after['denominator'], score_after['numerator']), (1, 0),
        )
        expected_unresolved = [{
            'patient_ref': 'P-LEG',
            'reason': 'PALLIATIVE',
            'applied_as_baseline': False,
        }]
        self.assertEqual(
            score_after['unresolved_legacy_exclusions'], expected_unresolved,
        )
        cusum = get_fms_outcome_cusum(self.staff, self.today)
        self.assertEqual(cusum['observation_count'], 1)
        self.assertEqual(
            cusum['unresolved_legacy_exclusions'], expected_unresolved,
        )

        self.client.force_login(self.hod)
        page = self.client.get(
            reverse('cts_module') + '?tab=Skills&officer=persist_staff'
        )
        self.assertEqual(page.status_code, 200)
        self.assertEqual(
            page.context['hba1c_cusum_data']['unresolved_legacy_exclusions'],
            expected_unresolved,
        )
        self.assertContains(page, 'Unresolved Legacy Text Exclusions')
        self.assertContains(page, 'P-LEG')
        self.assertContains(page, 'later legacy text ignored; history preserved')

    def test_verified_exclusion_updates_pending_and_eligibility_counts_but_monitoring_continues(self):
        self._visit('P-EXC', 250, 12.0)
        self._visit('P-EXC', 100, 10.0)
        self._visit('P-OK', 30, 12.0)
        exclusion = self._exclusion('P-EXC', self.today + timedelta(days=1))
        score_future = get_fms_clinical_score(self.staff, self.today)
        cusum_future = get_fms_outcome_cusum(self.staff, self.today)
        self.assertEqual(score_future['eligible_patient_count'], 2)
        self.assertEqual(score_future['counts']['pending'], 2)
        self.assertEqual(cusum_future['pending_count'], 2)

        exclusion.effective_from = self.today - timedelta(days=30)
        exclusion.save()
        visits = list(ProcedureLog.objects.filter(
            officer=self.staff, patient_ref='P-EXC',
        ).order_by('procedure_date', 'id'))
        monitoring = get_fms_patient_monitoring(visits, as_of=self.today)
        self.assertEqual(
            [cycle['status'] for cycle in monitoring['cycles']],
            ['ACHIEVED', 'PENDING'],
        )
        score_after = get_fms_clinical_score(self.staff, self.today)
        self.assertEqual(score_after['eligible_patient_count'], 1)
        self.assertEqual(score_after['counts']['completed'], 1)
        self.assertEqual(score_after['counts']['pending'], 1)
        self.assertEqual(
            [item['patient_ref'] for item in score_after['pending_cycles']],
            ['P-OK'],
        )
        self.assertEqual(
            (score_after['numerator'], score_after['denominator']), (1, 1),
        )
        cusum_after = get_fms_outcome_cusum(self.staff, self.today)
        self.assertEqual(cusum_after['eligible_patient_count'], 1)
        self.assertEqual(cusum_after['pending_count'], 1)
        self.assertEqual(cusum_after['observation_count'], 1)
        self.assertEqual(cusum_after['excluded_cycle_count'], 1)
        self.assertEqual(
            [item['patient_ref'] for item in cusum_after['pending_cohort']],
            ['P-OK'],
        )


