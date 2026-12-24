from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.contrib.auth.models import User
from datetime import date, timedelta, datetime
from textwrap import wrap
import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go
import folium
import random
import math
import re
import urllib.parse
import json
from django.core.exceptions import ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.core.validators import FileExtensionValidator
from django.db import transaction
from django.db.models import Avg, Q
from django.utils import timezone
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from .i18n import get_request_language, set_request_language, translate
from .performance_framework import PERFORMANCE_FRAMEWORK

# Import Data Simulasi (Mock Data)
from .mock_data import clinic_directory, directory_source
from .hod_access import hod_required

# Import Enjin Pengira Skor & Model Pangkalan Data MyPrestasi
from .services import (
    MODULE_ORDER,
    _kkm_hba1c_result,
    build_cpd_trajectory,
    get_fms_new_patient_registrations,
    get_fms_outcome_cusum,
    get_fms_patient_monitoring,
    build_department_kudos_leaderboard,
    calculate_cpd_points,
    calculate_pri_score,
    get_ei_wellness_profile,
    get_innovation_milestone_profile,
    get_mentorship_trajectory_profile,
    get_module_scores,
    get_mypsq_rolling_profile,
    get_productivity_ewma_profile,
    get_teamwork_recognition_profile,
)
from .privacy import hash_patient_ref, normalise_patient_identifier, patient_lookup_tokens

# Alias kekal untuk import sedia ada dan ujian legacy.
_hash_patient_ref = hash_patient_ref
from .models import (
    UserProfile, MyPSQFeedback, ProcedureLog, PolicyDeclaration,
    PolicyItemResponse, DocumentationLog, CPDClaim, ProductivityLog,
    InnovationProject, EmotionalReflection, PeerKudos, MentorshipSession,
    HODFeedback,
    CusumSnapshot, CusumEpisode,  # CUSUM Shadow Mode Models
    ClinicalExclusion, ClinicalJustification,
    CLINICAL_EXCLUSION_REASON_CHOICES, CLINICAL_JUSTIFICATION_REVIEW_CHOICES,
    KKM_CORE_DOMAINS, KKM_DOMAIN_CHOICES,
)


def _ui_message(request, english, malay):
    """Choose a bilingual message without translating dynamic values."""

    return malay if get_request_language(request) == 'ms' else english


def landing_page_view(request):
    """
    Paparan Landing Page Awam (Tema Merah Pastel)
    """
    # Jika pengguna sudah log masuk, terus bawa ke portal masing-masing.
    if request.user.is_authenticated:
        role = getattr(getattr(request.user, 'profile', None), 'role', '')
        if request.user.is_superuser or role == 'HPU_ADMIN':
            return redirect('hpu_dashboard')
        if role == 'STAFF':
            return redirect('staff_dashboard')
        if role == 'AUDITOR':
            return redirect('audit_dashboard')
        return redirect('hod_dashboard')

    if request.session.get('role') == 'staff':
        return redirect('staff_dashboard')

    return render(request, 'dashboard/landing.html')

# --- 2. LOGIK PENGURUSAN AKSES (LOGIN/LOGOUT DENGAN ROLE) ---
def home_redirect(request):
    return redirect('login')


def set_language_view(request):
    """Persist the public/global language choice and return to the same page.

    The endpoint accepts both GET (compact public switcher) and POST (settings
    forms).  The next URL is validated to prevent an open redirect.
    """

    requested = request.POST.get('language') or request.GET.get('language')
    set_request_language(request, requested)
    next_url = (
        request.POST.get('next')
        or request.GET.get('next')
        or request.META.get('HTTP_REFERER')
    )
    if not next_url or not url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        next_url = reverse('home')

    # The page reload itself confirms the change.  Avoid carrying a message
    # from an anonymous/public switch into the next login screen.
    return redirect(next_url)


def login_view(request):
    # Jika sudah log masuk, hantar ke portal masing-masing
    if request.user.is_authenticated:
        if request.user.is_superuser or getattr(request.user.profile, 'role', '') == 'HPU_ADMIN':
            return redirect('hpu_dashboard') # Portal Dev / Tech
        elif request.user.profile.role == 'HOD':
            return redirect('hod_dashboard') # Portal HOD
        elif request.user.profile.role == 'STAFF':
            return redirect('staff_dashboard') # Portal Staff
        elif request.user.profile.role == 'AUDITOR':
            return redirect('audit_dashboard') # Portal Audit

    if request.method == 'POST':
        user_ic = request.POST.get('username', '').strip()
        user_pass = request.POST.get('password', '').strip()

        # Sistem Django Auth akan menyemak di dalam db.sqlite3
        user = authenticate(request, username=user_ic, password=user_pass)
        
        if user is not None:
            login(request, user)
            
            # PENGHALAAN AUTOMATIK BERDASARKAN ROLE
            if user.is_superuser or getattr(user.profile, 'role', '') == 'HPU_ADMIN':
                request.session['role'] = 'admin_hpu'
                return redirect('hpu_dashboard')
                
            elif user.profile.role == 'HOD':
                request.session['role'] = 'admin'
                return redirect('hod_dashboard')
                
            elif user.profile.role == 'STAFF':
                request.session['role'] = 'staff'
                request.session['staff_dept'] = user.profile.department
                return redirect('staff_dashboard')

            elif user.profile.role == 'AUDITOR':
                request.session['role'] = 'auditor'
                return redirect('audit_dashboard')

        else:
            messages.error(
                request,
                f"❌ {translate('Invalid user ID or password.', get_request_language(request))}",
            )

    return render(request, 'dashboard/login.html')

# Pastikan 'def' rapat ke dinding kiri!
def logout_view(request):
    # Kekalkan pilihan bahasa selepas logout; Django logout memadam session.
    language = get_request_language(request)
    logout(request)
    set_request_language(request, language)
    # Buang role dari session apabila log keluar
    if 'role' in request.session:
        del request.session['role']
    return redirect('login')

def register_view(request):
    """
    Paparan Pendaftaran Pengguna Baharu.
    Secara lalai (default), pengguna baru akan didaftarkan sebagai STAFF.
    Admin HPU boleh menukar role mereka di HPU Dashboard nanti.
    """
    # Jika sudah log masuk, tendang ke home
    if request.user.is_authenticated:
        return redirect('landing_page')

    if request.method == 'POST':
        user_ic = request.POST.get('username', '').strip() # Guna IC/ID sebagai username
        email = request.POST.get('email', '').strip()
        first_name = request.POST.get('first_name', '').strip()
        last_name = request.POST.get('last_name', '').strip()
        department = request.POST.get('department', 'FMS')
        password = request.POST.get('password', '')
        confirm_password = request.POST.get('confirm_password', '')

        # Validasi asas
        if password != confirm_password:
            messages.error(
                request,
                f"❌ {translate('Passwords do not match!', get_request_language(request))}",
            )
            return redirect('register')

        if User.objects.filter(username=user_ic).exists():
            messages.error(
                request,
                f"❌ {translate('User ID or IC Number is already registered.', get_request_language(request))}",
            )
            return redirect('register')

        # 1. Cipta Akaun User (Bawaan Django)
        new_user = User.objects.create_user(username=user_ic, email=email, password=password)
        new_user.first_name = first_name
        new_user.last_name = last_name
        new_user.save()

        # 2. Cipta UserProfile dan sambungkan dengan DB MyPrestasi (Set as STAFF default)
        UserProfile.objects.create(
            user=new_user, 
            role='STAFF', 
            department=department
        )

        messages.success(
            request,
            f"✅ {translate('Registration successful! Your account has been registered as Staff. Please login.', get_request_language(request))}",
        )
        return redirect('login')

    return render(request, 'dashboard/register.html')


def _hod_scope_label(hod_scope, hod_state=None, hod_facility=None):
    """Label skop HOD sebenar tanpa nama fasiliti rekaan."""
    if hod_scope == 'FACILITY' and hod_facility:
        return hod_facility
    if hod_scope == 'STATE' and hod_state:
        return f'{hod_state} (State)'
    return 'All Facilities'



def _mean_score(values):
    """Purata nilai skor yang sah; None jika tiada nilai."""
    valid = [float(value) for value in values if value is not None]
    return round(sum(valid) / len(valid), 1) if valid else None


def _hod_pending_validation_count(staff_users):
    """Bilangan item belum disahkan untuk staf dalam skop HOD."""
    staff_ids = [staff.id for staff in staff_users]
    if not staff_ids:
        return 0
    return (
        ProcedureLog.objects.filter(
            officer_id__in=staff_ids, is_verified=False
        ).count()
        + CPDClaim.objects.filter(
            officer_id__in=staff_ids, status='PENDING'
        ).count()
        + PolicyDeclaration.objects.filter(
            officer_id__in=staff_ids, is_verified=False
        ).count()
        + MentorshipSession.objects.filter(
            mentor_id__in=staff_ids,
            participant_role='mentor',
            is_verified=False,
        ).count()
    )


def _hod_cusum_alerts(staff_users):
    """Snapshot CUSUM dokumentasi yang masih mempunyai alert aktif."""
    return list(
        CusumSnapshot.objects.filter(
            module='documentation',
            officer__in=staff_users,
            alert_count__gt=0,
        ).select_related('officer')
    )


def _hod_tier_label(score):
    if score is None:
        return 'No Data'
    if score >= 85:
        return 'Tier 1'
    if score >= 70:
        return 'Tier 2'
    return 'Tier 3'


def _build_hod_10_module_alerts(target_user):
    """Status pengesahan HOD & isyarat intervensi merangkumi semua 10 modul bagi pegawai dipilih."""
    alerts = {}
    if not target_user:
        return alerts, {'Clinical': 0, 'Operational': 0, 'Interpersonal': 0}

    scores_payload = get_module_scores(target_user)
    mod_map = {m['key']: m for m in scores_payload.get('modules', [])}

    # 1. Clinical Delivery (Pending ProcedureLog + CUSUM Drift / <70%)
    pending_proc_cnt = ProcedureLog.objects.filter(
        officer=target_user, is_verified=False
    ).count()
    clin_mod = mod_map.get('clinical_delivery', {})
    clin_score = clin_mod.get('score')
    if pending_proc_cnt > 0:
        alerts['clinical_delivery'] = {
            'has_alert': True,
            'needs_action': True,
            'tier': 'WARN',
            'pill_text': f"{pending_proc_cnt} Pending",
        }
    elif clin_score is not None and clin_score < 70.0:
        alerts['clinical_delivery'] = {
            'has_alert': True,
            'needs_action': True,
            'tier': 'ALERT',
            'pill_text': f"{clin_score:.0f}% • <70%",
        }

    # 2. Documentation (Pending Sign-Off + CUSUM Shadow Watch/Alert + <70%)
    pending_doc_cnt = DocumentationLog.objects.filter(
        officer=target_user, is_completed=False
    ).count()
    doc_snap = CusumSnapshot.objects.filter(
        officer=target_user, module='documentation'
    ).first()
    doc_mod = mod_map.get('documentation', {})
    doc_score = doc_mod.get('score')
    if pending_doc_cnt > 0:
        alerts['documentation'] = {
            'has_alert': True,
            'needs_action': True,
            'tier': 'WARN',
            'pill_text': f"{pending_doc_cnt} Pending",
        }
    elif doc_snap and doc_snap.state in ('WATCH', 'ALERT'):
        alerts['documentation'] = {
            'has_alert': True,
            'needs_action': True,
            'tier': 'ALERT' if doc_snap.state == 'ALERT' else 'WARN',
            'pill_text': f"CUSUM {doc_snap.get_state_display()}",
        }
    elif doc_score is not None and doc_score < 70.0:
        alerts['documentation'] = {
            'has_alert': True,
            'needs_action': True,
            'tier': 'ALERT',
            'pill_text': f"{doc_score:.0f}% • <70%",
        }

    # 3. Adherence to Policies (Unverified Declaration + <70%)
    latest_decl = PolicyDeclaration.objects.filter(
        officer=target_user
    ).order_by('-submitted_at').first()
    pol_mod = mod_map.get('policies', {})
    pol_score = pol_mod.get('score')
    if latest_decl and not latest_decl.is_verified:
        alerts['policies'] = {
            'has_alert': True,
            'needs_action': True,
            'tier': 'WARN',
            'pill_text': '1 Pending',
        }
    elif pol_score is not None and pol_score < 70.0:
        alerts['policies'] = {
            'has_alert': True,
            'needs_action': True,
            'tier': 'ALERT',
            'pill_text': f"{pol_score:.0f}% • <70%",
        }

    # 4. Knowledge & Competency / CPD (Pending Claims + <70%)
    pending_cpd_cnt = CPDClaim.objects.filter(
        officer=target_user, status='PENDING'
    ).count()
    cpd_mod = mod_map.get('cpd', {})
    cpd_score = cpd_mod.get('score')
    if pending_cpd_cnt > 0:
        alerts['cpd'] = {
            'has_alert': True,
            'needs_action': True,
            'tier': 'WARN',
            'pill_text': f"{pending_cpd_cnt} Pending",
        }
    elif cpd_score is not None and cpd_score < 70.0:
        alerts['cpd'] = {
            'has_alert': True,
            'needs_action': True,
            'tier': 'ALERT',
            'pill_text': f"{cpd_score:.0f}% • <70%",
        }

    # 5. Productivity (EWMA Watch/Alert + <70%)
    ewma_prof = get_productivity_ewma_profile(target_user, window_days=30)
    prod_mod = mod_map.get('productivity', {})
    prod_score = prod_mod.get('score')
    if ewma_prof.get('status') in ('WATCH', 'ALERT'):
        alerts['productivity'] = {
            'has_alert': True,
            'needs_action': True,
            'tier': 'ALERT' if ewma_prof['status'] == 'ALERT' else 'WARN',
            'pill_text': ewma_prof.get('badge_label', 'EWMA Alert'),
        }
    elif prod_score is not None and prod_score < 70.0:
        alerts['productivity'] = {
            'has_alert': True,
            'needs_action': True,
            'tier': 'ALERT',
            'pill_text': f"{prod_score:.0f}% • <70%",
        }

    # 6. Innovation (Pending Verification Projects + <70%)
    pending_innov_cnt = InnovationProject.objects.filter(
        officer=target_user, is_verified=False
    ).count()
    innov_mod = mod_map.get('innovation', {})
    innov_score = innov_mod.get('score')
    if pending_innov_cnt > 0:
        alerts['innovation'] = {
            'has_alert': True,
            'needs_action': True,
            'tier': 'WARN',
            'pill_text': f"{pending_innov_cnt} Pending",
        }
    elif innov_score is not None and innov_score < 70.0:
        alerts['innovation'] = {
            'has_alert': True,
            'needs_action': True,
            'tier': 'ALERT',
            'pill_text': f"{innov_score:.0f}% • <70%",
        }

    # 7. Patient Satisfaction / MyPSQ (<80% Target Jabatan)
    mypsq_prof = get_mypsq_rolling_profile(target_user, window_days=90, target_pct=80.0)
    if mypsq_prof.get('has_data') and mypsq_prof.get('score_pct', 100) < 80.0:
        pct_val = int(round(mypsq_prof['score_pct']))
        alerts['mypsq'] = {
            'has_alert': True,
            'needs_action': True,
            'tier': 'ALERT' if pct_val < 70 else 'WARN',
            'pill_text': f"{pct_val}% • <80%",
        }

    # 8. Stress Management / EI (Watch/Alert Surveillance)
    ei_prof = get_ei_wellness_profile(target_user, window_days=365)
    if ei_prof.get('status') in ('WATCH', 'ALERT'):
        alerts['emotional_intelligence'] = {
            'has_alert': True,
            'needs_action': True,
            'tier': 'ALERT' if ei_prof['status'] == 'ALERT' else 'WARN',
            'pill_text': ei_prof.get('badge_label', 'EI Alert'),
        }

    # 9. Teamwork & Collaboration (<70% Attainment)
    team_prof = get_teamwork_recognition_profile(target_user, window_days=365)
    if team_prof.get('has_data') and team_prof.get('attainment_pct', 100) < 70:
        alerts['teamwork'] = {
            'has_alert': True,
            'needs_action': True,
            'tier': 'WARN',
            'pill_text': f"{team_prof['attainment_pct']}% • <70%",
        }

    # 10. Training & Mentorship (Pending Verification Sessions + <70%)
    pending_mentor_cnt = MentorshipSession.objects.filter(
        mentor=target_user, participant_role='mentor', is_verified=False
    ).count()
    mentor_mod = mod_map.get('mentorship', {})
    mentor_score = mentor_mod.get('score')
    if pending_mentor_cnt > 0:
        alerts['mentorship'] = {
            'has_alert': True,
            'needs_action': True,
            'tier': 'WARN',
            'pill_text': f"{pending_mentor_cnt} Pending",
        }
    elif mentor_score is not None and mentor_score < 70.0:
        alerts['mentorship'] = {
            'has_alert': True,
            'needs_action': True,
            'tier': 'ALERT',
            'pill_text': f"{mentor_score:.0f}% • <70%",
        }

    pillar_counts = {
        'Clinical': sum(
            1 for k in ('clinical_delivery', 'documentation', 'policies', 'cpd')
            if alerts.get(k, {}).get('needs_action')
        ),
        'Operational': sum(
            1 for k in ('productivity', 'innovation')
            if alerts.get(k, {}).get('needs_action')
        ),
        'Interpersonal': sum(
            1 for k in ('mypsq', 'emotional_intelligence', 'teamwork', 'mentorship')
            if alerts.get(k, {}).get('needs_action')
        ),
    }
    return alerts, pillar_counts


def _build_hod_module_scorecards(staff_users, labels_by_user_id=None):
    """Agregasi 10 modul untuk semua staf HOD.

    Clinical Delivery di-pool menggunakan numerator/denominator sebenar.
    Modul lain menggunakan purata skor scorable sahaja; NO_DATA tidak
    dianggap sebagai sifar. ``labels_by_user_id`` membolehkan picker dan
    ringkasan menggunakan label yang sama (termasuk disambiguasi username).
    """
    labels_by_user_id = labels_by_user_id or {}
    buckets = {
        key: {
            'key': key,
            'label': label,
            'scores': [],
            'numerator': 0.0,
            'denominator': 0,
            'has_records': False,
            'pending': False,
            'low_count': 0,
            'pending_staff_count': 0,
        }
        for key, label in MODULE_ORDER
    }
    summaries = []

    for staff in staff_users:
        result = get_module_scores(staff)
        module_scores = {
            module['key']: module['score'] for module in result['modules']
        }
        full_name = f"{staff.first_name} {staff.last_name}".strip()
        display_name = full_name or staff.username
        module_average = _mean_score(module_scores.values())
        clinical_score = _mean_score([
            module_scores.get('clinical_delivery'),
            module_scores.get('documentation'),
            module_scores.get('cpd'),
            module_scores.get('policies'),
        ])
        operational_score = _mean_score([
            module_scores.get('productivity'),
            module_scores.get('innovation'),
        ])
        interpersonal_score = _mean_score([
            module_scores.get('mypsq'),
            module_scores.get('emotional_intelligence'),
            module_scores.get('teamwork'),
            module_scores.get('mentorship'),
        ])
        summary = {
            'username': staff.username,
            'name': f"Dr. {display_name}",
            'label': (
                labels_by_user_id.get(staff.id)
                or f"Dr. {display_name}"
            ),
            'module_average': module_average,
            'tier': _hod_tier_label(module_average),
            'clinical_score': clinical_score,
            'operational_score': operational_score,
            'interpersonal_score': interpersonal_score,
            'module_scores': module_scores,
            'scorable_modules': sum(
                1 for value in module_scores.values() if value is not None
            ),
        }
        summaries.append(summary)

        for module in result['modules']:
            bucket = buckets.get(module['key'])
            if bucket is None:
                continue
            bucket['has_records'] = (
                bucket['has_records'] or module['has_records']
            )
            if module['status'] in ('PENDING_VERIFICATION', 'PROVISIONAL'):
                bucket['pending'] = True
                bucket['pending_staff_count'] += 1
            if module['key'] == 'clinical_delivery':
                bucket['denominator'] += int(module['denominator'] or 0)
                if isinstance(module['raw_value'], (int, float)):
                    bucket['numerator'] += float(module['raw_value'])
            if module['score'] is not None:
                score_val = float(module['score'])
                bucket['scores'].append(score_val)
                if score_val < 70.0:
                    bucket['low_count'] += 1

    hod_card_meta = {
        'clinical_delivery': ('CLINICAL', 'cts_module', 'Skills', 'Audit Klinikal ➔'),
        'skills': ('CLINICAL', 'cts_module', 'Skills', 'Audit Klinikal ➔'),
        'documentation': ('CLINICAL', 'cts_module', 'Documentation', 'Audit SLA ➔'),
        'cpd': ('CLINICAL', 'cts_module', 'Knowledge', 'Semak CPD ➔'),
        'knowledge': ('CLINICAL', 'cts_module', 'Knowledge', 'Semak CPD ➔'),
        'policies': ('CLINICAL', 'cts_module', 'Policies', 'Audit Polisi ➔'),
        'productivity': ('OPERATIONAL', 'operational_module', 'Productivity', 'Semak EWMA ➔'),
        'innovation': ('OPERATIONAL', 'operational_module', 'Innovation', 'Sah Inovasi ➔'),
        'mypsq': ('INTERPERSONAL', 'interpersonal_module', 'Patient', 'Lihat MyPSQ ➔'),
        'patient': ('INTERPERSONAL', 'interpersonal_module', 'Patient', 'Lihat MyPSQ ➔'),
        'emotional_intelligence': ('INTERPERSONAL', 'interpersonal_module', 'EI', 'Pantau EI ➔'),
        'ei': ('INTERPERSONAL', 'interpersonal_module', 'EI', 'Pantau EI ➔'),
        'teamwork': ('INTERPERSONAL', 'interpersonal_module', 'Teamwork', 'Lihat Kudos ➔'),
        'mentorship': ('INTERPERSONAL', 'interpersonal_module', 'Mentorship', 'Sah Latihan ➔'),
    }
    hod_card_fallback = ('MODULE', 'cts_module', 'Skills', 'Buka ➔')
    total_cohort_staff = len(staff_users)

    cards = []
    for key, label in MODULE_ORDER:
        bucket = buckets[key]
        pillar, url_name, tab_name, cta = hod_card_meta.get(
            key, hod_card_fallback
        )
        if not url_name:
            pillar, url_name, tab_name, cta = hod_card_fallback
        low_count = bucket['low_count']
        pending_staff_count = bucket['pending_staff_count']

        if key == 'clinical_delivery' and bucket['denominator']:
            score = round(
                (bucket['numerator'] / bucket['denominator']) * 100.0,
                1,
            )
            n = bucket['denominator']
        else:
            score = _mean_score(bucket['scores'])
            n = len(bucket['scores'])

        if score is None:
            status = (
                'PENDING_VERIFICATION'
                if bucket['pending'] else 'NO_DATA'
            )
            display = 'No Data'
        else:
            status = 'ZERO' if score == 0 else 'OK'
            display = f'{score:.1f}%'

        if total_cohort_staff == 0:
            tier = 'INFO'
            badge_label = 'Tiada Staf'
            hint = 'Tiada pegawai dalam skop fasiliti semasa.'
        elif score is None and status == 'PENDING_VERIFICATION':
            tier = 'INFO'
            badge_label = 'Menunggu Sah'
            hint = f"{pending_staff_count} staf mempunyai rekod menunggu pengesahan HOD."
        elif score is None:
            tier = 'WARN'
            badge_label = 'Tiada Rekod'
            hint = f"Belum ada rekod aktif daripada {total_cohort_staff} staf."
        elif score < 70.0:
            tier = 'ALERT'
            badge_label = 'Perlu Perhatian'
            if key == 'clinical_delivery':
                hint = f"{int(bucket['numerator'])}/{n} kes capai sasaran • {low_count} staf <70%."
            else:
                hint = f"{low_count} drpd {n} staf bawah 70% • Purata {score:.1f}%."
        elif low_count > 0:
            tier = 'WARN'
            badge_label = f"{low_count} Staf <70%"
            hint = f"Purata {score:.1f}%, namun {low_count} staf di bawah sasaran 70%."
        elif score < 80.0:
            tier = 'WARN'
            badge_label = 'Sederhana'
            unit_lbl = 'kes kohort' if key == 'clinical_delivery' else 'staf aktif'
            hint = f"Purata {score:.1f}% merentas {n} {unit_lbl} (Sasaran ≥80%)."
        else:
            tier = 'OK'
            badge_label = 'Optimal'
            unit_lbl = 'kes kohort' if key == 'clinical_delivery' else 'staf aktif'
            hint = f"Purata cemerlang merentas {n} {unit_lbl}."

        cards.append({
            'key': key,
            'label': label,
            'score': score,
            'display': display,
            'status': status,
            'n': n,
            'has_records': bucket['has_records'],
            'is_pooled': key == 'clinical_delivery',
            'pillar': pillar,
            'url_name': url_name,
            'tab_name': tab_name,
            'cta': cta,
            'tier': tier,
            'badge_label': badge_label,
            'hint': hint,
            'low_count': low_count,
            'pending_staff_count': pending_staff_count,
        })

    return cards, summaries


def _score_badge_html(score):
    """Lencana status berasaskan skor sebenar; tiada skor = No Data."""
    if score is None:
        return (
            '<span style="background:#f3edff;color:#6d3ec4;border:1px solid '
            '#e7dff2;padding:3px 8px;border-radius:12px;font-weight:800;'
            'font-size:10px;">No Data</span>'
        )
    if score >= 85:
        return (
            '<span style="background:#dcfce7;color:#15803d;border:1px solid '
            '#bbf7d0;padding:3px 8px;border-radius:12px;font-weight:800;'
            'font-size:10px;">Outstanding</span>'
        )
    if score >= 70:
        return (
            '<span style="background:#f3edff;color:#6d3ec4;border:1px solid '
            '#e7dff2;padding:3px 8px;border-radius:12px;font-weight:800;'
            'font-size:10px;">Good</span>'
        )
    return (
        '<span style="background:#fef3c7;color:#b45309;border:1px solid '
        '#fde68a;padding:3px 8px;border-radius:12px;font-weight:800;'
        'font-size:10px;">Needs Attention</span>'
    )


def _build_hod_staff_records(staff_users, labels_by_user_id=None):
    """Tukar senarai staf sebenar kepada baris jadual HOD.

    Semua nilai datang daripada ``get_module_scores`` melalui
    ``_build_hod_module_scorecards``. Tiada nama, gred atau markah rekaan.
    """
    staff_users = list(staff_users)
    users_by_username = {staff.username: staff for staff in staff_users}
    _, summaries = _build_hod_module_scorecards(
        staff_users,
        labels_by_user_id=labels_by_user_id,
    )

    records = []
    for summary in summaries:
        staff = users_by_username.get(summary['username'])
        profile = getattr(staff, 'profile', None) if staff else None
        department_label = (
            profile.get_department_display()
            if profile is not None
            else 'Unknown Department'
        )
        records.append({
            'name': summary['name'],
            'username': summary['username'],
            'label': summary['label'],
            'clinic': (
                getattr(profile, 'assigned_facility', None)
                if profile is not None else None
            ) or 'Unassigned',
            'state': (
                getattr(profile, 'assigned_state', None)
                if profile is not None else None
            ) or 'Unassigned',
            'department': department_label,
            'grade': department_label,
            'score': summary['module_average'],
            'tier': summary['tier'],
            'clinical_score': summary['clinical_score'],
            'operational_score': summary['operational_score'],
            'interpersonal_score': summary['interpersonal_score'],
            'module_scores': summary['module_scores'],
            'scorable_modules': summary['scorable_modules'],
            'status': _score_badge_html(summary['module_average']),
        })
    return records


