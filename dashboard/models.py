from django.core.exceptions import ValidationError
from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone

# ==========================================
# 1. PROFIL PENGGUNA & PERANAN (USER PROFILE)
# ==========================================
class UserProfile(models.Model):
    ROLE_CHOICES = (
        ('HPU_ADMIN', 'Super Admin (HQ)'),
        ('HOD', 'Ketua Jabatan / Pakar'),
        ('STAFF', 'Pegawai Perubatan (MO)'),
        ('AUDITOR', 'Pegawai Audit Kualiti'),
    )

    DEPT_CHOICES = (
        ('CTS', 'Cardiothoracic Surgery (CTS)'),
        ('FMS', 'Family Medicine Specialist (FMS)'),
        ('PEDS', 'Pediatrics'),
        ('ONG', 'Obstetrics & Gynaecology'),
        ('HQ', 'Ibu Pejabat (HQ)'),
    )

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='profile')
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='STAFF')
    department = models.CharField(max_length=10, choices=DEPT_CHOICES, default='CTS')
    phone_number = models.CharField(max_length=15, blank=True, null=True)
    
    HOD_SCOPE_CHOICES = (
        ('FACILITY', 'HOD Fasiliti (Klinik/Hospital)'),
        ('STATE', 'Ketua Perkhidmatan Negeri'),
        ('NATIONAL', 'Ketua Perkhidmatan Kebangsaan'),
    )

    hod_scope = models.CharField(max_length=20, choices=HOD_SCOPE_CHOICES, default='FACILITY')
    assigned_state = models.CharField(max_length=50, blank=True, null=True)
    assigned_facility = models.CharField(max_length=150, blank=True, null=True)

    def __str__(self):
        return f"{self.user.first_name} {self.user.last_name} ({self.get_role_display()})"


# ==========================================
# 2. TUNJANG KLINIKAL (CLINICAL EXCELLENCE)
# ==========================================

# A. Modul: Clinical Delivery (CUSUM Log)
class ProcedureLog(models.Model):
    officer = models.ForeignKey(User, on_delete=models.CASCADE, related_name='procedure_logs')
    patient_ref = models.CharField(max_length=64, blank=True, null=True, db_index=True) # Hash SHA-256 sahaja
    clinical_domain = models.CharField(max_length=10, blank=True, null=True) # CTS / FMS
    facility = models.CharField(max_length=150, blank=True, null=True)
    procedure_name = models.CharField(max_length=150, default="LIMA-LAD Procedure")
    procedure_date = models.DateField(default=timezone.localdate)
    primary_diagnosis = models.CharField(max_length=200, blank=True, null=True)
    previous_intervention = models.CharField(max_length=200, blank=True, null=True)
    comorbidities = models.JSONField(default=list, blank=True) # Senarai komorbiditi
    lvef_percent = models.FloatField(blank=True, null=True)
    coronary_anatomy = models.CharField(max_length=100, blank=True, null=True)
    nyha_class = models.CharField(max_length=10, blank=True, null=True)
    duration_illness = models.CharField(max_length=50, blank=True, null=True)
    systolic_bp = models.PositiveSmallIntegerField(blank=True, null=True)
    diastolic_bp = models.PositiveSmallIntegerField(blank=True, null=True)
    hba1c_percent = models.FloatField(blank=True, null=True)
    ldl_mmol_l = models.FloatField(blank=True, null=True)

    # Renal Function & CKD Staging (NDR Aligned)
    serum_creatinine = models.FloatField(blank=True, null=True)
    egfr = models.FloatField(blank=True, null=True)
    ckd_stage = models.CharField(max_length=30, blank=True, null=True)
    urine_microalbumin = models.CharField(max_length=30, blank=True, null=True)

    # Annual Complication Screening & Organ Damage (NDR Aligned)
    visual_acuity = models.CharField(max_length=50, blank=True, null=True)
    fundus_result = models.CharField(max_length=50, blank=True, null=True)
    fundus_date = models.DateField(blank=True, null=True)
    foot_exam_risk = models.CharField(max_length=50, blank=True, null=True)
    foot_exam_date = models.DateField(blank=True, null=True)
    ecg_result = models.CharField(max_length=50, blank=True, null=True)
    ecg_date = models.DateField(blank=True, null=True)
    cxr_result = models.CharField(max_length=50, blank=True, null=True)
    cxr_date = models.DateField(blank=True, null=True)
    fatty_liver = models.CharField(max_length=30, blank=True, null=True)
    fatty_liver_date = models.DateField(blank=True, null=True)
    ed_screening = models.CharField(max_length=30, blank=True, null=True)
    dietitian_referral_date = models.DateField(blank=True, null=True)

    is_successful = models.BooleanField(default=True)
    complication_occurred = models.BooleanField(default=False)
    target_achieved = models.BooleanField(blank=True, null=True)
    score = models.FloatField(default=85.0) # Skor Prosedur (0-100)
    is_verified = models.BooleanField(default=False)
    hod_verifier = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='verified_procedures')
    verified_at = models.DateTimeField(blank=True, null=True)

    def __str__(self):
        return f"{self.officer.username} - {self.procedure_name} ({self.procedure_date})"


