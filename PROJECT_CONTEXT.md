# Konteks Projek MyPrestasi v3

Dokumen ini merumuskan dapatan repositori dan pengesahan persekitaran sehingga Fasa 2C. Gunakan laluan rujukan untuk menyemak fakta yang berkaitan dengan tugasan.

## Tujuan dan aliran aplikasi

MyPrestasi v3 ialah aplikasi web pengurusan prestasi dan kompetensi staf kesihatan. Aplikasi Django ini mempunyai satu app domain utama, `dashboard`. Permintaan masuk melalui `config/urls.py` ke `dashboard/views.py`. Views menggunakan Django ORM, memanggil servis pengiraan apabila diperlukan dan merender templat Django. Titik masuk CLI ialah `manage.py`, dan titik masuk WSGI ialah `config/wsgi.py`.

| Portal atau aliran | Fungsi dan kawalan yang diperhatikan |
| --- | --- |
| Staf | Modul klinikal, operasi dan interpersonal, termasuk log kerja, CPD, prestasi, refleksi, bimbingan dan maklum balas. View portal menyemak peranan `STAFF` pada `UserProfile`. |
| HOD | Agregasi prestasi, senarai staf, maklum balas dan analitik. View memerlukan log masuk dan menggunakan skop fasiliti, negeri atau kebangsaan. Liputan semakan peranan dan skop merentas laluan masih perlu diuji. |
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

## Ujian, risiko dan hutang teknikal

- `dashboard/tests.py` menggunakan Django `TestCase` dan klien ujian. Liputan termasuk privasi pesakit, CPD, pemarkahan, seeder, CUSUM dan agregasi HOD. Ujian CPD juga menetapkan `MEDIA_ROOT` sementara pada aras kelas. Fasa 2C mengesahkan sintaks, kesetaraan arahan tetapan biasa secara statik, tetapan efektif profil ujian dalam proses Python tersanitasi serta pembersihan direktori selepas proses tamat. Aplikasi Django tidak dimulakan. Fasa 2D mengesahkan semula tetapan efektif, tetapi baseline tertangguh kerana pengasingan fail host dan rangkaian proses belum disahkan. Lihat [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md).
- `dashboard/privacy.py` menggunakan HMAC untuk rujukan pesakit dan menyokong carian hash lama. Sijil CPD ialah fail muat naik. `seed_staff_data.py` memadam rekod pengguna sasaran dan `recompute_cusum.py` menulis semula hasil. Lindungi fail media dan jauhkan arahan ini daripada data sebenar.
- `config/settings.py` mempunyai `DEBUG=True` dan kunci pembangunan sebagai lalai, serta rujukan hos deployment. Semak sempadan akses dan matriks peranan HOD sebelum perubahan portal. Audit kod menemukan semakan log masuk pada view HOD, tetapi tidak menemukan semakan peranan HOD dalam view tersebut.
- `dashboard/services.py` mentakrif dua fungsi EWMA produktiviti sebanyak dua kali, menyebabkan definisi terakhir mengambil alih. View HOD juga merujuk data mock untuk senarai klinik. Jejaki pemanggil dan sumber data sebelum membuat pembetulan.

### Arahan calon baseline Fasa 2D

Sahkan semula interpreter, modul settings, database dalam memori dan laluan sementara dahulu. Gunakan proses dengan environment tersanitasi serta TEMP dan TMP yang dipercayai di luar repo. Jalankan dalam sandbox dengan akses rangkaian keluar disekat. Semak kod keluar dan laporkan kegagalan mengikut konfigurasi/dependencies, skema, atau tingkah laku aplikasi. Selepas proses tamat, semak pembersihan direktori sementara dan status Git. Arahan di bawah masih belum dijalankan kerana preflight keselamatan belum lulus.

```powershell
.\venv\Scripts\python.exe -E -s -B manage.py check --settings=config.settings_test
.\venv\Scripts\python.exe -E -s -B manage.py makemigrations --check --dry-run --noinput --settings=config.settings_test
.\venv\Scripts\python.exe -E -s -B manage.py test dashboard --noinput --settings=config.settings_test
```

## Git, deployment dan sasaran pembangunan

- Pada permulaan Fasa 2A, working tree bersih pada `main`, menjejaki `origin/main` setempat di GitHub, dengan `HEAD` pada `0320830`. Tiada workflow CI/CD ditemui dalam checkout. WSGI dan rujukan PythonAnywhere wujud. Hos aktif, pencetus deploy dan prosedur release belum disahkan.
- **Masih perlu disahkan:** modul settings production oleh pemilik, sekatan rangkaian keluar semasa baseline, dan keputusan Django system check, semakan migrasi serta suite.
