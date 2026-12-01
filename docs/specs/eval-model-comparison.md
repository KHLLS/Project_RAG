# Perbandingan model LLM dan embedding (offline eval)

**Status:** sudah diukur 1 Des 2026 (arahan pemilik, di luar sprint). Angka ada di `docs/reports/`; pemilihan model tetap keputusan pemilik.
**Tanggal:** 30 Nov 2026
**Pemilik kerja:** `ai-eng`

## Tujuan

Menghasilkan satu tabel yang bisa dibaca pemilik tentang bagaimana kualitas jawaban berubah ketika model koki diganti, dan bagaimana kualitas pencarian judul berubah ketika model embedding diganti. Setiap sel diukur ulang beberapa kali (cross-validation) supaya angka tunggal yang kebetulan bagus tidak dikira kesimpulan.

## Bukan tujuan

- Mengubah jalur produksi. Tidak ada model default yang diganti di `rag/config.py` oleh eval ini.
- Mengukur jalur hibrida SQL (`rag/retrieve.py`) dengan kolom `embedding_qwen` sungguhan. Itu butuh container pgvector hidup dan backfill kolom baru; dievaluasi terpisah.
- Menyetel biaya token atau memilih model untuk guardrail. `jev-1.14` tetap model gate di semua percobaan.
- Menyimpulkan mana yang "terbaik". Eval menyajikan angka; keputusan model milik pemilik.

## Definisi metrik

### Bagian A — model chat

Konteks retrieval dibekukan: setiap pertanyaan memakai tiga resep yang sama dari `data/raw/*.csv`, dirender `prompts.chef.render_context`, dan dikirim ke semua model. Jadi yang berubah hanya model chat, bukan konteksnya.

| Metrik | Definisi |
|---|---|
| `pass_rate` | fraksi jawaban yang `gate_output(...).verdict == pass` |
| `grounded` | nilai sinyal `grounded` dari guardrail (0..1), dirata-rata |
| `fabrication` | nilai sinyal `fabrication` (0..1), dirata-rata |
| `latency_s` | waktu dari kirim sampai jawaban utuh, per panggilan |
| `words` | jumlah kata jawaban setelah `chef.cap_words` (batas produksi) |

Model: `deepseek-v4.1-flash` (baseline produksi), `glm-5.3-flash`, `kimi-k3`, `qwen3.8-flash`. Semua dari OpenCode Go. Model Claude, GPT, dan Gemini tidak dipakai.

Cross-validation: lima pertanyaan berbeda, masing-masing diulang 3 kali. Laporan menyajikan rata-rata per model plus sebaran per pertanyaan (min, max, simpangan baku), dan `pass_rate` dihitung atas 15 sampel.

### Bagian B — model embedding

Tidak memakai database. Himpunan indeks adalah judul `split_heldout(..., SEED)` dari `db/ingest/load`, himpunan kueri adalah judul held-out. Untuk setiap model:

1. Embed semua judul indeks dan semua judul kueri.
2. Untuk setiap kueri, urutkan judul indeks dengan cosine, ambil 5 teratas.
3. Hit bila ada judul teratas dengan `jaccard(kueri, judul) >= 0.5` (fungsi yang sama dengan `evals.recall`, bukan salinan aturan).

| Metrik | Definisi |
|---|---|
| `recall_at_5` | fraksi kueri yang punya minimal satu hit di 5 teratas |
| `dim` | `len(vector)`, diukur bukan diasumsikan |
| `embed_latency_s` | waktu per batch 64 judul |

Model: `qwen3-embedding-0.6b` (Kenari, yang sekarang dipakai) dan `qwen3-embedding-8b` (OpenCode Go). Keduanya keluarga Qwen, jadi perbedaan yang terukur adalah ukuran model, bukan keluarga.

Cross-validation: kueri dibagi 5 lipatan sama besar; recall dilaporkan per lipatan, lalu rata-rata, min, max.

## Keluaran

- `docs/reports/model-comparison.json` — angka mentah per sampel.
- `docs/reports/model-comparison.csv` — satu baris per sampel.
- `docs/reports/model-comparison.html` — satu halaman mandiri tanpa CDN, berisi tabel Bagian A dan B.
- Tangkapan layar HTML penuh ke `docs/reports/screen/` untuk arsip.

## Acceptance criteria

1. `python -m evals.model_compare --help` jalan tanpa menyentuh jaringan.
2. Unit test untuk pemilihan lipatan, cosine ranking, dan agregasi lulus tanpa memanggil gateway.
3. `pytest -q tests` tetap 636 passed, 10 skipped atau lebih (tes baru menambah, tidak mengurangi).
4. Tidak ada kunci API yang tercetak di stdout, log, JSON, atau HTML.
5. HTML dapat dibuka tanpa jaringan dan memuat kedua tabel.
6. Angka yang dilaporkan di chat adalah keluaran perintah yang benar-benar dijalankan, disertai hash commit dan path JSON.

## Risiko

- Guardrail tidak deterministik: `pass_rate` bisa bergeser antar ulangan. Karena itu 3 ulangan dan sebaran dilaporkan.
- Rate limit gateway pada 15 ribu embedding. Runner memakai batch 64 dengan jeda dan bisa diulang per bagian (`--only emb`).
- Kualitas judul tidak sama dengan kualitas jawaban akhir: Bagian B mengukur retrieval judul saja, bukan jawaban gabungan.
