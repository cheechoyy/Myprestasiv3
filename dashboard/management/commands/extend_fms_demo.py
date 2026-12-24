"""Add coverage for the ten modules to the dedicated synthetic database."""
from datetime import date, datetime, time, timedelta
from getpass import getpass

from django.contrib.auth.models import Group, User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from dashboard.fms_demo import DISPLAY_NAMES, REFERENCE_DATE, observations
from dashboard.models import (
    CPDClaim, DocumentationLog, EmotionalReflection, InnovationProject,
    MentorshipSession, MyPSQFeedback, PeerKudos, PolicyDeclaration,
    PolicyItemResponse, ProcedureLog, ProductivityLog, UserProfile,
)
from dashboard.privacy import hash_patient_ref
from .seed_fms_demo import validate_target


OWNER = 'FMS-DEMO-modules-v1'


def portal_accounts(marker, site, password):
    created = 0
    for name, role, department in (('hpu_admin', 'HPU_ADMIN', 'HQ'), ('dr_azlan', 'HOD', 'FMS')):
        email = f'{name}@example.invalid'
        existing = User.objects.filter(username=name).first()
        if existing:
            if not marker.user_set.filter(pk=existing.pk, email=email, profile__role=role,
                                          profile__department=department).exists():
                raise CommandError('Existing portal username collision. Account left untouched.')
            continue
        user = User(username=name, email=email, first_name=DISPLAY_NAMES[name][0], last_name=DISPLAY_NAMES[name][1])
        user.set_password(password)
        user.save(force_insert=True)
        profile = UserProfile(user=user, role=role, department=department)
        if role == 'HOD':
            profile.assigned_state = site.assigned_state
            profile.assigned_facility = site.assigned_facility
        profile.save(force_insert=True)
        user.groups.add(marker)
        created += 1
    return created


def clinic_records(staff, day):
    tokens = {}
    for index, (username, original) in enumerate(observations(day)):
        if username != 'demo_fms_a':
            continue
        key = original['patient_ref']
        if key not in tokens:
            tokens[key] = hash_patient_ref(f'DEMOONLYMAIL{len(tokens) + 1}')
        log = ProcedureLog.objects.create(officer=staff, **{**original, 'patient_ref': tokens[key]})
        encounter = timezone.make_aware(datetime.combine(log.procedure_date, time(9)))
        mode = index % 3
        delay = (0, 2, 6)[mode]
        DocumentationLog.objects.create(
            officer=staff, procedure=log, patient_id=log.patient_ref,
            encounter_at=encounter, encounter_type='Synthetic mock',
            is_completed=bool(mode), is_ontime=delay <= 4, delay_hours=delay,
            completed_at=encounter + timedelta(hours=delay) if mode else None,
        )


