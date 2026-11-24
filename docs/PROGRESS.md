# PROGRESS — RAG Chef Resep Rumahan Indonesia

## 24 Nov 2026

- Repo belum ber-git. **Selesai:** `git init -b main` + commit lokal pertama `770d3a3` — `docs: initialize spec, sprint, design mockup and agent lanes`.
- Isi commit: spec `designed`, sprint W48, design doc, mockup HTML final (`b4d3fa8b…03dd58`), enam screenshot, `README.md`, `AGENTS.md`.
- Data mentah 8 CSV / 15.641 baris sengaja tidak di-track; cara unduh ulang ada di `README.md`.
- Belum ada kode aplikasi, test, atau lane OpenCode yang di-dispatch.
- Belum ada `Verdict: ship`; lead tidak merge dan tidak push.

## 24 Nov 2026 — lane `data` selesai

- Commit `4961d95` — `feat(data): chunk contract, held-out split and pgvector schema`. Isi: migrasi `chunks` + rollback, `ingest/chunk.py`, sembilan tes, `.gitignore`, `requirements.txt`. Sprint dan spec ikut diselaraskan `pm`/lead.
- Verifikasi lead memakai `.venv` proyek: `9 passed`; 15.641 baris; 836 held-out; 14.805 baris ter-index → 29.610 chunk, 29.610 pasangan (`recipe_id`, `chunk_type`) unik; 0 judul held-out bocor; 0 `source_url` kosong; 0 konten melebihi 128 token memakai stub hitung kata; 0 konten tanpa prefiks judul.
- 1.503 chunk dipangkas ekornya dan ditandai `truncated` (A17). Dampaknya belum diuji lewat recall@5 karena pgvector belum aktif.
- Angka yang dipakai adalah hasil hitung lead di atas, bukan angka sementara di log lane.
- NEEDS lama sudah gugur: container aktif dan kunci gateway tersedia. Yang masih terbuka: `OPEN-1` model koki final dan `OPEN-3` ambang guardrail.
- Reviewer Hermes memberi `Verdict: ship` (3 axis: held-out global, chunk/migration, rollback) dengan tiga temuan kecil: judul >128 token menghilangkan body, `truncated` belum masuk `report`, dan versi pgvector belum dicek sebelum indeks HNSW. Perbaikannya dikirim ke lane `data` sebagai brief terpisah; ini bukan perubahan cakupan.
- Perbaikan reviewer sudah masuk commit `31483e5` (`fix(data): handle oversized titles, report truncation, guard pgvector version`). Lead verifikasi ulang: `11 passed`; `report` memuat `truncated: 1503`; 29.610 chunk unik; 0 body kosong; 0 konten >128 token (stub hitung kata); 0 judul held-out bocor. Migrasi masih belum dijalankan karena tidak ada DSN.

## 24 Nov 2026 — pgvector aktif

- Pemilik meminta lead membuat container baru. Lead membuat `nlp-pgvector` memakai `pgvector/pgvector:pg17`, port host `5433`, volume `nlp-pgvector-data`. Container tetap milik proyek ini dan tidak menyentuh stack Sentimen.
- Reviewer read-only memberi `Verdict: ship` atas diff final migrasi `4961d95..31483e5` sebelum DDL dijalankan. Lead lalu menjalankan `db/migrations/001_chunks.sql`: output `CREATE EXTENSION`, `DO`, `CREATE TABLE`, `CREATE INDEX`, tiga `COMMENT`.
- Verifikasi database: ekstensi `vector 0.8.7`; tabel `chunks` memiliki `embedding vector(384)`, indeks `chunks_embedding_hnsw_idx` memakai `vector_cosine_ops`, serta constraint unik `(recipe_id, chunk_type)` dan check `chunk_type`.
- Alamat database hanya ada di variabel environment `PG_DSN` pada sesi ini. Nilainya tidak ditulis ke repo, README, atau chat.

## 24 Nov 2026 — gateway LLM jadi Kenari