# ---LOGIK ADMIN DASHBOARD ---
@hod_required
def hod_dashboard(request):

    from django.contrib.auth import update_session_auth_hash

    # 1. TAMBAH BARIS INI: Tangkap isyarat tab (Default: Dashboard)
    section = request.GET.get('section', 'Dashboard')
    
    # 2. TAMBAH BARIS INI: Logik untuk paparkan mesej berjaya bila butang Save ditekan
    if request.method == 'POST':
        form_type = request.POST.get('form_type')
        
        if form_type == 'settings':
            user = request.user
            # Kemas kini maklumat asas
            full_name = request.POST.get('full_name', '').strip()
            if full_name:
                parts = full_name.split(' ', 1)
                user.first_name = parts[0]
                user.last_name = parts[1] if len(parts) > 1 else ''
            
            user.email = request.POST.get('email', '').strip()
            user.profile.phone_number = request.POST.get('phone', '').strip()
            user.save()
            user.profile.save()

            # Proses Penukaran Kata Laluan
            new_pass = request.POST.get('new_pass', '')
            confirm_pass = request.POST.get('confirm_pass', '')
            
            if new_pass:
                if new_pass == confirm_pass:
                    user.set_password(new_pass)
                    user.save()
                    update_session_auth_hash(request, user) # Elak auto-logout
                    messages.success(
                        request,
                        f"✅ {translate('HOD Profile & Password successfully updated.', get_request_language(request))}",
                    )
                else:
                    messages.error(request, "❌ Passwords do not match!")
                    return redirect(request.path + '?section=Profile')
            else:
                messages.success(
                    request,
                    f"✅ {translate('HOD Profile settings successfully updated.', get_request_language(request))}",
                )
                
            return redirect(request.path + '?section=Profile')
        elif request.POST.get('form_type') == 'system_settings':
            # Simpan tetapan ke dalam Session Django. Nilai bahasa lama
            # (English (UK) / Bahasa Melayu) dinormalisasikan kepada en / ms.
            request.session['dark_mode'] = (request.POST.get('dark_mode') == 'on')
            if 'language' in request.POST:
                language = set_request_language(request, request.POST.get('language'))
            else:
                language = get_request_language(request)
            request.session['timezone'] = request.POST.get('timezone')

            messages.success(
                request,
                f"✅ {translate('System preferences successfully updated.', language)}",
            )
            return redirect(request.path + '?section=Settings')
        
    hod_scope = request.user.profile.hod_scope
    hod_state = request.user.profile.assigned_state
    hod_facility = request.user.profile.assigned_facility
    pilihan_negeri, pilihan_klinik = request.hod.state, request.hod.clinic
    clinics, centers = clinic_directory()
    klinik_dipaparkan = request.hod.sites(clinics)
    senarai_klinik = ['All Clinics'] + [site['name'] for site in klinik_dipaparkan]
    # Hantar maklumat skop ke template
    is_facility_locked = (hod_scope == 'FACILITY')
    is_state_locked = (hod_scope == 'STATE')

    # --- SATU SUMBER SKOR: get_module_scores() UNTUK SEMUA STAF HOD ---
    active_facilities = len(klinik_dipaparkan)
    dept = request.user.profile.department
    senarai_doktor, staff_by_label = request.hod.picker
    staff_users = list(staff_by_label.values())
    hod_module_scorecards, hod_staff_summaries = _build_hod_module_scorecards(
        staff_users,
        labels_by_user_id={
            staff.id: label for label, staff in staff_by_label.items()
        },
    )

    pilihan_doktor = request.hod.label
    selected_hod_staff = next(
        (
            summary for summary in hod_staff_summaries
            if summary['label'] == pilihan_doktor
        ),
        None,
    )

    sorted_summaries = sorted(
        hod_staff_summaries,
        key=lambda item: (
            item['module_average'] is not None,
            item['module_average'] or 0,
        ),
        reverse=True,
    )
    hod_officer_preview = sorted_summaries[:3]
    top_staff_summary = sorted_summaries[0] if sorted_summaries else None

    total_staff = len(staff_users)
    evaluations_completed = sum(
        summary['scorable_modules'] for summary in hod_staff_summaries
    )
    avg_performance_value = _mean_score(
        summary['module_average'] for summary in hod_staff_summaries
    )
    avg_performance = (
        int(round(avg_performance_value))
        if avg_performance_value is not None else None
    )
    fast_track_count = sum(
        1 for summary in hod_staff_summaries
        if summary['module_average'] is not None
        and summary['module_average'] >= 85
    )

    staff_ids = [staff.id for staff in staff_users]
    pending_validation_count = 0
    if staff_ids:
        pending_validation_count = (
            ProcedureLog.objects.filter(
                officer_id__in=staff_ids, is_verified=False
            ).count()
            + CPDClaim.objects.filter(
                officer_id__in=staff_ids, status='PENDING'
            ).count()
            + PolicyDeclaration.objects.filter(
                officer_id__in=staff_ids, is_verified=False
            ).count()
            + InnovationProject.objects.filter(
                officer_id__in=staff_ids, is_verified=False
            ).count()
            + MentorshipSession.objects.filter(
                mentor_id__in=staff_ids,
                participant_role='mentor',
                is_verified=False,
            ).count()
        )

    # A. Roster sebenar (tiada mock doctor dalam skop HOD).
    from django.urls import reverse

    clinical_url = reverse('cts_module')
    roster_rows = []
    for summary in sorted_summaries:
        officer_link = (
            f"{clinical_url}?officer={urllib.parse.quote(summary['label'])}"
            f"&clinic={urllib.parse.quote(pilihan_klinik or '')}"
            f"&state={urllib.parse.quote(pilihan_negeri or '')}"
            "&tab=Skills"
        )
        score_display = (
            summary['module_average']
            if summary['module_average'] is not None else 'No Data'
        )
        roster_rows.append({
            'Officer Name': (
                f"<a href='{officer_link}' style='color:#6d3ec4; "
                "font-weight:800; text-decoration:none;'>"
                f"{summary['name']}</a>"
            ),
            'Grade': 'UD43 (MO)',
            'Current Score': score_display,
            'Status': (
                "<span class='status-badge status-excellent'>"
                f"{summary['tier']}</span>"
            ),
        })
    if roster_rows:
        roster_html = pd.DataFrame(roster_rows).to_html(
            index=False, classes="roster-table", escape=False
        )
    else:
        roster_html = (
            "<div style='text-align:center; padding: 20px; color:#a3aed1;'>"
            "No officers found for this facility scope.</div>"
        )

    # Dapatkan nama dinamik untuk header
    hod_name = f"{request.user.first_name} {request.user.last_name}".strip() or request.user.username
    hod_facility_label = _hod_scope_label(hod_scope, hod_state, hod_facility)

    # B. CARTA BAR KPI JABATAN (DATA SEBENAR DARI get_module_scores)
    kpi_categories = ["Clinical Excellence", "CPD & Knowledge", "Doc Audit", "Policy Compliance"]
    kpi_targets = [85, 80, 90, 100]
    score_by_key = {
        card['key']: card['score'] for card in hod_module_scorecards
    }

    def _rounded_card_score(key):
        value = score_by_key.get(key)
        return int(round(value)) if value is not None else None

    actual_clinical = _rounded_card_score('clinical_delivery')
    actual_cpd = _rounded_card_score('cpd')
    actual_doc = _rounded_card_score('documentation')
    actual_policy = _rounded_card_score('policies')

    # Tapis pegawai berdasarkan klinik/fasiliti semasa HOD
    staff_for_kpi = staff_users

    # === CUSUM SHADOW MONITORING DATA (READ-ONLY SNAPSHOT) ===
    cusum_snapshots_qs = CusumSnapshot.objects.filter(
        module='documentation',
        officer__in=staff_for_kpi,
    ).select_related('officer').order_by('officer__first_name', 'officer__username')

    cusum_snapshots = []
    in_control_cnt = 0
    watch_cnt = 0
    alert_cnt = 0
    insufficient_cnt = 0

    for snap in cusum_snapshots_qs:
        st = snap.state
        if st == 'IN_CONTROL':
            in_control_cnt += 1
        elif st == 'WATCH':
            watch_cnt += 1
        elif st == 'ALERT':
            alert_cnt += 1
        else:
            insufficient_cnt += 1

        fname = f"Dr. {snap.officer.first_name} {snap.officer.last_name}".strip()
        disp_name = fname if fname != "Dr." else f"Dr. {snap.officer.username}"

        cusum_snapshots.append({
            'officer_name': disp_name,
            'username': snap.officer.username,
            'state': snap.state,
            'state_label': snap.get_state_display(),
            'cusum_value': snap.cusum_value,
            'alert_count': snap.alert_count,
            'observation_count': snap.observation_count,
            'skipped_count': snap.skipped_count,
            'last_event_at': snap.last_event_at,
            'last_alert_at': snap.last_alert_at,
            'computed_at': snap.computed_at,
        })

    cusum_summary = {
        'total': len(cusum_snapshots),
        'in_control': in_control_cnt,
        'watch': watch_cnt,
        'alert': alert_cnt,
        'insufficient_data': insufficient_cnt,
    }

    # Open episodes bagi tujuan audit alert
    cusum_open_episode_count = CusumEpisode.objects.filter(
        module='documentation',
        officer__in=staff_for_kpi,
        status='OPEN',
    ).count()

    cusum_alert_count = sum(1 for s in cusum_snapshots if s['alert_count'] > 0)
    top_alerts = [s for s in cusum_snapshots if s['alert_count'] > 0]
    top_alerts.sort(key=lambda x: x['last_alert_at'] or timezone.now() - timedelta(days=9999), reverse=True)
    cusum_top_alerts = top_alerts[:5]
    action_urgent_count = cusum_alert_count

    # === EWMA PRODUCTIVITY & BURNOUT SURVEILLANCE (HOD) ===
    ewma_snapshots = []
    ewma_in_control = 0
    ewma_watch = 0
    ewma_alert = 0
    ewma_no_data = 0
    for st_u in sorted(staff_for_kpi, key=lambda u: (u.first_name or '', u.username)):
        ep = get_productivity_ewma_profile(st_u)
        st_code = ep['status']
        if st_code == 'IN_CONTROL':
            ewma_in_control += 1
        elif st_code == 'WATCH':
            ewma_watch += 1
        elif st_code == 'ALERT':
            ewma_alert += 1
        else:
            ewma_no_data += 1

        fname_e = f"Dr. {st_u.first_name} {st_u.last_name}".strip()
        disp_e = fname_e if fname_e != "Dr." else f"Dr. {st_u.username}"
        ewma_snapshots.append({
            'officer_name': disp_e,
            'status': st_code,
            'badge_label': ep['badge_label'],
            'ewma_latest': ep['ewma_latest'],
            'lcl_latest': ep['lcl_latest'],
            'avg_consult': ep['avg_consult'],
            'observation_count': ep['observation_count'],
        })

    ewma_summary = {
        'total': len(ewma_snapshots),
        'in_control': ewma_in_control,
        'watch': ewma_watch,
        'alert': ewma_alert,
        'no_data': ewma_no_data,
    }
    kpi_actuals = [actual_clinical, actual_cpd, actual_doc, actual_policy]

    fig_kpi = go.Figure()
    fig_kpi.add_trace(go.Bar(
        x=kpi_categories, y=kpi_targets, name="Target KPI",
        marker=dict(color="#e7dff2", line=dict(color="#a577ff", width=1), cornerradius=8),
        text=[f"{v}%" for v in kpi_targets], textposition='auto',
        textfont=dict(color='#6d3ec4', size=11, family='Inter', weight='bold'),
        hovertemplate="<b>%{x}</b><br>Target: %{y}%<extra></extra>"
    ))
    fig_kpi.add_trace(go.Bar(
        x=kpi_categories, y=kpi_actuals, name="Actual Score",
        marker=dict(color="#6d3ec4", line=dict(color="#150a35", width=1), cornerradius=8),
        text=[f"{v}%" if v is not None else "No Data" for v in kpi_actuals], textposition='auto',
        textfont=dict(color='#ffffff', size=11, family='Inter', weight='bold'),
        hovertemplate="<b>%{x}</b><br>Actual: %{text}<extra></extra>"
    ))

    fig_kpi.update_layout(
        barmode='group', height=240,
        margin=dict(l=25, r=15, t=15, b=25), bargap=0.28, bargroupgap=0.12,
        paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1, font=dict(size=10, color='#150a35', family='Inter')),
        xaxis=dict(fixedrange=True, showgrid=False, tickfont=dict(size=9.5, color='#150a35', weight='bold', family='Inter')),
        yaxis=dict(fixedrange=True, showgrid=True, gridcolor='#e7dff2', range=[0, 110], tickfont=dict(size=9, color='#150a35'))
    )
    dept_kpi_html = fig_kpi.to_html(full_html=False, include_plotlyjs=False, config={'displayModeBar': False, 'responsive': True})

    # C. MO COMPETENCY HEATMAP (DATA SEBENAR DARI get_module_scores)
    mo_names = []
    z_mo_data = []

    # Ambil 5 staf teratas (berdasarkan purata 10 modul) untuk heatmap.
    for summary in sorted_summaries[:5]:
        mo_names.append(summary['name'])
        z_mo_data.append([
            int(round(summary['clinical_score']))
            if summary['clinical_score'] is not None else 0,
            int(round(summary['operational_score']))
            if summary['operational_score'] is not None else 0,
            int(round(summary['interpersonal_score']))
            if summary['interpersonal_score'] is not None else 0,
        ])

    tunjang_labels = ['Clinical', 'Operational', 'Interpersonal']

    fig_mo_heat = go.Figure(data=go.Heatmap(
        z=z_mo_data, x=tunjang_labels, y=mo_names,
        colorscale=[[0, '#f3edff'], [0.4, '#d8c7f4'], [0.7, '#a577ff'], [1.0, '#6d3ec4']],
        texttemplate="<b>%{z}%</b>", textfont=dict(size=12, color="#ffffff", family='Inter'),
        showscale=False, xgap=6, ygap=6,
        hovertemplate="<b>Pegawai:</b> %{y}<br><b>Tunjang:</b> %{x}<br><b>Skor:</b> %{z}%<extra></extra>"
    ))
    fig_mo_heat.update_layout(
        autosize=True, height=250,
        margin=dict(l=10, r=10, t=10, b=25),
        paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
        xaxis=dict(fixedrange=True, tickfont=dict(size=10, color='#150a35', weight='bold', family='Inter')),
        yaxis=dict(showticklabels=False, fixedrange=True, autorange="reversed")
    )
    mo_heatmap_html = fig_mo_heat.to_html(full_html=False, include_plotlyjs=False, config={'displayModeBar': False, 'responsive': True})

    # D. MODERN RADIAL SUNBURST (CENTER ROOT LABEL & PURPLE COLORWAYS)
    sunburst_ids = [
        "root",
        "clinical", "operational", "interpersonal",
        "skills", "knowledge", "policies", "documentation",
        "productivity", "innovation",
        "patient", "ei", "teamwork", "mentorship"
    ]
    sunburst_labels = [
        "<span style='color:#150a35; font-size:11px; font-weight:900;'>FRAMEWORK<br><span style='color:#6d3ec4; font-size:9px; font-weight:700;'>MAP</span><br><span style='color:#a577ff; font-size:8px; font-weight:600;'>[ ↺ RESET ]</span></span>",
        "Clinical<br>Excellence", "Operational", "Interpersonal<br>Excellence",
        "Skills", "Knowledge &<br>Capacity", "Policies &<br>Protocols", "Documentation",
        "Productivity &<br>Efficiency", "Innovation &<br>Problem Solving",
        "Patient<br>Experience", "Emotional<br>Intelligence", "Teamwork &<br>Collaboration", "Mentorship"
    ]
    sunburst_parents = [
        "",
        "root", "root", "root",
        "clinical", "clinical", "clinical", "clinical",
        "operational", "operational",
        "interpersonal", "interpersonal", "interpersonal", "interpersonal"
    ]
    sunburst_colors = [
        "#ffffff",                      # Center Core 
        "#150a35", "#6d3ec4", "#5528a6", # Tunjang Utama (Level 1)
        "#201243", "#3b1e70", "#5528a6", "#6d3ec4", # Sub-modul Klinikal (Level 2)
        "#8554d4", "#a577ff",                      # Sub-modul Operasional (Level 2)
        "#6d3ec4", "#8554d4", "#a577ff", "#c8b6e8"  # Sub-modul Interpersonal (Level 2)
    ]

    fig_sunburst = go.Figure(go.Sunburst(
        ids=sunburst_ids,
        labels=sunburst_labels,
        parents=sunburst_parents,
        marker=dict(
            colors=sunburst_colors,
            line=dict(color="#ffffff", width=2.5)
        ),
        insidetextorientation='horizontal',
        textfont=dict(size=9.5, color='#ffffff', family='Inter', weight='bold'),
        hovertemplate="<b>%{label}</b><br><span style='font-size:10px; color:#f3edff;'>Click to Zoom or Navigate</span><extra></extra>"
    ))

    fig_sunburst.update_layout(
        height=350, width=350,
        margin=dict(t=0, l=0, r=0, b=0),
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
        autosize=False,
        clickmode='event'
    )
    sunburst_html_raw = fig_sunburst.to_html(full_html=False, include_plotlyjs=False, config={'displayModeBar': False})
    
    # Skrip JavaScript khas untuk menangkap acara klik Plotly dan redirect ke URL modul
    js_click_handler = """
    <script>
        document.addEventListener("DOMContentLoaded", function() {
            var plotElements = document.querySelectorAll('.js-plotly-plot');
            plotElements.forEach(function(plotElement) {
                if(plotElement.closest('.orbital-center-hub')) {
                    plotElement.on('plotly_sunburstclick', function(data) {
                        if (data.points && data.points.length > 0) {
                            var clicked_id = data.points[0].id.toLowerCase();
                            var dept_val = "%s";
                            var state_val = "%s";
                            var clinic_val = "%s";
                            
                            // Logik Pautan Terus: HANYA 10 SUB-MODUL (Dan terus buka tab spesifik)
                            var targetUrl = "";
                            
                            // 1. Modul Klinikal (4 Sub)
                            if (clicked_id === 'skills') targetUrl = "/cts-module/?tab=Skills";
                            else if (clicked_id === 'knowledge') targetUrl = "/cts-module/?tab=Knowledge";
                            else if (clicked_id === 'documentation') targetUrl = "/cts-module/?tab=Documentation";
                            else if (clicked_id === 'policies') targetUrl = "/cts-module/?tab=Policies";
                            
                            // 2. Modul Operasional (2 Sub)
                            else if (clicked_id === 'productivity') targetUrl = "/operational-module/?tab=Productivity";
                            else if (clicked_id === 'innovation') targetUrl = "/operational-module/?tab=Innovation";
                            
                            // 3. Modul Interpersonal (4 Sub)
                            else if (clicked_id === 'patient') targetUrl = "/interpersonal-module/?tab=Patient";
                            else if (clicked_id === 'ei') targetUrl = "/interpersonal-module/?tab=EI";
                            else if (clicked_id === 'teamwork') targetUrl = "/interpersonal-module/?tab=Teamwork";
                            else if (clicked_id === 'mentorship') targetUrl = "/interpersonal-module/?tab=Mentorship";

                            // Lakukan redirect hanya jika salah satu dari 10 sub-modul ini ditekan
                            if (targetUrl !== "") {
                                window.location.href = targetUrl + "&dept=" + dept_val + "&state=" + state_val + "&clinic=" + clinic_val;
                            }
                            // Jika 3 Tunjang utama diklik, kod ini diabaikan dan carta hanya akan di-zoom.
                        }
                    });
                }
            });
        });
    </script>
    """ % (request.user.profile.department, pilihan_negeri, pilihan_klinik)
    
    sunburst_html = sunburst_html_raw + js_click_handler

    # --- JANA DATA KALENDAR DINAMIK HOD DARI DB SEBENAR ---
    hod_calendar_events = []
    calendar_today = timezone.localdate()

    # 1. Tuntutan CPD Menunggu Pengesahan HOD (dalam skop staf HOD sahaja)
    for cpd in CPDClaim.objects.filter(
        officer_id__in=staff_ids, status='PENDING'
    ).order_by('submitted_at'):
        ev_day = (
            cpd.submitted_at.day
            if hasattr(cpd, 'submitted_at') and cpd.submitted_at
            else calendar_today.day
        )
        ev_date = (
            cpd.submitted_at.strftime('%Y-%m-%d')
            if hasattr(cpd, 'submitted_at') and cpd.submitted_at
            else calendar_today.strftime('%Y-%m-%d')
        )
        c_name = f"{cpd.officer.first_name} {cpd.officer.last_name}".strip() or cpd.officer.username
        hod_calendar_events.append({
            'title': f"CPD Claim: Dr. {c_name} ({cpd.points} Pts)",
            'date': ev_date,
            'day': ev_day,
            'type': 'pending',
            'desc': f"Topic: {cpd.topic}"
        })

    # 2. Amaran Dokumentasi Lewat dari Staf (dalam skop staf HOD sahaja)
    for ddoc in DocumentationLog.objects.filter(
        officer_id__in=staff_ids, is_ontime=False
    ).order_by('-created_at')[:4]:
        ev_day = (
            ddoc.created_at.day
            if hasattr(ddoc, 'created_at') and ddoc.created_at
            else calendar_today.day
        )
        ev_date = (
            ddoc.created_at.strftime('%Y-%m-%d')
            if hasattr(ddoc, 'created_at') and ddoc.created_at
            else calendar_today.strftime('%Y-%m-%d')
        )
        d_name = f"{ddoc.officer.first_name} {ddoc.officer.last_name}".strip() or ddoc.officer.username
        hod_calendar_events.append({
            'title': f"Late Doc Audit: Dr. {d_name}",
            'date': ev_date,
            'day': ev_day,
            'type': 'duty',
            'desc': f"Patient ID: {ddoc.patient_id} ({ddoc.delay_hours}h delay)"
        })

    # 3. Pegawai Berpotensi Fast-Track (purata modul sebenar >= 85%)
    for summary in hod_staff_summaries:
        module_average = summary['module_average']
        if module_average is None or module_average < 85:
            continue
        hod_calendar_events.append({
            'title': f"Fast-Track Review: {summary['name']}",
            'date': calendar_today.strftime('%Y-%m-%d'),
            'day': calendar_today.day,
            'type': 'fast-track',
            'desc': (
                f"Module Average: {module_average:.1f}% "
                f"({summary['tier']})"
            )
        })
        break

    calendar_events_json = json.dumps(hod_calendar_events, cls=DjangoJSONEncoder)

    context = {
        'section': section,
        'calendar_events_json': calendar_events_json,
        'roster_html': roster_html,
        'dept_kpi_html': dept_kpi_html,
        'mo_heatmap_html': mo_heatmap_html,
        'sunburst_html': sunburst_html,
        'senarai_negeri': centers.keys(),
        'pilihan_negeri': pilihan_negeri,
        'senarai_klinik': senarai_klinik,
        'pilihan_klinik': pilihan_klinik,
        'is_facility_locked': is_facility_locked,
        'is_state_locked': is_state_locked,
        'hod_scope': hod_scope,

        'hod_name': hod_name,
        'hod_facility_label': hod_facility_label,
        'section': section,
        
        # --- DATA DINAMIK OVERVIEW STATISTIK ---
        'active_facilities': active_facilities,
        'total_staff': total_staff,
        'avg_performance': avg_performance,
        'evaluations_completed': evaluations_completed,

        # --- DATA DINAMIK HOD DASHBOARD ---
        'actual_clinical': actual_clinical,
        'actual_cpd': actual_cpd,
        'actual_doc': actual_doc,
        'actual_policy': actual_policy,
        'mo_names': mo_names,
        'z_mo_data': z_mo_data,
        'dept': dept,
        'kpi_actuals': kpi_actuals,
        'hod_module_scorecards': hod_module_scorecards,
        'hod_module_alert_count': (
            sum(1 for c in hod_module_scorecards if c.get('tier') in ('ALERT', 'WARN'))
            if total_staff > 0 else 0
        ),
        'hod_staff_summaries': hod_staff_summaries,
        'hod_officer_preview': hod_officer_preview,
        'selected_hod_staff': selected_hod_staff,
        'top_staff_summary': top_staff_summary,
        'fast_track_count': fast_track_count,
        'pending_validation_count': pending_validation_count,
        'action_urgent_count': action_urgent_count,
        'senarai_doktor': senarai_doktor,
        'pilihan_doktor': pilihan_doktor,
        'pilihan_doktor_username': request.hod.selected.username if request.hod.selected else '',

        # --- DATA SEBENAR CUSUM SHADOW MODE (HOD) ---
        'cusum_snapshots': cusum_snapshots,
        'cusum_summary': cusum_summary,
        'cusum_alert_count': cusum_alert_count,
        'cusum_open_episode_count': cusum_open_episode_count,
        'cusum_top_alerts': cusum_top_alerts,

        # --- DATA SEBENAR EWMA PRODUCTIVITY SURVEILLANCE (HOD) ---
        'ewma_snapshots': ewma_snapshots,
        'ewma_summary': ewma_summary,
    }
    return render(request, 'dashboard/hod_dashboard.html', context)

def _compute_hba1c_cusum_surveillance(target_user, dept, pilihan_doktor, as_of=None):
    """CUSUM Outcome FMS daripada kitaran penilaian 183 hari yang lengkap.

    Input berasingan daripada Clinical Score tahunan: semua kitaran selesai
    sehingga ``as_of`` (termasuk rentas tahun) dipantau. ACHIEVED /
    TARGET_REACHED = kejayaan; NOT_MET = kegagalan; OVERDUE, PENDING,
    tidak layak dan rekod tidak sah dikecualikan. Enjin Bernoulli sedia ada
    dikekalkan (p0=0.20, p1=0.35, watch=2.25, h=4.5, reset selepas alert).
    """
    today_dt = as_of or timezone.localdate()
    surveillance = get_fms_outcome_cusum(
        target_user, as_of=today_dt,
    )
    params = surveillance['parameters']
    observations = surveillance['observations']
    steps = surveillance['steps']
    pending_cohort = surveillance['pending_cohort']
    numerator = surveillance['numerator']
    denominator = surveillance['denominator']
    attainment_rate = surveillance['attainment_rate']
    state = surveillance['cusum_state']

    state_display_map = {
        'INSUFFICIENT_DATA': 'NO EVALUATED COHORT',
        'IN_CONTROL': 'IN CONTROL',
        'WATCH': 'WATCH (Drift Detected)',
        'ALERT': 'ALERT (Action Required)',
    }
    status_text = state_display_map.get(state, state)
    clin_drift = state in ('WATCH', 'ALERT')

    fig = go.Figure()
    fig.add_hline(y=params['h'], line_dash="dot", line_color="#dc2626", annotation_text=f"Alert Limit (h = {params['h']})")
    fig.add_hline(y=params['watch_threshold'], line_dash="dash", line_color="#d97706", annotation_text=f"Watch Threshold ({params['watch_threshold']})")
    fig.add_hline(y=0.0, line_dash="solid", line_color="#16a34a", annotation_text="CUSUM = 0")

    if steps:
        x_seq = [step['sequence'] for step in steps]
        y_cusum = [round(step['cusum_value'], 3) for step in steps]
        hover_texts = []
        for step in steps:
            fu_txt = (
                f"{step['followup_hba1c']:.1f}%"
                if step['followup_hba1c'] is not None
                else "No 6M HbA1c"
            )
            hover_texts.append(
                f"<b>{step['patient_ref']} (Cycle {step['cycle_no']})</b><br>"
                f"Completed: {step['completed_date_display']}<br>"
                f"HbA1c: {step['baseline_hba1c']:.1f}% → {fu_txt}<br>"
                f"Outcome: {step['status_label']}<br>"
                f"CUSUM (S_n): {step['cusum_value']:.3f}"
            )

        fig.add_trace(go.Scatter(
            x=x_seq,
            y=y_cusum,
            mode='lines+markers',
            name='Outcome Bernoulli CUSUM (S_n)',
            line=dict(color='#150a35', width=3.5, shape='linear'),
            marker=dict(
                size=10,
                color=[
                    '#dc2626' if step['is_failure'] else '#16a34a'
                    for step in steps
                ],
                line=dict(color='white', width=2),
            ),
            fill='tozeroy',
            fillcolor='rgba(109, 62, 196, 0.12)',
            text=hover_texts,
            hovertemplate="%{text}<extra></extra>",
        ))
        y_top = max(5.2, max(y_cusum) + 0.8)
    else:
        fig.add_annotation(
            x=0.5, y=0.5, xref='paper', yref='paper', showarrow=False,
            text='Awaiting follow-up' if pending_cohort else 'No evaluated cohort',
        )
        y_top = 5.2

    reporting_label = surveillance['reporting_period_label']
    fig.update_layout(
        title=dict(
            text=f"<b>HbA1c Outcome CUSUM Surveillance • {pilihan_doktor}</b><br>"
                 f"<span style='font-size:11px; color:#6f628b;'>"
                 f"Completed 183-day assessment cycles • Surveillance period: "
                 f"{reporting_label} • KKM benchmark ≥80%</span>",
            font=dict(size=14, color="#150a35"),
        ),
        xaxis_title="Sequential Completed Assessment Cycles (N)",
        yaxis_title="HbA1c Failure CUSUM (S_n)",
        height=330,
        margin=dict(t=55, l=45, r=25, b=45),
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
        xaxis=dict(showgrid=True, gridcolor='#e7dff2', dtick=2),
        yaxis=dict(range=[-0.2, y_top], showgrid=True, gridcolor='#e7dff2'),
        showlegend=False,
    )
    chart_html = fig.to_html(full_html=False, include_plotlyjs=False, config={'displayModeBar': False})

    return {
        'chart_html': chart_html,
        'numerator': numerator,
        'denominator': denominator,
        'observation_count': denominator,
        'attainment_rate': attainment_rate,
        'status_text': status_text,
        'cusum_state': state,
        'cusum_value': surveillance['cusum_value'],
        'historical_alert_count': surveillance['historical_alert_count'],
        'historical_peak': surveillance['historical_peak'],
        'last_alert_date': surveillance['last_alert_date'],
        'last_alert_date_display': surveillance['last_alert_date_display'],
        'reporting_period_start': surveillance['reporting_period_start'],
        'reporting_period_end': surveillance['reporting_period_end'],
        'reporting_period_start_display': surveillance[
            'reporting_period_start_display'
        ],
        'reporting_period_end_display': surveillance[
            'reporting_period_end_display'
        ],
        'reporting_period_label': reporting_label,
        'clin_drift': clin_drift,
        'evaluated_cohort': observations,
        'pending_cohort': pending_cohort,
        'excluded_count': surveillance['excluded_count'],
        'excluded_cycle_count': surveillance['excluded_cycle_count'],
        'pending_count': surveillance['pending_count'],
        'unresolved_legacy_exclusions': surveillance[
            'unresolved_legacy_exclusions'
        ],
        'cohort_mode_label': surveillance['cohort_mode_label'],
        'parameters': params,
    }


# --- LOGIK MODUL KLINIKAL (CTS / FMS) LENGKAP ---
@hod_required
def cts_view(request):
    
    if request.method == 'POST':
        form_type = (request.POST.get('form_type') or '').strip()

        # 1. Hantar Feedback / Peringatan SLA / Spot Audit ke Staf
        if form_type == 'send_hod_feedback':
            message_content = (request.POST.get('message_text') or '').strip()
            mod_ref = (request.POST.get('module_ref') or 'Clinical Excellence').strip()
            severity = (request.POST.get('severity') or 'WARNING').strip()

            target_user = request.hod.recipient()

            if target_user and message_content:
                HODFeedback.objects.create(
                    sender_hod=request.user,
                    receiver_staff=target_user,
                    module_reference=mod_ref,
                    severity=severity,
                    message_text=message_content,
                )
                disp_doc = f"Dr. {target_user.first_name} {target_user.last_name}".strip()
                if disp_doc == "Dr.":
                    disp_doc = f"Dr. {target_user.username}"
                messages.success(request, f"✅ Mesej / peringatan berjaya dihantar kepada {disp_doc}.")
            else:
                messages.error(request, "❌ Gagal menghantar mesej. Pegawai tidak ditemui atau catatan kosong.")
            return redirect(request.get_full_path())

        # 2. Pengesahan Rekod Klinikal / Prosedur oleh HOD
        elif form_type == 'verify_procedure_log':
            proc_obj = request.hod.record(ProcedureLog, 'procedure_id')
            if proc_obj and not proc_obj.is_verified:
                proc_obj.is_verified = True
                proc_obj.hod_verifier = request.user
                proc_obj.verified_at = timezone.now()
                proc_obj.save(update_fields=['is_verified', 'hod_verifier', 'verified_at'])
                messages.success(request, f"✅ Rekod klinikal '{proc_obj.procedure_name}' telah disahkan.")
            elif proc_obj:
                messages.info(request, "ℹ️ Rekod klinikal ini telah disahkan sebelum ini.")
            else:
                messages.error(request, "❌ Rekod klinikal tidak ditemui.")
            return redirect(request.get_full_path())

        # 3. Kelulusan / Penolakan Tuntutan CPD (myCPD 2.0) oleh HOD
        elif form_type == 'review_cpd_claim':
            decision = (request.POST.get('decision') or '').strip().upper()
            rejection_reason = (request.POST.get('rejection_reason') or '').strip()
            claim_obj = request.hod.record(CPDClaim, 'claim_id')

            if claim_obj.status == 'PENDING' and decision in ('APPROVED', 'REJECTED'):
                claim_obj.status = decision
                claim_obj.verified_by = request.user
                claim_obj.verified_at = timezone.now()
                if decision == 'REJECTED':
                    claim_obj.rejection_reason = rejection_reason or 'Dokumen sokongan tidak mencukupi.'
                else:
                    claim_obj.rejection_reason = None
                claim_obj.save(update_fields=['status', 'verified_by', 'verified_at', 'rejection_reason'])
                status_word = "diluluskan" if decision == 'APPROVED' else "ditolak"
                messages.success(request, f"✅ Tuntutan CPD '{claim_obj.topic}' ({claim_obj.points} pts) telah {status_word}.")
            else:
                messages.error(request, "❌ Tuntutan CPD tidak ditemui atau tindakan tidak sah.")
            return redirect(request.get_full_path())

        # 4. Pengesahan Rekod Audit Polisi oleh HOD
        elif form_type == 'verify_policy_declaration':
            hod_remarks = (request.POST.get('hod_remarks') or '').strip()
            decl_obj = request.hod.record(PolicyDeclaration, 'declaration_id')
            if not decl_obj.is_verified:
                decl_obj.is_verified = True
                if hod_remarks:
                    decl_obj.hod_remarks = hod_remarks
                decl_obj.save(update_fields=['is_verified', 'hod_remarks'])
                messages.success(request, "✅ Rekod audit pematuhan polisi & protokol telah disahkan oleh HOD.")
            else:
                messages.error(request, "❌ Rekod audit polisi tidak ditemui.")
            return redirect(request.get_full_path())

        # 5. Semakan HOD bagi Justifikasi Klinikal FMS (skop HOD sahaja)
        elif form_type == 'review_clinical_justification':
            decision = (request.POST.get('decision') or '').strip().upper()
            comment = (request.POST.get('review_comment') or '').strip()
            valid_decisions = {
                code for code, _label in CLINICAL_JUSTIFICATION_REVIEW_CHOICES
                if code != 'PENDING'
            }
            justification = request.hod.record(
                ClinicalJustification, 'justification_id',
            )
            if decision not in valid_decisions:
                messages.error(request, "❌ Keputusan semakan justifikasi tidak sah.")
            elif justification.review_status not in ('PENDING', 'NEEDS_MORE_INFO'):
                messages.error(request, "❌ Justifikasi ini telah dimuktamadkan.")
            elif decision in ('NEEDS_MORE_INFO', 'REJECTED') and not comment:
                messages.error(
                    request,
                    "❌ Komen HOD diperlukan untuk permintaan maklumat lanjut atau penolakan.",
                )
            else:
                try:
                    justification.review_status = decision
                    justification.reviewed_by = request.user
                    justification.reviewed_at = timezone.now()
                    justification.review_comment = comment
                    justification.save()
                    messages.success(
                        request,
                        f"✅ Justifikasi klinikal {justification.patient_ref} "
                        f"(kitaran {justification.cycle_no}) dikemas kini: "
                        f"{justification.get_review_status_display()}.",
                    )
                except ValidationError as exc:
                    messages.error(
                        request,
                        f"❌ {exc.messages[0] if exc.messages else exc}",
                    )
            return redirect(request.get_full_path())

        # 6. Rekod pengecualian klinikal prospektif oleh HOD
        elif form_type == 'record_clinical_exclusion':
            try:
                target_user = request.hod.recipient()
                patient_ref = _required_text(
                    request.POST.get('patient_ref'),
                    'Rujukan pesakit',
                    max_length=64,
                )
                reason = (request.POST.get('reason') or '').strip().upper()
                valid_reasons = {
                    code for code, _label in CLINICAL_EXCLUSION_REASON_CHOICES
                }
                if reason not in valid_reasons:
                    raise ValidationError('Sebab pengecualian tidak sah.')
                effective_from = _parse_date_value(
                    request.POST.get('effective_from'),
                )
                if effective_from is None:
                    raise ValidationError('Tarikh kuat kuasa diperlukan.')
                if not ProcedureLog.objects.filter(
                    officer=target_user, patient_ref=patient_ref,
                ).exists():
                    raise ValidationError(
                        'Rujukan pesakit tidak ditemui bagi pegawai ini.'
                    )
                ClinicalExclusion.objects.create(
                    officer=target_user,
                    patient_ref=patient_ref,
                    reason=reason,
                    effective_from=effective_from,
                    recorded_by=request.user,
                )
                messages.success(
                    request,
                    f"✅ Pengecualian klinikal {patient_ref} direkodkan "
                    f"(berkuat kuasa {effective_from.strftime('%d %b %Y')}); "
                    "menunggu pengesahan.",
                )
            except ValidationError as exc:
                messages.error(
                    request,
                    f"❌ {exc.messages[0] if exc.messages else exc}",
                )
            return redirect(request.get_full_path())

        # 7. Pengesahan pengecualian klinikal oleh HOD dalam skop
        elif form_type == 'verify_clinical_exclusion':
            exclusion = request.hod.record(ClinicalExclusion, 'exclusion_id')
            if exclusion.verified_by_id and exclusion.verified_at:
                messages.info(request, "ℹ️ Pengecualian ini telah disahkan sebelum ini.")
            else:
                try:
                    exclusion.verified_by = request.user
                    exclusion.verified_at = timezone.now()
                    exclusion.save()
                    messages.success(
                        request,
                        f"✅ Pengecualian klinikal {exclusion.patient_ref} disahkan "
                        f"(berkuat kuasa {exclusion.effective_from.strftime('%d %b %Y')}).",
                    )
                except ValidationError as exc:
                    messages.error(
                        request,
                        f"❌ {exc.messages[0] if exc.messages else exc}",
                    )
            return redirect(request.get_full_path())

    sub_module = request.GET.get('sub_module', 'Clinical')
    active_tab = request.GET.get('tab', 'Skills')

    dept = request.user.profile.department
    hod_scope = request.user.profile.hod_scope
    hod_state = request.user.profile.assigned_state
    hod_facility = request.user.profile.assigned_facility
    pilihan_negeri, pilihan_klinik = request.hod.state, request.hod.clinic
    clinics, centers = clinic_directory()
    senarai_negeri = list(centers)
    klinik_tersedia = request.hod.sites(clinics)
    senarai_klinik = ['All Clinics'] + [site['name'] for site in klinik_tersedia]
    is_facility_locked = (hod_scope == 'FACILITY')
    is_state_locked = (hod_scope == 'STATE')
    
    # Nama dan fasiliti HOD untuk Header
    hod_name = f"{request.user.first_name} {request.user.last_name}".strip()
    if not hod_name:
        hod_name = request.user.username
    hod_facility_label = _hod_scope_label(hod_scope, hod_state, hod_facility)

    # --- 3. PICKER DOKTOR: STAF SEBENAR SAHAJA (TIADA MOCK) ---
    senarai_doktor, staff_by_label = request.hod.picker
    staff_list = list(staff_by_label.values())
    _, hod_summaries = _build_hod_module_scorecards(
        staff_list,
        labels_by_user_id={
            staff.id: label for label, staff in staff_by_label.items()
        },
    )

    pilihan_doktor = request.hod.label

    # --- PENGIRAAN STATISTIK DINAMIK (DATA SEBENAR) ---
    active_facilities = len(klinik_tersedia) if pilihan_klinik == "All Clinics" else 1
    total_staff = len(senarai_doktor)
    avg_performance = int(round(
        _mean_score(
            summary['module_average'] for summary in hod_summaries
        ) or 0
    ))
    evaluations_completed = sum(
        summary['scorable_modules'] for summary in hod_summaries
    )

    # Pembolehubah Carta (Perlu diisytiharkan di luar blok if/elif)
    chart_html = ""
    gauge_score_html = ""
    gauge_peer_html = ""
    time_chart_html = ""
    history_html = ""
    delayed_html = ""
    
    # TAMBAHKAN/GANTIKAN DENGAN BARIS INI:
    cpd_text = ""
    cpd_css_class = ""
    peer_text = ""
    peer_css_class = ""

    target_user = request.hod.selected

    # Pembolehubah Konteks 4 Tab Clinical HOD
    pending_procedures = []
    pending_procedure_count = 0
    recent_procedures = []
    clinical_justifications = []
    pending_justifications = []
    clinical_exclusions = []
    exclusion_patient_refs = []
    clin_cusum_drift = False
    doc_metrics = {
        'total_entries': 0,
        'completed_count': 0,
        'pending_count': 0,
        'ontime_pct': 0,
        'avg_time_display': '—',
        'cusum_state': 'INSUFFICIENT_DATA',
        'cusum_state_label': 'No Snapshot',
        'cusum_value': 0.0,
        'cusum_alerts': 0,
        'needs_reminder': False,
    }
    policy_review = {
        'has_data': False,
        'declaration': None,
        'domains': [],
        'items': [],
        'critical_misses': [],
        'overall_pct': 0,
    }
    cpd_metrics = {
        'approved_pts': 0,
        'pending_pts': 0,
        'pending_count': 0,
        'target_pts': 50,
    }
    pending_cpd_claims = []
    all_cpd_claims = []
    cpd_trajectory = None
    cpd_score = None

    # ==========================================
    # TAB 1: CLINICAL DELIVERY (INDICATOR-1 HbA1c >= 1% REDUCTION CUSUM)
    # ==========================================
    hba1c_cusum_data = {}
    if active_tab == 'Skills':
        if target_user:
            all_procs_qs = ProcedureLog.objects.filter(officer=target_user).order_by('procedure_date', 'id')
            pending_qs = all_procs_qs.filter(is_verified=False)
            pending_procedure_count = pending_qs.count()
            pending_procedures = list(pending_qs.order_by('-procedure_date', '-id')[:10])
            recent_procedures = list(all_procs_qs.order_by('-procedure_date', '-id')[:8])

            today_local = timezone.localdate()
            visits_by_ref = {}
            for proc in all_procs_qs.exclude(clinical_domain='CTS'):
                ref = proc.patient_ref or f'CASE-{proc.id:04d}'
                visits_by_ref.setdefault(ref, []).append(proc)
            clinical_justifications = list(
                ClinicalJustification.objects.filter(officer=target_user)
                .select_related('baseline_visit', 'reviewed_by')
                .order_by('-created_at', '-id')
            )
            for item in clinical_justifications:
                monitoring = get_fms_patient_monitoring(
                    visits_by_ref.get(item.patient_ref, []),
                    as_of=today_local,
                )
                cycle = next((
                    cycle_entry
                    for cycle_entry in monitoring['cycles']
                    if cycle_entry['baseline_visit_id'] == item.baseline_visit_id
                    and cycle_entry['cycle_no'] == item.cycle_no
                ), None)
                item.actual_outcome_status = (
                    cycle['status'] if cycle else 'UNAVAILABLE'
                )
                item.actual_outcome_label = (
                    cycle['status_label'] if cycle else 'Cycle unavailable'
                )
                item.actual_outcome_achieved = (
                    cycle['achieved'] if cycle else None
                )
            pending_justifications = [
                item for item in clinical_justifications
                if item.review_status in ('PENDING', 'NEEDS_MORE_INFO')
            ]
            clinical_exclusions = list(
                ClinicalExclusion.objects.filter(officer=target_user)
                .select_related('recorded_by', 'verified_by')
                .order_by('-created_at', '-id')
            )
            exclusion_patient_refs = sorted({
                ref for ref in all_procs_qs.exclude(patient_ref='')
                .values_list('patient_ref', flat=True).distinct()
                if ref
            })

        hba1c_cusum_data = _compute_hba1c_cusum_surveillance(target_user, dept, pilihan_doktor)
        chart_html = hba1c_cusum_data['chart_html']
        fms_total_patients = hba1c_cusum_data['denominator']
        fms_kadar_kawalan = hba1c_cusum_data['attainment_rate']
        fms_prestasi = hba1c_cusum_data['status_text']
        clin_cusum_drift = hba1c_cusum_data['clin_drift']

    # ==========================================
    # TAB 2: DOCUMENTATION (4-HOUR SLA & CUSUM SHADOW SURVEILLANCE)
    # ==========================================
    elif active_tab == 'Documentation':
        total_logs = 0
        ontime_pct, delayed_pct, overdue_pct = 0, 0, 0
        delayed_html = "<div style='color:#16a34a; font-weight:700; font-size:12.5px; padding:12px; background:#f0fdf4; border:1px solid #bbf7d0; border-radius:10px;'>✓ Tiada nota dokumentasi lewat atau tertunggak bagi pegawai ini.</div>"

        if target_user:
            doc_logs = DocumentationLog.objects.filter(officer=target_user)
            total_logs = doc_logs.count()
            completed_qs = doc_logs.filter(is_completed=True)
            completed_cnt = completed_qs.count()
            pending_cnt = doc_logs.filter(is_completed=False).count()

            snap_doc = CusumSnapshot.objects.filter(officer=target_user, module='documentation').first()
            c_state = snap_doc.state if snap_doc else 'INSUFFICIENT_DATA'
            c_label = snap_doc.get_state_display() if snap_doc else 'No Snapshot'
            c_val = snap_doc.cusum_value if snap_doc else 0.0
            c_alerts = snap_doc.alert_count if snap_doc else 0

            if completed_cnt > 0:
                ontime_count = completed_qs.filter(is_ontime=True).count()
                delayed_count = completed_qs.filter(is_ontime=False, delay_hours__lte=24).count()
                overdue_count = completed_qs.filter(is_ontime=False, delay_hours__gt=24).count()

                ontime_pct = int(round((ontime_count / completed_cnt) * 100))
                delayed_pct = int(round((delayed_count / completed_cnt) * 100))
                overdue_pct = int(round((overdue_count / completed_cnt) * 100))

                avg_hrs = sum(float(d.delay_hours or 0) for d in completed_qs) / completed_cnt
                hrs_part = int(avg_hrs)
                mins_part = int(round((avg_hrs - hrs_part) * 60))
                avg_time_disp = f"{hrs_part}h {mins_part:02d}m"
            else:
                delayed_count = 0
                overdue_count = 0
                avg_time_disp = "—"

            needs_rem = (pending_cnt > 0) or (delayed_count + overdue_count > 0) or (c_state in ('WATCH', 'ALERT'))
            doc_metrics = {
                'total_entries': total_logs,
                'completed_count': completed_cnt,
                'pending_count': pending_cnt,
                'ontime_pct': ontime_pct,
                'avg_time_display': avg_time_disp,
                'cusum_state': c_state,
                'cusum_state_label': c_label,
                'cusum_value': c_val,
                'cusum_alerts': c_alerts,
                'needs_reminder': needs_rem,
            }

            attention_qs = doc_logs.filter(Q(is_ontime=False, is_completed=True) | Q(is_completed=False)).order_by('is_completed', '-delay_hours')[:8]
            if attention_qs.exists():
                rows = []
                for d in attention_qs:
                    if not d.is_completed:
                        status_str = "<span style='color:#d97706; font-weight:800;'>Pending Sign-Off</span>"
                        delay_str = "Awaiting Sign-Off"
                        reason_str = d.encounter_type or "Outpatient note not yet signed"
                    else:
                        status_str = "<span style='color:#dc2626; font-weight:800;'>Exceeded 4H SLA</span>"
                        delay_str = f"{d.delay_hours:.1f} Hours"
                        reason_str = d.reason_for_delay or "No justification provided"
                    rows.append({
                        "Patient / MRN": d.patient_id,
                        "Status": status_str,
                        "Turnaround": delay_str,
                        "Justification / Note": reason_str,
                        "Date": d.created_at.strftime("%d/%m/%Y"),
                    })
                delayed_html = pd.DataFrame(rows).to_html(index=False, classes="custom-table", escape=False)
        else:
            total_logs = 20
            ontime_pct, delayed_pct, overdue_pct = 85, 10, 5
            doc_metrics = {
                'total_entries': 20,
                'completed_count': 20,
                'pending_count': 0,
                'ontime_pct': 85,
                'avg_time_display': '1h 45m',
                'cusum_state': 'IN_CONTROL',
                'cusum_state_label': 'In Control',
                'cusum_value': 0.1200,
                'cusum_alerts': 0,
                'needs_reminder': True,
            }
            df_delayed = pd.DataFrame({
                "Patient / MRN": ["RN-88210", "RN-88214"],
                "Status": ["Exceeded 4H SLA", "Exceeded 4H SLA"],
                "Turnaround": ["5.5 Hours", "4.4 Hours"],
                "Justification / Note": ["Ward emergency referral", "High patient workload"],
                "Date": [date.today().strftime("%d/%m/%Y"), (date.today() - timedelta(days=2)).strftime("%d/%m/%Y")]
            })
            delayed_html = df_delayed.to_html(index=False, classes="custom-table", escape=False)

        fig_time = go.Figure()
        if ontime_pct > 0:
            fig_time.add_trace(go.Bar(y=["Patient Records"], x=[ontime_pct], name="On-Time (≤4H)", orientation='h', marker=dict(color="#16a34a"), text=f"{ontime_pct}%", textposition="inside", insidetextanchor="middle"))
        if delayed_pct > 0:
            fig_time.add_trace(go.Bar(y=["Patient Records"], x=[delayed_pct], name="Delayed (4–24H)", orientation='h', marker=dict(color="#d97706"), text=f"{delayed_pct}%", textposition="inside", insidetextanchor="middle"))
        if overdue_pct > 0:
            fig_time.add_trace(go.Bar(y=["Patient Records"], x=[overdue_pct], name="Overdue (>24H)", orientation='h', marker=dict(color="#dc2626"), text=f"{overdue_pct}%", textposition="inside", insidetextanchor="middle"))

        if total_logs == 0 or (ontime_pct + delayed_pct + overdue_pct == 0):
            fig_time.add_trace(go.Bar(y=["Patient Records"], x=[100], name="No Completed Records", orientation='h', marker=dict(color="#e2e8f0"), text="0 Completed Records in DB", textposition="inside"))

        fig_time.update_layout(
            barmode='stack', height=135, margin=dict(l=0, r=0, t=10, b=0),
            paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
            xaxis=dict(range=[0, 100], showgrid=False), yaxis=dict(showgrid=False),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
        )
        time_chart_html = fig_time.to_html(full_html=False, include_plotlyjs=False, config={'displayModeBar': False})

    # ==========================================
    # TAB 3: POLICIES & PROTOCOLS (REAL MICRO-AUDIT & DOMAIN A-E)
    # ==========================================
    elif active_tab == 'Policies':
        question_titles = {
            1: "Routine symptom screening (ASCVD, visual, neuro, renal, foot, sexual)",
            2: "Physical assessment & documentation (BMI, eye, foot, neuropathy)",
            3: "Underlying risk factors & family/obstetric history documented",
            4: "Review of current medications performed",
            5: "Medication adherence explicitly assessed",
            6: "Complementary / alternative medication use assessed",
            7: "Social barriers to chronic disease management evaluated",
            8: "Dilated retinal examination referral arranged",
            9: "Medical nutrition therapy (dietitian) referral arranged",
            10: "Self-management education support (DSMES) arranged",
            11: "HbA1c testing scheduled every 3–6 months",
            12: "Annual nephropathy screening (eGFR / Urine ACR) performed",
            13: "Baseline ECG ordered for high ASCVD risk patients",
            14: "Individualized glycemic targets discussed & agreed",
            15: "Therapy escalated timely if targets unmet after 3–6 months",
            16: "Hypoglycemic episodes routinely screened during visits",
            17: "Blood pressure optimized according to CPG targets",
            18: "Statin therapy initiated based on cardiovascular risk",
            19: "Preventive vaccinations (Influenza / Pneumococcal) recommended",
            20: "Autonomous management confidence in complex chronic cases",
        }

        latest_decl = (
            PolicyDeclaration.objects.filter(officer=target_user).order_by('-submitted_at', '-id').first()
            if target_user else None
        )

        if latest_decl:
            dom_list = [
                {'code': 'Domain A', 'name': 'Clinical Assessment', 'score': round(latest_decl.score_domain_a, 1)},
                {'code': 'Domain B', 'name': 'Risk Factors & Meds', 'score': round(latest_decl.score_domain_b, 1)},
                {'code': 'Domain C', 'name': 'Referrals & Follow-up', 'score': round(latest_decl.score_domain_c, 1)},
                {'code': 'Domain D', 'name': 'Labs & Diagnostics', 'score': round(latest_decl.score_domain_d, 1)},
                {'code': 'Domain E', 'name': 'Targets & Prevention', 'score': round(latest_decl.score_domain_e, 1)},
            ]
            item_rows = list(latest_decl.responses.order_by('question_number'))
            parsed_items = []
            misses = []
            for r in item_rows:
                q_title = question_titles.get(r.question_number, f"Protocol Item #{r.question_number}")
                pct_item = int(round((r.compliance_ratio or 0.0) * 100))
                parsed_items.append({
                    'num': r.question_number,
                    'title': q_title,
                    'is_compliant': r.is_compliant,
                    'pct': pct_item,
                })
                if not r.is_compliant:
                    misses.append(f"Question {r.question_number}: {q_title} ({pct_item}% compliance)")

            overall_pol = round(sum(d['score'] for d in dom_list) / 5.0, 1)
            policy_review = {
                'has_data': True,
                'declaration': latest_decl,
                'domains': dom_list,
                'items': parsed_items,
                'critical_misses': misses,
                'overall_pct': overall_pol,
            }

    # ==========================================
    # TAB 4: KNOWLEDGE & COMPETENCY (myCPD 2.0 APPROVAL & SURVEILLANCE)
    # ==========================================
    elif active_tab == 'Knowledge':
        cpd_score = None
        cpd_trajectory = None
        if target_user:
            cpd_claims_qs = CPDClaim.objects.filter(
                officer=target_user
            ).order_by('-submitted_at', '-event_date')
            all_cpd_claims = list(cpd_claims_qs)
            pending_cpd_claims = [
                claim for claim in all_cpd_claims
                if claim.status == 'PENDING'
            ]
            cpd_trajectory = build_cpd_trajectory(target_user)
            approved_pts = cpd_trajectory['points']['approved']
            pending_pts = cpd_trajectory['points']['pending']
            cpd_score = cpd_trajectory['score']['final']
            cpd_metrics = {
                'approved_pts': approved_pts,
                'pending_pts': pending_pts,
                'pending_count': cpd_trajectory['points']['pending_count'],
                'target_pts': cpd_trajectory['target_points'],
                'points_pct': cpd_trajectory['points']['pct'],
                'coverage_pct': cpd_trajectory['coverage']['weighted_pct'],
                'covered_count': cpd_trajectory['coverage']['covered_count'],
                'core_total': cpd_trajectory['coverage']['core_total'],
                'legacy_count': cpd_trajectory['legacy_ignored_count'],
                'status': cpd_trajectory['status'],
                'reason': cpd_trajectory['reason'],
            }
        else:
            cpd_metrics = {
                'approved_pts': 0,
                'pending_pts': 0,
                'pending_count': 0,
                'target_pts': 50,
                'points_pct': 0.0,
                'coverage_pct': 0.0,
                'covered_count': 0,
                'core_total': len(KKM_DOMAIN_CHOICES),
                'legacy_count': 0,
                'status': 'NO_DATA',
                'reason': 'Tiada staf dipilih.',
            }

        peer_score = avg_performance if avg_performance > 0 else 75

        def get_status_info(score):
            if score >= 85: return "Outstanding", "outstanding"
            elif score >= 75: return "Good", "good"
            elif score >= 65: return "Competent", "competent"
            else: return "Needs Attention", "needs-attention"

        if cpd_score is None:
            if cpd_metrics['status'] == 'PENDING_VERIFICATION':
                cpd_text, cpd_css_class = 'Pending Verification', 'needs-attention'
            else:
                cpd_text, cpd_css_class = 'No Data', 'needs-attention'
            gauge_cpd_value = 0
        else:
            cpd_text, cpd_css_class = get_status_info(cpd_score)
            gauge_cpd_value = cpd_score
        peer_text, peer_css_class = get_status_info(peer_score)

        fig_ind = go.Figure(go.Indicator(
            mode="gauge+number", value=gauge_cpd_value,
            title={'text': "CPD Composite Score 60/40 (%)", 'font': {'size': 15, 'color': '#150a35'}},
            number={'font': {'color': '#150a35'}},
            gauge={
                'axis': {'range': [0, 100], 'tickfont': {'color': '#150a35'}},
                'bar': {'color': "#150a35", 'thickness': 0.15},
                'steps': [{'range': [0, 65], 'color': "#fecdd3"}, {'range': [65, 75], 'color': "#fb7185"}, {'range': [75, 85], 'color': "#a577ff"}, {'range': [85, 100], 'color': "#6d3ec4"}]
            }
        ))
        fig_ind.update_layout(height=250, margin=dict(t=40, b=10, l=30, r=30), paper_bgcolor='rgba(0,0,0,0)')
        gauge_score_html = fig_ind.to_html(full_html=False, include_plotlyjs=False, config={'displayModeBar': False})

        fig_peer = go.Figure(go.Indicator(
            mode="gauge+number", value=peer_score,
            title={'text': "Facility Peer Benchmark (%)", 'font': {'size': 15, 'color': '#150a35'}},
            number={'font': {'color': '#150a35'}},
            gauge={
                'axis': {'range': [0, 100], 'tickfont': {'color': '#150a35'}},
                'bar': {'color': "#6d3ec4", 'thickness': 0.15},
                'steps': [{'range': [0, 65], 'color': "rgba(254, 205, 211, 0.5)"}, {'range': [65, 75], 'color': "rgba(251, 113, 133, 0.5)"}, {'range': [75, 85], 'color': "rgba(244, 63, 94, 0.5)"}, {'range': [85, 100], 'color': "rgba(190, 18, 60, 0.5)"}]
            }
        ))
        fig_peer.update_layout(height=250, margin=dict(t=40, b=10, l=30, r=30), paper_bgcolor='rgba(0,0,0,0)')
        gauge_peer_html = fig_peer.to_html(full_html=False, include_plotlyjs=False, config={'displayModeBar': False})

    context = {
        'sub_module': sub_module,
        'active_tab': active_tab,
        'senarai_negeri': senarai_negeri,
        'pilihan_negeri': pilihan_negeri,
        'senarai_klinik': senarai_klinik,
        'pilihan_klinik': pilihan_klinik,
        'is_facility_locked': is_facility_locked,
        'is_state_locked': is_state_locked,
        'hod_scope': hod_scope,
        'senarai_doktor': senarai_doktor,
        'pilihan_doktor': pilihan_doktor,
        'staff_options': staff_by_label.items(),
        'pilihan_doktor_username': (
            target_user.username if target_user else ''
        ),
        'chart_html': chart_html,
        'gauge_score_html': gauge_score_html,
        'gauge_peer_html': gauge_peer_html,
        'history_html': history_html,
        'time_chart_html': time_chart_html,
        'delayed_html': delayed_html,
        'cpd_text': cpd_text,
        'cpd_css_class': cpd_css_class,
        'peer_text': peer_text,
        'peer_css_class': peer_css_class,
        'active_facilities': active_facilities,
        'total_staff': total_staff,
        'avg_performance': avg_performance,
        'evaluations_completed': evaluations_completed,
        'dept': dept,
        'fms_total_patients': locals().get('fms_total_patients', 0),
        'fms_kadar_kawalan': locals().get('fms_kadar_kawalan', 0),
        'fms_prestasi': locals().get('fms_prestasi', ''),
        'hba1c_cusum_data': hba1c_cusum_data,
        'pending_procedures': pending_procedures,
        'pending_procedure_count': pending_procedure_count,
        'recent_procedures': recent_procedures,
        'clinical_justifications': clinical_justifications,
        'pending_justifications': pending_justifications,
        'clinical_exclusions': clinical_exclusions,
        'exclusion_patient_refs': exclusion_patient_refs,
        'exclusion_reason_choices': CLINICAL_EXCLUSION_REASON_CHOICES,
        'justification_review_choices': [
            choice for choice in CLINICAL_JUSTIFICATION_REVIEW_CHOICES
            if choice[0] != 'PENDING'
        ],
        'clin_cusum_drift': clin_cusum_drift,
        'doc_metrics': doc_metrics,
        'policy_review': policy_review,
        'cpd_metrics': cpd_metrics,
        'cpd_score': cpd_score,
        'cpd_trajectory': cpd_trajectory,
        'kkm_domain_choices': KKM_DOMAIN_CHOICES,
        'pending_cpd_claims': pending_cpd_claims,
        'all_cpd_claims': all_cpd_claims,
    }
    hod_module_alerts, hod_pillar_alerts = _build_hod_10_module_alerts(target_user)
    context['hod_module_alerts'] = hod_module_alerts
    context['hod_pillar_alerts'] = hod_pillar_alerts
    return render(request, 'dashboard/clinical_view.html', context)
