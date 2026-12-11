# Status Pembangunan MyPrestasi v3

## 10 Disember 2026 - Fasa 2D

**Keputusan: NO-GO.** Tetapan ujian disahkan, tetapi pengasingan fail host dan rangkaian keluar bagi proses serta proses anak belum dapat dikuatkuasakan dengan memadai. Baseline aplikasi belum diperoleh.

### Skop dan preflight

- Akar kerja ialah `C:\Users\User\Desktop\Myprestasiv3`, pada `main...origin/main` dan HEAD `0320830`. Semakan menggunakan working tree yang mengandungi kerja Fasa 2A hingga 2C. `config/settings.py` dan `requirements.txt` diubah. `.env.example`, `AGENTS.md`, `PROJECT_CONTEXT.md`, `config/settings_base.py`, `config/settings_test.py` dan `requirements-lock.txt` belum dijejaki.
- `venv/Scripts/python.exe` mengesahkan Python 3.13.15, Django 5.2.20, DRF 3.18.3 dan pustaka SQLite 3.50.4. `pip check` lulus.
- Semakan Python tanpa `django.setup()` memilih `config.settings_test` dengan environment tersanitasi. Ia mengesahkan satu alias SQLite dengan `NAME` dan `TEST.NAME` dalam memori, kunci sintetik, media dan hasil static sementara, storan setempat, sesi database, e-mel serta cache locmem dan logging tanpa fail. Direktori sementara preflight dibersihkan selepas proses tamat. Audit semasa semakan tetapan mengesan sifar cubaan akses terlarang.
- Sandbox sesi membenarkan bacaan host dan tiada mod tersedia yang mengecualikan fail sensitif khusus projek untuk proses ujian. Sambungan anak Python kepada pelayan loopback sintetik berjaya. Percubaan itu tidak menghubungi hos luar dan tidak mengesahkan sekatan egress umum atau pewarisannya. Docker tidak mempunyai daemon yang boleh dicapai, WSL menolak akses dan executable Windows Sandbox tidak ditemui.
- Operasi yang dijalankan ialah bacaan Git dan metadata filesystem, semakan versi interpreter dan pakej, `pip check`, analisis statik sumber dan suite, semakan tetapan tanpa startup Django serta probe loopback. Tiada akses kandungan `.env`, database biasa atau media sebenar.

### Keputusan baseline

| Pemeriksaan | Keputusan |
| --- | --- |
| `manage.py check` | Tidak dijalankan. Kod keluar, ralat dan amaran belum tersedia. |
| `manage.py makemigrations --check --dry-run --noinput` | Tidak dijalankan. Konsistensi model dan fail migrasi belum disahkan. |
| `manage.py test dashboard --noinput` | Tidak dijalankan. Jumlah ditemui, dijalankan, lulus, failure, error, skipped, expected failure, unexpected success, tempoh dan kod keluar belum tersedia. |
| Database ujian | Tiada database ujian dicipta. Pelaksanaan dan pembersihan migrasi dalam test runner belum disahkan. |

### Liputan yang ditemui secara statik

- Laluan Staf, privasi rujukan pesakit, CPD dan sijil, pemarkahan modul serta agregasi operasi dan interpersonal mempunyai kes ujian dalam `dashboard/tests.py`. Kes HbA1c, CUSUM, EWMA produktiviti, agregasi HOD dan penapisan skop HOD juga ditemui.
- Kes portal menggunakan `force_login`. Semakan bersasar tidak menemukan ujian khusus aliran log masuk sebenar atau portal HPU. Matriks penolakan akses merentas semua peranan dan skop masih perlu dilengkapkan.
- Suite memanggil `seed_simulation_data`, `seed_staff_data` dan `recompute_cusum`. Ujian sijil menggunakan direktori media sementara. `seed_hba1c_data` mempunyai bacaan fixture terus daripada akar projek, tetapi tidak dipanggil oleh suite yang disemak. Fixture bernama sama ditemui di bawah `dashboard/`, dan tiada fixture itu di akar.

### Isu dan keutamaan

1. **Penyekat keselamatan.** Gunakan VM ujian offline atau sandbox OS yang disahkan, dengan salinan terpilih kod dan fixtures sintetik. Sediakan runtime daripada lock melalui kaedah yang diluluskan. Jangan dedahkan salinan data host, media atau rahsia kepada proses. Buktikan sekatan akses fail dan rangkaian dari proses dan proses anak menggunakan canary sintetik.
2. **Baseline tertangguh.** Ulang preflight, kemudian jalankan system check, semakan migrasi dry-run dan suite. Tiada kegagalan aplikasi untuk ditriage dan tiada baseline legasi untuk atribusi regresi. Keserasian aplikasi dengan Django 5.2 dan DRF 3.18 masih belum disahkan.
3. **Cadangan Fasa 3.** Gunakan hasil baseline untuk mengutamakan regresi yang boleh diulang dan jurang autorisasi, terutama portal HOD dan HPU. Status hos dan proses deployment sebenar masih belum disahkan. Fasa 3 belum dimulakan.
