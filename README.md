# RAG Chef Resep Rumahan Indonesia

Prototype chatbot RAG untuk resep masakan rumahan Indonesia. Judul riset: **Implementing RAG with LangChain and pgvector for Indonesian Home Cooking Recipes**.

Status: **active / implemented** — ingestion, retrieval hibrida, guardrail System One, orkestrasi `langchain-core`, dan UI Streamlit sudah berjalan (lihat `docs/specs/rag-chef-resep-indonesia.md` dan `docs/adr/`).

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
| Orkestrasi | LangChain (`langchain-core` LCEL: `BaseRetriever`, `ChatPromptTemplate`, `BaseChatModel` — ADR 0006) |
| Embedding | `qwen3-embedding-0.6b` lewat API Kenari `/embeddings`, 1024 dim, L2, batch 64 (ADR 0005) |
| Vector store | PostgreSQL + pgvector (`embedding_qwen` 1024-dim aktif, cosine, HNSW) + `pg_trgm` |
| LLM koki | model `deepseek-v4.1-flash` lewat OpenCode Go chat completions (`OPEN-1`, ADR 0003) |
| Guardrail | System One `jev-1.14` lewat OpenCode Go (`OPEN-2`, `OPEN-3`, ADR 0004) |
| UI | Streamlit di `ui/`; jalankan lewat `python run_streamlit.py` agar `.env` dimuat lebih dulu |
| Evaluasi | `python -m evals.recall` (`production.hit_rate`) + `python -m evals.guardrail` (uji berlabel System One `jev-1.14`) |
| Data prep | Python stdlib `csv` + Kaggle CLI |

## Database lokal pgvector

Container proyek ini bernama `nlp-pgvector`, image `pgvector/pgvector:pg17`, port host `5433`, volume `nlp-pgvector-data`. Lead membuatnya 24 Nov 2026 atas permintaan pemilik. Migrasi `001`–`005` sudah dijalankan ke database `nlp_recipes`; kolom aktif `chunks.embedding_qwen` memakai `vector(1024)` dengan indeks HNSW `chunks_embedding_qwen_hnsw_idx` (`vector_cosine_ops`) dan indeks trigram `chunks_title_trgm_idx`, sedangkan kolom lama `chunks.embedding vector(384)` dipertahankan sementara sebagai rollback sampai evaluasi tuntas (ADR 0005). Ekstensi vector yang terpasang versi `0.8.7`.

Aplikasi membaca alamat database dari variabel environment `PG_DSN`. Nilainya dibuat saat container dibuat dan sengaja tidak ditulis ke repo, README, atau chat. Bila environment hilang, pemilik bisa membuat ulang container dengan variabel `POSTGRES_PASSWORD` pilihan sendiri lalu mengekspor `PG_DSN` dengan user, host, port, dan nama database yang sama.

```bash
export PG_DSN='postgresql://nlp:[REDACTED]@127.0.0.1:5433/nlp_recipes?sslmode=disable'
```

Jangan menaruh `<password>` asli di file yang masuk git.

Salin `.env.example` ke `.env` lalu isi nilai lokal Anda di sana. Embedding memakai API Kenari: isi `KENARI_BASE_URL`, `KENARI_API_KEY`, dan opsional `KENARI_EMBEDDING_MODEL` (default `qwen3-embedding-0.6b`). Untuk menyalakan UI, jalankan `python run_streamlit.py`; launcher memuat `.env` sebelum aplikasi dan tetap menyiapkan klien embedding di latar belakang, tanpa memuat bobot lokal. Perintah `streamlit run ui/app.py` langsung tidak memuat `.env` ke `os.environ`, jadi konfigurasi embedding tidak aktif.

## Cara Menjalankan (Docker + Lokal)

1. Clone repository dan masuk ke foldernya:

```bash
git clone https://github.com/KHLLS/Project_RAG.git
cd Project_RAG
```

2. Salin `.env.example` menjadi `.env`, lalu isi `OPENCODE_API_KEY`, `KENARI_API_KEY`, dan `KENARI_BASE_URL` (serta `POSTGRES_PASSWORD`/`PG_DSN` bila diubah).

3. Nyalakan database `pgvector` via Docker Compose (otomatis me-pull image `pgvector/pgvector:pg17` jika belum ada dan menjalankan migrasi `001`–`005`):

```bash
docker compose up -d
```

4. Siapkan environment Python dan muat data resep ke database:

```bash
python -m venv .venv
pip install -r requirements.txt
# letakkan CSV dataset di data/raw/ lalu jalankan:
python -m db.ingest.load
python -m db.ingest.backfill_qwen_embedding
```

5. Jalankan aplikasi Streamlit secara lokal:

```bash
python run_streamlit.py
```

Atau jalankan aplikasi + database sekaligus di Docker:

```bash
docker compose --profile app up -d
```

## Gerbang

1. `pm` mengisi scope → `scoped` (sudah).
2. `uiux` menghasilkan design doc + mockup HTML → `designed` (sudah).
3. Lane OpenCode mengerjakan kode; lead membaca diff dan menjalankan verifikasi.
4. `reviewer` memberi `Verdict: ship`; manusia yang merge. Lead tidak merge dan tidak push.

UI tidak boleh didelegasikan ke `frontend` sebelum `docs/design/rag-chef-resep-indonesia.md` dan mockup HTML ada — keduanya sudah ada.

Prasyarat lingkungan sudah terisi: `PG_DSN` ada di `.env`/environment sesi kerja, `OPENCODE_API_KEY` ada di `.env` (OpenCode Go untuk koki & guardrail, ADR 0003/0004), dan `KENARI_API_KEY`/`KENARI_BASE_URL` di `.env` (khusus embedding `qwen3-embedding-0.6b`, ADR 0005). Container pgvector sudah dibuat lead atas permintaan pemilik; rinciannya ada di bagian Database lokal pgvector. OpenRouter dan TypeSafe sudah dibatalkan; lihat ADR 0003, ADR 0004, dan ADR 0005.
