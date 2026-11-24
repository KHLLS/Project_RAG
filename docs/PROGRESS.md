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
- NEEDS: owner container pgvector aktif + DSN lewat environment; kunci OpenRouter untuk langkah berikutnya.
- Reviewer Hermes memberi `Verdict: ship` (3 axis: held-out global, chunk/migration, rollback) dengan tiga temuan kecil: judul >128 token menghilangkan body, `truncated` belum masuk `report`, dan versi pgvector belum dicek sebelum indeks HNSW. Perbaikannya dikirim ke lane `data` sebagai brief terpisah; ini bukan perubahan cakupan.
- Perbaikan reviewer sudah masuk commit `31483e5` (`fix(data): handle oversized titles, report truncation, guard pgvector version`). Lead verifikasi ulang: `11 passed`; `report` memuat `truncated: 1503`; 29.610 chunk unik; 0 body kosong; 0 konten >128 token (stub hitung kata); 0 judul held-out bocor. Migrasi masih belum dijalankan karena tidak ada DSN.

## 24 Nov 2026 — pgvector aktif

- Pemilik meminta lead membuat container baru. Lead membuat `nlp-pgvector` memakai `pgvector/pgvector:pg17`, port host `5433`, volume `nlp-pgvector-data`. Container tetap milik proyek ini dan tidak menyentuh stack Sentimen.
- Reviewer read-only memberi `Verdict: ship` atas diff final migrasi `4961d95..31483e5` sebelum DDL dijalankan. Lead lalu menjalankan `db/migrations/001_chunks.sql`: output `CREATE EXTENSION`, `DO`, `CREATE TABLE`, `CREATE INDEX`, tiga `COMMENT`.
- Verifikasi database: ekstensi `vector 0.8.7`; tabel `chunks` memiliki `embedding vector(384)`, indeks `chunks_embedding_hnsw_idx` memakai `vector_cosine_ops`, serta constraint unik `(recipe_id, chunk_type)` dan check `chunk_type`.
- Alamat database hanya ada di variabel environment `PG_DSN` pada sesi ini. Nilainya tidak ditulis ke repo, README, atau chat.

## Langkah berikutnya

1. Lane `ai-eng`/`backend`: embed + penulisan ke pgvector memakai `PG_DSN` dari environment; selaraskan dengan kontrak `chunks`.
2. Lane `ai-eng`: retrieval + `answer()` setelah tabel terisi; lead verifikasi angka recall/faithfulness.
3. UI Streamlit masuk sprint 2 dengan acuan mockup HTML.

Prasyarat pemilik yang masih terbuka: kunci OpenRouter di environment (`OPENROUTER_API_KEY`). API OpenCode yang dipakai lane sudah tersedia dan terpisah dari kunci aplikasi.
