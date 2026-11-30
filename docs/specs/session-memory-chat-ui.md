# Spesifikasi: Memori sesi dan kerapian composer chat

Status: designed (memori: keputusan `pm` 25 Nov 2026 masuk W49/Sprint 2, P1, owner `frontend`, deadline 2 Des 2026; desain: `uiux` 25 Nov 2026 menutup `docs/design/session-memory-chat-ui.md` + mockup HTML/PNG; visual: keputusan ulang `pm` 25 Nov 2026 masuk W49/Sprint 2, P2, owner `frontend`, deadline 2 Des 2026).

## Masalah

Dalam satu sesi, percakapan `lele rica rica kemangi gampang sekali` → `resep bandeng pindang serani` → `kasih link source postingannya dong gw mau liat resep aslinya` menghasilkan jawaban dan bilah konteks `Lele rica rica kemangi gampang sekali`. Reproduksi demo 25 Nov 2026 pukul 02.41 WIB menunjukkan `should_use_context()` menganggap frasa `resep aslinya` sebagai permintaan resep baru, sehingga `last_recipe_id` dibuang dan retrieval memilih lele. Pengguna juga melaporkan area jawaban terlalu pendek dan tombol `Kirim` tampak menimpa kolom teks; pengukuran DOM menunjukkan latar beige yang sama dipakai kolom dan tombol, bukan tumpang tindih geometris. Frasa asli pemilik memuat penanda `gampang sekali`, yang menurut A18 adalah pertanyaan penemuan resep; penemuan tidak pernah menaruh lele ke dalam memori, jadi acceptance criteria memakai bentuk resep spesifik `resep lele rica rica kemangi` untuk menguji kontrak memori.

## Tujuan

1. Menyimpan memori singkat percakapan dalam satu sesi sehingga pertanyaan lanjutan dan penyebutan ulang nama masakan diarahkan ke resep yang benar.
2. Memperpanjang area percakapan secara vertikal sesuai mockup.
3. Memisahkan tampilan kolom teks dan tombol `Kirim` agar menyerupai mockup.

## Di luar scope

- Memori lintas sesi, lintas reload, atau ke database.
- Riwayat percakapan penuh yang dikirim ke model sebagai prompt.
- Perubahan model, prompt koki, guardrail, retrieval, skema DB, atau dependency baru.
- Penghapusan bilah “Sedang dibahas” untuk resep spesifik.

## Kontrak

### Memori sesi

- `ui/state.py` menyimpan `recent_recipes`: daftar maksimal lima entri `{recipe_id, title}`, diurutkan dari yang terakhir dibahas, hanya untuk satu sesi Streamlit. Entri harus punya judul tidak kosong agar bisa menjadi kunci aturan 1; jawaban yang ditolak gate untuk resep yang belum dikenal tidak menyita slot dan tidak menjadi penunjuk.
- Urutan resolusi `recipe_id` untuk setiap pertanyaan:
  1. Minimal dua token judul bukan stopword muncul dalam pertanyaan dan cocok dengan entri dalam `recent_recipes` (`bandeng pindang`, `lele rica`, `tahu bacem`) → entri itu. Satu token umum seperti `ayam` atau `pedas` tidak dipakai sebagai kunci, supaya `resep ayam geprek` tidak menimpa entri `Ayam Kecap Pedas`.
  2. Pertanyaan sumber/link menurut predicate tunggal `rag.answer.is_source_reference()` → entri paling baru. Predikat ini dipakai bersama UI dan RAG. Bentuk polos (`tautan`, `link`, `sumber`, `source`, `postingan`) hanya dihitung bila tidak ada penanda resep baru dan seluruh kata pertanyaan masuk himpunan penanda polos plus kata permintaan yang dikenal (`kasih`, `minta`, `tolong`, `boleh`, `beri`, `kirim`, `tampilkan`, `dong`, `ya`, `sih`, `deh`, `mana`, `yang`) — jadi `kasih tautan`, `minta link dong`, `beri link`, `kirim tautan`, dan `tampilkan tautan` memakai resep terakhir, sedangkan `kasih link ayam goreng` tidak. Frasa yang menyebut nama masakan lain tetap tidak memakai fallback.
  3. `should_use_context(question)` yang sudah ada → entri paling baru memakai `last_recipe_id`. Aturan 2 boleh jatuh ke `recent_recipes[0]` setelah discovery mengosongkan `last_recipe_id`; aturan 3 tidak boleh membaca memori kembali tanpa penunjuk hidup. Tombol Hapus mengosongkan keduanya dan dibedakan oleh `context_cancelled_by_user`. Penanda Hapus bersifat lengket melintasi discovery dan hanya dihapus ketika jawaban berikutnya benar-benar membawa `recipe_id`.
  4. Selainnya → `None`.
