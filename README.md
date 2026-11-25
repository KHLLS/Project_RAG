# RAG Chef Resep Rumahan Indonesia

Prototype chatbot RAG untuk resep masakan rumahan Indonesia. Judul riset: **Implementing RAG with LangChain and pgvector for Indonesian Home Cooking Recipes**.

Status: **designed** — scope `pm` dan desain `uiux` sudah terisi, kode aplikasi belum ditulis. Lihat `docs/specs/rag-chef-resep-indonesia.md` sebagai satu-satunya sumber kebenaran.

## Data

Sumber: Kaggle `canggih/indonesian-food-recipes` (Cookpad, 23 Feb 2018). Delapan CSV ada di `data/raw/` dan sengaja **tidak** dimasukkan ke git: 15.641 baris, 13 MB, bisa diunduh ulang.

Fakta terukur 24 Nov 2026:

- Header: `Title,Ingredients,Steps,Loves,URL`
- Nol baris dengan kolom utama kosong
- 1.547 judul berulang (maksimal 87 baris per judul) — held-out 5% wajib dipisah per grup judul ternormalisasi, bukan per baris
- `Loves` dan `URL` hanya metadata sitasi, bukan sinyal ranking

Unduh ulang (butuh kredensial Kaggle pemilik; jangan menempelkan kunci di chat atau repo):

```bash
uvx kaggle datasets download -d canggih/indonesian-food-recipes \
  -p "C:/Users/kahli/Workspace/apps/Project_NLP/data/raw" --unzip
```

Endpoint HTTP langsung `https://www.kaggle.com/api/v1/datasets/download/...` mengembalikan 404; jalur yang berhasil adalah Kaggle CLI di atas.

## Stack yang disepakati

Full Python untuk kode aplikasi. Yang bukan Python hanya layanan eksternal.

| Lapisan | Pilihan |
|---|---|
| Orkestrasi | LangChain (Python) |
| Embedding | `qwen3-embedding-0.6b` lewat API Kenari `/embeddings`, 1024 dim, L2, batch 64 |
| Vector store | PostgreSQL + pgvector, cosine, HNSW |
| LLM koki | model `deepseek-v4.1-flash` lewat OpenCode Go chat completions (`OPEN-1`, ADR 0003) |
| Guardrail | System One `jev-1.14` lewat OpenCode Go (`OPEN-2`, `OPEN-3`, ADR 0004) |
| UI | Streamlit di `ui/`; jalankan lewat `python run_streamlit.py` agar `.env` dimuat sebelum pemanasan embedding |
| Evaluasi | recall@5 lewat SQL + DeepEval faithfulness |
| Data prep | Python stdlib `csv` + Kaggle CLI |

## Database lokal pgvector

Container proyek ini bernama `nlp-pgvector`, image `pgvector/pgvector:pg17`, port host `5433`, volume `nlp-pgvector-data`. Lead membuatnya 24 Nov 2026 atas permintaan pemilik. Migrasi `db/migrations/001_chunks.sql` sudah dijalankan ke database `nlp_recipes`; tabel `chunks` memakai `vector(384)`, indeks HNSW `vector_cosine_ops`, dan constraint unik `(recipe_id, chunk_type)`. Ekstensi vector yang terpasang versi `0.8.7`.

Aplikasi membaca alamat database dari variabel environment `PG_DSN`. Nilainya dibuat saat container dibuat dan sengaja tidak ditulis ke repo, README, atau chat. Bila environment hilang, pemilik bisa membuat ulang container dengan variabel `POSTGRES_PASSWORD` pilihan sendiri lalu mengekspor `PG_DSN` dengan user, host, port, dan nama database yang sama.

```bash
export PG_DSN='postgresql://nlp:[REDACTED]@127.0.0.1:5433/nlp_recipes?sslmode=disable'
```

Jangan menaruh `<password>` asli di file yang masuk git.

Salin `.env.example` ke `.env` lalu isi nilai lokal Anda di sana. Embedding memakai API Kenari: isi `KENARI_BASE_URL`, `KENARI_API_KEY`, dan opsional `KENARI_EMBEDDING_MODEL` (default `qwen3-embedding-0.6b`). Untuk menyalakan UI, jalankan `python run_streamlit.py`; launcher memuat `.env` sebelum aplikasi dan tetap menyiapkan klien embedding di latar belakang, tanpa memuat bobot lokal. Perintah `streamlit run ui/app.py` langsung tidak memuat `.env` ke `os.environ`, jadi konfigurasi embedding tidak aktif.

## Gerbang

1. `pm` mengisi scope → `scoped` (sudah).
2. `uiux` menghasilkan design doc + mockup HTML → `designed` (sudah).
3. Lane OpenCode mengerjakan kode; lead membaca diff dan menjalankan verifikasi.
4. `reviewer` memberi `Verdict: ship`; manusia yang merge. Lead tidak merge dan tidak push.

UI tidak boleh didelegasikan ke `frontend` sebelum `docs/design/rag-chef-resep-indonesia.md` dan mockup HTML ada — keduanya sudah ada.

Prasyarat lingkungan sudah terisi: `PG_DSN` ada di environment sesi kerja, dan `OPENCODE_API_KEY` ada di `.env` yang di-`gitignore`. Container pgvector sudah dibuat lead atas permintaan pemilik; rinciannya ada di bagian Database lokal pgvector. OpenRouter, TypeSafe, dan Kenari sudah dibatalkan; lihat `docs/adr/0003-opencode-go-chef-gateway.md` dan `docs/adr/0004-jev-systemone-guardrail.md`.
