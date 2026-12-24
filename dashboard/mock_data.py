import random
import pandas as pd

# ==========================================
# 1. FUNGSI JANA DOKTOR (Dinamik & Disatukan)
# ==========================================
def generate_doctors_list(clinic_name):
    # Seed memastikan nama doktor kekal sama untuk klinik tersebut
    random.seed(hash(clinic_name)) 
    doctors = []
    first_names = ["Ahmad", "Siti", "Nur", "Mohammad", "Farhana", "Wei", "Jian", "Mei", "Muthu", "Priya", "Ramesh", "David", "Sarah", "John", "Aisyah", "Kamal", "Raju", "Lim", "Chong", "Fatimah"]
    last_names = ["Ali", "Abu", "Bakar", "Wong", "Tan", "Lee", "Samy", "Nair", "Smith", "Abdullah", "Ismail", "Goh", "Yeoh", "Kumar", "Mansor"]
    
    # 3 hingga 12 doktor setiap klinik
    for _ in range(random.randint(3, 12)):
        score = random.randint(60, 99)
        if score >= 85:
            status = '<span style="background: #dcfce7; color: #15803d; border: 1px solid #bbf7d0; padding: 3px 8px; border-radius: 12px; font-weight: 800; font-size: 10px;">Outstanding</span>'
        elif score >= 75:
            status = '<span style="background: #f3edff; color: #6d3ec4; border: 1px solid #e7dff2; padding: 3px 8px; border-radius: 12px; font-weight: 800; font-size: 10px;">Good</span>'
        elif score >= 65:
            status = '<span style="background: #fef3c7; color: #b45309; border: 1px solid #fde68a; padding: 3px 8px; border-radius: 12px; font-weight: 800; font-size: 10px;">Competent</span>'
        else:
            status = '<span style="background: #e7dff2; color: #9f1239; border: 1px solid #fecdd3; padding: 3px 8px; border-radius: 12px; font-weight: 800; font-size: 10px;">Needs Attention</span>'
        
        full_name = f"Dr. {random.choice(first_names)} {random.choice(last_names)}"
        doctors.append({
            "Officer Name": f"{full_name} ({random.randint(100,999)})",
            "Department": "Outpatient",
            "Grade": random.choice(["UD41", "UD43", "UD47", "UD51", "UD53", "UD54"]),
            "Current Score": score,
            "Status": status
        })
    return doctors

# ==========================================
# 2. DIREKTORI FASILITI MENGIKUT PROFIL
# ==========================================
# Facility metadata only. Scores and staff continue to come from the ORM.
DEMO_SITES = (
    ("Demo State A", "Demo Clinic A", 4.1, 101.1),
    ("Demo State B", "Demo Clinic B", 5.1, 102.1),
)


def directory_source():
    from django.conf import settings
    from django.core.exceptions import ImproperlyConfigured

    profile = settings.SETTINGS_MODULE
    expected = {
        "config.settings_mock": "synthetic",
        "config.settings_test": "test",
    }.get(profile, "unavailable")
    source = getattr(settings, "CLINIC_DIRECTORY_SOURCE", "unavailable")
    if source != expected:
        raise ImproperlyConfigured("Clinic source not authorised for this profile.")
    return source


def clinic_directory():
    """Build fresh filter values only on demand. No legacy file provider."""
    from django.conf import settings

    source = directory_source()
    centers = {"All States": {"lat": 4.2105, "lon": 101.9758, "zoom": 6}}
    sites = ()
    if source == "synthetic":
        sites = DEMO_SITES
    elif source == "test":
        sites = getattr(settings, "TEST_CLINIC_SITES", ())
    clinics = []
    for state, name, lat, lon in sites:
        clinics.append(dict(state=state, name=name, lat=lat, lon=lon, doctors=[]))
        centers[state] = dict(lat=lat, lon=lon, zoom=9)
    return clinics, centers


def generate_mock_doctors(clinic_name):
    # Cari klinik tersebut dan pulangkan data doktor yang telah disatukan tadi
    for k in clinic_directory()[0]:
        if k['name'] == clinic_name:
            return pd.DataFrame(k['doctors'])
    return pd.DataFrame([]) # Pulangkan kosong jika tak jumpa

# ==========================================
# 4. DATA MARKAH PROSEDUR (Untuk Graf CUSUM)
# ==========================================
MOCK_CUSUM_DATA = {
    "default": [75, 74, 76, 77, 78, 79, 80, 81, 80, 82, 83, 84, 85, 86, 88, 87, 89, 90, 91, 92]
}