# Rujukan reka bentuk MyPrestasi v3

## 1. Corak semasa berdasarkan kod

| Aspek | Pemerhatian |
| --- | --- |
| Warna | Landing menggunakan CSS variables setempat. Permukaan lembut `#f3edff`, aksen `#8b5cf6`, warna jenama `#6d3ec4`, varian gelap `#5528a6` dan teks atau latar pekat `#150a35`. Putih dan slate menjadi neutral layout awam. HPU mempunyai skala sendiri termasuk `#e11d48` dan `#9f1239`. |
| Tipografi dan identiti | Inter dengan fallback sans-serif. Landing memuat berat 300-900, manakala Staf, HOD dan HPU memuat 400-900. Navbar awam menggandingkan Jata Negara daripada URL luar dengan logo MyPrestasi setempat. Hero menggunakan latar yang turut digunakan oleh login. |
| Layout dan spacing | Landing menggunakan navbar sticky sepenuh lebar dan gutter fluid. Shell biasa maksimum `96rem`, seksyen visual `116rem` dan perenggan mempunyai had bacaan tersendiri. Rajah dan panel berada bersebelahan di desktop, kemudian bertindan pada skrin sempit. Portal Staf dan HOD menggunakan sidebar, header dan grid kad melalui `style.css`. Terdapat breakpoint CSS pada 768px dan beberapa saiz tablet serta desktop. |
| Komponen dan interaksi | Landing menggunakan CTA dan kad berpenjuru bulat serta animasi masuk viewport yang dimainkan sekali. Rajah SVG mempunyai sepuluh segmen dan tiga sektor dalaman penuh. Nama modul muncul mengikut lebar komponen; direktori native menyimpan senarai lengkap. Hover dan fokus memberi pratonton, klik atau sentuhan menetapkan pilihan, dan fokus papan kekunci mengikuti bentuk sektor. Portal menggunakan senarai navigasi, kad skor, jadual staf, borang Django ber-CSRF dan modal. Sidebar Staf/HOD mempunyai butang dengan `aria-controls` dan `aria-expanded`. Sidebar HPU berkembang semasa hover. |
| Carta dan tema | Staf dan HOD memuat Plotly.js 2.27.0. Tema menggunakan kelas `dark`, pilihan sesi dan skrip `localStorage` setempat. Partial HOD melaras palet gelap, termasuk latar `#1f1a30`, permukaan `#2a2340` dan aksen `#b794ff`. Landing mempunyai variasi seksyen cerah dan gelap dalam layout yang sama. Kesetaraan tema HPU belum disahkan. |
| Stack frontend | Django templates, CSS setempat dan JS sebaris. Landing menggunakan `static/css/landing.css`, SVG sebaris dan `static/js/landing.js`. Login menggunakan `static/css/login.css`, SVG sebaris dan `static/js/login.js`. HPU menggunakan Tailwind melalui CDN. Staf dan HOD berkongsi `style.css` tetapi mengekalkan partial dan penindihan portal sendiri. |

Sumber kod: [landing](templates/dashboard/landing.html), [login](templates/dashboard/login.html), [CSS portal](static/css/style.css), [Staf](templates/dashboard/staff_dashboard.html), [HOD](templates/dashboard/hod_dashboard.html), [tema HOD](templates/dashboard/components/_hod_theme.html) dan [HPU](templates/dashboard/hpu_dashboard.html). Aset utama: [logo MyPrestasi](static/images/myprestasi-logo-nobg.png) dan [latar landing/login](static/images/login-bg.jpg).

## 2. Standard yang dicadangkan

