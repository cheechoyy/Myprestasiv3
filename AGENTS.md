# Arahan Codex untuk MyPrestasi v3

- Gunakan Bahasa Melayu untuk komunikasi dan laporan.
- Kekalkan skop tugasan. Buat perubahan minimum yang menyelesaikan objektif dan biarkan fungsi yang tidak berkaitan.
- Jalankan `git --no-optional-locks status --short --branch` sebelum dan selepas setiap tugasan. Pelihara semua perubahan pengguna yang sedia ada.
- Lindungi data staf, pesakit dan klinikal serta kelayakan akses. Jangan buka fail rahsia atau baca, paparkan atau salin nilai rahsia. Gunakan data sintetik untuk kerja pembangunan dan pengujian.
- Jangan akses production atau pangkalan data sebenar tanpa kelulusan eksplisit. Jangan jalankan seeder, migrasi atau operasi destruktif terhadap data sebenar.
- Dapatkan kelulusan eksplisit sebelum memasang dependencies, menaik taraf framework atau menukar runtime.
- Utamakan FMS dan lindungi regresi CTS. Docker/VM pilihan untuk kerja tempatan. Ikut [preflight tempatan](PROJECT_CONTEXT.md#profil-tempatan-fasa-4c) sebelum pelaksanaan. Gunakan `config.settings_mock` untuk pembangunan sintetik dan `config.settings_test` untuk ujian. Jangan salin database asal, gunakan kelayakan production, hantar e-mel sebenar atau hubungi perkhidmatan klinikal luar.
- Jalankan Django system check dan ujian hanya selepas pengasingan persekitaran disahkan dan pelaksanaannya diluluskan secara eksplisit. Sahkan modul settings, sasaran database, storan media dan akses perkhidmatan luar. Arahan ujian berstatus cadangan masih perlu disahkan.
- Jangan commit, push, merge, fetch, checkout, stash atau deploy tanpa kelulusan eksplisit.
- Bezakan fakta yang disahkan, inferens dan perkara yang belum disahkan. Nyatakan pemeriksaan atau ujian yang benar-benar dijalankan.
- Baca [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) apabila tugasan memerlukan konteks teknikal. Jejaki bahagian yang relevan kepada kod sebelum membuat perubahan.
