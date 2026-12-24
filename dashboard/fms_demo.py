"""Fictional development inputs only. No patient files, randomness or ORM."""
from datetime import date, timedelta

from .mock_data import DEMO_SITES
from .privacy import hash_patient_ref


REFERENCE_DATE = date(2026, 12, 16)
# username, role, department, site, scope
DISPLAY_NAMES = {
    'dr_mail': ('Ismail', 'Hakimi'),
    'dr_azlan': ('Azlan', 'Fikri'),
    'hpu_admin': ('Nadia', 'Hana'),
    'demo_fms_a': ('Alya', 'Farhana'),
    'demo_fms_b': ('Daniel', 'Lim'),
    'demo_fms_empty': ('Amir', 'Rizwan'),
    'demo_fms_ineligible': ('Nisha', 'Devi'),
    'demo_hod_a': ('Hafiz', 'Arif'),
    'demo_hod_b': ('Maya', 'Amani'),
    'demo_cts': ('Arun', 'Kumar'),
}

ACCOUNTS = (
    ("demo_fms_a", "STAFF", "FMS", 0, "FACILITY"),
    ("demo_fms_b", "STAFF", "FMS", 1, "FACILITY"),
    ("demo_fms_empty", "STAFF", "FMS", 0, "FACILITY"),
    ("demo_fms_ineligible", "STAFF", "FMS", 1, "FACILITY"),
    ("demo_hod_a", "HOD", "FMS", 0, "FACILITY"),
    ("demo_hod_b", "HOD", "FMS", 1, "STATE"),
    ("demo_cts", "STAFF", "CTS", 0, "FACILITY"),
)


def observations(anchor):
    """Yield officer and ProcedureLog fields, ordered by patient then visit."""
    # age of baseline in days, initial HbA1c, (day after baseline, reading)
    # Nine consecutive failures then a success exercise alert and reset.
    # Baselines use >= 12.0% to stay KPI eligible under the configurable
    # MyPrestasi threshold (default 12.0%).
    cases = {
        "demo_fms_a": [
            (360, 12, [(90, 11.5)]),
            (350, 12, [(90, 12)]),
            (340, 12, [(90, 13)]),
            (330, 12, []),
            (320, 12, [(184, 7)]),
            (310, 12, [(0, 8)]),
            (300, 12, [(183, 11.1)]),
            (290, 12, [(1, 12)]),
            (280, 12, [(50, 11.2)]),
            (270, 12, [(183, 11)]),
            (190, 12, [(10, 11.9), (180, 9)]),
            (183, 12, []),
            (12, 10, [(10, 7)]),  # below threshold, not KPI eligible
        ],
        "demo_fms_b": [
            (120, 12, [(119, 7)]),
            (80, 12.6, [(80, 12)]),
            (5, 12.5, []),
        ],
        "demo_fms_empty": [],
        "demo_fms_ineligible": [(10, 7, []), (6, None, [])],
    }
    for username, role, department, site, _ in ACCOUNTS:
        if role != "STAFF":
            continue
        facility = DEMO_SITES[site][1]
        if department == "CTS":
            yield username, dict(
                patient_ref=hash_patient_ref("DEMOONLYCTS01"),
                clinical_domain="CTS", facility=facility,
                procedure_date=anchor, procedure_name="LIMA-LAD Procedure",
                primary_diagnosis="Coronary Artery Disease (CAD)",
                nyha_class="II", lvef_percent=55, score=80,
            )
            continue
        for number, (age, initial, visits) in enumerate(cases[username], 1):
            token = hash_patient_ref(f"DEMOONLY{username}CASE{number}")
            for offset, reading in [(0, initial), *visits]:
                yield username, dict(
                    patient_ref=token, clinical_domain="FMS", facility=facility,
                    procedure_date=anchor - timedelta(days=age - offset),
                    procedure_name="Type 2 Diabetes Mellitus (T2DM)",
                    primary_diagnosis="Type 2 Diabetes Mellitus (T2DM)",
                    systolic_bp=125, diastolic_bp=80, hba1c_percent=reading,
                )
