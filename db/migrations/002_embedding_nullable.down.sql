-- 002_embedding_nullable.down.sql
-- Rollback pasangan 002_embedding_nullable.sql: kolom kembali NOT NULL.
-- Rollback TIDAK menghapus data. Selama masih ada chunk tanpa embedding, ia
-- menolak berjalan: vektor NULL bukan keluaran model A1 dan tidak
-- L2-normalized, jadi menghapusnya berarti membuang teks resep yang tidak bisa
-- dibuat ulang tanpa menjalankan ingest, dan melanggar janji 29.610 chunk.
-- Yang benar adalah melengkapi dulu: `python -m rag.embed` sampai 0 baris
-- menunggu, baru rollback.
-- Guard, DDL, dan commit berada dalam SATU transaksi. `ingest.load` commit per
-- batch, jadi pemeriksaan di luar transaksi ALTER meninggalkan jendela tempat
-- baris NULL baru masuk di antara cek dan SET NOT NULL. RAISE NOTICE bukan
-- perlindungan; RAISE EXCEPTION membatalkan seluruh blok.
-- Dijalankan sebagai satu file oleh pemilik container (mis. `psql -f`), bukan di
-- dalam transaksi yang sudah terbuka. Lane data tidak menjalankan DDL ke
-- database live.

BEGIN;

DO $$
DECLARE
    pending bigint;
BEGIN
    SELECT count(*) INTO pending FROM chunks WHERE embedding IS NULL;
    IF pending > 0 THEN
        RAISE EXCEPTION
            '002 rollback dibatalkan: % chunk masih tanpa embedding. Jalankan `python -m rag.embed` sampai selesai, lalu ulangi rollback. Rollback tidak menghapus teks resep.',
            pending;
    END IF;
END
$$;

ALTER TABLE chunks ALTER COLUMN embedding SET NOT NULL;

COMMIT;