# B. Modul: Adherence to Policies & Protocols
class PolicyDeclaration(models.Model):
    officer = models.ForeignKey(User, on_delete=models.CASCADE, related_name='policy_declarations')
    submitted_at = models.DateTimeField(auto_now_add=True)
    year = models.IntegerField(default=2026)
    
    # Skor 5 Domain (%)
    score_domain_a = models.FloatField(default=0.0) # Clinical Screening & Assessment
    score_domain_b = models.FloatField(default=0.0) # Risk Factors & Medication History
    score_domain_c = models.FloatField(default=0.0) # Referrals & Follow-up
    score_domain_d = models.FloatField(default=0.0) # Laboratory & Diagnostics
    score_domain_e = models.FloatField(default=0.0) # Treatment Targets & Preventive Care
    
    hod_remarks = models.TextField(blank=True, null=True)
    is_verified = models.BooleanField(default=False)

    def __str__(self):
        return f"Policy Declaration - {self.officer.username} ({self.year})"

class PolicyItemResponse(models.Model):
    declaration = models.ForeignKey(PolicyDeclaration, related_name='responses', on_delete=models.CASCADE)
    question_number = models.IntegerField() # 1 hingga 20
    is_compliant = models.BooleanField(default=False)
    compliance_ratio = models.FloatField(default=0.0) # 0.0 hingga 1.0
    selected_count = models.PositiveSmallIntegerField(blank=True, null=True)
    max_count = models.PositiveSmallIntegerField(blank=True, null=True)

    def __str__(self):
        return f"Q{self.question_number}: {'Compliant' if self.is_compliant else 'Non-Compliant'}"


# C. Modul: Documentation Monitoring (Pautan Terus Prosedur & Penjejak SLA 4 Jam)
class DocumentationLog(models.Model):
    officer = models.ForeignKey(User, on_delete=models.CASCADE, related_name='doc_logs')
    procedure = models.ForeignKey('ProcedureLog', on_delete=models.SET_NULL, null=True, blank=True, related_name='doc_logs')
    patient_id = models.CharField(max_length=100)
    encounter_type = models.CharField(max_length=150, blank=True, null=True)
    encounter_at = models.DateTimeField(blank=True, null=True)
    completed_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    delay_hours = models.FloatField(default=0.0) # Masa diambil (jam)
    reason_for_delay = models.TextField(blank=True, null=True)
    delay_reason_category = models.CharField(max_length=100, blank=True, null=True)
    delay_reason_remarks = models.TextField(blank=True, null=True)
    is_ontime = models.BooleanField(default=True)
    is_completed = models.BooleanField(default=False) # True = Selesai Ditandatangani, False = Dalam Giliran (Pending)

    def __str__(self):
        token = (self.patient_id or '').strip()
        if not token.startswith(('REF2-', 'REF-', 'CASE-')):
            token = '[REDACTED]'
        return f"Doc Log - {self.officer.username} - Patient {token}"


