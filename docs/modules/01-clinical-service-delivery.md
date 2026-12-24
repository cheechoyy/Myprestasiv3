# 01 Clinical Service Delivery

Clinical Excellence · `clinical_delivery` · Semakan statik Fasa 4C, dengan [baseline terpilih 4D.2](#baseline-4d2). Tujuan modul ialah merekod kerja klinikal, memantau outcome dan menyokong semakan HOD. Tiada peluasan EMR, daftar pesakit atau pengurusan klinikal diluluskan.

## Aliran dan data semasa

Rujukan V = [dashboard/views.py](../../dashboard/views.py), S = [dashboard/services.py](../../dashboard/services.py), M = [dashboard/models.py](../../dashboard/models.py). Templat relatif kepada templates/dashboard.

- [config/urls.py:18–20](../../config/urls.py#L18) → `/staff/?section=Clinical&tab=delivery` → staff_dashboard_view (V5068, login + STAFF) → staff_dashboard.html:359 → modules/_clinical.html:75–201. POST dengan CSRF → _save_clinical_procedure (V3509) → transaksi V3712–3775.
- UserProfile (M9) menentukan jabatan. ProcedureLog (M49) milik officer, tarikh prosedur, domain, fasiliti, rujukan pesakit nullable, bacaan, outcome, skor dan verifier. Setiap simpan mewujudkan DocumentationLog (M133) pending berpaut pada prosedur. SLA bermula ketika simpan. Sign-off milik staf mencetuskan micro-audit polisi (V5250–5306).
- Sejarah 30 prosedur terbaru (V4417), My Patients dan trend HbA1c mengikut pegawai (V4132–4321). HOD melalui `/cts-module/?tab=Skills` → cts_view (V1690), semakan kohort, sehingga 10 prosedur pending, pengesahan dan HODFeedback (M411). Tiada aliran edit, padam atau reject prosedur ditemukan dalam laluan ini.
- [Roadmap dan radar](../../PERFORMANCE_MEASUREMENT.md) menggunakan kunci yang sama (V6069,6240,6350, static/js/performance.js:97). Empat log bulan semasa termasuk pending dan pendua mencapai sasaran. Tooltip membezakan aktiviti dan skor. Nilai numerik menyumbang kepada liputan dan purata klinikal Score Summary/PRI. HOD menggabungkan jumlah numerator dan denominator pegawai (V622–666), tanpa deduplikasi rentas pegawai.

## FMS — pembangunan aktif

V3232,3599–3711 menerima diabetes jenis 2, hipertensi, asma/COPD atau dislipidemia, BP wajib, makmal termasuk HbA1c pilihan, renal dan saringan komplikasi. Sasaran lawatan boleh manual atau automatik berdasarkan BP dan HbA1c. Skor lawatan lalai 100/75/85 bagi capai/gagal/belum dinilai. Radar mengira outcome kohort secara berasingan.

- V3525,3652,3756 dan [privacy.py:35–84](../../dashboard/privacy.py#L35) menggunakan HMAC-SHA256 selepas normalisasi. Prosedur mengutamakan NRIC, nota mengutamakan MRN. Tanpa identifier, nota mendapat token kes unik. Sokongan carian legacy merangkumi token lama dan input mentah. Kekalkan token sebagai data sensitif.
- S530–752 mengambil sejarah pegawai hingga as_of, mengikut tarikh dan ID. Kumpulan menggunakan patient_ref, kemudian identifier nota pertama, kemudian ID kes. Kecualikan kumpulan dengan padanan teks T1DM, GDM, severe mental illness atau palliative. Tiada syarat positif T2DM, penapis domain atau keperluan verified. Baseline ialah HbA1c pertama yang ada. Kohort KPI ialah baseline ≥ ambang berkonfigurasi `HBA1C_KPI_ELIGIBILITY_THRESHOLD` (lalai 12.0%; penanda aras khusus MyPrestasi, bukan ambang MOH asal); pendaftaran pesakit tetap terbuka tanpa mengira HbA1c (dikemas kini 4F.3C: baseline HbA1c sah pertama diperlukan untuk pendaftaran T2DM baharu). Kohort sandaran >7.0% hanya aktif jika `HBA1C_FALLBACK_COHORT_ENABLED=True` (lalai False) supaya tidak mengatasi ambang. Penukaran konfigurasi mengira semula kohort secara langsung; tiada versi sejarah ambang.
- Pilih bacaan terendah pada hari 1–183. Berjaya jika penurunan dibundarkan dua perpuluhan ≥1 mata peratusan atau susulan ≤7%. Tanpa susulan sehingga hari 183, tunggu dan keluarkan daripada denominator. Selepas itu gagal. S773–788 memberi 100 × berjaya / dinilai dengan sasaran metadata 80. Tiada denominator → None, PENDING_VERIFICATION jika menunggu susulan, selainnya NO_DATA. Kegagalan semua kes dinilai → ZERO.
- V1442–1685: penerangan sejarah 4C bagi kohort HOD mengikut tarikh baseline tanpa had as_of yang sama. [cusum.py:27–175](../../dashboard/cusum.py#L27) bermula pada 0, tambah ln(0.35/0.20) jika gagal atau ln(0.65/0.80) jika berjaya, lantai 0. WATCH ≥2.25, ALERT ≥4.5, reset sebelum pemerhatian berikut. Tanpa pemerhatian → INSUFFICIENT_DATA. Status IN_CONTROL tidak menjamin attainment ≥80%. Mulai 4F.3D input CUSUM Outcome ialah kitaran 183 hari lengkap melalui `get_fms_outcome_cusum()` (lihat bahagian 4F.3D); CUSUM dokumentasi menggunakan kelewatan >4 jam serta snapshot dan episode berasingan (M451,522).
- **Keputusan metodologi tertangguh** — kelayakan T2DM, fallback, susulan terbaik, overdue, verifikasi, sampel minimum, perkongsian pesakit, susunan outcome, parameter dan tafsiran klinikal. Tiada validasi dasar KKM atau atribusi individu diandaikan.

## CTS — penyelenggaraan dan perlindungan regresi

V3222–3263,3529–3598 menerima LIMA-LAD, CABG, injap, aorta dan kongenital. Borang merekod fasiliti, diagnosis, intervensi terdahulu, komorbiditi, LVEF 1–100, anatomi koronari, NYHA dan skor kendiri 0–100. HOD menetapkan is_verified, hod_verifier dan verified_at. S791–822 menggunakan 100 × prosedur berjaya disahkan / semua prosedur disahkan dalam tahun penilaian. Tiada rekod → NO_DATA. Rekod wujud tanpa verified tahun itu → pending.

**P1** V3746 menetapkan berjaya dan tiada komplikasi bagi semua simpanan borang. Skor kendiri tidak menentukan kadar kejayaan. Rekodkan sebagai pencirian semasa sahaja. Definisi kejayaan dan validasi outcome belum diputuskan. Kekalkan semua laluan CTS.

## Pemisahan specialty — cadangan sahaja

| Lapisan | Tingkah laku kini | Perubahan minimum selepas kelulusan |
|---|---|---|
| V6421 dan _clinical.html:75 | CTS mendapat CTS, selainnya FMS | Satu pemetaan profil eksplisit FMS/CTS, status belum disokong bagi PEDS, ONG dan lain-lain |
| V5092,3509 | skills ikut profil, skills_cts/skills_fms menentukan validasi dan domain terus | Semak padanan sebelum simpan. Kekalkan nama borang dan kategori masing-masing |
| S774, V1911 | Selain FMS menerima formula prosedur. HOD Skills memanggil HbA1c tanpa pemisahan jelas | Gunakan pemetaan sama untuk servis, dashboard dan HOD. Tentukan dasar rekod domain lama/kosong sebelum menapis |

Tiada perubahan routing, assignment, schema atau formula dalam 4C. Lindungi data sejarah dan elakkan formula fallback bagi specialty tanpa kontrak.

## Demo sintetik 4D.1

[Builder](../../dashboard/fms_demo.py) menggunakan tarikh tetap 2026-12-16. Empat staf FMS (A, B, kosong dan tiada kelayakan), dua HOD (fasiliti A, negeri B), seorang CTS. Dua fasiliti rekaan, 18 token kes FMS dan satu CTS. Data contoh pembangunan sahaja.

- A mempunyai sembilan gagal berturut-turut, dua berjaya, satu pending dan satu fallback dikecualikan. Jangkaan 2/11, ALERT kemudian reset. B menggunakan fallback termasuk sasaran mutlak, 1/2. Tempoh 0, 1, 183 dan 184 hari, bacaan berulang dan overdue tersedia. CTS mempunyai satu prosedur pending. Nota sintetik semuanya pending.
- [Seeder](../../dashboard/management/commands/seed_fms_demo.py) menyemak profil, direktori, marker kosong, fail biasa, alias dan sambungan SQLite sebelum transaksi. Dry-run merancang tanpa membuka DB atau menyemak perlanggaran. Pengisian awal memerlukan jadual pengguna/prosedur/nota kosong. Kumpulan pemilikan bertarikh dan medan rekod diperiksa semasa ulangan. Tiada pembaikan automatik atau reset. Kata laluan awal tidak boleh digunakan.
- Untuk demo semasa, pilih tarikh ISO lain melalui --as-of pada workspace mock baharu sahaja. Kekalkan tarikh fixture regresi. Dashboard menggunakan tarikh semasa, maka bilangan pending dan skor boleh berubah. Penapis menggunakan penempatan profil. V3334, V3437, V6596 dan _clinical.html:210 mengehadkan GET/POST FMS mock kepada klinik serta negeri profil. Pilihan biasa dan CTS dikekalkan. Tanpa direktori biasa, semak risiko penapis yang kembali kepada semua klinik dalam skop pegawai.
## Baseline 4D.2

**RUNTIME VERIFIED** pada 16 Disember 2026. Tujuh akaun dalam kumpulan pemilikan, 2 negeri dan 2 klinik. 19 kes unik, 33 lawatan, 33 ProcedureLog dan 33 DocumentationLog berangkai. SHA-256 fail DB sebelum dan selepas ulangan sama (awalan `7ab365e287501116`). Tiada perubahan manual. Semua skor dan status sepadan dengan jangkaan bagi `get_module_scores(as_of=2026-12-16)` menggunakan objek tarikh.

| Profil | Kes / lawatan | Kohort aktif | Dinilai | Berjaya / gagal / pending | Skor | Status |
|---|---:|---:|---:|---:|---|---|
| FMS A | 13 / 25 | 12 | 11 | 2 / 9 / 1 | 18.2% | OK |
| FMS B | 3 / 5 | 3 | 2 | 1 / 1 / 1 | 50.0% | OK |
| FMS Empty | 0 / 0 | 0 | 0 | 0 / 0 / 0 | None | NO_DATA |
| FMS Ineligible | 2 / 2 | 0 | 0 | 0 / 0 / 0 | None | NO_DATA |
| CTS | 1 / 1 | — | 0 | — / — / 1 | None | PENDING_VERIFICATION |

A mengecualikan satu kes fallback. Susunan tarikh baseline kemudian ID menghasilkan sembilan kegagalan diikuti dua kejayaan. Semakan bebas log likelihood p0=0.20, p1=0.35, h=4.5 sepadan pada setiap langkah. WATCH #5 (2.79808 melepasi 2.25), ALERT #9 (5.03654), reset #10, akhir 0. B berakhir 0.55962. HOD menggunakan fungsi berasingan V1443 dengan tarikh ujian terkawal dan memberi urutan sama bagi A dan B. Peratus pencapaian staf dan CUSUM dokumentasi ialah ukuran berasingan. CTS is_successful=True ialah tingkah laku semasa sahaja.

**Pelaksanaan** melalui PowerShell `.\venv\Scripts\python.exe -E -s -B -` dengan environment minimum, audit hook fail/sambungan dan preflight setiap proses. Argumen berikut dihantar kepada Django execute_from_command_line dengan argv[0] manage.py. Setiap baris label satu batch `test <label> --noinput --settings=config.settings_test -v 2` mengikut urutan (8, 7, 3, 5, 9, 4, 3, 5, 2 lulus). Selepas pembetulan fasiliti, ulang foundation, FMS, CTS dan kad CUSUM. Amaran runpy tentang import semula semasa DirectoryTests. Import awal juga dipantau berasingan.

```text
dashboard.test_fms_demo
dashboard.tests.PatientPrivacyTests
dashboard.tests.ClinicalProcedurePhase2Tests.test_fms_persists_vitals_labs_and_clinical_outcome dashboard.tests.ClinicalProcedurePhase2Tests.test_fms_rejects_malformed_or_out_of_range_bp dashboard.tests.ClinicalProcedurePhase2Tests.test_fms_blank_optional_fields_become_null_or_empty
dashboard.tests.KKMHba1cClinicalDeliveryTests
dashboard.tests.CusumEngineTests
dashboard.tests.ClinicalProcedurePhase2Tests.test_cts_persists_all_phase1_procedure_fields dashboard.tests.ClinicalProcedurePhase2Tests.test_cts_sets_fms_only_fields_to_none dashboard.tests.ClinicalProcedurePhase2Tests.test_comorbidities_are_whitelisted_with_none_as_empty dashboard.tests.ClinicalProcedurePhase2Tests.test_cts_target_achieved_remains_none_and_success_is_true
dashboard.tests.ModuleScoreEngineTests.test_all_module_formulas_and_return_contract dashboard.tests.ModuleScoreEngineTests.test_no_data_is_none_while_real_zero_is_zero dashboard.tests.ModuleScoreEngineTests.test_pending_documentation_and_unverified_procedure_are_pending
dashboard.tests.StaffCusumPerformanceCardTests
dashboard.tests.HODAggregationAndPickerTests
```

Dua pemeriksaan sementara `test __main__.Probe --noinput --settings=config.settings_test` menggunakan klien Django dan data memori. HPU memberi HTTP 200 dengan 0/2 klinik. HOD A dan B masing-masing melihat dua staf FMS mengikut penempatan dalam Dashboard dan Clinical, termasuk direktori kosong serta parameter negeri/klinik tidak sah. Skop nasional, penempatan kosong dan akses objek belum dibuktikan selamat. V905 dan V1814 masih boleh memilih klinik pertama atau semua klinik. Performance A/B memberi 200, 10 modul, satu skor tersedia, kunci PRI dan tajuk Roadmap, Benchmark, Insights, Summary serta Readiness. Nilai PRI, JS dan paparan visual belum disahkan secara bebas.

Profil mock menggunakan `--settings=config.settings_mock` bagi `check`, `migrate --noinput`, `seed_fms_demo --dry-run --as-of 2026-12-16`, `seed_fms_demo --as-of 2026-12-16` dua kali dan `runserver 127.0.0.1:8000 --noreload`. Preview sementara menyekat aset luar melalui CSP proses. Arahan CLI biasa tidak menambah CSP tersebut. Sekat trafik luar dalam pelayar sebelum preview manual. Semak /login/, /staff/?section=Clinical (fasiliti, sejarah, pesakit, HbA1c dan CTS), /staff/?section=Performance, /hod-portal/ dan /cts-module/ mengikut peranan. Jangan gunakan rekod sebenar atau mengubah baseline.

## Akses HOD 4D.3A

[dashboard/hod_access.py](../../dashboard/hod_access.py) melindungi Dashboard, tiga modul, Overall Analytics, profil pegawai dan empat insight. Tanpa login kembali ke login. Profil HOD aktif, jabatan dikenali dan mandat sah diperlukan (403). Tiada pintasan HPU, superuser atau sesi. HPU kekal di portal sendiri.

- authorized_staff mengehadkan STAFF aktif mengikut jabatan. FACILITY memadankan negeri dan fasiliti pada kedua-dua pihak. STATE memerlukan negeri sepadan dan membenarkan semua fasiliti dalam negeri, termasuk staf yang hanya diketahui negerinya. NATIONAL eksplisit kekal merangkumi jabatan sendiri termasuk staf tanpa penempatan. Direktori hanya metadata.
- HODAccess menyempitkan queryset dengan state dan clinic. Pemilihan officer melalui username tepat atau label picker unik. Pemilihan tidak sah, kosong atau bercanggah ditolak (404). Jika tiada pilihan, gunakan staf pertama dalam skop atau keadaan kosong. Penapis UI menggugurkan pilihan lama apabila skop bertukar. Agregat boleh berkurang selepas pengecualian staf luar skop tanpa perubahan formula.
- recipient() mengehadkan feedback dan pengesahan pukal. record() mengikat prosedur, CPD, polisi, inovasi dan sesi mentor kepada pemilik dalam skop serta pilihan eksplisit. [Regresi](../../dashboard/test_hod_access.py) menggunakan rekod sintetik. Ujian picker lama menerima staf tanpa negeri dalam skop negeri. Kini dua nama sama diuji dengan negeri sah dan staf tanpa negeri dikecualikan.
- Rujukan nombor baris V dalam audit terdahulu ialah kedudukan sejarah. Gunakan nama fungsi untuk semakan semasa.

## 4F.3C Clinical Score dan Denominator

**IMPLEMENTED / UJIAN BERSASAR LULUS (17 Disember 2026).** Sumber skor Clinical Delivery FMS ialah `get_fms_clinical_score()` dalam [services.py](../../dashboard/services.py), menggunakan kitaran lengkap daripada `get_fms_patient_monitoring()`.

- **Kelayakan sepadan:** pendaftaran, pemantauan dan outcome menggunakan baseline HbA1c sah pertama yang sama (nilai >0), T2DM positif, pengecualian kohort sedia ada dan ambang berkonfigurasi `HBA1C_KPI_ELIGIBILITY_THRESHOLD` (lalai 12.0%). Pendaftaran kekal terbuka untuk semua nilai HbA1c sah; rekod tanpa baseline menunggu bacaan sah pertama (`awaiting_baseline`) dan tidak dikira sehingga baseline tersedia. Borang T2DM baharu mewajibkan HbA1c asas sah di frontend dan backend.
- **Status kitaran:** `ACHIEVED`/`TARGET_REACHED` selesai pada tarikh bacaan pencapaian. `NOT_MET` hanya apabila susulan sah wujud tetapi gagal sasaran sehingga tarikh akhir 183 hari; `OVERDUE` apabila tiada susulan sah dalam tetingkap. Kitaran `PENDING` dan tidak layak dikecualikan daripada skor. Sejarah gagal/lampau dikekalkan; kitaran baharu bermula pada bacaan sah pertama selepas tarikh akhir.
- **Formula:** Clinical Score = `Achieved / (Achieved + Not Met + Overdue) × 100`. Outcome Attainment = `Achieved / (Achieved + Not Met) × 100`. Follow-up Completion = `(Achieved + Not Met) / (Achieved + Not Met + Overdue) × 100`. Setiap kitaran selesai dikira sekali; hanya kitaran yang tarikh selesainya dalam tahun `as_of` (termasuk rentas tahun) dikira. Denominator sifar → `None`/No Data.
- **Konsistensi:** `get_module_scores()` menggunakan fungsi ini untuk modul Clinical Delivery; Staf, Radar, ringkasan dan HOD mengumpul numerator/denominator yang sama. Metrik tambahan tersedia dalam `breakdown` modul. CUSUM dikekalkan pada laluan input lama `_kkm_hba1c_result()` sehingga 4F.3D (lihat bahagian 4F.3D untuk input kitaran lengkap).
- **Data mock:** `demo_fms_a` 18.2% → 25.0% (3/12); `demo_fms_b` 50.0% → 100.0% (1/1 selesai, 2 pending). Tiada reseed data persisten.

## 4F.3D Outcome CUSUM

**IMPLEMENTED / UJIAN BERSASAR LULUS (17 Disember 2026).** CUSUM Outcome FMS kini menggunakan pemerhatian kitaran lengkap daripada `get_fms_outcome_cusum()` dalam [services.py](../../dashboard/services.py), yang bergantung pada `get_fms_patient_monitoring()`.

- **Pemetaan outcome:** `ACHIEVED` dan `TARGET_REACHED` = kejayaan; `NOT_MET` = kegagalan. `OVERDUE`, `PENDING`, kitaran tidak layak dan rekod tidak sah dikecualikan daripada pemerhatian. Satu kitaran lengkap = satu pemerhatian.
- **Susunan:** `completed_date` menaik, kemudian `patient_ref`, `cycle_no` dan `baseline_visit_id` sebagai pemecah seri deterministik. Hanya tarikh selesai `<= as_of` diterima. Sejarah rentas tahun dikekalkan untuk pengawasan tetapi tidak dicampurkan dengan Clinical Score tahunan.
- **Enjin:** parameter dan tingkah laku [cusum.py](../../dashboard/cusum.py) dikekalkan: p0=0.20, p1=0.35, WATCH ≥2.25, ALERT ≥4.5, lantai 0 dan reset sebelum pemerhatian selepas alert. Pengiraan bebas: ln(0.35/0.20)=0.5596158; 8 kegagalan = 4.4769263 (WATCH, bawah 4.5), 9 kegagalan = 5.0365421 (ALERT).
- **Metrik terbitan:** nilai dan keadaan CUSUM semasa, `observation_count`, `historical_alert_count`, `historical_peak` dan `last_alert_date`. Alert sejarah dan puncak kekal selepas reset. Tiada pemerhatian → `INSUFFICIENT_DATA` (paparan `NO EVALUATED COHORT`), puncak dan tarikh alert `None`.
- **Konsistensi Staf/HOD:** `_compute_hba1c_cusum_surveillance()` menggunakan fungsi kongsi yang sama untuk pegawai dalam skop HOD; ujian membandingkan metrik Staf dan HOD. Tempoh pengawasan dilabel melalui `reporting_period_start`/`reporting_period_end` dan teks `all years`.
- **Paparan:** [clinical_view.html](../../templates/dashboard/clinical_view.html) EN/BM memaparkan observations, historical alerts, historical peak, last alert date, tempoh pengawasan, tarikh selesai kitaran dan nota bahawa `IN CONTROL` bukan bukti penanda aras klinikal 80%. CUSUM Outcome berasingan daripada Clinical Score tahunan, PRI, CTS, Dokumentasi CUSUM dan Dashboard V3.2.
- **Had:** tiada versi sejarah ambang/parameter; `TARGET_REACHED` dianggap kejayaan; tarikh selesai `NOT_MET` menggunakan tarikh akhir kitaran; sampel minimum dan tafsiran klinikal belum ditetapkan. Data mock persisten tidak di-reseed.

## 4F.5 Justifikasi Klinikal dan Integriti Sejarah (HOLD sejarah; lihat 4F.5A)

**HOLD (17 Disember 2026) — tiada perubahan kod, model, templat atau migrasi.** Keperluan tidak dapat dipenuhi dengan selamat menggunakan medan sedia ada:

- `ProcedureLog` tiada medan teks untuk faktor/sebab, intervensi atau pelan susulan; `is_verified`, `hod_verifier` dan `verified_at` hanya menandakan pengesahan rekod, bukan penerimaan justifikasi.
- `DocumentationLog.reason_for_delay` dan `delay_reason_remarks` adalah khusus SLA dokumentasi 4 jam dan terikat pada prosedur, bukan kitaran HbA1c; menggunakannya akan mencampurkan makna dan metrik dokumentasi.
- `HODFeedback` ialah mesej HOD→staf; `is_acknowledged` ialah pengakuan staf. Tiada justifikasi daripada staf, keputusan HOD atau pautan kepada kitaran/pesakit.
- `_is_hba1c_excluded()` menyingkirkan seluruh pesakit jika mana-mana lawatan sejarah mengandungi teks pengecualian. Tiada tarikh efektif; ini boleh membuang outcome lengkap dan alert CUSUM sejarah.

**Cadangan minimum sebelum pelaksanaan:**

1. Tambah model `ClinicalJustification` (memerlukan migrasi): `officer`, `patient_ref` (token), `baseline_visit`/`cycle_no`, `reason_factors`, `intervention_taken`, `follow_up_plan`, `review_status` (`PENDING`/`ACCEPTED`/`NEEDS_MORE_INFO`/`REJECTED`), `reviewed_by`, `reviewed_at`, `review_comment`. Gunakan `request.hod.record()` untuk skop HOD dan halang pelulus sama dengan pegawai/submitter.
2. Tambah model pengecualian klinikal berasingan dengan `effective_from` wajib dan pengesahan HOD; pengecualian hanya digunakan secara prospektif. Justifikasi klinikal tidak memberi pengecualian kohort secara automatik. Pemantauan pesakit dan kitaran kekal berjalan walaupun KPI dikecualikan.
3. Paparkan outcome sebenar (`NOT_MET`/`ACHIEVED`/`OVERDUE`) berasingan daripada justifikasi dan status semakan HOD. Penerimaan HOD tidak menukar outcome atau membuang pemerhatian CUSUM sejarah. Kekalkan UI EN/BM serta tema cerah/gelap; tiada Outcome CUSUM staf.

**Ujian yang dijalankan:** preflight `config.settings_test` lulus; `manage.py check` tiada isu; `makemigrations --check --dry-run` tiada perubahan. Baseline: 126 ujian ditemui, 123 lulus; 3 kegagalan sedia ada dalam `test_fms_demo`/`test_mock_readiness` (25.0/12 vs 18.2/11) berkaitan jangkaan skor lama, bukan perubahan 4F.5. Ujian 4F.3C/4F.3D/4F.4 yang relevan lulus. Ujian justifikasi baharu belum ditambah kerana persistence belum diluluskan. **HOLD sejarah untuk 4G; digantikan oleh 4F.5A.**

## 4F.5A Justifikasi Klinikal dan Pengecualian Prospektif

**IMPLEMENTED / UJIAN BERSASAR LULUS (17 Disember 2026).** Lapisan persistence aditif menggantikan HOLD 4F.5 untuk model/migrasi. Tiada UI 4F.5B lagi.

- **`ClinicalJustification`** ([models.py](../../dashboard/models.py)): `officer`, `patient_ref`, `baseline_visit` (FK `PROTECT`), `cycle_no`, `reason_factors`, `intervention_taken`, `follow_up_plan`, `review_status` (`PENDING`/`ACCEPTED`/`NEEDS_MORE_INFO`/`REJECTED`), `reviewed_by`, `reviewed_at`, `review_comment`, `created_at`/`updated_at`. Identiti kitaran stabil `(baseline_visit, cycle_no)` dengan `UniqueConstraint` `uniq_clinical_justification_cycle`; `baseline_visit_id` dan `cycle_no` datang daripada `_monitoring_cycle_entry()`. `clean()`/`save()` menghalang `reviewed_by == officer`, mewajibkan penyemak dan masa bagi keputusan, melarang medan semakan ketika `PENDING`, serta menolak baseline CTS, pegawai tidak sepadan dan `patient_ref` tidak sepadan.
- **`ClinicalExclusion`**: `officer`, `patient_ref`, `reason` daripada `CLINICAL_EXCLUSION_REASON_CHOICES`, `effective_from` wajib, `recorded_by` (`PROTECT`), `verified_by`/`verified_at` berpasangan dan cap masa. Hanya pengecualian dengan penyemak dan masa disahkan memberi kesan.
- **Kesan pada metrik** ([services.py](../../dashboard/services.py)): `_verified_exclusion_effective_dates()` mengambil tarikh kuat kuasa terawal bagi setiap pesakit. `get_fms_clinical_score()` dan `get_fms_outcome_cusum()` mengecualikan kitaran selesai pada/selepas `effective_from`; outcome sah dan alert CUSUM sebelum tarikh itu kekal. `get_fms_patient_monitoring()` tidak menghentikan pemantauan. Penerimaan justifikasi HOD tidak mengubah outcome, skor, penyebut atau pemeriksaan CUSUM; justifikasi bukan pengecualian KPI.
- **Migrasi:** `dashboard/migrations/0016_clinicalexclusion_clinicaljustification.py` mengandungi `CreateModel` bagi dua jadual baharu sahaja, dengan indeks/constraint; tiada perubahan jadual/data sedia ada. `sqlmigrate dashboard 0016` menunjukkan hanya `CREATE TABLE`/`CREATE INDEX`; migrate pada SQLite memori `config.settings_test` berjaya. DB asal dan mock persisten tidak disentuh.
- **Resolusi skor `demo_fms_a`:** 18.2% (2/11) betul di bawah metodologi 4F.4. Pemeriksaan kitaran bebas: 2 `ACHIEVED` (kes 10 dan 11), 6 `NOT_MET` (kes 1,2,3,7,8,9), 3 `OVERDUE` (kes 4,5,6), 1 `PENDING` (kes 12, hari 183 masih terbuka), kes 13 bawah ambang. Bacaan hari sama kes 6 diabaikan sebagai pendua (bukan kejayaan hari-0); kes 12 bukan lagi `OVERDUE` pada hari 183. Jangkaan lama 25.0% (3/12) ialah pra-4F.4; assertion dikemas kini selepas derivasi ini.
- **Ujian:** preflight `config.settings_test` lulus; `manage.py check` tiada isu; `makemigrations --check --dry-run` tiada perubahan; **114/114 lulus** meliputi `test_clinical_persistence` (7 ujian baharu) dan suite regresi terpilih. Skop HOD diuji melalui `HODAccess.record()`.
- **Had sisa:** tiada UI/servis tindakan HOD lagi; `_is_hba1c_excluded()` teks legasi masih mengecualikan seluruh sejarah pesakit; kitaran `PENDING` dan `eligible_patient_count` belum ditapis bagi pesakit dikecualikan; tiada ujian pelayar sebenar. **GO untuk 4F.5B** dengan syarat UI menggunakan `request.hod.record()`, memaparkan outcome sebenar berasingan daripada justifikasi/status HOD dan mengekalkan pemantauan berterusan.

## 4F.5B UI Justifikasi Klinikal dan Semakan HOD

**IMPLEMENTED / UJIAN LULUS (17 Disember 2026).** Integrasi UI Staf/HOD menggunakan semula `0016_clinicalexclusion_clinicaljustification.py` (tiada migrasi baharu).

- **Staf:** [`_build_patients_context()`](../../dashboard/views.py) melampirkan justifikasi mengikut `(baseline_visit_id, cycle_no)` dan pengecualian disahkan terawal pada My Patients. [Templat My Patients](../../templates/dashboard/modules/_patients.html) dan partial [_clinical_justification_cycle.html](../../templates/dashboard/components/_clinical_justification_cycle.html) memaparkan outcome HbA1c sebenar berasingan daripada status HOD, menyediakan borang justifikasi untuk kitaran sah, dan membenarkan penghantaran semula hanya bagi `NEEDS_MORE_INFO`. POST `clinical_justification` mengesahkan lawatan asas milik pegawai, bukan CTS, tarikh bukan masa hadapan, `patient_ref` sepadan dan kitaran wujud dalam `get_fms_patient_monitoring()`; medan semakan daripada POST diabaikan. [_clinical.html](../../templates/dashboard/modules/_clinical.html) memautkan aliran susulan ke My Patients.
- **HOD:** `cts_view()` mengendalikan `review_clinical_justification` melalui `request.hod.record(ClinicalJustification, ...)`, `record_clinical_exclusion` melalui `request.hod.recipient()` + validasi rujukan pesakit dalam skop, dan `verify_clinical_exclusion` melalui `request.hod.record(ClinicalExclusion, ...)`. Panel [_hod_clinical_integrity.html](../../templates/dashboard/components/_hod_clinical_integrity.html) dalam [clinical_view.html](../../templates/dashboard/clinical_view.html) memaparkan outcome sebenar berasingan, komen/penyemak/masa, serta daftar pengecualian dengan tarikh kuat kuasa. Akses luar skop/peranan salah ditolak 403/404. Penerimaan HOD tidak mengubah Clinical Score, outcome, PRI atau CUSUM.
- **Integriti sejarah:** `_is_hba1c_excluded()` kini hanya menggunakan teks legasi (T1DM/GDM/mental berat/paliatif) pada lawatan terawal. Teks legasi pada lawatan kemudian tidak memadam kitaran sejarah; ia dilaporkan dalam `unresolved_legacy_exclusions` (skor, CUSUM, UI Staf/HOD) tanpa meneka tarikh kuat kuasa. Pengecualian disahkan yang aktif pada `as_of` dikecualikan daripada `eligible_patient_count` dan pending cohort/cycles; kitaran lengkap sebelum `effective_from` kekal. `get_fms_patient_monitoring()` dan paparan My Patients terus memaparkan kitaran pesakit dikecualikan. Pendaftaran KPI tidak layak jika pengecualian disahkan berkuat kuasa pada/sebelum tarikh baseline.
- **Ujian:** `manage.py check --settings=config.settings_test` tiada isu; `makemigrations --check --dry-run --settings=config.settings_test` tiada perubahan; `sqlmigrate dashboard 0016 --settings=config.settings_test` hanya `CREATE TABLE`/`CREATE INDEX`; **119/119 lulus** dalam suite baseline + regresi (`test_clinical_persistence` 12/12, termasuk 5 ujian baharu; `test_fms_demo`, `test_mock_readiness`, `test_hod_access`, `KKMHba1cClinicalDeliveryTests`, `CusumEngineTests`, `ModuleScoreEngineTests`, `HODAggregationAndPickerTests`, `StaffCusumPerformanceCardTests`, `PatientPrivacyTests`, `ClinicalProcedurePhase2Tests`).
- **Had sisa:** semakan pelayar dan DB mock persisten **PENDING** kerana 0016 belum dimigrasi pada DB mock (memerlukan kelulusan eksplisit); tiada tarikh luput/semakan semula pengecualian; justifikasi muktamad tidak boleh diedit melalui UI; Outcome CUSUM kekal HOD-only. **GO bersyarat untuk integrasi mock akhir** selepas migrate DB mock dan semakan pelayar.

## 4F.5C Integrasi Mock Akhir dan Penerimaan

**PASS / GO untuk 4G (17 Disember 2026).** Migrasi 0016 digunakan pada DB mock sintetik sahaja; tiada perubahan kod/templat/dependencies/Dashboard V3.2.

- **Migrasi & backup:** preflight mengesahkan `config.settings_mock` dan `.local-dev/db.mock.sqlite3`; pelayan dihentikan. Backup SQLite konsisten di `.local-dev/backups/db.mock.sqlite3.20261217-143018.bak` (SHA-256 `97a7acc21792501d0e81f5527f7d2c85fda3d96ae1b9be1054dbbbe52bee1b57`, `integrity_check=ok`), inventori pra-migrasi di `.local-dev/backups/pre_migration_inventory.json`. Hanya `dashboard.0016` tertunda; `migrate dashboard 0016 --noinput --settings=config.settings_mock` OK. DB asal tidak disentuh.
- **Pemeliharaan data:** 22 jadual data sedia ada kekal hash-identik; metadata Django bertambah seperti dijangka (2 content type, 8 permission, 1 rekod migrasi) dan dua jadual baharu kosong. Rekod sintetik serta 21 sesi ujian dibersihkan dan `last_login` demo dipulihkan; keadaan akhir sepadan backup (`auth_user=10`, `ProcedureLog=58`, `DocumentationLog=58`, `django_session=30`).
- **Penerimaan aliran (pelayan tunggal 127.0.0.1:8000, `config.settings_mock`):** pendaftaran kes T2DM + susulan, My Patients longitudinal, justifikasi Staf (`PENDING`, skor/CUSUM neutral), HOD menolak komen kosong → `NEEDS_MORE_INFO` → hantar semula → `ACCEPTED`, pengecualian `PALLIATIVE` berkuat kuasa 2026-11-16 direkod/disahkan. Kitaran sejarah 1 dikekalkan (`Not Met`), kitaran pending dan kelayakan KPI dikurangkan (eligible 2→1, pending 2→1). Clinical Score, Radar dan Outcome CUSUM dipaparkan dengan Plotly; EN/BM dan tema gelap/cerah disahkan; headless Chrome tiada overflow mendatar pada 500×749 dan 1350×673 (minimum headless Chrome 500px).
- **Ujian:** preflight `config.settings_test` lulus; `manage.py check` tiada isu; `makemigrations --check --dry-run` tiada perubahan; **119/119 lulus** (22.692s) bagi 11 modul bersasar. Tiada kecacatan penyekat; tiada perubahan kod.
- **Had sisa:** tiada tarikh luput/semakan semula pengecualian; justifikasi muktamad tidak boleh diedit melalui UI; Outcome CUSUM kekal HOD-only; mesej flash HOD tidak dipaparkan pada halaman Clinical (disahkan melalui DB/status kad); ujian headless minimum 500px. Tiada reseed/reset, dependencies, commit, akses production atau migrasi tambahan. **GO untuk 4G.**

## 4F.6D Kemasan Seksyen 5 Borang Klinikal FMS (18 Disember 2026)

**IMPLEMENTED / UJIAN LULUS / GO untuk 4F.6E (perancangan); HOLD persistence medan baharu 4F.6A–C.** Fasa terakhir selesai: **4F.6D**. Fail diubah: `templates/dashboard/modules/_clinical.html`, `dashboard/tests.py`, `DEVELOPMENT_STATUS.md`, `docs/modules/01-clinical-service-delivery.md`; tangkapan skrin `.local-dev/phase4f6d/*.png`. Tiada perubahan model, migrasi, skema, view, skor klinikal, HbA1c eligibility, CUSUM, PRI, justifikasi, pengecualian, kebenaran atau CTS.

### Seksyen 5 — perubahan dan kontrak data

- **Peringatan tahunan:** Peringatan klinikal EN/BM (`role="note"`, gaya kelabu muted, tema cerah/gelap, tiada emoji) dipaparkan di bawah tajuk; tidak mewajibkan ujian tahunan dan tidak menyekat penghantaran.
- **Susun atur:** Card A Eye Assessment dan Card B Cardiovascular & Chest Imaging 50/50 sebaris di desktop dengan tinggi sama; Card C Specialty Screenings (`Saringan Kepakaran`) penuh lebar di bawah dengan 4 lajur sama lebar (2 lajur <=1180px, 1 lajur <=760px); kad atas bertindan <=900px.
- **Eye/ECG/CXR:** Eye Assessment dikekalkan tanpa perubahan fungsi. ECG Findings dan CXR Findings hanya `Normal`/`Abnormal` dengan placeholder kosong `Select finding`/`Pilih keputusan` (tiada lalai Normal); Date of ECG/CXR dikekalkan. Nilai legacy (`LVH / Ischaemia`, `Cardiomegaly`, dll.) kekal dalam DB dan diterima backend, tidak ditafsir semula.
- **Foot/legacy UI:** Kad `Diabetic Foot Examination` dibuang; `Foot Risk Stratification` dan `Date of Foot Exam` dipindah ke Card C tanpa ID/field duplikat. `Fatty Liver (Ultrasound)` dan `Date of Ultrasound` dibuang daripada UI aktif; lajur `fatty_liver`/`fatty_liver_date`, penerimaan backend dan data sejarah dikekalkan (rekod baharu `None`, tiada migrasi). Foot Risk menggunakan `Not Assessed` (lalai), `Low Risk`, `Moderate Risk`, `High Risk`, `Active Foot Problem`.
- **ED & Dietitian:** ED menggunakan `Not Assessed` (lalai), `No`, `Yes`, `Not Applicable`. Perempuan disahkan: `Not Applicable` automatik, disabled, gaya ungu terbitan `#faf8ff` (dark `rgb(35,26,61)`), hidden `ed_screening` menghantar satu nilai sahaja; lelaki manual; jantina tidak diketahui kekal `Not Assessed`; pertukaran jantina/identiti (NRIC/MRN) reset. Dietitian Referral Date dikekalkan.
- **Persistence A–E:** (A) Dipersist melalui lajur sedia ada: `visual_acuity`, `fundus_result`, `fundus_date`, `ecg_result`, `ecg_date`, `cxr_result`, `cxr_date`, `foot_exam_risk`, `foot_exam_date`, `ed_screening`, `dietitian_referral_date`. (B) Display-only: peringatan tahunan. (C) Derived/conditional UI: ED `Not Applicable` dihantar ke `ed_screening`. (D) Legacy dibuang UI tetapi dikekalkan DB/backend: `fatty_liver`, `fatty_liver_date`. (E) Tiada medan Seksyen 5 baharu menunggu persistence; medan 4F.6A–C belum dipersist kekal sebagai skop 4F.6E.
- **Isu belum selesai:** Pemetaan legacy Foot Risk (`Normal / Low Risk`, `Moderate Risk (Neuropathy/Deformity)`, `High Risk (Active Ulcer / Prior Amputation)`) dan ED (`Optimal`, `Non-optimal`, `N/A / Female`) tidak dipetakan secara senyap; kategori produk bukan pengesahan kesetaraan rasmi NDR/MOH; skema Patient Profile/full-form kekal tertangguh.
- **Ujian sebenar:** Preflight `config.settings_test`; `manage.py check` tiada isu; `makemigrations --check --dry-run --noinput` tiada perubahan; **84/84 lulus dalam 4.477s** bagi `ClinicalProcedurePhase2Tests`, `KKMHba1cClinicalDeliveryTests`, `PatientPrivacyTests`, `test_fms_demo.DemoDataTests`, `test_clinical_persistence` (termasuk 2 ujian baharu). Pelayar `config.settings_mock` terasing (`127.0.0.1:8011`, salinan DB sintetik, `dr_mail`): **67/67 semakan lulus**, tiada ralat JS, 1440/768/390px, zoom 100/125/150/200% (lebar CSS bersamaan), EN/BM, cerah/gelap, ED bersyarat/reset, dropdown/tarikh, tiada overflow. Tangkapan skrin: `.local-dev/phase4f6d/4f6d-en-desktop.png`, `4f6d-en-tablet.png`, `4f6d-en-mobile.png`, `4f6d-bm-desktop.png`, `4f6d-en-dark.png`.
- **Seterusnya:** **Phase 4F.6E — Patient Profile & Full Clinical Form Data Persistence Planning**, bermula dengan inventori medan demi medan dan reka bentuk storan; jangan mula automatik. **GO untuk 4F.6E (perancangan); HOLD untuk perubahan skema/persistence medan baharu 4F.6A–C.**

## 4F.6C Kemasan Seksyen 2–4 Borang Klinikal FMS (17 Disember 2026)

**IMPLEMENTED / UJIAN LULUS / GO untuk 4F.6D; HOLD persistence medan baharu.** Fasa terakhir selesai: **4F.6C**. Fail diubah: `templates/dashboard/modules/_clinical.html`, `dashboard/views.py` (whitelist `FMS_DURATION_ILLNESS`), `dashboard/tests.py`, `DEVELOPMENT_STATUS.md`, `docs/modules/01-clinical-service-delivery.md`; tangkapan skrin `.local-dev/phase4f6c/*.png`. Tiada perubahan model, migrasi, skor klinikal, HbA1c eligibility, CUSUM, PRI, justifikasi, pengecualian, kebenaran atau CTS.

### Struktur borang dan peraturan klinikal

- **Seksyen 3:** Primary Chronic Disease Monitored dikekalkan; Diabetes Type manual diganti medan terbitan (T2DM jika primary T2DM, selainnya Not specified) dengan hidden `dm_type` bagi keserasian `primary_diagnosis`. Year of DM Diagnosis dikekalkan; Age at Diagnosis = tahun diagnosis − tahun lahir. Duration of Illness dipulihkan (`Newly Diagnosed (<1 Year)`, `1–5 Years`, `More than 5–10 Years`, `More than 10 Years`), dicadangkan automatik daripada tahun diagnosis/encounter, manual dibenarkan jika tahun tidak diketahui; helper note memaparkan anggaran tempoh; nilai auto dikosongkan jika sempadan tidak sah.
- **Seksyen 2 — Lifestyle:** checkbox Obesity tidak lagi kelihatan (mapping `Obesity (BMI > 27.5)` dikekalkan daripada BMI); label Temporary Placement dibuang. Smoking History (Never/Current/Former/Not assessed) dengan Cigarettes per day, Years smoked, Pack Years = (cig/day ÷ 20) × years. Alcohol (Never/Current/Former/Not assessed) dengan standard drinks per drinking day, days/week 0–7, duration berasingan, average drinks/week = drinks × days, definisi 1 standard drink = 10 g alkohol tulen. Physical Activity (Sedentary/Light/Moderate/Vigorous/Not assessed) lalai Not assessed.
- **Seksyen 4 — Core Laboratory Profile:** HbA1c/LDL dikekalkan; BP kekal Seksyen 1; emoji hiasan dibuang daripada tajuk borang. Renal: Creatinine, eGFR, kategori auto G1/G2/G3a/G3b/G4/G5; tiada auto-tanda CKD. Urine: UACR/UPCR/Dipstick/Not Done (multi-select; Not Done eksklusif; tiada default Negative); klasifikasi UACR/UPCR mengikut unit mg/mmol atau mg/g; dipstick Negative/Trace/1+/2+/3+/4+. Liver: ALT, AST, Platelet, FIB-4 = (Age × AST) / (Platelet × √ALT); umur 35–64 (<1.3 Low, 1.3–2.67 Intermediate, >2.67 High), umur ≥65 (<2.0 Low, 2.0–2.67 Intermediate, >2.67 High), umur <35 papar nota had; input tidak sah dikosongkan; klasifikasi guna nilai tidak dibundar dan papar 2 perpuluhan; nota had klinikal disertakan. Age Seksyen 1 dikira pada tarikh encounter (fallback hari ini).
- **UI/UX:** input manual putih; medan terbitan guna gaya ungu cair `#faf8ff` (dark `rgb(35,26,61)`), `disabled tabindex="-1" aria-disabled="true"`, `pointer-events:none`; EN/BM, cerah/gelap, responsif 390px.
### Ujian, persistence dan handover

- **Ujian sebenar:** preflight `config.settings_test`; `manage.py check` tiada isu; `makemigrations --check --dry-run` tiada perubahan; **82/82 lulus dalam 4.142s** bagi `ClinicalProcedurePhase2Tests`, `KKMHba1cClinicalDeliveryTests`, `PatientPrivacyTests`, `test_fms_demo.DemoDataTests`, `test_clinical_persistence` (termasuk 3 ujian baharu). Pelayar `config.settings_mock` (127.0.0.1:8011, `dr_mail` sintetik): **97/97 semakan lulus** untuk sempadan tahun/tempoh, mod manual, derivasi jenis diabetes, Pack Years, minuman standard, input bersyarat, sempadan G1–G5, UACR/UPCR unit, FIB-4/ambang umur/input tidak sah, umur encounter, EN/BM, cerah/gelap, 390px tanpa overflow dan tiada ralat JS. Tangkapan skrin: `.local-dev/phase4f6c/4f6c-en-desktop-diagnosis.png`, `4f6c-en-desktop-lifestyle.png`, `4f6c-en-desktop-labs.png`, `4f6c-en-dark.png`, `4f6c-bm-desktop.png`, `4f6c-en-mobile.png`.
- **Keadaan DB/migrasi:** tiada migrasi baharu, perubahan skema atau sentuhan DB asal; DB mock sintetik dipulihkan kepada baseline (`auth_user=10`, `ProcedureLog=58`, `DocumentationLog=58`, `django_session=30`) dan proses sementara dihentikan.
- **Dipersist:** `duration_illness` (label baharu + legacy diterima), `dm_type` hidden → `primary_diagnosis`, `ckd_stage` hidden (G1–G5), hidden `Active Smoker`/`Obesity (BMI > 27.5)` → `comorbidities`. **Belum dipersist:** `dm_type_display`, `dm_diagnosis_year`, `dm_diagnosis_age`, `smoking_status`, `cigarettes_per_day`, `years_smoked`, `pack_years`, `alcohol_status`, `alcohol_standard_drinks_per_day`, `alcohol_drinking_days_per_week`, `alcohol_duration_years`, `alcohol_standard_drinks_per_week`, `physical_activity`, `urine_investigations`, `uacr_value`, `uacr_unit`, `uacr_classification`, `upcr_value`, `upcr_unit`, `upcr_classification`, `urine_dipstick_protein`, `alt_u_l`, `ast_u_l`, `platelet_count`, `fib4_value`, `fibrosis_risk_classification`, serta medan baharu 4F.6A/B (pulse, antropometri, komorbiditi baharu, CHD/PVD dll.). `urine_microalbumin` tidak lagi dihantar oleh borang baharu; model/legacy dikekalkan.
- **Isu/keputusan produk belum selesai:** skema persistence Patient Profile/full-form; definisi standard drink 10 g perlu disahkan jika dasar klinikal berbeza; `urine_microalbumin` legacy tidak dipetakan automatik kepada UACR/UPCR baharu.
- **Tugasan seterusnya (esok):** **Phase 4F.6D — Section 5: Annual Complication Screening & Organ Damage**. Selepas Seksyen 5: finalisasi Patient Profile dan data persistence, penerimaan akhir borang klinikal, kemudian Phase 4G. Jangan mula secara automatik. **GO untuk 4F.6D; HOLD hanya untuk persistence medan baharu.**

## Backlog 4D — P0 dahulu

Impak deployment belum disahkan. 4D.3A meliputi peranan dan skop pada laluan di atas.

| Prioriti dan lokasi | Tingkah laku dan risiko | Pembetulan minimum dan regresi |
|---|---|---|
| P0 4D.3B cts_view, operational_view, interpersonal_view | Guard pemilik asas tersedia. Dasar setiap tindakan, domain rekod lama dan pertukaran penempatan belum disahkan sepenuhnya | Uji pemilikan setiap objek, status dan peralihan dibenarkan, perubahan penempatan serta operasi serentak |
| P0 _build_patients_context V4132, _patients.html:27–48, clinical_view.html:109, V1624,5284 | Input mentah melalui GET, label lama dalam paparan, tooltip dan mesej | Carian tanpa identifier dalam URL, paparan token selamat, kekalkan padanan legacy secara dalaman. Uji sintetik pada URL, HTML, mesej, log dan payload carta |
| P0 staff_dashboard_view V5068,5250, privacy.py:69 | Penapis officer tersedia. Sign-off tidak mensyaratkan pending. Edit/delete prosedur belum ditemukan | Kekalkan ownership dan CSRF, hadkan peralihan keadaan. Uji staf lain, POST berulang, GET tanpa mutasi dan CSRF aktif. Tolak edit/delete tanpa hak jika laluan diperkenal |
| P1 _save_clinical_procedure V3652 dan _clinical.html:1556, V4317 | MRN, token dan 12 entri direktori boleh bercanggah. Risiko hashing semula atau gabungan lawatan salah | Padankan token stabil dalam skop pegawai. Uji lawatan ke-2, legacy, identifier kosong dan kes di luar 12 terbaru |
| P2 V3393,3408,3713 | Semakan nombor finite sahaja bagi HbA1c, tarikh masa depan dan pendua belum dikawal | Uji input hilang, pendua dan sempadan. Putuskan julat dan definisi pendua dahulu |

## Ujian bersasar

Pelan 4C. Lihat subset dilaksanakan dalam 4D.2. Ikut [preflight](../../PROJECT_CONTEXT.md#profil-tempatan-fasa-4c) dan gunakan data sintetik sahaja. Semua nama di bawah dalam [dashboard/tests.py](../../dashboard/tests.py). Batch terpilih tidak memanggil seeder. Jangan perluaskan kepada seluruh kelas HODDashboardDynamicDataTests kerana kaedah pada baris 4191 memanggil seeder. Semak semula import setiap kali. Klien Django tidak melaksanakan JS atau menjamin ujian CSRF sebenar.

| Batch dan liputan sedia ada | Regresi atau jurang yang perlu ditambah |
|---|---|
| A PatientPrivacyTests:137 dan ownership feedback:2226 | Matriks akses P0 di atas, dua staf dengan token sama, pengesahan dalam dan luar skop, tiada perubahan selepas ditolak |
| B ClinicalProcedurePhase2Tests:717, KKMHba1cClinicalDeliveryTests:3454 | Fixture borang semasa menggunakan profil CTS walaupun POST FMS. Tambah profil FMS sebenar, validasi BP, tarikh wajib, duplikasi, dua lawatan dan transaksi nota. Uji tiada kohort, baseline 7 dikecualikan, 10 hanya fallback, >10 mengatasi fallback. Hari 0 bukan susulan, hari 183 masih layak, 184 lewat. 11→9.8 berjaya, 11→10.5 gagal, kedua-duanya bagi dua pesakit → 50%. Beberapa bacaan → terendah mengikut kod. Tanpa susulan hari 183 → None, hari 184 → 0 |
| C CusumEngineTests:2871, ModuleScoreEngineTests:2310 | Lima kegagalan → 2.798 WATCH, sembilan → 5.037 ALERT, kejayaan berikut → 0. Bandingkan kohort Staf/HOD pada tarikh sama termasuk tarikh hadapan. Parameter ialah pencirian, validasi klinikal tertangguh |
| D ClinicalProcedurePhase2Tests:780–924 | Regresi CTS — render borang CTS sahaja, hantar prosedur sah, tolak LVEF luar julat, sejarah kekal, HOD sah boleh verify, akses lain ditolak. Dua berjaya daripada tiga verified → 66.7%. Asingkan lawatan FMS/CTS. Default berjaya dan penerimaan POST silang hanya pencirian kelemahan |
| E StaffCusumPerformanceCardTests:3346, HODAggregationAndPickerTests:3570 | Tambah assertion V3.2 melalui clinical_delivery, 1/4 → 25%, 4/4 → 100% walaupun pending. Radar None berjurang, 0 sah, provisional berlabel. 9/10 berskor → 90%, 10/10 → 100%. Purata klinikal 60 dan 80 dengan dua kosong → 70. HOD (1+2)/(2+3) → 60%. Semak visual berasingan |

Semua contoh ialah jangkaan matematik atau pencirian implementasi semasa. Perubahan metodologi memerlukan keputusan pemilik.

### Arahan calon A–E (NOT RUN)

Pilih satu batch sahaja mengikut kelulusan selepas preflight. Gunakan `$py` daripada PROJECT_CONTEXT.md dan direktori salinan bersih. Batch A hanya meliputi sebahagian kawalan akses. Batch E belum menguji keseluruhan dashboard.

```powershell
# A
& $py -E -s -B manage.py test dashboard.tests.PatientPrivacyTests dashboard.tests.HODFeedbackAcknowledgmentPhase2Tests.test_staff_cannot_acknowledge_another_staff_feedback --noinput --settings=config.settings_test

# B
& $py -E -s -B manage.py test dashboard.tests.ClinicalProcedurePhase2Tests.test_fms_persists_vitals_labs_and_clinical_outcome dashboard.tests.ClinicalProcedurePhase2Tests.test_fms_rejects_malformed_or_out_of_range_bp dashboard.tests.ClinicalProcedurePhase2Tests.test_fms_blank_optional_fields_become_null_or_empty dashboard.tests.KKMHba1cClinicalDeliveryTests --noinput --settings=config.settings_test

# C
& $py -E -s -B manage.py test dashboard.tests.CusumEngineTests dashboard.tests.ModuleScoreEngineTests --noinput --settings=config.settings_test

# D
& $py -E -s -B manage.py test dashboard.tests.ClinicalProcedurePhase2Tests.test_cts_persists_all_phase1_procedure_fields dashboard.tests.ClinicalProcedurePhase2Tests.test_cts_sets_fms_only_fields_to_none dashboard.tests.ClinicalProcedurePhase2Tests.test_comorbidities_are_whitelisted_with_none_as_empty --noinput --settings=config.settings_test

# E
& $py -E -s -B manage.py test dashboard.tests.StaffCusumPerformanceCardTests dashboard.tests.HODAggregationAndPickerTests --noinput --settings=config.settings_test
```
