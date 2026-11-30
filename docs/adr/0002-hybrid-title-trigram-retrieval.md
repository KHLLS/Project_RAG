# ADR 0002 — Retrieval hibrida vektor dan trigram judul

- Status: accepted
- Tanggal: 2026-11-24
- Terkait: A14, OPEN-7, `docs/sprint/2026-W48.md`

## Keputusan

Gabungkan dua sinyal dalam satu query SQL: cosine dari embedding 384 dimensi dan similaritas trigram pada `chunks.title`. Bobot awal 0,5 untuk masing-masing, diurutkan sebelum pembatasan 12 potongan.

## Alasan

Vektor murni menghasilkan hit-rate@5 0,167 pada 24 judul held-out, jauh di bawah target 0,70; trigram menangkap variasi ejaan dan nama hidangan yang model embedding multilingual lewatkan.

## Batas

`pg_trgm` sudah tersedia di image `pgvector/pgvector:pg17`, jadi ini bukan dependency baru. Indeks HNSW tetap dipakai untuk kandidat vektor bila diperlukan; evaluasi menentukan apakah scan hibrida penuh sudah cukup cepat pada 29.610 baris.

## Jalan koreksi

Bila hit-rate masih di bawah 0,70 setelah tuning bobot, `pm` membuka gerbang scope baru untuk reranker atau query-rewriting. Target tidak diturunkan diam-diam.