# ==========================================
# 3. KNOWLEDGE & CAPACITY (CPD / CME)
# ==========================================
# Starter taxonomy. Label rasmi KKM boleh dikemas kini tanpa mengubah kod skor
# selagi kod domain dan pemberat kekal konsisten.
KKM_DOMAIN_CHOICES = (
    ('NCD', 'NCD Management'),
    ('CHILD_ADOLESCENT', 'Child and Adolescent Health'),
    ('GERIATRIC_PALLIATIVE', 'Geriatric and Palliative Care'),
    ('MENTAL_HEALTH', 'Mental Health and Psychosocial Care'),
    ('WOMENS_HEALTH', "Women's, Maternal and Reproductive Health"),
    ('COMMUNICABLE_DISEASE', 'Communicable Disease'),
)
KKM_CORE_DOMAINS = tuple(code for code, _label in KKM_DOMAIN_CHOICES)
KKM_CORE_DOMAIN_LABELS = dict(KKM_DOMAIN_CHOICES)
KKM_CORE_DOMAIN_WEIGHTS = {
    'NCD': 1.0,
    'CHILD_ADOLESCENT': 1.5,
    'GERIATRIC_PALLIATIVE': 1.5,
    'MENTAL_HEALTH': 1.5,
    'WOMENS_HEALTH': 1.5,
    'COMMUNICABLE_DISEASE': 1.0,
}
KKM_RARE_DOMAINS = tuple(
    code for code, weight in KKM_CORE_DOMAIN_WEIGHTS.items() if weight > 1.0
)

CPD_DURATION_BASE_POINTS = {
    'HALF DAY': 4,
    'FULL DAY': 8,
    'ONE FULL DAY': 8,
    'ONE AND A HALF DAYS': 12,
    'TWO FULL DAYS': 16,
    'TWO AND A HALF DAYS OR MORE': 20,
}
CPD_ROLE_BONUS = {
    'PRESENTER': 5,
}


def calculate_cpd_claim_points(sub_category, role):
    """Kira mata CPD mengikut Duration + Role. None = duration tidak dikenali."""
    duration_key = (sub_category or '').strip().upper()
    base_points = CPD_DURATION_BASE_POINTS.get(duration_key)
    if base_points is None:
        return None
    role_key = (role or '').strip().upper()
    return base_points + CPD_ROLE_BONUS.get(role_key, 0)


class CPDClaim(models.Model):
    STATUS_CHOICES = (
        ('PENDING', 'Pending Verification'),
        ('APPROVED', 'Approved'),
        ('REJECTED', 'Rejected'),
    )

    officer = models.ForeignKey(User, on_delete=models.CASCADE, related_name='cpd_claims')
    category = models.CharField(max_length=50, default="CME Workshop") # CME, Workshop, Quiz
    
    # myCPD 2.0 KKM Standard
    sub_category = models.CharField(max_length=100, blank=True, null=True) 
    kkm_domain = models.CharField(
        max_length=50,
        choices=KKM_DOMAIN_CHOICES,
        blank=True,
        null=True,
        db_index=True,
        help_text='Domain teras KKM. Null = rekod legacy yang tidak dikira.',
    )
    role = models.CharField(max_length=20, default='ATTENDEE') # ATTENDEE / PRESENTER
    
    topic = models.CharField(max_length=200)
    points = models.IntegerField(default=10, editable=False)
    event_date = models.DateField()
    end_date = models.DateField(blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')
    certificate = models.FileField(upload_to='cpd_certificates/%Y/%m/', blank=True, null=True)
    verified_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='verified_cpd_claims')
    verified_at = models.DateTimeField(blank=True, null=True)
    rejection_reason = models.TextField(blank=True, null=True)
    submitted_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        super().clean()
        if self.kkm_domain and self.kkm_domain not in KKM_CORE_DOMAINS:
            raise ValidationError({
                'kkm_domain': 'Domain KKM tidak sah.',
            })

    def save(self, *args, **kwargs):
        computed_points = calculate_cpd_claim_points(
            self.sub_category, self.role
        )
        if computed_points is not None:
            self.points = computed_points
        super().save(*args, **kwargs)

    @property
    def is_legacy(self):
        return self.kkm_domain not in KKM_CORE_DOMAINS

    @property
    def is_rare_domain(self):
        return self.kkm_domain in KKM_RARE_DOMAINS

    @property
    def kkm_domain_label(self):
        if not self.kkm_domain:
            return 'Legacy — Not Counted'
        return KKM_CORE_DOMAIN_LABELS.get(
            self.kkm_domain, self.kkm_domain.replace('_', ' ').title()
        )

    def __str__(self):
        return f"CPD ({self.points} pts) - {self.officer.username} - {self.topic}"


