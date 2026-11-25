# Glossary — RAG Chef Resep Rumahan Indonesia

**Resep** — satu baris CSV yang memuat judul, bahan, langkah, dan tautan sumber. Bukan potongan.

**Potongan** — bagian dari resep, yaitu `bahan` atau `langkah`. Bukan resep utuh.

**Held-out** — resep yang disisihkan dari index untuk mengukur recall. Bukan resep yang dibuang.

**Kenari** — gateway lama untuk koki dan guardrail, tidak dipakai aplikasi sejak 25 Nov. Lihat [ADR 0004](docs/adr/0004-jev-systemone-guardrail.md). Bukan sumber data atau database.

**jev-1.14** — model System One/decision di OpenCode Go untuk guardrail sejak keputusan pemilik 25 Nov. Tidak menerima chat-completions, reasoning, atau temperature; skor rubric 0..n-1.

**deepseek-v4.1-flash** — model chat di OpenCode Go yang dipakai koki sejak keputusan pemilik 25 Nov. Menggantikan `deepseek-v4-1-flash` di Kenari dan `laguna-xs-2-1:free`. Probe 25 Nov: 600 token `length`, 1.600/4.096 `stop`. Bukan model `decision`.

**kenari-free** — route chat gratis di Kenari yang memilih model yang sedang gratis. Bukan nama model tetap dan bukan default koki lagi.

**System One** — antarmuka decision untuk mengajukan pertanyaan bertipe (`noul`, `score`) atas sebuah teks. Dipakai aplikasi lewat OpenCode Go dengan model `jev-1.14`. Bukan percakapan chat.

**clef:free** — model System One lama di Kenari yang dipakai guardrail sampai 24 Nov 2026. Sejak 25 Nov guardrail memakai `jev-1.14` di OpenCode Go; bukan model chat.

**Noul** — jawaban System One berupa probabilitas bahwa pernyataan benar. Bukan `confidence`.

**Score** — jawaban System One berupa besaran bahaya. Bukan probabilitas kebenaran.

**PASS / REVIEW / BLOCK** — keputusan guardrail yang dihitung di kode. `REVIEW` dan `BLOCK` sama-sama menghasilkan jawaban standar.
