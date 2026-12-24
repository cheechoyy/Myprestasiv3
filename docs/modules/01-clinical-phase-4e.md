# Fasa 4E — Clinical Service Delivery FMS

17 Disember 2026 · Mock tempatan · Staf `dr_mail` · HOD `dr_azlan`

## A. Penemuan fungsi

| Komponen | Tingkah laku asal | Dapatan sebenar | Status | Cadangan |
|---|---|---|---|---|
| [Ruang klinikal](../../phase4e-preview/entry.png) | Terus ke borang, lencana skor dan dua kiraan navigasi | 25 lawatan, 13 kumpulan pesakit. Tiada kad kohort agregat pada halaman staf | Disahkan | Kekalkan navigasi |
| [My Patients](../../phase4e-preview/patients.png) | 12 pintasan, trend dan bacaan HbA1c, BP, renal dan LDL terakhir yang tersedia | Kiraan lawatan kosong, carian MRN berbeza daripada NRIC gagal, token susulan dihash semula | Dibaiki | Pertimbang carian tanpa identifier dalam URL |
| [Susulan](../../phase4e-preview/followup.png) | Borang sama, sasaran automatik atau manual | Selepas dua rekod kini lawatan #3. MRN bercanggah ditolak dalam skop pegawai | Dibaiki | Bincang pengendalian pertukaran MRN |
| [Sejarah](../../phase4e-preview/history.png) | 30 terkini mengikut tarikh dan ID menurun | 25 baris, 0 disahkan, 25 menunggu. Tiada penapis, edit atau padam khusus | Disahkan | Carian sedia ada di My Patients |
| [HOD](../../phase4e-preview/hod.png) | Pengiraan berasingan boleh memasukkan tarikh masa hadapan | 12 layak, 12 dinilai, 2 berjaya, 10 gagal termasuk 4 lewat, 0 menunggu susulan. 1 kumpulan di luar kohort aktif | Dibaiki | Asingkan isyarat sejarah daripada status semasa |
| [Pengesahan](../../phase4e-preview/verification.png) | Panjang senarai terhad dianggap jumlah | 25 menunggu, 10 dipaparkan | Dibaiki | Bezakan status nota dan pengesahan kes |
| [Prestasi V3.2](../../phase4e-preview/performance.png) | Aktiviti bulanan dan hasil longitudinal | 3/4 lawatan = 75%, radar dan HOD 2/12 = 16.7%, ringkasan tunjang 44%. CUSUM semasa IN CONTROL walaupun pernah melepasi had | Disahkan | Kekalkan formula |

## B. Kamus input

P = `ProcedureLog`, D = `DocumentationLog`. Nama medan P sama dengan input kecuali dinyatakan. UI menandakan keperluan pelayar sahaja. Medan pilihan kosong lazimnya NULL atau senarai kosong.

