# Konteks produk MyPrestasi v3

Gunakan dokumen ini apabila tugasan menyentuh perjalanan pengguna, pemilikan fungsi atau maksud metrik. Rujuk [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) untuk seni bina dan runtime serta [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md) untuk konvensyen visual.

## Hala tuju FMS dahulu

FMS ialah satu-satunya laluan pembangunan klinikal aktif. Pembangunan ciri CTS ditangguhkan dan laluan sedia ada dilindungi melalui regresi. Sokongan khusus PEDS, ONG dan bidang lain ditangguhkan. [Kerangka ukuran](PERFORMANCE_MEASUREMENT.md) dan [pelan fasa](DEVELOPMENT_STATUS.md) merekod keutamaan FMS hingga AURA.

Tiga peranan portal utama ialah Admin (`HPU_ADMIN`), `HOD` dan `STAFF`. `FACILITY`, `STATE` dan `NATIONAL` ialah skop HOD. FMS dan CTS ialah kepakaran. Kod turut mempunyai laluan audit `AUDITOR` sedia ada. Pembangunan harian menggunakan data sintetik melalui `config.settings_mock`.

## Perjalanan pengguna

| Pengguna | Perjalanan utama dan hasil |
| --- | --- |
| Pelawat | Buka `/` dan kenali tiga tonggak prestasi sebelum ke `/login/`. Navbar dan CTA hero menggunakan laluan log masuk yang sama. |
| Staf | Log masuk ke `/staff/` untuk merekod kerja dan membuka bahagian melalui `section` serta `subview`. Paparan prestasi dan sesi bimbingan membantu staf menyemak rekod, skor dan maklum balas. |
| Ketua Jabatan (HOD) | Log masuk ke `/hod-portal/`, tapis skop fasiliti, negeri atau kebangsaan, semak agregat sebelum melihat rekod staf dan pemberitahuan. Modul dan halaman insight memberi konteks tambahan. |
| Pentadbir HPU | Log masuk ke `/hpu-portal/` untuk mengurus akaun, peranan, skop serta penempatan pengguna. |
| Pesakit | Buka borang awam `/evaluate/<doctor_username>/` untuk memberi maklum balas MyPSQ kepada pengguna aktif yang disasarkan. |

Rujuk [laluan Django](config/urls.py), [views portal](dashboard/views.py) dan [sidebar Staf](templates/dashboard/components/_sidebar.html). Tingkah laku `/` untuk pengguna yang telah masuk berbeza daripada `/login/`: laluan akar memilih Staf apabila sesi bertanda Staf dan HOD untuk cabang lain, manakala log masuk mempunyai cabang HPU. `audit_dashboard` disebut dalam view log masuk tetapi laluan bernama itu tidak ditemui. Kedua-duanya titik semakan aliran akses, dengan keputusan runtime belum disahkan.

## Modul dan maksud data

| Bidang | Rekod dan hasil yang dipaparkan |
| --- | --- |
| Klinikal dan HbA1c | Prosedur, dokumentasi dan rujukan pesakit menyokong rekod kompetensi serta penilaian HbA1c. Rujukan pesakit melalui pseudonimisasi. CUSUM menjejaki isyarat berdasarkan urutan hasil dan boleh menyimpan snapshot serta episod. |
| Operasi | Produktiviti dan inisiatif inovasi masuk ke paparan operasi. EWMA merumus perubahan produktiviti sepanjang masa. |
| Interpersonal dan MyPSQ | Refleksi emosi, pengiktirafan rakan, bimbingan dan maklum balas pesakit menyokong paparan peribadi atau agregat mengikut peranan. MyPSQ mempunyai profil penilaian bergerak. |
| CPD dan prestasi | Tuntutan dan bukti sijil menyokong mata CPD dan trajektori. Servis mengira skor modul dan PRI, yang dipaparkan melalui kad, carta dan ringkasan. |

Borang dan penapis memasuki [views](dashboard/views.py), [model](dashboard/models.py) menyediakan rekod melalui ORM, dan [servis](dashboard/services.py) serta [enjin CUSUM](dashboard/cusum.py) membekalkan hasil kepada templat. Staf dan HOD berkongsi gaya portal dan konvensyen kad, jadual serta carta. Header, sidebar dan beberapa skrip mempunyai partial berasingan. HPU mempunyai susun atur sendiri.

**Status bukti.** Penyimpanan ORM dan pengiraan di atas dapat dijejaki dalam kod. Senarai klinik pada beberapa laluan HOD dan HPU merujuk `MOCK_KLINIK`. Landing menerangkan fungsi yang dapat dijejak dalam kod dengan ilustrasi sintetik. Provenans kandungan mock, akses merentas peranan dan hasil runtime masih perlu disahkan. Rujuk [templat landing](templates/dashboard/landing.html) dan [status baseline](DEVELOPMENT_STATUS.md).

## Kerangka landing awam

Kerangka pemilik produk menyediakan susunan penerangan sepuluh modul, berasingan daripada turutan dalam servis skor.

| Tonggak | Modul mengikut arah jam |
| --- | --- |
| Clinical Excellence | 01 Clinical Service Delivery, 02 Knowledge & Competency, 03 Adherence to Policies & Protocols, 04 Documentation |
| Interpersonal Excellence | 05 Patient Satisfaction, 06 Psychometric, 07 Teamwork & Collaboration, 08 Training & Mentorship |
| Operational | 09 Productivity, 10 Innovation |

Sembilan modul dapat dipadankan dengan aliran rekod atau pengiraan dalam [services.py](dashboard/services.py). Kod juga mempunyai refleksi dan pemarkahan EI yang berkaitan dengan Psychometric. Penilaian psikometrik khusus belum dapat disahkan. Segmen menunjukkan pengelasan, tanpa makna pemberat atau markah.

Coaching merujuk peraturan berdasarkan skor dan status CUSUM serta petunjuk seperti EWMA, MyPSQ dan profil kompetensi. Skrip AURA yang disemak memilih respons bertemplat mengikut kata kunci. Tiada sambungan model AI disahkan pada laluan tersebut. Stepper pembelajaran bertemplat dan pengakuan pelan melalui sesi wujud, manakala pembelajaran terperibadi, pelan generatif dan penghantaran amaran masa nyata belum disahkan. [Logik staf](dashboard/views.py#L6306) · [Skrip AURA](templates/dashboard/components/_modals_and_scripts.html#L634)
