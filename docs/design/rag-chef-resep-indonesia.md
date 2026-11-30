# Desain UI — Chatbot RAG Resep Rumahan (persona Asisten Resep)

Status: designed — narasi desain ada di file ini; mockup asal `docs/design/rag-chef-resep-indonesia.html` adalah arsip 24 Nov dan sudah digantikan oleh `docs/design/persona-profesional-tanya-resep.html` sebagai acuan implementasi.
Spec: `docs/specs/rag-chef-resep-indonesia.md` | Sprint: `docs/sprint/2026-W48.md`
Tanggal: 2026-11-24

## Arah desain

Kertas dapur hangat + hijau herba; satu hal yang menonjol di layar adalah **jawaban yang bisa langsung dimasak**, bukan identitas bot. Persona "Asisten Resep" hadir lewat bahasa profesional ("saya"/"Anda"), satuan asli resep, dan langkah bernomor — bukan lewat emoji, ilustrasi, atau warna cantik. Riwayat: persona "Chef Rumahan" dengan sapaan "Kak" sudah diganti 25 Nov mengikuti `docs/design/persona-profesional-tanya-resep.md`; token, bilah konteks, kartu resep, dan matriks state di file ini tidak berubah.

Dua keputusan yang mengikat:

- **Jangan pernah menampilkan angka kepercayaan / skor guardrail.** A9 menyatakan `confidence` bukan ukuran keselamatan. Yang ditampilkan adalah asal resep sebagai kalimat biasa ("Berdasarkan resep: …"), bukan badge skor.
- **Semua penolakan memakai satu copy standar yang sama** untuk `off_topic`, `jailbreak`, `REVIEW`, dan output yang ditahan. Copy yang berbeda-beda memberi pengguna cara menebak aturan guardrail.

Bukan "assistant palette" (krem–terakota, ungu, indigo). Palette di bawah sengaja dipilih hijau daun + kertas hangat agar tidak terlihat seperti template chatbot generik.

## Alur

```
A. Pertanyaan pertama
   layar awal (kosong, 3 saran) → kirim → MEMUAT → guardrail input → PASS
   → retrieve → LLM koki → guardrail output → PASS → jawaban + simpan last_recipe

B. Pertanyaan lanjutan
   indikator "Sedang dibahas: <judul>" → kirim → last-recipe passthrough (A12)
   → alur A dari MEMUAT → jawaban tetap merujuk recipe_id yang sama

C. Guardrail menolak (off_topic / jailbreak / REVIEW / output tidak grounded)
   → jawaban standar, TANPA pemanggilan LLM koki dan TANPA LLM judge (A10)
   → last_recipe tidak berubah

D. Tidak ada resep cocok
   retrieve → 0 resep / di bawah ambang → pesan "belum nemu" + saran kata kunci
   → last_recipe tidak berubah (pengguna boleh kembali bertanya soal resep lama)

E. Gagal (pgvector atau LLM)
   → panel error + tombol "Coba lagi" → panggil ulang answer() dengan prompt & riwayat
     yang SAMA, tanpa menambah gelembung user duplikat → alur A

F. Reset
   "Percakapan baru" → hapus messages + last_recipe → kembali ke layar awal
```

Tidak ada streaming (A15). Jawaban muncul sekaligus setelah guardrail output selesai; tidak pernah menampilkan potongan jawaban yang belum ditahan.

## Hierarki

Layar chat (satu permukaan, enam keadaan):

1. **Paling menonjol:** isi jawaban — judul resep, lalu `Bahan`, lalu `Cara`.
2. Kedua: indikator resep terakhir, tepat di atas kolom input (tempat penggunabutuh pengingat saat mengetik).
3. Ketiga: header aplikasi dan identitas koki (avatar + nama kecil).
4. Paling sunyi: sidebar, catatan asal resep, saran, dan footnote.

Satu primary action per keadaan: Kirim (normal), Coba lagi (error), pilih saran (kosong/tanpa hasil). Tidak ada tombol sekunder yang bersaing.

Rasio headline/body sengaja lebih rendah dari aturan marketing (28px : 16px ≈ 1.75, bukan ≥4.3): ini permukaan aplikasi dengan teks resep panjang, bukan landing page. Aturan two-line headline tetap dipatuhi pada 390px.

## Token

