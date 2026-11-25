-- 004_qwen_embedding_shadow.down.sql
-- Rollback pasangan 004_qwen_embedding_shadow.sql: membuang HANYA vektor Qwen.
-- Kolom `chunks.embedding vector(384)` beserta baris dan indeks lamanya tetap
-- utuh, jadi rollback ini tidak menghapus data yang tidak bisa dibuat ulang.
-- Tidak ada DELETE/UPDATE terhadap tabel: yang hilang cuma kolom baru yang
-- seluruh isinya bisa dibangun ulang oleh `scripts/backfill_qwen_embedding.py`.
-- Dieksekusi pemilik container; lane data tidak menjalankan DDL ke database live.

ALTER TABLE chunks DROP COLUMN IF EXISTS embedding_qwen;