def module_records(staff, peer, hod, day, level):
    stamp = timezone.make_aware(datetime.combine(day, time(12)))
    for i, status in enumerate(('APPROVED', 'PENDING', 'REJECTED')):
        CPDClaim.objects.create(
            officer=staff, topic=f'Synthetic CPD {i + 1}', event_date=day - timedelta(days=i * 40),
            category=('CME Workshop', 'Seminar', 'CME Workshop')[i],
            kkm_domain=('NCD', 'MENTAL_HEALTH', 'WOMENS_HEALTH')[i], status=status,
            verified_by=hod if status != 'PENDING' else None,
            verified_at=stamp if status != 'PENDING' else None,
        )
    if level != 1:
        previous = PolicyDeclaration.objects.create(officer=staff, year=day.year - 1,
                                                    is_verified=True, score_domain_a=60)
        PolicyDeclaration.objects.filter(pk=previous.pk).update(
            submitted_at=stamp.replace(year=day.year - 1, month=12, day=31))
    declaration = PolicyDeclaration.objects.create(officer=staff, year=day.year, is_verified=level == 3)
    PolicyDeclaration.objects.filter(pk=declaration.pk).update(submitted_at=stamp)
    for i in range(1, 21):
        ok = i <= level * 6
        PolicyItemResponse.objects.create(declaration=declaration, question_number=i,
                                          is_compliant=ok, compliance_ratio=float(ok),
                                          selected_count=int(ok), max_count=1)
    for i in range(4):
        rating = min(5, level + i // 2)
        feedback = MyPSQFeedback.objects.create(
            doctor=staff, patient_category='Outpatient',
            **dict.fromkeys(('q1_general', 'q2_technical', 'q3_interpersonal', 'q4_communication',
                             'q5_financial', 'q6_time', 'q7_accessibility'), rating),
        )
        MyPSQFeedback.objects.filter(pk=feedback.pk).update(created_at=stamp - timedelta(days=10 * i))
        date_recorded = day - timedelta(weeks=i)
        score = 40 + level * 15 - i * 3
        EmotionalReflection.objects.create(
            officer=staff, record_date=date_recorded, self_awareness_score=score,
            self_regulation_score=score - 4 if level != 1 else None,
            empathy_score=score + 4 if level != 1 else None,
            deescalation_score=score if level != 1 else None,
        )
        if peer:
            kudos = PeerKudos.objects.create(sender=peer, receiver=staff,
                                            category='Clinical Knowledge Sharing & CME', points=level * 3)
            PeerKudos.objects.filter(pk=kudos.pk).update(sent_at=stamp - timedelta(weeks=i))
        MentorshipSession.objects.create(
            mentor=staff, mentee_name='Synthetic participant', topic=f'Synthetic training {i + 1}',
            session_date=date_recorded, duration_hours=level,
            is_verified=i < level, verified_by=hod if i < level else None,
            verified_at=stamp if i < level else None,
        )
    for i in range(35):
        ProductivityLog.objects.create(
            officer=staff, record_date=day - timedelta(days=i),
            patients_cleared=23 + level * 5 + (34 - i) // 5 + i % 3,
            avg_consult_minutes=18 - 2 * level + i % 3,
        )
    for i, contribution in enumerate(('Lead', 'Supporting')):
        multiplier = (5, 2)[i]
        project = InnovationProject.objects.create(
            officer=staff, project_title=f'Synthetic innovation {i + 1}', description='Local synthetic fixture',
            innovation_type=('Technology Adoption', 'Research')[i],
            contribution_level=contribution, base_points=float(level * 2),
            multiplier=multiplier, final_points=level * 2 * multiplier,
            is_verified=i == 0, verified_by=hod if i == 0 else None,
            verified_at=stamp if i == 0 else None,
        )
        InnovationProject.objects.filter(pk=project.pk).update(submitted_at=stamp - timedelta(days=10 * i))


@transaction.atomic
def extend_dataset(day, password):
    baseline = Group.objects.filter(name=f'FMS-DEMO-v1-{REFERENCE_DATE}').first()
    if baseline is None:
        raise CommandError('Synthetic baseline marker is missing.')
    original = {user.username: user for user in baseline.user_set.select_related('profile')}
    names = ('demo_fms_a', 'demo_fms_b', 'demo_hod_a', 'demo_hod_b')
    if any(name not in original or original[name].email != f'{name}@example.invalid' for name in names):
        raise CommandError('Synthetic baseline accounts could not be verified.')
    staff_a, staff_b, hod_a, hod_b = (original[name] for name in names)
    for user, role in ((staff_a, 'STAFF'), (staff_b, 'STAFF'), (hod_a, 'HOD'), (hod_b, 'HOD')):
        if user.profile.role != role or user.profile.department != 'FMS':
            raise CommandError('Unexpected synthetic account profile.')

    marker = Group.objects.filter(name=OWNER).first()
    if marker:
        if not marker.user_set.filter(username='dr_mail', email='dr_mail@example.invalid').exists():
            raise CommandError('Dataset marker does not match the synthetic account.')
        created = portal_accounts(marker, staff_a.profile, password)
        return 'portal accounts added' if created else 'already present'

    if User.objects.filter(username='dr_mail').exists():
        raise CommandError('Existing username collision. Account left untouched.')
    # The dedicated profile and marker are validated by the command before entering this transaction.
    staff = User(username='dr_mail', email='dr_mail@example.invalid', first_name=DISPLAY_NAMES['dr_mail'][0], last_name=DISPLAY_NAMES['dr_mail'][1])
    staff.set_password(password)
    staff.save(force_insert=True)
    site = staff_a.profile
    UserProfile.objects.create(user=staff, role='STAFF', department='FMS',
                               assigned_state=site.assigned_state, assigned_facility=site.assigned_facility)
    marker = Group.objects.create(name=OWNER)
    staff.groups.add(marker)
    portal_accounts(marker, site, password)
    clinic_records(staff, day)
    for user, peer, hod, level in ((staff, staff_a, hod_a, 3), (staff_a, staff, hod_a, 2),
                                   (staff_b, None, hod_b, 1)):
        module_records(user, peer, hod, day, level)
    return 'created'


class Command(BaseCommand):
    help = 'Extend the existing local synthetic FMS dataset with ten-module coverage.'
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument('--as-of', type=date.fromisoformat, default=timezone.localdate())

    def handle(self, *args, **options):
        validate_target()
        password = getpass('Password for new synthetic portal accounts: ')
        if not password:
            raise CommandError('A synthetic account password is required.')
        self.stdout.write('Synthetic module dataset ' + extend_dataset(options['as_of'], password))