# ==========================================
# MODUL OPERASIONAL
# ==========================================
@hod_required
def operational_view(request):
    if request.method == 'POST':
        form_type = (request.POST.get('form_type') or '').strip()

        if form_type == 'verify_innovation_project':
            proj = request.hod.record(InnovationProject, 'project_id')
            if proj and not proj.is_verified:
                proj.is_verified = True
                proj.verified_by = request.user
                proj.verified_at = timezone.now()
                proj.save(update_fields=['is_verified', 'verified_by', 'verified_at'])
                messages.success(
                    request,
                    f"✅ Projek inovasi '{proj.project_title}' ({proj.final_points:g} pts) telah disahkan."
                )
            elif proj:
                messages.info(request, "ℹ️ Projek ini telah pun disahkan sebelum ini.")
            else:
                messages.error(request, "❌ Rekod projek inovasi tidak ditemui.")
            return redirect(request.get_full_path())

        elif form_type == 'send_hod_feedback':
            message_content = (request.POST.get('message_text') or '').strip()
            mod_ref = (request.POST.get('module_ref') or 'Operational Excellence').strip()
            severity = (request.POST.get('severity') or 'WARNING').strip()

            target_user = request.hod.recipient()

            if target_user and message_content:
                HODFeedback.objects.create(
                    sender_hod=request.user,
                    receiver_staff=target_user,
                    module_reference=mod_ref,
                    severity=severity,
                    message_text=message_content,
                )
                messages.success(request, f"✅ Mesej pemantauan berjaya dihantar kepada Dr. {target_user.first_name or target_user.username}.")
            else:
                messages.error(request, "❌ Gagal menghantar mesej. Sila pastikan pegawai dipilih dan catatan diisi.")
            return redirect(request.get_full_path())

    sub_module = request.GET.get('sub_module', 'Operational')
    active_tab = request.GET.get('tab', 'Productivity')
    
    dept = request.user.profile.department
    hod_scope = request.user.profile.hod_scope
    hod_state = request.user.profile.assigned_state
    hod_facility = request.user.profile.assigned_facility
    pilihan_negeri, pilihan_klinik = request.hod.state, request.hod.clinic
    clinics, centers = clinic_directory()
    senarai_negeri = list(centers)
    klinik_tersedia = request.hod.sites(clinics)
    senarai_klinik = ['All Clinics'] + [site['name'] for site in klinik_tersedia]
    is_facility_locked = request.hod.facility_locked
    is_state_locked = (hod_scope == 'STATE')
    
    hod_name = f"{request.user.first_name} {request.user.last_name}".strip()
    if not hod_name:
        hod_name = request.user.username
    hod_facility_label = _hod_scope_label(hod_scope, hod_state, hod_facility)

    # --- 3. TAPIS DOKTOR & KIRA STATISTIK (USER SEBENAR) ---
    senarai_doktor, staff_by_label = request.hod.picker
    semua_markah = [
        calculate_pri_score(staf).get('pri_score', 85)
        for staf in staff_by_label.values()
    ]

    pilihan_doktor = request.hod.label
    selected_staff = request.hod.selected

    # --- PENGIRAAN STATISTIK DINAMIK ---
    active_facilities = len(klinik_tersedia) if pilihan_klinik == "All Clinics" else 1
    total_staff = len(senarai_doktor)
    avg_performance = int(sum(semua_markah) / len(semua_markah)) if semua_markah else 0
    
    random.seed(total_staff)
    evaluations_completed = total_staff * random.randint(3, 6)

    # --- Pembolehubah Carta & Data Sebenar Operational ---
    area_chart_html = ""
    radar_chart_html = ""
    prod_metrics = {
        'has_data': False,
        'avg_patients': 0.0,
        'ewma_latest': 0.0,
        'avg_consult': 0.0,
        'consult_status': 'Tiada Rekod',
        'consult_is_ok': True,
        'punctuality_avg': 0.0,
        'ewma_status': 'NO DATA',
        'ewma_badge_bg': '#f1f5f9',
        'ewma_badge_color': '#64748b',
        'ewma_note': 'Pegawai ini belum mempunyai log produktiviti harian.',
        'total_logs': 0,
    }
    officer_projects = []
    innov_summary = {
        'total_count': 0,
        'verified_count': 0,
        'pending_count': 0,
        'total_points': 0.0,
        'verified_points': 0.0,
        'target_points': 20.0,
        'attainment_pct': 0,
    }

    # 1. Tab Productivity: EWMA Burnout & Efficiency Surveillance (lambda = 0.30)
    if active_tab == 'Productivity':
        target_user = selected_staff
        ewma_prof = get_productivity_ewma_profile(target_user, window_days=30)

        fig_area = go.Figure()
        if ewma_prof['has_data']:
            tarikh_label = [d.strftime("%d %b") for d in ewma_prof['dates']]
            pesakit_harian = ewma_prof['raw_series']
            ewma_series = ewma_prof['ewma_series']
            lcl_series = ewma_prof['lcl_series']

            prod_metrics = {
                'has_data': True,
                'avg_patients': ewma_prof['avg_patients'],
                'ewma_latest': ewma_prof['ewma_latest'],
                'avg_consult': ewma_prof['avg_consult'] or 0.0,
                'consult_status': ewma_prof['consult_status'],
                'consult_is_ok': ewma_prof['consult_is_ok'],
                'punctuality_avg': ewma_prof['punctuality_avg'] or 0.0,
                'ewma_status': ewma_prof['badge_label'].upper(),
                'ewma_badge_bg': ewma_prof['badge_bg'],
                'ewma_badge_color': ewma_prof['badge_color'],
                'ewma_note': ewma_prof['surveillance_note'],
                'total_logs': ewma_prof['observation_count'],
            }

            # Plot 1: Garisan EWMA (Primary Smoothed Trajectory)
            fig_area.add_trace(go.Scatter(
                x=tarikh_label,
                y=ewma_series,
                mode='lines+markers',
                fill='tozeroy',
                line=dict(color='#6d3ec4', width=3.5, shape='spline', smoothing=0.8),
                marker=dict(
                    size=9,
                    color=[
                        '#dc2626' if z < lcl else '#150a35'
                        for z, lcl in zip(ewma_series, lcl_series)
                    ],
                    line=dict(color='white', width=2),
                ),
                fillcolor='rgba(109, 62, 196, 0.12)',
                name='EWMA Velocity (λ=0.3)'
            ))
            # Plot 2: Garisan Lower Control Limit (LCL Burnout Threshold)
            fig_area.add_trace(go.Scatter(
                x=tarikh_label,
                y=lcl_series,
                mode='lines',
                line=dict(color='#dc2626', width=2, dash='dash'),
                name='Lower Control Limit (LCL)'
            ))
            # Plot 3: Bacaan Harian Sebenar (Raw Daily Points)
            fig_area.add_trace(go.Scatter(
                x=tarikh_label,
                y=pesakit_harian,
                mode='markers',
                marker=dict(size=7, color='#94a3b8', symbol='circle-open'),
                name='Daily Raw Patients'
            ))
            y_max = max(65, int(max(pesakit_harian) * 1.2))
        else:
            tarikh_label = ["Tiada Rekod"]
            fig_area.add_trace(go.Scatter(
                x=tarikh_label, y=[0], mode='markers',
                marker=dict(size=8, color='#94a3b8'), name='Tiada Data'
            ))
            y_max = 60

        fig_area.add_hline(
            y=48.73, line_dash="dot", line_color="#a577ff",
            annotation_text="WRVU Upper Bound (48.73)"
        )
        fig_area.add_hline(
            y=38.22, line_dash="dot", line_color="#16a34a",
            annotation_text="WRVU Mean Benchmark (38.22/day)"
        )
        fig_area.add_hline(
            y=25.09, line_dash="dot", line_color="#d97706",
            annotation_text="WRVU Lower Bound (25.09)"
        )
        fig_area.update_layout(
            height=370,
            margin=dict(l=15, r=20, t=30, b=15),
            paper_bgcolor='rgba(0,0,0,0)',
            plot_bgcolor='rgba(0,0,0,0)',
            font=dict(color="#150a35"),
            yaxis=dict(range=[0, y_max], gridcolor='#e7dff2', title="Patients Cleared"),
            xaxis=dict(showgrid=False, title="Record Date"),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1, font=dict(size=10))
        )
        area_chart_html = fig_area.to_html(full_html=False, include_plotlyjs=False, config={'displayModeBar': False})

    # 2. Tab Innovation: Pending Verification Queue & Category Bar Chart (Surveillance)
    pending_innov_projects = []
    verified_innov_projects = []
    if active_tab == 'Innovation':
        target_user = selected_staff
        officer_projects = (
            list(InnovationProject.objects.filter(officer=target_user).order_by('-submitted_at', '-id'))
            if target_user else []
        )
        pending_innov_projects = [p for p in officer_projects if not p.is_verified]
        verified_innov_projects = [p for p in officer_projects if p.is_verified]

        milestone = get_innovation_milestone_profile(target_user)
        breakdown = milestone['category_breakdown']

        innov_summary = {
            'total_count': milestone['total_count'],
            'verified_count': milestone['verified_count'],
            'pending_count': milestone['pending_count'],
            'total_points': milestone['total_points'],
            'verified_points': milestone['verified_points'],
            'pending_points': milestone['pending_points'],
            'target_points': milestone['target_points'],
            'attainment_pct': milestone['verified_pct'],
            'total_pct': milestone['total_pct'],
        }

        kategori_keys = ['Research', 'Clinical Trial', 'Technology Adoption', 'Publication']
        kategori_labels = ['Research', 'Clinical Trial', 'Technology', 'Publication']
        if breakdown.get('General/Uncategorised', {}).get('total', 0) > 0:
            kategori_keys.append('General/Uncategorised')
            kategori_labels.append('General / CQI')

        verified_vals = [breakdown[k]['verified'] for k in kategori_keys]
        pending_vals = [breakdown[k]['pending'] for k in kategori_keys]
        totals_per_cat = [v + p for v, p in zip(verified_vals, pending_vals)]
        y_max = max(25.0, (max(totals_per_cat) * 1.25) if totals_per_cat else 25.0)

        fig_bar = go.Figure()
        fig_bar.add_trace(go.Bar(
            x=kategori_labels,
            y=verified_vals,
            name='Verified Points',
            marker=dict(color='#6d3ec4', cornerradius=6),
            text=[f"{v:g} pts" if v > 0 else "" for v in verified_vals],
            textposition='inside',
            textfont=dict(color='white', size=11, weight='bold'),
        ))
        fig_bar.add_trace(go.Bar(
            x=kategori_labels,
            y=pending_vals,
            name='Pending Verification',
            marker=dict(color='#f59e0b', cornerradius=6),
            text=[f"{p:g} pts" if p > 0 else "" for p in pending_vals],
            textposition='inside',
            textfont=dict(color='#150a35', size=11, weight='bold'),
        ))
        fig_bar.add_hline(
            y=20.0,
            line_dash="dot",
            line_color="#16a34a",
            annotation_text="Annual Milestone Target (20 pts)",
        )
        fig_bar.update_layout(
            barmode='stack',
            height=300,
            margin=dict(t=30, b=25, l=35, r=20),
            paper_bgcolor='rgba(0,0,0,0)',
            plot_bgcolor='rgba(0,0,0,0)',
            font=dict(color="#150a35"),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1, font=dict(size=10.5)),
            xaxis=dict(showgrid=False, tickfont=dict(size=11, color='#150a35', weight='bold')),
            yaxis=dict(range=[0, y_max], showgrid=True, gridcolor='#e7dff2', title=dict(text='Weighted Points', font=dict(size=11, color='#150a35'))),
        )
        radar_chart_html = fig_bar.to_html(full_html=False, include_plotlyjs=False, config={'displayModeBar': False})

    context = {
        'sub_module': sub_module,
        'active_tab': active_tab,
        'senarai_negeri': senarai_negeri,
        'pilihan_negeri': pilihan_negeri,
        'senarai_klinik': senarai_klinik,       
        'pilihan_klinik': pilihan_klinik,       
        'senarai_doktor': senarai_doktor,
        'pilihan_doktor': pilihan_doktor,
        'staff_options': staff_by_label.items(),
        'pilihan_doktor_username': (
            selected_staff.username if selected_staff else ''
        ),
        'area_chart_html': area_chart_html,
        'radar_chart_html': radar_chart_html,
        'prod_metrics': prod_metrics,
        'officer_projects': officer_projects,
        'pending_innov_projects': pending_innov_projects,
        'verified_innov_projects': verified_innov_projects,
        'innov_summary': innov_summary,
        # --- DATA STATISTIK BAR SISI ---
        'active_facilities': active_facilities,
        'total_staff': total_staff,
        'avg_performance': avg_performance,
        'evaluations_completed': evaluations_completed,
        'dept': dept,
        'is_facility_locked': is_facility_locked,
        'is_state_locked': is_state_locked,
        'hod_scope': hod_scope,
        'hod_name': hod_name,
        'hod_facility_label': hod_facility_label,
    }
    hod_module_alerts, hod_pillar_alerts = _build_hod_10_module_alerts(selected_staff)
    context['hod_module_alerts'] = hod_module_alerts
    context['hod_pillar_alerts'] = hod_pillar_alerts
    return render(request, 'dashboard/operational_view.html', context)

# ==========================================
# MODUL INTERPERSONAL
# ==========================================
@hod_required
def interpersonal_view(request):
    if request.method == 'POST':
        form_type = (request.POST.get('form_type') or '').strip()

        if form_type == 'verify_mentorship_session':
            session_obj = request.hod.record(MentorshipSession, 'session_id', owner='mentor')
            if session_obj and not session_obj.is_verified:
                session_obj.is_verified = True
                session_obj.verified_by = request.user
                session_obj.verified_at = timezone.now()
                session_obj.save(update_fields=['is_verified', 'verified_by', 'verified_at'])
                messages.success(
                    request,
                    f"✅ Sesi mentorship bersama '{session_obj.mentee_name}' ({session_obj.duration_hours:g} jam) telah disahkan."
                )
            elif session_obj:
                messages.info(request, "ℹ️ Sesi mentorship ini telah pun disahkan sebelum ini.")
            else:
                messages.error(request, "❌ Rekod sesi mentorship tidak ditemui.")
            return redirect(request.get_full_path())

        elif form_type == 'verify_all_mentorship_sessions':
            target_doc = request.hod.recipient()
            if target_doc:
                pending_qs = MentorshipSession.objects.filter(
                    mentor=target_doc,
                    participant_role='mentor',
                    is_verified=False,
                )
                updated_cnt = pending_qs.update(
                    is_verified=True,
                    verified_by=request.user,
                    verified_at=timezone.now(),
                )
                messages.success(
                    request,
                    f"✅ {updated_cnt} sesi mentorship tertunggak telah disahkan secara pukal."
                )
            else:
                messages.error(request, "❌ Pegawai tidak ditemui untuk pengesahan pukal.")
            return redirect(request.get_full_path())

    if request.method == 'POST' and (request.POST.get('form_type') or '').strip() == 'send_hod_feedback':
        message_content = (request.POST.get('message_text') or '').strip()
        mod_ref = (request.POST.get('module_ref') or 'Interpersonal Excellence').strip()
        severity = (request.POST.get('severity') or 'INFO').strip()

        target_user = request.hod.recipient()

        if target_user and message_content:
            HODFeedback.objects.create(
                sender_hod=request.user,
                receiver_staff=target_user,
                module_reference=mod_ref,
                severity=severity,
                message_text=message_content,
            )
            messages.success(request, f"✅ Maklum balas berjaya dihantar kepada Dr. {target_user.first_name or target_user.username}.")
        else:
            messages.error(request, "❌ Gagal menghantar maklum balas. Pegawai tidak ditemui atau mesej kosong.")
        return redirect(request.get_full_path())

    sub_module = request.GET.get('sub_module', 'Interpersonal')
    active_tab = request.GET.get('tab', 'Patient')
    
    dept = request.user.profile.department
    hod_scope = request.user.profile.hod_scope
    hod_state = request.user.profile.assigned_state
    hod_facility = request.user.profile.assigned_facility
    pilihan_negeri, pilihan_klinik = request.hod.state, request.hod.clinic
    clinics, centers = clinic_directory()
    senarai_negeri = list(centers)
    klinik_tersedia = request.hod.sites(clinics)
    senarai_klinik = ['All Clinics'] + [site['name'] for site in klinik_tersedia]
    is_facility_locked = request.hod.facility_locked
    is_state_locked = (hod_scope == 'STATE')
    
    hod_name = f"{request.user.first_name} {request.user.last_name}".strip()
    if not hod_name:
        hod_name = request.user.username
    hod_facility_label = _hod_scope_label(hod_scope, hod_state, hod_facility)

    # --- 3. TAPIS DOKTOR & KIRA STATISTIK (USER SEBENAR) ---
    senarai_doktor, staff_by_label = request.hod.picker
    semua_markah = [
        calculate_pri_score(staf).get('pri_score', 85)
        for staf in staff_by_label.values()
    ]

    pilihan_doktor = request.hod.label
    selected_staff = request.hod.selected

    # ==========================================
    # LOGIK INTEGRASI MyPSQ HOD (ROLLING 3-MONTH SURVEILLANCE - DATA HONESTY)
    # ==========================================
    target_user = selected_staff
    mypsq_rolling = get_mypsq_rolling_profile(target_user, window_days=90, target_pct=80.0)

    if target_user:
        window_start = timezone.localdate() - timedelta(days=89)
        mypsq_feedbacks = MyPSQFeedback.objects.filter(
            doctor=target_user,
            created_at__date__gte=window_start,
        ).order_by('-created_at')
    else:
        mypsq_feedbacks = MyPSQFeedback.objects.none()

    mypsq_count = mypsq_rolling['response_count']
    mypsq_avg_score = mypsq_rolling['avg_score'] if mypsq_rolling['has_data'] else 0.0
    mypsq_pct = int(round(mypsq_rolling['score_pct'])) if mypsq_rolling['has_data'] else 0
    dim_scores = mypsq_rolling['dim_scores']

    # Lukis Graf Garis (Line Chart) Rolling 3-Month MyPSQ (%) vs Sasaran Jabatan 80%
    fig_mypsq = go.Figure()
    # Jalur zon warna halus untuk menonjolkan paras pencapaian sasaran jabatan
    fig_mypsq.add_hrect(y0=80, y1=110, fillcolor="rgba(22, 163, 74, 0.06)", line_width=0)
    fig_mypsq.add_hrect(y0=70, y1=80, fillcolor="rgba(217, 119, 6, 0.07)", line_width=0)
    fig_mypsq.add_hrect(y0=0, y1=70, fillcolor="rgba(220, 38, 38, 0.05)", line_width=0)

    fig_mypsq.add_hline(
        y=80.0,
        line_dash="dash",
        line_width=2,
        line_color="#16a34a",
        annotation_text="Sasaran Jabatan (80% / 4.0★)",
        annotation_position="top left",
        annotation_font=dict(color="#15803d", size=11, weight="bold"),
        annotation_bgcolor="rgba(220, 252, 231, 0.94)",
        annotation_bordercolor="#86efac",
        annotation_borderwidth=1,
        annotation_borderpad=3,
    )
    m_series = mypsq_rolling.get('monthly_series', [])
    if any(pt['score_pct'] is not None for pt in m_series):
        x_months = [pt['month_label'] for pt in m_series]
        y_scores = [pt['score_pct'] for pt in m_series]
        text_labels = [
            f"{pt['score_pct']:.0f}% ({pt['avg_score']:.1f}★)"
            if pt['score_pct'] is not None else "No Data"
            for pt in m_series
        ]
        text_positions = [
            'top left' if idx == len(x_months) - 1 else 'top center'
            for idx in range(len(x_months))
        ]
        point_colors = [
            '#94a3b8' if pt['score_pct'] is None
            else ('#16a34a' if pt['score_pct'] >= 80.0 else ('#d97706' if pt['score_pct'] >= 70.0 else '#dc2626'))
            for pt in m_series
        ]
        fig_mypsq.add_trace(go.Scatter(
            x=x_months,
            y=y_scores,
            mode='lines+markers+text',
            connectgaps=True,
            fill='tozeroy',
            fillcolor='rgba(109, 62, 196, 0.11)',
            text=text_labels,
            textposition=text_positions,
            textfont=dict(color='#150a35', size=11.5, weight='bold'),
            cliponaxis=False,
            line=dict(color='#6d3ec4', width=4),
            marker=dict(
                size=13,
                color=point_colors,
                symbol='circle',
                line=dict(color='#ffffff', width=2.5),
            ),
            name='MyPSQ Score (%)',
        ))
    else:
        fig_mypsq.add_trace(go.Scatter(
            x=[pt['month_label'] for pt in m_series] or ["90-Day Window"],
            y=[None] * max(1, len(m_series)),
            mode='markers',
            name='Tiada Maklum Balas',
        ))

    fig_mypsq.update_layout(
        height=275,
        margin=dict(t=40, b=24, l=44, r=42),
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(250, 248, 255, 0.55)',
        font=dict(color="#150a35"),
        yaxis=dict(range=[0, 120], gridcolor='#e7dff2', gridwidth=1, title='Satisfaction (%)'),
        xaxis=dict(showgrid=True, gridcolor='rgba(109, 62, 196, 0.08)'),
        showlegend=False,
    )
    mypsq_trend_chart_html = fig_mypsq.to_html(
        full_html=False, include_plotlyjs=False, config={'displayModeBar': False}
    )

    # --- PENGIRAAN STATISTIK DINAMIK ---
    active_facilities = len(klinik_tersedia) if pilihan_klinik == "All Clinics" else 1
    total_staff = len(senarai_doktor)
    avg_performance = int(sum(semua_markah) / len(semua_markah)) if semua_markah else 0
    
    # Guna import global tanpa mendefinisikan semula 'import random' tempatan
    random.seed(total_staff)
    evaluations_completed = total_staff * random.randint(3, 6)

    # --- PEMBOLEHUBAH HTML ---
    radar_chart_html = ""
    ei_chart_html = ""
    team_360_html = ""
    team_scatter_html = ""
    
    pts_gen, pts_proc, pts_cons = 0, 0, 0 # Pembolehubah untuk point breakdown

    # 1. VISUALISASI UTAMA (PILIHAN 3: POLAR AREA / ROSE CHART)
    kategori_radar = ['Patient Experience', 'Emotional Intelligence', 'Teamwork', 'Mentorship', 'Communication']
    
    if selected_staff:
        random.seed(pilihan_doktor + "softskills")
        markah_radar = [random.randint(65, 95) for _ in range(5)]
    else:
        markah_radar = [0, 0, 0, 0, 0]
    
    # 5 tona warna pelbagai untuk nampak menarik (TEMA ROSE KORPORAT)
    warna_rose = ['#150a35', '#6d3ec4', '#e11d48', '#fb7185', '#fecdd3']

    fig_rose = go.Figure()
    fig_rose.add_trace(go.Barpolar(
        r=markah_radar,
        theta=kategori_radar,
        marker_color=warna_rose,
        marker_line_color='white',
        marker_line_width=2,
        opacity=0.85
    ))

    fig_rose.update_layout(
        polar=dict(
            radialaxis=dict(visible=True, range=[0, 100], showgrid=True, gridcolor='#e2e8f0'),
            angularaxis=dict(showgrid=True, gridcolor='#e2e8f0', linecolor='#e2e8f0', tickfont=dict(size=11, color='#2b3674', weight='bold'), direction='clockwise')
        ),
        showlegend=False, height=320, margin=dict(t=30, b=30, l=30, r=30), paper_bgcolor='rgba(0,0,0,0)'
    )
    radar_chart_html = fig_rose.to_html(full_html=False, include_plotlyjs=False, config={'displayModeBar': False})
    # 2. LOGIK TAB KANDUNGAN
    # Gunakan staf sebenar yang telah diselesaikan oleh picker.
    target_user = selected_staff

    ei_wellness = get_ei_wellness_profile(target_user, window_days=365)
    ei_trend_chart_html = ""
    if active_tab == 'EI':
        ei_comp = [d['label'] for d in ei_wellness['domains']]
        ei_scores = ei_wellness['domain_values']

        # 1. Radar Chart 4 Domain EI (HOD Surveillance)
        fig_ei_radar = go.Figure()
        fig_ei_radar.add_trace(go.Scatterpolar(
            r=ei_scores + [ei_scores[0]],
            theta=ei_comp + [ei_comp[0]],
            fill='toself' if ei_wellness['has_data'] else 'none',
            fillcolor='rgba(109, 62, 196, 0.20)',
            line=dict(color='#6d3ec4', width=3),
            marker=dict(size=9, color='#150a35', line=dict(color='white', width=2)),
            name='EI Domain Profile',
        ))
        fig_ei_radar.update_layout(
            polar=dict(
                bgcolor='#faf8ff',
                radialaxis=dict(visible=True, range=[0, 100], gridcolor='#e7dff2', tickfont=dict(size=9.5, color='#150a35')),
                angularaxis=dict(gridcolor='#e7dff2', linecolor='#e7dff2', tickfont=dict(size=11, color='#150a35', weight='bold')),
            ),
            showlegend=False,
            height=280,
            margin=dict(t=25, b=25, l=45, r=45),
            paper_bgcolor='rgba(0,0,0,0)',
        )
        ei_chart_html = fig_ei_radar.to_html(
            full_html=False, include_plotlyjs=False, config={'displayModeBar': False}
        )

        # 2. Graf Garis Trend EWMA Kesejahteraan EI (Tanpa Nota Refleksi)
        fig_ei_trend = go.Figure()
        fig_ei_trend.add_hline(y=75.0, line_dash="dot", line_color="#16a34a", annotation_text="Resilient Zone (75%)")
        fig_ei_trend.add_hline(y=60.0, line_dash="dash", line_color="#dc2626", annotation_text="Support Threshold (60%)")
        if ei_wellness['has_data']:
            x_ei = [d.strftime("%d %b") for d in ei_wellness['dates']]
            y_ei = ei_wellness['ewma_series']
            fig_ei_trend.add_trace(go.Scatter(
                x=x_ei,
                y=y_ei,
                mode='lines+markers',
                line=dict(color='#6d3ec4', width=3, shape='spline'),
                marker=dict(size=8, color='#150a35', line=dict(color='white', width=1.5)),
                name='EWMA EI Trend',
            ))
        else:
            fig_ei_trend.add_trace(go.Scatter(
                x=["Tiada Data"], y=[None], mode='markers', name='No Data'
            ))
        fig_ei_trend.update_layout(
            height=340,
            margin=dict(t=32, b=28, l=45, r=24),
            paper_bgcolor='rgba(0,0,0,0)',
            plot_bgcolor='rgba(250, 248, 255, 0.55)',
            yaxis=dict(range=[0, 108], gridcolor='#e7dff2', title='Composite (%)'),
            xaxis=dict(showgrid=True, gridcolor='rgba(109, 62, 196, 0.08)'),
            showlegend=False,
        )
        ei_trend_chart_html = fig_ei_trend.to_html(
            full_html=False, include_plotlyjs=False, config={'displayModeBar': False}
        )

    teamwork_profile = get_teamwork_recognition_profile(target_user, window_days=365)
    kudos_leaderboard = []
    if active_tab == 'Teamwork':
        kudos_leaderboard = build_department_kudos_leaderboard(
            staff_by_label.values(),
            selected_user=target_user,
            window_days=365,
            target_points=30.0,
        )

        cat_items = list(reversed(teamwork_profile['category_breakdown']))
        cat_labels = [item['label'] for item in cat_items]
        cat_pts = [item['points'] for item in cat_items]
        x_max_tw = max(15, (max(cat_pts) + 5) if cat_pts else 15)

        fig_team = go.Figure(go.Bar(
            x=cat_pts,
            y=cat_labels,
            orientation='h',
            marker=dict(color='#6d3ec4', cornerradius=5),
            text=[f"{p} pts" if p > 0 else "0" for p in cat_pts],
            textposition='outside',
            textfont=dict(color='#150a35', size=10.5, weight='bold'),
        ))
        fig_team.update_layout(
            height=290,
            margin=dict(t=15, b=25, l=10, r=40),
            paper_bgcolor='rgba(0,0,0,0)',
            plot_bgcolor='rgba(0,0,0,0)',
            font=dict(color="#150a35"),
            xaxis=dict(range=[0, x_max_tw], showgrid=True, gridcolor='#e7dff2', title='Kudos Points (Ceiling: 30 Pts)'),
            yaxis=dict(showgrid=False, tickfont=dict(size=10, color='#150a35', weight='bold')),
            showlegend=False,
        )
        team_360_html = fig_team.to_html(
            full_html=False, include_plotlyjs=False, config={'displayModeBar': False}
        )

    context = {
        'sub_module': sub_module,
        'active_tab': active_tab,
        'senarai_negeri': senarai_negeri,
        'pilihan_negeri': pilihan_negeri,
        'senarai_klinik': senarai_klinik,      
        'pilihan_klinik': pilihan_klinik,       
        'senarai_doktor': senarai_doktor,
        'pilihan_doktor': pilihan_doktor,
        'staff_options': staff_by_label.items(),
        'pilihan_doktor_username': (
            selected_staff.username if selected_staff else ''
        ),
        'radar_chart_html': radar_chart_html,
        'ei_chart_html': ei_chart_html,
        'team_360_html': team_360_html,
        'team_scatter_html': team_scatter_html,
        't_view': request.GET.get('t_view', '360'),
        't_filter': request.GET.get('t_filter', 'Month'),
        'pts_gen': pts_gen, 'pts_proc': pts_proc, 'pts_cons': pts_cons,
        'active_facilities': active_facilities,
        'total_staff': total_staff,
        'avg_performance': avg_performance,
        'evaluations_completed': evaluations_completed,
        'dept': dept,
        'is_facility_locked': is_facility_locked,
        'is_state_locked': is_state_locked,
        'hod_scope': hod_scope,
        'hod_name': hod_name,
        'hod_facility_label': hod_facility_label,
        
        # --- DATA MyPSQ, EI, TEAMWORK & MENTORSHIP SURVEILLANCE UNTUK PORTAL HOD ---
        'mentorship_profile': get_mentorship_trajectory_profile(target_user),
        'pending_mentorship_sessions': (
            list(
                MentorshipSession.objects.filter(
                    mentor=target_user,
                    participant_role='mentor',
                    is_verified=False,
                ).order_by('-session_date', '-id')
            )
            if target_user else []
        ),
        'verified_mentorship_sessions': (
            list(
                MentorshipSession.objects.filter(
                    mentor=target_user,
                    participant_role='mentor',
                    is_verified=True,
                ).order_by('-session_date', '-id')[:10]
            )
            if target_user else []
        ),
        'teamwork_profile': teamwork_profile,
        'kudos_leaderboard': kudos_leaderboard,
        'ei_wellness': ei_wellness,
        'ei_trend_chart_html': ei_trend_chart_html,
        'mypsq_rolling': mypsq_rolling,
        'mypsq_trend_chart_html': mypsq_trend_chart_html,
        'mypsq_avg_score': mypsq_avg_score,
        'mypsq_pct': mypsq_pct,
        'mypsq_count': mypsq_count,
        'mypsq_feedbacks': mypsq_feedbacks,
        'dim_scores': dim_scores,
    }
    hod_module_alerts, hod_pillar_alerts = _build_hod_10_module_alerts(target_user)
    context['hod_module_alerts'] = hod_module_alerts
    context['hod_pillar_alerts'] = hod_pillar_alerts
    return render(request, 'dashboard/interpersonal_view.html', context)