### Warna

| Token | Hex | Pemakaian | Kontras terukur |
|---|---|---|---|
| `ground` | `#F6F4EE` | Latar area chat & halaman | — |
| `surface` | `#FFFFFF` | Gelembung koki, header, kolom input | — |
| `sunken` | `#EFEBE2` | Sidebar, gelembung pengguna, skeleton | ink 13.48:1 · muted 6.53:1 |
| `ink` | `#24211C` | Teks utama | 14.58:1 di ground · 16.04:1 di surface |
| `muted` | `#575247` | Teks sekunder, asal resep, placeholder | 7.06:1 di ground · 7.77:1 di surface |
| `accent` | `#2E6B4E` | Tombol Kirim, tab aktif, avatar koki, marker angka | putih di accent 6.31:1 |
| `accent-strong` | `#24563E` | Hover tombol | putih 8.48:1 |
| `accent-soft` | `#E6F0E9` | Indikator resep terakhir, tips koki | `accent-ink` 7.85:1 |
| `accent-ink` | `#1F5138` | Teks di atas `accent-soft` | 7.85:1 |
| `guard-soft` | `#F7EFDC` | Panel jawaban standar (pasir hangat) | `guard-ink` 8.25:1 · ink 14.00:1 |
| `guard-ink` | `#5A4210` | Teks panel jawaban standar | 8.25:1 |
| `danger-soft` | `#F8E9E5` | Panel error | `danger` 6.38:1 · ink 13.58:1 |
| `danger` | `#9A2E22` | Judul/aksen error (bukan merah terang) | 6.38:1 |

Terukur dengan `scripts/contrast.py` dari skill `design-taste`. Pasangan terburuk 6.31:1 — semua teks lolos WCAG AA untuk body (≥4.5:1). Pemisah permukaan memakai beda tone, bukan hairline 1px; tidak ada gradient, shadow saat diam, atau glass.

### Tipografi

Satu keluarga sans humanis: `"Segoe UI", system-ui, -apple-system, "Helvetica Neue", Arial, sans-serif`. Tanpa font jaringan supaya mockup tetap mandiri.

| Peran | Ukuran / berat | Leading | Tracking |
|---|---|---|---|
| Judul resep | 28px / 700 | 1.15 | −0.02em |
| Judul aplikasi & layar awal | 20–28px / 700 | 1.2 / 1.15 | −0.02em |
| Chrome pratinjau (h1, sub, tab, catatan) | 24px/600 (desktop), 20px/600 (ponsel); sub & catatan 16px; tab 13px/500 | 1.25 / 1.6 | −0.01em |
| `Bahan` / `Cara` / judul error | 18px / 700 | 1.4 | 0 |
| Isi | 16px / 400 | 1.55 | 0 |
| Meta, asal resep, catatan samping | 13px / 400 | 1.5 | 0 |

Bahan memakai dua kolom di ≥820px (mengurangi scroll), satu kolom di bawahnya. `Cara` memakai `<ol>` asli dengan penomoran desimal biasa — bukan "01 / 02", sesuai larangan index numbering.

Teks yang dibaca sebagai jawaban (tips, panel guardrail/error, label memuat, sub-header) memakai 16px. Baris prosa dibatasi 62 karakter. Panjang baris diukur dari `max-width` 62ch yang terpasang, bukan perkiraan.

### Spasi, radius, target

Skala 4px: `4 · 8 · 12 · 16 · 24 · 32 · 48 · 64`. Margin luar 24px (desktop) / 16px (ponsel). Jarak antar pesan 24px; jarak antar bagian resep 24px; dalam gelembung 16px. Radius 8px (kontrol) / 12px (panel & gelembung) / pill (chip saran). Semua tombol dan chip ≥44px tinggi; input 48px; tombol "Hapus" di bar konteks juga 44px. Fokus: outline 3px `accent`, offset 2px, terlihat di semua elemen interaktif.

Setelah taste pass, nilai padding/gap/margin yang ditulis di CSS memakai token `--s*` yang sudah ada: nilai 10px, 14px, dan 20px yang sebelumnya tersebar di sidebar, tab, header, composer, tombol, dan daftar dihapus. Ukuran komponen (avatar 36/32px, input 48px, skeleton 12px) bukan spasi dan sengaja tidak diubah.