# ==========================================
# 4. TUNJANG OPERASIONAL (OPERATIONAL OUTPUT)
# ==========================================

# A. Modul: Productivity & Efficiency
class ProductivityLog(models.Model):
    officer = models.ForeignKey(User, on_delete=models.CASCADE, related_name='productivity_logs')
    record_date = models.DateField(default=timezone.localdate)
    patients_cleared = models.IntegerField(default=35)
    ward_cases = models.IntegerField(blank=True, null=True)
    procedures_completed = models.IntegerField(blank=True, null=True)
    avg_consult_minutes = models.FloatField(default=12.0)
    punctuality_rate = models.FloatField(default=95.0) # %
    punctuality_status = models.CharField(max_length=50, blank=True, null=True)
    operational_notes = models.TextField(blank=True, null=True)

    def __str__(self):
        return f"Productivity {self.record_date} - {self.officer.username}"


# B. Modul: Innovation & Problem Solving (Weighted Points-Based System)
class InnovationProject(models.Model):
    officer = models.ForeignKey(User, on_delete=models.CASCADE, related_name='innovation_projects')
    project_title = models.CharField(max_length=200)
    innovation_type = models.CharField(max_length=50, blank=True, null=True) # Research, Clinical Trial, Technology, Publication
    category = models.CharField(max_length=100, default="System Compliance")
    research_role = models.CharField(max_length=100, blank=True, null=True)
    nmrr_id = models.CharField(max_length=50, blank=True, null=True)
    trial_phase = models.CharField(max_length=30, blank=True, null=True)
    recruitment_count = models.PositiveIntegerField(blank=True, null=True)
    trial_status = models.CharField(max_length=20, blank=True, null=True)
    adoption_date = models.DateField(blank=True, null=True)
    proficiency_level = models.CharField(max_length=50, blank=True, null=True)
    journal_name = models.CharField(max_length=200, blank=True, null=True)
    doi = models.CharField(max_length=100, blank=True, null=True)
    publication_year = models.PositiveIntegerField(blank=True, null=True)
    description = models.TextField()

    # Model Pemarkahan Wajaran Baharu (8 Aktiviti & Pengganda Peranan 5, 1, 2, 0)
    activity_type = models.CharField(max_length=100, blank=True, null=True) # 8 Jenis Aktiviti Inovasi
    base_points = models.FloatField(default=0.0) # Mata Asas Aktiviti
    contribution_level = models.CharField(max_length=100, blank=True, null=True) # Lead, Substantial, Supporting, Minimal
    multiplier = models.FloatField(default=0.0) # 5.0, 1.0, 2.0, 0.0
    final_points = models.FloatField(default=0.0) # Base Points x Multiplier

    score = models.FloatField(default=80.0)
    is_verified = models.BooleanField(default=False)
    verified_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='verified_innovation_projects')
    verified_at = models.DateTimeField(blank=True, null=True)
    submitted_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Innovation: {self.project_title} - {self.officer.username}"


# ==========================================
# 5. TUNJANG INTERPERSONAL EXCELLENCE
# ==========================================

# A. Modul: Patient Satisfaction (MyPSQ Analytics)
class MyPSQFeedback(models.Model):
    doctor = models.ForeignKey(User, on_delete=models.CASCADE, related_name='mypsq_feedbacks')
    created_at = models.DateTimeField(auto_now_add=True)
    patient_category = models.CharField(max_length=50, blank=True, null=True) # Pesakit Luar / Dalam
    
    q1_general = models.IntegerField(default=5)      # Kepuasan Am
    q2_technical = models.IntegerField(default=5)    # Kualiti Teknikal
    q3_interpersonal = models.IntegerField(default=5)# Sikap Interpersonal
    q4_communication = models.IntegerField(default=5)# Komunikasi
    q5_financial = models.IntegerField(default=5)    # Aspek Kewangan
    q6_time = models.IntegerField(default=5)         # Masa Bersama Petugas
    q7_accessibility = models.IntegerField(default=5)# Akses & Keselesaan
    
    patient_comments = models.TextField(blank=True, null=True)

    def __str__(self):
        return f"MyPSQ for {self.doctor.username} - {self.created_at.strftime('%Y-%m-%d')}"
        
    @property
    def average_score(self):
        total = (self.q1_general + self.q2_technical + self.q3_interpersonal + 
                 self.q4_communication + self.q5_financial + self.q6_time + self.q7_accessibility)
        return total / 7.0


