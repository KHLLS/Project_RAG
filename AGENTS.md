# Project agent lanes — RAG Chef Resep Indonesia

Stack: Python 3 + LangChain (`langchain-core` LCEL, ADR 0006) + Qwen3 via Kenari embeddings (ADR 0005) + PostgreSQL/pgvector + Streamlit + evals (`evals/recall.py` + `evals/guardrail.py`).
Satu sumber kebenaran: `docs/specs/rag-chef-resep-indonesia.md`. Baca itu sebelum mengubah apa pun.

## Lanes (file ownership)

| Agent | Owns |
|---|---|
| data | `db/`, `sql/`, `ingest/`, `scripts/` untuk ingest, `tests/ingest/` |
| backend | `api/`, retrieval service, `tests/api/` |
| ai-eng | `rag/`, `prompts/`, `guardrails/`, `evals/`, `tests/rag/` |
| frontend | `ui/`, `tests/ui/` — hanya setelah gerbang desain terisi |
| reviewer | read-only; tidak mengubah berkas |
| lead (Hermes) | `docs/specs/`, `docs/design/`, `docs/sprint/`, `AGENTS.md`, `README.md`, `docs/PROGRESS.md` |

Satu tugas, satu pemilik. Butuh perubahan di luar fence tulis `NEEDS: <lane> <apa>`. Jangan dua lane menyentuh berkas yang sama.

## Fakta yang wajib diketahui semua lane

- Dataset: `data/raw/dataset-*.csv`, 8 file, 15.641 baris, header `Title,Ingredients,Steps,Loves,URL`. Tidak di-track git.
- `recipe_id = <kategori>:<nomor baris>`. `Loves`/`URL` = metadata sitasi, bukan ranking.
- Embedding `qwen3-embedding-0.6b` lewat API Kenari, 1024 dimensi, L2-normalized, batch maksimum 64; kolom aktif `chunks.embedding_qwen vector(1024)`, cosine + HNSW. Kolom lama `chunks.embedding vector(384)` tetap sebagai rollback sampai recall dan G2 terukur (ADR 0005).
- Dua chunk per resep: `bahan` dari `Ingredients`, `langkah` dari `Steps`; satu chunk `lengkap` bila salah satu kosong. Unik pada (`recipe_id`, `chunk_type`).
- Held-out 5% per kategori, dikelompokkan per judul ternormalisasi (lowercase), seed tetap, tidak di-index.
- Retrieval: 12 chunk → grup per `recipe_id` → top-3 resep + semua chunk-nya.
- Guardrail: gate memakai `noul`/`score`, bukan `confidence`. `PASS` lanjut; `BLOCK` dan `REVIEW` sama-sama jawaban standar tanpa LLM judge.
- JANGAN commit, JANGAN push — lead yang commit. JANGAN menyalakan Docker atau service lokal berat; itu pemilik.
- Rahasia di environment, bukan di berkas. Jangan tulis kunci apa pun ke repo, log, atau laporan.

## Urutan kerja

1. Baca spec + sprint minggu berjalan.
2. Pakai skill yang sesuai jenis tugas: `codebase-design` + `tdd` + `clean-code` untuk kode/data, `rag-evaluation` untuk evaluasi, `postgres-pgvector` untuk skema dan query.
3. Kerjakan satu permukaan/brief saja.
4. Laporkan: berkas yang diubah + alasan satu baris + perintah verifikasi yang dijalankan + output aslinya.
