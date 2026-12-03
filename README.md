# Tanya Resep · RAG Chef Resep Rumahan Indonesia

Chatbot RAG dan ReAct agent untuk resep masakan rumahan Indonesia, dibangun 100% dengan Python (Streamlit UI, LangChain Core, `sqlite-vec` + `FTS5`, dan guardrail System One).

Status: **active / deployed** — retrieval hibrida (`sqlite-vec` cosine + `FTS5` BM25 + RRF), ReAct agent 3 tools, ekstraksi bahan dari foto, guardrail System One, switcher/compare model di sidebar, serta deployment Railway (`rag-backend` + `streamlit-ui`).

## Data

Sumber: Kaggle `canggih/indonesian-food-recipes` (Cookpad, 23 Feb 2018). Delapan CSV ada di `data/raw/` dan sengaja **tidak** dimasukkan ke git: 15.641 baris, 13 MB, bisa diunduh ulang.

Fakta terukur:

- Header: `Title,Ingredients,Steps,Loves,URL`
- Nol baris dengan kolom utama kosong
- 1.547 judul berulang (maksimal 87 baris per judul) — held-out 5% dipisah per grup judul ternormalisasi, bukan per baris
- `Loves` dan `URL` hanya metadata sitasi, bukan sinyal ranking

Unduh ulang (butuh kredensial Kaggle pemilik; jangan menempelkan kunci di chat atau repo):

```bash
uvx kaggle datasets download -d canggih/indonesian-food-recipes \
  -p "data/raw" --unzip
```

## Stack

Full Python untuk kode aplikasi. Yang bukan Python hanya layanan AI eksternal.

| Lapisan | Pilihan |
|---|---|
| Orkestrasi & Agent | `langchain-core` (LCEL + `RunnableParallel`) & tool-calling ReAct agent (`rag/agent.py`, 3 tools: `cari_resep`, `detail_resep`, `jelajahi_koleksi`) |
| Vector store | Embedded SQLite + `sqlite-vec` (`vec0` cosine `1024`-dim) + `FTS5` BM25 dengan Reciprocal Rank Fusion (`data/recipes.db`, `29.610` chunks) |
| Embedding | `qwen3-embedding-0.6b` lewat API Kenari `/embeddings`, 1024 dim, L2 |
| LLM & Vision | Default `deepseek-v4.1-flash` lewat OpenCode Go (`chat/completions`), bisa diganti/ditambah & dibandingkan dari sidebar UI |
| Guardrail | System One `jev-1.14` lewat OpenCode Go (`guardrails/systemone.py`) — input & output gate |
| Backend HTTP | `python -m rag.server` (`GET /health`, `POST /ask`) |
| UI | Streamlit (`ui/app.py`, launcher lokal `python run_streamlit.py`) — chat, unggah/kamera foto bahan, pilih/tambah model, dan **Bandingkan Model** |
| Evaluasi & Tes | `pytest -q` (`684 passed`), `python -m evals.recall`, `python -m evals.guardrail` |

## Vector DB (`sqlite-vec`)

Retrieval produksi dan lokal memakai database tertanam SQLite di `data/recipes.db` (`rag/sqlite_store.py`), sehingga tidak membutuhkan container database terpisah:

- Tabel `chunks` + virtual table `chunks_vec` (`vec0`, `embedding float[1024] distance_metric=cosine`) + virtual table `chunks_fts` (`fts5`).
- File `data/recipes.db` di-ignore di `.gitignore` karena ukurannya (`~141.5 MB`) melebihi batas file GitHub.
- Variabel kontrol opsional:
  - `SQLITE_DB_PATH`: override path ke `recipes.db`
  - `RAG_STORE`: `sqlite` (otomatis aktif jika `data/recipes.db` ada) atau `postgres` (mode fallback bila memakai `PG_DSN`)

## Cara Menjalankan (Lokal)

1. Clone repository dan masuk ke foldernya:

```bash
git clone https://github.com/KHLLS/Project_RAG.git
cd Project_RAG
```

2. Buat virtual environment dan install dependensi:

```bash
python -m venv .venv
pip install -r requirements.txt
```

3. Salin `.env.example` menjadi `.env`, lalu isi `OPENCODE_API_KEY`, `KENARI_API_KEY`, dan `KENARI_BASE_URL`.

4. Pastikan `data/recipes.db` tersedia di folder `data/` (atau arahkan `BACKEND_URL` ke backend Railway yang sudah aktif).

5. Jalankan UI Streamlit secara lokal:

```bash
python run_streamlit.py
```

*(Opsional)* Jalankan HTTP backend secara terpisah:

```bash
python -m rag.server
```

## Deployment (Railway)

- **`rag-backend`**: menjalankan `python -m rag.server` dengan `data/recipes.db` (`sqlite-vec` + `FTS5`) dan variabel `OPENCODE_API_KEY`, `KENARI_API_KEY`, `KENARI_BASE_URL`, `PROJECT_NLP_WARM_EMBEDDINGS=1`.
- **`streamlit-ui`**: menjalankan `streamlit run ui/app.py --server.port $PORT --server.address 0.0.0.0 --server.headless true --browser.gatherUsageStats false` dengan `BACKEND_URL` mengarah ke URL publik `rag-backend`.
