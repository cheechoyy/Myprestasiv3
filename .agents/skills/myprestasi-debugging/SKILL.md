---
name: myprestasi-debugging
description: Diagnosis simptom, traceback atau regresi MyPrestasi yang dilaporkan pada routing Django, borang, template, CSS, JavaScript, carta atau keserasian runtime.
---

# Debugging MyPrestasi

1. Kenal pasti simptom, peranan, URL, seksyen atau filter, jangkaan dan mesej ralat. Petik bahagian traceback yang relevan selepas menyingkirkan data sensitif. Bezakan pemerhatian daripada hipotesis.
2. Jejaki laluan sempit. Untuk redirect, semak nama URL, sesi dan peranan. Untuk templat, ikut view, partial dan nama pemboleh ubah. Untuk CSS atau JS, semak pemilih, ID, keadaan tema dan masa skrip dijalankan. Untuk Plotly, semak payload, versi CDN, saiz bekas dan hasil render. Untuk isu stack, baca bahagian runtime dalam [PROJECT_CONTEXT.md](../../../PROJECT_CONTEXT.md).
3. Sahkan punca menggunakan bukti paling kecil yang ada. Semak laluan panggilan dan liputan sedia ada sebelum pembetulan minimum. Jika reproduksi belum diluluskan atau pengasingan belum tersedia, rekod hipotesis dan semakan calon yang menggunakan data sintetik. Rujuk [DEVELOPMENT_STATUS.md](../../../DEVELOPMENT_STATUS.md).

Patuhi [AGENTS.md](../../../AGENTS.md). Elakkan memindahkan traceback, input atau rekod sebenar ke log atau contoh.

**Penerimaan.** Bukti, punca yang disahkan atau hipotesis, skop pembetulan, dan hasil pengesahan dilaporkan dengan jelas.
