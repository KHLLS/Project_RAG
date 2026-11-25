# Embedding Qwen3 0.6B lewat API Kenari

status: implemented 26 Nov 2026 atas **override pemilik** — `pm` menaruh kolom bayangan di W50 mulai 30 Nov 2026, tetapi pemilik meminta migrasi dikerjakan 26 Nov; kolom bayangan, backfill 29.610 chunk, dan indeks HNSW 005 sudah aktif; recall 19/25 = 0,76, G1 p50 0,461 detik, G2 p50 1,101 detik. `NOT NULL` 006 ditahan sampai review independen dan satu siklus evaluasi; review independen belum ada.
owner: lead
created: 2026-11-26
related: docs/adr/0005-kenari-embedding-qwen3.md, docs/specs/rag-chef-resep-indonesia.md, docs/specs/streaming-jawaban-asisten-resep.md

## Problem

Embedding runtime sekarang memakai `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` lokal, 384 dimensi. Model itu memuat bobot `17 detik` pada proses baru dan menahan sekitar `1 GB` memori; pemanasan menyembunyikan biaya itu dari giliran pertama, bukan menghapusnya. Pemilik 26 Nov 2026 meminta embedding pindah ke `qwen3-embedding-0.6b` lewat API Kenari, tanpa model lokal, karena pemuatan lokal lambat.

Probe langsung 26 Nov 2026 (bukan perkiraan):

- `POST {KENARI_BASE_URL}/embeddings` dengan model `qwen3-embedding-0.6b` menjawab HTTP 200, vektor **1024 dimensi**, L2 norm **1.0**.
- Satu query median **0,742 detik** dari lima panggilan: `1,052 / 0,610 / 0,742 / 1,556 / 0,701` detik.
- Batch 64 teks **3,693 detik**. Koleksi **29.610 chunk** berarti 463 panggilan, sekitar **28 menit** serial; angka ini biaya backfill sekali, bukan biaya per pertanyaan.
- Parameter `dimensions` 384/512/768 diterima HTTP 200 tetapi diabaikan; respons tetap 1024 dimensi.

Konsekuensi yang harus dicatat, bukan disembunyikan: embedding API menambah sekitar `0,74 detik` pada setiap query. Gerbang proyek tetap dua angka, bukan satu ambang yang dilonggarkan: **G1 retrieval_core p50 ≤0,5 detik** (SQL setelah vektor query tersedia) dan **G2 ask_end_to_end p50 ≤1,2 detik** (10 sampel dalam satu proses setelah pemanasan, embedding sekali per query tanpa retry). Hasil 26 Nov 2026: G1 `0,461`, G2 `1,101`; keduanya lolos. Menurunkan ambang diam-diam dilarang; bila G2 tidak terukur, flip ditahan.

## Solution

1. **Satu provider embedding.** `rag/embed.py` memakai Kenari `/embeddings` dengan model `qwen3-embedding-0.6b`. Tidak ada import `sentence_transformers` di jalur jalan. Klien memakai `rag.transport.post_json` yang sudah ada; tidak ada dependency HTTP baru.
2. **Kolom bayangan, bukan penimpaan.** Migrasi `004_qwen_embedding_shadow.sql`:
   - tambah kolom `chunks.embedding_qwen vector(1024)` yang nullable selama backfill;
   - biarkan kolom `chunks.embedding vector(384)` dan indeks `chunks_embedding_hnsw_idx` apa adanya (kolom lama sekarang nullable sejak migrasi 002, tetapi tidak diubah oleh 004);
   - belum membuat indeks pada kolom baru; indeks HNSW dibangun setelah backfill lewat `005_qwen_embedding_hnsw.sql` agar penulisan 29.610 vektor tidak memelihara indeks yang belum dipakai.