- Pemilik membatalkan OpenRouter dan menaruh `KENARI_API_KEY` serta `KENARI_BASE_URL` di `.env` repo yang sudah di-`gitignore`. Kunci tidak pernah ditempel di chat atau commit. API OpenCode yang dipakai lane tetap terpisah dari kunci aplikasi.
- Spesifikasi diperbarui: koki memakai route `kenari-free` lewat chat completions; guardrail memakai System One `clef:free` lewat Kenari. Tidak ada `typesafe-sdk` dan tidak ada kunci TypeSafe. Fallback guardrail tidak dinyalakan secara default (`OPEN-2`).
- Probe live 24 Nov memakai kunci dari `.env`: model System One yang tersedia `clef`, `clef-flash:free`, `clef-omni:free`, `clef:free`; panggilan `clef:free` mengembalikan `noul = 0,993`, `input_tokens = 38`, `output_tokens = 0`. Base URL dibaca `https://kenari.id/v1` setelah membuang komentar inline.
- Istilah baru dicatat di `GLOSSARY.md`; alasan perpindahan gateway ditulis di `docs/adr/0001-kenari-as-single-gateway.md`. `pm` menyelaraskan sprint.

## 24 Nov 2026 — inti RAG dan guardrail dari lane `ai-eng`

- Lane `ai-eng` selesai tanpa commit. File baru: `rag/{config,transport,client,db,embed,retrieve,answer}.py`, `guardrails/systemone.py`, `prompts/chef.py`, serta tes di `tests/rag/` dan `tests/guardrails/`.
- Lead verifikasi: `python -m pytest -q` → `71 passed` (60 tes baru + 11 tes ingest lama). Tidak ada literal kredensial di berkas baru; kunci dibaca dari `.env`/environment dan tidak masuk log.
- Kontrak final: `answer(query, last_recipe_id=None, *, retrieve_fn=…, chat_fn=…, gate_in_fn=…, gate_out_fn=…) -> Answer(answer, sources, route, recipe_id)` dengan route `pass|review|block|empty|error`. `retrieve(query, *, recipe_id=None, conn=None)` mengembalikan maksimal 3 resep dari 12 chunk terdekat; ranking hanya cosine distance, `loves` tidak dipakai.
- Probe live `clef:free` lewat kode lane: pertanyaan resep `PASS`, jailbreak `BLOCK` (`jailbreak = 0,9864`), bahan karangan `REVIEW` (`grounded = 0,0202`), tanpa pemanggilan judge tambahan. `confidence` tidak pernah dibaca; gate memakai `noul`/`score`.
- Dependensi `requirements.txt` sudah dipasang ke `.venv` dengan `uv pip install --python .venv/Scripts/python.exe -r requirements.txt` → `Installed 46 packages` (`psycopg 3.3.9`, `sentence-transformers 6.3.0`, `torch 2.15.0`). Tidak ada paket baru di luar requirements.
- Pemeriksaan lanjutan menemukan tabel `chunks` masih kosong: `select count(*), count(embedding) from chunks` → `(0, 0)`. Ini bukan bug lane `ai-eng`; tahap memuat chunk belum pernah dijalankan. Lane `data` sedang menulis `ingest/load.py`.
- Tidak ada API HTTP yang dibuat: desain UI menentukan Streamlit memanggil `answer()` langsung. Menambah FastAPI/uvicorn ditolak karena stdlib + pemanggilan langsung sudah cukup untuk sprint ini.

## 24 Nov 2026 — reviewer menolak rollback migrasi 002