- Setiap jawaban dengan `recipe_id`, termasuk cabang output gate `REVIEW`/`BLOCK`, menambah atau memindahkan entri ke posisi pertama dan memperbarui `last_recipe_id`/`last_recipe_title` yang dipakai bilah konteks. Bila cabang guardrail tidak menyertakan sumber, judul lama untuk id yang sama tidak boleh ditimpa dengan string kosong — kalau tidak bilah mati permanen dan rule 1 kehilangan kunci.
- Cabang klarifikasi statis dan penemuan resep tidak menghapus `recent_recipes`; penemuan tetap tidak mengirim `recipe_id`.
- `rag/answer.py` dan kontrak `answer()` tidak diubah; frontend meneruskan `recipe_id` hasil resolusi secara eksplisit sebagai petunjuk retrieval, bukan paksaan konteks. `answer()` boleh mengabaikan petunjuk itu ketika pertanyaan menyebut resep lain; kartu jawaban ditentukan dari `answer.recipe_id`, bukan dari id yang dikirim frontend. Satu pengecualian bugfix: predikat `should_use_context()` diperbaiki agar penanda referensi sumber tidak dibuang oleh `_NEW_RECIPE_MARKERS` (lihat Keputusan).

### Tampilan

- Tinggi area percakapan mengikuti nilai yang ditetapkan `docs/design/session-memory-chat-ui.md`, bukan `min-height: 300px` saat ini. Container `thread` tetap menerima `height` supaya Streamlit mengirim `pixelHeight`; tanpa itu `autoscroll=True` tidak aktif. CSS `!important` tetap menentukan tinggi visual.
- Kolom teks memiliki latar beige sendiri; tombol `Kirim` berada di luar kolom itu dengan jarak dan warna sesuai mockup. Tidak ada latar beige yang menyambung di bawah tombol.
- Perubahan dibatasi pada `ui/state.py`, `ui/app.py`, `ui/styles.py`, `tests/ui/*`, dan pengecualian bugfix `rag/answer.py` + `tests/rag/test_answer.py`. Kartu `KIND_FOLLOWUP` hanya dipakai bila `answer.recipe_id` sama dengan id yang dikirim **dan** pertanyaan bukan permintaan resep eksplisit. Permintaan resep eksplisit yang menyebut nama masakan yang sudah diingat tetap memakai `KIND_RECIPE` dengan judul dan sumber. Bila jawaban membawa resep baru, kartu juga memakai `KIND_RECIPE`.

## Acceptance criteria

1. Urutan `resep lele rica rica kemangi` → `resep bandeng pindang serani` → `kasih link source postingannya dong gw mau liat resep aslinya` menghasilkan bilah konteks, judul, dan sumber `Bandeng masak pindang serani`; tidak ada judul atau sumber lele pada giliran ketiga.
2. Setelah membahas lele, pertanyaan `bandeng pindang` dijawab dengan resep bandeng.
3. Setelah membahas rendang, `berapa lama diungkepnya?` tetap merujuk rendang.
4. Entri keenam menggusur entri terlama; reload halaman mengosongkan memori.
5. Pada 1440×900 `thread` 578px dan 1429×684 `thread` 362px sesuai `calc(100vh - 322px)`; bounding box textarea dan tombol tidak beririsan; jarak horizontal 12px, `min-height` 300px, fokus 3px accent. Pada 390×844 kontrol ditumpuk, `scrollWidth < 390`, tombol tidak menimpa textarea.
6. `pytest -q` dan `compileall` hijau; tidak ada dependency baru.
7. Setelah `resep rendang daging sapi` → tombol Hapus → `masak apa yang cepat` → `kasih link source postingannya`, permintaan tidak membawa id rendang; demikian pula `bahannya apa?`. `context_cancelled_by_user` hanya gugur setelah jawaban dengan `recipe_id` benar-benar tiba.
8. Setelah `resep ayam kecap pedas`, pertanyaan `resep ayam geprek` merender kartu resep dengan judul dan sumber `Ayam Geprek`, bukan label `Masih merujuk`. Pertanyaan `tahu bacem` cocok dengan entri `Tempe & Tahu Bacem`, sedangkan `bahan pedas apa?` tidak cocok dengan entri `Ayam Kecap Pedas`.