- Untuk landing, kekalkan asas ungu dan Inter. Gunakan peranan warna yang jelas untuk tindakan, teks, permukaan dan status. Gunakan variasi sedia ada apabila sesuai, dan semak kontras untuk setiap pasangan warna serta keadaan fokus.
- Sebut nilai kepada audiens dengan jelas, gunakan satu CTA login utama dan pastikan salinan menerangkan destinasi. Semak bahasa kandungan dengan atribut `lang`. Nyatakan kandungan contoh dan sahkan dakwaan sebelum menggunakannya sebagai metrik aktif.
- Utamakan aliran mudah alih, lebar bacaan yang konsisten, landmark semantik, fokus keyboard yang kelihatan, label input serta tajuk jadual. Pastikan kandungan yang penting boleh dibaca dengan JS tidak aktif atau ketika animasi dimatikan.
- Gunakan partial dan aturan CSS sedia ada yang sesuai. Pastikan carta mempunyai label atau ringkasan teks, dan gabungkan isyarat warna dengan perkataan atau bentuk. Semak tema cerah dan gelap di portal yang terjejas. Kekalkan URL, filter, nama medan, CSRF, ID skrip dan konteks templat.

## Pemilihan bahasa

- Halaman awam menggunakan pemilih padat EN | BM. Landing menggunakan varian cerah, manakala autentikasi menggunakan varian gelap.
- Portal berautentikasi meletakkan pemilihan bahasa dalam System Settings sahaja apabila Save Preferences menyokongnya.
- Pemilihan awam dan System Settings menggunakan pilihan bahasa dalam sesi Django yang sama.

## Autentikasi awam

Login membawa palet ungu dan aset hero landing ke latar sepenuh halaman. Letakkan borang di atas kad putih dengan fokus ungu yang jelas, dan hadkan permukaan lut cahaya kepada ilustrasi. Pada skrin sempit, borang didahulukan sebelum carousel. Carousel menyediakan kawalan manual dan reduced motion. Tanpa JavaScript, cerita pertama dan borang kekal tersedia.

Pendaftaran dan pemulihan kata laluan menggunakan asas visual login melalui templat autentikasi bersama, `static/css/account.css` dan pemilih bahasa sedia ada. Pendaftaran menggabungkan cerita onboarding dan borang responsif. Langkah pemulihan menggunakan satu kad dengan keadaan permintaan, pengesahan, pautan tidak sah dan selesai.

## Performance Staf

Pada desktop, hanya garis masa Roadmap ditatal dalam panel. Kekalkan ringkasan, penapis, pilihan paparan dan kesediaan portfolio di luar kawasan tatal. Letakkan Profile Insights dalam kad Holistic Benchmark selepas senarai skor, pencapaian inovasi di bawah CUSUM dan ringkasan EWMA selebar halaman di bawah grid utama. Gunakan tatal halaman biasa pada ruang sempit atau pendek.

Susun Roadmap, radar bersama Profile Insights, dan Score Summary bersama CUSUM dalam tiga lajur mengikut lebar ruang selepas sidebar. Pada ruang sempit, susun semula kepada dua atau satu lajur. Gunakan kunci modul untuk menghubungkan kad dan radar 4–4–2. Warna nod menunjukkan kemajuan aktiviti. Gradien radar menunjukkan skor 0–100. Bezakan sifar, data tiada dan skor sementara melalui teks. Sediakan senarai skor, kawalan papan kekunci dan sokongan pengurangan gerakan.

## 3. Pengesahan visual yang masih diperlukan

- Landing menggunakan `lang="en"`, satu landmark `main` dan pautan langkau. Kandungan tersedia dalam markup dan gerakan dikawal melalui `prefers-reduced-motion`. Semak paparan tanpa JavaScript, label SVG, papan kekunci dan sentuhan pada saiz mudah alih serta ketika zoom. Pratonton berkongsi ruang grid supaya tinggi panel mengambil kira teks terpanjang tanpa memotongnya.
- Uji aliran fokus, kontras teks di atas hero, susunan kad pada skrin sempit, zum, serta kegunaan sidebar HPU dengan sentuhan dan papan kekunci. Semak mod cerah/gelap, keadaan kosong, label dan kebolehbacaan carta apabila CDN tersedia atau gagal.
- Pemerhatian ini berdasarkan kod. Semakan pelayar, tangkapan skrin dan keputusan kontras masih belum dibuat.