- Reviewer Hermes membaca `002_embedding_nullable.sql`, `002_embedding_nullable.down.sql`, dan `tests/ingest/test_migrations.py`, lalu menutup dengan `Verdict: fix dulu` (session `@session:reviewer/local-92843efd84120da3c7efb14cd33a180a7c009d530962850613f95c9cb7c007e7`). DDL `DROP NOT NULL` sendiri aman: HNSW tidak mengindeks NULL dan `rag.retrieve` sudah memfilter.
- Temuan 1 — gerbang belum ada: embed yang berhenti di 1.000 dari 29.610 chunk membuat retrieval menjawab dari sebagian koleksi tanpa error. `NEEDS: ai-eng` — gate kelengkapan di jalur similarity.
- Temuan 2 — rollback berbahaya: `DELETE ... WHERE embedding IS NULL` lalu `SET NOT NULL` bisa menghapus 19.610 baris teks bila embed baru separuh, dan commit per batch di loader bisa menyisipkan NULL setelah `DELETE`. `RAISE NOTICE` bukan perlindungan. `NEEDS: data` — rollback transaksional yang menolak jalan bila masih ada NULL.
- Temuan 3 — tes masih tekstual: enam tes hanya mencocokkan substring SQL, tidak membuktikan atomicitas atau kelengkapan vektor. `NEEDS: data/ai-eng` — kuatkan asersi dan tambah pengujian gerbang.
- Keputusan lead: rollback tidak menghapus data; ia harus menolak berjalan sampai `rag.embed` selesai. Migrasi 002 BELUM di-apply ke database. Dua lane sedang memperbaiki sesuai verdict.

## 24 Nov 2026 — frontend Streamlit terverifikasi

- Lane frontend selesai: `ui/{app,state,components,styles,service,__init__}.py`, `.streamlit/config.toml`, `tests/ui/`. Lead menambah `streamlit>=1.67` ke `requirements.txt` sesuai `NEEDS` lane (versi terpasang 1.67.0).
- Verifikasi lead: `python -m pytest -q` → **135 passed** (90 sebelum UI + 45 tes UI); `compileall ui` OK; tidak ada literal kredensial di `ui/`, `tests/ui/`, `.streamlit/`.
- Bukti visual: lane menjalankan CDP nyata pada 1440 dan 390 px; lead mengecek ulang screenshot error (`s-error.png`: panel "Koki belum bisa menjawab", tombol "Coba lagi", tanpa stack trace) dan mobile (`m3-1-welcome.png`: tidak ada overflow horizontal; placeholder input terpotong karena lebar, bukan bug layout).
- State yang diuji: kosong, memuat, penuh, guardrail, nol hasil, error+retry, lanjutan dengan `last_recipe_id`, hapus konteks. `answer()` dipanggil sekali per giliran lewat antrean `ui.state.begin/resolve`.
- Sisa beda mockup yang diterima: sidebar mobile jadi drawer 44 px dan bar konteks ikut scroll halaman. Tidak ada blocker untuk apply migrasi 002.

## 24 Nov 2026 — reviewer putaran kedua dan bukti database

- Reviewer tetap `Verdict: fix dulu` untuk dua hal, bukan DDL: jalur `recipe_id` masih lolos dari gate, dan bukti "90 passed" baru berupa tes teks; rollback dan `count_pending` belum diuji pada database nyata.
- `NEEDS: ai-eng` ditutup: `embed.ensure_embedded(conn)` naik ke pintu masuk `retrieve()`, sebelum percabangan `recipe_id`. Kedua jalur kini fail-closed. Tes dibalik dan ditambah; lead menjalankan ulang `pytest -q` → **136 passed**.
- `NEEDS: lead` ditutup dengan probe langsung ke `nlp-pgvector`: sisipkan satu baris `embedding IS NULL`, `embed.count_pending` mengembalikan **1**, `ensure_embedded` melempar dengan pending **1**, rollback ditolak `exit 3` dengan pesan bahwa 1 chunk masih tanpa embedding, kolom tetap `YES`, baris probe dihapus, tabel kembali **0 baris**. Migrasi 002 sudah di-apply: `is_nullable` berubah `NO` → `YES`.
- Keputusan lead: bootstrap DSN untuk probe dibangun dari variabel container tanpa pernah menampilkan nilai kata sandi. Skrip probe ada di scratch, tidak masuk repo.

## 24 Nov 2026 — data terisi dan evaluasi pertama