3. **Backfill idempoten.** Skrip operasi terpisah `scripts/backfill_qwen_embedding.py` (bukan jalur runtime) memilih baris `WHERE embedding_qwen IS NULL OR vector_dims(embedding_qwen) <> 1024`, menulis per batch 64, commit per batch. Setelah backfill selesai, migrasi `005_qwen_embedding_hnsw.sql` membangun indeks HNSW baru; `NOT NULL` pada kolom baru ditunda ke `006_qwen_embedding_not_null.sql` sesudah flip dan evaluasi. Rerun setelah gangguan melanjutkan sisa baris, bukan mengulang 29.610 baris.
4. **Gate retrieval membaca kolom baru.** `embed.ensure_embedded` menghitung baris `embedding_qwen IS NULL`; lebarnya dijamin tipe kolom `vector(1024)`, jadi tidak ada `vector_dims()` pada setiap query. Retrieval menolak berjalan selama backfill belum selesai. Tidak ada fallback diam-diam ke vektor 384.
5. **Warm-up tidak lagi memuat bobot.** `PROJECT_NLP_WARM_EMBEDDINGS=1` boleh tetap ada agar launcher tidak berubah, tetapi `warm_up()` tidak boleh mengimpor atau memuat model lokal. Bila lane memilih menghapus thread, `run_streamlit.py` dan `.env.example` harus ikut dirapikan dalam fence yang sama.
6. **Kunci hanya di `.env`.** `KENARI_API_KEY`, `KENARI_BASE_URL`, dan `KENARI_EMBEDDING_MODEL` dibaca lewat `rag.config.embedding_config()`; `repr` kunci tidak pernah memuat nilai. Semua pesan error hanya menyebut status HTTP, bukan header atau kunci.

## Contract

### Request

```
POST {KENARI_BASE_URL}/embeddings
Authorization: Bearer [REDACTED]
Content-Type: application/json

{"model": "qwen3-embedding-0.6b", "input": ["teks 1", "teks 2", "..."]}
```

- `input` boleh string atau array string; klien selalu mengirim array agar bentuk batch dan query sama.
- Batch maksimum 64 teks; satu request tidak boleh melebihi itu.
- Timeout 60 detik; tidak ada streaming untuk embeddings.

### Response

- `data` berisi objek dengan `index` dan `embedding`; urutan hasil harus dipulihkan lewat `index`, bukan diasumsikan sama dengan urutan input.
- Setiap vektor harus 1024 float; vektor yang bukan 1024 adalah error, bukan dipotong atau di-pad.
- Vektor sudah L2-normalized oleh API; klien memverifikasi panjang dan dimensi, tidak menormalkan ulang secara diam-diam.

### Database

- Kolom aktif: `chunks.embedding_qwen vector(1024)`, nullable selama backfill.
- Kolom rollback: `chunks.embedding vector(384)`, tetap `NOT NULL` dan tetap memiliki indeks HNSW lama.
- Indeks aktif: `chunks_embedding_qwen_hnsw_idx` pada `chunks.embedding_qwen vector_cosine_ops`; indeks lama `chunks_embedding_hnsw_idx` tidak diubah.
- Setelah backfill: `chunks.embedding_qwen` berisi 29.610 vektor 1024 dimensi; `embed.ensure_embedded` melaporkan `0` baris tertunda. `NOT NULL` tetap ditahan di `006_qwen_embedding_not_null.sql` sampai review independen dan satu siklus evaluasi.

### Runtime

- `rag.embed.MODEL_NAME = "qwen3-embedding-0.6b"`, `EMBEDDING_DIM = 1024`, `BATCH_SIZE = 64`.
- `load_model()` mengembalikan klien API, bukan `SentenceTransformer`; tidak ada download model dan tidak ada import berat.
- `embed_texts(model, texts)` mengembalikan vektor dalam urutan input; satu teks untuk query, 64 untuk backfill.
- `requirements.txt` tidak lagi memuat `sentence-transformers` setelah jalur lokal dihapus. Ini pengurangan dependency, bukan penambahan.

## Acceptance criteria

