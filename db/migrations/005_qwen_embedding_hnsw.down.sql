-- 005_qwen_embedding_hnsw.down.sql
-- Rollback pasangan 005_qwen_embedding_hnsw.sql: membuang indeks HNSW kolom
-- Qwen. Kolom `embedding_qwen` dan seluruh vektornya tetap ada; indeks bisa
-- dibangun ulang oleh migrasi maju tanpa menulis ulang satu vektor pun.
-- `chunks_embedding_hnsw_idx` (384) bukan milik migrasi ini dan tidak disentuh.
-- Dieksekusi pemilik container; lane data tidak menjalankan DDL ke database live.

DROP INDEX IF EXISTS chunks_embedding_qwen_hnsw_idx;
