# Desain delta — pertanyaan penemuan tanpa konteks lama

Status: designed — gerbang desain untuk perubahan ini. Melengkapi, bukan mengganti, `docs/design/rag-chef-resep-indonesia.md` dan mockup intinya.
Spec: `docs/specs/rag-chef-resep-indonesia.md` (A11, A12, A15) | Tanggal: 2026-11-24
Mockup: `docs/design/tanya-resep-penemuan.html` (mandiri, satu file, tanpa jaringan)

## Dua keputusan

1. **Penemuan = kartu jawaban berupa prosa saja:** tanpa judul besar, tanpa judul netral ("Rekomendasi", "Saran cepat"), dan tanpa baris "Berdasarkan resep: …". Alasan: pertanyaan penemuan tidak memilih satu resep, jadi setiap heading — netral sekali pun — memberi kesan jawaban sudah menetapkan satu hidangan.
2. **Bilah "Sedang dibahas" hilang total untuk penemuan, lalu muncul lagi hanya pada giliran non-penemuan berikutnya** (user menyebut resep spesifik, atau lanjutan atas resep yang memang sedang dibahas). Alasan: bilah itu menjanjikan passthrough `recipe_id`; kalau penemuan tidak memakai konteks lama, janji itu tidak boleh bertahan di layar.

Konsekuensi yang mengikat: penemuan mengosongkan `last_recipe_id`/`last_recipe_title` saat jawaban berhasil (`None`), bukan hanya menyembunyikannya. Lanjutan setelah penemuan tanpa menyebut resep jadi permintaan baru (retrieval normal), bukan bilah baru.

## Alur (delta)

```
sebelumnya: ada last_recipe → "Masak apa yang cepat" → bar + h3 "Sup Iga Sapi"
sekarang:   ada last_recipe → "Masak apa yang cepat" → klasifikasi penemuan
            → request.last_recipe_id = None → bar disembunyikan sejak kirim
            → retrieve normal → jawaban prosa → last_recipe dikosongkan
            → bar tetap tidak ada pada state memuat/penuh/error/empty/guardrail
            → giliran berikut: "resep rendang daging sapi" → bar + h3 kembali
```

Klasifikasi penemuan dan keputusan memakai konteks harus berasal dari satu helper di `rag.answer` — UI tidak boleh menebak dari daftar judul atau kata kausal sendirian. Helper yang ada (`should_use_context`) tetap dipakai untuk lanjutan; tambahkan satu predikat penemuan yang mencakup "apa yang cepat", "cepat", "praktis", "maneh", "bergizi", "murah", "mudah", dan kasus serupa. Dataset tidak punya kolom durasi, jadi copy tidak boleh mengklaim urutan tercepat.

## Hierarki

- Penemuan: yang paling menonjol adalah kalimat pertama jawaban (18px/700 tidak dipakai; 18px/400, satu paragraf ≤2 baris di desktop), lalu paragraf lanjutan 16px. Tidak ada `h3`, tidak ada `source`, tidak ada bilah hijau.
- Resep spesifik: hierarki lama tidak berubah — h3 judul resep → `Bahan` → `Cara` → tips → asal resep, dengan bilah "Sedang dibahas" di atas input.
- Lanjutan: bilah tetap ada, h3 tidak diulang (perilaku `KIND_FOLLOWUP` lama).
- Header aplikasi, sidebar, saran, dan footnote tetap paling sunyi.

## Token & komponen

Tidak ada token warna, ukuran, atau dependency baru. Semua nilai memakai `--ground`, `--surface`, `--sunken`, `--ink`, `--muted`, `--accent`, `--accent-soft`, `--accent-ink`, `--guard-*`, `--danger-*` dan skala `--s*` dari file desain inti. Prosa dibatasi 62ch, target sentuh ≥44px, fokus `3px solid accent` offset `2px`.

| Komponen | Perubahan | State |
|---|---|---|
| `context-bar` | Render hanya bila giliran saat ini non-penemuan dan `last_recipe` ada | tersembunyi pada semua state penemuan; aktif kembali setelah resep spesifik/lanjutan |
| `bubble-chef` | `KIND_DISCOVERY`: lewati `rq-recipe-title` dan `rq-source`; pakai `rq-lead` + paragraf biasa | penuh (penemuan) |
| `notice-guardrail`, `notice-empty`, `notice-error`, `skeleton` | Tidak berubah; tanpa bilah bila giliran penemuan | menolak / nol hasil / gagal / memuat |

