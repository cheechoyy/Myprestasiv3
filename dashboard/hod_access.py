"""HOD-only scope. Directory metadata never grants access to a user."""
from collections import Counter
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.http import Http404

from .models import UserProfile
from .mock_data import clinic_directory


def _placement(value):
    return (value and value == value.strip()
            and value.casefold() not in {'all states', 'all clinics', 'unassigned'})


def authorized_staff(actor):
    profile = getattr(actor, 'profile', None)
    if (not actor.is_authenticated or not actor.is_active or not profile
            or profile.role != 'HOD' or profile.department not in dict(UserProfile.DEPT_CHOICES)
            or profile.hod_scope not in {'FACILITY', 'STATE', 'NATIONAL'}):
        raise PermissionDenied

    staff = User.objects.filter(is_active=True, profile__role='STAFF',
                                profile__department=profile.department)
    if profile.hod_scope in {'FACILITY', 'STATE'}:
        if not _placement(profile.assigned_state):
            raise PermissionDenied
        staff = staff.filter(profile__assigned_state=profile.assigned_state)
    if profile.hod_scope == 'FACILITY':
        if not _placement(profile.assigned_facility):
            raise PermissionDenied
        staff = staff.filter(profile__assigned_facility=profile.assigned_facility)
    return staff


def _build_hod_staff_picker(staff):
    by_label = {}
    users = staff.select_related('profile').order_by('first_name', 'last_name', 'username')
    names = Counter(user.get_full_name() or user.username for user in users)
    for user in users:
        name = user.get_full_name() or user.username
        label = f"Dr. {name}"
        if names[name] > 1:
            label = f"Dr. {name} [{user.username}]"
        if label in by_label:
            raise Http404
        by_label[label] = user
    return list(by_label), by_label


def _parameter(data, key):
    if key not in data:
        return None
    if len(data.getlist(key)) != 1 or not data[key].strip():
        raise Http404
    return data[key]


class HODAccess:
    """Resolve once before dispatch, including POSTs to a filtered page."""

    def __init__(self, request):
        staff = authorized_staff(request.user)
        profile = request.user.profile
        state = _parameter(request.GET, 'state')
        clinic = _parameter(request.GET, 'clinic')
        self.facility_locked = profile.hod_scope == 'FACILITY'
        if profile.hod_scope != 'NATIONAL' and state not in (None, 'All States', profile.assigned_state):
            raise Http404
        if self.facility_locked and clinic not in (None, 'All Clinics', profile.assigned_facility):
            raise Http404
        if state and state != 'All States':
            staff = staff.filter(profile__assigned_state=state)
        if clinic and clinic != 'All Clinics':
            staff = staff.filter(profile__assigned_facility=clinic)
        self.state = (state or 'All States') if profile.hod_scope == 'NATIONAL' else profile.assigned_state
        self.clinic = profile.assigned_facility if self.facility_locked else (clinic or 'All Clinics')
        self.picker = _build_hod_staff_picker(staff)
        labels, by_label = self.picker
        if not labels:
            # Known empty sites are valid filters. Never retry without the filter.
            sites = self.sites(clinic_directory()[0])
            if profile.hod_scope == 'NATIONAL' and state and state != 'All States' and not sites:
                raise Http404
            if not self.facility_locked and clinic and clinic != 'All Clinics':
                if not any(site['name'] == clinic for site in sites):
                    raise Http404

        officer = _parameter(request.GET, 'officer')
        self.label = labels[0] if labels else None
        if officer is not None:
            matches = [label for label, user in by_label.items() if officer in (label, user.username)]
            if len(matches) != 1:
                raise Http404
            self.label = matches[0]
            staff = staff.filter(pk=by_label[self.label].pk)
        self.selected = by_label.get(self.label)
        self.post = request.POST
        username = _parameter(self.post, 'target_username')
        if username is not None:
            target = next((user for user in by_label.values() if user.username == username), None)
            if target is None or (officer is not None and target != self.selected):
                raise Http404
            staff = staff.filter(pk=target.pk)
        self.targets = staff

    def sites(self, clinics):
        return [site for site in clinics if self.state in ('All States', site['state'])
                and (not self.facility_locked or self.clinic == site['name'])]

    def recipient(self):
        username = self.post.get('target_username')
        user = self.targets.first() if username else None
        if not user or user.username != username:
            raise Http404
        return user

    def record(self, model, field, owner='officer'):
        raw = _parameter(self.post, field)
        if not raw or len(raw) > 19 or not raw.isascii() or not raw.isdecimal():
            raise Http404
        pk = int(raw)
        if not 0 < pk < 2 ** 63:
            raise Http404
        obj = model.objects.filter(pk=pk, **{owner + '__in': self.targets}).first()
        if obj is None:
            raise Http404
        return obj


def hod_required(view):
    @login_required(login_url='/login/')
    @wraps(view)
    def guarded(request, *args, **kwargs):
        request.hod = HODAccess(request)
        return view(request, *args, **kwargs)
    return guarded
