"""Run only under config.settings_test. Never invoke the persistent seeder here."""
import builtins
import io
import os
import runpy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import ImproperlyConfigured
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings

from .cusum import bernoulli_cusum
from .fms_demo import REFERENCE_DATE, observations
from .management.commands import seed_fms_demo as seed
from .management.commands import seed_hba1c_data as legacy
from .mock_data import DEMO_SITES, clinic_directory
from .models import DocumentationLog, ProcedureLog
from .services import _kkm_hba1c_result, get_module_scores


class DirectoryTests(SimpleTestCase):
    def test_imports_and_demo_do_not_open_legacy_file(self):
        opened = []

        def watch(original):
            def guarded(path, *args, **kwargs):
                if str(path).endswith("full_mock_klinik.json"):
                    opened.append(True)
                    raise AssertionError("Unexpected clinic file read")
                return original(path, *args, **kwargs)
            return guarded

        with patch("builtins.open", watch(builtins.open)), patch("io.open", watch(io.open)):
            for module in ("dashboard.mock_data", "dashboard.views", "config.urls"):
                runpy.run_module(module)
            with override_settings(SETTINGS_MODULE="config.settings_mock",
                                   CLINIC_DIRECTORY_SOURCE="synthetic"):
                clinics, centers = clinic_directory()
                self.assertEqual(len(clinics), 2)
                self.assertIn("All States", centers)
                for clinic in clinics:
                    self.assertIn(clinic["state"], centers)
                    self.assertTrue({"name", "doctors", "lat", "lon"} <= clinic.keys())
        self.assertFalse(opened)

    def test_selection(self):
        for profile in ("config.settings_mock", "config.settings_test", "config.settings"):
            with override_settings(SETTINGS_MODULE=profile, CLINIC_DIRECTORY_SOURCE="approved_legacy"):
                with self.assertRaises(ImproperlyConfigured):
                    clinic_directory()
        with override_settings(SETTINGS_MODULE="config.settings", CLINIC_DIRECTORY_SOURCE="unavailable"):
            self.assertEqual(clinic_directory()[0], [])
        with override_settings(SETTINGS_MODULE="config.settings", CLINIC_DIRECTORY_SOURCE="synthetic"):
            with self.assertRaises(ImproperlyConfigured):
                clinic_directory()
        # Django's UserSettingsHolder masks SETTINGS_MODULE during overrides.
        with override_settings(SETTINGS_MODULE="config.settings_test", TEST_CLINIC_SITES=DEMO_SITES[:1]):
            self.assertEqual(len(clinic_directory()[0]), 1)