- [x] Satu probe langsung `embed_texts(load_model(), ["resep rendang daging sapi"])` menghasilkan satu vektor 1024 dimensi, norm `1.0`, tanpa mengimpor `sentence_transformers`; probe API Kenari 26 Nov 2026 HTTP 200.
- [x] Unit test dengan transport palsu membuktikan payload `model`, `input` array, header bearer, pemulihan urutan lewat `index`, dan penolakan vektor bukan 1024; tes tidak menyentuh jaringan dan tidak membaca `.env` asli.
- [x] `python scripts/backfill_qwen_embedding.py --limit 64` menulis 64 baris, commit, lalu rerun tidak menulis baris yang sama; `count_pending` berkurang tepat 64. Dua putaran `--limit 64` dijalankan 26 Nov 2026.
- [x] Backfill penuh: `SELECT count(*) FROM chunks WHERE embedding_qwen IS NULL` = `0`; 29.610 baris berisi vektor 1024; kolom `embedding` lama tetap 29.610 baris.
- [x] Setelah backfill, `005_qwen_embedding_hnsw.sql` membuat `chunks_embedding_qwen_hnsw_idx`; `EXPLAIN` memakai `Index Scan using chunks_embedding_qwen_hnsw_idx`, bukan seq scan.
- [x] Recall 25 query **19/25 = 0,76** (tidak turun dari `0,72`); spec@5 **19/25 = 0,76** (tidak turun dari `0,76`), diukur dengan `qwen3-embedding-0.6b` pada 26 Nov 2026.
- [x] G1 `retrieval_core` p50 **0,461 detik** (p95 1,126) dan G2 `ask_end_to_end` p50 **1,101 detik** (p95 1,371), 10 sampel dalam satu proses setelah pemanasan; embedding sekali per query tanpa retry.
- [x] `pytest -q` **570 passed, 10 skipped**; `compileall` exit 0; `git diff --check` bersih.
- [x] Tidak ada kunci, DSN, token, atau vektor mentah di dokumen, kode, log, atau pesan error; secret scan bersih.
- [x] `docs/adr/0005-kenari-embedding-qwen3.md` mencatat keputusan, biaya 0,74 detik/query, dan alasan kolom baru dipilih.
- [x] QA Streamlit: pertanyaan pertama setelah proses baru menampilkan progres pada 0,3 detik dan caret pertama pada 6,8 detik; tidak ada penantian muat model 17 detik, tidak ada `stException`, dan jawaban tetap `route=pass`. Tidak ada perubahan guardrail, prompt, atau memori.

## Out of scope

- Mengubah model koki atau guardrail; keduanya tetap OpenCode Go `deepseek-v4.1-flash` dan `jev-1.14`.
- Streaming token mentah; itu spec terpisah dan tetap memakai keputusan guardrail dulu.
- Menghapus kolom `embedding` lama atau indeks rollback. Penghapusan menunggu satu siklus evaluasi dan keputusan pemilik.
- Mengubah rumus hybrid, bobot, `CHUNK_LIMIT`, `RECIPE_LIMIT`, dedupe A19, atau urutan akhir.
- Mengejar latency API dengan cache vektor query. Cache menambah state dan belum perlu untuk satu pengguna; kalau query berulang terbukti dominan, baru dipertimbangkan.
- Backfill paralel multi-worker. Serial 28 menit cukup untuk satu kali migrasi; paralelisme hanya bila `pm` meminta waktu lebih pendek dan API mengizinkan.

## Risiko dan mitigasi

- **Query lebih lambat 0,74 detik.** Dicatat sebagai trade-off; gate diubah eksplisit oleh `pm` atau perubahan ditolak.
- **Backfill 28 menit dan bisa terputus.** Commit per batch 64; rerun melanjutkan dari predicate. Operator dapat memakai `--limit` untuk uji kecil lebih dulu.
- **Hasil recall turun.** Gate recall `0,72` dan spec@5 `0,76`; bila turun, jangan ganti gate — laporkan dan kembali ke commit sebelum switch; kolom serta indeks 384 tetap utuh.
- **Rate limit 429.** Backfill berhenti dengan pesan status; rerun melanjutkan. Tidak ada retry agresif yang menyembunyikan limit.
- **Dua kolom 384 dan 1024.** Ruang indeks bertambah; kolom lama dipertahankan hanya sampai evaluasi selesai, lalu dihapus pada tiket terpisah.