| Medan | Tujuan, jenis dan validasi | Destinasi | Keperluan | Pengukuran |
|---|---|---|---|---|
| form_type, facility | skills_fms, pilihan klinik sah mengikut penempatan mock | P.clinical_domain, P.facility, P.officer daripada sesi | Wajib | Skop pegawai, CTS dikecualikan daripada HbA1c |
| procedure_date | Tarikh sah YYYY-MM-DD | P | Wajib | Bulan aktiviti, urutan dan tetingkap |
| patient_nric, patient_id | Teks NRIC dan MRN dinormalisasi, HMAC REF2. Token susulan disemak terhadap nota sendiri | P.patient_ref mengutamakan NRIC, D.patient_id mengutamakan MRN | Wajib UI, pelayan menyokong kes anonim | Kumpulan pesakit |
| patient_name, patient_dob | Nama teks, tarikh lahir | Tiada | Wajib UI | Tidak |
| patient_age, patient_age_group, patient_gender, patient_ethnic | Umur dan kumpulan terbitan, pilihan jantina dan etnik | Tiada | Automatik atau pilihan | Tidak |
| height_cm, weight_kg, calculated_bmi | UI 50–250 sela 0.5 dan 20–300 sela 0.1, BMI terbitan | Tiada | Pilihan | Tidak |
| procedure_name | T2DM, hipertensi, asma/COPD atau dislipidemia | P dan D.encounter_type | Wajib | Teks pengecualian |
| dm_type, duration_illness | Diagnosis teks hingga 200 aksara, pilihan tempoh | P.primary_diagnosis, P.duration_illness | Pilihan | Diagnosis untuk pengecualian |
| dm_diagnosis_date, dm_diagnosis_age | Tarikh dan umur terbitan | Tiada | Pilihan | Tidak |
| comorbidities | Senarai dibenarkan, buang pendua dan None | P | Pilihan | Pengecualian severe mental illness dan palliative |
| bp | SBP/DBP integer 50–300 dan 30–200, SBP > DBP | P.systolic_bp, P.diastolic_bp | Wajib | Sasaran lawatan sahaja |
| hba1c_percent, ldl_mmol_l | Nombor terhingga ≥0, sela 0.1 | P | Pilihan | HbA1c sahaja untuk kohort dan sasaran |
| serum_creatinine, egfr | 10–1500 sela 1, 1–200 sela 0.1 | P | Pilihan | Tidak |
| ckd_stage, urine_microalbumin, fatty_liver, ed_screening | Teks sehingga 30 aksara | P | Pilihan | Tidak |
| visual_acuity, fundus_result, foot_exam_risk, ecg_result, cxr_result | Teks sehingga 50 aksara | P | Pilihan | Tidak |
| fundus_date, foot_exam_date, ecg_date, cxr_date, fatty_liver_date, dietitian_referral_date | Tarikh sah YYYY-MM-DD | P | Pilihan | Tidak |
| is_followup_visit, target | Petunjuk UI 0/1, padanan pelayan, Yes/No atau automatik ketika susulan | P.target_achieved | Automatik, radio wajib ketika susulan UI | Sasaran lawatan berasingan |
| score | POST pilihan 0–100 tanpa kawalan FMS, lalai 100/75/85 bagi capai/gagal/belum dinilai | P.score | Pilihan | Skor lawatan sahaja |
| Pautan nota | Satu tiket pending setiap simpan, masa simpan memulakan SLA 4 jam | D.procedure, officer, encounter_at, completed_at, is_completed, is_ontime | Automatik | Dokumentasi sahaja |

## C. Aliran sebenar

1. [staff_dashboard_view → _save_clinical_procedure](../../dashboard/views.py) mengesahkan profil, fasiliti dan input. Transaksi menulis P + D. POST berulang masih membuat lawatan baharu. Sign-off pemilik merekod masa, kelewatan dan pencetus audit polisi.
2. [privacy.py](../../dashboard/privacy.py) menormalkan rujukan. `_build_patients_context` mengumpulkan lawatan pegawai ikut rujukan P, kemudian D atau kes. Garis masa terkini dahulu. Bacaan terkini boleh berbeza daripada bacaan terbaik. `_build_clinical_context` membekalkan sejarah.
3. [`_kkm_hba1c_result`](../../dashboard/services.py) mengambil lawatan bukan CTS hingga tarikh penilaian, ikut tarikh dan ID. Kecualikan T1DM, GDM, penyakit mental teruk dan paliatif berdasarkan teks. Tiada syarat positif T2DM atau pengesahan HOD. HbA1c pertama tersedia menjadi asas. Pilih asas ≥ ambang KPI berkonfigurasi `HBA1C_KPI_ELIGIBILITY_THRESHOLD` (lalai 12.0%; penanda aras khusus MyPrestasi, bukan ambang MOH asal). Kohort sandaran >7.0% hanya aktif jika `HBA1C_FALLBACK_COHORT_ENABLED=True` (lalai False).
4. Bacaan terendah hari 1–183 berjaya jika penurunan dibundarkan dua perpuluhan ≥1 mata peratusan atau susulan ≤7%. Tiada susulan sehingga hari 183 masih menunggu di luar penyebut. Selepas itu gagal. `get_module_scores` memberi 100 × berjaya/dinilai. Tiada penyebut memberi None, semua gagal memberi sifar.
5. `clinical_delivery` menghubungkan radar, Profile Insights, Score Summary dan Portfolio Readiness. `calculate_pri_score(strict_data_honesty=True)` mempuratakan skor tersedia dalam tunjang dengan pemberat 40/30/30. Roadmap mengira lawatan bulan semasa termasuk pendua. Konteks lama `cusum_pct` mempunyai nilai ganti sifar, tiada ikatan ditemui dalam templat V3.2.
6. [hod_access.py](../../dashboard/hod_access.py) mengehadkan pilihan. `cts_view` → `_compute_hba1c_cusum_surveillance` menggunakan kohort staf dan [bernoulli_cusum](../../dashboard/cusum.py) mengikut urutan asas. `_build_hod_module_scorecards` menggabungkan pembilang dan penyebut pegawai tanpa deduplikasi rentas staf.

