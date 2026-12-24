# Konteks Projek MyPrestasi v3

Dokumen ini merumuskan dapatan repositori dan pengesahan persekitaran sehingga Fasa 2C. Gunakan laluan rujukan untuk menyemak fakta yang berkaitan dengan tugasan.

## Tujuan dan aliran aplikasi

MyPrestasi v3 ialah aplikasi web pengurusan prestasi dan kompetensi staf kesihatan. Aplikasi Django ini mempunyai satu app domain utama, `dashboard`. Permintaan masuk melalui `config/urls.py` ke `dashboard/views.py`. Views menggunakan Django ORM, memanggil servis pengiraan apabila diperlukan dan merender templat Django. Titik masuk CLI ialah `manage.py`, dan titik masuk WSGI ialah `config/wsgi.py`.

| Portal atau aliran | Fungsi dan kawalan yang diperhatikan |
| --- | --- |
| Staf | Modul klinikal, operasi dan interpersonal, termasuk log kerja, CPD, prestasi, refleksi, bimbingan dan maklum balas. View portal menyemak peranan `STAFF` pada `UserProfile`. |
| HOD | [hod_required](dashboard/hod_access.py#L134) menyemak login dan membina request.hod sebelum GET/POST. authorized_staff mengehadkan staf aktif dalam jabatan sama. FACILITY memerlukan negeri + fasiliti, STATE memerlukan negeri, NATIONAL mesti eksplisit. Gunakan HODAccess.picker dan selected untuk paparan, recipient() dan record() untuk tindakan. [Kontrak dan had](docs/modules/01-clinical-service-delivery.md#akses-hod-4d3a). |
| HPU | Pengurusan pengguna, peranan dan penempatan fasiliti. View menyemak peranan melalui sesi. |
| MyPSQ | Borang awam untuk maklum balas pesakit kepada pengguna aktif yang dipilih. Maklum balas disimpan melalui ORM. |

Django Auth mengurus log masuk dan sesi. `UserProfile` menyimpan peranan serta penempatan organisasi. Rekod klinikal dan maklum balas menyokong analitik termasuk HbA1c, CUSUM dan MyPSQ. Servis mengira skor PRI dan skor modul. Analitik tertentu menggabungkan rekod ORM dan data mock. Jejaki sumber data bagi setiap metrik sebelum mengubah paparan atau pemarkahan.

## Peta repositori

| Laluan | Fungsi |
| --- | --- |
| `manage.py`, `config/settings.py`, `config/urls.py`, `config/wsgi.py` | CLI, tetapan, penghalaan dan WSGI. |
| `dashboard/views.py`, `dashboard/models.py`, `dashboard/migrations/` | Portal dan borang, model ORM serta sejarah skema dan data. |
| `dashboard/services.py`, `dashboard/cusum.py`, `dashboard/privacy.py` | Logik pemarkahan, enjin CUSUM dan pseudonimisasi rujukan pesakit. |
| `dashboard/mock_data.py`, `dashboard/management/commands/` | Data mock, seeder dan pengiraan semula CUSUM. |
| `templates/dashboard/`, `static/css/style.css` | Templat portal, komponen, modul dan gaya. |
| `dashboard/tests.py`, `requirements.txt`, `README.md` | Suite ujian, manifest dependencies dan panduan dev asal. |

## Stack dan runtime setempat

Fasa 2B menggunakan Python 3.13.15 dalam `venv/` pada Windows x64. Jalankan arahan Python projek melalui `venv/Scripts/python.exe`. Venv tidak mewarisi system-site packages dan user-site dinyahaktifkan. Semakan melaporkan pip 26.2.1 dan pustaka SQLite 3.50.4.

| Pakej | Manifest asal | Metadata user-site Python 3.14 semasa Fasa 1 | Dipasang dalam venv Fasa 2B |
| --- | --- | --- | --- |
| Django | `4.2.0` | `5.0.3` | `5.2.20` |
| Django REST Framework | `3.14.0` | `3.15.1` | `3.18.3` |
| python-decouple | `3.8` | `3.8` | `3.8` |
| PyMySQL | Tanpa pin | `1.1.2` | `1.1.2` |
| pandas | Tanpa pin | `2.3.3` | `2.3.3` |
| NumPy | Tanpa pin | `2.4.4` | `2.4.4` |
| Plotly | Tanpa pin | `6.5.2` | `6.5.2` |
| Folium | Tanpa pin | `0.20.0` | `0.20.0` |

[requirements.txt](requirements.txt) menyenaraikan pin dependencies langsung. [requirements-lock.txt](requirements-lock.txt) merekod versi langsung dan transitif yang teresolusi dalam venv Windows. `pip check` lulus dan import pakej langsung disahkan tanpa memulakan aplikasi. Keserasian aplikasi masih belum diuji. DRF dikonfigurasi, tetapi semakan `config/urls.py` tidak menemukan laluan API DRF berdaftar.

Frontend menggunakan HTML, CSS dan JavaScript dalam templat Django. Portal Staf dan HOD menggunakan Inter, Plotly.js 2.27.0 dan tema cerah serta gelap. Portal HPU menggunakan Tailwind melalui CDN. Tiada manifest Node atau langkah build frontend ditemui. Rujuk `templates/dashboard/staff_dashboard.html`, `hod_dashboard.html` dan `hpu_dashboard.html` untuk konvensyen setiap portal.

## Konfigurasi, data dan aset

- `manage.py` dan `config/wsgi.py` masih memilih `config.settings` jika `DJANGO_SETTINGS_MODULE` belum ditetapkan. `config/settings_base.py` menyimpan tetapan umum tanpa carian environment atau rahsia. `config/settings.py` kekal sebagai profil biasa dan masih menggunakan python-decouple serta tetapan SQLite pada `db.sqlite3`, media pada `media/` dan hasil kutipan pada `staticfiles/`. Tetapan hos sebenar belum disahkan.
- `.env.example` menerangkan lima pemboleh ubah pembangunan yang dibaca oleh profil biasa. Nilai sensitif menggunakan placeholder. Pepper diwajibkan apabila `DEBUG=False`. PyMySQL masih dimuatkan oleh `config/__init__.py` sebagai alias pemacu, manakala backend aplikasi biasa ialah SQLite.
- Pilih profil ujian melalui `--settings=config.settings_test`. Profil itu hanya mengambil tetapan umum daripada `settings_base.py`, menggunakan kunci sintetik, satu alias SQLite dalam memori, storan fail setempat dalam direktori sementara setiap proses, serta e-mel dan cache locmem. Sumber `static/` masih boleh dibaca dan hasil kutipan disasarkan ke direktori sementara. Sesi menggunakan database ujian. Django menggunakan logging lalai tanpa fail log.

## Profil tempatan Fasa 4C

Akses pembangunan harian menggunakan `config.settings_mock` dan `.local-dev/db.mock.sqlite3`. Nama mock yang disahkan ialah `hpu_admin` (Admin), `dr_azlan` (HOD fasiliti) dan `dr_mail` (Staf FMS). Kata laluan lalai `123` hanya untuk akaun sintetik dalam storan loopback ini. `config.settings_test` terus menggunakan SQLite memori. Provenans fail `db.sqlite3` pada profil biasa belum disahkan. Status fail tempatan tidak mengesahkan asal usul atau kandungannya.

Preview pembangunan sintetik selepas preflight menggunakan satu URL http://127.0.0.1:8000/ dengan auto-reload Django dan CSP config.settings_mock.

```powershell
.\venv\Scripts\python.exe -E -s -B manage.py runserver 127.0.0.1:8000 --settings=config.settings_mock
```

`extend_fms_demo` menambah data bagi 10 modul kepada fixture tempatan sedia ada dan memerlukan kata laluan mock melalui prompt interaktif. Marker dataset mengelakkan pengisian semula. Ulangan mengekalkan kata laluan akaun yang sudah dimiliki dataset.

Provider normal menyediakan keadaan direktori tidak tersedia. Penempatan sah masih menentukan roster HOD. Pilihan penapis HOD dan penempatan HPU mungkin kosong sehingga direktori fasiliti diluluskan. Profil mock menggunakan preview_asset_policy untuk sumber aset yang diperlukan oleh templat. Inter, Plotly.js 2.27.0, Jata Negara, Tailwind HPU dan jsQR memerlukan capaian internet.

Pembangunan FMS menggunakan venv Windows sedia ada tanpa prasyarat Docker/VM. Profil biasa dan production di luar skop. Jangan jalankan arahan tanpa profil eksplisit. [Baseline 4D.2](docs/modules/01-clinical-service-delivery.md#baseline-4d2) menggunakan proses terkawal. Storan mock tempatan telah dimulakan. Jangan cipta semula marker atau ulang inisialisasi. Semak pemilikan, pautan dan tetapan efektif sebelum penggunaan semula. Untuk DB sedia ada yang disahkan, semak kesamaan laluan kanonik dan kewujudan fail biasa menggantikan syarat DB belum wujud dalam prosedur pertama.

1. Gunakan akar projek tempatan yang dipercayai, venv asal dan direktori peribadi tanpa pautan. Selepas 4D.1 salinan khas tanpa JSON tidak lagi diperlukan bagi provider ini. Jangan buka dataset asal atau salin database/media.
2. Import tests dan config.urls melalui views kini hanya mengimport fungsi direktori. `dashboard/mock_data.py:46` menyemak pasangan profil dan CLINIC_DIRECTORY_SOURCE apabila diperlukan. Mock menggunakan synthetic, test menggunakan test dengan TEST_CLINIC_SITES kosong atau tuple (negeri, klinik, lat, lon) terkawal. Profil biasa mendapat unavailable dengan penapis kosong. Tiada pembaca JSON dalam provider. Seeder legacy berasingan disekat pada mock/test dan tidak diluluskan.
3. Gunakan proses dengan environment minimum tanpa rahsia, tanpa tetapan Django diwarisi, TEMP/TMP dipercayai di luar repo dan tanpa perkhidmatan luar. `-E -s -B` tidak membersihkan semua pemboleh ubah hos. Semak import dan kes ujian terpilih sebelum setiap batch. Halang akses luar termasuk aset CDN semasa preview. Pengasingan profil Django tidak menjamin sekatan OS, fail hos, proses anak atau rangkaian.

### Pembangunan mock

`config.settings_mock` mewarisi settings_base sahaja. SQLite persisten, media dan static terkumpul di bawah `.local-dev/` dalam workspace. Kunci dan pepper sintetik awam, e-mel dan cache locmem. Gunakan hanya data rekaan. Pemeriksaan pautan, junction dan hard link berlaku semasa import. Pastikan direktori kekal milik pengguna dan bebas pautan sepanjang sesi. Semak lokasi sebelum mencipta direktori kosong. ALLOWED_HOSTS menyemak Host, ikat pelayan secara eksplisit ke loopback.

Urutan calon 4D.1 untuk inisialisasi pertama sahaja. Hentikan jika lokasi, sumber, kelayakan, sambungan luar atau output menyimpang. Jangan cipta marker dalam direktori sedia ada. Selepas setiap langkah, teruskan hanya dengan kelulusan untuk langkah seterusnya.

```powershell
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path 'C:\Users\User\Desktop\Myprestasiv3').Path
if ((Get-Location).Path -ne $root) { throw 'Unexpected workspace' }
$py = (Resolve-Path .\venv\Scripts\python.exe).Path
if (Test-Path -LiteralPath .local-dev) { throw 'Review existing workspace first' }
New-Item -ItemType Directory -Path .local-dev
New-Item -ItemType File -Path .local-dev\.fms-demo-v1
@'
import os, sys
from pathlib import Path
blocked = []
def audit(event, args):
    if event == "open" and Path(str(args[0])).name.lower() in {".env", "full_mock_klinik.json", "db.sqlite3"}:
        blocked.append(True)
        raise RuntimeError("Unexpected source")
sys.addaudithook(audit)
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings_mock"
from django.conf import settings as s
from dashboard.mock_data import clinic_directory
root = Path.cwd().resolve()
base = root / ".local-dev"
assert s.SETTINGS_MODULE == "config.settings_mock" and s.BASE_DIR == root
assert Path(sys.prefix).resolve() == root / "venv"
assert set(s.DATABASES) == {"default"} and not s.DATABASE_ROUTERS
db = s.DATABASES["default"]
assert db["ENGINE"] == "django.db.backends.sqlite3" and not db.get("OPTIONS")
assert db["NAME"].resolve() == base / "db.mock.sqlite3" and not db["NAME"].exists()
assert s.MEDIA_ROOT == base / "media" and s.STATIC_ROOT == base / "staticfiles"
assert s.EMAIL_BACKEND == "django.core.mail.backends.locmem.EmailBackend"
assert s.CACHES == {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
assert s.SECRET_KEY.startswith("synthetic-") and s.PATIENT_HASH_PEPPER.startswith("synthetic-")
assert s.ALLOWED_HOSTS == ["localhost", "127.0.0.1", "[::1]"]
assert len(clinic_directory()[0]) == 2 and not blocked
print("Mock configuration OK")
'@ | & $py -E -s -B -
if ($LASTEXITCODE) { throw 'Mock preflight failed' }
& $py -E -s -B manage.py check --settings=config.settings_mock
if ($LASTEXITCODE) { throw 'Check failed' }
& $py -E -s -B manage.py migrate --noinput --settings=config.settings_mock
if ($LASTEXITCODE) { throw 'Migration failed' }
& $py -E -s -B manage.py seed_fms_demo --dry-run --as-of 2026-12-16 --settings=config.settings_mock
if ($LASTEXITCODE) { throw 'Plan failed' }
& $py -E -s -B manage.py seed_fms_demo --as-of 2026-12-16 --settings=config.settings_mock
if ($LASTEXITCODE) { throw 'Seed failed' }
& $py -E -s -B manage.py seed_fms_demo --as-of 2026-12-16 --settings=config.settings_mock
if ($LASTEXITCODE) { throw 'Verification failed' }
```

Semak ringkasan kedua menunjukkan `verified`. Tetapkan kata laluan interaktif hanya untuk akaun demo yang diperlukan. Jangan masukkan rahsia dalam arahan. Arahan calon selepas semakan dan kelulusan:

```powershell
& $py -E -s -B manage.py changepassword demo_fms_a --settings=config.settings_mock
if ($LASTEXITCODE) { throw 'Password setup failed' }
& $py -E -s -B manage.py runserver 127.0.0.1:8000 --settings=config.settings_mock
```

### Preflight ujian tempatan

Selepas kelulusan, semak tetapan efektif tanpa startup aplikasi dalam workspace dipercayai. Jangan teruskan jika proses gagal, direktori sementara tersasar atau sumber belum disahkan boleh dimuat. Pastikan direktori sementara dibersihkan selepas proses dan semak Git selepas setiap batch. Gunakan hanya [batch terpilih](docs/modules/01-clinical-service-delivery.md#ujian-bersasar).

```powershell
@'
import os, tempfile
from pathlib import Path
root = Path.cwd().resolve()
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings_test"
from django.conf import settings as s
assert s.SETTINGS_MODULE == "config.settings_test" and s.BASE_DIR == root
assert s.CLINIC_DIRECTORY_SOURCE == "test"
assert not s.DEBUG and s.ALLOWED_HOSTS == ["testserver"]
assert set(s.DATABASES) == {"default"}
db = s.DATABASES["default"]
assert db["ENGINE"] == "django.db.backends.sqlite3"
assert db["NAME"] == db["TEST"]["NAME"] == ":memory:"
tmp = Path(tempfile.gettempdir()).resolve()
assert not tmp.is_relative_to(root)
base = s.MEDIA_ROOT.parent.resolve(strict=True)
assert base.parent == tmp and base.name.startswith("myprestasi-test-")
assert s.MEDIA_ROOT == base / "media" and s.STATIC_ROOT == base / "staticfiles"
assert s.STORAGES["default"]["BACKEND"] == "django.core.files.storage.FileSystemStorage"
assert s.EMAIL_BACKEND == "django.core.mail.backends.locmem.EmailBackend"
assert s.CACHES == {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
assert s.SESSION_ENGINE == "django.contrib.sessions.backends.db" and not s.LOGGING
assert s.SECRET_KEY and s.PATIENT_HASH_PEPPER
print("Test settings OK", base.name)
'@ | & $py -E -s -B -
if ($LASTEXITCODE -ne 0) { throw 'Preflight failed' }
```

## Ujian, risiko dan hutang teknikal

- `dashboard/tests.py` menggunakan Django `TestCase` dan klien ujian. Liputan termasuk privasi pesakit, CPD, pemarkahan, seeder, CUSUM dan agregasi HOD. Ujian CPD juga menetapkan `MEDIA_ROOT` sementara pada aras kelas. Fasa 2C mengesahkan sintaks, kesetaraan arahan tetapan biasa secara statik, tetapan efektif profil ujian dalam proses Python tersanitasi serta pembersihan direktori selepas proses tamat. Aplikasi Django tidak dimulakan. Fasa 2D mengesahkan semula tetapan efektif, tetapi baseline tertangguh kerana pengasingan fail host dan rangkaian proses belum disahkan. Lihat [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md).
- `dashboard/privacy.py` menggunakan HMAC untuk rujukan pesakit dan menyokong carian hash lama. Sijil CPD ialah fail muat naik. `seed_staff_data.py` memadam rekod pengguna sasaran dan `recompute_cusum.py` menulis semula hasil. Lindungi fail media dan jauhkan arahan ini daripada data sebenar.
- `config/settings.py` mempunyai `DEBUG=True` dan kunci pembangunan sebagai lalai, serta rujukan hos deployment. Semak sempadan akses dan matriks peranan HOD sebelum perubahan portal. HPU mengekalkan kontrak sesi admin_hpu berasingan.
- `dashboard/services.py` mentakrif dua fungsi EWMA produktiviti sebanyak dua kali, menyebabkan definisi terakhir mengambil alih. View HOD mendapatkan metadata fasiliti melalui clinic_directory(). Jejaki pemanggil dan sumber data sebelum membuat pembetulan.

### Arahan calon baseline Fasa 2D (sejarah, bukan aliran tempatan 4C)

Sahkan semula interpreter, modul settings, database dalam memori dan laluan sementara dahulu. Gunakan proses dengan environment tersanitasi serta TEMP dan TMP yang dipercayai di luar repo. Jalankan dalam sandbox dengan akses rangkaian keluar disekat. Semak kod keluar dan laporkan kegagalan mengikut konfigurasi/dependencies, skema, atau tingkah laku aplikasi. Selepas proses tamat, semak pembersihan direktori sementara dan status Git. Arahan di bawah masih belum dijalankan kerana preflight keselamatan belum lulus.

```powershell
.\venv\Scripts\python.exe -E -s -B manage.py check --settings=config.settings_test
.\venv\Scripts\python.exe -E -s -B manage.py makemigrations --check --dry-run --noinput --settings=config.settings_test
.\venv\Scripts\python.exe -E -s -B manage.py test dashboard --noinput --settings=config.settings_test
```

## Git, deployment dan sasaran pembangunan

- Pada permulaan Fasa 2A, working tree bersih pada `main`, menjejaki `origin/main` setempat di GitHub, dengan `HEAD` pada `0320830`. Tiada workflow CI/CD ditemui dalam checkout. WSGI dan rujukan PythonAnywhere wujud. Hos aktif, pencetus deploy dan prosedur release belum disahkan.
- **Masih perlu disahkan:** modul settings production oleh pemilik, sekatan rangkaian keluar semasa baseline, dan keputusan Django system check, semakan migrasi serta suite.