# B. Modul: Stress Management (Emotional Intelligence)
class EmotionalReflection(models.Model):
    officer = models.ForeignKey(User, on_delete=models.CASCADE, related_name='emotional_reflections')
    record_date = models.DateField(default=timezone.localdate)
    self_awareness_score = models.IntegerField(default=85)
    self_regulation_score = models.IntegerField(blank=True, null=True)
    empathy_score = models.IntegerField(blank=True, null=True)
    deescalation_score = models.IntegerField(blank=True, null=True)
    trigger_event = models.CharField(max_length=200, blank=True, null=True)
    coping_strategy = models.CharField(max_length=200, blank=True, null=True)
    reflection_notes = models.TextField(blank=True, null=True)

    def __str__(self):
        return f"Reflection {self.record_date} - {self.officer.username}"


# C. Modul: Teamwork & Collaboration (Peer Kudos)
class PeerKudos(models.Model):
    sender = models.ForeignKey(User, on_delete=models.CASCADE, related_name='sent_kudos')
    receiver = models.ForeignKey(User, on_delete=models.CASCADE, related_name='received_kudos')
    category = models.CharField(max_length=50, default="General Clinical") # General Clinical, Procedural, Consultation
    points = models.IntegerField(default=5)
    message = models.TextField(blank=True, null=True)
    sent_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Kudos from {self.sender.username} to {self.receiver.username}"


# D. Modul: Training & Mentorship
class MentorshipSession(models.Model):
    ROLE_CHOICES = (
        ('mentor', 'As Mentor'),
        ('mentee', 'As Mentee'),
    )

    mentor = models.ForeignKey(User, on_delete=models.CASCADE, related_name='mentorship_sessions')
    participant_role = models.CharField(max_length=10, choices=ROLE_CHOICES, default='mentor')
    mentee_name = models.CharField(max_length=150)
    topic = models.CharField(max_length=200)
    notes = models.TextField(blank=True, null=True)
    session_date = models.DateField()
    duration_hours = models.FloatField(default=1.0)
    is_verified = models.BooleanField(default=True)
    verified_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='verified_mentorship_sessions')
    verified_at = models.DateTimeField(blank=True, null=True)

    def __str__(self):
        return f"Mentorship by {self.mentor.username} for {self.mentee_name}"

# ==========================================
# 6. KOMUNIKASI DUA HALA (TWO-WAY COMMUNICATION)
# ==========================================
class HODFeedback(models.Model):
    SEVERITY_CHOICES = (
        ('INFO', 'General Info'),
        ('WARNING', 'Warning / Needs Attention'),
        ('URGENT', 'Urgent Action Required'),
        ('KUDOS', 'Praise / Commendation'),
    )
    
    sender_hod = models.ForeignKey(User, on_delete=models.CASCADE, related_name='sent_feedbacks')
    receiver_staff = models.ForeignKey(User, on_delete=models.CASCADE, related_name='received_feedbacks')
    module_reference = models.CharField(max_length=100, default='General Dashboard') # Cth: Documentation, Policies
    severity = models.CharField(max_length=20, choices=SEVERITY_CHOICES, default='WARNING')
    message_text = models.TextField()
    is_acknowledged = models.BooleanField(default=False)
    acknowledged_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"From {self.sender_hod.username} to {self.receiver_staff.username} ({self.severity})"


# ==========================================
# 7. CUSUM SHADOW MONITORING (PROOF OF CONCEPT)
# ==========================================
CUSUM_MODULE_CHOICES = (
    ('documentation', 'Documentation'),
)

CUSUM_STATE_CHOICES = (
    ('INSUFFICIENT_DATA', 'Insufficient Data'),
    ('IN_CONTROL', 'In Control'),
    ('WATCH', 'Watch'),
    ('ALERT', 'Alert'),
)

CUSUM_EPISODE_STATUS_CHOICES = (
    ('OPEN', 'Open'),
)