## D. Pembetulan dilaksanakan

- [views.py](../../dashboard/views.py) menyelaraskan julat, ketepatan dan tarikh FMS, memadankan token penuh mengikut pemilik, menghalang konflik serta sign-off ulangan berturutan dan menggunakan kohort tunggal untuk HOD. Tiada perubahan persamaan CUSUM.
- [_clinical.html](../../templates/dashboard/modules/_clinical.html) dan [_patients.html](../../templates/dashboard/modules/_patients.html) membetulkan kiraan, jenis lawatan, label, bacaan sifar dan lebar mudah alih. Butang draf tanpa pengendali ditandakan tidak tersedia.
- [clinical_view.html](../../templates/dashboard/clinical_view.html) membezakan tiada data, penurunan bertanda, bilangan menunggu dan pencapaian daripada CUSUM. Garis lurus mengelakkan lengkung palsu di bawah sifar.
- [tests.py](../../dashboard/tests.py) menambah lima ujian regresi.

## E. Bukti pelaksanaan

| Senario | Jangkaan | Hasil | Status |
|---|---|---|---|
| Borang, fasiliti, tarikh, BP, angka, pilihan kosong | Simpan sah sahaja | Pemilik dan nota betul, input tidak sah ditolak | PASS |
| Carian, token, konflik dan staf lain | Tiada salah pautan | Satu rantaian 11 → 9 → 10.5, terakhir 10.5, terbaik 9. Staf lain terasing | PASS |
| Sejarah, duplikasi dan sign-off | Satu D setiap P | Empat POST termasuk ulangan menghasilkan 4 P dan 4 D, cap masa tandatangan kekal | PASS |
| HbA1c menurun, sama, meningkat, hilang, dikecualikan, hari 0/1/183/184 dan masa hadapan | Ikut kontrak sedia ada | Kohort HOD dan staf sepadan, None, 0 dan 100 dibezakan | PASS |
| Pengesahan, maklum balas, akses objek, PRI, agregasi dan regresi CTS terpilih | Kekal dalam skop | Lulus dalam memori | PASS |
| Chrome desktop EN cerah, HOD gelap, [staf BM gelap mudah alih](../../phase4e-preview/mobile.png) | Carta sebenar dan halaman muat | SVG trend, radar 16.7 dan 12 titik CUSUM. Lebar kandungan 375 px pada viewport 390 px | PASS |
| Plotly CDN 2.27.0, POST klinikal persisten, ujian serentak | Di luar semakan terkawal | CDN disekat, Plotly 3.3.1 tempatan disuntik dalam Chrome sahaja | NOT RUN |

## F. Cadangan UI selepas semakan

**KEEP** navigasi tiga paparan dan trend. **IMPROVE** konsistensi EN/BM, kontras tema gelap, label tarikh bacaan dan perbezaan sasaran lawatan berbanding kohort. **ADD** amaran pendua serta carian sejarah selepas persetujuan. **REMOVE** pertimbang menghapuskan paparan token berulang dan keperluan nama yang tidak disimpan selepas keputusan pemilik produk.

## G. Keputusan Fasa 4F

Perlukah T2DM positif dan kohort sandaran? Kekalkan bacaan pertama dan susulan terbaik atau pilih yang terkini? Siapa dalam penyebut dan adakah pengesahan perlu? Bagaimana mengelaskan lewat, belum lengkap dan bacaan tepat 7%? Apakah saiz sampel untuk tafsiran CUSUM, urutan hasil dan paparan amaran selepas reset? Bagaimana menyelaraskan skor lawatan, modul dan agregat rentas pegawai?

## H. Status

Semakan Django mock dan test lulus. 35/35 ujian bersasar lulus dalam SQLite memori. Chrome menggunakan satu alamat loopback port 8000. Rujukan dalam pratonton disamarkan. Tiada kiriman klinikal ke mock persisten. Skop fungsi 4E selesai untuk semakan pemilik produk. Kesahan klinikal, kesetaraan aset CDN dan keputusan 4F masih terbuka.
