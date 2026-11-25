-- 005_qwen_embedding_hnsw.sql
-- Indeks HNSW untuk kolom bayangan `chunks.embedding_qwen` (spec
-- `embedding-qwen3-kenari`, Solution 2-3; ADR 0005). Dijalankan SETELAH
-- `scripts/backfill_qwen_embedding.py` selesai: membangun indeks lebih dulu
-- berarti 29.610 penulisan backfill memelihara indeks yang belum dibaca.
--
-- Cosine + `vector_cosine_ops` harus cocok dengan operator `<=>` yang dipakai
-- retrieval; operator class yang salah jatuh ke seq scan tanpa error.
-- Indeks lama `chunks_embedding_hnsw_idx` (kolom 384) tidak disentuh — ia jalur
-- rollback dan milik migrasi 001. `NOT NULL` kolom ini bukan urusan 005; itu
-- migrasi 006 setelah flip dan evaluasi recall.
-- Dieksekusi pemilik container; lane data tidak menjalankan DDL ke database live.

CREATE INDEX chunks_embedding_qwen_hnsw_idx
    ON chunks USING hnsw (embedding_qwen vector_cosine_ops);
