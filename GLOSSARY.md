# Glossary — RAG Chef Resep Rumahan Indonesia

**Resep** — satu baris CSV yang memuat judul, bahan, langkah, dan tautan sumber. Bukan potongan.

**Potongan** — bagian dari resep, yaitu `bahan` atau `langkah`. Bukan resep utuh.

**Held-out** — resep yang disisihkan dari index untuk mengukur recall. Bukan resep yang dibuang.

**Kenari** — gateway tempat aplikasi memanggil koki dan guardrail. Bukan sumber data atau database.

**kenari-free** — route chat gratis di Kenari yang memilih model yang sedang gratis. Bukan nama model tetap.

**System One** — antarmuka Kenari untuk mengajukan pertanyaan bertipe atas sebuah teks. Bukan percakapan chat.

**clef:free** — model System One gratis yang dipakai guardrail. Bukan model chat, dan bukan pengganti `kenari-free`.

**Noul** — jawaban System One berupa probabilitas bahwa pernyataan benar. Bukan `confidence`.

**Score** — jawaban System One berupa besaran bahaya. Bukan probabilitas kebenaran.

**PASS / REVIEW / BLOCK** — keputusan guardrail yang dihitung di kode. `REVIEW` dan `BLOCK` sama-sama menghasilkan jawaban standar.
