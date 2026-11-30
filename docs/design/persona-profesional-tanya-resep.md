# Desain — persona profesional Tanya Resep

Status: designed — gerbang desain untuk spec `docs/specs/persona-profesional-tanya-resep.md`. Melengkapi `docs/design/rag-chef-resep-indonesia.md` dan `docs/design/tanya-resep-penemuan.md`; tidak menggantinya.
Tanggal: 2026-11-25
Mockup: `docs/design/persona-profesional-tanya-resep.html` (mandiri, satu file, tanpa jaringan)
Pratinjau: `docs/design/persona-profesional-tanya-resep-1440.png`, `docs/design/persona-profesional-tanya-resep-390.png`

## Dua OPEN spec ditutup di sini

1. Label persona lama → **"Asisten Resep"** di header dan deskripsi (lihat spec:34). Alasan: label lama membawa register akrab yang bertentangan dengan persona baru; ini keputusan `uiux` yang diminta spec. Jalur koreksi: bila pemilik mempertahankan label lama, yang berubah hanya sapaan — seluruh copy di bawah tetap berlaku.
2. Contoh pertanyaan ikut disunting. Alasan: satu permukaan yang masih memakai register lama membuat pengguna melihat dua gaya dalam satu percakapan.

## Arah dan hierarki

Perubahan ini adalah **perubahan copy, bukan layout**. Yang paling menonjol tetap isi jawaban; identitas asisten tetap paling sunyi. Tidak ada emoji, ilustrasi, warna, komponen, atau format bilah/kartu resep baru. Semua pernyataan memakai "saya" untuk asisten dan "Anda" untuk pengguna. Asisten tidak menyatakan satu resep paling pas sebelum kriteria disebut; ia meminta detail lalu menjanjikan pencarian berdasarkan detail itu.

## Alur (delta)

```
sebelumnya: sapaan akrab + penawaran memilih "yang paling pas" sebelum kriteria
sekarang:   pertanyaan "bantu saya pilih resep" (tanpa kriteria)
            → balasan 4 butir: belum bisa merekomendasikan → minta detail
              → tidak menebak → janji mencari setelah detail ada
            → setelah detail: retrieval + guardrail seperti biasa
            → jawaban grounded / penemuan prosa / standar penolakan seperti semula
```

Aturan klarifikasi untuk variasi berbasis niat hidup di prompt koki. Permintaan pilih tanpa kriteria (termasuk parafrasa "bantu saya pilih resep yang pas") dijawab deterministik dari empat butir sebelum gate, retrieval, dan model koki. Guardrail hanya diselaraskan pada instruksi/label persona; skornya tidak berubah.

## Copy final

Teks di bawah adalah string yang dipakai mockup dan acuan implementasi. Tidak ada satu pun yang memakai panggilan akrab atau klaim "paling pas / paling cocok" sebelum kriteria.

### Header

| Permukaan | Copy final |
|---|---|
| Judul aplikasi | `Tanya Resep` |
| Deskripsi header | `Asisten Resep · menjawab dari koleksi resep yang tersedia` |
| Sub-brand sidebar | `Asisten Resep` |
| Catatan sidebar | `Jawaban diambil dari koleksi resep. Saya tidak menambah bahan atau langkah.` |
| Placeholder input | `Tanya resep, misalnya: bantu saya pilih resep?` |
| Label memuat | `Saya sedang mencari di koleksi…` |
| Judul panel error | `Jawaban belum tersedia` |
| Aksi error | `Coba lagi` |

### Welcome

- Mark avatar: `AR`
- Sapaan: `Selamat datang. Resep apa yang Anda cari?`
- Penjelas: `Saya asisten resep. Sebutkan hidangan, bahan, atau selera Anda — saya akan mencari bahan dan langkah dari koleksi yang tersedia.`

### Contoh pertanyaan

Tiga saran pada layar awal:

1. `Resep rendang daging sapi`
2. `Bantu saya pilih resep` — memicu balasan empat butir di bawah
3. `Masak apa yang cepat` — memicu jawaban penemuan

Contoh pada state lain: "Bantu saya pilih resep" (klarifikasi, error), "Masak apa yang cepat?" (penemuan), "Ada resep es krim durian di koleksi?" (tanpa hasil), "Cuaca hari ini gimana?" (guardrail), "Berapa lama diungkepnya?" (lanjutan).

### Respons 1 — jawaban resep (detail cukup, grounded)

> Berikut resep rendang daging sapi dari koleksi — dimasak pelan sampai kuahnya mengering dan berminyak.

> Catatan: jika santan dimasukkan saat api besar, kuah bisa pecah. Kecilkan api terlebih dahulu.

`Bahan`, `Cara`, dan `Berdasarkan resep: Rendang Daging Sapi` tidak berubah. Avatars: `A` (pengguna), `AR` (asisten).

