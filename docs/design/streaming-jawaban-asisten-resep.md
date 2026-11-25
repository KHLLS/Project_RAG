# Desain — streaming jawaban asisten resep

Status: designed — gerbang desain untuk spec `docs/specs/streaming-jawaban-asisten-resep.md` (draft). Melengkapi `docs/design/session-memory-chat-ui.md` dan `docs/design/rag-chef-resep-indonesia.md`; tidak menggantikan keduanya.
Spec: `docs/specs/streaming-jawaban-asisten-resep.md` | Tanggal: 2026-11-25
Mockup: `docs/design/streaming-jawaban-asisten-resep.html` (mandiri, satu file, tanpa jaringan)
Pratinjau: `docs/design/streaming-jawaban-asisten-resep-1440.png`, `docs/design/streaming-jawaban-asisten-resep-390.png`

## Apa yang dilihat user, dan kenapa salah

User mengirim pertanyaan lalu menatap area yang tidak berubah selama 20–30 detik. Skeleton tiga batang menggambarkan tiga baris pendek, padahal jawaban akhirnya tiga paragraf; bentuknya berbohong dan tetap diam sementara gerbang input, retrieval, koki, dan gerbang output berjalan. Pemikiran koki sepanjang sekitar 2.200 karakter menunda teks pertama sampai 13–20 detik, jadi mematikan reasoning saja tidak cukup untuk menghilangkan keadaan "kosong".

Risiko yang lebih besar ada di sisi lain: bila teks model dipancarkan sebelum gerbang output selesai, REVIEW/BLOCK harus menarik potongan yang sudah terbaca — itu merusak kepercayaan lebih parah daripada menunggu. Karena itu desain ini hanya menampilkan aktivitas sampai gerbang selesai, lalu menampilkan teks yang sudah disetujui secara bertahap.

## Keputusan — satu baris alasan per keputusan