- Loader menjalankan `ingest.load`: **29.610 baris baru**, 0 duplikat dilewati. Database: 14.805 `recipe_id`, 29.610 embedding, 0 NULL, semua `vector_dims = 384`, 0 judul held-out bocor (629 judul held-out ternormalisasi vs judul di tabel: 0 irisan).
- Embed selesai: `python -m rag.embed` menulis **29.610 chunk** dengan model multilingual 384 dimensi. `count_pending` kini 0, sehingga gate retrieval terbuka.
- Smoke test nyata memakai Kenari: guardrail input lolos, retrieval + chat jalan, pertanyaan lanjutan dengan `last_recipe_id` tetap menjawab, jailbreak menghasilkan jawaban standar. Satu query rendang kena `REVIEW` pada guardrail output; ini tercatat, bukan disembunyikan.
- Evaluasi pertama: 24 judul held-out, relevansi didefinisikan sebagai `Jaccard >= 0,5` pada token judul ternormalisasi. Hit-rate@5 hanya **0,167** (4/24) dan 0/24 query mengembalikan tiga resep relevan. Target spec 0,70 belum tercapai; lead membuka `OPEN-7` dan meminta `pm` memutuskan apakah hybrid lexical+vektor, reranker, atau query-rewriting masuk sprint. DeepEval faithfulness belum dijalankan.

## 24 Nov 2026 — reviewer menutup dengan ship

- Reviewer putaran ketiga menutup dengan `Verdict: ship` (session `@session:reviewer/local-bb6b8586fcf110e5def528d4190daa43a877c65247811cb8e57bb36f86dd42e2`). Celah `last_recipe_id` tertutup karena `ensure_embedded` berjalan sebelum percabangan, fallback id hilang juga kena gate, dan tidak ada pemanggil produksi yang bypass.
- Probe database dianggap melengkapi tes regresi, bukan menggantinya. Tes tekstual tetap dipertahankan; kombinasi 136 passed dan probe langsung cukup untuk rilis ini.
- Satu catatan reviewer: masih ada jendela teoretis bila load atau embed berjalan bersamaan dengan server, karena baris NULL bisa masuk setelah `count_pending` sebelum `_search`. Ini bukan alur deploy saat ini, jadi tidak diperbaiki sekarang. Pantau bila reload tanpa downtime dipakai.
- Proses embed dilaporkan `EXIT=0` dengan baris akhir `embed: selesai, 29610 chunk ditulis`. Ini mengunci angka yang sebelumnya hanya terlihat dari query database.

## 24 Nov 2026 — reviewer hybrid: fix dulu

- Reviewer menolak perubahan hybrid untuk sementara (session `@session:reviewer/local-705312018b3f1d349a01fbc7c7a03ab888444d1702e488aeb0b19ee2844e4e45`). Tiga temuan dibuka:
  1. `group_recipes` masih mengurutkan resep dengan jarak vektor, jadi skor hibrida hanya memilih 12 chunk dan tidak menentukan urutan tiga resep.
  2. `evals/recall.py` memakai `top_k=5` padahal produksi mengembalikan tiga resep; seed selain 42 juga berisiko memakai judul yang ternyata ada di indeks.
  3. Tes 158 passed belum menjalankan SQL ke Postgres. Komentar migrasi 003 juga salah mengklaim GIN dipakai oleh `similarity()` di `ORDER BY`; tanpa predikat `%` query tetap memindai baris.
- Lead mengirim dua lane perbaikan: `ai-eng` untuk urutan skor, dua angka recall (produksi dan spec), dan pengaman seed; `data` untuk mengoreksi klaim indeks. DDL 003 masih belum di-apply.

## Langkah berikutnya

1. Dua lane perbaikan reviewer hybrid selesai, lalu reviewer diundang lagi. DDL 003 belum di-apply sampai `Verdict: ship`.
2. Setelah ship: lead meng-apply 003, menjalankan `EXPLAIN` untuk membuktikan profil query, lalu evaluasi 25 judul held-out dengan dua angka: produksi (tiga resep) dan spec (`top_k=5`).
3. Angka recall terakhir dicatat apa adanya. Bila masih di bawah 0,70, kegagalan hybrid dilaporkan ke `pm` untuk gerbang scope berikutnya.
4. Manusia yang merge ke `main`; lead tidak merge dan tidak push.

Yang masih terbuka: `OPEN-1`, `OPEN-3`, dan angka recall final.
