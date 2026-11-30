# ADR 0007 — Guard exactness pada retrieval kandidat

- Status: accepted
- Tanggal: 2026-11-30
- Terkait: ADR 0002, `docs/specs/rag-chef-resep-indonesia.md` (A5, A14)

## Keputusan

`rag.retrieve._search` menilai skor hibrida hanya atas kandidat yang dinominasikan dua indeks (`chunks_embedding_hnsw_idx`, `chunks_title_trgm_idx`), lalu membuktikan bahwa tidak ada chunk di luar kandidat yang bisa masuk atau mengubah urutan `limit` teratas. Kalau bukti gagal, ia jatuh ke `FULL_SEARCH_SQL`.

## Alasan

Statemen lama menghitung skor gabungan atas seluruh 29.610 chunk sebelum `ORDER BY`, sehingga indeks HNSW tidak bisa mengurutkan apa pun dan setiap retrieval membayar sequential scan (~0,38 s di `EXPLAIN ANALYZE`). Versi kandidat memangkas itu, tetapi cap kandidat tidak gratis: query `resep` pernah mengembalikan `sapi:548` ("Rawon Sapi Resep Emak") di posisi pertama, padahal similaritas judulnya 0,286 (di bawah ambang `%`) dan jaraknya 0,651 (di luar 600 tetangga terdekat), jadi chunk itu di luar kedua cabang. Menilai kandidat saja akan diam-diam menjawab dua belas chunk yang berbeda.

## Bukti guard

Sisi trigram exact: cabang mengurutkan setiap judul yang lolos `%` menurut similaritas sebelum cap, jadi chunk yang terbuang punya `similarity <= similarity_cut`.

Sisi HNSW tidak exact: dengan `hnsw.ef_search = 600` dan `LIMIT 600`, jarak ke-600 yang dilaporkan adalah batas atas jarak ke-600 sebenarnya, bukan batas bawah jarak chunk yang terlewat. Terbukti: `masakan` membuang empat id dari top-600 exact, yang terdekat 0,1652 sementara cut yang dilaporkan 0,1928. Karena itu batas dari cabang HNSW tidak pernah dipakai sebagai tepi bawah band.

Dua pemeriksaan:

1. Skor ke-12 di atas `vector_weight + lexical_weight * similarity_cut` tidak mungkin dicapai chunk terbuang bahkan pada jarak nol, jadi baris hasil cap berdiri tanpa query tambahan.
2. Di bawah plafon itu, hanya chunk dengan `distance < 1 - (twelfth - lexical_weight * similarity_cut) / vector_weight` yang masih bisa menang; satu query `EXISTS` exact atas `chunks` menentukan apakah ada non-kandidat di band itu (inklusif, supaya seri tidak lolos). Tidak ada baris di band berarti dua belas hasil cap sama dengan dua belas hasil full scan.

Query band memakai range jarak sekuensial yang tidak bisa dijawab indeks HNSW (~0,08 s), lebih murah daripada statemen penuh ~0,21 s. Ragu apa pun — cabang vektor tidak penuh, baris kurang dari `limit`, tidak ada similarity cut — mengembalikan `False` dan pemanggil membayar statemen penuh.

## Batas

Bobot dibulatkan ke enam digit signifikan literal SQL sebelum statemen dibangun, dan pasangan yang sama dipakai guard; float mentah dari pemanggil bisa membuat guard mempercayai nilai yang tidak pernah diskor SQL. `evals.recall.evaluate` meneruskan bobotnya sendiri lewat `retrieve`, jadi tuning mengubah satu argumen, bukan SQL.

## Riwayat

Keputusan awal hibrida dan angka hit-rate 0,167 ada di ADR 0002. Guard ini menggantikan versi yang memakai jarak maksimum cabang HNSW sebagai tepi bawah band; angka itu bukan batas bawah jarak chunk yang terlewat, jadi buktinya tidak sah.
