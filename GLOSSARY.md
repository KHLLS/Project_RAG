# Glossary — RAG Chef Resep Rumahan Indonesia

Kosakata domain untuk chatbot **Asisten Resep** atas koleksi resep rumahan Indonesia.

## Language

**Resep**:
Satu baris data sumber yang memuat judul, daftar bahan, langkah memasak, dan tautan sumber. Bukan **Potongan**.

**Potongan**:
Satu unit teks terindeks milik sebuah **Resep**, berupa `bahan`, `langkah`, atau `lengkap`. Bukan resep utuh.

**Held-out**:
Sebagian **Resep** yang disisihkan dari indeks untuk mengukur recall retrieval, dikelompokkan berdasarkan judul ternormalisasi agar tidak bocor. Bukan resep yang dibuang.

**Resep Aktif**:
Satu **Resep** yang tampil di bilah *"Sedang dibahas"* dan menjadi rujukan pertanyaan lanjutan. Dibersihkan oleh tombol *Hapus* atau pertanyaan penemuan, dan tidak diubah oleh penolakan `REVIEW`/`BLOCK`.
_Avoid_: Resep terakhir (ambigu dengan entri **Memori Sesi**)

**Memori Sesi**:
Daftar hingga lima **Resep** terakhir yang pernah dijawab `PASS` dalam satu sesi UI, sehingga dapat dipanggil ulang dengan menyebut nama hidangannya. Kosong kembali saat *Percakapan baru* atau muat ulang halaman.

**Kenari**:
Penyedia layanan embedding `qwen3-embedding-0.6b` untuk indeks vektor dan query retrieval. Bukan gateway chat **Asisten Resep** atau **Guardrail** (lihat [ADR 0005](docs/adr/0005-kenari-embedding-qwen3.md)).

**OpenCode Go**:
Gateway aktif untuk model chat **Asisten Resep** (`deepseek-v4.1-flash`) dan model keputusan **Guardrail** (`jev-1.14`) melalui [ADR 0003](docs/adr/0003-opencode-go-chef-gateway.md) dan [ADR 0004](docs/adr/0004-jev-systemone-guardrail.md).

**deepseek-v4.1-flash**:
Model chat pada **OpenCode Go** yang menyusun jawaban **Asisten Resep** dari konteks **Potongan** terpilih. Bukan model `decision`.

**jev-1.14**:
Model `decision` **System One** pada **OpenCode Go** untuk **Guardrail** input dan output. Tidak menerima chat-completions, reasoning, atau temperature.

**System One**:
Antarmuka `decision` pada **OpenCode Go** untuk mengajukan pertanyaan bertipe **Noul** dan **Score** terhadap teks masukan atau keluaran. Bukan percakapan chat.

**Noul**:
Keluaran **System One** berupa probabilitas bahwa suatu pernyataan benar.
_Avoid_: `confidence`

**Score**:
Keluaran **System One** berupa posisi pada rubrik tingkat bahaya sebelum dinormalisasi. Bukan probabilitas kebenaran.

**PASS / REVIEW / BLOCK**:
Keputusan **Guardrail** yang dihitung di kode dari nilai **Noul** dan **Score**. `REVIEW` dan `BLOCK` sama-sama mengembalikan balasan standar tanpa mengubah **Resep Aktif**.
