-- 003_title_trgm.sql
-- Indeks trigram pada chunks.title, disiapkan untuk predikat trigram pada
-- retrieval hibrida (ADR 0002, OPEN-7).
-- Cosine vektor murni hanya menemukan 4 dari 24 judul held-out (hit-rate@5
-- 0,167). ADR 0002 menambahkan `similarity(title, query)` sebagai sinyal kedua
-- dengan bobot awal 0,5/0,5.
--
-- Status 25 Nov 2026: migrasi ini SUDAH di-apply ke container `nlp-pgvector`
-- (`pg_trgm 1.6`, `chunks_title_trgm_idx`). `EXPLAIN (ANALYZE, BUFFERS)` pada
-- bentuk query hibrida saat ini menunjukkan `Seq Scan on chunks` atas 29.610
-- baris, `Sort Method: top-N heapsort`, `Execution Time: 190,491 ms`; indeks GIN
-- belum terpakai. Alasannya: `similarity(title, ...)` hanya jadi kolom skor di
-- ORDER BY, tanpa predikat ber-operator class. Indeks baru terpakai bila query
-- menambah `title % query`, `title ILIKE`, atau `similarity(...) > ambang` —
-- itu perubahan query di lane ai-eng, bukan efek migrasi ini.
--
-- GIN + `gin_trgm_ops` adalah operator class yang cocok untuk predikat trigram
-- di atas. Btree pada `title` tidak bisa melayani operator `%` sama sekali,
-- sementara GIN tetap diabaikan tanpa error selama predikatnya tidak ada.
--
-- `pg_trgm` sudah ada di image pgvector/pgvector:pg17 (bukan dependency baru),
-- tetapi IF NOT EXISTS dipakai supaya migrasi ini idempoten saat diulang.
-- Migrasi ini hanya menambah jalur retrieval: tidak mengubah tabel, kolom,
-- atau baris. Dieksekusi pemilik container; lane data tidak menjalankan DDL ke
-- database live.

BEGIN;

CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE INDEX IF NOT EXISTS chunks_title_trgm_idx
    ON chunks USING gin (title gin_trgm_ops);

COMMENT ON INDEX chunks_title_trgm_idx IS
    'Trigram judul untuk sinyal lexical retrieval hibrida (ADR 0002, OPEN-7)';

COMMIT;
