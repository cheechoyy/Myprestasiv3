"""Create the synthetic sample once, or verify a previous run without updates."""
from datetime import date, datetime, time
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.management.base import BaseCommand, CommandError
from django.db import connections, transaction
from django.utils import timezone

from config.mock_storage import check_tree
from dashboard.fms_demo import DISPLAY_NAMES, ACCOUNTS, REFERENCE_DATE, observations
from dashboard.mock_data import DEMO_SITES, directory_source
from dashboard.models import DocumentationLog, ProcedureLog, UserProfile


ALIAS = "default"
ENGINE = "django.db.backends.sqlite3"


def validate_target():
    if settings.SETTINGS_MODULE != "config.settings_mock" or directory_source() != "synthetic":
        raise CommandError("Only config.settings_mock is permitted.")

    root = Path(__file__).resolve().parents[3]
    storage = root / ".local-dev"
    database = storage / "db.mock.sqlite3"
    if (settings.BASE_DIR != root or settings.MEDIA_ROOT != storage / "media"
            or settings.STATIC_ROOT != storage / "staticfiles"
            or settings.DATABASE_ROUTERS or set(settings.DATABASES) != {ALIAS}
            or set(connections) != {ALIAS}):
        raise CommandError("Unexpected storage, database aliases or routers.")
    connection = connections[ALIAS]
    for config in (settings.DATABASES[ALIAS], connection.settings_dict):
        if (config["ENGINE"] != ENGINE or Path(config["NAME"]) != database
                or config.get("OPTIONS")):
            raise CommandError("Expected the dedicated mock SQLite database.")
    if connection.vendor != "sqlite" or connection.connection is not None:
        raise CommandError("Expected a fresh SQLite connection.")
    if not storage.is_dir():
        raise CommandError("Initialise the private mock directory first.")
    check_tree(storage)
    marker = storage / ".fms-demo-v1"
    if not marker.is_file() or marker.stat().st_size != 0:
        raise CommandError("Missing or invalid mock workspace marker.")
    if not database.is_file() or database.resolve(strict=True) != database:
        raise CommandError("Migrate the dedicated mock database first.")


def _populate(anchor, rows):
    users = User.objects.using(ALIAS)
    groups = Group.objects.using(ALIAS)
    profiles = UserProfile.objects.using(ALIAS)
    procedures = ProcedureLog.objects.using(ALIAS)
    notes = DocumentationLog.objects.using(ALIAS)
    ownership = groups.filter(name=f"FMS-DEMO-v1-{anchor.isoformat()}").first()
    existing = ownership is not None
    if not existing:
        # Never adopt a populated workspace, even if names happen to match.
        if users.exists() or procedures.exists() or notes.exists():
            raise CommandError("Non-empty demo database or reference date collision.")
        ownership = groups.create(name=f"FMS-DEMO-v1-{anchor.isoformat()}")

    officers = {}
    for name, role, department, site, scope in ACCOUNTS:
        state, facility, *_ = DEMO_SITES[site]
        profile = dict(role=role, department=department, hod_scope=scope,
                       assigned_state=state, assigned_facility=facility)
        email = f"{name}@example.invalid"
        if existing:
            user = users.filter(username=name, email=email, groups=ownership,
                                is_staff=False, is_superuser=False).first()
            if user is None or not profiles.filter(user=user, **profile).exists():
                raise CommandError("Demo account collision or changed profile.")
        else:
            user = User(username=name, email=email, first_name=DISPLAY_NAMES[name][0], last_name=DISPLAY_NAMES[name][1])
            user.set_unusable_password()
            user.save(using=ALIAS, force_insert=True)
            profiles.create(user=user, **profile)
            User.groups.through.objects.using(ALIAS).create(user=user, group=ownership)
        officers[name] = user

    for name, fields in rows:
        officer = officers[name]
        token = fields["patient_ref"]
        if existing:
            records = procedures.filter(officer=officer, **fields)
            if records.count() != 1 or notes.filter(
                procedure=records.first(), officer=officer, patient_id=token
            ).count() != 1:
                raise CommandError("Demo records incomplete or changed. No repair performed.")
            continue
        procedure = procedures.create(officer=officer, **fields)
        encounter = timezone.make_aware(datetime.combine(fields["procedure_date"], time(9)))
        notes.create(officer=officer, procedure=procedure, patient_id=token,
                     encounter_at=encounter, encounter_type="Synthetic demo", is_completed=False)
    return "verified" if existing else "created"


class Command(BaseCommand):
    help = "Create or verify the local synthetic FMS sample only."
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--as-of", type=date.fromisoformat, default=REFERENCE_DATE)
        parser.add_argument("--dry-run", action="store_true", help="Plan only, no DB connection.")

    def handle(self, *args, **options):
        validate_target()
        anchor = options["as_of"]
        rows = list(observations(anchor))
        result = "plan"
        if not options["dry_run"]:
            with transaction.atomic(using=ALIAS):
                result = _populate(anchor, rows)
        self.stdout.write(f"Synthetic demo {result} as of {anchor}: "
                          f"{len(ACCOUNTS)} accounts, {len(rows)} procedures and notes each.")
