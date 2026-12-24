# Kontrak ukuran MyPrestasi V3.2

**CURRENT IMPLEMENTATION · NOT RUNTIME VERIFIED** — Audit statik 4A–4C. Tiada perubahan formula diluluskan. Rujuk [kerangka rasmi](dashboard/performance_framework.py#L6), [Roadmap](dashboard/views.py#L6065) dan [get_module_scores](dashboard/services.py#L755). Padankan melalui `by_key` walaupun urutan servis berbeza.

## Takrif bersama

- Aktiviti direkodkan apabila `has_records` benar mengikut query modul, kadangkala termasuk sejarah terdahulu. Ketersediaan skor memerlukan nilai numerik termasuk 0 dan provisional. `None` menandakan tiada skor sah.
- Liputan data dalam Portfolio Readiness ialah bilangan modul berskor / 10 × 100. Tiada ukuran kelengkapan semua medan, saiz sampel atau peningkatan prestasi di sini. Peningkatan memerlukan perbandingan tempoh setara.
- Roadmap menggunakan min(100, round(100 × actual / target)). Polisi menggunakan kewujudan deklarasi. Tiada nota → unavailable, dikeluarkan daripada denominator sasaran. ≥100 reached, >0 hingga <100 progress, selebihnya zero. To Review termasuk belum reached, skor tiada, provisional atau pending. Reached boleh bertindih dengannya.
- Skor radar dihadkan 0–100, satu perpuluhan. Pengesahan ialah status rekod mengikut modul. Skor sementara (`is_provisional`) boleh digunakan sebelum data lengkap. Pending boleh bermaksud menunggu susulan. Profile Insights menyenaraikan modul berrekod yang tiada skor, provisional atau pending, dan memisahkan modul tanpa rekod ([views:6285](dashboard/views.py#L6285)).
- [PRI Staf](dashboard/services.py#L57) menggunakan purata dibundarkan bagi skor tersedia setiap tunjang termasuk provisional. Klinikal 40%, operasi 30%, interpersonal 30%, normalisasi semula bagi tunjang tersedia. Tiada tunjang → PRI 0 dengan No Data.

## Kamus 4–4–2

Nombor V dan S merujuk baris dashboard/views.py (aktiviti) dan dashboard/services.py (skor). Sasaran aktiviti ialah nilai kod. Status rasmi luaran belum disahkan.

| Modul dan kunci | Sumber dan sasaran Roadmap | Skor, syarat dan batas | V / S |
|---|---|---|---|
| **Clinical Excellence** | | | |
| 01 Clinical Service Delivery `clinical_delivery` | ProcedureLog, 4 lawatan/bulan termasuk pending | FMS % pesakit berjaya dalam kohort longitudinal 183 hari tanpa gate HOD. Lain % prosedur verified berjaya tahun semasa. [Butiran](docs/modules/01-clinical-service-delivery.md) | 6069 / 773 |
| 02 Knowledge & Competency `cpd` | CPDClaim, 50 mata/tahun selain rejected | 60% pencapaian mata (maks 50) + 40% liputan berwajaran domain teras. Hanya approved tahun semasa dengan domain sah. Pending sahaja tiada skor | 6076 / 332–450,877 |
| 03 Adherence to Policies & Protocols `policies` | PolicyDeclaration, 1 penghantaran/tahun | Deklarasi terkini mengikut year, 100 × jumlah nisbah PolicyItemResponse unik / 20. Tiada item → purata lima domain sementara. Tiada syarat verified | 6085 / 903 |
| 04 Documentation `documentation` | DocumentationLog, completed dan on-time / semua nota sepanjang masa | % nota lengkap sah ≤4 jam mengikut tahun encounter. Pending dikecualikan. Flag tracker menggunakan tempoh dibundarkan ketika sign-off | 6091 / 824 |
| **Interpersonal Excellence** | | | |
| 05 Patient Satisfaction `mypsq` | MyPSQFeedback, 10 respons/bulan | Purata tujuh item setiap respons, purata 90 hari / 5 × 100. Tiada gate HOD atau minimum sampel tambahan | 6113 / 1020 |
| 06 Psychometric `emotional_intelligence` | EmotionalReflection, 4 refleksi/bulan berlabel mingguan | Purata 365 hari bagi purata domain tersedia setiap refleksi kendiri, tanpa HOD. Domain separa → provisional. EI sahaja | 6120 / 1055 |
| 07 Teamwork & Collaboration `teamwork` | PeerKudos, 30 mata diterima sejak hari −365 tanpa had akhir | 100 × jumlah mata bukan negatif / 30, maks 100. Hari −364 hingga hari penilaian, tanpa HOD | 6127 / 1112 |
| 08 Training & Mentorship `mentorship` | MentorshipSession, 10 jam mentor sepanjang masa termasuk pending | 100 × jam mentor verified tahun semasa / 10. Pending sahaja tiada skor | 6135 / 1146 |
| **Operational** | | | |
| 09 Productivity `productivity` | ProductivityLog, 20 entri/bulan | 50 × EWMA terkini / 38.22, 30 hari, ID terakhir sehari, tanpa HOD. Hari tanpa log dilangkau | 6100 / 962,2466 |
| 10 Innovation `innovation` | InnovationProject, 20 final_points sepanjang masa | 100 × mata tahun penghantaran / 20 termasuk pending → provisional jika ada belum verified. Milestone hanya mata verified tahunan / 20, maks 100% | 6107 / 987,2073 |

## Backlog ukuran

| CONFIRMED CODE FINDING | PROPOSED IMPROVEMENT | PENDING METHODOLOGY DECISION |
|---|---|---|
| P1 Micro-audit 5/5 → maksimum 25% pada radar. Tahun default 2026. HOD menggunakan purata domain (V5306, S903, models:105). | Pisahkan sampel dan deklarasi penuh, uji pertukaran tahun | Denominator dan agregasi sampel |
| P1 Innovation dan mentorship berlabel tahunan mengira semua tahun. V4056 menerima mata asas, darab Lead 5, Substantial 1, Supporting 2, Minimal 0. | Selaraskan tempoh dan validasi input di pelayan | Wajaran peranan dan status pending |
| P1 EWMA bermula pada pemerhatian pertama, λ=0.30. LCL dalam kes/hari, konsultasi dalam minit. 38.22 kes/hari → skor 50. Dua definisi, yang terakhir efektif. | Jelaskan unit dan asingkan pemantauan produktiviti daripada penilaian burnout | Normalisasi, sasaran serta validasi had statistik |
| P1 CTS default berjaya, kohort HbA1c dan CUSUM HOD dikira berasingan | Lindungi CTS dan bandingkan kohort Staf/HOD | Outcome, kelayakan dan urutan CUSUM |
| P1 V6476 menetapkan skor operasi paparan minimum 88 selepas coaching, selepas PRI dikira. Perbandingan +2% dan +5% tetap. | Asingkan status coaching daripada skor terukur | Bukti peningkatan yang diterima |
| P3 Liputan 100% boleh wujud dengan sasaran belum dicapai. EI ialah proksi refleksi. Insights dinamik mengikut status modul. AURA memilih respons bertemplat (_modals_and_scripts.html:633). | Jelaskan label, tempoh dan sumber insight | Kelayakan skor sementara, instrumen psikometrik dan bukti personalisasi |