| Keputusan | Alasan |
|---|---|
| State `progres` menggantikan skeleton segera setelah kirim; label "Saya sedang mencari resep dan menyiapkan jawabannya…" + tiga titik hijau 6px. | Skeleton menggambarkan bentuk jawaban yang salah dan tetap kosong lebih lama dari sabar pengguna. |
| Tidak ada progress bar persentase atau estimasi detik. | Pipeline tidak mengirim persentase; angka yang dikarang lebih buruk daripada diam yang jujur. |
| Label progres tunggal dipakai untuk seluruh masa tunggu; tidak ada sub-tahap yang berganti-ganti. | UI tidak menerima sinyal tahap, jadi mengganti label berarti mengarang keadaan. |
| Satu bubble koki dipakai dari progres → menulis → selesai; isinya di-update, bukan diganti elemen. | Kartu resep tidak berpindah tempat dan thread tidak melompat saat status berubah. |
| Teks yang ditampilkan adalah `Answer.answer` yang sudah lolos gerbang output, dipotong per segmen tampilan 3–8 kata atau sampai tanda baca. | Gerbang tetap menjadi satu-satunya pintu; potongan ini bukan token gateway. |
| Jeda 120 ms per segmen di mockup; rentang 60–120 ms di implementasi, total untuk 200 kata di bawah 2 detik. | Cukup terasa sebagai penulisan tanpa mengubah jawaban menjadi tontonan yang lambat. |
| Caret 2px × 1em warna `accent`, inline di ujung paragraf terakhir, berkedip `steps(1,end)` 1 detik, dihapus setelah segmen terakhir. | Indikator "sedang menulis" tanpa emoji, teks tambahan, atau elemen yang menggeser baris. |
| Autoscroll dikunci sekali saat menulis dimulai bila posisi awal ≤24px (`--s6`) dari dasar thread, lalu mengikuti setiap segmen tanpa mengukur ulang. | Mengukur ulang per segmen membuat scroll berhenti setelah satu baris baru menambah tinggi lebih dari ambang. |
| Bila posisi awal lebih tinggi dari 24px, tidak ada autoscroll sampai giliran berikutnya. | Memaksa scroll mengambil alih pembacaan pengguna yang sedang meninjau jawaban sebelumnya. |
| Di ≤820px thread ber-high auto dan `scrollTop` tidak diset; halaman yang digulir. | Aturan tinggi tetap sudah dimatikan pada ponsel, jadi menggulir thread tidak ada artinya. |
| REVIEW dan BLOCK mengganti seluruh isi progres dengan `notice.guard` memakai copy standar yang sama persis. | Satu gerbang, satu penolakan; pengguna tidak boleh menebak aturan dari beda copy. |
| `Answer.answer` tidak pernah ditulis ke DOM pada cabang REVIEW/BLOCK, walau sebagian kalimat terlihat aman. | Tidak ada potongan yang perlu ditarik kembali setelah pengguna sempat membacanya. |
| Selesai: `source`/kartu resep ditambahkan sebagai anak terakhir bubble yang sama setelah caret dihapus. | Posisi sumber stabil; tidak ada bubble baru yang menggeser riwayat. |
| Error, kosong, nol hasil, dan klarifikasi memakai komponen serta copy lama apa adanya. | Regresi enam keadaan lama harus nol; hanya keadaan memuat yang berubah. |
| Retry masuk ke progres, bukan ke skeleton. | Skenario gagal memakai jalur yang sama dengan pengiriman pertama. |
| Bubble menulis memakai `aria-busy="true"`; satu pengumuman `role="status"` di luar teks: "Jawaban sedang ditulis." lalu "Jawaban selesai."; caret `aria-hidden`. | `aria-live` pada tiap potongan membuat pembaca layar membaca setiap kata berulang kali. |
| Teks model ditulis dengan `textContent`, bukan `innerHTML`. | Jawaban dari koleksi tidak boleh menjadi vektor injeksi markup. |
| `prefers-reduced-motion: reduce` membuat titik dan caret statis. | Animasi tidak boleh menjadi satu-satunya isyarat bahwa sistem masih bekerja. |
| Tanpa warna, font, radius, dependency, atau token baru. | Seluruh keadaan baru bisa memakai palet dan skala yang sudah terukur di repo. |

## Alur

```
idle --Kirim / chip--> progress --gerbang PASS--> streaming --segmen habis--> idle
                          |--REVIEW / BLOCK--> guardrail --> idle
                          |--0 hasil--------> empty --> idle
                          |--exception------> error --Coba lagi--> progress
```

`answer()` dipanggil tepat sekali per giliran, saat status masuk `progress`. Seam mengembalikan teks final yang bisa diiterasi untuk tampilan — bukan iterator mentah dari gateway. Rerun Streamlit setelahnya hanya menggambar ulang dari session state. Teks pemikiran tidak pernah menjadi bagian dari alur ini.

## Hierarki

1. Paling menonjol: jawaban di thread — satu bubble yang berubah dari progres ke teks bertahap ke teks selesai.
2. Kedua: bilah "Sedang dibahas" tepat di atas thread, tidak berubah saat progres maupun menulis.
3. Ketiga: composer — kolom teks dan satu aksi `Kirim`.
4. Paling sunyi: sidebar, asal resep, chip saran, footnote, dan kontrol pratinjau di mockup.

Satu primary action per keadaan: `Kirim`, `Coba lagi`, atau pilih saran. Progres dan menulis tidak punya tombol; tombol berhenti membuat jawaban memang di luar scope spec.

## Token — semuanya sudah ada