class CusumSnapshot(models.Model):
    """Keadaan CUSUM semasa bagi seorang officer untuk satu modul.

    Fasa PoC menggunakan satu baris bagi setiap (officer, module). Model ini
    hanya menyimpan isyarat shadow; ia tidak mengubah skor radar.
    """

    officer = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='cusum_snapshots',
    )
    module = models.CharField(
        max_length=50,
        choices=CUSUM_MODULE_CHOICES,
        default='documentation',
        db_index=True,
    )
    state = models.CharField(
        max_length=24,
        choices=CUSUM_STATE_CHOICES,
        default='INSUFFICIENT_DATA',
    )

    cusum_value = models.FloatField(default=0.0)
    alert_count = models.PositiveIntegerField(default=0)
    observation_count = models.PositiveIntegerField(default=0)
    skipped_count = models.PositiveIntegerField(default=0)

    last_sequence = models.PositiveIntegerField(default=0)
    last_event_at = models.DateTimeField(null=True, blank=True)
    last_alert_at = models.DateTimeField(null=True, blank=True)
    last_alert_number = models.PositiveIntegerField(default=0)

    window_start = models.DateTimeField(null=True, blank=True)
    window_end = models.DateTimeField(null=True, blank=True)

    last_source_model = models.CharField(
        max_length=50,
        default='DocumentationLog',
    )
    last_source_id = models.PositiveBigIntegerField(null=True, blank=True)

    p0 = models.FloatField(default=0.20)
    p1 = models.FloatField(default=0.35)
    h = models.FloatField(default=4.5)

    computed_at = models.DateTimeField(auto_now=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=('officer', 'module'),
                name='uniq_cusum_snap_officer_module',
            ),
        ]
        indexes = [
            models.Index(
                fields=('module', 'state'),
                name='idx_cusum_snap_module_state',
            ),
        ]

    def __str__(self):
        return (
            f'{self.officer.username} - {self.module} '
            f'- {self.state} ({self.cusum_value:.2f})'
        )


class CusumEpisode(models.Model):
    """Rekod satu lintasan ambang CUSUM (alert) untuk tujuan audit."""

    officer = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='cusum_episodes',
    )
    module = models.CharField(
        max_length=50,
        choices=CUSUM_MODULE_CHOICES,
        default='documentation',
        db_index=True,
    )

    alert_number = models.PositiveIntegerField()
    trigger_sequence = models.PositiveIntegerField()
    triggered_at = models.DateTimeField()

    cusum_value = models.FloatField()
    peak_cusum = models.FloatField(default=0.0)
    observation_count = models.PositiveIntegerField(default=0)

    status = models.CharField(
        max_length=20,
        choices=CUSUM_EPISODE_STATUS_CHOICES,
        default='OPEN',
    )

    source_model = models.CharField(
        max_length=50,
        default='DocumentationLog',
    )
    source_id = models.PositiveBigIntegerField(null=True, blank=True)

    p0 = models.FloatField(default=0.20)
    p1 = models.FloatField(default=0.35)
    h = models.FloatField(default=4.5)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=('officer', 'module', 'source_model', 'source_id'),
                name='uniq_cusum_episode_source',
            ),
        ]
        indexes = [
            models.Index(
                fields=('officer', 'module', 'status'),
                name='idx_cusum_episode_status',
            ),
        ]

    def __str__(self):
        return (
            f'{self.officer.username} - {self.module} '
            f'- Alert #{self.alert_number}'
        )


# ==========================================
# 8. FMS CLINICAL INTEGRITY (JUSTIFICATION & EXCLUSION)
# ==========================================
CLINICAL_JUSTIFICATION_REVIEW_CHOICES = (
    ('PENDING', 'Pending Review'),
    ('ACCEPTED', 'Accepted'),
    ('NEEDS_MORE_INFO', 'Needs More Information'),
    ('REJECTED', 'Rejected'),
)

CLINICAL_EXCLUSION_REASON_CHOICES = (
    ('T1DM', 'Type 1 Diabetes Mellitus'),
    ('GDM', 'Gestational Diabetes Mellitus'),
    ('SEVERE_MENTAL', 'Severe Mental Illness'),
    ('PALLIATIVE', 'Palliative Care'),
)


