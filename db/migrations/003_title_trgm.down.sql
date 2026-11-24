-- 003_title_trgm.down.sql
-- Rollback pasangan 003_title_trgm.sql: membuang indeks dan ekstensi yang
-- ditambahkan migrasi maju. Query hibrida saat ini tidak memakai indeks itu
-- (lihat catatan di migrasi maju), jadi hasil retrieval tidak berubah; yang
-- hilang hanya objek yang belum terpakai.
-- Urutan penting: indeks lebih dulu, ekstensi kemudian. Tanpa ini, DROP
-- EXTENSION memaksa CASCADE dan ikut menghapus indeks secara diam-diam,
-- menyembunyikan objek lain yang bergantung pada pg_trgm. DROP EXTENSION tanpa
-- CASCADE justru gagal keras bila masih ada dependent object, dan kegagalan itu
-- yang diinginkan: rollback tidak boleh membuang objek milik migrasi lain.
--
-- Keduanya satu transaksi: database tidak boleh berakhir dengan ekstensi hilang
-- tetapi indeks yang memakai operator class-nya masih ada.
-- 001 (tabel, HNSW) dan 002 (nullability) tidak disentuh. Dieksekusi pemilik
-- container sebagai satu file; lane data tidak menjalankan DDL ke database live.

BEGIN;

DROP INDEX IF EXISTS chunks_title_trgm_idx;

DROP EXTENSION IF EXISTS pg_trgm;

COMMIT;