### Pemetaan ke Streamlit

```toml
# .streamlit/config.toml
[theme]
primaryColor = "#2E6B4E"
backgroundColor = "#F6F4EE"
secondaryBackgroundColor = "#EFEBE2"
textColor = "#24211C"
font = "sans serif"
```

`font` di config hanya menerima `sans serif` / `serif` / `monospace`; stack humanis di atas diterapkan lewat CSS (`st.html` / blok `<style>` di `st.markdown(unsafe_allow_html=True)`). Token `surface`, `accent-soft`, `guard-*`, `danger-*` tidak punya slot di config dan didefinisikan sekali sebagai CSS custom property, lalu dipakai mockup dan implementasi.

## Komponen

| Komponen | Bentuk | State |
|---|---|---|
| `chat-shell` | Sidebar + header + thread + composer | tetap di semua state |
| `bubble-chef` | Putih, avatar hijau, judul resep → Bahan → Cara → tips → asal | penuh |
| `context-bar` | Fill `accent-soft`, judul resep, tombol "Hapus" | tersembunyi / aktif / dihapus |
| `notice-guardrail` | Fill `guard-soft`, satu paragraf copy standar | menolak |
| `notice-empty` | Kalimat "belum nemu" + chip saran | nol hasil |
| `notice-error` | Fill `danger-soft` + satu tombol "Coba lagi" | gagal |
| `skeleton` | 3 batang tone-step + label "Saya sedang mencari di koleksi…" | memuat |
| `welcome` | Avatar + sapaan + 3 chip saran | percakapan kosong |

## Matriks state

| State | Pemicu | Yang dilihat user | Perilaku sistem | Pemulihan |
|---|---|---|---|---|
| **Kosong (percakapan)** | Buka app / "Percakapan baru" | Sapaan + 3 chip saran | Belum ada `answer()` | Klik chip atau ketik |
| **Kosong (nol hasil)** | `retrieve` mengembalikan 0 resep | "Belum nemu" + saran kata kunci | `last_recipe` tidak diubah | Chip saran / pertanyaan baru |
| **Memuat** | Prompt baru atau retry | Skeleton + label di gelembung koki | `aria-busy`; tanpa streaming | Otomatis → penuh / error |
| **Error** | Exception pgvector atau LLM | Pesan terbaca, tanpa stack trace | Prompt & riwayat disimpan, belum terkirim ulang | Tombol "Coba lagi" |
| **Penuh** | Guardrail PASS + resep ketemu | Bahan + Cara + asal resep | `last_recipe` di-set | Pertanyaan lanjutan |
| **Guardrail** | off_topic / jailbreak / REVIEW / output tak grounded | Satu copy standar + jalan keluar | 0 panggilan LLM koki, 0 LLM judge | Ajukan pertanyaan resep lain |
| **Lanjutan** | `last_recipe` ada | Bar "Sedang dibahas" + jawaban terarah | Passthrough `recipe_id` (A12) | "Hapus" → konteks hilang |
| **Tepi — teks panjang** | Judul/pertanyaan sangat panjang | Wrap 45–75 karakter, elipsis di bar konteks, tanpa scroll horizontal | Jawaban maks 200 kata (persona A11) | — |
| **Tepi — koleksi besar** | 15.641 resep dari 8 kategori (sumber `canggih/indonesian-food-recipes`, tanpa split train/validation), riwayat panjang | UI tidak pernah mendaftar koleksi; hanya 3 resep teratas dari `retrieve` | Thread scroll ke bawah saat pesan baru; tidak ada infinite list | "Percakapan baru" |

## Catatan perilaku untuk engineer

