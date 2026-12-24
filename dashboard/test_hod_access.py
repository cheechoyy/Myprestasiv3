"""Synthetic HOD boundaries. Run under config.settings_test only."""
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import (CPDClaim, HODFeedback, InnovationProject, MentorshipSession,
                     PolicyDeclaration, ProcedureLog, UserProfile)


MODULES = ('cts_module', 'operational_module', 'interpersonal_module')
ROUTES = (*MODULES, 'hod_dashboard', 'overall_analytics', 'officer_profile',
          'action_center_insight', 'kpi_analytics_insight',
          'competency_matrix_insight', 'officers_directory_insight')


class HODAccessTests(TestCase):
    @staticmethod
    def account(name, role='STAFF', dept='FMS', state='North', site='Blue', scope='FACILITY'):
        user = User.objects.create_user(name)
        UserProfile.objects.create(user=user, role=role, department=dept, hod_scope=scope,
                                   assigned_state=state, assigned_facility=site)
        return user

    @classmethod
    def setUpTestData(cls):
        cls.hod = cls.account('lead', 'HOD')
        cls.local = cls.account('local_user')
        cls.other = cls.account('other_user', site='Green')
        cls.remote = cls.account('remote_user', state='South')
        cls.cts = cls.account('cts_user', dept='CTS')
        cls.account('no_state', state=None)
        cls.account('no_site', site='')
        inactive = cls.account('inactive')
        inactive.is_active = False
        inactive.save(update_fields=['is_active'])
        cls.hpu = cls.account('hq', 'HPU_ADMIN', 'HQ')
        cls.today = timezone.localdate()
        cls.proc = ProcedureLog.objects.create(officer=cls.local, clinical_domain='FMS',
                                                procedure_date=cls.today, procedure_name='Demo')

    def setUp(self):
        self.client.force_login(self.hod)

    def deny(self, response):
        self.assertIn(response.status_code, (403, 404))
        self.assertNotIn(b'remote_user', response.content)
        self.assertFalse(response.context and 'senarai_doktor' in response.context)

    def test_anonymous_and_wrong_roles(self):
        self.client.logout()
        for route in ROUTES:
            self.assertEqual(self.client.get(reverse(route)).status_code, 302)
        for actor in (self.local, self.hpu, self.account('unknown', 'OTHER'),
                      User.objects.create_user('no_profile'),
                      User.objects.create_user('privileged', is_staff=True, is_superuser=True)):
            self.client.force_login(actor)
            for route in ROUTES:
                with self.subTest(actor=actor.username, route=route):
                    self.deny(self.client.get(reverse(route)))

    def test_invalid_authority(self):
        for i, fields in enumerate((dict(state=''), dict(site=' '), dict(site='All Clinics'),
                                    dict(scope='STATE', state=None), dict(scope='BAD'), dict(dept=''))):
            with self.subTest(i=i):
                self.client.force_login(self.account(f'bad{i}', 'HOD', **fields))
                self.deny(self.client.get(reverse('hod_dashboard')))

    def test_facility_empty_directory_and_selection(self):
        for route in ('hod_dashboard', *MODULES, 'officers_directory_insight'):
            with self.subTest(route=route):
                page = self.client.get(reverse(route))
                self.assertEqual(page.status_code, 200)
                labels = page.context['senarai_doktor']
                self.assertEqual(len(labels), 1)
                self.assertIn('local_user', labels[0])
                self.assertNotIn(b'remote_user', page.content)
                if route in MODULES:
                    selected = self.client.get(reverse(route), {'officer': labels[0]})
                    self.assertEqual(selected.context['pilihan_doktor_username'], 'local_user')
        page = self.client.get(reverse('officer_profile'), {'officer': 'local_user'})
        self.assertEqual(page.context['officer_name'], 'local_user')

    def test_explicit_invalid_selection(self):
        for name in ('remote_user', 'other_user', 'cts_user', 'local_', 'unknown', ''):
            for route in ('cts_module', 'officer_profile'):
                with self.subTest(route=route, name=name):
                    self.deny(self.client.get(reverse(route), {'officer': name}))

    @override_settings(SETTINGS_MODULE='config.settings_test',
                       TEST_CLINIC_SITES=(('North', 'Blue', 1, 2), ('North', 'Green', 2, 3)))
    def test_state_and_filters(self):
        self.client.force_login(self.account('state', 'HOD', scope='STATE', site=None))
        url = reverse('cts_module')
        page = self.client.get(url, {'clinic': 'Green', 'officer': 'other_user'})
        self.assertEqual(page.context['pilihan_doktor_username'], 'other_user')
        self.assertEqual(len(page.context['senarai_doktor']), 1)
        for params in ({'state': 'South'}, {'clinic': 'Invalid'}, {'officer': 'remote_user'},
                       {'officer': 'cts_user'}, {'officer': 'no_state'}, {'clinic': 'Blue', 'officer': 'other_user'}):
            with self.subTest(params=params):
                self.deny(self.client.get(url, params))

    def test_national_and_specialty(self):
        self.client.force_login(self.account('national', 'HOD', scope='NATIONAL', state=None, site=None))
        url = reverse('cts_module')
        self.assertEqual(self.client.get(url, {'officer': 'remote_user'}).context['pilihan_doktor_username'],
                         'remote_user')
        self.deny(self.client.get(url, {'officer': 'cts_user'}))
        self.client.force_login(self.account('cts_lead', 'HOD', dept='CTS'))
        self.assertEqual(self.client.get(url).context['pilihan_doktor_username'], 'cts_user')
        self.deny(self.client.get(url, {'officer': 'local_user'}))

    def test_filters_and_empty_roster(self):
        for query in ({'clinic': 'Green'}, {'state': 'South'}, {'clinic': ''}, {'state': 'Bad'}):
            with self.subTest(query=query):
                self.deny(self.client.get(reverse('hod_dashboard'), query))
        self.client.force_login(self.account('vacant', 'HOD', site='Orange'))
        for route in MODULES:
            page = self.client.get(reverse(route))
            self.assertEqual(page.status_code, 200)
            self.assertFalse(page.context['senarai_doktor'])
            self.assertFalse(page.context['pilihan_doktor_username'])

    def test_hpu_own_portal(self):
        self.client.force_login(self.hpu)
        session = self.client.session
        session['role'] = 'admin_hpu'
        session.save()
        page = self.client.get(reverse('hpu_dashboard'))
        self.assertEqual(page.status_code, 200)
        self.assertTrue(page.context['users'].filter(user=self.remote).exists())
        self.assertEqual(page.context['senarai_klinik'], [])
        with override_settings(SETTINGS_MODULE='config.settings_test',
                               TEST_CLINIC_SITES=(('North', 'Blue', 1, 2), ('South', 'Red', 3, 4))):
            page = self.client.get(reverse('hpu_dashboard'))
            self.assertEqual(page.context['senarai_klinik'], ['Blue', 'Red'])
            self.assertIn('South', page.context['senarai_negeri'])

    def test_feedback_exact_recipient(self):
        for route in MODULES:
            for name in ('remote_user', 'local_', 'cts_user', 'other_user', ''):
                with self.subTest(route=route, name=name):
                    count = HODFeedback.objects.count()
                    page = self.client.post(reverse(route), dict(form_type='send_hod_feedback',
                                            target_username=name, message_text='Demo'))
                    self.assertEqual(HODFeedback.objects.count(), count)
                    self.deny(page)
            self.client.post(reverse(route), dict(form_type='send_hod_feedback',
                             target_username='local_user', message_text='Demo'))
        self.assertEqual(HODFeedback.objects.filter(sender_hod=self.hod, receiver_staff=self.local).count(), 3)

    def test_wrong_role_cannot_verify(self):
        for actor in (self.hpu, self.local):
            with self.subTest(actor=actor.username):
                self.client.force_login(actor)
                before = ProcedureLog.objects.values().get(pk=self.proc.pk)
                page = self.client.post(reverse('cts_module'), dict(form_type='verify_procedure_log',
                                        procedure_id=self.proc.pk))
                self.assertEqual(ProcedureLog.objects.values().get(pk=self.proc.pk), before)
                self.deny(page)
                for route in MODULES:
                    self.deny(self.client.post(reverse(route), dict(form_type='send_hod_feedback',
                                               target_username='local_user', message_text='Demo')))
                self.assertFalse(HODFeedback.objects.exists())

    def test_object_must_match_explicit_selection(self):
        self.account('peer')
        url = reverse('cts_module')
        rows = ProcedureLog.objects.values()
        before = rows.get(pk=self.proc.pk)
        for query, data in [('?officer=peer', {}), ('', {'target_username': 'peer'}),
                            ('?officer=remote_user', {}), ('', {'procedure_id': '1.1'}),
                            ('', {'procedure_id': [self.proc.pk, self.proc.pk]})]:
            with self.subTest(query=query, fields=list(data)):
                payload = dict(form_type='verify_procedure_log', procedure_id=self.proc.pk)
                self.deny(self.client.post(url + query, {**payload, **data}))
                self.assertEqual(rows.get(pk=self.proc.pk), before)
        self.deny(self.client.post(url + '?officer=peer', dict(form_type='send_hod_feedback',
                                   target_username='local_user', message_text='Demo')))
        self.assertFalse(HODFeedback.objects.exists())

    def test_authorized_insights_and_roster(self):
        for route in ('overall_analytics', 'action_center_insight',
                      'kpi_analytics_insight', 'competency_matrix_insight'):
            with self.subTest(route=route):
                page = self.client.get(reverse(route))
                self.assertEqual(page.status_code, 200)
                self.assertEqual(page.context['pilihan_klinik'], 'Blue')
                self.assertNotIn(b'remote_user', page.content)
        page = self.client.get(reverse('cts_module'), {'officer': 'local_user'})
        self.assertEqual([row.pk for row in page.context['pending_procedures']], [self.proc.pk])

    def test_scoped_objects(self):
        remote = self.remote
        actions = [
            (0, 'verify_procedure_log', 'procedure_id', ProcedureLog.objects.create(
                officer=remote, procedure_date=self.today, is_verified=False)),
            (0, 'review_cpd_claim', 'claim_id', CPDClaim.objects.create(
                officer=remote, topic='Demo', event_date=self.today)),
            (0, 'verify_policy_declaration', 'declaration_id', PolicyDeclaration.objects.create(
                officer=remote, is_verified=False)),
            (1, 'verify_innovation_project', 'project_id', InnovationProject.objects.create(
                officer=remote, project_title='Demo', is_verified=False)),
            (2, 'verify_mentorship_session', 'session_id', MentorshipSession.objects.create(
                mentor=remote, mentee_name='Demo', session_date=self.today, is_verified=False)),
        ]
        for index, action, field, obj in actions:
            with self.subTest(action=action):
                rows = type(obj).objects.values()
                before = rows.get(pk=obj.pk)
                page = self.client.post(reverse(MODULES[index]), {
                    'form_type': action, field: obj.pk, 'decision': 'APPROVED', 'hod_remarks': 'Demo'})
                self.assertEqual(rows.get(pk=obj.pk), before)
                self.deny(page)
        before = MentorshipSession.objects.values().get()
        page = self.client.post(reverse('interpersonal_module'), dict(
            form_type='verify_all_mentorship_sessions', target_username=remote.username))
        self.assertEqual(MentorshipSession.objects.values().get(), before)
        self.deny(page)

    def test_authorized_verification(self):
        response = self.client.post(reverse('cts_module') + '?officer=local_user',
                                    dict(form_type='verify_procedure_log', procedure_id=self.proc.pk))
        self.assertEqual(response.status_code, 302)
        self.proc.refresh_from_db()
        self.assertTrue(self.proc.is_verified)
        self.assertEqual(self.proc.hod_verifier, self.hod)
        self.assertIsNotNone(self.proc.verified_at)
