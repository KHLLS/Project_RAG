-- 001_chunks.down.sql
-- Rollback pasangan 001_chunks.sql. Ekstensi `vector` sengaja tidak di-drop
-- karena bisa dipakai objek lain di database yang sama.

DROP TABLE IF EXISTS chunks;