1. **Streamlit rerun:** simpan `messages` dan `last_recipe` di `st.session_state`. Render dari riwayat setiap rerun; panggil `answer()` **hanya** saat `st.chat_input` menghasilkan prompt baru atau tombol retry ditekan. Kalau tidak, setiap klik tombol mengirim ulang prompt dan biaya LLM berlipat.
2. **Retry tidak boleh menduplikasi user bubble:** simpan prompt terakhir di session state, hapus entri error, lalu panggil ulang `answer(prompt, history)` dengan argumen identik. Setelah sukses, tulis satu jawaban.
3. **`st.chat_input` tidak bisa di-prefill.** Chip saran memakai callback yang menyuntik pesan pengguna ke session state, lalu `st.rerun()` — bukan mengisi kolom input. Di mockup, chip mengisi kolom sebagai ilustrasi; implementasi memakai callback.
4. **Indikator resep terakhir** ditaruh tepat di atas `st.chat_input`, bukan di sidebar. Aturan transisi: disembunyikan saat `last_recipe is None`; muncul saat resep berhasil dijawab; tidak berubah saat guardrail menolak, nol hasil, atau error; hilang hanya lewat "Hapus" atau "Percakapan baru".
5. **Guardrail output menahan jawaban** → tampilkan copy standar yang sama dengan penolakan input. Jangan merender jawaban mentah walau sebagian benar. Sesuai A15 dan acceptance criteria butir 5.
6. **Tombol "Coba lagi" satu-satunya primary action di state error.** Jangan menambah "hubungi admin" atau rombakan layout — pengguna sedang frustrasi.
7. **Keyboard:** urutan fokus = tab state (mockup) → navigasi → Percakapan baru → indikator "Hapus" → chip saran → input → Kirim. Di Streamlit, jangan membungkus `st.chat_input` dalam HTML yang memotong fokus. `Esc` tidak dipakai untuk aksi destruktif.
8. **Target sentuh** 44px berlaku juga untuk chip saran dan "Hapus" di bar konteks; jangan mengecilkan pada layout ponsel.
9. **Tanpa dependency UI baru.** `st.chat_message`, `st.chat_input`, `st.button`, `st.html` sudah cukup. Tidak ada alasan untuk menambah pustaka komponen Streamlit pihak ketiga.

Keterkaitan acceptance criteria: butir 6 (empty), 7 (error + coba lagi), 9 (mockup vs implementasi berdampingan) langsung diuji lewat mockup ini; butir 2 (lanjutan) diuji lebar konteks bar; butir 3–5 dan 10 lewat copy standar yang identik.

## Taste pass — tasteskill 2.5.1

Dijalankan setelah perbaikan scroll kemarin. Skill itu **tidak** dipakai di perbaikan sebelumnya; sesi itu hanya memuat `design-taste` + `design-md`, patch `.chat`/`.thread`, lalu mengukur browser. Kali ini aturan tasteskill diterapkan dengan sengaja, dibatasi pada type, spasi, keseimbangan tepi, hierarki, dan detail yang terbaca asal-asalan.

Yang dilihat user sebelum perbaikan: judul pratinjau (`28px/700`) sama besarnya dengan judul resep (`28px/700`), jadi yang paling menonjol bukan jawaban; sub-header 13px dan tips/teks panel 15px; angka spasi 10/14/20px campur dengan token 4px; dan judul error terlihat sama besarnya dengan isi.

Aturan yang benar-benar dipakai, dengan angka terukur (1440x900 kecuali disebut):

| Aturan tasteskill | Sebelum → sesudah | Bukti terukur |
|---|---|---|
| Satu hal yang menonjol | Judul chrome 28px/700 → 24px/600; ponsel 24px → 20px/600. Judul resep tetap 28px/700 | `.gallery-head h1` 32.2px/32px → 30px/30px; 390: 27.6px/28px → 25px/25px. `.recipe-title` 28px/32.2px tidak berubah |
| Teks yang dibaca ≥16px | `.gallery-sub` 15 → 16; `.state-note` 14 → 16; `.chat-head p` 13 → 16; `.tip`, `.notice p`, `.loading-label` 15 → 16 | `.chat-head p` computed 18.2px/tinggi 18px → 25.6px/26px (390: 36px → 51px); `.tip` 22.5px/69px → 24.8px/74px; `.notice p` guardrail 99px tinggi pada 16px/24.8px |
| Satu ukuran per peran | `.part-title` dan `.error-title` 17 → 18px | computed `.part-title` 23.8px → 25.2px; `.error-title` **16px → 18px/25.2px** |
| Detail asal-asalan: aturan CSS yang tidak pernah render | `.notice p` (0,1,1) mengalahkan `.error-title` (0,1,0) | ditambah `.notice .error-title`; judul error terukur 18px/25.2px, rect 503x25 di x=437 |
| Baris ≤62 karakter | prosa 70–90ch → 62ch | `.gallery-sub` 566px → 535px; `.state-note` 679px → 535px; `.gallery-foot` 631px → 434px |
| Skala spasi 4px untuk padding/gap/margin | 10/14/20px → 12/16/24px via `--s*` | `.sidebar` 24/20 → 24/24; `.chat-head` 20px → 24px (tinggi 82 → 94); `.composer` 20 → 24 (tinggi 84 → 88); `.btn` 20 → 24 (lebar 76 → 84); `.side-active` 10 → 12 |
| Target sentuh 44px | `.context-clear` min-height 32 → 44px | rect tinggi 44px pada state Lanjutan; bar konteks tinggi 68px (x=373, lebar 912) |
| Tepi sejajar & napas tepi | thread padding atas 8 → 16px | x kiri konten identik: header 373, pesan 373, input 373, tombol Kirim berakhir di 1285; 390: x=32 dan berakhir di 343 |
| Label chrome sunyi, bukan 700 | tab state 14px/600 → 13px/500, padding 14 → 16px | lebar tab 113 → 111px, tinggi tetap 44px |