## Matriks state (penemuan)

| State | Pemicu | Yang dilihat user | Perilaku sistem |
|---|---|---|---|
| Kosong | Buka app / Percakapan baru | Sapaan + 3 saran (salah satunya "Masak apa yang cepat") | Belum ada `answer()`; tanpa bilah |
| Memuat | Kirim penemuan / Coba lagi | Skeleton + label, `aria-busy=true`, tanpa bilah | Konteks lama tidak dikirim ke `answer()` |
| Penuh | Guardrail PASS + retrieval menemukan resep | Dua paragraf prosa, tanpa h3/source, tanpa bilah | `last_recipe` dikosongkan |
| Error | Exception pgvector/LLM | Panel error lama + "Coba lagi", tanpa bilah | Prompt & riwayat sama, tanpa user bubble duplikat |
| Penuh (non-penemuan) | User sebut resep / lanjutan | Bilah + h3 + Bahan/Cara (lanjutan: tanpa h3) | `last_recipe` ditulis seperti A12 |
| Tepi — teks panjang | Pertanyaan penemuan sangat panjang | Prosa wrap ≤62ch, tidak ada bar yang meluber, tanpa scroll horizontal | Jawaban maks 200 kata (A11) |
| Tepi — 15.641 resep / riwayat panjang | Koleksi besar | Tidak ada daftar resep; hanya prosa ringkas | Thread scroll ke bawah, tidak ada infinite list |

Guardrail dan nol hasil memakai copy standar yang sama dengan desain inti; keduanya tidak mengubah `last_recipe` dan tidak menampilkan bilah bila giliran itu penemuan.

## Catatan perilaku untuk engineer

1. Simpan `kind` penemuan pada `Message` (`KIND_DISCOVERY`) agar render tidak perlu menebak dari teks saat rerun Streamlit.
2. `begin()`: set `request.last_recipe_id = None` untuk penemuan; tandai `context_bar_visible()` false untuk giliran ini. `resolve()`: pada penemuan PASS, jangan menulis `answer.recipe_id`/`sources[0].title` ke `last_recipe`; kosongkan keduanya.
3. `message_html()`: untuk `KIND_DISCOVERY`, jangan emit `rq-recipe-title` dan jangan emit `rq-source`. `render_answer()` tetap dipakai untuk paragraf; jangan buat komponen baru.
4. Retry memakai `Request` yang sama termasuk klasifikasi penemuan — tombol "Coba lagi" tidak boleh mengubahnya menjadi resep spesifik.
5. Tanpa dependency UI baru; cukup `st.chat_message`, `st.chat_input`, `st.button`, `st.html` seperti implementasi yang ada.

## Verifikasi mockup (dijalankan di browser nyata)

File: `docs/design/tanya-resep-penemuan.html`; screenshot: `tanya-resep-penemuan-1440.png` (1440×900) dan `tanya-resep-penemuan-390.png` (390×844).

- Kesembilan state diukur di 1440px dan 390px: `scrollWidth` 1425 vs `innerWidth` 1440, dan 375 vs 390 — nol scroll horizontal; bilah `hidden` di tujuh state penemuan dan `visible` hanya di "Resep spesifik"/"Lanjutan".
- Penemuan penuh: `h3 = 0`, `.source = 0`, `.answer-lead = 18px`, paragraf lanjutan = 16px. Resep spesifik: `h3 = 1`, bilah tampil. Lanjutan: `h3 = 0`, bilah tampil.
- Transisi dijalankan: kirim penemuan → `aria-busy=true` → selesai tanpa h3/bilah; kirim "resep rendang daging sapi" → bilah + h3; "Hapus" → bilah hilang; retry error → memuat → penemuan lagi tanpa bilah.
- Tab keyboard pertama mendarat di `.state-tab` dengan outline `3px solid`, offset `2px`. Semua tombol terlihat ber-high 44px, Kirim 48px pada 390px.

NEEDS: frontend Terapkan delta ini sesuai token dan matriks state `docs/design/tanya-resep-penemuan.md`; acuan visual `docs/design/tanya-resep-penemuan.html`. Jangan mulai sebelum gerbang lead/reviewer selesai.