class SeedGuardTests(SimpleTestCase):
    def test_legacy_command_blocked_before_read(self):
        for profile in ("config.settings_mock", "config.settings_test"):
            with override_settings(SETTINGS_MODULE=profile, ALLOW_LEGACY_HBA1C_SEED=True):
                with patch("builtins.open") as reader, self.assertRaises(CommandError):
                    legacy.Command().handle()
                reader.assert_not_called()

    def reject(self):
        with patch.object(seed, "_populate") as writer, patch.object(seed.transaction, "atomic") as atomic:
            with self.assertRaises((CommandError, ImproperlyConfigured)):
                seed.Command().handle(as_of=REFERENCE_DATE, dry_run=False)
            atomic.assert_not_called()
            writer.assert_not_called()

    def test_non_mock_profiles(self):
        for profile in ("config.settings", "config.settings_test"):
            with override_settings(SETTINGS_MODULE=profile):
                self.reject()

    def test_storage_and_alias_guards(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            storage = root / ".local-dev"
            storage.mkdir()
            database = storage / "db.mock.sqlite3"
            database.touch()
            config = {"ENGINE": seed.ENGINE, "NAME": database}
            connection = SimpleNamespace(settings_dict=config, vendor="sqlite", connection=None)
            fake = SimpleNamespace(
                SETTINGS_MODULE="config.settings_mock", BASE_DIR=root, MEDIA_ROOT=storage / "media",
                STATIC_ROOT=storage / "staticfiles", DATABASES={"default": config}, DATABASE_ROUTERS=[],
            )
            with (patch.object(seed, "settings", fake),
                  patch.object(seed, "connections", {"default": connection}),
                  patch.object(seed, "directory_source", return_value="synthetic"),
                  patch.object(seed, "__file__", str(root / "dashboard/management/commands/seed.py"))):
                self.reject()  # missing marker
                (storage / ".fms-demo-v1").touch()
                seed.validate_target()
                with patch.dict(config, NAME=root / "other.sqlite3"):
                    self.reject()
                with patch.dict(fake.DATABASES, other=config):
                    self.reject()
                with patch.object(fake, "DATABASE_ROUTERS", ["unexpected"]):
                    self.reject()
                with patch.dict(config, ENGINE="other"):
                    self.reject()
                with patch.object(seed, "_populate") as writer:
                    seed.Command(stdout=io.StringIO()).handle(as_of=REFERENCE_DATE, dry_run=True)
                    writer.assert_not_called()
                os.link(database, root / "alias")
                self.reject()


class DemoDataTests(TestCase):
    def test_fms_form_and_post_share_assigned_demo_site(self):
        user = User.objects.create_user("demo_site_test")
        state, site, *_ = DEMO_SITES[1]
        seed.UserProfile.objects.create(user=user, role="STAFF", department="FMS",
                                        assigned_state=state, assigned_facility=site)
        self.client.force_login(user)
        url = "/staff/?section=Clinical"
        self.assertNotContains(self.client.get(url), 'id="demo-fms-site"')
        payload = dict(form_type="skills_fms", procedure_date=REFERENCE_DATE.isoformat(),
                       patient_nric="DEMOONLYDEMOSITE1",
                       procedure_name="Type 2 Diabetes Mellitus (T2DM)", bp="125/80",
                       hba1c_percent="11", score="80")
        # Simulate provider selection only. The test database remains in memory.
        with override_settings(SETTINGS_MODULE="config.settings_mock",
                               CLINIC_DIRECTORY_SOURCE="synthetic"):
            page = self.client.get(url)
            self.assertContains(page, f'<option value="{site}">Klinik Kesihatan Seri Murni</option>')
            self.assertNotContains(page, f'value="{DEMO_SITES[0][1]}"')
            for invalid in (DEMO_SITES[0][1], "Klinik Kesihatan Medong", ""):
                self.client.post(url, dict(payload, facility=invalid))
                self.assertFalse(ProcedureLog.objects.exists())
            self.client.post(url, dict(payload, facility=site))
            record = ProcedureLog.objects.get()
            self.assertEqual((record.officer, record.facility), (user, site))
            self.assertEqual(record.doc_logs.get().officer, user)

    def test_repeat_and_outcomes(self):
        rows = list(observations(REFERENCE_DATE))
        self.assertEqual(rows, list(observations(REFERENCE_DATE)))
        self.assertEqual(seed._populate(REFERENCE_DATE, rows), "created")
        self.assertEqual(seed._populate(REFERENCE_DATE, rows), "verified")
        self.assertEqual(User.objects.count(), 7)
        self.assertEqual(ProcedureLog.objects.count(), len(rows))
        self.assertEqual(DocumentationLog.objects.count(), len(rows))
        for record in ProcedureLog.objects.select_related("officer__profile"):
            self.assertEqual(record.clinical_domain, record.officer.profile.department)
            self.assertEqual(record.facility, record.officer.profile.assigned_facility)
            self.assertTrue(record.patient_ref.startswith("REF2-"))
            self.assertEqual(record.doc_logs.get().officer_id, record.officer_id)
        staff = User.objects.get(username="demo_fms_a")
        cohort = _kkm_hba1c_result(staff, REFERENCE_DATE)
        self.assertEqual((cohort["numerator"], cohort["denominator"]), (2, 11))
        self.assertEqual(len(cohort["pending_cohort"]), 1)
        result = bernoulli_cusum(r["is_failure"] for r in cohort["evaluated_cohort"])
        self.assertTrue(result.steps[8].alert_triggered)
        self.assertEqual(result.steps[9].cusum_before, 0)
        for name, score in (("demo_fms_a", 18.2), ("demo_fms_b", 100.0),
                            ("demo_fms_empty", None), ("demo_fms_ineligible", None),
                            ("demo_cts", None)):
            modules = get_module_scores(User.objects.get(username=name), REFERENCE_DATE)
            self.assertEqual(modules["by_key"]["clinical_delivery"]["score"], score)

    def test_collision_aborts_without_adoption(self):
        user = User.objects.create_user("demo_fms_a", email="other@example.invalid")
        with self.assertRaises(CommandError):
            seed._populate(REFERENCE_DATE, list(observations(REFERENCE_DATE)))
        user.refresh_from_db()
        self.assertEqual(user.email, "other@example.invalid")
        self.assertFalse(ProcedureLog.objects.exists())