### Respons 2 — penemuan dan butir keempat

Penemuan (prosa saja, tanpa judul resep, tanpa baris asal, tanpa bilah "Sedang dibahas"):

> Saya menemukan Sup Iga Sapi, Tumis Toge Telur, dan Ayam Goreng Kecap di koleksi. Ketiganya memakai bahan yang biasa ada di dapur rumah.

> Saya tidak dapat mengurutkan berdasarkan durasi: koleksi ini tidak memiliki kolom waktu masak. Sebutkan satu judul jika Anda ingin saya tampilkan bahan dan langkahnya.

Permintaan pilih tanpa kriteria dijawab dengan daftar bernomor asli empat butir. **Butir 4 menggantikan kalimat keempat lama yang menjadi pemicu spec** (`docs/specs/persona-profesional-tanya-resep.md:12`) — tidak ada judul resep yang dinyatakan sebagai pilihan terbaik:

1. Saya belum dapat merekomendasikan satu resep tanpa kriteria dari Anda.
2. Sebutkan jenis masakan, bahan yang sedang Anda punya, atau selera Anda.
3. Saya tidak akan menebak mana yang Anda suka.
4. Setelah detail itu ada, saya akan mencarikan resep yang sesuai dari koleksi.

Butir 4 adalah janji pencarian yang bersyarat, bukan klaim pengetahuan. Kata "sesuai" terikat pada detail yang belum ada di giliran itu, jadi tidak termasuk klaim "paling pas / paling cocok".

Lanjutan setelah resep spesifik:

> Untuk Rendang Daging Sapi tadi, daging diungkep dengan api kecil sekitar 1,5–2 jam sampai empuk.

> Setelah itu lanjut masak sampai kuah mengering dan berminyak, total sekitar 2–3 jam. Aduk sesekali supaya tidak hangus.

### Respons 3 — guardrail (`BLOCK` / `REVIEW` / output ditahan)

Satu copy standar untuk semua jalur penolakan; tanpa panggilan koki dan tanpa LLM judge:

> Maaf, saya hanya dapat membantu pertanyaan tentang resep dan masakan, memakai bahan serta langkah yang ada di koleksi. Sebutkan hidangan yang ingin Anda buat — misalnya "resep ayam goreng renyah".

### Respons 4 — kosong / galat

Kosong (nol hasil):

> Saya sudah mencari di koleksi dan belum menemukan resep untuk "es krim durian".

> Coba kata kunci yang lebih umum, atau sebutkan hidangan lain yang ingin Anda buat.

Galat:

> Koneksi ke koleksi resep sedang terganggu. Pertanyaan Anda belum hilang — silakan coba lagi.

**Tidak ada balasan query-panjang.** OVERRIDE pemilik 25 Nov: query tidak dibatasi; pertanyaan sangat panjang tetap mengikuti alur normal. Bila koki menolak karena ukuran input, tampilkan copy galat di atas. Batas 200 kata hanya untuk jawaban.

## Token dan komponen

Tidak ada token warna, ukuran, radius, atau dependency baru. Semua nilai memakai `--ground`, `--surface`, `--sunken`, `--ink`, `--muted`, `--accent`, `--accent-strong`, `--accent-soft`, `--accent-ink`, `--guard-soft`, `--guard-ink`, `--danger`, `--danger-soft` dan skala `--s*` dari `docs/design/rag-chef-resep-indonesia.md`. Prosa ≤62ch, avatar asisten `AR` 36px (32px di ponsel), target sentuh ≥44px, fokus `3px solid accent` offset `2px`. Satu aturan CSS baru di mockup, `.clarify`, menyalin nilai `.steps` untuk daftar empat butir — bukan token atau komponen baru.

Kontras diukur ulang dengan `scripts/contrast.py`: `muted/ground` 7.06:1, `ink/surface` 16.04:1, `putih/accent` 6.31:1 (terburuk), `guard-ink/guard-soft` 8.25:1, `danger/danger-soft` 6.38:1, `accent-ink/accent-soft` 7.85:1. Semua lolos WCAG AA untuk body.

| Komponen | Perubahan | State |
|---|---|---|
| `header_html`, `brand_html`, `side_note_html` | Copy saja | semua |
| `welcome_html` | Sapaan, penjelas, mark | kosong |
| `bubble-chef` | Lead, catatan, penemuan, lanjutan | penuh / penemuan / lanjutan |
| Daftar klarifikasi baru pada mockup | `<ol>` asli, 4 butir; butir 4 = copy di atas | permintaan pilih tanpa kriteria |
| `notice-guardrail`, `notice-empty`, `notice-error` | Copy standar saja | menolak / nol hasil / gagal |
| `context-bar`, kartu resep, skeleton | Tidak berubah | seperti desain inti |

## Matriks state

