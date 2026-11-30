# 01: Percepat `_search` hybrid tanpa mengubah peringkat

**What it delivers:** setelah pemanasan embedding aktif, dua panggilan `retrieve("resep ayam goreng")` berturut-turut dalam satu proses lebih cepat: p50 10 sampel `≤0,5 detik`, dengan daftar resep, skor, dan urutan yang sama seperti SQL lama.

**Blocked by:** None. `pm` sudah memutuskan masuk W49/Sprint 2 pada 2026-12-06. Pemanasan embedding dan launcher repo sudah selesai sebagai tiket terpisah.

**Gerbang pasca-migrasi (keputusan `pm` 26 Nov 2026):** G1 `retrieval_core p50 ≤0,5 detik` tetap angka tiket ini; G2 `ask_end_to_end p50 ≤1,2 detik` diukur 10 sampel dalam satu proses setelah pemanasan, hanya setelah vektor 1024 terpasang, dengan embedding sekali per query tanpa retry. G2 tidak boleh diisi perkiraan `0,34 + 0,74`; bila tidak terukur, flip 1024 ditahan. Rincian di `docs/sprint/2026-W49.md` baris 109.

**Status:** reviewer putaran keempat `Verdict: ship` untuk SQL hybrid; commit lokal disusun, merge ke `main` menunggu pemilik. G2/recall Qwen masih gerbang migrasi 1024, bukan verdict ulang tiket SQL ini.

## Konteks terukur

- Distribusi 10 panggilan setelah pemanasan lewat `run_streamlit.py`: `0,87 / 0,49 / 0,49 / 0,53 / 0,62 / 0,60 / 0,55 / 0,56 / 0,55 / 0,58 detik`; p50 `0,56 detik`.
- Pengukuran tahap: `connect 0,016–0,177`, `ensure_embedded 0,057–0,075`, embed query `0,021–0,051`, `_search` SQL `0,509–0,685`, fetch chunks `0,002–0,003 detik`.
- Akar: `rag/retrieve.py` lama menghitung `embedding <=> %s::vector` dan `similarity(title, %s::text)` untuk seluruh 29.610 chunk di subquery sebelum `ORDER BY`, sehingga indeks HNSW tidak dipakai untuk pengurutan. Angka 1.503 pada catatan awal adalah jumlah judul, bukan jumlah chunk.
- Indeks yang sudah ada: `chunks_embedding_hnsw_idx` (`vector_cosine_ops`) dan `chunks_title_trgm_idx` (`gin_trgm_ops`).

## Fence

Boleh: `rag/retrieve.py`, `tests/rag/test_retrieve.py`, dan — hanya bila EXPLAIN membuktikan perlu — satu berkas `db/migrations/004_*.sql` beserta tes migrasinya. Dilarang: `ui/`, `rag/answer.py`, `rag/client.py`, `guardrails/`, `prompts/`, `docs/`, `README.md`, `.env`, dependency baru, commit, push, dan apply DDL ke database live. Bila perlu migrasi, tulis berkasnya lalu `NEEDS: lead apply migrasi`.

Pakai skill: `codebase-design`, `tdd`, `rag-evaluation`, `karpathy-guidelines`, `antislop`, `project-nlp-ops`.

## Acceptance criteria

- [x] EXPLAIN ANALYZE sebelum dan sesudah disertakan. Sebelum: `Seq Scan on chunks rows=29610`, `359,135 ms`. Sesudah perbaikan pertama: `Index Scan chunks_embedding_hnsw_idx rows=600` + `Bitmap Index Scan chunks_title_trgm_idx`, `37,566 ms`, lalu `Bitmap Index Scan chunks_pkey rows=897`, `12,559 ms`. Verifikasi ulang pasca-perbaikan reviewer: kandidat `Index Scan chunks_embedding_hnsw_idx rows=600` + trigram `61,204 ms`, skor `Bitmap Index Scan chunks_pkey rows=897` `15,341 ms`, `JUMLAH_KANDIDAT 897`. Perintah dan angka lengkap: `verify_sql_explain.py` lewat `verify_sql_reviewer_fix_final.py`.
- [x] Rumus skor tidak berubah: `VECTOR_WEIGHT * (1 - distance) + LEXICAL_WEIGHT * lexical_score`, dengan kedua bobot masih konstanta modul dan `float()` sebagai gate. Urutan akhir tetap `score DESC, distance ASC, recipe_id ASC, chunk_type ASC`; `CHUNK_LIMIT=12`, `RECIPE_LIMIT=3`.
- [x] Tes lama `test_higher_hybrid_score_outranks_a_closer_vector`, `test_best_score_is_the_highest_chunk_score_and_distance_the_lowest`, `test_equal_scores_fall_back_to_distance_then_first_seen`, `test_search_sql_fuses_cosine_and_title_trigram_with_both_weights`, `test_search_sql_orders_by_hybrid_score_before_distance`, dan tes dedupe A19 tetap lulus tanpa dimodifikasi.
- [x] Tes baru mengunci jumlah kandidat yang dinilai: untuk query dengan satu judul dominan, hanya kandidat dari HNSW/trigram yang masuk penghitungan skor; tes harus gagal bila subquery penuh dikembalikan.
- [x] p50 10 sampel baru dalam satu proses setelah pemanasan `≤0,5 detik`. Perbaikan pertama: `0,55 / 0,22 / 0,21 / 0,20 / 0,19 / 0,25 / 0,22 / 0,20 / 0,19 / 0,27 detik`, p50 `0,22 detik`. Verifikasi ulang pasca-perbaikan reviewer: `0,47 / 0,23 / 0,23 / 0,23 / 0,23 / 0,23 / 0,24 / 0,22 / 0,23 / 0,30 detik`, median `0,23 detik`; Angka pertama `0,47 detik` bukan gerbang karena p95 tidak dipakai. Kedua distribusi berada di bawah `0,5 detik`.
- [x] Eval recall produksi (`evals/recall.py` lewat wrapper yang ada) tidak turun dari baseline `hit_rate 0,72`. Verifikasi lead: `hits 18/25`, `hit_rate 0,72`, spec @5 `0,76`.
- [x] `pytest -q` dan `compileall -q rag tests` lulus; secret scan bersih. Verifikasi perbaikan pertama: `491 passed in 5,78s`, `COMPILEALL_OK`. Verifikasi ulang pasca-perbaikan reviewer: `507 passed in 8,67s` (termasuk lima regresi top-12 berbasis DB) dan compileall `EXIT 0`. Working-tree diff terhadap HEAD `2ccd98f` ber-hash `8a1a1ee1841905b6915ea18f6612bf1b83685e9611a15a57494628abb0a84551`; output lengkap `C:/Users/kahli/AppData/Local/hermes/profiles/lead/cache/scratch/verification_sql_reviewer_fix_final.txt`. Belum ada commit/push.

## Bukti yang harus dikembalikan lane

Perintah EXPLAIN, ke sepuluh angka latency, p50/p95, angka recall, jumlah tes, dan `git diff --stat` sesuai fence. Jangan mengklaim reviewer `ship`; verdict review menyusul setelah lead memverifikasi.