| Peran | Token | Nilai | Kontras terukur | Pemakaian baru |
|---|---|---|---|---|
| Latar bubble | `surface` | `#FFFFFF` | — | Progres, menulis, selesai memakai bubble yang sama |
| Label progres | `muted` di `surface` | `#575247` | 7,77:1 | Kalimat progres 16px |
| Titik progres | `accent` di `surface` | `#2E6B4E` | 6,31:1 | Tiga titik 6px, jarak 8px (`--s2`) |
| Caret | `accent` di `surface` | `#2E6B4E` | 6,31:1 | Batang 2px × 1em di ujung teks |
| Panel guardrail | `guard-ink` di `guard-soft` | `#5A4210` / `#F7EFDC` | 8,25:1 | REVIEW dan BLOCK |
| Panel error | `ink` di `danger-soft` | `#24211C` / `#F8E9E5` | 13,58:1 | Gagal, tetap seperti lama |

Terukur dengan `scripts/contrast.py` dari skill `design-taste`; pasangan terburuk 6,31:1, semuanya lolos WCAG AA untuk body. Tipografi memakai stack yang ada: label 16px/1,55, leading caret mengikuti 1em, answer-lead 18px/1,5. Spasi memakai `--s2`, `--s3`, `--s4`, `--s6`; lebar 2px dan titik 6px adalah ukuran komponen, bukan spasi. `vertical-align:-.14em` pada caret adalah alignment tipografi, bukan angka skala.

## Matriks state

| State | Pemicu | Yang dilihat user | Perilaku sistem | Pemulihan |
|---|---|---|---|---|
| Kosong | Buka app / Percakapan baru | Sapaan + tiga saran; tanpa indikator | Belum ada `answer()` | Chip atau ketik |
| Progres | Kirim / Coba lagi | Bubble koki ber-label + tiga titik; `aria-busy=true` | Satu `answer()`; belum ada teks model di DOM | Otomatis → menulis / guardrail / empty / error |
| Menulis | Gerbang output PASS | Potongan teks bertambah, caret di akhir, sumber belum ada | Satu bubble di-update; autoscroll terkunci bila awalnya di bawah | Otomatis → selesai |
| Selesai | Segmen habis | Teks lengkap, caret hilang, `"Masih merujuk: …"` di bawahnya | `aria-busy=false`; kartu jadi anak terakhir bubble yang sama | Pertanyaan lanjutan |
| Guardrail REVIEW | Gerbang output REVIEW | Satu panel pasir hangat berisi copy standar | Nol potongan jawaban, nol dot, nol caret | Ajukan pertanyaan resep lain |
| Guardrail BLOCK | Gerbang output BLOCK | Panel dan copy identik dengan REVIEW | `Answer.answer` tidak ditulis ke DOM | Ajukan pertanyaan resep lain |
| Error | Exception retrieval / LLM | Panel terbaca + `Coba lagi` | Prompt dan riwayat identik; tanpa stack trace | `Coba lagi` → progres |
| Kosong (nol hasil) | `retrieve` 0 resep | Kalimat "belum menemukan" + chip saran | Konteks lama tidak dihapus | Chip saran |
| Klarifikasi | "Bantu saya pilih resep" | Bubble berisi empat kriteria, tanpa kartu sumber | Tetap memakai jalur progres → menulis → selesai | Jawab salah satu kriteria |
| Tepi — riwayat panjang | Banyak giliran / judul panjang | Thread scroll internal; caret tidak mendorong bubble ke luar layar | Autoscroll hanya bila awal ≤24px dari dasar; tanpa daftar koleksi | `Percakapan baru` |

## Catatan perilaku untuk engineer

