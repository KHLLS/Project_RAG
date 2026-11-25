# 0005 Embedding Qwen3 0.6B lewat Kenari, koki dan guardrail tetap OpenCode Go

**Status:** accepted — keputusan pemilik 26 Nov 2026; kolom bayangan dibuat, backfill 29.610 chunk selesai, indeks HNSW aktif, recall 19/25 = 0,76, G1 0,461 detik, G2 1,101 detik. Review kode independen masih gerbang terpisah, bukan status ADR.
**Tanggal:** 2026-11-26
**Terkait:** ADR 0001 (superseded), ADR 0003 (koki OpenCode Go), ADR 0004 (guardrail JeV)

## Context

ADR 0001 sempat menjadikan Kenari satu gateway untuk semua model, lalu ADR 0003/0004 memindahkan koki dan guardrail ke OpenCode Go. Embedding tetap lokal: `paraphrase-multilingual-MiniLM-L12-v2`, 384 dimensi. Model itu memuat bobot `17 detik` pada proses baru dan menahan sekitar `1 GB` memori; pemanasan hanya memindahkan biaya ke latar belakang.

Pemilik 26 Nov 2026 meminta embedding memakai `qwen3-embedding-0.6b` lewat API Kenari, bukan model lokal, karena pemuatan lokal lambat. Ini override jadwal `pm` yang menaruh kolom bayangan di W50 mulai 30 Nov 2026; pemilik meminta pekerjaan itu 26 Nov. Probe langsung: HTTP 200, 1024 dimensi, norm 1.0; median query `0,742 detik`; batch 64 `3,693 detik`; koleksi 29.610 chunk.

## Decision

Embedding runtime memakai Kenari `/embeddings` dengan model `qwen3-embedding-0.6b` (1024 dimensi). Koki tetap `deepseek-v4.1-flash` di OpenCode Go dan guardrail tetap `jev-1.14` di OpenCode Go; ADR 0003/0004 tidak berubah. Kenari dihidupkan kembali **hanya untuk embeddings**, bukan sebagai gateway tunggal.

Skema memakai kolom bayangan `chunks.embedding_qwen vector(1024)` dan indeks HNSW baru `chunks_embedding_qwen_hnsw_idx`; kolom `chunks.embedding vector(384)` serta indeks lamanya tidak diubah. Kode retrieval membaca kolom baru; rollback aplikasi cukup kembali ke commit sebelum switch tanpa DDL terbalik, dan backfill bisa dihentikan tanpa menyentuh vektor lama.

Alasan memilih kolom bayangan, bukan rename: rename memaksa rollback DDL, mengubah nama yang dipakai tes EXPLAIN, dan membuat satu kesalahan migrasi berpotensi menghilangkan jalur lama. Kolom bayangan menambah satu kolom dan satu indeks, tetapi memisahkan data lama dan baru dengan jelas.

## Consequences

Yang mudah: tidak ada lagi unduhan/pemuatan bobot di jalur jalan; satu request API per query; backfill idempoten per batch 64; rollback tersedia karena kolom 384 dan indeksnya tetap ada.

Yang sulit: setiap query membayar sekitar `0,74 detik` tambahan. G1 `retrieval_core p50 ≤0,5 detik` terukur `0,461 detik`; G2 `ask_end_to_end p50 ≤1,2 detik` terukur `1,101 detik` dari 10 sampel setelah pemanasan, embedding sekali per query tanpa retry. Recall 25 query `19/25 = 0,76`, tidak turun dari `0,72`. `NOT NULL` ditahan sampai review independen; tidak ada ambang yang diturunkan diam-diam.

Yang tidak boleh dilakukan: memakai Kenari untuk koki/guardrail tanpa ADR baru; menampilkan vektor mentah atau kunci di log; menghapus kolom `embedding` lama sebelum evaluasi recall selesai.