## Keputusan

- Memori disimpan di `session_state`, bukan DB — hanya sesi berjalan yang perlu mengingat dan reload memang boleh melupa.
- Resolusi deterministik, bukan LLM judge — cacat berasal dari pendeteksi `resep aslinya`, bukan dari kualitas model.
- Awalnya satu lane frontend dianggap cukup karena frontend mengirim `recipe_id` eksplisit. QA menemukan `rag/answer.py:258` memanggil `should_use_context()` yang membuang id itu pada frasa `resep aslinya`; `pm` 25 Nov mengoreksi menjadi `NEEDS: ai-eng`, P1, fence `rag/answer.py` + `tests/rag/test_answer.py`. Alasan: penanda referensi sumber menunjuk resep yang sedang dibahas, sedangkan kata `resep` di kalimat itu bukan permintaan resep baru. Ini bugfix, bukan kontrak publik baru — signature `answer()`, prompt, guardrail, retrieval, UI, dan dependency tetap.
- Kunci rule 1 memakai dua token judul bukan stopword — satu token seperti `ayam` terlalu umum untuk membedakan resep, sedangkan token kedua seperti `bacem` membawa informasi yang dibutuhkan.
- Petunjuk id dari frontend tidak memaksa `answer()` memakai resep lama — bila pertanyaan menyebut masakan lain, retrieval normal harus menang.
- Penanda Hapus lengket melintasi discovery — tombol Hapus adalah pembatalan eksplisit, sedangkan discovery hanya lupa penunjuk.
- Kartu follow-up ditentukan dari id pada jawaban — id yang dikirim bisa ditolak `answer()`, jadi label `Masih merujuk` tidak boleh dipakai untuk resep baru.
- AC1 memakai `resep lele rica rica kemangi`, bukan frasa asli dengan `gampang sekali` — penanda `gampang` memicu A18 dan tidak menghasilkan entri memori yang diuji.
- Istilah "judul" di AC1 berarti judul entri memori / kartu, bukan `<h3 class="rq-recipe-title">` yang memang tidak diulang pada kartu follow-up sesuai desain. Lead menetapkan tafsir ini 25 Nov supaya review tidak menggantungkan AC1 pada heading yang dilarang desain.
- Utang yang diketahui: pasangan `Ayam Kecap Pedas` + `kasih link ayam pedas manis dong` masih memilih entri itu lewat token `ayam` + `pedas`. Dikunci sebagai batas, bukan cacat yang diperbaiki sekarang. Menyusunnya butuh kamus nama masakan agar kata sifat tidak dijadikan kunci kedua.

## Review

- **OpenCode reviewer `ses_def47f05bffeSC4FKCZbC2JZHd`, 25 Nov 2026 — `Verdict: fix dulu`.** Tiga perbaikan putaran ketiga tertutup; AC1/AC2–AC8 lolos di mesin state, tetapi dua cacat reachable masih terbuka dan satu risiko anggaran besar belum ditutup.
- Diterima lead: `rag/answer.py:181` (`sumbernya resep ayam goreng` masih memakai konteks lama → melanggar baris 29), `ui/state.py:415` (jawaban `REVIEW`/`BLOCK` tanpa `sources` menggusur judul memori dengan string kosong), `ui/state.py:219` (fallback `recent_recipes[0]` menghidupkan kembali konteks setelah discovery), dan `rag/client.py:67` (`finish_reason=length` dengan teks terpotong lolos sebagai `pass`).
- Diterima lead sebagai perapian: `ui/state.py:162 _tokens()` duplikat `rag/answer.py:78 _words()`; tokenizer dipublikasikan sebagai `words()` dan dipakai bersama. Alasan: dua tokenizer tanpa tes parity akan berbeda diam-diam.
- Tidak diterima: fallback `kasih link bandeng pindang` bila bandeng belum di memori. Reviewer membedakannya dari `sumbernya resep ayam goreng` karena penanda `resep` sudah ada pada kasus kedua; lead tetap menunda kasus pertama sampai kamus nama masakan tersedia.
- Reviewer menilai probe `max_tokens=4096` 3/5 **tidak blocking**: satu `KenariError` adalah transport dan satu `REVIEW` adalah output gate yang sudah ada. Risiko stokastik dicatat; jalur teks terpotong tetap wajib ditutup.
- Status spec tetap `designed` sampai perbaikan di atas diverifikasi dan reviewer memberi `ship`.