1. Tambahkan status `progress` dan `streaming` di mesin state; `resolve()` hanya boleh berjalan sekali dari `progress`, dan `answer()` tetap satu panggilan per giliran.
2. Simpan teks final yang sudah lolos gerbang di session state sebagai sumber segmen; jangan meneruskan iterator gateway ke lapisan tampilan.
3. Render teks dengan `textContent`. Jangan pernah memasukkan `Answer.answer` ke `innerHTML`, terutama saat memotong per segmen.
4. Cabang REVIEW/BLOCK harus lebih awal dari pemotongan segmen. Render panel standar dan pastikan tidak ada satu pun potongan teks model yang pernah masuk ke thread.
5. Kunci autoscroll sekali saat `streaming` dimulai: hitung jarak ke dasar thread sebelum mengganti isi, lalu `scrollTop = scrollHeight` setelah setiap segmen jika jarak awal ≤24px. Jangan mengukur ulang tiap segmen.
6. Pertahankan `st.container(key="thread", border=False, autoscroll=True, height=322)` dan CSS `height:calc(100vh - 322px)!important`. Angka 322 adalah penghasil `pixelHeight`, bukan tinggi visual.
7. Di ≤820px jangan menyetel `scrollTop`; thread tumbuh dan halaman yang digulir. Uji caretnya tetap berada di akhir baris, bukan mengambang.
8. Pengumuman pembaca layar cukup dua kali per giliran. Jangan menaruh `aria-live` pada paragraf yang terus bertambah.
9. `prefers-reduced-motion` harus membuat titik dan caret statis; status tetap terbaca dari label dan `aria-busy`.
10. Fokus keyboard: Tab dari tab state → kontrol pratinjau → textarea → `Kirim`, outline `3px solid accent`, offset `2px`. Jangan membungkus `st.chat_input` dengan HTML yang memotong fokus.
11. Tanpa dependency UI baru; `st.html`, `st.container`, `st.chat_input`, dan `st.button` sudah cukup.

## Verifikasi mockup (browser nyata, bukan perkiraan)

File `docs/design/streaming-jawaban-asisten-resep.html` dibuka langsung; 10 state bisa dipilih. `Kirim` dan `Coba lagi` memutar urutan penuh progres → 9 segmen → selesai. Diukur dengan CDP:

- 1440×900: thread `clientHeight` **578px**; `scrollWidth` **1425 < 1440** di semua state; label terender 16px `rgb(87,82,71)`; tiga titik masing-masing **6×6px** `rgb(46,107,78)` dengan animasi `dot`.
- Caret terender **2×18px**, `rgb(46,107,78)`, animasi `caret`; saat selesai caret hilang dan `aria-busy` turun ke `false`, sumber terbaca "Masih merujuk: Rendang Daging Sapi".
- Posisi bubble di dokumen stabil: `offsetTop` **682px** saat menulis dan **683px** saat selesai; `offsetLeft` **421px** di keduanya. Sumber ditambahkan di bubble yang sama, bukan bubble baru.
- Autoscroll pada state tepi: posisi awal di bawah (`scrollTop 628 = maks`), mengikuti segmen ke-3 (`655 = maks`) dan ke akhir (`729 = maks`). Saat "tahan guliran" dicentang, `scrollTop` tetap **0** walaupun maks **729px** — tidak ada lompatan.
- REVIEW dan BLOCK: tidak ada titik, tidak ada caret, dan teks thread tidak memuat potongan jawaban; copy kedua state identik. `reasoning_content` tidak ditemukan di `document.body.innerHTML` mockup.
- 390×844: `scrollWidth = innerWidth = 390`, caret tetap 2×18px, avatar 32px, bubble 282px, composer bertumpuk dengan tombol 48px, chip 44px; tidak ada scroll horizontal.
- Tab sungguhan lewat CDP mendarat di tab state dengan outline `3px solid rgb(46,107,78)`, offset `2px`.
- Kontras terburuk **6,31:1** (putih di `accent`); semua pasangan di atas lolos AA untuk body.

NEEDS: frontend Terapkan kelima keadaan dan kontrak di atas pada `ui/app.py`, `ui/state.py`, dan `ui/styles.py`: state `progress`/`streaming`, bubble tunggal, segmen tampilan dari teks yang sudah lolos guardrail, caret, dan autoscroll terkunci sekali. Acuan visual `docs/design/streaming-jawaban-asisten-resep.html`, token `docs/design/rag-chef-resep-indonesia.md`, keadaan `docs/specs/streaming-jawaban-asisten-resep.md`. Jangan mulai sebelum gerbang lead/reviewer selesai.