# ==========================================
# MODUL STAFF (Staff PORTAL)
# ==========================================
def _parse_int(value, default=0):
    """Tukar nilai POST kepada int tanpa menyebabkan ValueError."""
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _parse_float(value, default=0.0):
    """Tukar nilai POST kepada float tanpa menyebabkan ValueError."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _parse_date_value(value, default=None):
    """Terima format YYYY-MM-DD daripada <input type='date'>."""
    if not value:
        return default
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return default


def _parse_datetime_value(value, default=None):
    """Terima format datetime-local dan pulangkan datetime timezone-aware."""
    if not value:
        return default
    try:
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except (TypeError, ValueError):
        return default

    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(
            parsed,
            timezone.get_default_timezone(),
        )
    return parsed


# Nilai checkbox q1-q3 mesti sepadan dengan atribut value dalam _clinical.html.
POLICY_MULTI_OPTIONS = {
    1: (
        'ascvd',
        'visual',
        'neuro',
        'renal',
        'foot',
        'sexual',
    ),
    2: (
        'bmi_waist',
        'eye_retinopathy',
        'foot_exam',
        'neuropathy',
    ),
    3: (
        'family_history',
        'lifestyle',
        'comorbid',
        'obstetric',
    ),
}

POLICY_DOMAIN_QUESTIONS = {
    'a': (1, 2),
    'b': (3, 4, 5, 6, 7),
    'c': (8, 9, 10),
    'd': (11, 12, 13),
    'e': (14, 15, 16, 17, 18, 19, 20),
}


MAX_CPD_CERTIFICATE_SIZE = 5 * 1024 * 1024
ALLOWED_CPD_CERTIFICATE_EXTENSIONS = ['pdf', 'jpg', 'jpeg', 'png']
CPD_CERTIFICATE_SIGNATURES = {
    'pdf': (b'%PDF-',),
    'jpg': (b'\xff\xd8\xff',),
    'jpeg': (b'\xff\xd8\xff',),
    'png': (b'\x89PNG\r\n\x1a\n',),
}


def _validate_cpd_certificate(uploaded_file):
    """
    Sahkan sijil CPD di server sebelum disimpan.

    Semakan merangkumi saiz, sambungan fail, dan magic bytes asas supaya
    fail yang hanya ditukar nama tidak diterima.
    """
    if not uploaded_file:
        return

    if uploaded_file.size == 0:
        raise ValidationError('Fail sijil kosong.')

    if uploaded_file.size > MAX_CPD_CERTIFICATE_SIZE:
        raise ValidationError('Saiz fail sijil melebihi 5MB.')

    try:
        FileExtensionValidator(ALLOWED_CPD_CERTIFICATE_EXTENSIONS)(uploaded_file)
    except ValidationError:
        raise ValidationError(
            'Sijil mesti dalam format PDF, JPG, atau PNG.'
        ) from None

    extension = uploaded_file.name.rsplit('.', 1)[-1].lower()
    header = uploaded_file.read(8)
    uploaded_file.seek(0)

    signatures = CPD_CERTIFICATE_SIGNATURES.get(extension, ())
    if not any(header.startswith(signature) for signature in signatures):
        raise ValidationError(
            'Kandungan fail tidak sepadan dengan format sijil yang dibenarkan.'
        )


FMS_KUDOS_POINT_MAP = {
    'Consultation based on subspecialty/AOI': 5,
    'Accepting referrals from other FMS': 5,
    'Covering inter / intrafacility FMS': 5,
    'Non-clinical consultation': 3,
    'Research /Innovation related support': 3,
    'Sharing resources – drugs, staff, lab': 3,
    'Clinical-related activities': 3,
    'General clinical consultation': 3,
}


def _kudos_category_points(value):
    """Pulangkan (kategori FMS rasmi, mata) dengan sokongan rekod terdahulu."""
    legacy_mapping = {
        'Shift Cover & Ward Relief': 5,
        'Emergency & On-Call Assistance': 5,
        'Clinical Knowledge Sharing & CME': 3,
        'Empathy & Team Moral Support': 3,
    }
    cleaned = (value or '').strip()
    if cleaned in FMS_KUDOS_POINT_MAP:
        return cleaned[:50], FMS_KUDOS_POINT_MAP[cleaned]
    if cleaned in legacy_mapping:
        return cleaned[:50], legacy_mapping[cleaned]
    return (cleaned or 'General clinical consultation')[:50], 3


MENTORSHIP_DURATION_HOURS = {
    '30 mins': 0.5,
    '1 Hour': 1.0,
    '2 Hours': 2.0,
}


def _mentor_duration_hours(value):
    """Tukar pilihan durasi mentorship yang sah kepada jam."""
    selected = _required_choice(
        value,
        MENTORSHIP_DURATION_HOURS,
        'Session Duration',
    )
    return MENTORSHIP_DURATION_HOURS[selected]


# Nilai di bawah mesti sepadan dengan atribut value dalam _clinical.html.
CTS_FACILITIES = ('Heart Center IJN', 'Hospital Utama')
FMS_FACILITIES = ('Klinik Kesihatan Medong', 'Klinik Kesihatan Bandar')
CTS_PROCEDURES = (
    'LIMA-LAD Procedure',
    'CABG (Coronary Artery Bypass Graft)',
    'Valve Replacement',
    'Aortic Surgery',
    'Congenital Heart Surgery',
)
FMS_CONDITIONS = (
    'Type 2 Diabetes Mellitus (T2DM)',
    'Hypertension',
    'Asthma / COPD',
    'Dyslipidaemia',
)
CTS_PRIMARY_DIAGNOSES = (
    'Coronary Artery Disease (CAD)',
    'Valvular Heart Disease',
    'Aortic Aneurysm / Dissection',
    'Congenital Heart Defect',
)
CTS_PREVIOUS_INTERVENTIONS = (
    'None',
    'Previous PCI / Stenting',
    'Previous CABG',
    'Previous Valve Surgery',
)
CTS_CORONARY_ANATOMY = (
    'Single Vessel Disease',
    'Double Vessel Disease',
    'Triple Vessel Disease (TVD)',
    'Left Main Disease',
)
CTS_NYHA_CLASSES = ('I', 'II', 'III', 'IV')
FMS_DURATION_ILLNESS = (
    'Newly Diagnosed (<1 Year)',
    '1–5 Years',
    'More than 5–10 Years',
    'More than 10 Years',
    # Legacy labels retained for stored-record and POST compatibility.
    'Newly Diagnosed (< 1 Year)',
    '1 - 5 Years',
    '> 5 Years',
)
CTS_COMORBIDITIES = (
    'Diabetes (on Insulin)',
    'Hypertension',
    'Dyslipidaemia',
    'Renal Impairment (Dialysis)',
    'COPD / Asthma',
    'Extracardiac Arteriopathy',
    'Previous Stroke / TIA',
    'Active Smoker',
)
FMS_COMORBIDITIES = (
    'Active Smoker',
    'Obesity (BMI > 27.5)',
    'Ischaemic Heart Disease',
    'Chronic Kidney Disease (CKD)',
    'Diabetic Retinopathy',
    'Severe Mental Illness',
    'Palliative Care',
)
CLINICAL_COMORBIDITY_NONE = 'None'
BP_PATTERN = re.compile(r'^\s*(\d{1,3})\s*/\s*(\d{1,3})\s*$')

PRODUCTIVITY_PUNCTUALITY_RATES = {
    'On-Time': 100.0,
    'Slight Delay': 85.0,
    'Ward Round Extension': 70.0,
}
INNOVATION_TYPES = (
    'Research',
    'Clinical Trial',
    'Technology Adoption',
    'Publication',
)
INNOVATION_RESEARCH_ROLES = (
    'Principle Investigator (PI)',
    'Co-Investigator',
)
INNOVATION_TRIAL_PHASES = (
    'Phase I',
    'Phase II',
    'Phase III',
    'Phase IV (Post-Market)',
)
INNOVATION_TRIAL_STATUSES = (
    'Active',
    'Closed',
)
INNOVATION_PROFICIENCY_LEVELS = (
    'Amateur (Learning)',
    'Intermediate (Independent)',
    'Expert (Trainer)',
)
EI_DOMAIN_FIELDS = (
    ('ei_self_awareness', 'self_awareness_score', 'Self-Awareness'),
    ('ei_regulation', 'self_regulation_score', 'Self-Regulation'),
    ('ei_empathy', 'empathy_score', 'Empathy'),
    ('ei_deescalation', 'deescalation_score', 'De-escalation'),
)
EI_TRIGGER_EVENTS = (
    'Aggressive Patient/Attendant',
    'Critical Patient Mortality',
    'On-Call Fatigue & Workload',
    'Inter-departmental Miscommunication',
)
EI_COPING_STRATEGIES = (
    'De-escalation Protocol Applied',
    'Peer Debriefing Session',
    'Short Tactical Pause',
    'HOD Consultation',
)
MENTORSHIP_ROLES = tuple(
    value for value, _label in MentorshipSession.ROLE_CHOICES
)
MENTORSHIP_DOMAINS = (
    'Post-grad students',
    'SWE',
    'Medical students',
    'Attachment doctors',
    'Credentialing & Privileging',
    'Others',
    'Bedside Clinical Supervision',
    'Postgraduate & Parallel Pathway',
    'On-Call Coping & Stress Adaptation',
    'Audit & Research Guidance',
)


def _required_choice(value, allowed, label):
    """Sahkan pilihan daripada whitelist dan pulangkan teks asal."""
    selected = (value or '').strip()
    if not selected:
        raise ValidationError(f'{label} diperlukan.')
    if selected not in allowed:
        raise ValidationError(f'{label} tidak sah.')
    return selected


def _optional_choice(value, allowed, label):
    """Sahkan pilihan optional; kosong menjadi None."""
    selected = (value or '').strip()
    if not selected:
        return None
    if selected not in allowed:
        raise ValidationError(f'{label} tidak sah.')
    return selected


def _required_float(value, label, minimum=None, maximum=None):
    """Tukar input wajib kepada float dan sahkan julatnya."""
    raw = (value or '').strip()
    if not raw:
        raise ValidationError(f'{label} diperlukan.')
    try:
        parsed = float(raw)
    except (TypeError, ValueError):
        raise ValidationError(f'{label} mesti nombor yang sah.') from None

    if not math.isfinite(parsed):
        raise ValidationError(f'{label} mesti nombor yang sah.')
    if minimum is not None and maximum is not None:
        if parsed < minimum or parsed > maximum:
            raise ValidationError(
                f'{label} mesti antara {minimum:g} hingga {maximum:g}.'
            )
    elif minimum is not None and parsed < minimum:
        raise ValidationError(f'{label} mesti sekurang-kurangnya {minimum:g}.')
    elif maximum is not None and parsed > maximum:
        raise ValidationError(f'{label} tidak boleh melebihi {maximum:g}.')
    return parsed


def _optional_float(value, label, minimum=None, maximum=None):
    """Tukar input optional kepada float; kosong menjadi None."""
    raw = (value or '').strip()
    if not raw:
        return None
    return _required_float(raw, label, minimum, maximum)


def _required_date(value, label):
    """Sahkan tarikh wajib daripada input type=date."""
    parsed = _parse_date_value(value)
    if parsed is None:
        raise ValidationError(f'{label} tidak sah atau kosong.')
    return parsed


def _optional_date(value, label):
    """Sahkan tarikh optional; kosong menjadi None, format salah ditolak."""
    raw = (value or '').strip()
    if not raw:
        return None
    parsed = _parse_date_value(raw)
    if parsed is None:
        raise ValidationError(f'{label} tidak sah.')
    return parsed


def _optional_text(value, max_length=None):
    """Bersihkan teks optional; kosong menjadi None."""
    cleaned = (value or '').strip()
    if not cleaned:
        return None
    return cleaned[:max_length] if max_length else cleaned


def _required_text(value, label, max_length=None):
    """Bersihkan teks wajib dan pastikan ia tidak kosong."""
    cleaned = _optional_text(value, max_length)
    if not cleaned:
        raise ValidationError(f'{label} diperlukan.')
    return cleaned


def _optional_int(value, label, minimum=None, maximum=None):
    """Tukar input optional kepada int dan sahkan julatnya."""
    raw = (value or '').strip()
    if not raw:
        return None
    try:
        parsed = int(raw)
    except (TypeError, ValueError):
        raise ValidationError(f'{label} mesti nombor bulat yang sah.') from None

    if minimum is not None and maximum is not None:
        if parsed < minimum or parsed > maximum:
            raise ValidationError(
                f'{label} mesti antara {minimum} hingga {maximum}.'
            )
    elif minimum is not None and parsed < minimum:
        raise ValidationError(f'{label} mesti sekurang-kurangnya {minimum}.')
    elif maximum is not None and parsed > maximum:
        raise ValidationError(f'{label} tidak boleh melebihi {maximum}.')
    return parsed


def _required_int(value, label, minimum=None, maximum=None):
    """Tukar input wajib kepada int dan sahkan julatnya."""
    parsed = _optional_int(value, label, minimum=minimum, maximum=maximum)
    if parsed is None:
        raise ValidationError(f'{label} diperlukan.')
    return parsed


def _parse_bp(value):
    """Pecahkan '135/85' kepada systolic dan diastolic yang sah."""
    raw = (value or '').strip()
    if not raw:
        raise ValidationError('Tekanan darah diperlukan.')

    match = BP_PATTERN.match(raw)
    if not match:
        raise ValidationError(
            'Tekanan darah mesti dalam format SBP/DBP, contoh 135/85.'
        )

    systolic, diastolic = (int(part) for part in match.groups())
    if not (50 <= systolic <= 300 and 30 <= diastolic <= 200):
        raise ValidationError(
            'Tekanan darah di luar julat: systolic 50-300, diastolic 30-200.'
        )
    if systolic <= diastolic:
        raise ValidationError(
            'Systolic BP mesti lebih tinggi daripada diastolic BP.'
        )
    return systolic, diastolic


def _normalise_comorbidities(values, allowed):
    """Kekalkan pilihan whitelist, buang duplicate/None/unknown."""
    selected = {
        str(value).strip()
        for value in (values or [])
        if str(value).strip()
    }
    if not selected or selected == {CLINICAL_COMORBIDITY_NONE}:
        return []
    return [option for option in allowed if option in selected]


def _demo_fms_facilities(profile):
    """None preserves the standard form. An empty demo assignment fails closed."""
    if directory_source() != 'synthetic':
        return None
    return tuple(
        site['name'] for site in clinic_directory()[0]
        if profile.department == 'FMS' and site['state'] == profile.assigned_state
        and site['name'] == profile.assigned_facility
    )


def _save_clinical_procedure(request, form_type, profile):
    """Validasi dan simpan satu rekod klinikal CTS/FMS."""
    if form_type == 'skills':
        clinical_domain = (
            'CTS'
            if (getattr(profile, 'department', '') or '').upper() == 'CTS'
            else 'FMS'
        )
    else:
        clinical_domain = 'CTS' if form_type == 'skills_cts' else 'FMS'

    if profile.department in {'FMS', 'CTS'} and profile.department != clinical_domain:
        raise ValidationError('Borang klinikal tidak sepadan dengan kepakaran profil.')

    procedure_date = _required_date(
        request.POST.get('procedure_date'),
        'Tarikh prosedur',
    )

    raw_nric = (request.POST.get('patient_nric') or '').strip()
    raw_mrn = (request.POST.get('patient_id') or '').strip()
    hashed_ref = _hash_patient_ref(raw_nric or raw_mrn) if (raw_nric or raw_mrn) else None

    is_followup = False
    patient_token = None
    if clinical_domain == 'CTS':
        score_val = _required_float(
            request.POST.get('score'),
            'Skor prosedur',
            minimum=0.0,
            maximum=100.0,
        )
        facility = _required_choice(
            request.POST.get('facility'),
            CTS_FACILITIES,
            'Hospital / Center',
        )
        proc_name = _required_choice(
            request.POST.get('procedure_name'),
            CTS_PROCEDURES,
            'Procedure Performed',
        )
        primary_diagnosis = _required_choice(
            request.POST.get('primary_diagnosis'),
            CTS_PRIMARY_DIAGNOSES,
            'Primary Diagnosis',
        )
        previous_intervention = _optional_choice(
            request.POST.get('previous_intervention'),
            CTS_PREVIOUS_INTERVENTIONS,
            'Previous Cardiac Intervention',
        )
        comorbidities = _normalise_comorbidities(
            request.POST.getlist('comorbidities'),
            CTS_COMORBIDITIES,
        )
        lvef_percent = _required_float(
            request.POST.get('lvef_percent'),
            'LVEF',
            minimum=1.0,
            maximum=100.0,
        )
        coronary_anatomy = _optional_choice(
            request.POST.get('coronary_anatomy'),
            CTS_CORONARY_ANATOMY,
            'Coronary Anatomy',
        )
        nyha_class = _required_choice(
            request.POST.get('nyha_class'),
            CTS_NYHA_CLASSES,
            'NYHA Functional Class',
        )
        duration_illness = None
        systolic_bp = None
        diastolic_bp = None
        hba1c_percent = None
        ldl_mmol_l = None
        target_achieved = None
        # Medan renal/komplikasi hanya diisi oleh borang FMS.
        serum_creatinine = None
        egfr = None
        ckd_stage = None
        urine_microalbumin = None
        visual_acuity = None
        fundus_result = None
        fundus_date = None
        foot_exam_risk = None
        foot_exam_date = None
        ecg_result = None
        ecg_date = None
        cxr_result = None
        cxr_date = None
        fatty_liver = None
        fatty_liver_date = None
        ed_screening = None
        dietitian_referral_date = None
    else:
        raw_ccms_id = _optional_text(
            request.POST.get('patient_ccms_id'), max_length=50,
        )
        raw_tpc_id = _optional_text(
            request.POST.get('patient_tpc_id'), max_length=50,
        )
        if not raw_nric or not normalise_patient_identifier(raw_nric):
            raise ValidationError('No. NRIC wajib diisi.')
        if raw_ccms_id:
            raise ValidationError(
                'CCMS ID belum dapat disimpan tanpa perubahan skema. '
                'Sila kosongkan medan CCMS ID.'
            )
        if raw_tpc_id:
            raise ValidationError(
                'TPC ID belum dapat disimpan tanpa perubahan skema. '
                'Sila kosongkan medan TPC ID.'
            )

        demo_sites = _demo_fms_facilities(profile)
        # The shared date parser accepts timestamp prefixes. FMS uses date inputs.
        for field in ('procedure_date', 'fundus_date', 'foot_exam_date', 'ecg_date',
                      'cxr_date', 'fatty_liver_date', 'dietitian_referral_date'):
            raw_date = (request.POST.get(field) or '').strip()
            if raw_date and not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', raw_date):
                raise ValidationError('Gunakan format tarikh YYYY-MM-DD.')
        facility = _required_choice(
            request.POST.get('facility'),
            FMS_FACILITIES if demo_sites is None else demo_sites,
            'Clinic Location',
        )
        proc_name = _required_choice(
            request.POST.get('procedure_name'),
            FMS_CONDITIONS,
            'Primary Chronic Disease Monitored',
        )
        duration_illness = _optional_choice(
            request.POST.get('duration_illness'),
            FMS_DURATION_ILLNESS,
            'Duration of Illness',
        )
        comorbidities = _normalise_comorbidities(
            request.POST.getlist('comorbidities'),
            FMS_COMORBIDITIES,
        )
        systolic_bp, diastolic_bp = _parse_bp(
            request.POST.get('bp')
        )
        hba1c_percent = _optional_float(
            request.POST.get('hba1c_percent'),
            'HbA1c', minimum=0,
        )
        ldl_mmol_l = _optional_float(
            request.POST.get('ldl_mmol_l'),
            'LDL Cholesterol', minimum=0,
        )

        # Renal Profile & Complication Screening Data
        serum_creatinine = _optional_float(request.POST.get('serum_creatinine'), 'Serum Creatinine', 10, 1500)
        egfr = _optional_float(request.POST.get('egfr'), 'eGFR', 1, 200)
        for label, reading, precision in (
            ('HbA1c', hba1c_percent, 1), ('LDL', ldl_mmol_l, 1),
            ('Serum Creatinine', serum_creatinine, 0), ('eGFR', egfr, 1),
        ):
            if reading is not None and round(reading, precision) != reading:
                raise ValidationError(f'{label} membenarkan maksimum {precision} tempat perpuluhan.')
        ckd_stage = _optional_text(request.POST.get('ckd_stage'), max_length=30)
        urine_microalbumin = _optional_text(request.POST.get('urine_microalbumin'), max_length=30)

        visual_acuity = _optional_text(request.POST.get('visual_acuity'), max_length=50)
        fundus_result = _optional_text(request.POST.get('fundus_result'), max_length=50)
        fundus_date = _optional_date(request.POST.get('fundus_date'), 'Fundus Date')
        foot_exam_risk = _optional_text(request.POST.get('foot_exam_risk'), max_length=50)
        foot_exam_date = _optional_date(request.POST.get('foot_exam_date'), 'Foot Exam Date')
        ecg_result = _optional_text(request.POST.get('ecg_result'), max_length=50)
        ecg_date = _optional_date(request.POST.get('ecg_date'), 'ECG Date')
        cxr_result = _optional_text(request.POST.get('cxr_result'), max_length=50)
        cxr_date = _optional_date(request.POST.get('cxr_date'), 'CXR Date')
        fatty_liver = _optional_text(request.POST.get('fatty_liver'), max_length=30)
        fatty_liver_date = _optional_date(request.POST.get('fatty_liver_date'), 'Fatty Liver Date')
        ed_screening = _optional_text(request.POST.get('ed_screening'), max_length=30)
        dietitian_referral_date = _optional_date(request.POST.get('dietitian_referral_date'), 'Dietitian Referral Date')

        # NRIC ialah pengenal utama. MRN/token sedia ada dikekalkan untuk
        # keserasian carian dan lawatan susulan.
        owned = ProcedureLog.objects.filter(officer=request.user, clinical_domain='FMS')
        nric_tokens = patient_lookup_tokens(raw_nric)
        nric_matches = set(
            owned.filter(patient_ref__in=nric_tokens)
            .order_by().values_list('patient_ref', flat=True).distinct()[:2]
        )
        if len(nric_matches) > 1:
            raise ValidationError('Rujukan pesakit tidak dapat disahkan.')

        token_input = None
        mrn_matches = set()
        if raw_mrn:
            token_input = re.fullmatch(
                r'(?:REF2-[0-9A-F]{32}|REF-[0-9A-F]{16}|CASE-[0-9A-F]{24})', raw_mrn,
            )
            tokens = [raw_mrn] if token_input else patient_lookup_tokens(raw_mrn)
            mrn_matches = set(
                owned.filter(
                    doc_logs__officer=request.user,
                    doc_logs__patient_id__in=tokens,
                ).order_by().values_list('patient_ref', flat=True).distinct()[:2]
            )
            if len(mrn_matches) > 1 or (token_input and not mrn_matches):
                raise ValidationError('Rujukan pesakit tidak dapat disahkan.')

        identity_matches = nric_matches | mrn_matches
        if len(identity_matches) > 1:
            raise ValidationError('MRN dan NRIC tidak sepadan dengan rekod terdahulu.')
        prior_ref = next(iter(identity_matches), None)
        if prior_ref is None and identity_matches:
            raise ValidationError('Format rujukan terdahulu tidak dapat disahkan.')
        if prior_ref:
            if prior_ref not in nric_tokens:
                raise ValidationError('MRN dan NRIC tidak sepadan dengan rekod terdahulu.')
            hashed_ref = prior_ref
            if token_input:
                patient_token = raw_mrn
            is_followup = True
        else:
            hashed_ref = _hash_patient_ref(raw_nric)
            is_followup = False
        if request.POST.get('is_followup_visit') == '1' and not is_followup:
            raise ValidationError('Rujukan lawatan susulan tidak ditemui.')
        dm_type_raw = (request.POST.get('dm_type') or '').lower()
        is_t2dm_programme = (
            'type 2' in (proc_name or '').lower()
            or 't2dm' in (proc_name or '').lower()
            or 'type 2' in dm_type_raw
            or 't2dm' in dm_type_raw
        )
        if (
            not is_followup
            and is_t2dm_programme
            and (hba1c_percent is None or hba1c_percent <= 0)
        ):
            raise ValidationError(
                'HbA1c asas yang sah wajib diisi untuk pendaftaran '
                'pesakit T2DM baharu.'
            )
        target_raw = (request.POST.get('target') or '').strip()

        if is_followup:
            if target_raw in ('Yes', 'No'):
                target_achieved = (target_raw == 'Yes')
            else:
                bp_ok = (systolic_bp < 140 and diastolic_bp < 90)
                if hba1c_percent is not None:
                    target_achieved = (hba1c_percent < 7.0) and bp_ok
                else:
                    target_achieved = bp_ok
        else:
            # 1st Visit (Baseline): jika pilihan target tidak dihantar, simpan sebagai None (tiada penalti CUSUM)
            if target_raw in ('Yes', 'No'):
                target_achieved = (target_raw == 'Yes')
            else:
                target_achieved = None

        raw_score_str = (request.POST.get('score') or '').strip()
        if raw_score_str:
            score_val = _required_float(
                raw_score_str,
                'Skor prosedur',
                minimum=0.0,
                maximum=100.0,
            )
        else:
            if target_achieved is True:
                score_val = 100.0
            elif target_achieved is False:
                score_val = 75.0
            else:
                score_val = 85.0  # 1st Visit (Baseline Encounter)

        primary_diagnosis = _optional_text(request.POST.get('dm_type'), max_length=200)
        previous_intervention = None
        lvef_percent = None
        coronary_anatomy = None
        nyha_class = None

    with transaction.atomic():
        proc_obj = ProcedureLog.objects.create(
            officer=request.user,
            patient_ref=hashed_ref,
            clinical_domain=clinical_domain,
            facility=facility,
            procedure_name=proc_name,
            procedure_date=procedure_date,
            primary_diagnosis=primary_diagnosis,
            previous_intervention=previous_intervention,
            comorbidities=comorbidities,
            lvef_percent=lvef_percent,
            coronary_anatomy=coronary_anatomy,
            nyha_class=nyha_class,
            duration_illness=duration_illness,
            systolic_bp=systolic_bp,
            diastolic_bp=diastolic_bp,
            hba1c_percent=hba1c_percent,
            ldl_mmol_l=ldl_mmol_l,
            serum_creatinine=serum_creatinine,
            egfr=egfr,
            ckd_stage=ckd_stage,
            urine_microalbumin=urine_microalbumin,
            visual_acuity=visual_acuity,
            fundus_result=fundus_result,
            fundus_date=fundus_date,
            foot_exam_risk=foot_exam_risk,
            foot_exam_date=foot_exam_date,
            ecg_result=ecg_result,
            ecg_date=ecg_date,
            cxr_result=cxr_result,
            cxr_date=cxr_date,
            fatty_liver=fatty_liver,
            fatty_liver_date=fatty_liver_date,
            ed_screening=ed_screening,
            dietitian_referral_date=dietitian_referral_date,
            is_successful=True,
            complication_occurred=False,
            target_achieved=target_achieved,
            score=score_val,
        )

        # PENJANAAN TIKET DOKUMENTASI AUTOMATIK (SLA 4 JAM BERMULA)
        # Jangan simpan MRN/nama mentah dalam log dokumentasi.
        pt_mrn = (request.POST.get('patient_id') or '').strip()
        patient_token = patient_token or (
            _hash_patient_ref(pt_mrn)
            if pt_mrn
            else (hashed_ref or _hash_patient_ref(''))
        )

        DocumentationLog.objects.create(
            officer=request.user,
            procedure=proc_obj,
            patient_id=patient_token[:100],
            encounter_type=f"{proc_name} [{clinical_domain}]",
            encounter_at=timezone.now(),
            completed_at=None,
            delay_hours=0.0,
            is_completed=False,
            is_ontime=True
        )

    return clinical_domain, proc_name, score_val, procedure_date, is_followup


def _average_reflection_domains(reflections):
    """Purata setiap domain EI; None jika tiada nilai sah untuk domain itu."""
    averages = []
    for _post_key, field_name, _label in EI_DOMAIN_FIELDS:
        values = [
            getattr(reflection, field_name)
            for reflection in reflections
            if getattr(reflection, field_name) is not None
        ]
        averages.append(round(sum(values) / len(values)) if values else None)
    return averages


def _save_emotional_reflection(request):
    """Validasi dan simpan satu rekod EmotionalReflection."""
    domain_scores = {}
    for post_key, field_name, label in EI_DOMAIN_FIELDS:
        domain_scores[field_name] = _required_int(
            request.POST.get(post_key),
            f'{label} Score',
            minimum=0,
            maximum=100,
        )

    trigger_event = _required_choice(
        request.POST.get('ei_trigger'),
        EI_TRIGGER_EVENTS,
        'Stress Trigger Event',
    )
    coping_strategy = _required_choice(
        request.POST.get('ei_coping'),
        EI_COPING_STRATEGIES,
        'Coping Action Strategy',
    )
    reflection_notes = _required_text(
        request.POST.get('ei_reflection'),
        'Qualitative Reflection',
    )

    with transaction.atomic():
        return EmotionalReflection.objects.create(
            officer=request.user,
            self_awareness_score=domain_scores['self_awareness_score'],
            self_regulation_score=domain_scores['self_regulation_score'],
            empathy_score=domain_scores['empathy_score'],
            deescalation_score=domain_scores['deescalation_score'],
            trigger_event=trigger_event,
            coping_strategy=coping_strategy,
            reflection_notes=reflection_notes,
        )


def _save_mentorship_session(request):
    """Validasi dan simpan satu rekod MentorshipSession."""
    participant_role = _required_choice(
        request.POST.get('mentor_role'),
        MENTORSHIP_ROLES,
        'Participant Role',
    )
    mentee_name = _required_text(
        request.POST.get('mentee_name'),
        'Mentee / Officer Name',
        max_length=150,
    )
    topic = _required_choice(
        request.POST.get('mentor_domain'),
        MENTORSHIP_DOMAINS,
        'Guidance Domain',
    )
    session_date = _required_date(
        request.POST.get('mentor_date'),
        'Session Date',
    )
    duration_hours = _mentor_duration_hours(
        request.POST.get('mentor_duration'),
    )
    notes = _required_text(
        request.POST.get('mentor_notes'),
        'Action Plan & Discussion Summary',
    )

    trainee_mode_map = {
        'Post-grad students': 'By individual',
        'SWE': 'By individual',
        'Medical students': 'Based on group (KIV)',
        'Attachment doctors': 'By individual',
        'Credentialing & Privileging': 'By individual',
    }
    mode_tag = trainee_mode_map.get(topic)
    formatted_notes = f"[{mode_tag}] {notes}" if mode_tag else notes

    with transaction.atomic():
        return MentorshipSession.objects.create(
            mentor=request.user,
            participant_role=participant_role,
            mentee_name=mentee_name,
            topic=topic,
            notes=formatted_notes,
            session_date=session_date,
            duration_hours=duration_hours,
            is_verified=False,
        )


def _save_productivity_log(request):
    """Validasi dan simpan satu rekod productivity operasi."""
    record_date = _required_date(request.POST.get('prod_date'), 'Log Date')
    patients_cleared = _required_int(
        request.POST.get('outpatient_count'),
        'Outpatient Consults Cleared',
        minimum=0,
    )
    ward_cases = _optional_int(
        request.POST.get('ward_count'),
        'Inpatient Ward Cases',
        minimum=0,
    )
    procedures_completed = _optional_int(
        request.POST.get('procedure_count'),
        'Procedures Completed',
        minimum=0,
    )
    avg_consult_minutes = _optional_float(
        request.POST.get('avg_consult'),
        'Avg Consult Time',
    )
    if avg_consult_minutes is None:
        avg_consult_minutes = 12.0
    elif avg_consult_minutes < 0:
        raise ValidationError('Avg Consult Time tidak boleh negatif.')

    punctuality_status = _required_choice(
        request.POST.get('punctuality'),
        PRODUCTIVITY_PUNCTUALITY_RATES,
        'Clinic Start Punctuality',
    )
    punctuality_rate = PRODUCTIVITY_PUNCTUALITY_RATES[punctuality_status]
    activity_cat = _optional_text(request.POST.get('ops_activity_cat'), max_length=80)
    raw_notes = _optional_text(request.POST.get('prod_notes'))
    if activity_cat and activity_cat != 'Full Clinical Duty':
        operational_notes = f"[{activity_cat}] {raw_notes}" if raw_notes else f"[{activity_cat}]"
    else:
        operational_notes = raw_notes

    with transaction.atomic():
        return ProductivityLog.objects.create(
            officer=request.user,
            record_date=record_date,
            patients_cleared=patients_cleared,
            ward_cases=ward_cases,
            procedures_completed=procedures_completed,
            avg_consult_minutes=avg_consult_minutes,
            punctuality_rate=punctuality_rate,
            punctuality_status=punctuality_status,
            operational_notes=operational_notes,
        )


def _save_innovation_project(request):
    """Validasi dan simpan satu rekod InnovationProject mengikut jenis borang."""
    innovation_type = _required_choice(
        request.POST.get('innovation_type'),
        INNOVATION_TYPES,
        'Innovation Type',
    )
    category = (
        _optional_choice(
            request.POST.get('category'),
            INNOVATION_TYPES,
            'Category',
        )
        or innovation_type
    )
    title_raw = _optional_text(request.POST.get('title'), max_length=200)

    project_title = ''
    research_role = None
    nmrr_id = None
    trial_phase = None
    recruitment_count = None
    trial_status = None
    adoption_date = None
    proficiency_level = None
    journal_name = None
    doi = None
    publication_year = None
    description_lines = []

    if innovation_type == 'Research':
        project_title = _required_text(
            request.POST.get('title'),
            'Research Title',
            max_length=200,
        )
        nmrr_id = _optional_text(request.POST.get('nmrr_id'), max_length=50)
        research_role = _optional_choice(
            request.POST.get('res_role'),
            INNOVATION_RESEARCH_ROLES,
            'Research Role',
        )
        if research_role:
            description_lines.append(f'Role: {research_role}')
        if nmrr_id:
            description_lines.append(f'NMRR: {nmrr_id}')

    elif innovation_type == 'Clinical Trial':
        project_title = _required_text(
            request.POST.get('title'),
            'CRC Log Number',
            max_length=200,
        )
        trial_phase = _optional_choice(
            request.POST.get('phase'),
            INNOVATION_TRIAL_PHASES,
            'Trial Phase',
        )
        recruitment_count = _optional_int(
            request.POST.get('recruitment_count'),
            'Patient Recruitment Number',
            minimum=0,
        )
        trial_status = _optional_choice(
            request.POST.get('trial_stat'),
            INNOVATION_TRIAL_STATUSES,
            'Recruitment Status',
        )
        if trial_phase:
            description_lines.append(f'Trial Phase: {trial_phase}')
        if recruitment_count is not None:
            description_lines.append(f'Recruitment: {recruitment_count}')
        if trial_status:
            description_lines.append(f'Trial Status: {trial_status}')

    elif innovation_type == 'Technology Adoption':
        project_title = _required_text(
            request.POST.get('title'),
            'Technology / System Name',
            max_length=200,
        )
        adoption_date = _optional_date(
            request.POST.get('adoption_date'),
            'Date of Adoption',
        )
        proficiency_level = _optional_choice(
            request.POST.get('tech_lvl'),
            INNOVATION_PROFICIENCY_LEVELS,
            'Proficiency Level',
        )
        if adoption_date:
            description_lines.append(
                f'Adoption Date: {adoption_date.isoformat()}'
            )
        if proficiency_level:
            description_lines.append(f'Proficiency: {proficiency_level}')

    else:  # Publication
        journal_name = _required_text(
            request.POST.get('journal'),
            'Name of Journal',
            max_length=200,
        )
        doi = _required_text(
            request.POST.get('doi'),
            'DOI',
            max_length=100,
        )
        publication_year = _optional_int(
            request.POST.get('year'),
            'Year Published',
            minimum=2000,
            maximum=timezone.localdate().year,
        )
        project_title = title_raw or journal_name
        description_lines.append(f'Journal: {journal_name}')
        description_lines.append(f'DOI: {doi}')
        if publication_year is not None:
            description_lines.append(f'Year: {publication_year}')

    # Tangkap parameter Model Pemarkahan Inovasi Baharu (8 Aktiviti & Pengganda 5, 1, 2, 0)
    activity_type = _optional_text(request.POST.get('activity_type'), max_length=100)
    base_points = _optional_float(request.POST.get('base_points'), 'Base Points') or 0.0
    contribution_level = _optional_text(request.POST.get('contribution_level'), max_length=100) or 'Lead contribution'

    # Pemetaan Pengganda Mengikut Penetapan KKM Baharu (5, 1, 2, 0)
    multiplier_map = {
        'Lead contribution': 5.0,
        'Substantial contribution': 1.0,
        'Supporting contribution': 2.0,
        'Minimal or unverified contribution': 0.0,
    }
    multiplier = multiplier_map.get(contribution_level, 0.0)
    final_points = round(base_points * multiplier, 1)

    if activity_type:
        description_lines.append(f'Activity: {activity_type}')
    description_lines.append(f'Contribution: {contribution_level} (Multiplier x{multiplier:g})')
    description_lines.append(f'Total Score: {final_points} Pts')

    description = (
        '\n'.join(description_lines)
        or f'Dihantar melalui Portal MyPrestasi ({innovation_type}).'
    )

    with transaction.atomic():
        return InnovationProject.objects.create(
            officer=request.user,
            project_title=project_title,
            innovation_type=innovation_type,
            category=category,
            research_role=research_role,
            nmrr_id=nmrr_id,
            trial_phase=trial_phase,
            recruitment_count=recruitment_count,
            trial_status=trial_status,
            adoption_date=adoption_date,
            proficiency_level=proficiency_level,
            journal_name=journal_name,
            doi=doi,
            publication_year=publication_year,
            description=description,
            activity_type=activity_type,
            base_points=base_points,
            contribution_level=contribution_level,
            multiplier=multiplier,
            final_points=final_points,
            score=final_points,
        )


CLINICAL_CPD_TARGET_POINTS = 50
CLINICAL_DOC_ONTIME_TARGET_PCT = 80
OPERATIONAL_RECENT_LOG_LIMIT = 14
OPERATIONAL_INNOVATION_GROUPS = (
    'Research',
    'Clinical Trial',
    'Technology Adoption',
    'Publication',
)
OPERATIONAL_LEGACY_INNOVATION_LABEL = 'General/Uncategorised'
OPERATIONAL_TECH_PROFICIENCY = {
    'Amateur (Learning)': {'progress': 33, 'color': '#a577ff'},
    'Intermediate (Independent)': {'progress': 66, 'color': '#6f628b'},
    'Expert (Trainer)': {'progress': 100, 'color': '#6d3ec4'},
}


def _format_hours_minutes(hours):
    """Format decimal hours for the clinical documentation summary."""
    if hours is None:
        return None
    total_minutes = max(0, round(float(hours) * 60))
    return f"{total_minutes // 60}h {total_minutes % 60:02d}m"


def _build_patients_context(user, raw_query=''):
    """Bina direktori pesakit, graf trend HbA1c & timeline rawatan berasaskan MRN / Hash NRIC."""
    query = (raw_query or '').strip()
    lookup_tokens = set(patient_lookup_tokens(query)) if query else set()

    procs = list(
        ProcedureLog.objects.filter(officer=user)
        .prefetch_related('doc_logs')
        .order_by('procedure_date', 'id')
    )

    grouped = {}
    for p in procs:
        linked_docs = list(p.doc_logs.all())
        doc_label = linked_docs[0].patient_id if linked_docs else ''
        key = p.patient_ref or doc_label or f"CASE-{p.id:04d}"

        if key not in grouped:
            display_label = doc_label or key
            search_token = doc_label.split(' (')[0].strip() if doc_label else key
            grouped[key] = {
                'key': key,
                'display_label': display_label,
                'search_token': search_token,
                'ref_badge': p.patient_ref or _hash_patient_ref(search_token),
                'visits': [],
            }
        elif doc_label and grouped[key]['display_label'].startswith('REF-'):
            grouped[key]['display_label'] = doc_label
            grouped[key]['search_token'] = doc_label.split(' (')[0].strip()

        if lookup_tokens.intersection((p.patient_ref, doc_label)):
            grouped[key]['exact_match'] = True
        grouped[key]['visits'].append(p)
        grouped[key]['visit_count'] = len(grouped[key]['visits'])

    all_patients = list(grouped.values())
    all_patients.sort(
        key=lambda item: (item['visits'][-1].procedure_date, item['visits'][-1].id),
        reverse=True,
    )

    matched_patients = all_patients
    if query:
        q_lower = query.lower()
        matched_patients = [pt for pt in all_patients if pt.get('exact_match')] or [
            pt for pt in all_patients
            if (
                q_lower in pt['display_label'].lower()
                or q_lower in pt['key'].lower()
                or pt['search_token'] in lookup_tokens
                or pt['ref_badge'] in lookup_tokens
                or pt['key'] in lookup_tokens
            )
        ]

    selected_patient = None
    hba1c_chart_html = ''

    if matched_patients:
        chosen = matched_patients[0]
        visits = chosen['visits']
        latest = visits[-1]

        # Siri data HbA1c untuk graf garis
        hba1c_visits = [v for v in visits if v.hba1c_percent is not None]
        if hba1c_visits:
            latest_hba1c = float(hba1c_visits[-1].hba1c_percent)
            latest_hba1c_display = f"{latest_hba1c:.1f}%"
            if latest_hba1c < 7.0:
                hba1c_color = '#16a34a'
                hba1c_status = '✓ Optimal Control (< 7.0%)'
            elif latest_hba1c < 8.5:
                hba1c_color = '#d97706'
                hba1c_status = '⚠️ Sub-Optimal (7.0–8.4%)'
            else:
                hba1c_color = '#dc2626'
                hba1c_status = '🚨 Uncontrolled (≥ 8.5%)'

            x_dates = [v.procedure_date.strftime('%d %b %Y') for v in hba1c_visits]
            y_vals = [float(v.hba1c_percent) for v in hba1c_visits]

            fig_hba1c = go.Figure()
            fig_hba1c.add_hline(
                y=7.0, line_dash='dash', line_color='#16a34a',
                annotation_text='CPG Target (< 7.0%)', annotation_position='bottom left'
            )
            fig_hba1c.add_hline(
                y=8.5, line_dash='dot', line_color='#dc2626',
                annotation_text='High Risk (8.5%)'
            )
            fig_hba1c.add_trace(go.Scatter(
                x=x_dates,
                y=y_vals,
                mode='lines+markers+text',
                text=[f"{val:.1f}%" for val in y_vals],
                textposition='top center',
                textfont=dict(color='#150a35', size=11, weight='bold'),
                line=dict(color='#6d3ec4', width=3.5, shape='spline'),
                marker=dict(size=10, color='#150a35', line=dict(color='white', width=2)),
                name='HbA1c (%)'
            ))
            y_upper = max(11.0, max(y_vals) + 1.5)
            fig_hba1c.update_layout(
                height=290,
                margin=dict(t=25, b=20, l=35, r=25),
                paper_bgcolor='rgba(0,0,0,0)',
                plot_bgcolor='rgba(0,0,0,0)',
                yaxis=dict(range=[4.0, y_upper], gridcolor='#e7dff2', title='HbA1c (%)'),
                xaxis=dict(showgrid=False, title='Tarikh Lawatan'),
                showlegend=False,
            )
            hba1c_chart_html = fig_hba1c.to_html(
                full_html=False, include_plotlyjs=False, config={'displayModeBar': False}
            )
        else:
            latest_hba1c_display = 'Tiada Rekod'
            hba1c_color = '#6d3ec4'
            hba1c_status = 'Belum direkodkan'

        # Bacaan terkini BP, Renal/CKD & LDL
        bp_visits = [v for v in visits if v.systolic_bp and v.diastolic_bp]
        latest_bp_display = (
            f"{bp_visits[-1].systolic_bp}/{bp_visits[-1].diastolic_bp} mmHg"
            if bp_visits else 'Tiada Rekod'
        )

        ckd_visits = [v for v in visits if v.ckd_stage or v.egfr]
        if ckd_visits:
            cv = ckd_visits[-1]
            latest_ckd_display = cv.ckd_stage or 'eGFR Recorded'
            latest_egfr_display = f"eGFR: {cv.egfr:g} mL/min" if cv.egfr else 'Renal profile logged'
        else:
            latest_ckd_display = 'Tiada Rekod'
            latest_egfr_display = 'Belum direkodkan'

        ldl_visits = [v for v in visits if v.ldl_mmol_l is not None]
        latest_ldl_display = f"{ldl_visits[-1].ldl_mmol_l:.1f} mmol/L" if ldl_visits else 'Tiada Rekod'

        # Timeline kronologi (terkini di atas)
        timeline = []
        for v in reversed(visits):
            scr_parts = []
            if v.fundus_result:
                scr_parts.append(f"Fundus: {v.fundus_result}")
            if v.foot_exam_risk:
                scr_parts.append(f"Foot: {v.foot_exam_risk}")
            if v.ecg_result:
                scr_parts.append(f"ECG: {v.ecg_result}")
            if v.dietitian_referral_date:
                scr_parts.append(f"Dietitian Ref: {v.dietitian_referral_date.strftime('%d/%m/%Y')}")

            renal_parts = []
            if v.egfr is not None:
                renal_parts.append(f"eGFR {v.egfr:g}")
            if v.ckd_stage:
                renal_parts.append(v.ckd_stage)

            timeline.append({
                'date_display': v.procedure_date.strftime('%d %b %Y'),
                'condition': v.procedure_name,
                'target_achieved': v.target_achieved,
                'hba1c_display': f"{v.hba1c_percent:.1f}%" if v.hba1c_percent is not None else '—',
                'bp_display': f"{v.systolic_bp}/{v.diastolic_bp} mmHg" if (v.systolic_bp and v.diastolic_bp) else '—',
                'ldl_display': f"{v.ldl_mmol_l:.1f} mmol/L" if v.ldl_mmol_l is not None else '—',
                'renal_display': ' • '.join(renal_parts) if renal_parts else '—',
                'screenings': ' | '.join(scr_parts),
                'comorbidities': ', '.join(v.comorbidities) if isinstance(v.comorbidities, list) and v.comorbidities else '',
            })

        monitoring = get_fms_patient_monitoring(
            visits, as_of=timezone.localdate()
        )
        cycle_baseline_ids = [
            cycle['baseline_visit_id'] for cycle in monitoring['cycles']
            if cycle.get('baseline_visit_id')
        ]
        justification_map = {}
        if cycle_baseline_ids:
            for item in ClinicalJustification.objects.filter(
                officer=user,
                baseline_visit_id__in=cycle_baseline_ids,
            ).select_related('reviewed_by'):
                justification_map[(item.baseline_visit_id, item.cycle_no)] = item
        for cycle in monitoring['cycles']:
            cycle['justification'] = justification_map.get(
                (cycle.get('baseline_visit_id'), cycle['cycle_no'])
            )
        patient_ref = next(
            (visit.patient_ref for visit in visits if visit.patient_ref), ''
        )
        verified_exclusion = None
        if patient_ref:
            verified_exclusion = (
                ClinicalExclusion.objects.filter(
                    officer=user,
                    patient_ref=patient_ref,
                    verified_by__isnull=False,
                    verified_at__isnull=False,
                )
                .order_by('effective_from', 'id')
                .first()
            )

        selected_patient = {
            'key': chosen['key'],
            'patient_ref': patient_ref,
            'display_label': chosen['display_label'],
            'ref_badge': chosen['ref_badge'],
            'primary_condition': latest.procedure_name,
            'visit_count': len(visits),
            'has_hba1c_points': bool(hba1c_visits),
            'latest_hba1c_display': latest_hba1c_display,
            'hba1c_color': hba1c_color,
            'hba1c_status': hba1c_status,
            'latest_bp_display': latest_bp_display,
            'latest_ckd_display': latest_ckd_display,
            'latest_egfr_display': latest_egfr_display,
            'latest_ldl_display': latest_ldl_display,
            'timeline': timeline,
            'monitoring': monitoring,
            'clinical_exclusion': verified_exclusion,
        }

    return {
        'patient_search_query': query,
        'patient_directory': all_patients[:12],
        'patient_total_count': len(all_patients),
        'selected_patient': selected_patient,
        'hba1c_chart_html': hba1c_chart_html,
    }


def _build_clinical_context(user, doc_logs):
    """Build CPD and documentation values for the staff Clinical tab."""
    current_year = timezone.localdate().year
    claims = list(
        CPDClaim.objects.filter(officer=user, event_date__year=current_year)
        .order_by('-submitted_at', '-event_date', '-id')
    )
    cpd_trajectory = build_cpd_trajectory(user)
    approved_points = cpd_trajectory['points']['approved']
    pending_claims = [
        claim for claim in claims
        if claim.status == 'PENDING' and claim.kkm_domain in KKM_CORE_DOMAINS
    ]
    pending_points = cpd_trajectory['points']['pending']
    cpd_points_pct = cpd_trajectory['points']['pct']
    cpd_coverage_pct = cpd_trajectory['coverage']['weighted_pct']
    cpd_covered_count = cpd_trajectory['coverage']['covered_count']
    cpd_core_total = cpd_trajectory['coverage']['core_total']
    cpd_missing_domains = cpd_trajectory['coverage']['missing']
    cpd_rare_missing = cpd_trajectory['coverage']['rare_missing']
    cpd_legacy_count = cpd_trajectory['legacy_ignored_count']

    now_ts = timezone.now()
    
    # 1. Asingkan Giliran Menunggu (Pending) dan Rekod Selesai
    pending_list = []
    for d in doc_logs.filter(is_completed=False).order_by('-encounter_at'):
        start_t = d.encounter_at or d.created_at
        elapsed = round((now_ts - start_t).total_seconds() / 3600.0, 2)
        remaining = round(4.0 - elapsed, 2)
        is_overdue = (elapsed > 4.0)
        
        # Jam Randuk Status Warna (English Standard)
        if is_overdue:
            status_color = '#dc2626' # Red (Overdue)
            status_label = f"OVERDUE ({elapsed:.1f}h)"
        elif remaining <= 1.0:
            status_color = '#d97706' # Amber (Critical < 1 Hour)
            status_label = f"{int(remaining * 60)} Mins Left"
        else:
            status_color = '#16a34a' # Green (On-Time)
            status_label = f"{remaining:.1f}h Remaining"

        pending_list.append({
            'doc': d,
            'elapsed_hours': elapsed,
            'remaining_hours': remaining,
            'is_overdue': is_overdue,
            'status_color': status_color,
            'status_label': status_label,
            'started_time_display': timezone.localtime(start_t).strftime('%I:%M %p, %d %b %Y')
        })

    completed_docs = doc_logs.filter(is_completed=True)
    total_completed = completed_docs.count()
    ontime_completed = completed_docs.filter(is_ontime=True).count() if total_completed else 0
    average_delay = (
        completed_docs.aggregate(average_delay=Avg('delay_hours'))['average_delay']
        if total_completed else None
    )
    ontime_rate = (
        round((ontime_completed / total_completed) * 100) if total_completed else None
    )

    if not cpd_trajectory['has_eligible_claims']:
        status_label = 'Not Started'
        status_color = '#6d3ec4'
        status_background = '#f3edff'
        status_border = '#e7dff2'
    elif not approved_points and pending_points:
        status_label = 'Pending Verification'
        status_color = '#D97706'
        status_background = '#FFFBEB'
        status_border = '#FEF08A'
    elif (
        approved_points >= CLINICAL_CPD_TARGET_POINTS
        and cpd_covered_count >= cpd_core_total
    ):
        status_label = 'Completed'
        status_color = '#16A34A'
        status_background = '#F0FDF4'
        status_border = '#BBF7D0'
    elif approved_points >= CLINICAL_CPD_TARGET_POINTS:
        status_label = 'Coverage Gap'
        status_color = '#D97706'
        status_background = '#FFFBEB'
        status_border = '#FEF08A'
    else:
        status_label = 'Behind Target'
        status_color = '#D97706'
        status_background = '#FFFBEB'
        status_border = '#FEF08A'

    proc_qs = ProcedureLog.objects.filter(officer=user).order_by('-procedure_date', '-id')
    procedure_logs = list(proc_qs[:30])
    procedure_log_count = proc_qs.count()

    return {
        'procedure_logs': procedure_logs,
        'procedure_log_count': procedure_log_count,
        'cpd_year': current_year,
        'cpd_claims': claims[:20],
        'cpd_claim_count': len(claims),
        'cpd_approved_points': approved_points,
        'cpd_pending_points': pending_points,
        'cpd_pending_count': len(pending_claims),
        'cpd_target_points': CLINICAL_CPD_TARGET_POINTS,
        'cpd_score': cpd_trajectory['score']['final'],
        'cpd_points_pct': cpd_points_pct,
        'cpd_coverage_pct': cpd_coverage_pct,
        'cpd_covered_count': cpd_covered_count,
        'cpd_core_total': cpd_core_total,
        'cpd_missing_domains': cpd_missing_domains,
        'cpd_rare_missing': cpd_rare_missing,
        'cpd_legacy_count': cpd_legacy_count,
        'cpd_trajectory': cpd_trajectory,
        'cpd_on_track': (
            cpd_trajectory['has_eligible_claims']
            and approved_points >= CLINICAL_CPD_TARGET_POINTS
            and cpd_covered_count >= cpd_core_total
        ),
        'kkm_domain_choices': KKM_DOMAIN_CHOICES,
        'cpd_status_label': status_label,
        'cpd_status_color': status_color,
        'cpd_status_background': status_background,
        'cpd_status_border': status_border,
        'pending_docs': pending_list,
        'pending_docs_count': len(pending_list),
        'completed_doc_logs': completed_docs.order_by('-completed_at')[:20],
        'doc_total': total_completed,
        'doc_ontime_rate': ontime_rate,
        'doc_ontime_rate_display': (
            f'{ontime_rate}%' if ontime_rate is not None else 'Tiada rekod'
        ),
        'doc_avg_delay_display': _format_hours_minutes(average_delay) or '0h 00m',
        'doc_ontime_target_pct': CLINICAL_DOC_ONTIME_TARGET_PCT,
    }


def _operational_metric_display(value, decimal_places=1, suffix=''):
    """Format an optional dashboard metric without turning missing data into 0."""
    if value is None:
        return 'No data'
    if decimal_places == 0:
        text = str(int(round(value)))
    else:
        text = f'{round(value, decimal_places):.{decimal_places}f}'.rstrip('0').rstrip('.')
    return f'{text}{suffix}'


def _operational_average(values):
    """Average only recorded values so blank fields are not counted as zero."""
    recorded = [value for value in values if value is not None]
    return sum(recorded) / len(recorded) if recorded else None


def _operational_staff_name(user):
    """Return the name used for the department leaderboard."""
    full_name = user.get_full_name().strip()
    return full_name or user.username


def _classify_innovation_project(project):
    """Map a project to one of the four operational innovation groups."""
    innovation_type = (project.innovation_type or '').strip()
    if innovation_type in OPERATIONAL_INNOVATION_GROUPS:
        return innovation_type

    category = (project.category or '').strip()
    # Older records used "Technology Adaptation" while the current form label
    # and stored innovation_type are "Technology Adoption".
    if category == 'Technology Adaptation':
        return 'Technology Adoption'
    if category in OPERATIONAL_INNOVATION_GROUPS:
        return category
    return OPERATIONAL_LEGACY_INNOVATION_LABEL


def _operational_project_payload(project, innovation_type):
    """Build the template-facing representation of one innovation project."""
    is_verified = bool(project.is_verified)
    payload = {
        'id': project.id,
        'title': project.project_title,
        'submitted_date_display': (
            project.submitted_at.strftime('%d %b %Y')
            if project.submitted_at else 'Not recorded'
        ),
        'score': project.score,
        'activity_type': getattr(project, 'activity_type', None) or 'General',
        'base_points': getattr(project, 'base_points', 0.0),
        'contribution_level': getattr(project, 'contribution_level', None) or 'Lead contribution',
        'multiplier': getattr(project, 'multiplier', 1.0),
        'final_points': getattr(project, 'final_points', project.score),
        'is_verified': is_verified,
        'status_label': 'Verified' if is_verified else 'Pending Verification',
        'status_css': 'bg-success' if is_verified else 'bg-warning',
    }

    if innovation_type == 'Research':
        payload.update({
            'nmrr_id': project.nmrr_id or 'Not recorded',
            'research_role': project.research_role or 'Not recorded',
        })
    elif innovation_type == 'Clinical Trial':
        payload.update({
            'trial_phase': project.trial_phase or 'Not recorded',
            'recruitment_display': (
                f'{project.recruitment_count} Patients'
                if project.recruitment_count is not None else 'Not recorded'
            ),
            'trial_status': project.trial_status or 'Not recorded',
        })
    elif innovation_type == 'Technology Adoption':
        proficiency = (project.proficiency_level or '').strip()
        proficiency_style = OPERATIONAL_TECH_PROFICIENCY.get(
            proficiency, {'progress': 0, 'color': '#94a3b8'}
        )
        payload.update({
            'adoption_date_display': (
                project.adoption_date.strftime('%d %b %Y')
                if project.adoption_date else 'Not recorded'
            ),
            'proficiency_display': proficiency or 'Not recorded',
            'proficiency_progress': proficiency_style['progress'],
            'proficiency_color': proficiency_style['color'],
        })
    elif innovation_type == 'Publication':
        payload.update({
            'journal': project.journal_name or 'Not recorded',
            'doi': project.doi or 'Not recorded',
            'publication_year_display': (
                project.publication_year
                if project.publication_year is not None else 'Not recorded'
            ),
        })
    return payload


def _build_department_leaderboard(user):
    """Rank same-department staff by current-year innovation output."""
    current_year = timezone.localdate().year
    empty_result = {
        'ops_department': None,
        'ops_dept_rank': None,
        'ops_dept_rank_display': 'No Rank',
        'ops_dept_rank_total': 0,
        'ops_leaderboard': [],
    }

    profile = getattr(user, 'profile', None)
    department = getattr(profile, 'department', None)
    if not department:
        return empty_result

    profiles = list(
        UserProfile.objects.filter(role='STAFF', department=department)
        .select_related('user')
    )
    if not profiles:
        return empty_result

    officer_ids = [staff_profile.user_id for staff_profile in profiles]
    projects = InnovationProject.objects.filter(
        officer_id__in=officer_ids,
        submitted_at__year=current_year,
    ).only(
        'id', 'officer_id', 'innovation_type', 'category', 'is_verified'
    )
    projects_by_officer = {officer_id: [] for officer_id in officer_ids}
    for project in projects:
        projects_by_officer.setdefault(project.officer_id, []).append(project)

    rows = []
    for staff_profile in profiles:
        staff_projects = projects_by_officer.get(staff_profile.user_id, [])
        display_name = _operational_staff_name(staff_profile.user)
        rows.append({
            'user_id': staff_profile.user_id,
            'name': display_name,
            'project_count': len(staff_projects),
            'verified_count': sum(
                1 for project in staff_projects if project.is_verified
            ),
            'publication_count': sum(
                1 for project in staff_projects
                if _classify_innovation_project(project) == 'Publication'
            ),
            'is_current_user': staff_profile.user_id == user.id,
        })

    rows.sort(key=lambda row: (
        -row['project_count'],
        -row['verified_count'],
        -row['publication_count'],
        row['name'].casefold(),
        row['user_id'],
    ))

    current_row = None
    for rank, row in enumerate(rows, start=1):
        row['rank'] = rank
        if row['is_current_user']:
            current_row = row

    leaderboard_rows = rows[:3]
    if current_row and current_row['rank'] > len(leaderboard_rows):
        leaderboard_rows.append(current_row)

    return {
        'ops_department': department,
        'ops_dept_rank': current_row['rank'] if current_row else None,
        'ops_dept_rank_display': (
            f"#{current_row['rank']} of {len(rows)}"
            if current_row else 'No Rank'
        ),
        'ops_dept_rank_total': len(rows),
        'ops_leaderboard': leaderboard_rows,
    }


def _build_operational_context(user, prod_logs):
    """Build productivity and innovation values for the staff Operational tab."""
    current_year = timezone.localdate().year
    logs = list(prod_logs)

    cleared_avg = _operational_average(
        [log.patients_cleared for log in logs]
    )
    ward_avg = _operational_average([log.ward_cases for log in logs])
    procedure_avg = _operational_average(
        [log.procedures_completed for log in logs]
    )
    consult_avg = _operational_average(
        [log.avg_consult_minutes for log in logs]
    )
    punctuality_avg = _operational_average(
        [log.punctuality_rate for log in logs]
    )

    recent_logs = []
    for log in logs[:OPERATIONAL_RECENT_LOG_LIMIT]:
        recent_logs.append({
            'record_date_display': log.record_date.strftime('%d %b %Y'),
            'patients_cleared_display': (
                f'{log.patients_cleared} Cases'
                if log.patients_cleared is not None else 'Not recorded'
            ),
            'ward_cases_display': (
                f'{log.ward_cases} Cases'
                if log.ward_cases is not None else 'Not recorded'
            ),
            'procedures_display': (
                f'{log.procedures_completed} Cases'
                if log.procedures_completed is not None else 'Not recorded'
            ),
            'avg_consult_display': (
                f'{_operational_metric_display(log.avg_consult_minutes)} Mins'
                if log.avg_consult_minutes is not None else 'Not recorded'
            ),
            'punctuality_display': log.punctuality_status or 'Not recorded',
            'status_label': 'Recorded',
        })

    projects = list(
        InnovationProject.objects.filter(officer=user)
        .order_by('-submitted_at', '-id')
    )
    grouped_projects = {
        group: [] for group in OPERATIONAL_INNOVATION_GROUPS
    }
    grouped_projects[OPERATIONAL_LEGACY_INNOVATION_LABEL] = []
    for project in projects:
        innovation_type = _classify_innovation_project(project)
        grouped_projects[innovation_type].append(
            _operational_project_payload(project, innovation_type)
        )

    verified_count = sum(1 for project in projects if project.is_verified)
    average_score = _operational_average(
        [project.score for project in projects]
    )

    return {
        'ops_current_year': current_year,
        'ops_productivity_log_count': len(logs),
        'prod_cleared_avg': cleared_avg,
        'prod_cleared_avg_display': _operational_metric_display(cleared_avg),
        'prod_ward_avg': ward_avg,
        'prod_ward_avg_display': _operational_metric_display(ward_avg),
        'prod_procedure_avg': procedure_avg,
        'prod_procedure_avg_display': _operational_metric_display(
            procedure_avg
        ),
        'prod_consult_avg': consult_avg,
        'prod_consult_avg_display': _operational_metric_display(consult_avg),
        'prod_punctuality_avg': punctuality_avg,
        'prod_punctuality_avg_display': _operational_metric_display(
            punctuality_avg, decimal_places=0, suffix='%'
        ),
        'prod_has_logs': bool(logs),
        'prod_has_consult_avg': consult_avg is not None,
        'prod_has_punctuality_avg': punctuality_avg is not None,
        'prod_recent_logs': recent_logs,
        'ops_total_projects': len(projects),
        'ops_verified_projects': verified_count,
        'ops_pending_projects': len(projects) - verified_count,
        'ops_publication_count': len(grouped_projects['Publication']),
        'ops_uncategorised_count': len(
            grouped_projects[OPERATIONAL_LEGACY_INNOVATION_LABEL]
        ),
        'ops_average_score': average_score,
        'ops_average_score_display': _operational_metric_display(
            average_score
        ),
        'ops_average_score_is_provisional': (
            bool(projects) and verified_count == 0
        ),
        'ops_research_projects': grouped_projects['Research'],
        'ops_trial_projects': grouped_projects['Clinical Trial'],
        'ops_technology_projects': grouped_projects['Technology Adoption'],
        'ops_publication_projects': grouped_projects['Publication'],
        'ops_uncategorised_projects': grouped_projects[
            OPERATIONAL_LEGACY_INNOVATION_LABEL
        ],
        **_build_department_leaderboard(user),
    }


INTERPERSONAL_EI_HISTORY_LIMIT = 10
INTERPERSONAL_KUDOS_FEED_LIMIT = 20
INTERPERSONAL_MENTORSHIP_HISTORY_LIMIT = 20


def _interpersonal_display_name(user):
    """Return a consistent doctor name for Interpersonal activity rows."""
    if user is None:
        return 'Unknown user'
    full_name = user.get_full_name().strip()
    return f"Dr. {full_name or user.username}"


def _interpersonal_normalise_name(value):
    """Normalise free-text mentee names before counting unique mentees."""
    return re.sub(r'\s+', ' ', (value or '').strip()).casefold()


def _interpersonal_week_streak(reflections, today):
    """Count consecutive ISO weeks with a reflection and one-week grace."""
    week_starts = {
        reflection.record_date - timedelta(days=reflection.record_date.weekday())
        for reflection in reflections
    }
    current_week_start = today - timedelta(days=today.weekday())
    if current_week_start in week_starts:
        cursor = current_week_start
    elif current_week_start - timedelta(days=7) in week_starts:
        cursor = current_week_start - timedelta(days=7)
    else:
        return 0

    streak = 0
    while cursor in week_starts:
        streak += 1
        cursor -= timedelta(days=7)
    return streak


def _interpersonal_duration_display(hours):
    """Format a mentorship duration without trailing decimal zeroes."""
    value = float(hours or 0)
    text = f'{value:.1f}'.rstrip('0').rstrip('.')
    unit = 'Hr' if value == 1 else 'Hrs'
    return f'{text} {unit}'


def _build_interpersonal_context(user, qr_eval_url):
    """Build DB-backed values for the staff Interpersonal tab."""
    today = timezone.localdate()
    current_year = today.year

    # --- MyPSQ: real patient feedback only; never invent a fallback rating ---
    feedbacks = list(
        MyPSQFeedback.objects.filter(doctor=user)
        .order_by('-created_at', '-id')
    )
    mypsq_count = len(feedbacks)
    if mypsq_count:
        average_rating = (
            sum(feedback.average_score for feedback in feedbacks)
            / mypsq_count
        )
        mypsq_avg_score = round(average_rating, 1)
        mypsq_pct = int((average_rating / 5.0) * 100)
        mypsq_latest_date_display = timezone.localtime(
            feedbacks[0].created_at
        ).strftime('%d %b %Y')
    else:
        mypsq_avg_score = None
        mypsq_pct = None
        mypsq_latest_date_display = 'No data'

    # --- Emotional Intelligence: all-time domain averages and weekly streak ---
    reflections = list(
        EmotionalReflection.objects.filter(officer=user)
        .order_by('-record_date', '-id')
    )
    domain_averages = _average_reflection_domains(reflections)
    ei_domain_cards = []
    for index, (_post_key, field_name, label) in enumerate(EI_DOMAIN_FIELDS):
        recorded_values = [
            getattr(reflection, field_name)
            for reflection in reflections
            if getattr(reflection, field_name) is not None
        ]
        average = domain_averages[index]
        ei_domain_cards.append({
            'key': field_name,
            'label': label,
            'average': average,
            'display': f'{average}%' if average is not None else 'No data',
            'bar_width': average or 0,
            'recorded_count': len(recorded_values),
            'has_data': average is not None,
        })

    recorded_domain_averages = [
        average for average in domain_averages if average is not None
    ]
    ei_domain_count = len(recorded_domain_averages)
    ei_composite = (
        round(sum(recorded_domain_averages) / ei_domain_count)
        if ei_domain_count else None
    )
    ei_composite_is_provisional = 0 < ei_domain_count < len(EI_DOMAIN_FIELDS)
    if ei_composite is None:
        ei_composite_status_display = 'No data'
    elif ei_composite_is_provisional:
        ei_composite_status_display = (
            f'Provisional ({ei_domain_count}/{len(EI_DOMAIN_FIELDS)} domains)'
        )
    else:
        ei_composite_status_display = (
            f'Complete ({ei_domain_count}/{len(EI_DOMAIN_FIELDS)} domains)'
        )

    ei_reflections = []
    for reflection in reflections[:INTERPERSONAL_EI_HISTORY_LIMIT]:
        ei_reflections.append({
            'id': reflection.id,
            'record_date_display': reflection.record_date.strftime('%d %b %Y'),
            'trigger_display': (
                reflection.trigger_event or 'Trigger not recorded'
            ),
            'coping_display': (
                reflection.coping_strategy or 'Coping strategy not recorded'
            ),
            'notes_display': (
                reflection.reflection_notes or 'No reflection notes recorded.'
            ),
            'scores': [
                {
                    'label': label,
                    'display': (
                        f'{getattr(reflection, field_name)}%'
                        if getattr(reflection, field_name) is not None
                        else 'Not recorded'
                    ),
                }
                for _post_key, field_name, label in EI_DOMAIN_FIELDS
            ],
        })

    ei_streak_weeks = _interpersonal_week_streak(reflections, today)

    # --- Peer Kudos: a personal, privacy-preserving two-way activity feed ---
    kudos_records = list(
        PeerKudos.objects.filter(Q(sender=user) | Q(receiver=user))
        .select_related('sender', 'receiver')
        .order_by('-sent_at', '-id')
    )
    given_kudos = [
        record for record in kudos_records if record.sender_id == user.id
    ]
    received_kudos = [
        record for record in kudos_records if record.receiver_id == user.id
    ]
    kudos_given_points = sum(record.points for record in given_kudos)
    kudos_received_points = sum(record.points for record in received_kudos)

    kudos_feed = []
    for record in kudos_records[:INTERPERSONAL_KUDOS_FEED_LIMIT]:
        is_given = record.sender_id == user.id
        counterpart = record.receiver if is_given else record.sender
        counterpart_name = _interpersonal_display_name(counterpart)
        kudos_feed.append({
            'id': record.id,
            'is_given': is_given,
            'direction_label': 'Sent' if is_given else 'Received',
            'title': (
                f'You awarded {counterpart_name}'
                if is_given
                else f'{counterpart_name} awarded you'
            ),
            'points_display': f'+{record.points} Pts',
            'category': record.category or 'Uncategorised',
            'message_display': (
                record.message.strip()
                if record.message and record.message.strip()
                else 'No remarks provided.'
            ),
            'sent_at_display': timezone.localtime(
                record.sent_at
            ).strftime('%d %b %Y, %I:%M %p'),
            'border_color': '#16a34a' if is_given else '#6d3ec4',
            'badge_background': '#f0fdf4' if is_given else '#f3edff',
            'badge_color': '#16a34a' if is_given else '#6d3ec4',
        })

    # --- Mentorship: guided hours only count sessions logged as mentor ---
    sessions = list(
        MentorshipSession.objects.filter(mentor=user)
        .select_related('verified_by')
        .order_by('-session_date', '-id')
    )
    mentor_sessions = [
        session for session in sessions
        if session.participant_role == 'mentor'
    ]
    mentee_sessions = [
        session for session in sessions
        if session.participant_role == 'mentee'
    ]
    mentor_hours = sum(
        float(session.duration_hours or 0)
        for session in mentor_sessions
    )
    mentee_hours = sum(
        float(session.duration_hours or 0)
        for session in mentee_sessions
    )
    active_mentees = {
        _interpersonal_normalise_name(session.mentee_name)
        for session in mentor_sessions
        if session.session_date.year == current_year
        and _interpersonal_normalise_name(session.mentee_name)
    }
    verified_mentor_sessions = sum(
        1 for session in mentor_sessions if session.is_verified
    )
    mentorship_signoff_rate = (
        round((verified_mentor_sessions / len(mentor_sessions)) * 100)
        if mentor_sessions else None
    )

    mentorship_sessions = []
    for session in sessions[:INTERPERSONAL_MENTORSHIP_HISTORY_LIMIT]:
        if session.is_verified and session.verified_by_id:
            status_display = (
                f'Verified by {_interpersonal_display_name(session.verified_by)}'
            )
        elif session.is_verified:
            status_display = 'Verified'
        else:
            status_display = 'Pending Verification'

        mentorship_sessions.append({
            'id': session.id,
            'participant_name': session.mentee_name,
            'role_label': session.get_participant_role_display(),
            'counterpart_label': (
                'Mentee' if session.participant_role == 'mentor'
                else 'Mentor / Officer'
            ),
            'topic': session.topic,
            'notes_display': (
                session.notes or 'No session notes recorded.'
            ),
            'session_date_display': session.session_date.strftime('%d %b %Y'),
            'duration_display': _interpersonal_duration_display(
                session.duration_hours
            ),
            'status_display': status_display,
            'status_css': 'bg-success' if session.is_verified else 'bg-warning',
            'border_color': (
                '#16a34a' if session.participant_role == 'mentor'
                else '#6d3ec4'
            ),
        })

    return {
        'qr_eval_url': qr_eval_url,
        'mypsq_feedbacks': feedbacks,
        'mypsq_comments': [
            feedback for feedback in feedbacks if feedback.patient_comments
        ],
        'mypsq_count': mypsq_count,
        'mypsq_has_data': bool(mypsq_count),
        'mypsq_avg_score': mypsq_avg_score,
        'mypsq_pct': mypsq_pct,
        'mypsq_latest_date_display': mypsq_latest_date_display,
        'ei_reflections': ei_reflections,
        'ei_total_reflections': len(reflections),
        'ei_has_data': bool(reflections),
        'ei_domain_cards': ei_domain_cards,
        'ei_domain_count': ei_domain_count,
        'ei_composite': ei_composite,
        'ei_composite_display': (
            f'{ei_composite}%' if ei_composite is not None else 'No data'
        ),
        'ei_composite_status_display': ei_composite_status_display,
        'ei_composite_is_provisional': ei_composite_is_provisional,
        'ei_streak_weeks': ei_streak_weeks,
        'kudos_feed': kudos_feed,
        'kudos_feed_total': len(kudos_records),
        'kudos_has_activity': bool(kudos_records),
        'kudos_given_count': len(given_kudos),
        'kudos_received_count': len(received_kudos),
        'kudos_given_points': kudos_given_points,
        'kudos_received_points': kudos_received_points,
        'mentorship_year': current_year,
        'mentorship_sessions': mentorship_sessions,
        'mentorship_has_sessions': bool(sessions),
        'mentorship_mentor_count': len(mentor_sessions),
        'mentorship_mentee_count': len(mentee_sessions),
        'mentorship_mentor_hours': mentor_hours,
        'mentorship_mentor_hours_display': (
            _operational_metric_display(mentor_hours, decimal_places=1)
        ),
        'mentorship_mentee_hours': mentee_hours,
        'mentorship_mentee_hours_display': (
            _operational_metric_display(mentee_hours, decimal_places=1)
        ),
        'mentorship_active_mentees': len(active_mentees),
        'mentorship_mentor_verified_count': verified_mentor_sessions,
        'mentorship_signoff_rate': mentorship_signoff_rate,
        'mentorship_signoff_display': (
            f'{mentorship_signoff_rate}%'
            if mentorship_signoff_rate is not None else 'No data'
        ),
    }


@login_required(login_url='/login/')
def staff_dashboard_view(request):
    
    # Semakan peranan sebenar daripada profil pengguna (bukan sekadar session).
    profile = getattr(request.user, 'profile', None)
    if not profile or profile.role != 'STAFF':
        return redirect('login')

    raw_section = request.GET.get('section', 'Dashboard')
    clinical_subview = (request.GET.get('subview') or '').strip().lower()
    if raw_section == 'Patients':
        section = 'Clinical'
        clinical_subview = 'patients'
    else:
        section = raw_section
        if not clinical_subview:
            clinical_subview = 'patients' if request.GET.get('patient_q') else 'entry'

    cusum_late_count = 0
    cusum_pending_count = 0
    
    if request.method == 'POST':
        form_type = request.POST.get('form_type')
        
        # --- 1. MODUL KLINIKAL ---
        if form_type in ['skills', 'skills_cts', 'skills_fms']:
            try:
                (
                    clinical_domain,
                    proc_name,
                    score_val,
                    procedure_date,
                    is_followup,
                ) = _save_clinical_procedure(request, form_type, profile)
            except ValidationError as exc:
                messages.error(
                    request,
                    f"❌ {exc.messages[0] if exc.messages else exc}",
                )
                return redirect(f'/staff/?section={section}')

            visit_label = "Lawatan Susulan" if is_followup else "Lawatan Pertama"
            messages.success(
                request,
                f"✅ Rekod klinikal {clinical_domain} '{proc_name}' [{visit_label}] "
                f"untuk {procedure_date.strftime('%d %b %Y')} disimpan.",
            )

        elif form_type == 'clinical_justification':
            try:
                baseline_id = _parse_int(
                    request.POST.get('baseline_visit_id'), 0,
                )
                cycle_no = _parse_int(request.POST.get('cycle_no'), 0)
                reason_factors = _required_text(
                    request.POST.get('reason_factors'),
                    'Faktor alasan klinikal',
                    max_length=4000,
                )
                intervention_taken = _required_text(
                    request.POST.get('intervention_taken'),
                    'Intervensi diambil',
                    max_length=4000,
                )
                follow_up_plan = _required_text(
                    request.POST.get('follow_up_plan'),
                    'Pelan susulan berterusan',
                    max_length=4000,
                )
                baseline = (
                    ProcedureLog.objects.filter(
                        pk=baseline_id, officer=request.user,
                    )
                    .exclude(clinical_domain='CTS')
                    .first()
                )
                if baseline is None:
                    raise ValidationError('Lawatan asas tidak ditemui.')
                if not (baseline.patient_ref or '').strip():
                    raise ValidationError('Lawatan asas tiada rujukan pesakit.')
                if baseline.procedure_date > timezone.localdate():
                    raise ValidationError(
                        'Lawatan asas masa hadapan tidak boleh dijustifikasi.'
                    )
                visits = list(
                    ProcedureLog.objects.filter(
                        officer=request.user,
                        patient_ref=baseline.patient_ref,
                    )
                    .exclude(clinical_domain='CTS')
                    .order_by('procedure_date', 'id')
                )
                monitoring = get_fms_patient_monitoring(
                    visits, as_of=timezone.localdate(),
                )
                cycle = next((
                    entry for entry in monitoring['cycles']
                    if entry['baseline_visit_id'] == baseline.pk
                    and entry['cycle_no'] == cycle_no
                ), None)
                if cycle is None:
                    raise ValidationError(
                        'Kitaran penilaian tidak sah untuk lawatan asas ini.'
                    )
                existing = ClinicalJustification.objects.filter(
                    baseline_visit=baseline, cycle_no=cycle_no,
                ).first()
                if existing and existing.review_status != 'NEEDS_MORE_INFO':
                    raise ValidationError(
                        'Justifikasi untuk kitaran ini telah dihantar.'
                    )
                if existing:
                    existing.reason_factors = reason_factors
                    existing.intervention_taken = intervention_taken
                    existing.follow_up_plan = follow_up_plan
                    existing.review_status = 'PENDING'
                    existing.reviewed_by = None
                    existing.reviewed_at = None
                    existing.review_comment = ''
                    existing.save()
                    message_text = (
                        f"✅ Maklumat lanjut justifikasi {baseline.patient_ref} "
                        f"(kitaran {cycle_no}) dihantar semula untuk semakan HOD."
                    )
                else:
                    ClinicalJustification.objects.create(
                        officer=request.user,
                        patient_ref=baseline.patient_ref,
                        baseline_visit=baseline,
                        cycle_no=cycle_no,
                        reason_factors=reason_factors,
                        intervention_taken=intervention_taken,
                        follow_up_plan=follow_up_plan,
                    )
                    message_text = (
                        f"✅ Justifikasi klinikal {baseline.patient_ref} "
                        f"(kitaran {cycle_no}) dihantar untuk semakan HOD."
                    )
                messages.success(
                    request,
                    message_text + " Outcome HbA1c dan skor KPI tidak berubah.",
                )
            except ValidationError as exc:
                messages.error(
                    request,
                    f"❌ {exc.messages[0] if exc.messages else exc}",
                )
            return redirect(request.get_full_path())

        elif form_type == 'doc':
            try:
                patient_ref = _required_text(
                    request.POST.get('patient_id'),
                    'ID pesakit',
                    max_length=100,
                )
                encounter_type = _optional_text(
                    request.POST.get('encounter_type'),
                    max_length=150,
                )
                encounter_at = _parse_datetime_value(
                    request.POST.get('encounter_at')
                )
                if not encounter_at:
                    raise ValidationError('Masa encounter diperlukan.')

                completed_at = _parse_datetime_value(
                    request.POST.get('completed_at')
                )
                if completed_at and completed_at < encounter_at:
                    raise ValidationError(
                        'Masa selesai tidak boleh lebih awal daripada masa encounter.'
                    )

                delay_hours = (
                    round(
                        (completed_at - encounter_at).total_seconds() / 3600.0,
                        2,
                    )
                    if completed_at else 0.0
                )
                reason = _optional_text(
                    request.POST.get('reason'),
                    max_length=100,
                )
                remarks = _optional_text(
                    request.POST.get('reason_remarks')
                )
                reason_for_delay = ' — '.join(
                    value for value in (reason, remarks) if value
                ) or None
            except ValidationError as exc:
                messages.error(
                    request,
                    f"❌ {exc.messages[0] if exc.messages else exc}",
                )
                return redirect(f'/staff/?section={section}')

            hashed_patient_id = _hash_patient_ref(patient_ref)
            DocumentationLog.objects.create(
                officer=request.user,
                patient_id=hashed_patient_id,
                encounter_type=encounter_type,
                encounter_at=encounter_at,
                completed_at=completed_at,
                delay_hours=delay_hours,
                reason_for_delay=reason_for_delay,
                delay_reason_category=reason,
                delay_reason_remarks=remarks,
                is_ontime=(delay_hours <= 4.0),
                is_completed=completed_at is not None,
            )
            messages.success(
                request,
                f"✅ Rekod dokumentasi {hashed_patient_id} disimpan "
                f"({delay_hours:.1f} jam)."
            )

        elif form_type == 'cpd':
            # myCPD 2.0: domain wajib, mata dikira 100% di backend.
            kkm_domain = (request.POST.get('kkm_domain') or '').strip().upper()
            sub_category = (request.POST.get('sub_category') or '').strip().upper()
            role = (request.POST.get('role') or 'ATTENDEE').strip().upper()
            if role not in ('ATTENDEE', 'PRESENTER'):
                role = 'ATTENDEE'

            if kkm_domain not in KKM_CORE_DOMAINS:
                messages.error(request, "❌ Sila pilih domain KKM yang sah.")
                return redirect(f'/staff/?section={section}')

            mata = calculate_cpd_points(sub_category, role)
            if mata <= 0:
                messages.error(
                    request,
                    "❌ Duration tidak sah. Sila pilih duration yang disediakan.",
                )
                return redirect(f'/staff/?section={section}')

            tajuk = ((request.POST.get('tajuk') or '').strip() or 'Program CME')[:200]
            category = (request.POST.get('category') or '').strip() or 'CME Workshop'
            event_date = _parse_date_value(request.POST.get('start_date'), date.today())
            end_date_raw = (request.POST.get('end_date') or '').strip()
            end_date = _parse_date_value(end_date_raw, None)
            certificate = request.FILES.get('proof')

            if end_date_raw and end_date is None:
                messages.error(request, "❌ Format End Date tidak sah.")
                return redirect(f'/staff/?section={section}')

            if end_date and end_date < event_date:
                messages.error(
                    request,
                    "❌ End Date tidak boleh sebelum Start Date.",
                )
                return redirect(f'/staff/?section={section}')

            if certificate:
                try:
                    _validate_cpd_certificate(certificate)
                except ValidationError as exc:
                    messages.error(request, f"❌ {exc.messages[0]}")
                    return redirect(f'/staff/?section={section}')

            CPDClaim.objects.create(
                officer=request.user,
                topic=tajuk,
                category=category,
                sub_category=sub_category,
                kkm_domain=kkm_domain,
                role=role,
                event_date=event_date,
                end_date=end_date,
                certificate=certificate or None,
                status='PENDING',
            )
            messages.success(
                request,
                f"✅ {mata} mata CPD untuk '{tajuk}' disimpan "
                "(status: Pending Verification)."
            )

        elif form_type == 'sign_ot_note':
            doc_id = _parse_int(request.POST.get('doc_id'), 0)
            doc_item = DocumentationLog.objects.filter(id=doc_id, officer=request.user, is_completed=False).first()
            if not doc_item:
                messages.error(request, "❌ Rekod kes tidak ditemui atau telah disahkan.")
                return redirect(f'/staff/?section={section}&tab=doc')

            now = timezone.now()
            start_time = doc_item.encounter_at or doc_item.created_at
            diff_hours = round((now - start_time).total_seconds() / 3600.0, 2)
            
            # KEPATUHAN SLA 4 JAM KKM
            is_ontime = (diff_hours <= 4.0)

            reason = (request.POST.get('delay_reason') or '').strip()
            remarks = (request.POST.get('delay_remarks') or '').strip()
            reason_text = ' — '.join(p for p in [reason, remarks] if p)

            doc_item.completed_at = now
            doc_item.delay_hours = diff_hours
            doc_item.is_ontime = is_ontime
            doc_item.is_completed = True
            if not is_ontime:
                doc_item.reason_for_delay = reason_text or "Disahkan melebihi had masa SLA 4 jam."
                doc_item.delay_reason_category = reason[:100] if reason else "Exceeded 4H"
                doc_item.delay_reason_remarks = remarks or None
            doc_item.save()

            # Cetuskan rantaian audit rawak 2 minit di tab Adherence To Policies
            case_label = (
                doc_item.procedure.procedure_name
                if getattr(doc_item, 'procedure', None)
                else (doc_item.encounter_type or 'Clinical Governance Protocol')
            )
            request.session['policy_audit_trigger'] = {
                'active': True,
                'doc_id': doc_item.id,
                'patient_id': doc_item.patient_id,
                'case_category': case_label,
                'triggered_at': now.isoformat(),
            }

            if is_ontime:
                messages.success(
                    request,
                    f"✅ Nota klinikal {doc_item.patient_id} disahkan On-Time ({diff_hours:.1f} jam). "
                    "Sila lengkapkan Micro-Audit Polisi (2 minit) di bawah."
                )
            else:
                messages.warning(
                    request,
                    f"⚠️ Nota klinikal {doc_item.patient_id} disahkan Lewat ({diff_hours:.1f} jam). "
                    "Sila lengkapkan Micro-Audit Polisi (2 minit) di bawah."
                )
            return redirect(f'/staff/?section={section}&tab=policy')

        elif form_type == 'policy':
            audit_mode = (request.POST.get('audit_mode') or '').strip()

            if audit_mode == 'timed_random':
                raw_presented = (request.POST.get('presented_questions') or '').strip()
                presented_qs = [
                    int(x) for x in raw_presented.split(',')
                    if x.strip().isdigit() and 1 <= int(x.strip()) <= 20
                ]
                if not presented_qs:
                    presented_qs = list(range(1, 6))

                ratios = {}
                selected_counts = {}
                max_counts = {}
                for q in presented_qs:
                    if q in POLICY_MULTI_OPTIONS:
                        allowed_values = POLICY_MULTI_OPTIONS[q]
                        submitted_values = request.POST.getlist(f'q{q}')
                        selected_count = len(set(submitted_values) & set(allowed_values))
                        max_count = len(allowed_values)
                        selected_counts[q] = selected_count
                        max_counts[q] = max_count
                        ratios[q] = min(1.0, selected_count / float(max_count))
                    else:
                        is_yes = request.POST.get(f'q{q}') == 'Yes'
                        selected_counts[q] = 1 if is_yes else 0
                        max_counts[q] = 1
                        ratios[q] = 1.0 if is_yes else 0.0

                prev_policy = PolicyDeclaration.objects.filter(officer=request.user).order_by('-submitted_at').first()
                baseline_domains = {
                    'a': prev_policy.score_domain_a if prev_policy else 85.0,
                    'b': prev_policy.score_domain_b if prev_policy else 85.0,
                    'c': prev_policy.score_domain_c if prev_policy else 85.0,
                    'd': prev_policy.score_domain_d if prev_policy else 85.0,
                    'e': prev_policy.score_domain_e if prev_policy else 85.0,
                }

                domain_scores = {}
                for key, questions in POLICY_DOMAIN_QUESTIONS.items():
                    sampled = [q for q in questions if q in ratios]
                    if sampled:
                        domain_scores[key] = round(
                            (sum(ratios[q] for q in sampled) / len(sampled)) * 100.0,
                            1,
                        )
                    else:
                        domain_scores[key] = baseline_domains[key]

                with transaction.atomic():
                    declaration_obj = PolicyDeclaration.objects.create(
                        officer=request.user,
                        score_domain_a=domain_scores['a'],
                        score_domain_b=domain_scores['b'],
                        score_domain_c=domain_scores['c'],
                        score_domain_d=domain_scores['d'],
                        score_domain_e=domain_scores['e'],
                    )
                    PolicyItemResponse.objects.bulk_create([
                        PolicyItemResponse(
                            declaration=declaration_obj,
                            question_number=q,
                            is_compliant=(ratios[q] >= 1.0),
                            compliance_ratio=ratios[q],
                            selected_count=selected_counts[q],
                            max_count=max_counts[q],
                        )
                        for q in presented_qs
                    ])

                request.session.pop('policy_audit_trigger', None)
                avg_audit = round(sum(domain_scores.values()) / 5.0, 1)
                messages.success(
                    request,
                    f"✅ Micro-Audit Polisi selesai direkodkan ({len(presented_qs)} soalan rawak • Purata Pematuhan: {avg_audit}%)."
                )
                return redirect(f'/staff/?section={section}&tab=policy')

            # Mod standard (deklarasi penuh 20 soalan)
            missing = [q for q in range(4, 21) if request.POST.get(f'q{q}') not in ('Yes', 'No')]
            if missing or request.POST.get('declaration_confirm') != 'Yes':
                messages.error(
                    request,
                    "❌ Sila jawab semua soalan 4–20 dan tandakan deklarasi akhir sebelum menghantar."
                )
                return redirect(f'/staff/?section={section}')

            ratios = {}
            selected_counts = {}
            max_counts = {}
            for q in range(1, 21):
                if q in POLICY_MULTI_OPTIONS:
                    allowed_values = POLICY_MULTI_OPTIONS[q]
                    submitted_values = request.POST.getlist(f'q{q}')
                    selected_count = len(set(submitted_values) & set(allowed_values))
                    max_count = len(allowed_values)
                    selected_counts[q] = selected_count
                    max_counts[q] = max_count
                    ratios[q] = min(1.0, selected_count / float(max_count))
                else:
                    is_yes = request.POST.get(f'q{q}') == 'Yes'
                    selected_counts[q] = 1 if is_yes else 0
                    max_counts[q] = 1
                    ratios[q] = 1.0 if is_yes else 0.0

            domain_scores = {
                key: round(
                    (sum(ratios[q] for q in questions) / len(questions)) * 100.0,
                    1,
                )
                for key, questions in POLICY_DOMAIN_QUESTIONS.items()
            }

            with transaction.atomic():
                declaration_obj = PolicyDeclaration.objects.create(
                    officer=request.user,
                    score_domain_a=domain_scores['a'],
                    score_domain_b=domain_scores['b'],
                    score_domain_c=domain_scores['c'],
                    score_domain_d=domain_scores['d'],
                    score_domain_e=domain_scores['e'],
                )
                PolicyItemResponse.objects.bulk_create([
                    PolicyItemResponse(
                        declaration=declaration_obj,
                        question_number=q,
                        is_compliant=(ratios[q] >= 1.0),
                        compliance_ratio=ratios[q],
                        selected_count=selected_counts[q],
                        max_count=max_counts[q],
                    )
                    for q in range(1, 21)
                ])

            messages.success(
                request,
                "✅ Deklarasi SOP disimpan. Skor domain: "
                f"A {domain_scores['a']:.0f}%, B {domain_scores['b']:.0f}%, "
                f"C {domain_scores['c']:.0f}%, D {domain_scores['d']:.0f}%, "
                f"E {domain_scores['e']:.0f}%."
            )

        # --- 2. MODUL OPERASIONAL ---
        elif form_type == 'ops_prod':
            try:
                prod_obj = _save_productivity_log(request)
            except ValidationError as exc:
                messages.error(
                    request,
                    f"❌ {exc.messages[0] if exc.messages else exc}",
                )
                return redirect(f'/staff/?section={section}')

            prod_date = prod_obj.record_date
            outpatient_count = prod_obj.patients_cleared
            avg_consult = prod_obj.avg_consult_minutes
            p_rate = prod_obj.punctuality_rate

            messages.success(
                request,
                f"✅ Produktiviti {prod_date.strftime('%d %b %Y')}: {outpatient_count} pesakit, "
                f"{avg_consult:.0f} minit/consulta, punctuality {p_rate:.0f}%."
            )

        elif form_type == 'ops_innov':
            try:
                project = _save_innovation_project(request)
            except ValidationError as exc:
                messages.error(
                    request,
                    f"❌ {exc.messages[0] if exc.messages else exc}",
                )
                return redirect(f'/staff/?section={section}')

            innovation_type = project.innovation_type
            title = project.project_title
            messages.success(request, f"✅ Rekod {innovation_type} '{title}' disimpan.")

        # --- 3. MODUL INTERPERSONAL ---
        elif form_type == 'int_ei':
            try:
                reflection = _save_emotional_reflection(request)
            except ValidationError as exc:
                messages.error(
                    request,
                    f"❌ {exc.messages[0] if exc.messages else exc}",
                )
                return redirect(f'/staff/?section={section}')

            messages.success(
                request,
                f"✅ Refleksi EI disimpan (SA {reflection.self_awareness_score}%, "
                f"SR {reflection.self_regulation_score}%, "
                f"Empati {reflection.empathy_score}%, "
                f"De-escalation {reflection.deescalation_score}%)."
            )

        elif form_type == 'int_team':
            peer_id = _parse_int(request.POST.get('peer_id'), 0)
            via_qr = (request.POST.get('via_qr') or '').strip() == '1'
            category, points_awarded = _kudos_category_points(request.POST.get('kudos_category', ''))
            message = (request.POST.get('kudos_note') or '').strip()

            receiver_user = User.objects.filter(id=peer_id, profile__role='STAFF').first()
            if not receiver_user:
                messages.error(request, "❌ Rakan sekerja tidak sah. Sila pilih staf daripada senarai.")
                return redirect(f'/staff/?section={section}&tab=teamwork')
            if receiver_user.id == request.user.id:
                messages.error(request, "❌ Anda tidak boleh memberi kudos atau mengimbas QR diri sendiri.")
                return redirect(f'/staff/?section={section}&tab=teamwork')

            receiver_name = receiver_user.get_full_name() or receiver_user.username

            # Kawalan Anti-Gaming 24 jam bagi penghantaran melalui imbasan QR
            if via_qr:
                cutoff_24h = timezone.now() - timedelta(hours=24)
                already_scanned_today = PeerKudos.objects.filter(
                    sender=request.user,
                    receiver=receiver_user,
                    sent_at__gte=cutoff_24h,
                ).exists()
                if already_scanned_today:
                    messages.warning(
                        request,
                        f"⏳ Had Imbasan QR: Anda telah menganugerahkan Kudos kepada Dr. {receiver_name} "
                        "dalam tempoh 24 jam terakhir."
                    )
                    return redirect(f'/staff/?section={section}&tab=teamwork')

            # Penguatkuasaan Had Siling (Ceiling = 30 Mata dalam 365 hari terakhir)
            window_start = timezone.localdate() - timedelta(days=364)
            current_12m_pts = sum(
                max(0, p or 0)
                for p in PeerKudos.objects.filter(
                    receiver=receiver_user,
                    sent_at__date__gte=window_start,
                ).values_list('points', flat=True)
            )
            if current_12m_pts >= 30:
                messages.info(
                    request,
                    f"ℹ️ Dr. {receiver_name} telah mencapai had siling maksimum (30/30 mata Kudos) "
                    "untuk tempoh 12 bulan semasa."
                )
                return redirect(f'/staff/?section={section}&tab=teamwork')

            actual_awarded = min(points_awarded, 30 - current_12m_pts)
            tagged_message = f"[QR Scan] {message}" if via_qr and message else message

            PeerKudos.objects.create(
                sender=request.user,
                receiver=receiver_user,
                category=category,
                points=actual_awarded,
                message=tagged_message,
            )
            new_total = current_12m_pts + actual_awarded
            ceiling_note = " (Had Siling 30/30 Mata Dicapai!)" if new_total >= 30 else ""
            messages.success(
                request,
                f"✅ +{actual_awarded} mata Kudos ({category}) diberikan kepada Dr. {receiver_name}.{ceiling_note}"
            )
            return redirect(f'/staff/?section={section}&tab=teamwork')

        elif form_type == 'int_mentor':
            try:
                session = _save_mentorship_session(request)
            except ValidationError as exc:
                messages.error(
                    request,
                    f"❌ {exc.messages[0] if exc.messages else exc}",
                )
                return redirect(f'/staff/?section={section}')

            role_label = session.get_participant_role_display()
            messages.success(
                request,
                f"✅ Sesi mentorship {session.duration_hours:.1f} jam "
                f"({role_label}) bersama {session.mentee_name} disimpan."
            )

        elif form_type == 'system_settings':
            # Simpan tetapan ke dalam Session Django. Nilai bahasa lama
            # (English (UK) / Bahasa Melayu) dinormalisasikan kepada en / ms.
            request.session['dark_mode'] = (request.POST.get('dark_mode') == 'on')
            if 'language' in request.POST:
                language = set_request_language(request, request.POST.get('language'))
            else:
                language = get_request_language(request)
            request.session['timezone'] = request.POST.get('timezone')
            messages.success(
                request,
                f"✅ {translate('System preferences successfully updated.', language)}",
            )
            return redirect(f'/staff/?section={section}')

        elif form_type == 'complete_coaching':
            request.session['coaching_completed'] = True
            messages.success(request, "⚡ AI Self-Coaching plan acknowledged! Your Operational Index has been upgraded to 88% (Target Achieved).")
            
        elif form_type == 'acknowledge_feedback':
            try:
                feedback_id = _required_int(
                    request.POST.get('feedback_id'),
                    'Feedback ID',
                    minimum=1,
                )
            except ValidationError as exc:
                messages.error(
                    request,
                    f"❌ {exc.messages[0] if exc.messages else exc}",
                )
                return redirect(f'/staff/?section={section}')

            fb_obj = HODFeedback.objects.filter(
                pk=feedback_id,
                receiver_staff=request.user,
            ).first()
            if not fb_obj:
                messages.error(
                    request,
                    "❌ Feedback tidak ditemui atau bukan milik anda.",
                )
                return redirect(f'/staff/?section={section}')

            if fb_obj.is_acknowledged:
                messages.info(request, "ℹ️ Feedback ini telah pun diakui.")
            else:
                fb_obj.is_acknowledged = True
                fb_obj.acknowledged_at = timezone.now()
                fb_obj.save(update_fields=['is_acknowledged', 'acknowledged_at'])
                messages.success(request, "✅ Feedback acknowledged and archived.")
                
        return redirect(f'/staff/?section={section}')

    chart_html = ""
    radar_html = "" 
    donut_html = ""
    gauge_html = ""
    area_html = ""
    module_scores = get_module_scores(request.user)
    module_results = module_scores['modules']
    scorable_modules_count = module_scores['scorable_count']
    doc_snap = CusumSnapshot.objects.filter(
        officer=request.user,
        module='documentation',
    ).first()
    pending_doc_cnt = DocumentationLog.objects.filter(
        officer=request.user,
        is_completed=False,
    ).count()

    productivity_ewma = get_productivity_ewma_profile(request.user, window_days=30)
    innovation_milestone = get_innovation_milestone_profile(request.user)
    mypsq_rolling = get_mypsq_rolling_profile(request.user, window_days=90)
    ei_wellness = get_ei_wellness_profile(request.user, window_days=365)
    teamwork_profile = get_teamwork_recognition_profile(request.user, window_days=365)
    mentorship_profile = get_mentorship_trajectory_profile(request.user, target_hours=10.0)
    bento_cards = []
    home_alert_count = 0
    recent_activities = []
    dashboard_schedule_items = []
    acuity_caption = "Tiada rekod klinikal dalam pangkalan data."
    task_vel_doc_ontime = 0
    task_vel_doc_total = 0
    task_vel_doc_pct = 0
    task_vel_cpd_pts = 0
    task_vel_cpd_pct = 0
    task_vel_caption = "Tiada log produktiviti direkodkan."
    prod_trend_caption = "Tiada rekod produktiviti harian direkodkan."
    mypsq_gauge_caption = "Sasaran KKM: 4.5 / 5.0 | Tiada penilaian pesakit lagi."

    staff_module_alerts = {}
    for mod in module_results:
        m_key = mod['key']
        m_score = mod['score']
        m_status = mod['status']

        if m_key == 'documentation' and pending_doc_cnt > 0:
            m_tier = 'WARN'
            m_pill = f"{pending_doc_cnt} Pending"
            m_msg = f"Anda mempunyai {pending_doc_cnt} nota klinikal menunggu pengesahan SLA 4 jam. Lengkapkan segera untuk elak pelanggaran SLA."
        elif m_key == 'documentation' and doc_snap and doc_snap.state in ('WATCH', 'ALERT'):
            m_tier = 'ALERT' if doc_snap.state == 'ALERT' else 'WARN'
            m_pill = f"CUSUM {doc_snap.get_state_display()}"
            m_msg = f"Isyarat CUSUM Dokumentasi ({doc_snap.cusum_value:.4f}). Pastikan semua nota pesakit disahkan dalam tempoh 4 jam."
        elif m_status in ('NO_DATA', 'INVALID_DATA'):
            m_tier = 'WARN'
            m_pill = 'Belum Diisi'
            m_msg = f"Modul ini belum mempunyai rekod sah ({mod['reason'] or 'tiada data'}). Kemas kini rekod untuk melengkapkan profil PRI anda."
        elif m_status == 'PENDING_VERIFICATION' and m_key == 'clinical_delivery' and profile.department == 'FMS':
            m_tier = 'INFO'
            m_pill = _ui_message(request, 'Awaiting follow-up', 'Menunggu susulan')
            m_msg = mod['reason'] or m_pill
        elif m_status == 'PENDING_VERIFICATION':
            m_tier = 'INFO'
            m_pill = 'Menunggu Sah'
            m_msg = mod['reason'] or 'Rekod anda telah dihantar dan sedang menunggu pengesahan HOD.'
        elif m_score is not None and m_score < 70.0:
            m_tier = 'ALERT'
            m_pill = f"{m_score:.0f}% • <70%"
            m_msg = f"Skor semasa {m_score:.1f}% berada di bawah tahap minimum 70%. Tambah bukti aktiviti untuk meningkatkan skor modul ini."
        elif m_score is not None and m_score < 80.0:
            m_tier = 'WARN'
            m_pill = f"{m_score:.0f}% • <80%"
            m_msg = f"Skor semasa {m_score:.1f}% menghampiri penanda aras 80%. Tingkatkan sedikit lagi untuk mencapai status Optimal."
        else:
            m_tier = 'OK'
            m_pill = ''
            m_msg = ''

        staff_module_alerts[m_key] = {
            'has_alert': m_tier in ('ALERT', 'WARN', 'INFO'),
            'needs_action': m_tier in ('ALERT', 'WARN'),
            'tier': m_tier,
            'pill_text': m_pill,
            'action_msg': m_msg,
        }

    pillar_alert_counts = {
        'Clinical': sum(
            1 for k in ('clinical_delivery', 'documentation', 'policies', 'cpd')
            if staff_module_alerts.get(k, {}).get('needs_action')
        ),
        'Operational': sum(
            1 for k in ('productivity', 'innovation')
            if staff_module_alerts.get(k, {}).get('needs_action')
        ),
        'Interpersonal': sum(
            1 for k in ('mypsq', 'emotional_intelligence', 'teamwork', 'mentorship')
            if staff_module_alerts.get(k, {}).get('needs_action')
        ),
    }
    
    if section == 'Dashboard':
        # 0A. DONUT CHART SEBENAR: PATIENT ACUITY MIX (ProcedureLog)
        user_procs = list(ProcedureLog.objects.filter(officer=request.user))
        high_risk_cnt = 0
        moderate_cnt = 0
        controlled_cnt = 0

        for p in user_procs:
            is_high = (
                p.target_achieved is False
                or (p.hba1c_percent is not None and p.hba1c_percent >= 8.5)
                or (p.systolic_bp is not None and p.systolic_bp >= 160)
                or (p.ckd_stage in ('Stage 3B', 'Stage 4', 'Stage 5'))
                or (p.lvef_percent is not None and p.lvef_percent < 40)
                or (p.nyha_class in ('III', 'IV'))
            )
            has_clinical_params = any(
                val is not None for val in (
                    p.target_achieved, p.hba1c_percent, p.systolic_bp,
                    p.ckd_stage, p.lvef_percent, p.nyha_class
                )
            )
            if not has_clinical_params:
                if (p.score or 0) < 70.0:
                    high_risk_cnt += 1
                elif (p.score or 0) < 85.0:
                    moderate_cnt += 1
                else:
                    controlled_cnt += 1
            elif is_high:
                high_risk_cnt += 1
            else:
                is_mod = (
                    (p.hba1c_percent is not None and 7.0 <= p.hba1c_percent < 8.5)
                    or (p.systolic_bp is not None and 140 <= p.systolic_bp < 160)
                    or (p.ckd_stage in ('Stage 2', 'Stage 3A'))
                    or (p.nyha_class == 'II')
                )
                if is_mod:
                    moderate_cnt += 1
                else:
                    controlled_cnt += 1

        total_acuity = high_risk_cnt + moderate_cnt + controlled_cnt
        if total_acuity > 0:
            fig_donut = go.Figure(go.Pie(
                labels=["High Risk / Uncontrolled", "Moderate", "Controlled"],
                values=[high_risk_cnt, moderate_cnt, controlled_cnt],
                hole=0.65,
                marker=dict(colors=["#150a35", "#6d3ec4", "#fecdd3"]),
                textinfo='none'
            ))
            fig_donut.add_annotation(
                text=f"<b>{total_acuity}</b><br>Cases",
                x=0.5, y=0.5, font_size=14, showarrow=False
            )
            hr_pct = round((high_risk_cnt / total_acuity) * 100)
            ctrl_pct = round((controlled_cnt / total_acuity) * 100)
            acuity_caption = f"Berdasarkan {total_acuity} kes klinikal: {hr_pct}% Risiko Tinggi, {ctrl_pct}% Terkawal"
        else:
            fig_donut = go.Figure(go.Pie(
                labels=["Tiada Rekod"], values=[1], hole=0.65,
                marker=dict(colors=["#e7dff2"]), textinfo='none', hoverinfo='skip'
            ))
            fig_donut.add_annotation(text="<b>0</b><br>Cases", x=0.5, y=0.5, font_size=14, showarrow=False)

        fig_donut.update_layout(
            height=190, margin=dict(t=0, b=0, l=0, r=0), showlegend=True,
            legend=dict(orientation="h", yanchor="bottom", y=-0.2, xanchor="center", x=0.5, font=dict(size=10)),
            paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)'
        )
        donut_html = fig_donut.to_html(full_html=False, include_plotlyjs=False, config={'displayModeBar': False})

        # 0B. AREA CHART SEBENAR: PRODUCTIVITY TREND (ProductivityLog)
        prod_series = list(
            ProductivityLog.objects.filter(officer=request.user)
            .order_by('-record_date', '-id')[:14]
        )
        prod_series.reverse()

        fig_area = go.Figure()
        if prod_series:
            tarikh_label = [item.record_date.strftime('%d %b') for item in prod_series]
            pesakit_data = [item.patients_cleared for item in prod_series]
            avg_cleared = round(sum(pesakit_data) / len(pesakit_data), 1)
            prod_trend_caption = f"Purata pelepasan pesakit: {avg_cleared} kes/hari ({len(prod_series)} log terkini)"

            fig_area.add_trace(go.Scatter(
                x=tarikh_label, y=pesakit_data, mode='lines+markers', fill='tozeroy',
                line=dict(color='#6d3ec4', width=3.5, shape='spline'),
                marker=dict(size=7, color='#150a35'),
                fillcolor='rgba(109, 62, 196, 0.16)',
                name='Patients Cleared'
            ))
        else:
            fig_area.add_trace(go.Scatter(
                x=["Tiada Data"], y=[0], mode='markers',
                marker=dict(size=8, color='#a577ff'), name='Tiada Rekod'
            ))

        fig_area.update_layout(
            height=220, margin=dict(t=10, b=0, l=0, r=10),
            paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
            xaxis_title="", yaxis_title="Patients Cleared",
            xaxis=dict(showgrid=False), yaxis=dict(showgrid=True, gridcolor='#e7dff2', rangemode='tozero')
        )
        area_html = fig_area.to_html(full_html=False, include_plotlyjs=False, config={'displayModeBar': False})

        # 0C. GAUGE CHART SEBENAR: PURATA RATING PESAKIT MyPSQ (/ 5.0)
        mypsq_qs = list(MyPSQFeedback.objects.filter(doctor=request.user))
        if mypsq_qs:
            mypsq_val = round(sum(f.average_score for f in mypsq_qs) / len(mypsq_qs), 2)
            mypsq_gauge_caption = f"Sasaran KKM: 4.5 / 5.0 | Purata Semasa: {mypsq_val:.2f} ({len(mypsq_qs)} maklum balas)"
        else:
            mypsq_val = 0.0

        fig_gauge = go.Figure(go.Indicator(
            mode="gauge+number", value=mypsq_val,
            number={'valueformat': '.2f', 'font': {'size': 34, 'color': '#150a35', 'family': 'Inter'}},
            gauge={
                'axis': {'range': [0, 5], 'tickwidth': 1, 'tickcolor': "#150a35", 'tickfont': {'color': '#150a35', 'family': 'Inter', 'size': 11}},
                'bar': {'color': "#150a35", 'thickness': 0.22},
                'bgcolor': "white",
                'borderwidth': 1,
                'bordercolor': "#e7dff2",
                'steps': [
                    {'range': [0, 3], 'color': "#f3edff"},
                    {'range': [3, 4], 'color': "#e7dff2"},
                    {'range': [4, 5], 'color': "#fecdd3"}
                ],
                'threshold': {'line': {'color': "#6d3ec4", 'width': 5}, 'thickness': 0.8, 'value': 4.5}
            }
        ))
        fig_gauge.update_layout(height=220, margin=dict(t=30, b=10, l=20, r=20), paper_bgcolor='rgba(0,0,0,0)')
        gauge_html = fig_gauge.to_html(full_html=False, include_plotlyjs=False, config={'displayModeBar': False})

        # 0D. DATA SEBENAR TASK VELOCITY (SLA DOKUMENTASI 4 JAM & SASARAN CPD 50 MATA)
        completed_docs_qs = DocumentationLog.objects.filter(officer=request.user, is_completed=True)
        task_vel_doc_total = completed_docs_qs.count()
        task_vel_doc_ontime = completed_docs_qs.filter(is_ontime=True).count()
        task_vel_doc_pct = int(round((task_vel_doc_ontime / task_vel_doc_total) * 100)) if task_vel_doc_total > 0 else 0

        cpd_trajectory = build_cpd_trajectory(request.user)
        task_vel_cpd_pts = cpd_trajectory['points']['approved']
        task_vel_cpd_pct = min(
            100, int(round(cpd_trajectory['points']['pct']))
        )

        if prod_series:
            avg_consult = round(sum(item.avg_consult_minutes for item in prod_series) / len(prod_series), 1)
            task_vel_caption = f"Purata masa konsultasi: {avg_consult} min/pesakit (Sasaran KKM: 10–15 min)"

        # 0E. DATA SEBENAR TODAY'S SCHEDULE & DUE TRACKER
        for p_doc in DocumentationLog.objects.filter(officer=request.user, is_completed=False).order_by('-encounter_at')[:2]:
            st_dt = timezone.localtime(p_doc.encounter_at or p_doc.created_at)
            dashboard_schedule_items.append({
                'time_label': st_dt.strftime('%I:%M %p'),
                'title': f"⏳ SLA 4-Hour Doc Due: {p_doc.patient_id}",
                'subtitle': p_doc.encounter_type or 'Outpatient Clinical Note',
                'badge': 'Sign Now',
                'url': '?section=Clinical&tab=doc',
                'is_urgent': True,
            })

        for fb in HODFeedback.objects.filter(receiver_staff=request.user, is_acknowledged=False).order_by('-created_at')[:2]:
            fb_dt = timezone.localtime(fb.created_at)
            dashboard_schedule_items.append({
                'time_label': fb_dt.strftime('%d %b'),
                'title': f"📩 HOD Notice: {fb.module_reference}",
                'subtitle': fb.message_text[:55] + ('...' if len(fb.message_text) > 55 else ''),
                'badge': 'Review',
                'url': '#hod-notice',
                'is_urgent': True,
            })

        for ms in MentorshipSession.objects.filter(mentor=request.user).order_by('-session_date')[:2]:
            if len(dashboard_schedule_items) >= 3:
                break
            dashboard_schedule_items.append({
                'time_label': ms.session_date.strftime('%d %b'),
                'title': f"🎓 Mentorship: {ms.mentee_name}",
                'subtitle': f"{ms.topic} ({ms.duration_hours:g}h)",
                'badge': 'Mentor',
                'url': '?section=Interpersonal&tab=mentorship',
                'is_urgent': False,
            })

        # 1. Gunakan Skor 10 Modul & Snapshot CUSUM Dokumentasi yang telah dikira di atas

        bento_meta = {
            'clinical_delivery': ('CLINICAL', '?section=Clinical&tab=delivery', 'Log Prosedur ➔'),
            'documentation': ('CLINICAL', '?section=Clinical&tab=doc', 'Semak Giliran ➔'),
            'cpd': ('CLINICAL', '?section=Clinical&tab=cpd', 'Tuntut CPD ➔'),
            'policies': ('CLINICAL', '?section=Clinical&tab=policy', 'Deklarasi SOP ➔'),
            'productivity': ('OPERATIONAL', '?section=Operational&tab=productivity', 'Log Produktiviti ➔'),
            'innovation': ('OPERATIONAL', '?section=Operational&tab=innovation', 'Log Inovasi ➔'),
            'mypsq': ('INTERPERSONAL', '?section=Interpersonal&tab=patient', 'Lihat MyPSQ ➔'),
            'emotional_intelligence': ('INTERPERSONAL', '?section=Interpersonal&tab=stress', 'Log Refleksi ➔'),
            'teamwork': ('INTERPERSONAL', '?section=Interpersonal&tab=teamwork', 'Beri Kudos ➔'),
            'mentorship': ('INTERPERSONAL', '?section=Interpersonal&tab=mentorship', 'Log Sesi ➔'),
        }

        for mod in module_results:
            key = mod['key']
            pillar, url, cta = bento_meta.get(key, ('MODULE', '?section=Clinical', 'Buka ➔'))
            score = mod['score']
            status = mod['status']

            # Tentukan warna & mesej coaching spesifik setiap modul
            if key == 'documentation' and pending_doc_cnt > 0:
                tier = 'WARN'
                badge_label = f"{pending_doc_cnt} Pending SLA"
                hint = f"{pending_doc_cnt} nota pesakit menunggu pengesahan SLA 4 jam."
            elif key == 'documentation' and doc_snap and doc_snap.state in ('WATCH', 'ALERT'):
                tier = 'ALERT' if doc_snap.state == 'ALERT' else 'WARN'
                badge_label = f"CUSUM {doc_snap.get_state_display()}"
                hint = f"Nilai CUSUM semasa {doc_snap.cusum_value:.4f}. Sila pantau ketepatan masa."
            elif status in ('NO_DATA', 'INVALID_DATA'):
                tier = 'WARN'
                badge_label = 'Perlu Rekod'
                hint = mod['reason'] or 'Belum ada rekod untuk tempoh semasa.'
            elif status == 'PENDING_VERIFICATION':
                tier = 'INFO'
                badge_label = 'Menunggu Sah'
                hint = mod['reason'] or 'Rekod dihantar, menunggu pengesahan HOD.'
            elif score is not None and score < 70.0:
                tier = 'ALERT'
                badge_label = 'Perlu Tindakan'
                hint = f"Skor semasa {score:.1f}% di bawah sasaran optimum (70%)."
            elif score is not None and score < 80.0:
                tier = 'WARN'
                badge_label = 'Boleh Ditingkatkan'
                hint = f"Skor semasa {score:.1f}%. Tambah bukti aktiviti untuk capai ≥80%."
            else:
                tier = 'OK'
                badge_label = 'Optimal'
                if key == 'documentation' and doc_snap:
                    hint = f"CUSUM In Control ({doc_snap.cusum_value:.4f}) • {doc_snap.observation_count} log."
                elif key == 'cpd':
                    hint = f"{int(mod['raw_value'] or 0)} / 50 mata CPD diluluskan."
                elif key == 'productivity' and productivity_ewma.get('has_data'):
                    hint = f"EWMA {productivity_ewma['ewma_latest']:.1f} kes/hari • {productivity_ewma['badge_label']}."
                elif key == 'innovation' and innovation_milestone.get('has_data'):
                    hint = f"{innovation_milestone['verified_points']:g} / 20 mata disahkan ({innovation_milestone['verified_pct']}%)."
                elif key == 'mypsq' and mypsq_rolling.get('has_data'):
                    hint = f"Purata 3 bln: {mypsq_rolling['avg_score']:.1f}/5.0 ({mypsq_rolling['response_count']} maklum balas)."
                elif key == 'emotional_intelligence' and ei_wellness.get('has_data'):
                    hint = f"EWMA EI: {ei_wellness['ewma_latest']:.1f}% • {ei_wellness['badge_label']}."
                elif key == 'teamwork' and teamwork_profile.get('has_data'):
                    hint = f"Kudos 12 bln: {teamwork_profile['received_points']}/30 mata ({teamwork_profile['attainment_pct']}%)."
                elif key == 'mentorship' and mentorship_profile.get('has_data'):
                    hint = f"{mentorship_profile['verified_hours']:g} / 10 jam disahkan ({mentorship_profile['verified_pct']}%)."
                else:
                    hint = 'Prestasi berada pada tahap sasaran cemerlang.'

            if tier in ('ALERT', 'WARN'):
                home_alert_count += 1

            bento_cards.append({
                'key': key,
                'label': mod['label'],
                'pillar': pillar,
                'display': mod['display'],
                'tier': tier,
                'badge_label': badge_label,
                'hint': hint,
                'url': url,
                'cta': cta,
            })

        # 2. Suapan Aktiviti Terkini Sebenar (Recent Activity Feed)
        activity_pool = []
        for p in ProcedureLog.objects.filter(officer=request.user).order_by('-procedure_date', '-id')[:3]:
            activity_pool.append({
                'sort_dt': datetime.combine(p.procedure_date, datetime.min.time()),
                'date_display': p.procedure_date.strftime('%d %b %Y'),
                'module': 'Clinical Delivery',
                'title': f"Rekod klinikal: {p.procedure_name} ({p.score:.0f}%)",
                'url': '?section=Clinical&tab=delivery',
            })
        for d in DocumentationLog.objects.filter(officer=request.user).order_by('-created_at')[:3]:
            dt_val = timezone.localtime(d.created_at).replace(tzinfo=None)
            st_txt = 'Selesai On-Time' if (d.is_completed and d.is_ontime) else ('Selesai Lewat' if d.is_completed else 'Menunggu Sign-Off')
            activity_pool.append({
                'sort_dt': dt_val,
                'date_display': dt_val.strftime('%d %b %Y, %I:%M %p'),
                'module': 'Documentation',
                'title': f"Kes {d.patient_id} — {st_txt}",
                'url': '?section=Clinical&tab=doc',
            })
        for c in CPDClaim.objects.filter(officer=request.user).order_by('-submitted_at')[:3]:
            dt_val = timezone.localtime(c.submitted_at).replace(tzinfo=None)
            activity_pool.append({
                'sort_dt': dt_val,
                'date_display': dt_val.strftime('%d %b %Y'),
                'module': 'Knowledge (CPD)',
                'title': f"Tuntutan CPD: {c.topic} (+{c.points} pts • {c.get_status_display()})",
                'url': '?section=Clinical&tab=cpd',
            })
        for pr in ProductivityLog.objects.filter(officer=request.user).order_by('-record_date', '-id')[:2]:
            activity_pool.append({
                'sort_dt': datetime.combine(pr.record_date, datetime.min.time()),
                'date_display': pr.record_date.strftime('%d %b %Y'),
                'module': 'Productivity',
                'title': f"Log beban kerja: {pr.patients_cleared} pesakit ({pr.punctuality_status or 'Recorded'})",
                'url': '?section=Operational&tab=productivity',
            })

        activity_pool.sort(key=lambda item: item['sort_dt'], reverse=True)
        recent_activities = activity_pool[:6]

    # --- PERFORMANCE TAB (Holistic Benchmark 10 Modul - SPIDER WEB) ---
    elif section == 'Performance':
        language = get_request_language(request)
        by_key = module_scores['by_key']

        # Status tracker menggunakan rekod sebenar daripada enjin skor.
        has_proc = by_key['clinical_delivery']['has_records']
        has_cpd = by_key['cpd']['has_records']
        has_docs = by_key['documentation']['has_records']
        has_policy = by_key['policies']['has_records']
        has_prod = by_key['productivity']['has_records']
        has_innov = by_key['innovation']['has_records']
        has_mypsq = by_key['mypsq']['has_records']
        has_ei = by_key['emotional_intelligence']['has_records']
        has_team = by_key['teamwork']['has_records']
        has_mentor = by_key['mentorship']['has_records']

        today_dt = timezone.localdate()
        cur_year = today_dt.year
        cur_month = today_dt.month

        if profile and profile.department == 'FMS':
            fms_registrations = get_fms_new_patient_registrations(
                request.user, today_dt,
            )
            proc_month_cnt = fms_registrations['monthly_count']
            proc_pct = fms_registrations['monthly_pct']
            proc_detail = translate(
                '{actual}/5 new eligible patients this month · {ytd}/{ytd_target} YTD',
                language,
            ).format(
                actual=proc_month_cnt,
                ytd=fms_registrations['ytd_count'],
                ytd_target=fms_registrations['ytd_target'],
            )
        else:
            proc_month_cnt = ProcedureLog.objects.filter(
                officer=request.user,
                procedure_date__year=cur_year,
                procedure_date__month=cur_month,
            ).count()
            proc_pct = min(100, int(round((proc_month_cnt / 4.0) * 100)))
            proc_detail = translate(
                '{actual}/4 cases this month', language,
            ).format(actual=proc_month_cnt)

        cpd_year_pts = sum(
            float(c.points or 0)
            for c in CPDClaim.objects.filter(
                officer=request.user,
                event_date__year=cur_year,
            ).exclude(status='REJECTED')
        )
        cpd_pct = min(100, int(round((cpd_year_pts / 50.0) * 100)))

        policy_done_yr = PolicyDeclaration.objects.filter(
            officer=request.user,
            submitted_at__year=cur_year,
        ).exists()
        policy_pct_tracker = 100 if policy_done_yr else 0

        doc_qs_all = DocumentationLog.objects.filter(officer=request.user)
        doc_total_cnt = doc_qs_all.count()
        doc_ontime_cnt = doc_qs_all.filter(is_completed=True, is_ontime=True).count()
        doc_pct = (
            min(100, int(round((doc_ontime_cnt / doc_total_cnt) * 100)))
            if doc_total_cnt > 0 else 0
        )

        prod_month_cnt = ProductivityLog.objects.filter(
            officer=request.user,
            record_date__year=cur_year,
            record_date__month=cur_month,
        ).count()
        prod_pct = min(100, int(round((prod_month_cnt / 20.0) * 100)))

        innov_pts_sum = sum(
            float(p.final_points or 0)
            for p in InnovationProject.objects.filter(officer=request.user)
        )
        innov_pct = min(100, int(round((innov_pts_sum / 20.0) * 100)))

        mypsq_month_cnt = MyPSQFeedback.objects.filter(
            doctor=request.user,
            created_at__year=cur_year,
            created_at__month=cur_month,
        ).count()
        mypsq_pct_tracker = min(100, int(round((mypsq_month_cnt / 10.0) * 100)))

        ei_month_cnt = EmotionalReflection.objects.filter(
            officer=request.user,
            record_date__year=cur_year,
            record_date__month=cur_month,
        ).count()
        ei_pct = min(100, int(round((ei_month_cnt / 4.0) * 100)))

        kudos_12m_pts = sum(
            float(k.points or 0)
            for k in PeerKudos.objects.filter(
                receiver=request.user,
                sent_at__date__gte=today_dt - timedelta(days=365),
            )
        )
        team_pct = min(100, int(round((kudos_12m_pts / 30.0) * 100)))

        mentor_hrs_sum = sum(
            float(m.duration_hours or 0)
            for m in MentorshipSession.objects.filter(
                mentor=request.user,
                participant_role='mentor',
            )
        )
        mentor_pct = min(100, int(round((mentor_hrs_sum / 10.0) * 100)))

        tracker_by_key = {
            'clinical_delivery': {
                'cadence': 'Monthly',
                'detail': proc_detail,
                'pct': proc_pct,
                'url': '?section=Clinical&tab=delivery',
            },
            'cpd': {
                'cadence': 'Yearly',
                'detail': translate('{actual:g}/50 points this year', language).format(
                    actual=cpd_year_pts,
                ),
                'pct': cpd_pct,
                'url': '?section=Clinical&tab=cpd',
            },
            'policies': {
                'cadence': 'Yearly',
                'detail': translate('{actual}/1 declaration this year', language).format(
                    actual=int(policy_done_yr),
                ),
                'pct': policy_pct_tracker,
                'url': '?section=Clinical&tab=policy',
            },
            'documentation': {
                'cadence': 'Daily SLA',
                'detail': translate('{actual}/{total} within 4 hours', language).format(
                    actual=doc_ontime_cnt, total=doc_total_cnt,
                ),
                'pct': doc_pct,
                'url': '?section=Clinical&tab=doc',
            },
            'productivity': {
                'cadence': 'Daily / Monthly',
                'detail': translate('{actual}/20 log entries this month', language).format(
                    actual=prod_month_cnt,
                ),
                'pct': prod_pct,
                'url': '?section=Operational&tab=productivity',
            },
            'innovation': {
                'cadence': 'Yearly',
                'detail': translate('{actual:g}/20 points recorded', language).format(
                    actual=innov_pts_sum,
                ),
                'pct': innov_pct,
                'url': '?section=Operational&tab=innovation',
            },
            'mypsq': {
                'cadence': 'Monthly',
                'detail': translate('{actual}/10 responses this month', language).format(
                    actual=mypsq_month_cnt,
                ),
                'pct': mypsq_pct_tracker,
                'url': '?section=Interpersonal&tab=patient',
            },
            'emotional_intelligence': {
                'cadence': 'Weekly',
                'detail': translate('{actual}/4 reflections this month', language).format(
                    actual=ei_month_cnt,
                ),
                'pct': ei_pct,
                'url': '?section=Interpersonal&tab=stress',
            },
            'teamwork': {
                'cadence': '12 months',
                'detail': translate('{actual:g}/30 kudos points', language).format(
                    actual=kudos_12m_pts,
                ),
                'pct': team_pct,
                'url': '?section=Interpersonal&tab=teamwork',
            },
            'mentorship': {
                'cadence': 'Yearly',
                'detail': translate('{actual:g}/10 mentoring hours recorded', language).format(
                    actual=mentor_hrs_sum,
                ),
                'pct': mentor_pct,
                'url': '?section=Interpersonal&tab=mentorship',
            },
        }

        # Build both displays from the official order using the scoring key as the join.
        status_labels = {
            'OK': 'Ready',
            'ZERO': 'Scored zero',
            'NO_DATA': 'No Data',
            'INVALID_DATA': 'Invalid Data',
            'PROVISIONAL': 'Provisional',
            'PENDING_VERIFICATION': 'Pending Verification',
        }
        update_tracker_groups = []
        module_results = []
        for pillar, official_modules in PERFORMANCE_FRAMEWORK:
            tracker_items = []
            for key, label, indicator in official_modules:
                result = by_key[key]
                module = {
                    **result,
                    'label': translate(label, language),
                    'indicator': translate(indicator, language),
                    'display': translate(result['display'], language),
                    'status_label': translate(status_labels[result['status']], language),
                }
                if key == 'clinical_delivery' and profile.department == 'FMS' and result['status'] == 'PENDING_VERIFICATION':
                    module['status_label'] = staff_module_alerts[key]['pill_text']
                module_results.append(module)
                tracker = tracker_by_key[key]
                module['pillar'] = translate(pillar, language)
                pct = tracker['pct']
                if pct is None or (key == 'documentation' and not doc_total_cnt):
                    activity = 'unavailable'
                elif pct >= 100:
                    activity = 'reached'
                elif pct > 0:
                    activity = 'progress'
                else:
                    activity = 'zero'
                module['completion'] = (
                    translate('Unavailable', language) if activity == 'unavailable' else f'{pct}%'
                )
                tracker_items.append({
                    **tracker, 'module': module, 'activity': activity,
                    'needs_review': (
                        activity != 'reached' or result['score'] is None
                        or result['is_provisional'] or result['status'] == 'PENDING_VERIFICATION'
                    ),
                })
            update_tracker_groups.append({
                'pillar': pillar, 'items': tracker_items,
                'reached': sum(item['activity'] == 'reached' for item in tracker_items),
                'eligible': sum(item['activity'] != 'unavailable' for item in tracker_items),
            })

        activities = [item for group in update_tracker_groups for item in group['items']]
        activity_summary = {
            state: sum(item['activity'] == state for item in activities)
            for state in ('reached', 'progress', 'zero', 'unavailable')
        }
        activity_summary['eligible'] = len(activities) - activity_summary['unavailable']
        activity_summary['review'] = sum(item['needs_review'] for item in activities)

        review_modules = [
            module for module in module_results
            if module['has_records'] and (
                module['score'] is None or module['is_provisional']
                or module['status'] == 'PENDING_VERIFICATION'
            )
        ]

        # Active = mempunyai rekod; Ready = mempunyai skor sah (0-100).
        completed_modules_count = module_scores['recorded_count']
        scorable_modules_count = module_scores['scorable_count']
        portfolio_compliance_pct = int(
            round((scorable_modules_count / 10.0) * 100)
        )

        # Nilai ringkasan CUSUM dan Policy daripada modul sebenar.
        cusum_pct = by_key['clinical_delivery']['score'] or 0
        policy_pct = by_key['policies']['score'] or 0

        # Tarik Snapshot CUSUM Dokumentasi Sebenar bagi Pegawai Semasa
        snap = CusumSnapshot.objects.filter(
            officer=request.user,
            module='documentation',
        ).first()

        if snap:
            metadata = (
                snap.metadata
                if isinstance(snap.metadata, dict)
                else {}
            )
            cusum_state = snap.state
            cusum_state_label = snap.get_state_display()
            cusum_value = snap.cusum_value
            cusum_h = snap.h or 4.5
            cusum_watch_threshold = round(cusum_h / 2.0, 2)
            cusum_threshold_progress_pct = min(100.0, round((cusum_value / cusum_h) * 100.0, 1)) if cusum_h > 0 else 0.0
            cusum_alert_count = snap.alert_count
            cusum_observation_count = snap.observation_count
            cusum_skipped_count = snap.skipped_count
            cusum_late_count = max(
                0, _parse_int(metadata.get('late_count'))
            )
            cusum_pending_count = max(
                0, _parse_int(metadata.get('pending_count'))
            )
            cusum_last_event_at = snap.last_event_at
            cusum_last_alert_at = snap.last_alert_at
            cusum_computed_at = snap.computed_at
        else:
            cusum_state = 'INSUFFICIENT_DATA'
            cusum_state_label = 'Insufficient Data'
            cusum_value = 0.0
            cusum_h = 4.5
            cusum_watch_threshold = 2.25
            cusum_threshold_progress_pct = 0.0
            cusum_alert_count = 0
            cusum_observation_count = 0
            cusum_skipped_count = 0
            cusum_late_count = 0
            cusum_pending_count = 0
            cusum_last_event_at = None
            cusum_last_alert_at = None
            cusum_computed_at = None

        # Tutup poligon hanya jika semua 10 modul mempunyai skor. Jika ada
        # modul tanpa data, garis terputus (connectgaps=False) dan tiada fill
        # supaya jurang data tidak disalahertikan sebagai skor sifar.
        categories = [module['key'] for module in module_results]
        radar_complete = all(module['score'] is not None for module in module_results)
        points = module_results + module_results[:1] if radar_complete else module_results

        fig_radar = go.Figure()
        fig_radar.add_trace(go.Scatterpolar(
            r=[point['score'] for point in points],
            theta=[point['key'] for point in points],
            mode='lines+markers',
            customdata=[
                (
                    '<br>'.join(wrap(point['label'], 26)), point['pillar'],
                    point['score'] if point['score'] is not None else translate('No Data', language),
                    point['completion'],
                )
                for point in points
            ],
            fill='toself' if radar_complete else 'none',
            connectgaps=False,
            fillcolor='rgba(190, 18, 60, 0.25)', # Warna Merah Rose Lutsinar
            line=dict(color='#150a35', width=3), # Garisan Burgundy
            marker=dict(size=8, color='#6d3ec4', symbol='circle'),
            hovertemplate=(
                '%{customdata[1]}<br><b>%{customdata[0]}</b><br>'
                + translate('Score', language) + ' (0–100) · %{customdata[2]}<br>'
                + translate('Activity completion', language) + ' · %{customdata[3]}<extra></extra>'
            ),
            hoverlabel=dict(bgcolor='#29184a', bordercolor='#b794ff', font=dict(color='#ffffff', size=11)),
            name=translate('My Score', language),
        ))
        
        fig_radar.update_layout(
            polar=dict(
                gridshape='linear',
                bgcolor='rgba(255, 241, 242, 0.5)', # Latar belakang bulatan Rose cair
                radialaxis=dict(visible=True, range=[0, 100], tick0=20, dtick=20,
                                showgrid=True, gridcolor='#fecdd3', tickfont=dict(size=10, color='#150a35'), angle=90),
                angularaxis=dict(
                    type='category', categoryorder='array', categoryarray=categories,
                    rotation=90, direction='clockwise',
                    tickmode='array', tickvals=categories,
                    ticktext=[
                        '<br>'.join(wrap(module['label'], width=17, break_long_words=False))
                        for module in module_results
                    ],
                    showgrid=True, gridcolor='#fecdd3', linecolor='#fecdd3',
                    tickfont=dict(size=11, color='#150a35'),
                )
            ), 
            showlegend=False, autosize=True, margin=dict(t=52, b=52, l=100, r=100),
            paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)'
        )
        radar_html = fig_radar.to_html(
            full_html=False, include_plotlyjs=False, div_id='staff-holistic-radar',
            default_height='100%',
            config={'displayModeBar': False, 'responsive': False},
        )

    # --- PROFIL DINAMIK SEBENAR DARI PANGKALAN DATA ---
    user_obj = request.user
    full_name_str = f"{user_obj.first_name} {user_obj.last_name}".strip()
    
    # Jika nama penuh kosong, guna ID Pengguna sebagai nama
    staff_name = f"Dr. {full_name_str}" if full_name_str else f"Dr. {user_obj.username}"
    
    # Dapatkan jabatan dari Profil Pengguna.
    # staff_dept = kod (CTS/FMS) untuk logik template; staff_dept_display = label penuh.
    if hasattr(user_obj, 'profile') and user_obj.profile.department:
        staff_dept = user_obj.profile.department
        staff_dept_display = user_obj.profile.get_department_display()
    else:
        staff_dept = "FMS"
        staff_dept_display = "Family Medicine Specialist (FMS)"

    # ==========================================
    # INTEGRASI MyPSQ REAL-TIME (FASA 3)
    # ==========================================
    # Pengguna telah disahkan oleh @login_required + semakan profil di atas.
    staff_user = request.user

    doctor_username = staff_user.username if staff_user else 'admin'
    qr_eval_url = request.build_absolute_uri(f'/evaluate/{doctor_username}/')
    kudos_qr_url = request.build_absolute_uri(
        f'/staff/?section=Interpersonal&tab=teamwork&kudos_to={urllib.parse.quote(doctor_username)}'
    )

    kudos_to_param = (request.GET.get('kudos_to') or '').strip()
    kudos_qr_target = None
    kudos_qr_target_id = None
    kudos_qr_self_scan = False
    if kudos_to_param:
        scanned_peer = User.objects.filter(
            username=kudos_to_param,
            profile__role='STAFF',
        ).first()
        if scanned_peer:
            if scanned_peer.id == request.user.id:
                kudos_qr_self_scan = True
            else:
                kudos_qr_target = scanned_peer
                kudos_qr_target_id = scanned_peer.id

    # ==========================================
    # PROMOTION READINESS INDEX (PRI) CALCULATION (LIVE DB INTEGRATION)
    # ==========================================
    # Tarik data dari Enjin Pengira Skor (services.py) berdasarkan rekod sebenar sahaja!
    scores = calculate_pri_score(request.user, strict_data_honesty=True)
    score_clinical = scores.get('score_clinical', 0)
    score_ops_coding = scores.get('score_operational', 0)
    score_interpersonal = scores.get('score_interpersonal', 0)
    score_cpd = scores.get('score_cpd')
    pri_score = scores.get('pri_score', 0)
    promotion_tier = scores.get('promotion_tier', 'No Data')
    promotion_color = scores.get('promotion_color', '#64748b')
    next_grade = scores.get('next_grade', 'Awaiting Module Evidence')

    # ==========================================
    # LOGIK DIAGNOSTIK AI EVALUATOR (BERDASARKAN DATA SEBENAR & CUSUM)
    # ==========================================
    # 1. Semak status amaran awal CUSUM Documentation
    snap_check = CusumSnapshot.objects.filter(officer=request.user, module='documentation').first()
    cusum_st = snap_check.state if snap_check else 'INSUFFICIENT_DATA'

    if request.session.get('coaching_completed'):
        score_ops_coding = max(score_ops_coding, 88)
        ai_risk_tier = "BANNER"
        ai_alert_title = "Clinical Governance Standing: Remediation Verified"
        ai_alert_msg = f"Operational velocity ({score_ops_coding}%) has been restored above the 80% KKM benchmark. All core governance indicators are within optimal range."
        ai_action_text = ""
    elif not scores.get('has_scorable_modules', True):
        # Data Honesty: Staf tanpa rekod berstatus No Data, bukan kegagalan RED
        ai_risk_tier = "NONE"
        ai_alert_title = ""
        ai_alert_msg = ""
        ai_action_text = ""
    else:
        # Penilaian gabungan: Skor Purata Keseluruhan + Real-Time CUSUM Drift
        if score_ops_coding < 65 or score_clinical < 65 or score_interpersonal < 65 or cusum_st == 'ALERT':
            ai_risk_tier = "RED"
            ai_alert_title = "Priority Remediation Notice: Performance Drift Detected"
            ai_alert_msg = "Core performance metrics have fallen below the 65% critical threshold or a CUSUM Alert was triggered. Immediate structured remediation is required."
            ai_action_text = "Launch Remediation Plan"
        elif score_ops_coding < 80 or score_clinical < 80 or score_interpersonal < 80 or cusum_st == 'WATCH':
            ai_risk_tier = "YELLOW"
            ai_alert_title = "Governance Advisory: Targeted Calibration Needed"
            ai_alert_msg = "Core clinical delivery is active, but certain metrics remain below the 80% benchmark or an early CUSUM drift was detected."
            ai_action_text = "Review Action Plan"
        else:
            # OPTIMAL: Tiada kad amaran dipaparkan
            ai_risk_tier = "NONE"
            ai_alert_title = ""
            ai_alert_msg = ""
            ai_action_text = ""

    # Tarik rekod DocumentationLog & ProductivityLog sebenar dari DB bagi staf ini
    doc_logs = DocumentationLog.objects.filter(officer=staff_user).order_by('-created_at') if staff_user else []
    prod_logs = (
        ProductivityLog.objects.filter(officer=staff_user)
        .order_by('-record_date', '-id')
        if staff_user else []
    )

    clinical_context = (
        _build_clinical_context(staff_user, doc_logs)
        if staff_user and section == 'Clinical' else {}
    )
    operational_context = (
        _build_operational_context(staff_user, prod_logs)
        if staff_user and section == 'Operational' else {}
    )
    interpersonal_context = (
        _build_interpersonal_context(staff_user, qr_eval_url)
        if staff_user and section == 'Interpersonal' else {}
    )
    patients_context = (
        _build_patients_context(staff_user, request.GET.get('patient_q', ''))
        if staff_user and section == 'Clinical' else {}
    )

    # --- TARIK NOTIFIKASI RASMI HOD KE STAFF ---
    active_hod_feedbacks = list(
        HODFeedback.objects.filter(receiver_staff=request.user, is_acknowledged=False)
        .select_related('sender_hod')
        .order_by('-created_at')
    )

    # --- 1. DATA KALENDAR DINAMIK STAFF (MENTORSHIP, SLA DOKUMENTASI, CPD & NOTIS HOD) ---
    staff_calendar_events = []
    today_local = timezone.localdate()

    # A. Sesi Mentorship & Latihan Dijadualkan
    for m in MentorshipSession.objects.filter(mentor=request.user).order_by('-session_date')[:15]:
        staff_calendar_events.append({
            'title': f"Mentorship: {m.mentee_name}",
            'date': m.session_date.strftime('%Y-%m-%d'),
            'day': m.session_date.day,
            'type': 'duty',
            'desc': f"{m.topic} ({m.duration_hours:g}h)"
        })

    # B. Nota Klinikal Belum Tandatangan (SLA 4-Jam Aktif) & Rekod Lewat
    for ddoc in DocumentationLog.objects.filter(officer=request.user, is_completed=False).order_by('-encounter_at')[:10]:
        ref_dt = ddoc.encounter_at or ddoc.created_at
        local_dt = timezone.localtime(ref_dt) if ref_dt else timezone.now()
        staff_calendar_events.append({
            'title': f"4H SLA Due: {ddoc.patient_id}",
            'date': local_dt.strftime('%Y-%m-%d'),
            'day': local_dt.day,
            'type': 'pending',
            'desc': "Sila tandatangan nota klinikal sebelum tamat tempoh 4 jam"
        })

    for ddoc in DocumentationLog.objects.filter(officer=request.user, is_completed=True, is_ontime=False).order_by('-created_at')[:8]:
        local_dt = timezone.localtime(ddoc.created_at) if ddoc.created_at else timezone.now()
        staff_calendar_events.append({
            'title': f"Doc Audit (>4H): {ddoc.patient_id}",
            'date': local_dt.strftime('%Y-%m-%d'),
            'day': local_dt.day,
            'type': 'pending',
            'desc': f"Delayed entry ({ddoc.delay_hours:.1f}h)"
        })

    # C. Maklum Balas HOD Rasmi Yang Perlu Diperakui
    for fb in active_hod_feedbacks:
        local_dt = timezone.localtime(fb.created_at) if fb.created_at else timezone.now()
        staff_calendar_events.append({
            'title': f"HOD Notice: {fb.module_reference}",
            'date': local_dt.strftime('%Y-%m-%d'),
            'day': local_dt.day,
            'type': 'fast-track',
            'desc': fb.message_text[:60]
        })

    for claim in CPDClaim.objects.filter(officer=request.user, event_date__isnull=False).order_by('-event_date')[:20]:
        staff_calendar_events.append({
            'title': f'CPD: {claim.topic}',
            'date': claim.event_date.isoformat(),
            'type': 'duty',
            'desc': claim.get_status_display(),
        })

    staff_calendar_events.sort(key=lambda event: event['date'])
    calendar_events_count = len(staff_calendar_events)


    # --- 2. INBOX INTERAKSI DUA HALA (HOD <-> STAFF & PEER KUDOS SAHAJA) ---
    inbox_items = []
    for fb in active_hod_feedbacks[:5]:
        sender_full = f"{fb.sender_hod.first_name} {fb.sender_hod.last_name}".strip()
        sender_label = f"Dr. {sender_full}" if sender_full else f"Dr. {fb.sender_hod.username}"
        inbox_items.append({
            'kind': 'HOD',
            'feedback_id': fb.id,
            'sender': sender_label,
            'badge': f"HOD • {fb.module_reference}",
            'message': fb.message_text,
            'time_display': timezone.localtime(fb.created_at).strftime('%d %b, %I:%M %p') if fb.created_at else 'Terkini',
            'url': '?section=Dashboard',
            'is_unread': True,
        })

    recent_received_kudos = list(
        PeerKudos.objects.filter(receiver=request.user)
        .select_related('sender')
        .order_by('-sent_at', '-id')[:5]
    )
    cutoff_recent_kudos = timezone.now() - timedelta(days=7)
    for k in recent_received_kudos:
        peer_full = f"{k.sender.first_name} {k.sender.last_name}".strip()
        peer_label = f"Dr. {peer_full}" if peer_full else f"Dr. {k.sender.username}"
        is_new_kudos = bool(k.sent_at and k.sent_at >= cutoff_recent_kudos)
        inbox_items.append({
            'kind': 'KUDOS',
            'feedback_id': None,
            'sender': peer_label,
            'badge': f"+{k.points} Pts • {k.category}",
            'message': (k.message or '').strip() or 'Penghargaan kerjasama pasukan FMS.',
            'time_display': timezone.localtime(k.sent_at).strftime('%d %b, %I:%M %p') if k.sent_at else 'Terkini',
            'url': f"?section=Interpersonal&tab=teamwork&kudos_to={urllib.parse.quote(k.sender.username)}",
            'is_unread': is_new_kudos,
        })

    inbox_unread_count = len(active_hod_feedbacks) + sum(
        1 for item in inbox_items if item['kind'] == 'KUDOS' and item['is_unread']
    )

    # --- 3. NOTIFICATION BELL (STATUS PENGESAHAN MODUL & AMARAN SLA SAHAJA) ---
    notification_items = []
    notification_alert_count = 0

    unsigned_docs_qs = DocumentationLog.objects.filter(officer=request.user, is_completed=False).order_by('-encounter_at')
    unsigned_docs_cnt = unsigned_docs_qs.count()
    if unsigned_docs_cnt > 0:
        notification_alert_count += unsigned_docs_cnt
        latest_doc = unsigned_docs_qs.first()
        notification_items.append({
            'level': 'ALERT',
            'title': f"SLA Dokumentasi 4 Jam ({unsigned_docs_cnt} Kes)",
            'detail': f"Kes {latest_doc.patient_id} sedang menunggu tandatangan nota klinikal.",
            'time_display': 'Tindakan Segera',
            'url': '?section=Clinical&tab=doc',
        })

    for claim in CPDClaim.objects.filter(officer=request.user, status='APPROVED').order_by('-verified_at', '-id')[:2]:
        notification_items.append({
            'level': 'VERIFIED',
            'title': f"CPD Disahkan (+{claim.points} Mata)",
            'detail': claim.topic,
            'time_display': timezone.localtime(claim.verified_at).strftime('%d %b') if claim.verified_at else 'Disahkan HOD',
            'url': '?section=Clinical&tab=cpd',
        })

    for proj in InnovationProject.objects.filter(officer=request.user, is_verified=True).order_by('-verified_at', '-id')[:2]:
        notification_items.append({
            'level': 'VERIFIED',
            'title': f"Projek Inovasi Disahkan (+{proj.final_points:g} Pts)",
            'detail': proj.project_title,
            'time_display': timezone.localtime(proj.verified_at).strftime('%d %b') if proj.verified_at else 'Disahkan HOD',
            'url': '?section=Operational&tab=innovation',
        })

    for sess in MentorshipSession.objects.filter(mentor=request.user, participant_role='mentor', is_verified=True).order_by('-verified_at', '-id')[:2]:
        notification_items.append({
            'level': 'VERIFIED',
            'title': f"Sesi Mentorship Disahkan ({sess.duration_hours:g} Jam)",
            'detail': f"{sess.mentee_name} ({sess.topic})",
            'time_display': timezone.localtime(sess.verified_at).strftime('%d %b') if sess.verified_at else 'Disahkan HOD',
            'url': '?section=Interpersonal&tab=mentorship',
        })

    recent_mypsq = MyPSQFeedback.objects.filter(
        doctor=request.user,
        created_at__date__gte=today_local - timedelta(days=14),
    ).order_by('-created_at').first()
    if recent_mypsq:
        notification_items.append({
            'level': 'INFO',
            'title': f"Maklum Balas Pesakit MyPSQ ({recent_mypsq.average_score:.1f}/5.0 ★)",
            'detail': (recent_mypsq.patient_comments or 'Penilaian baharu diterima melalui imbasan QR.').strip(),
            'time_display': timezone.localtime(recent_mypsq.created_at).strftime('%d %b'),
            'url': '?section=Interpersonal&tab=patient',
        })

    # Senarai rakan sekerja sebenar untuk dropdown Teamwork (kecuali diri sendiri).
    peer_staff_list = User.objects.filter(profile__role='STAFF').exclude(
        id=request.user.id
    ).order_by('first_name', 'last_name', 'username')

    policy_trigger = request.session.get('policy_audit_trigger') or {}
    policy_audit_active = bool(policy_trigger.get('active'))
    policy_audit_remaining_seconds = 120
    if policy_audit_active and policy_trigger.get('triggered_at'):
        try:
            trig_dt = datetime.fromisoformat(policy_trigger['triggered_at'])
            if timezone.is_naive(trig_dt):
                trig_dt = timezone.make_aware(trig_dt, timezone.get_default_timezone())
            elapsed_sec = (timezone.now() - trig_dt).total_seconds()
            policy_audit_remaining_seconds = max(0, int(120 - elapsed_sec))
        except (TypeError, ValueError):
            policy_audit_remaining_seconds = 120

    latest_policy_decl = (
        PolicyDeclaration.objects.filter(officer=request.user).order_by('-submitted_at').first()
        if section == 'Clinical' else None
    )

    context = {
        **clinical_context,
        **operational_context,
        **interpersonal_context,
        **patients_context,
        'policy_audit_active': policy_audit_active,
        'policy_audit_trigger': policy_trigger,
        'policy_audit_remaining_seconds': policy_audit_remaining_seconds,
        'latest_policy_decl': latest_policy_decl,
        'section': section,
        'clinical_subview': clinical_subview,
        'staff_events': staff_calendar_events,
        'schedule_today': today_local.isoformat(),
        'calendar_events_count': calendar_events_count,
        'inbox_items': inbox_items,
        'inbox_unread_count': inbox_unread_count,
        'notification_items': notification_items,
        'notification_alert_count': notification_alert_count,
        'active_hod_feedbacks': active_hod_feedbacks,
        'doc_logs': doc_logs,
        'prod_logs': prod_logs,
        'chart_html': chart_html,
        'radar_html': radar_html,
        'donut_html': donut_html,
        'gauge_html': gauge_html,
        'area_html': area_html,
        'module_scores': module_scores,
        'module_results': module_results,
        'scorable_modules_count': scorable_modules_count,
        'bento_cards': bento_cards,
        'home_alert_count': home_alert_count,
        'staff_module_alerts': staff_module_alerts,
        'pillar_alert_counts': pillar_alert_counts,
        'recent_activities': recent_activities,
        'dashboard_schedule_items': dashboard_schedule_items,
        'acuity_caption': acuity_caption,
        'task_vel_doc_ontime': task_vel_doc_ontime,
        'task_vel_doc_total': task_vel_doc_total,
        'task_vel_doc_pct': task_vel_doc_pct,
        'task_vel_cpd_pts': task_vel_cpd_pts,
        'task_vel_cpd_pct': task_vel_cpd_pct,
        'task_vel_caption': task_vel_caption,
        'prod_trend_caption': prod_trend_caption,
        'mypsq_gauge_caption': mypsq_gauge_caption,
        'today_date': date.today().strftime('%d %B %Y'),
        'clinical_score': score_clinical,
        'operational_score': score_ops_coding,
        'interpersonal_rating': "High",
        'staff_name': staff_name,
        'staff_dept': staff_dept,
        'demo_fms_facilities': _demo_fms_facilities(request.user.profile) if section == 'Clinical' else None,
        'staff_dept_display': staff_dept_display,
        'peer_staff_list': peer_staff_list,
        'has_proc': locals().get('has_proc', False),
        'has_cpd': locals().get('has_cpd', False),
        'has_docs': locals().get('has_docs', False),
        'has_policy': locals().get('has_policy', False),
        'has_prod': locals().get('has_prod', False),
        'has_innov': locals().get('has_innov', False),
        'has_mypsq': locals().get('has_mypsq', False),
        'has_ei': locals().get('has_ei', False),
        'has_team': locals().get('has_team', False),
        'has_mentor': locals().get('has_mentor', False),
        'completed_modules_count': locals().get('completed_modules_count', 0),
        'portfolio_compliance_pct': locals().get('portfolio_compliance_pct', 0),
        'update_tracker_groups': locals().get('update_tracker_groups', []),
        'activity_summary': locals().get('activity_summary', {}),
        'review_modules': locals().get('review_modules', []),
        'cusum_pct': locals().get('cusum_pct', 85),
        'policy_pct': locals().get('policy_pct', 90),

        # --- DATA SEBENAR EWMA PRODUCTIVITY COACHING (STAFF) ---
        'productivity_ewma': productivity_ewma,

        # --- DATA SEBENAR INNOVATION MILESTONE (STAFF) ---
        'innovation_milestone': innovation_milestone,

        # --- DATA SEBENAR MyPSQ ROLLING 3-MONTH COACHING (STAFF) ---
        'mypsq_rolling': mypsq_rolling,

        # --- DATA SEBENAR EI WELLNESS CHECK-IN (STAFF) ---
        'ei_wellness': ei_wellness,

        # --- DATA SEBENAR TEAMWORK & KUDOS RECOGNITION (STAFF) ---
        'teamwork_profile': teamwork_profile,

        # --- DATA SEBENAR TRAINING & MENTORSHIP TRAJECTORY (STAFF) ---
        'mentorship_profile': mentorship_profile,

        # --- DATA SEBENAR CUSUM SHADOW MODE (STAFF) ---
        'cusum_snapshot': locals().get('snap', None),
        'cusum_state': locals().get('cusum_state', 'INSUFFICIENT_DATA'),
        'cusum_state_label': locals().get('cusum_state_label', 'Insufficient Data'),
        'cusum_value': locals().get('cusum_value', 0.0),
        'cusum_threshold_progress_pct': locals().get('cusum_threshold_progress_pct', 0.0),
        'cusum_alert_count': locals().get('cusum_alert_count', 0),
        'cusum_observation_count': locals().get('cusum_observation_count', 0),
        'cusum_skipped_count': locals().get('cusum_skipped_count', 0),
        'cusum_last_event_at': locals().get('cusum_last_event_at', None),
        'cusum_last_alert_at': locals().get('cusum_last_alert_at', None),
        'cusum_computed_at': locals().get('cusum_computed_at', None),
        'cusum_h': locals().get('cusum_h', 4.5),
        'cusum_watch_threshold': locals().get('cusum_watch_threshold', 2.25),
        'cusum_late_count': cusum_late_count,
        'cusum_pending_count': cusum_pending_count,
        'ai_risk_tier': ai_risk_tier,
        'ai_alert_title': ai_alert_title,
        'ai_alert_msg': ai_alert_msg,
        'ai_action_text': ai_action_text,
        'score_clinical': score_clinical,
        'score_ops_coding': score_ops_coding,
        'score_interpersonal': score_interpersonal,
        'pri_score': pri_score,
        'promotion_tier': promotion_tier,
        'promotion_color': promotion_color,
        'next_grade': next_grade,
        
        # --- DATA MyPSQ & STAFF KUDOS QR UNTUK PORTAL STAF ---
        'qr_eval_url': qr_eval_url,
        'kudos_qr_url': kudos_qr_url,
        'kudos_qr_target': kudos_qr_target,
        'kudos_qr_target_id': kudos_qr_target_id,
        'kudos_qr_self_scan': kudos_qr_self_scan,
        'doctor_username': doctor_username,
    }
    return render(request, 'dashboard/staff_dashboard.html', context)


from django.contrib.auth.models import User
from .models import UserProfile
from django.http import HttpResponse

@login_required(login_url='/login/')
def hpu_dashboard(request):
    """
    Pusat Kawalan HPU: Pengurusan Pengguna, Agihan Fasiliti, & Selenggara Peranan
    """
    if request.session.get('role') != 'admin_hpu':
        return redirect('login')

    if request.method == 'POST':
        form_type = request.POST.get('form_type')

        # 1. CIPTA PENGGUNA BAHARU DARI DASHBOARD HPU
        if form_type == 'create_user':
            username = request.POST.get('username', '').strip()
            password = request.POST.get('password', '').strip()
            role = request.POST.get('role', 'STAFF')
            department = request.POST.get('department', 'FMS')
            facility = request.POST.get('facility', 'Klinik Kesihatan Medong').strip()
            state = request.POST.get('state', 'Sarawak').strip()

            valid_scopes = {choice[0] for choice in UserProfile.HOD_SCOPE_CHOICES}
            scope = request.POST.get('scope', 'FACILITY')
            if scope not in valid_scopes:
                scope = 'FACILITY'

            if role == 'HOD':
                if scope in ('FACILITY', 'STATE') and not state:
                    messages.error(
                        request,
                        translate('Error: HOD State/Facility scope requires State.', get_request_language(request)),
                    )
                    return redirect('hpu_dashboard')
                if scope == 'FACILITY' and not facility:
                    messages.error(
                        request,
                        translate('Error: HOD Facility scope requires Facility/Clinic.', get_request_language(request)),
                    )
                    return redirect('hpu_dashboard')

            if User.objects.filter(username=username).exists():
                messages.error(
                    request,
                    _ui_message(
                        request,
                        f"Error: User ID '{username}' already exists in database.",
                        f"Ralat: ID Pengguna '{username}' sudah wujud dalam pangkalan data.",
                    ),
                )
            else:
                new_user = User.objects.create_user(username=username, password=password)
                UserProfile.objects.create(
                    user=new_user,
                    role=role,
                    department=department,
                    assigned_facility=facility,
                    assigned_state=state,
                    hod_scope=scope if role == 'HOD' else 'NATIONAL'
                )
                messages.success(
                    request,
                    _ui_message(
                        request,
                        f"✅ User account '{username}' successfully registered and assigned to {facility}.",
                        f"✅ Akaun pengguna '{username}' berjaya didaftarkan dan ditugaskan ke {facility}.",
                    ),
                )
            return redirect('hpu_dashboard')

        # 2. KEMAS KINI PROFIL PENGGUNA (ROLE, DEPT, FASILITI)
        elif form_type == 'edit_user':
            original_username = request.POST.get('original_username', '').strip()
            target_user = User.objects.filter(username=original_username).first()

            if target_user:
                new_role = request.POST.get('role', 'STAFF')
                new_dept = request.POST.get('department', 'FMS')
                new_facility = request.POST.get('facility', 'Klinik Kesihatan Medong').strip()
                new_state = request.POST.get('state', 'Sarawak').strip()

                valid_scopes = {choice[0] for choice in UserProfile.HOD_SCOPE_CHOICES}
                new_scope = request.POST.get('scope', 'FACILITY')
                if new_scope not in valid_scopes:
                    new_scope = 'FACILITY'

                if new_role == 'HOD':
                    if new_scope in ('FACILITY', 'STATE') and not new_state:
                        messages.error(
                            request,
                            translate('Error: HOD State/Facility scope requires State.', get_request_language(request)),
                        )
                        return redirect('hpu_dashboard')
                    if new_scope == 'FACILITY' and not new_facility:
                        messages.error(
                            request,
                            translate('Error: HOD Facility scope requires Facility/Clinic.', get_request_language(request)),
                        )
                        return redirect('hpu_dashboard')

                profile, _ = UserProfile.objects.get_or_create(user=target_user)
                profile.role = new_role
                profile.department = new_dept
                profile.assigned_facility = new_facility
                profile.assigned_state = new_state
                profile.hod_scope = new_scope if new_role == 'HOD' else 'NATIONAL'
                profile.save()

                messages.success(
                    request,
                    _ui_message(
                        request,
                        f"✅ Profile for '{original_username}' updated ({new_role} • {new_facility}).",
                        f"✅ Profil '{original_username}' dikemas kini ({new_role} • {new_facility}).",
                    ),
                )
            else:
                messages.error(
                    request,
                    _ui_message(
                        request,
                        f"Error: User '{original_username}' not found.",
                        f"Ralat: Pengguna '{original_username}' tidak ditemui.",
                    ),
                )
            return redirect('hpu_dashboard')

        # 3. PADAM PENGGUNA
        elif form_type == 'delete_user':
            target_username = request.POST.get('target_username', '').strip()
            if target_username != request.user.username:
                User.objects.filter(username=target_username).delete()
                messages.success(
                    request,
                    _ui_message(
                        request,
                        f"🗑️ User account '{target_username}' has been deleted.",
                        f"🗑️ Akaun pengguna '{target_username}' telah dipadam.",
                    ),
                )
            else:
                messages.error(
                    request,
                    f"Error: {translate('You cannot delete your own administrative account.', get_request_language(request))}",
                )
            return redirect('hpu_dashboard')

        # 4. TETAPAN BAHASA HPU (en / ms)
        elif form_type == 'system_settings':
            if 'language' in request.POST:
                language = set_request_language(request, request.POST.get('language'))
            else:
                language = get_request_language(request)
            messages.success(
                request,
                f"✅ {translate('System preferences successfully updated.', language)}",
            )
            return redirect('hpu_dashboard')

    # Dapatkan senarai semua profil pengguna
    all_users = UserProfile.objects.all().select_related('user').order_by('-id')

    clinics, centers = clinic_directory()
    context = {
        'users': all_users,
        'senarai_negeri': list(centers.keys()),
        'senarai_klinik': [k['name'] for k in clinics],
        'hod_scope_choices': UserProfile.HOD_SCOPE_CHOICES,
    }
    return render(request, 'dashboard/hpu_dashboard.html', context)


@login_required(login_url='/login/')
def auditor_dashboard(request):
    """Read-only aggregate quality-audit portal for the AUDITOR role.

    The page deliberately exposes counts only.  It never renders patient
    identifiers, staff clinical notes or free-text feedback.
    """

    role = getattr(getattr(request.user, 'profile', None), 'role', '')
    if not (request.user.is_superuser or role in {'AUDITOR', 'HPU_ADMIN'}):
        return redirect('login')

    if request.method == 'POST' and request.POST.get('form_type') == 'system_settings':
        if 'language' in request.POST:
            language = set_request_language(request, request.POST.get('language'))
        else:
            language = get_request_language(request)
        messages.success(
            request,
            f"✅ {translate('System preferences successfully updated.', language)}",
        )
        return redirect('audit_dashboard')

    context = {
        'audit_staff_count': UserProfile.objects.filter(role='STAFF').count(),
        'audit_hod_count': UserProfile.objects.filter(role='HOD').count(),
        'audit_pending_cpd_count': CPDClaim.objects.filter(status='PENDING').count(),
        'audit_verified_cpd_count': CPDClaim.objects.filter(status='APPROVED').count(),
        'audit_pending_documentation_count': DocumentationLog.objects.filter(
            is_completed=False
        ).count(),
        'audit_verified_procedure_count': ProcedureLog.objects.filter(
            is_verified=True
        ).count(),
    }
    return render(request, 'dashboard/auditor_dashboard.html', context)


# ==========================================
# OVERALL ANALYTICS (DRILL-DOWN FASA 1)
# ==========================================
@hod_required
def overall_analytics_view(request):
    """
    Paparan khas untuk perincian mendalam 4 Kad Overall Statistics.
    Menerima parameter URL '?type=facilities|staff|performance|evaluations'
    """
    analytic_type = request.GET.get('type', 'facilities')

    # === LOGIK SKOP HOD ===
    hod_scope = request.user.profile.hod_scope
    hod_state = getattr(request.user.profile, 'assigned_state', None)
    hod_facility = getattr(request.user.profile, 'assigned_facility', None)

    # --- TAPIS NEGERI ---
    clinics, centers = clinic_directory()
    senarai_negeri = list(centers.keys())
    pilihan_negeri, pilihan_klinik = request.hod.state, request.hod.clinic
    senarai_klinik = [site['name'] for site in request.hod.sites(clinics)]
    klinik_dipaparkan = [site for site in request.hod.sites(clinics)
                         if pilihan_klinik in ('All Clinics', site['name'])]

    is_facility_locked = (hod_scope == 'FACILITY')
    is_state_locked = (hod_scope == 'STATE')
    
    hod_name = f"{request.user.first_name} {request.user.last_name}".strip() or request.user.username
    hod_facility_label = _hod_scope_label(hod_scope, hod_state, hod_facility)

    # --- KUMPUL DATA MENTAH UNTUK STATISTIK & JADUAL PERINCIAN ---
    # Senarai fasiliti kekal sebagai registri kawasan; semua angka staf dan
    # markah di bawah diambil daripada akaun STAFF sebenar dalam skop HOD.
    active_facilities = len(klinik_dipaparkan) if pilihan_klinik == 'All Clinics' else 1
    dept = request.user.profile.department
    senarai_doktor, staff_by_label = request.hod.picker
    staff_users = list(staff_by_label.values())
    senarai_doktor_lengkap = _build_hod_staff_records(
        staff_users,
        labels_by_user_id={
            staff.id: label for label, staff in staff_by_label.items()
        },
    )
    senarai_doktor_lengkap.sort(
        key=lambda row: (
            row['score'] is None,
            -(row['score'] or 0),
            row['name'].lower(),
        )
    )

    total_staff = len(senarai_doktor_lengkap)
    avg_performance = _mean_score(
        row['score'] for row in senarai_doktor_lengkap
    )
    evaluations_completed = sum(
        row['scorable_modules'] for row in senarai_doktor_lengkap
    )

    tier_1_count = sum(
        1 for row in senarai_doktor_lengkap
        if row['score'] is not None and row['score'] >= 85
    )
    tier_2_count = sum(
        1 for row in senarai_doktor_lengkap
        if row['score'] is not None and 70 <= row['score'] < 85
    )
    tier_3_count = sum(
        1 for row in senarai_doktor_lengkap
        if row['score'] is not None and row['score'] < 70
    )
    no_data_count = sum(
        1 for row in senarai_doktor_lengkap if row['score'] is None
    )

    def _roster_rate(count):
        return int(round((count / total_staff) * 100)) if total_staff else 0

    tier_distribution = {
        'tier_1_count': tier_1_count,
        'tier_2_count': tier_2_count,
        'tier_3_count': tier_3_count,
        'no_data_count': no_data_count,
        'tier_1_rate': _roster_rate(tier_1_count),
        'tier_2_rate': _roster_rate(tier_2_count),
        'tier_3_rate': _roster_rate(tier_3_count),
        'no_data_rate': _roster_rate(no_data_count),
    }

    recent_feedback = (
        HODFeedback.objects
        .filter(receiver_staff__in=staff_users)
        .select_related('sender_hod', 'receiver_staff')
        .order_by('-created_at')[:20]
    )
    severity_styles = {
        'KUDOS': ('status-excellent', 'Kudos'),
        'INFO': ('status-moderate', 'Info'),
        'WARNING': ('status-moderate', 'Warning'),
        'URGENT': ('status-needs-attention', 'Urgent'),
    }
    recent_evaluations = []
    for feedback in recent_feedback:
        reviewer = (
            f'{feedback.sender_hod.first_name} '
            f'{feedback.sender_hod.last_name}'
        ).strip() or feedback.sender_hod.username
        receiver = (
            f'{feedback.receiver_staff.first_name} '
            f'{feedback.receiver_staff.last_name}'
        ).strip() or feedback.receiver_staff.username
        css_class, label = severity_styles.get(
            feedback.severity, ('status-moderate', feedback.severity)
        )
        if feedback.is_acknowledged:
            label = f'{label} • Acknowledged'
        recent_evaluations.append({
            'created_at': timezone.localtime(feedback.created_at),
            'receiver_name': f'Dr. {receiver}',
            'module': feedback.module_reference,
            'reviewer': f'Dr. {reviewer}',
            'status': label,
            'status_class': css_class,
        })

    cusum_alert_rows = _hod_cusum_alerts(staff_users)
    context = {
        'analytic_type': analytic_type,
        'senarai_negeri': senarai_negeri,
        'pilihan_negeri': pilihan_negeri,
        'senarai_klinik': ["All Clinics"] + senarai_klinik,
        'pilihan_klinik': pilihan_klinik,
        'is_facility_locked': is_facility_locked,
        'is_state_locked': is_state_locked,
        'hod_scope': hod_scope,
        'hod_name': hod_name,
        'hod_facility_label': hod_facility_label,

        # Data Sidebar
        'active_facilities': active_facilities,
        'total_staff': total_staff,
        'avg_performance': avg_performance,
        'evaluations_completed': evaluations_completed,
        'pending_validation_count': _hod_pending_validation_count(staff_users),
        'fast_track_count': tier_1_count,
        'action_urgent_count': len(cusum_alert_rows),
        'cusum_top_alerts': [
            {
                'officer_name': 'Dr. {}'.format(
                    (
                        f'{alert.officer.first_name} '
                        f'{alert.officer.last_name}'
                    ).strip() or alert.officer.username
                ),
                'alert_count': alert.alert_count,
            }
            for alert in cusum_alert_rows
        ],

        # Data Mentah Untuk Dibedah di Fasa 2 (HTML)
        'klinik_dipaparkan': klinik_dipaparkan,
        'senarai_doktor_lengkap': senarai_doktor_lengkap,
        'tier_distribution': tier_distribution,
        'recent_evaluations': recent_evaluations,
        'dept': dept,
    }

    return render(request, 'dashboard/overall_analytics.html', context)

# ==========================================
# DEDICATED OFFICER COGNITIVE PROFILE (10-MODULE RADAR & DB INTEGRATED)
# ==========================================
@hod_required
def officer_profile_view(request):
    target_user = request.hod.selected
    if not target_user:
        from django.http import Http404
        raise Http404
    officer_name = target_user.username
    clinic_name = request.hod.clinic
    state_name = request.hod.state
        
    # 2. Tarik Data Sebenar 10 Modul & PRI (Data Honesty: Tiada Nilai Rekaan)
    categories = [
        'Procedure Log', 'CPD Points', 'Policies (SOP)', 'Doc. Audit', 
        'Productivity', 'Innovation', 
        'Patient Exp.', 'Emotional Intel.', 'Teamwork', 'Mentorship'
    ]
    module_keys = [
        'clinical_delivery', 'cpd', 'policies', 'documentation',
        'productivity', 'innovation',
        'mypsq', 'emotional_intelligence', 'teamwork', 'mentorship',
    ]

    if target_user:
        mod_payload = get_module_scores(target_user)
        mod_scores = mod_payload['by_key']
        score_clinical = _mean_score([
            mod_scores.get('clinical_delivery', {}).get('score'),
            mod_scores.get('documentation', {}).get('score'),
            mod_scores.get('policies', {}).get('score'),
            mod_scores.get('cpd', {}).get('score'),
        ]) or 0.0
        score_ops = _mean_score([
            mod_scores.get('productivity', {}).get('score'),
            mod_scores.get('innovation', {}).get('score'),
        ]) or 0.0
        score_interp = _mean_score([
            mod_scores.get('mypsq', {}).get('score'),
            mod_scores.get('emotional_intelligence', {}).get('score'),
            mod_scores.get('teamwork', {}).get('score'),
            mod_scores.get('mentorship', {}).get('score'),
        ]) or 0.0
        score_cpd = mod_scores.get('cpd', {}).get('score') or 0.0
        avg_val = _mean_score([m.get('score') for m in mod_payload.get('modules', [])])
        total_score = avg_val if avg_val is not None else 0.0
        if avg_val is None:
            promotion_tier = "No Data"
        elif total_score >= 85:
            promotion_tier = "Tier 1: Fast-Track Candidate"
        elif total_score >= 70:
            promotion_tier = "Tier 2: On-Track (Time-Based)"
        else:
            promotion_tier = "Tier 3: Action Required"
        grade_label = target_user.profile.get_department_display() if hasattr(target_user, 'profile') else 'Medical Officer'
        values = [
            round(float(mod_scores[k]['score']), 1) if mod_scores[k]['score'] is not None else 0
            for k in module_keys
        ]
    else:
        score_clinical = 0.0
        score_ops = 0.0
        score_interp = 0.0
        score_cpd = 0.0
        total_score = 0.0
        promotion_tier = "No Data"
        grade_label = "Unassigned"
        values = [0] * 10

    if promotion_tier == "No Data":
        status = "No Data"
    elif total_score >= 85:
        status = "Outstanding"
    elif total_score >= 70:
        status = "Competent"
    else:
        status = "Needs Attention"

    # 4. Bina Radar Chart 10 Modul Bertemakan Royal Purple
    fig_radar = go.Figure()
    fig_radar.add_trace(go.Scatterpolar(
        r=values + [values[0]],
        theta=categories + [categories[0]],
        fill='toself',
        fillcolor='rgba(109, 62, 196, 0.22)',
        line=dict(color='#6d3ec4', width=3),
        marker=dict(size=7, color='#150a35', symbol='circle'),
        hoverinfo='r+theta',
        name='Competency'
    ))
    fig_radar.update_layout(
        polar=dict(
            bgcolor='rgba(243, 237, 255, 0.45)',
            radialaxis=dict(visible=True, range=[0, 100], showgrid=True, gridcolor='#e7dff2', tickfont=dict(size=9.5, color='#150a35')),
            angularaxis=dict(showgrid=True, gridcolor='#e7dff2', linecolor='#e7dff2', tickfont=dict(size=10.5, color='#150a35', weight='bold'))
        ),
        margin=dict(t=25, b=25, l=45, r=45),
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
        showlegend=False,
        height=380
    )
    radar_html = fig_radar.to_html(full_html=False, include_plotlyjs=False, config={'displayModeBar': False})

    promotion_track = promotion_tier.split(":")[0] if ":" in str(promotion_tier) else promotion_tier

    context = {
        'officer_name': officer_name,
        'officer_display': f'Dr. {target_user.get_full_name() or target_user.username}',
        'clinic_name': clinic_name,
        'state_name': state_name,
        'total_score': total_score,
        'status': status,
        'promotion_tier': promotion_tier,
        'promotion_track': promotion_track,
        'grade_label': grade_label,
        'score_clinical': score_clinical,
        'score_ops': score_ops,
        'score_interp': score_interp,
        'score_cpd': score_cpd,
        'radar_html': radar_html,
    }
    return render(request, 'dashboard/officer_profile.html', context)


# ==========================================
# 4 HALAMAN KHUSUS (DEDICATED INSIGHT VIEWS)
# ==========================================

@hod_required
def action_center_insight_view(request):
    """
    Dedicated Insight Page: HOD Action Center (Red Flags & Triage)
    """
    hod_scope = request.user.profile.hod_scope
    hod_state = getattr(request.user.profile, 'assigned_state', None)
    hod_facility = getattr(request.user.profile, 'assigned_facility', None)

    clinics, centers = clinic_directory()
    senarai_negeri = list(centers.keys())
    pilihan_negeri, pilihan_klinik = request.hod.state, request.hod.clinic
    senarai_klinik = [site['name'] for site in request.hod.sites(clinics)]

    hod_name = f"{request.user.first_name} {request.user.last_name}".strip() or request.user.username

    # Tapis staf sebenar mengikut skop negeri/fasiliti HOD.
    dept = request.user.profile.department
    senarai_doktor, staff_by_label = request.hod.picker
    staff_in_scope = list(staff_by_label.values())

    # Semak sama ada wujud sebarang alert CUSUM sebenar
    cusum_breaches = _hod_cusum_alerts(staff_in_scope)
    cusum_urgent_count = len(cusum_breaches)
    cusum_top_alerts = [
        {
            'officer_name': 'Dr. {}'.format(
                (
                    f"{breach.officer.first_name} "
                    f"{breach.officer.last_name}"
                ).strip() or breach.officer.username
            ),
            'alert_count': breach.alert_count,
        }
        for breach in cusum_breaches
    ]

    scorecards, staff_summaries = _build_hod_module_scorecards(
        list(staff_by_label.values()),
        labels_by_user_id={
            staff.id: label for label, staff in staff_by_label.items()
        },
    )
    score_by_key = {card['key']: card['score'] for card in scorecards}
    fast_track_count = sum(
        1 for summary in staff_summaries
        if summary['module_average'] is not None
        and summary['module_average'] >= 85
    )

    staff_ids = [staff.id for staff in staff_in_scope]
    pending_procedure_count = 0
    pending_cpd_count = 0
    pending_policy_count = 0
    pending_innovation_count = 0
    pending_mentorship_count = 0
    if staff_ids:
        pending_procedure_count = ProcedureLog.objects.filter(
            officer_id__in=staff_ids, is_verified=False
        ).count()
        pending_cpd_count = CPDClaim.objects.filter(
            officer_id__in=staff_ids, status='PENDING'
        ).count()
        pending_policy_count = PolicyDeclaration.objects.filter(
            officer_id__in=staff_ids, is_verified=False
        ).count()
        pending_innovation_count = InnovationProject.objects.filter(
            officer_id__in=staff_ids, is_verified=False
        ).count()
        pending_mentorship_count = MentorshipSession.objects.filter(
            mentor_id__in=staff_ids,
            participant_role='mentor',
            is_verified=False,
        ).count()
    pending_validation_count = (
        pending_procedure_count
        + pending_cpd_count
        + pending_policy_count
        + pending_innovation_count
        + pending_mentorship_count
    )

    red_flags = []

    # Jika ada breach CUSUM sebenar, papar pegawai tersebut
    for b in cusum_breaches:
        o_name = f"Dr. {b.officer.first_name} {b.officer.last_name}".strip() or b.officer.username
        alert_time = b.last_alert_at.strftime('%d %b %Y, %I:%M %p') if b.last_alert_at else 'Recent Alert'
        red_flags.append({
            'type': 'CUSUM Alert (Documentation SLA)',
            'officer': o_name,
            'facility': getattr(b.officer.profile, 'assigned_facility', '') or pilihan_klinik,
            'severity': 'Urgent',
            'time': alert_time,
            'detail': f'4-Hour Documentation SLA breached (CUSUM value: {b.cusum_value:.4f}, Alert #{b.alert_count}).'
        })

    if fast_track_count:
        red_flags.append({
            'type': 'Fast-Track Candidates (Module Average ≥ 85%)',
            'officer': f'{fast_track_count} Staff',
            'facility': pilihan_klinik,
            'severity': 'Notice',
            'time': 'Live',
            'detail': f'{fast_track_count} officer(s) in scope currently meet the ≥85% fast-track review threshold.',
        })

    if pending_validation_count:
        detail_parts = []
        if pending_procedure_count:
            detail_parts.append(f'{pending_procedure_count} procedure log(s)')
        if pending_cpd_count:
            detail_parts.append(f'{pending_cpd_count} CPD claim(s)')
        if pending_policy_count:
            detail_parts.append(f'{pending_policy_count} policy declaration(s)')
        if pending_innovation_count:
            detail_parts.append(f'{pending_innovation_count} innovation project(s)')
        if pending_mentorship_count:
            detail_parts.append(f'{pending_mentorship_count} mentorship session(s)')
        red_flags.append({
            'type': 'Pending Approval Log',
            'officer': 'Multiple Officers',
            'facility': pilihan_klinik,
            'severity': 'Warning',
            'time': 'Live',
            'detail': f'{pending_validation_count} item(s) require HOD validation: {", ".join(detail_parts)}.',
        })

    doc_score = score_by_key.get('documentation')
    if doc_score is not None and doc_score < 80:
        red_flags.append({
            'type': 'SOP Documentation Drop',
            'officer': 'Department Aggregate',
            'facility': pilihan_klinik,
            'severity': 'Warning',
            'time': 'Live',
            'detail': f'Documentation quality is at {doc_score:.1f}%, below the 80% target.',
        })

    if not red_flags:
        red_flags.append({
            'type': 'CUSUM Status (Documentation SLA)',
            'officer': 'All Active Officers',
            'facility': pilihan_klinik if pilihan_klinik != 'All Clinics' else 'All Monitored Facilities',
            'severity': 'Notice',
            'time': 'Active Surveillance',
            'detail': 'Zero CUSUM breaches, pending validations, or documentation drop detected for this scope.'
        })

    context = {
        'senarai_negeri': senarai_negeri,
        'pilihan_negeri': pilihan_negeri,
        'senarai_klinik': ["All Clinics"] + senarai_klinik,
        'pilihan_klinik': pilihan_klinik,
        'hod_name': hod_name,
        'hod_facility_label': _hod_scope_label(
            hod_scope, hod_state, hod_facility
        ),
        'red_flags': red_flags,
        'dept': dept,
        'action_urgent_count': cusum_urgent_count,
        'fast_track_count': fast_track_count,
        'pending_validation_count': pending_validation_count,
        'cusum_top_alerts': cusum_top_alerts,
    }
    return render(request, 'dashboard/action_center_insight.html', context)


@hod_required
def kpi_analytics_insight_view(request):
    """
    Dedicated Insight Page: Department 10-Module KPI Deep-Dive (Data Honesty)
    """

    clinics, centers = clinic_directory()
    senarai_negeri = list(centers.keys())
    pilihan_negeri, pilihan_klinik = request.hod.state, request.hod.clinic
    senarai_klinik = [site['name'] for site in request.hod.sites(clinics)]

    hod_name = f"{request.user.first_name} {request.user.last_name}".strip() or request.user.username
    dept = request.user.profile.department

    _labels, staff_by_label = request.hod.picker
    scorecards, _summaries = _build_hod_module_scorecards(list(staff_by_label.values()))

    mod_labels = [c['label'] for c in scorecards]
    mod_scores = [c['score'] for c in scorecards]
    valid_scores = [s for s in mod_scores if s is not None]
    ytd_avg = round(sum(valid_scores) / len(valid_scores), 1) if valid_scores else None

    if ytd_avg is None:
        ytd_avg_display = "No Data"
        variance_display = "No Data"
        variance_color = "#64748b"
    else:
        diff = round(ytd_avg - 85.0, 1)
        ytd_avg_display = f"{ytd_avg:.1f}%"
        if diff >= 0:
            variance_display = f"+{diff:.1f}% (Achieved)"
            variance_color = "#16a34a"
        else:
            variance_display = f"{diff:.1f}% (Below Target)"
            variance_color = "#d97706"

    fig_trend = go.Figure()
    fig_trend.add_hline(
        y=85.0, line_dash="dash", line_color="#16a34a",
        annotation_text="KPI Target Threshold (85%)"
    )
    fig_trend.add_trace(go.Bar(
        x=mod_labels,
        y=[s if s is not None else 0 for s in mod_scores],
        name="Actual Module Score",
        marker=dict(
            color=['#6d3ec4' if s is not None else '#e2e8f0' for s in mod_scores],
            cornerradius=6,
        ),
        text=[f"{s:.1f}%" if s is not None else "No Data" for s in mod_scores],
        textposition='outside',
        textfont=dict(color='#150a35', size=10.5, weight='bold'),
    ))
    fig_trend.update_layout(
        height=340, margin=dict(l=30, r=20, t=25, b=55),
        paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
        showlegend=False,
        xaxis=dict(showgrid=False, tickangle=-20, tickfont=dict(size=10.5, color='#150a35', weight='bold', family='Inter')),
        yaxis=dict(showgrid=True, gridcolor='#e7dff2', range=[0, 112], tickfont=dict(size=10, color='#150a35', family='Inter'))
    )
    trend_chart_html = fig_trend.to_html(full_html=False, include_plotlyjs=False, config={'displayModeBar': False})

    context = {
        'senarai_negeri': senarai_negeri,
        'pilihan_negeri': pilihan_negeri,
        'senarai_klinik': ["All Clinics"] + senarai_klinik,
        'pilihan_klinik': pilihan_klinik,
        'hod_name': hod_name,
        'trend_chart_html': trend_chart_html,
        'ytd_avg_display': ytd_avg_display,
        'variance_display': variance_display,
        'variance_color': variance_color,
        'dept': dept,
    }
    return render(request, 'dashboard/kpi_insight.html', context)


@hod_required
def competency_matrix_insight_view(request):
    """
    Dedicated Insight Page: MO Competency Matrix & PRI Distribution (Data Honesty)
    """

    pilihan_negeri, pilihan_klinik = request.hod.state, request.hod.clinic

    hod_name = f"{request.user.first_name} {request.user.last_name}".strip() or request.user.username
    dept = request.user.profile.department

    _labels, staff_by_label = request.hod.picker
    staff_users = list(staff_by_label.values())[:15]
    _cards, summaries = _build_hod_module_scorecards(staff_users)

    mo_names = []
    z_data = []
    text_matrix = []

    for summary in summaries:
        mo_names.append(summary['name'])
        c_val = int(round(summary['clinical_score'])) if summary['clinical_score'] is not None else 0
        o_val = int(round(summary['operational_score'])) if summary['operational_score'] is not None else 0
        i_val = int(round(summary['interpersonal_score'])) if summary['interpersonal_score'] is not None else 0
        z_data.append([c_val, o_val, i_val])
        text_matrix.append([
            f"{c_val}%" if summary['clinical_score'] is not None else "No Data",
            f"{o_val}%" if summary['operational_score'] is not None else "No Data",
            f"{i_val}%" if summary['interpersonal_score'] is not None else "No Data",
        ])

    tunjang_labels = ['Clinical', 'Operational', 'Interpersonal']

    fig_heat = go.Figure(data=go.Heatmap(
        z=z_data if z_data else [[0, 0, 0]],
        x=tunjang_labels,
        y=mo_names if mo_names else ["No Officers in Scope"],
        text=text_matrix if text_matrix else [["No Data", "No Data", "No Data"]],
        texttemplate="<b>%{text}</b>",
        colorscale=[[0, '#f3edff'], [0.4, '#d8c7f4'], [0.7, '#a577ff'], [1.0, '#6d3ec4']],
        textfont=dict(size=11, color="#150a35", family='Inter'),
        showscale=False, xgap=5, ygap=5,
        hovertemplate="<b>Pegawai:</b> %{y}<br><b>Tunjang:</b> %{x}<br><b>Skor:</b> %{text}<extra></extra>"
    ))
    fig_heat.update_layout(
        height=max(320, 75 + (len(mo_names) * 48)),
        margin=dict(l=140, r=20, t=20, b=30),
        paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
        xaxis=dict(fixedrange=True, tickfont=dict(size=11, color='#150a35', weight='bold', family='Inter')),
        yaxis=dict(fixedrange=True, tickfont=dict(size=11, color='#150a35', weight='bold', family='Inter'), autorange="reversed")
    )
    heatmap_html = fig_heat.to_html(full_html=False, include_plotlyjs=False, config={'displayModeBar': False})

    clinics, centers = clinic_directory()
    context = {
        'senarai_negeri': list(centers.keys()),
        'pilihan_negeri': pilihan_negeri,
        'senarai_klinik': ["All Clinics", pilihan_klinik] if pilihan_klinik != "All Clinics" else ["All Clinics"],
        'pilihan_klinik': pilihan_klinik,
        'hod_name': hod_name,
        'heatmap_html': heatmap_html,
        'dept': dept,
    }
    return render(request, 'dashboard/competency_insight.html', context)


@hod_required
def officers_directory_insight_view(request):
    """
    Dedicated Insight Page: Staffs Directory & Roster Allocation
    """
    hod_scope = request.user.profile.hod_scope
    hod_state = getattr(request.user.profile, 'assigned_state', None)
    hod_facility = getattr(request.user.profile, 'assigned_facility', None)

    clinics, centers = clinic_directory()
    senarai_negeri = list(centers.keys())
    pilihan_negeri, pilihan_klinik = request.hod.state, request.hod.clinic

    hod_name = f"{request.user.first_name} {request.user.last_name}".strip() or request.user.username
    hod_facility_label = _hod_scope_label(hod_scope, hod_state, hod_facility)
    dept = request.user.profile.department

    senarai_doktor, staff_by_label = request.hod.picker
    staff_users = list(staff_by_label.values())
    senarai_doktor_lengkap = _build_hod_staff_records(
        staff_users,
        labels_by_user_id={
            staff.id: label for label, staff in staff_by_label.items()
        },
    )
    senarai_doktor_lengkap.sort(key=lambda row: row['name'].lower())
    cusum_alert_rows = _hod_cusum_alerts(staff_users)

    context = {
        'senarai_negeri': senarai_negeri,
        'pilihan_negeri': pilihan_negeri,
        'pilihan_klinik': pilihan_klinik,
        'hod_name': hod_name,
        'hod_facility_label': hod_facility_label,
        'senarai_doktor': senarai_doktor,
        'senarai_doktor_lengkap': senarai_doktor_lengkap,
        'dept': dept,
        'pending_validation_count': _hod_pending_validation_count(staff_users),
        'fast_track_count': sum(
            1 for row in senarai_doktor_lengkap
            if row['score'] is not None and row['score'] >= 85
        ),
        'action_urgent_count': len(cusum_alert_rows),
        'cusum_top_alerts': [
            {
                'officer_name': 'Dr. {}'.format(
                    (
                        f'{alert.officer.first_name} '
                        f'{alert.officer.last_name}'
                    ).strip() or alert.officer.username
                ),
                'alert_count': alert.alert_count,
            }
            for alert in cusum_alert_rows
        ],
    }
    return render(request, 'dashboard/officers_directory_insight.html', context)

# ==========================================
# FASA 1: LOGIK BORANG MyPSQ PESAKIT (PUBLIC ACCESS)
# ==========================================
from django.shortcuts import get_object_or_404
from .models import MyPSQFeedback

def patient_mypsq_view(request, doctor_username):
    """
    Paparan awam untuk pesakit mengisi borang MyPSQ bagi doktor spesifik.
    URL contoh: /evaluate/admin/ (Mesra ujian & menyokong fallback data)
    """
    # Doktor mesti wujud dan aktif. Jangan sesekali fallback kepada akaun rawak.
    doctor_username = urllib.parse.unquote(doctor_username).strip()
    doctor_obj = get_object_or_404(User, username=doctor_username, is_active=True)
    doctor_profile = getattr(doctor_obj, 'profile', None)
    doc_full_name = f"{doctor_obj.first_name} {doctor_obj.last_name}".strip() or doctor_username
    facility_name = (
        getattr(doctor_profile, 'assigned_facility', None)
        if doctor_profile else None
    ) or 'Klinik Kesihatan Medong'

    # Jika pesakit telah menekan butang Submit
    if request.method == 'POST':
        q1 = min(5, max(1, _parse_int(request.POST.get('q1'), 5)))
        q2 = min(5, max(1, _parse_int(request.POST.get('q2'), 5)))
        q3 = min(5, max(1, _parse_int(request.POST.get('q3'), 5)))
        q4 = min(5, max(1, _parse_int(request.POST.get('q4'), 5)))
        q5 = min(5, max(1, _parse_int(request.POST.get('q5'), 5)))
        q6 = min(5, max(1, _parse_int(request.POST.get('q6'), 5)))
        q7 = min(5, max(1, _parse_int(request.POST.get('q7'), 5)))
        
        comments = request.POST.get('patient_comments', '')
        pt_category = request.POST.get('patient_category', 'Outpatient')

        MyPSQFeedback.objects.create(
            doctor=doctor_obj,
            patient_category=pt_category,
            q1_general=q1,
            q2_technical=q2,
            q3_interpersonal=q3,
            q4_communication=q4,
            q5_financial=q5,
            q6_time=q6,
            q7_accessibility=q7,
            patient_comments=comments
        )
        
        messages.success(
            request,
            translate(
                'Thank you! Your feedback is very valuable to us.',
                get_request_language(request),
            ),
        )
        return redirect('patient_mypsq_form', doctor_username=doctor_username)

    context = {
        'doctor_username': doctor_username,
        'doc_full_name': doc_full_name,
        'facility_name': facility_name,
    }
    return render(request, 'dashboard/patient_mypsq_form.html', context)

