# PROGRESS — RAG Chef Resep Rumahan Indonesia

## 24 Nov 2026

- Repo belum ber-git. **Selesai:** `git init -b main` + commit lokal pertama `770d3a3` — `docs: initialize spec, sprint, design mockup and agent lanes`.
- Isi commit: spec `designed`, sprint W48, design doc, mockup HTML final (`b4d3fa8b…03dd58`), enam screenshot, `README.md`, `AGENTS.md`.
- Data mentah 8 CSV / 15.641 baris sengaja tidak di-track; cara unduh ulang ada di `README.md`.
- Belum ada kode aplikasi, test, atau lane OpenCode yang di-dispatch.
- Belum ada `Verdict: ship`; lead tidak merge dan tidak push.

## Langkah berikutnya

1. Lane `data`: skema `chunks` (`vector(384)`, cosine + HNSW) + ingest 8 CSV + held-out 5% per grup judul.
2. Lead verifikasi diff + angka, lalu minta `reviewer` memberi verdict.
3. Lane `ai-eng`/`backend` mengikuti setelah kontrak ingest stabil. UI Streamlit masuk sprint 2 dengan acuan mockup HTML.

Prasyarat pemilik yang masih terbuka: container pgvector + DSN, kunci OpenRouter.