Dampak yang diukur pada scroll yang sudah ada: `scrollHeight` thread 999 → 1069, `clientHeight` 594 → 578, scroll maks 405 → 491px. Setscroll ke bawah: langkah terakhir `Cara` berhenti di y=802 dan asal resep di y=935, keduanya di atas tepi thread y=976 yang sama dengan atas composer y=976. Di 390px thread tetap tumbuh (`scrollHeight` 1566 → 1652 = `clientHeight`), tanpa scroll internal.

Sengaja dibiarkan: ketujuh state, semua copy, seluruh token warna (nilai `:root` diverifikasi identik), struktur DOM, dan mekanisme retry/fokus. Tidak ada foto, ikon produk, hero, efek, atau momen dealt — mockup ini permukaan aplikasi dengan data nyata, bukan landing page, dan itu di luar batas perubahan. Font tidak dimuat dari jaringan karena mockup harus mandiri. Motion hover/press tidak ditambahkan karena tidak termasuk batas yang diberikan. `preview-taste-1440.png`, `preview-taste-390.png`, `preview-taste-lanjutan.png`, `preview-taste-full-1440.png`, dan `preview-taste-full-390.png` adalah screenshot hasil taste pass ini.

## Verifikasi mockup

Mockup: `docs/design/rag-chef-resep-indonesia.html` — satu file, tanpa aset atau jaringan eksternal, dibuka langsung di browser. Tujuh state bisa dipilih lewat tombol di atas frame: Jawaban koki, Pertanyaan awal, Memuat, Guardrail, Tanpa resep, Error, Lanjutan. Tombol "Coba lagi" dan chip saran interaktif untuk memeriksa transisi. Diuji pada lebar 1440px dan 390px: tanpa scroll horizontal (`scrollWidth` 1425 = `clientWidth` 1425; 375 = 375), judul resep satu baris di kedua lebar, target 44px (tab/chip) dan 48px (Kirim), fokus keyboard `3px solid` saat Tab. Terukur pula: `scrollHeight` thread 1069px vs `clientHeight` 578px pada state penuh — 491px scroll internal di 1440px disengaja supaya composer tetap menempel; langkah terakhir dan asal resep terbukti reachable setelah scroll. Kontras teks terendah 6.31:1 (WCAG AA). Interaksi chip, Coba lagi (loading → jawaban), Hapus konteks, dan Percakapan baru sudah dijalankan di browser.

Verifikasi ulang setelah taste pass: ketujuh state tetap ada dan tidak ada tombol visible di bawah 44px pada 390px; pada 320px `scrollWidth = clientWidth = 305px` di ketujuh state tanpa elemen yang keluar tepi; Tab sungguhan dari CDP mendarat di tab pertama dengan outline `3px solid`, offset `2px`; retry `aria-busy` `true → false` dan judul resep muncul kembali. Angka scroll terbaru ada di bagian Taste pass di atas.

NEEDS: frontend Bangun permukaan Streamlit sesuai token dan matriks state di file ini. Acuan: `docs/design/rag-chef-resep-indonesia.md` (token + perilaku) dan `docs/design/rag-chef-resep-indonesia.html` (mockup). Jangan mulai sebelum gerbang ini dan gerbang reviewer selesai.
