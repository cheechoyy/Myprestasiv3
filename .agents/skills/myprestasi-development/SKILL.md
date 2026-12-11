---
name: myprestasi-development
description: Laksana atau semak perubahan terancang pada fungsi Django MyPrestasi, termasuk aliran borang, rekod domain, peraturan pemarkahan dan integrasi view dengan templat.
---

# Pembangunan MyPrestasi

1. Jejaki satu aliran daripada laluan dan view ke model, servis atau partial yang berkaitan. Dalam `dashboard/views.py`, hadkan carian kepada fungsi, nilai `section`, `subview` atau `form_type` yang terlibat. Baca [PROJECT_CONTEXT.md](../../../PROJECT_CONTEXT.md) atau [PRODUCT_CONTEXT.md](../../../PRODUCT_CONTEXT.md) apabila titik masuk atau maksud produk belum jelas.
2. Kekalkan kontrak peranan, skop fasiliti, negeri atau nasional, dan bentuk konteks templat. Semak data lama, rekod kosong, skor provisional dan sumber mock jika perubahan menyentuh analitik. Gunakan logik servis sedia ada untuk CPD, PRI, HbA1c, CUSUM dan EWMA apabila berkaitan.
3. Semak diff dan pemanggil bagi kesan sampingan. Periksa validasi input, medan POST, penyimpanan dan laluan pulang yang terlibat. Petakan ujian dalam `dashboard/tests.py` dan rujuk [DEVELOPMENT_STATUS.md](../../../DEVELOPMENT_STATUS.md) sebelum menilai kesiapsiagaan ujian.

Patuhi [AGENTS.md](../../../AGENTS.md). Kelulusan runtime dan ujian kekal tertakluk pada sempadan projek.

**Penerimaan.** Laluan fungsi dan kontrak yang terjejas diterangkan, logik klinikal serta pemarkahan dikekalkan mengikut skop, dan semakan yang benar-benar dibuat dilaporkan.
