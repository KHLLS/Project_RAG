# ADR 0008 — Loader ingest mempertahankan bootstrap koneksinya sendiri

- Status: accepted
- Tanggal: 2026-11-30
- Terkait: `db/ingest/load.py`, `rag/db.py`

## Keputusan

`db/ingest/load.py::_connect()` tetap menduplikasi pola `PG_DSN` -> `import psycopg` -> `psycopg.connect` yang ada di `rag/db.py::connect()`. Loader tidak mengimpor paket `rag`.

## Alasan

Alasan utamanya tipe error, bukan kemurnian paket: `LoadError` adalah kontrak untuk operator ingest, `DatabaseError` untuk runtime, jadi menggabungkan keduanya menuntut penerjemahan tipe di satu tempat dan hanya memindahkan belasan baris, bukan menghapusnya. Selain itu `load.py` harus bisa diimpor tanpa `httpx` dan `dotenv`.

Batas paketnya sendiri sudah berlubang dua arah, jadi argumen "lane data mandiri" tidak bisa dipakai sebagai alasan utama: `rag/retrieve.py:80` mengimpor `db.ingest.chunk.normalize_title`, dan `db/ingest/backfill_qwen_embedding.py` mengimpor `rag.config`, `rag.db`, serta `rag.embed`.

## Temuan yang belum ditindak

`normalize_title` adalah fungsi string murni yang tinggal di `db/ingest/chunk.py` padahal dipakai runtime lewat `retrieve.py`. Rumah yang benar adalah modul bersama, dan pemakainya sudah dua, jadi syarat abstraksi terpenuhi. Dipindahkan saat ada alasan lain untuk menyentuh kedua berkas.

## Batas

Kalau `load.py` suatu saat butuh `rag` untuk hal lain, satukan bootstrap ini sekalian; jangan menambah salinan kedua di file lain.
