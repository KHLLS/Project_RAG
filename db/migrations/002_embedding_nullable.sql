-- 002_embedding_nullable.sql
-- Chunk ditulis lebih dulu oleh ingest.load dengan embedding NULL; vektor baru
-- diisi tahap kedua oleh rag.embed, yang memilih baris `embedding IS NULL`.
-- Tanpa ini, load selalu gagal NotNullViolation dan urutan dua tahap mustahil.
-- 001_chunks.sql sengaja tidak diubah: migrasi itu sudah dijalankan dan
-- diverifikasi di container, jadi kontrak baru masuk sebagai migrasi maju.
-- Dieksekusi pemilik container; lane data tidak menjalankan DDL ke database live.

ALTER TABLE chunks ALTER COLUMN embedding DROP NOT NULL;