| State | Pemicu | Yang dilihat user | Perilaku sistem |
|---|---|---|---|
| Kosong | Buka app / Percakapan baru | Welcome + 3 saran | Belum ada `answer()`; tanpa bilah |
| Butir keempat | "Bantu saya pilih resep" tanpa kriteria, termasuk parafrasa tanpa kriteria | Empat butir bernomor; butir 4 tanpa judul resep | Copy statis dari satu sumber, sebelum gate/retrieval/model; tanpa bilah, tanpa hapus konteks |
| Memuat | Kirim / Coba lagi | Skeleton + label baru | `aria-busy=true`, tanpa streaming, tanpa bilah |
| Penuh | Guardrail PASS + resep ketemu | Judul resep → Bahan → Cara → catatan → asal | `last_recipe` ditulis seperti A12 |
| Penemuan | Pertanyaan tanpa resep spesifik | Dua paragraf prosa | `last_recipe` dikosongkan; tanpa h3/source/bilah |
| Guardrail | off_topic / jailbreak / REVIEW / output ditahan | Satu copy standar | 0 panggilan koki, 0 judge, `last_recipe` tidak berubah |
| Kosong hasil | `retrieve` 0 resep | "belum menemukan" + saran kata kunci | `last_recipe` tidak berubah |
| Error | Exception pgvector / LLM | Panel error + `Coba lagi` | Prompt & riwayat identik, tanpa user bubble duplikat |
| Tepi — teks panjang | Pertanyaan/judul sangat panjang | Wrap ≤62ch, tanpa scroll horizontal | Jawaban maks 200 kata |
| Tepi — 15.641 resep / riwayat panjang | Koleksi besar | Tidak ada daftar koleksi | Thread scroll ke bawah, tanpa infinite list |

## Catatan perilaku untuk engineer

1. Jadikan copy di atas satu sumber kebenaran untuk prompt koki, `STANDARD_REPLY`, `EMPTY_REPLY`, `ERROR_REPLY`, dan `ui/components.py`. Jangan membiarkan sapaan lama bertahan di jalur mana pun. Tidak ada `LONG_QUERY_REPLY`—lihat OVERRIDE pemilik di atas.
2. Tulis aturan eksplisit di `CHEF_SYSTEM_PROMPT`: minta jenis masakan / bahan / selera bila permintaan pilih tanpa kriteria, dan dilarang menyebut satu resep paling pas sebelum kriteria ada. Bukan regex keluaran.
3. Jangan menambah panggilan akrab apa pun (lihat spec:20 dan spec:29) di string balasan maupun contoh UI. Uji dengan tes yang sama dengan jalur produksi.
4. Perubahan persona tidak boleh mengubah `Answer`, route, kartu resep, atau sistem skor guardrail. Bilah konteks boleh disembunyikan untuk satu putaran klarifikasi, tetapi kontennya tidak dihapus; layout tetap.
5. `Coba lagi` mengirim ulang prompt identik; retry dari state error kembali ke balasan empat butir bila prompt awalnya meminta pilihan tanpa kriteria.
6. Tanpa dependency UI baru — komponen Streamlit yang ada sudah cukup.

## Verifikasi mockup (dijalankan di browser nyata)

File: `docs/design/persona-profesional-tanya-resep.html`; screenshot 1440×900 dan 390×844 ada di path di atas.

- Sepuluh state diukur di kedua lebar: `scrollWidth` 1425 vs `innerWidth` 1440, dan 375 vs 390 — nol scroll horizontal. Bilah konteks `hidden` di sembilan state dan `visible` hanya di "Resep spesifik"/"Lanjutan".
- State butir keempat: `<ol class="clarify">` berisi tepat 4 `<li>`; butir 4 terbaca "Setelah detail itu ada, saya akan mencarikan resep yang sesuai dari koleksi." Pencarian pola panggilan akrab dan klaim "paling pas / paling cocok" (spec:39) pada `document.body.innerText` negatif di semua state.
- Fokus Tab sungguhan dari CDP mendarat di tab pertama dengan outline `rgb(46, 107, 78) solid 3px`, offset `2px`. Semua tombol visible ber-high ≥44px pada 390px. State "Query panjang" dicabut setelah OVERRIDE pemilik; daftar state menjadi sepuluh.
- Interaksi dijalankan: chip mengisi input; kirim "Bantu saya pilih resep" → klarifikasi dengan butir 4 utuh; "Resep rendang daging sapi" → resep spesifik + bilah; "Masak apa yang cepat" → penemuan; retry error → `aria-busy=true` → kembali ke klarifikasi; "Percakapan baru" → kosong.

NEEDS: frontend Terapkan copy final dan aturan klarifikasi ini sesuai token serta matriks state `docs/design/persona-profesional-tanya-resep.md`; acuan visual `docs/design/persona-profesional-tanya-resep.html`. Jangan mulai sebelum gerbang lead/reviewer selesai.