class ClinicalJustification(models.Model):
    """Structured clinical justification linked to one assessment cycle.

    Cycle identity is the pair (baseline_visit, cycle_no) because the
    monitoring engine derives cycles deterministically from the baseline
    procedure record and its ordinal restart number.
    """

    officer = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='clinical_justifications',
    )
    patient_ref = models.CharField(max_length=64, db_index=True)
    baseline_visit = models.ForeignKey(
        ProcedureLog,
        on_delete=models.PROTECT,
        related_name='clinical_justifications',
    )
    cycle_no = models.PositiveSmallIntegerField()
    reason_factors = models.TextField()
    intervention_taken = models.TextField()
    follow_up_plan = models.TextField()
    review_status = models.CharField(
        max_length=20,
        choices=CLINICAL_JUSTIFICATION_REVIEW_CHOICES,
        default='PENDING',
        db_index=True,
    )
    reviewed_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_clinical_justifications',
    )
    reviewed_at = models.DateTimeField(blank=True, null=True)
    review_comment = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=('baseline_visit', 'cycle_no'),
                name='uniq_clinical_justification_cycle',
            ),
        ]

    def __str__(self):
        return (
            f'Clinical justification {self.pk or "new"} - '
            f'{self.officer.username} - cycle {self.cycle_no}'
        )

    def clean(self):
        super().clean()
        if self.cycle_no is not None and self.cycle_no < 1:
            raise ValidationError({
                'cycle_no': 'Nombor kitaran mesti 1 atau lebih.',
            })
        if self.baseline_visit_id:
            baseline = self.baseline_visit
            if self.officer_id and baseline.officer_id != self.officer_id:
                raise ValidationError({
                    'baseline_visit': 'Lawatan asas bukan milik pegawai ini.',
                })
            if baseline.clinical_domain == 'CTS':
                raise ValidationError({
                    'baseline_visit': 'Justifikasi klinikal hanya untuk FMS.',
                })
            if (baseline.patient_ref and self.patient_ref
                    and baseline.patient_ref != self.patient_ref):
                raise ValidationError({
                    'patient_ref': 'Rujukan pesakit tidak sepadan dengan lawatan asas.',
                })
        if self.reviewed_by_id and self.reviewed_by_id == self.officer_id:
            raise ValidationError({
                'reviewed_by': 'Pelulus tidak boleh sama dengan pegawai justifikasi.',
            })
        if self.review_status != 'PENDING':
            if not self.reviewed_by_id:
                raise ValidationError({
                    'reviewed_by': 'Penyemak HOD wajib bagi keputusan semakan.',
                })
            if not self.reviewed_at:
                raise ValidationError({
                    'reviewed_at': 'Masa semakan wajib bagi keputusan semakan.',
                })
        elif self.reviewed_by_id or self.reviewed_at:
            raise ValidationError(
                'Justifikasi belum disemak tidak boleh mengandungi maklumat semakan.'
            )

    def save(self, *args, **kwargs):
        self.clean()
        return super().save(*args, **kwargs)


class ClinicalExclusion(models.Model):
    """Prospective KPI exclusion with an effective date and audit trail.

    Exclusions never terminate patient monitoring and never alter valid
    outcomes or CUSUM observations completed before ``effective_from``.
    """

    officer = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='clinical_exclusions',
    )
    patient_ref = models.CharField(max_length=64, db_index=True)
    reason = models.CharField(
        max_length=30,
        choices=CLINICAL_EXCLUSION_REASON_CHOICES,
    )
    effective_from = models.DateField()
    recorded_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='recorded_clinical_exclusions',
    )
    verified_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='verified_clinical_exclusions',
    )
    verified_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return (
            f'Clinical exclusion {self.pk or "new"} - '
            f'{self.officer.username} - {self.reason}'
        )

    def clean(self):
        super().clean()
        valid_reasons = {code for code, _label in CLINICAL_EXCLUSION_REASON_CHOICES}
        if self.reason not in valid_reasons:
            raise ValidationError({'reason': 'Sebab pengecualian tidak sah.'})
        if not self.effective_from:
            raise ValidationError({'effective_from': 'Tarikh efektif wajib diisi.'})
        if not (self.patient_ref or '').strip():
            raise ValidationError({'patient_ref': 'Rujukan pesakit wajib diisi.'})
        if bool(self.verified_by_id) != bool(self.verified_at):
            raise ValidationError(
                'Pengesahan pengecualian memerlukan penyemak dan masa.'
            )

    def save(self, *args, **kwargs):
        self.clean()
        return super().save(*args, **kwargs)