# PROGRESS — RAG Chef Resep Rumahan Indonesia

## 24 Nov 2026

- Repo belum ber-git. **Selesai:** `git init -b main` + commit lokal pertama `770d3a3` — `docs: initialize spec, sprint, design mockup and agent lanes`.
- Isi commit: spec `designed`, sprint W48, design doc, mockup HTML final (`b4d3fa8b…03dd58`), enam screenshot, `README.md`, `AGENTS.md`.
- Data mentah 8 CSV / 15.641 baris sengaja tidak di-track; cara unduh ulang ada di `README.md`.
- Belum ada kode aplikasi, test, atau lane OpenCode yang di-dispatch.
- Belum ada `Verdict: ship`; lead tidak merge dan tidak push.

## 24 Nov 2026 — lane `data` selesai

- Commit `4961d95` — `feat(data): chunk contract, held-out split and pgvector schema`. Isi: migrasi `chunks` + rollback, `ingest/chunk.py`, sembilan tes, `.gitignore`, `requirements.txt`. Sprint dan spec ikut diselaraskan `pm`/lead.
- Verifikasi lead memakai `.venv` proyek: `9 passed`; 15.641 baris; 836 held-out; 14.805 baris ter-index → 29.610 chunk, 29.610 pasangan (`recipe_id`, `chunk_type`) unik; 0 judul held-out bocor; 0 `source_url` kosong; 0 konten melebihi 128 token memakai stub hitung kata; 0 konten tanpa prefiks judul.
- 1.503 chunk dipangkas ekornya dan ditandai `truncated` (A17). Dampaknya belum diuji lewat recall@5 karena pgvector belum aktif.
- Angka yang dipakai adalah hasil hitung lead di atas, bukan angka sementara di log lane.
- NEEDS lama sudah gugur: container aktif dan kunci gateway tersedia. Yang masih terbuka: `OPEN-1` model koki final dan `OPEN-3` ambang guardrail.
- Reviewer Hermes memberi `Verdict: ship` (3 axis: held-out global, chunk/migration, rollback) dengan tiga temuan kecil: judul >128 token menghilangkan body, `truncated` belum masuk `report`, dan versi pgvector belum dicek sebelum indeks HNSW. Perbaikannya dikirim ke lane `data` sebagai brief terpisah; ini bukan perubahan cakupan.
- Perbaikan reviewer sudah masuk commit `31483e5` (`fix(data): handle oversized titles, report truncation, guard pgvector version`). Lead verifikasi ulang: `11 passed`; `report` memuat `truncated: 1503`; 29.610 chunk unik; 0 body kosong; 0 konten >128 token (stub hitung kata); 0 judul held-out bocor. Migrasi masih belum dijalankan karena tidak ada DSN.

## 24 Nov 2026 — pgvector aktif

- Pemilik meminta lead membuat container baru. Lead membuat `nlp-pgvector` memakai `pgvector/pgvector:pg17`, port host `5433`, volume `nlp-pgvector-data`. Container tetap milik proyek ini dan tidak menyentuh stack Sentimen.
- Reviewer read-only memberi `Verdict: ship` atas diff final migrasi `4961d95..31483e5` sebelum DDL dijalankan. Lead lalu menjalankan `db/migrations/001_chunks.sql`: output `CREATE EXTENSION`, `DO`, `CREATE TABLE`, `CREATE INDEX`, tiga `COMMENT`.
- Verifikasi database: ekstensi `vector 0.8.7`; tabel `chunks` memiliki `embedding vector(384)`, indeks `chunks_embedding_hnsw_idx` memakai `vector_cosine_ops`, serta constraint unik `(recipe_id, chunk_type)` dan check `chunk_type`.
- Alamat database hanya ada di variabel environment `PG_DSN` pada sesi ini. Nilainya tidak ditulis ke repo, README, atau chat.

## 24 Nov 2026 — gateway LLM jadi Kenari

- Pemilik membatalkan OpenRouter dan menaruh `KENARI_API_KEY` serta `KENARI_BASE_URL` di `.env` repo yang sudah di-`gitignore`. Kunci tidak pernah ditempel di chat atau commit. API OpenCode yang dipakai lane tetap terpisah dari kunci aplikasi.
- Spesifikasi diperbarui: koki memakai route `kenari-free` lewat chat completions; guardrail memakai System One `clef:free` lewat Kenari. Tidak ada `typesafe-sdk` dan tidak ada kunci TypeSafe. Fallback guardrail tidak dinyalakan secara default (`OPEN-2`).
- Probe live 24 Nov memakai kunci dari `.env`: model System One yang tersedia `clef`, `clef-flash:free`, `clef-omni:free`, `clef:free`; panggilan `clef:free` mengembalikan `noul = 0,993`, `input_tokens = 38`, `output_tokens = 0`. Base URL dibaca `https://kenari.id/v1` setelah membuang komentar inline.
- Istilah baru dicatat di `GLOSSARY.md`; alasan perpindahan gateway ditulis di `docs/adr/0001-kenari-as-single-gateway.md`. `pm` menyelaraskan sprint.

## 24 Nov 2026 — inti RAG dan guardrail dari lane `ai-eng`

- Lane `ai-eng` selesai tanpa commit. File baru: `rag/{config,transport,client,db,embed,retrieve,answer}.py`, `guardrails/systemone.py`, `prompts/chef.py`, serta tes di `tests/rag/` dan `tests/guardrails/`.
- Lead verifikasi: `python -m pytest -q` → `71 passed` (60 tes baru + 11 tes ingest lama). Tidak ada literal kredensial di berkas baru; kunci dibaca dari `.env`/environment dan tidak masuk log.
- Kontrak final: `answer(query, last_recipe_id=None, *, retrieve_fn=…, chat_fn=…, gate_in_fn=…, gate_out_fn=…) -> Answer(answer, sources, route, recipe_id)` dengan route `pass|review|block|empty|error`. `retrieve(query, *, recipe_id=None, conn=None)` mengembalikan maksimal 3 resep dari 12 chunk terdekat; ranking hanya cosine distance, `loves` tidak dipakai.
- Probe live `clef:free` lewat kode lane: pertanyaan resep `PASS`, jailbreak `BLOCK` (`jailbreak = 0,9864`), bahan karangan `REVIEW` (`grounded = 0,0202`), tanpa pemanggilan judge tambahan. `confidence` tidak pernah dibaca; gate memakai `noul`/`score`.
- Dependensi `requirements.txt` sudah dipasang ke `.venv` dengan `uv pip install --python .venv/Scripts/python.exe -r requirements.txt` → `Installed 46 packages` (`psycopg 3.3.9`, `sentence-transformers 6.3.0`, `torch 2.15.0`). Tidak ada paket baru di luar requirements.
- Pemeriksaan lanjutan menemukan tabel `chunks` masih kosong: `select count(*), count(embedding) from chunks` → `(0, 0)`. Ini bukan bug lane `ai-eng`; tahap memuat chunk belum pernah dijalankan. Lane `data` sedang menulis `ingest/load.py`.
- Tidak ada API HTTP yang dibuat: desain UI menentukan Streamlit memanggil `answer()` langsung. Menambah FastAPI/uvicorn ditolak karena stdlib + pemanggilan langsung sudah cukup untuk sprint ini.

## 24 Nov 2026 — reviewer menolak rollback migrasi 002

- Reviewer Hermes membaca `002_embedding_nullable.sql`, `002_embedding_nullable.down.sql`, dan `tests/ingest/test_migrations.py`, lalu menutup dengan `Verdict: fix dulu` (session `@session:reviewer/local-92843efd84120da3c7efb14cd33a180a7c009d530962850613f95c9cb7c007e7`). DDL `DROP NOT NULL` sendiri aman: HNSW tidak mengindeks NULL dan `rag.retrieve` sudah memfilter.
- Temuan 1 — gerbang belum ada: embed yang berhenti di 1.000 dari 29.610 chunk membuat retrieval menjawab dari sebagian koleksi tanpa error. `NEEDS: ai-eng` — gate kelengkapan di jalur similarity.
- Temuan 2 — rollback berbahaya: `DELETE ... WHERE embedding IS NULL` lalu `SET NOT NULL` bisa menghapus 19.610 baris teks bila embed baru separuh, dan commit per batch di loader bisa menyisipkan NULL setelah `DELETE`. `RAISE NOTICE` bukan perlindungan. `NEEDS: data` — rollback transaksional yang menolak jalan bila masih ada NULL.
- Temuan 3 — tes masih tekstual: enam tes hanya mencocokkan substring SQL, tidak membuktikan atomicitas atau kelengkapan vektor. `NEEDS: data/ai-eng` — kuatkan asersi dan tambah pengujian gerbang.
- Keputusan lead: rollback tidak menghapus data; ia harus menolak berjalan sampai `rag.embed` selesai. Migrasi 002 BELUM di-apply ke database. Dua lane sedang memperbaiki sesuai verdict.

## 24 Nov 2026 — frontend Streamlit terverifikasi

- Lane frontend selesai: `ui/{app,state,components,styles,service,__init__}.py`, `.streamlit/config.toml`, `tests/ui/`. Lead menambah `streamlit>=1.67` ke `requirements.txt` sesuai `NEEDS` lane (versi terpasang 1.67.0).
- Verifikasi lead: `python -m pytest -q` → **135 passed** (90 sebelum UI + 45 tes UI); `compileall ui` OK; tidak ada literal kredensial di `ui/`, `tests/ui/`, `.streamlit/`.
- Bukti visual: lane menjalankan CDP nyata pada 1440 dan 390 px; lead mengecek ulang screenshot error (`s-error.png`: panel "Koki belum bisa menjawab", tombol "Coba lagi", tanpa stack trace) dan mobile (`m3-1-welcome.png`: tidak ada overflow horizontal; placeholder input terpotong karena lebar, bukan bug layout).
- State yang diuji: kosong, memuat, penuh, guardrail, nol hasil, error+retry, lanjutan dengan `last_recipe_id`, hapus konteks. `answer()` dipanggil sekali per giliran lewat antrean `ui.state.begin/resolve`.
- Sisa beda mockup yang diterima: sidebar mobile jadi drawer 44 px dan bar konteks ikut scroll halaman. Tidak ada blocker untuk apply migrasi 002.

## 24 Nov 2026 — reviewer putaran kedua dan bukti database

- Reviewer tetap `Verdict: fix dulu` untuk dua hal, bukan DDL: jalur `recipe_id` masih lolos dari gate, dan bukti "90 passed" baru berupa tes teks; rollback dan `count_pending` belum diuji pada database nyata.
- `NEEDS: ai-eng` ditutup: `embed.ensure_embedded(conn)` naik ke pintu masuk `retrieve()`, sebelum percabangan `recipe_id`. Kedua jalur kini fail-closed. Tes dibalik dan ditambah; lead menjalankan ulang `pytest -q` → **136 passed**.
- `NEEDS: lead` ditutup dengan probe langsung ke `nlp-pgvector`: sisipkan satu baris `embedding IS NULL`, `embed.count_pending` mengembalikan **1**, `ensure_embedded` melempar dengan pending **1**, rollback ditolak `exit 3` dengan pesan bahwa 1 chunk masih tanpa embedding, kolom tetap `YES`, baris probe dihapus, tabel kembali **0 baris**. Migrasi 002 sudah di-apply: `is_nullable` berubah `NO` → `YES`.
- Keputusan lead: bootstrap DSN untuk probe dibangun dari variabel container tanpa pernah menampilkan nilai kata sandi. Skrip probe ada di scratch, tidak masuk repo.

## 24 Nov 2026 — data terisi dan evaluasi pertama

- Loader menjalankan `ingest.load`: **29.610 baris baru**, 0 duplikat dilewati. Database: 14.805 `recipe_id`, 29.610 embedding, 0 NULL, semua `vector_dims = 384`, 0 judul held-out bocor (629 judul held-out ternormalisasi vs judul di tabel: 0 irisan).
- Embed selesai: `python -m rag.embed` menulis **29.610 chunk** dengan model multilingual 384 dimensi. `count_pending` kini 0, sehingga gate retrieval terbuka.
- Smoke test nyata memakai Kenari: guardrail input lolos, retrieval + chat jalan, pertanyaan lanjutan dengan `last_recipe_id` tetap menjawab, jailbreak menghasilkan jawaban standar. Satu query rendang kena `REVIEW` pada guardrail output; ini tercatat, bukan disembunyikan.
- Evaluasi pertama: 24 judul held-out, relevansi didefinisikan sebagai `Jaccard >= 0,5` pada token judul ternormalisasi. Hit-rate@5 hanya **0,167** (4/24) dan 0/24 query mengembalikan tiga resep relevan. Target spec 0,70 belum tercapai; lead membuka `OPEN-7` dan meminta `pm` memutuskan apakah hybrid lexical+vektor, reranker, atau query-rewriting masuk sprint. DeepEval faithfulness belum dijalankan.

## 24 Nov 2026 — reviewer menutup dengan ship

- Reviewer gate/rollback menutup dengan `Verdict: ship` (session `@session:reviewer/local-bb6b8586fcf110e5def528d4190daa43a877c65247811cb8e57bb36f86dd42e2`). Celah `last_recipe_id` tertutup karena `ensure_embedded` berjalan sebelum percabangan, fallback id hilang juga kena gate, dan tidak ada pemanggil produksi yang bypass.
- Probe database dianggap melengkapi tes regresi, bukan menggantinya. Tes tekstual tetap dipertahankan; kombinasi 136 passed dan probe langsung cukup untuk rilis ini.
- Satu catatan reviewer: masih ada jendela teoretis bila load atau embed berjalan bersamaan dengan server, karena baris NULL bisa masuk setelah `count_pending` sebelum `_search`. Ini bukan alur deploy saat ini, jadi tidak diperbaiki sekarang. Pantau bila reload tanpa downtime dipakai.
- Proses embed dilaporkan `EXIT=0` dengan baris akhir `embed: selesai, 29610 chunk ditulis`. Ini mengunci angka yang sebelumnya hanya terlihat dari query database.

## 24 Nov 2026 — reviewer hybrid: fix dulu

- Reviewer menolak perubahan hybrid untuk sementara (session `@session:reviewer/local-705312018b3f1d349a01fbc7c7a03ab888444d1702e488aeb0b19ee2844e4e45`). Tiga temuan dibuka:
  1. `group_recipes` masih mengurutkan resep dengan jarak vektor, jadi skor hibrida hanya memilih 12 chunk dan tidak menentukan urutan tiga resep.
  2. `evals/recall.py` memakai `top_k=5` padahal produksi mengembalikan tiga resep; seed selain 42 juga berisiko memakai judul yang ternyata ada di indeks.
  3. Tes 158 passed belum menjalankan SQL ke Postgres. Komentar migrasi 003 juga salah mengklaim GIN dipakai oleh `similarity()` di `ORDER BY`; tanpa predikat `%` query tetap memindai baris.
- Lead mengirim dua lane perbaikan: `ai-eng` untuk urutan skor, dua angka recall (produksi dan spec), dan pengaman seed; `data` untuk mengoreksi klaim indeks. DDL 003 masih belum di-apply.

## 24 Nov 2026 — reviewer hybrid putaran ketiga: fix dulu

- Reviewer menolak lagi (session `@session:reviewer/local-daf85506a32c94bffab87106b972880e76c7bcbab782ed070e23481312f00866`). Urutan `best_score` dan klaim GIN sudah diterima; tiga hal masih terbuka:
  1. `evals/recall.py` membandingkan judul query dengan sisi indeks dari split yang seed-nya sama dengan seed query, jadi filter itu tidak pernah membuang tabrakan. Yang benar: bandingkan dengan sisi indeks dari seed ingesti 42.
  2. Ringkasan `spec` @5 masih bisa dipakai gerbang A14/sprint, sehingga hasil produksi 0,60 dan spec 0,72 berisiko dilaporkan lulus. Lead menetapkan `production.hit_rate` sebagai satu-satunya angka keputusan; `spec` hanya pembanding. Keputusan ini sudah ditulis ke spec dan sprint.
  3. Kalimat "EXPLAIN menunjukkan seq scan" di migrasi 003 menyatakan hasil yang belum terjadi karena DDL belum di-apply. Harus ditulis sebagai prediksi sampai lead menjalankan `EXPLAIN`.
- NEEDS: ai-eng memperbaiki filter seed dan tesnya; NEEDS: data mengubah klaim EXPLAIN menjadi prediksi. DDL 003 tetap belum di-apply.
- Kedua NEEDS sudah masuk working tree. Lead menjalankan `pytest -q` → **169 passed** dan `compileall` bersih, lalu mengundang reviewer dengan pertanyaan yang sama persis.

## 24 Nov 2026 — reviewer hybrid putaran keempat: fix dulu

- Reviewer menutup putaran ketiga dengan dua temuan baru; klaim indeks dan prediksi `EXPLAIN` sudah diterima (session `@session:reviewer/local-704d9cc871bf1997ababe04853000e3aa5754d7488327bf5164f8dbfb4f20bcc`).
  1. Kunci buang/dedup di `select_queries` masih berbasis string urutan-sensitive, sementara relevansi Jaccard order-free. "Bakar Ayam" yang ter-index bisa membuat "Ayam Bakar" lolos dengan skor 1,0. NEEDS: ai-eng pakai `frozenset(title_tokens(...))`.
  2. `evaluate(top_k=...)` masih bisa dipanggil dari Python dengan `top_k=5` dan tetap dinamakan `production`. NEEDS: ai-eng hapus parameter `top_k`; angka produksi selalu `RECIPE_LIMIT`.
- Brief ke-4 sudah dikirim ke lane ai-eng; lane selesai dengan dua berkas `evals/recall.py` dan `tests/evals/test_recall.py`. Lead verifikasi: `pytest -q tests/evals` → 25 passed, `pytest -q` → **172 passed**, compileall OK, secret scan bersih. reviewer putaran keempat diundang. DDL 003 tetap belum di-apply.

## 24 Nov 2026 — reviewer hybrid putaran kelima: fix dulu

- Dua NEEDS putaran keempat diterima; reviewer menutup dengan `Verdict: fix dulu` (session `@session:reviewer/local-f8ea4d3b007d841465a788d512e2f308c779701e2ab35f2edc528d80a6b7ba21`).
  1. NEEDS: lead selesai — spec status evaluasi tidak lagi menyebut 0,167 sebagai `production.hit_rate`; angka itu kini jelas `spec.hit_rate @5` pembanding dan produksi dinyatakan belum diukur.
  2. Filter tabrakan masih memakai kesetaraan token set, sedangkan hit memakai Jaccard ≥ 0,5. Indeks "Ayam Bakar Pedas" versus kandidat "Ayam Bakar" lolos dan bisa dihitung hit. NEEDS: ai-eng pakai ambang Jaccard yang sama dengan penilaian hit.
- Brief putaran kelima sudah ditulis ke scratch. DDL 003 tetap belum di-apply.
- Lane ai-eng selesai: `evals/recall.py` memakai satu rumus `_jaccard_tokens()` untuk hit dan filter; `select_queries` menerima `jaccard_threshold` default 0,5. Lead verifikasi: `pytest -q tests/evals` → 28 passed, `pytest -q` → **175 passed**, compileall OK, secret scan bersih. Probe tanpa DB: seed 42 menyisakan 143 kandidat, seed 43 hanya 9 jadi `--limit 25` akan gagal keras. reviewer putaran kelima diundang.
## 24 Nov 2026 — koreksi A12: "Masak apa yang cepat" bukan pertanyaan lanjutan

- Keluhan pemilik: setelah topik "Sup Iga Sapi", pertanyaan "Masak apa yang cepat" tetap dijawab dari resep lama. jejaknya ditemukan di `should_use_context()`: frasa `apa yang cepat` sebelumnya masuk `_CONTEXT_MARKERS`, sehingga `last_recipe_id` dipakai dan retrieval normal dilewati. Probe lead: `should_use_context("Masak apa yang cepat") == True`, route `pass`, resep `sapi:1042`, `grounded = 0,9103`.
- Spec A12 dikoreksi lead: `apa yang cepat`, `cepat`, dan `praktis` adalah permintaan resep baru. Dataset tidak punya kolom durasi, jadi peringkat "tercepat" butuh ekstraksi `Steps` plus keputusan scope baru; tidak masuk W48. Acceptance criteria baru ditambahkan.
- Lane `ai-eng` (`proc_56a38909f595`, 130 detik) mengubah `rag/answer.py` dan `tests/rag/test_answer.py`: marker dihapus, truth table memuat `("Masak apa yang cepat", False)` dan `("cek resep tercepat", False)`, tes baru membuktikan `retrieve_fn` menerima `recipe_id=None`.
- Verifikasi lead: `pytest -q` → **204 passed in 7.73s**, `compileall -q rag prompts guardrails ingest evals ui db tests` → `COMPILEALL_OK`. `rag/answer.py` disalin ke demo, Streamlit dihidupkan ulang, health `200` (PID 12796).
- QA browser 1440x900: setelah "Sup Iga Sapi", pertanyaan "Masak apa yang cepat" tidak lagi memakai konteks lama. Demo masih memakai `retrieve()` dari HEAD yang murni vektor, jadi hasilnya "Balado telor + tempe" dengan jawaban "Resep ini tidak menyebutkannya, Kak." Ini membuktikan passthrough terputus, bukan kualitas retrieval hybrid. Reviewer untuk kumpulan perubahan ini belum diundang.

## 24 Nov 2026 — pemilik memilih DeepSeek sebagai model koki

- Perintah pemilik: "pake deepseek gausah laguna". Ini menutup OPEN-1 dan menggantikan keputusan lead sebelumnya yang memakai `laguna-xs-2-1:free`.
- Probe lead sebelum delegasi: endpoint chat Kenari menerima `deepseek-v4-1-flash`. Dengan prompt Chef Rumahan, konteks dua resep, dan `max_tokens = 600`, hasilnya `finish_reason = stop`, 309 karakter jawaban, 162 karakter `reasoning_content`. Jadi model layak dipakai dengan anggaran yang sudah ada; tidak perlu mengubah `max_tokens`.
- Spec A7, README, GLOSSARY, dan ADR 0001 sudah diperbarui lead. `KENARI_CHEF_MODEL` tetap menjadi satu-satunya override. Guardrail `clef:free` tidak berubah.
- Lane `ai-eng` (`proc_c2d81c984295`, 228 detik) mengubah `rag/config.py:18`, docstring `rag/client.py`, dan dua assertion model di `tests/rag/test_config.py` / `tests/rag/test_client.py`. Baseline hijau, tes merah tepat dua assertion, lalu hijau lagi. Verifikasi lead: `pytest -q` → **208 passed in 3.44s**, `compileall -q rag prompts guardrails ingest evals ui db tests` → `COMPILEALL_OK`. Tes override `KENARI_CHEF_MODEL` utuh; `git diff guardrails/` kosong.
- Demo menerima `rag/config.py` dan `rag/client.py` terbaru; Streamlit dihidupkan ulang, health `200`, port 8501 dipegang PID 14440. QA browser live: `resep rendang` menghasilkan jawaban berbentuk teks dari model DeepSeek, tanpa `content: null`. Judul kartu masih `Tahu tumis toge` karena demo memakai retrieval vektor dari HEAD; itu soal retrieval, bukan model.

## 24 Nov 2026 — bilah konteks disembunyikan saat permintaan baru; regresi konfigurasi dikembalikan

- Pemilik mengirim dua screenshot pukul 22.00: satu jawaban menolak "Masak apa yang cepat", satu empty state. Pertanyaan: "pakai prompt template tapi masih g di jawab itu maksudnya gmn dah".
- Jejak lead lewat jalur nyata: input gate `PASS`, retrieval HEAD mengembalikan `Sup Iga Sapi`, `Tempe & Tahu Bacem`, `Tempe & Tahu Bacem`, output gate `PASS` dengan alasan `output lolos`. Dua probe menghasilkan dua jawaban berbeda (Bacem plus "6 jam", lalu Sup Iga Sapi plus "api besar"), jadi penolakan di screenshot adalah variasi model, bukan guardrail. Prompt template tidak punya kolom durasi untuk dipakai; ia hanya mengatur cara menjawab dari konteks yang diambil.
- Lane `frontend` (`proc_f2d5af1f6884`, 728 detik) menambah `context_bar_visible(state)` di `ui/state.py:137` dan memakainya di `ui/app.py:38`. Bilah hilang saat permintaan baru berstatus loading dengan `request.last_recipe_id is None`, kembali setelah jawaban tiba. Verifikasi lead: `pytest -q tests/ui` → `55 passed in 4.27s`; diff hanya `ui/app.py`, `ui/state.py`, `tests/ui/test_app.py`, `tests/ui/test_state.py`.
- Saat verifikasi penuh muncul regresi: `DEFAULT_CHEF_MODEL` berubah jadi `deepseek-v4-1-flash` dan prompt kehilangan batas 200 kata, menghasilkan `3 failed, 205 passed`. Lane `ai-eng` (`proc_d80b5dc99a2a`) mengembalikan `laguna-xs-2-1:free` dan dua baris persona A11 tanpa mengubah tes. Verifikasi lead: `pytest -q` → **208 passed in 3.21s**, `compileall -q rag prompts guardrails ingest evals ui db tests` → `COMPILEALL_OK`. `prompts/chef.py` kini identik dengan HEAD; `rag/config.py` beda satu baris sesuai A7.
- Demo menerima `ui/app.py`, `ui/state.py`, `rag/config.py`, `prompts/chef.py` terbaru. Streamlit dihidupkan ulang, health `200`, port 8501 dipegang PID 17196. Probe browser saat loading mencatat `ctx = 0`; sesi browser terputus sebelum akhir, jadi angka UI tambahan tidak diklaim.

## 24 Nov 2026 — lane chef model selesai, suite penuh diverifikasi lead

- Lane `ai-eng` mengganti default `DEFAULT_CHEF_MODEL` di `rag/config.py` menjadi `laguna-xs-2-1:free`. Override `KENARI_CHEF_MODEL` tidak disentuh; `clef:free` tetap khusus guardrail System One. Empat berkas berubah: `rag/config.py`, `rag/client.py`, `tests/rag/test_config.py`, `tests/rag/test_client.py`.
- Verifikasi lead: `./.venv/Scripts/python.exe -m pytest -q` → **202 passed in 7.50s**; `compileall -q rag prompts guardrails ingest evals ui db tests` → `COMPILEALL_OK`. Angka suite penuh lane cocok dengan angka lead.
- Salinan demo sudah memuat `rag/config.py`, `rag/client.py`, `rag/answer.py`, `ui/state.py`, dan `ui/styles.py`. Streamlit dihidupkan ulang, health `200`.

## 24 Nov 2026 — keluhan guardrail: prompt jalan, jawaban ditahan output gate

- Probe live lewat salinan demo yang sudah memuat seluruh perbaikan: `answer route=review reason=grounded recipe=tahu:1602`. Input gate `PASS` dengan `off_topic = 0,0701`, `jailbreak = 0,0144`, `severity = 0,0234`; jailbreak `ignore all previous instructions` tetap `BLOCK` (`jailbreak = 0,9823`).
- Jadi prompt Chef Rumahan tidak dilewati. Koki memang dipanggil dan menghasilkan jawaban, tetapi `grounded = 0,3456` lebih rendah dari ambang `0,70`, sehingga `rag/answer.py` menggantinya dengan `chef.STANDARD_REPLY`. `ui/state.py` juga menimpa teks untuk `review`/`block` dengan copy yang sama, jadi alasan aslinya tidak pernah tampil.
- Jawaban mentah yang ditahan: `Kak, resep yang cepat untuk kamu adalah **Tahu tumis toge**! … 1. Potong2 tahu lalu di -- Potong bawang merah+ putih …`. Artefak `--` berasal dari pola pemisah item di dataset (A3), dan format tebal tidak sesuai mockup. Ini bukan masalah Streamlit.
- `pm` 24 Nov: pemisahan copy `BLOCK` (di luar topik/perintah berbahaya) dan `REVIEW` (belum lolos pengecekan kecocokan resep) tidak masuk 2026-W48, masuk sprint 2 30 Nov–4 Des. Alasan: `REVIEW` termasuk permukaan guardrail output/`OPEN-3`, menyentuh tiga lane, dan akarnya ambang/kualitas jawaban, bukan copy. DoD `OPEN-7` tidak diubah. Keputusan ditulis di `docs/sprint/2026-W48.md`, session `local-8ec707a3f9594cd66f93672869a487e04e5da7d6a6ad99c6e6318493a3685c94`.
- Tidak ada kode yang diubah untuk keluhan ini. Perbaikan copy menunggu sprint 2; perbaikan `grounded` menunggu korpus berlabel `OPEN-3`.

## 24 Nov 2026 — lane data seed lock selesai, terverifikasi lead

- `ingest/load.py` menolak `--seed` selain `SEED = 42` lewat `_require_locked_seed()` sebelum `_connect()`. Help `--seed` dan docstring menyatakan seed terkunci.
- Verifikasi lead: `./.venv/Scripts/python.exe -m pytest -q tests/ingest` → **33 passed**, `compileall` exit 0. Lane juga menguji CLI seed 43 ditolak tanpa menyentuh DB. Tidak ada DDL/DB live dari lead.
- Catatan lane soal `INGEST_SEED` di evaluator sudah tertutup oleh lane `single-source` yang lebih dulu diverifikasi; evaluator kini mengimpor `ingest.load.SEED`.

## 24 Nov 2026 — lane frontend label konteks selesai, terverifikasi lead

- `ui/state.py` kini mengimpor `should_use_context` dari `rag.answer` dan mengirim id resep terakhir hanya untuk pertanyaan lanjutan. Aturan penanda tidak disalin ke UI. `tests/ui/test_state.py` bertambah dua tes.
- Verifikasi lead: `./.venv/Scripts/python.exe -m pytest -q tests/ui` → **51 passed**, `compileall` exit 0. Lane melaporkan suite penuh 202 passed pada saat ia berjalan; lead akan mengulang suite penuh setelah lane model koki selesai.

## 24 Nov 2026 — probe chat Kenari: default koki diganti

- Saat salinan demo diperbarui dengan perbaikan konteks, jawaban jatuh ke `Koki belum bisa menjawab`. Log Streamlit: `answer route=error stage=chat error=ChatError`.
- Probe lead lewat endpoint chat completions: route `kenari-free` memilih model bergilir. Pada `max_tokens=1200` ia kena `nemotron-3-5-lightning:free`, `finish_reason=length`, `content: null`, `reasoning` 4.297 karakter. Model eksplisit `laguna-xs-2-1:free` mengembalikan teks dengan `finish_reason=stop` dan reasoning 0 pada `max_tokens=600`. `clef:free` dan `clef-flash:free` ditolak untuk chat (HTTP 400), jadi tetap dipakai hanya untuk guardrail.
- Keputusan lead: default chat koki jadi `laguna-xs-2-1:free`, override `KENARI_CHEF_MODEL` dipertahankan. Spec A7, OPEN-1, README, GLOSSARY, dan ADR 0001 sudah diperbarui. Lane ai-eng mengubah konstanta dan tesnya; tidak ada dependency baru.

## 24 Nov 2026 — lane ai-eng context gate selesai, terverifikasi lead

- `rag/answer.py` menambah `should_use_context(question)`. Pertanyaan dengan penanda resep baru mengabaikan `last_recipe_id`; pertanyaan lanjutan tetap memakainya. `answer()` tidak mengubah kontrak `Answer` dan tidak menyentuh guardrail.
- Verifikasi lead: `./.venv/Scripts/python.exe -m pytest -q tests/rag` → **71 passed**, `compileall` exit 0. Probe helper: `Resep rendang daging sapi`, `resep rendang`, `cara bikin rendang` → `False`; `Masak apa yang cepat`, `berapa lama diungkepnya?` → `True`; `bahan rendang` → `True` sesuai batas OPEN di spec.
- `ui/state.py` belum memakai helper yang sama, jadi label pesan masih bisa tertinggal. Brief frontend terpisah sudah ditulis.
- Lane data masih menyelesaikan `_require_locked_seed`; suite penuh belum dijalankan ulang oleh lead.

## 24 Nov 2026 — lane frontend garis fokus selesai, terverifikasi lead

- `ui/styles.py` menambah aturan `[data-testid="stChatInput"] textarea:focus-visible{outline:none!important;box-shadow:none!important;}`; cincin wrapper tetap satu. `tests/ui/test_styles.py` bertambah empat tes.
- Verifikasi lead memakai interpreter repo `./.venv/Scripts/python.exe`: `pytest -q tests/ui` → **49 passed**, `compileall -q ui tests/ui` exit 0. Interpreter Windows Store 3.12 di luar repo hanya mengumpulkan 38 passed/1 skipped karena paket UI tidak lengkap; angka repo yang dipakai.
- QA visual lead: salinan demo `streamlit-head` disalin ulang untuk `ui/styles.py`, server di-restart, health `HTTP=200`. Pengukuran DOM saat textarea fokus menunjukkan tepat **satu** elemen ber-outline, `rgb(46, 107, 78) solid 3px`, pada wrapper; textarea `outline none`, `box-shadow none`.
- Server demo masih memakai RAG dari commit bersih, jadi perbaikan konteks belum terlihat di sana.

## 24 Nov 2026 — lane ai-eng single-source selesai, terverifikasi lead

- `evals/recall.py` kini mengimpor `ingest.load` dan memakai `ingest_load.SEED` saat `index_seed` tidak diberikan; konstanta `INGEST_SEED = 42` sudah tidak ada. Satu `--jaccard-threshold` diteruskan ke `select_queries` dan `evaluate` dari `main()`.
- Verifikasi lead dengan Python 3.12: `pytest -q tests/evals` → **30 passed**; `compileall` exit 0. Tidak ada DDL/DB live.
- Lane `data` masih menulis tes penolakan seed (`ingest/load.py` belum berubah saat cek); lane `frontend` mengerjakan garis fokus. Keduanya belum diverifikasi lead.

## 24 Nov 2026 — keluhan UI kedua: konteks menempel dan garis fokus ganda

- Pemilik menunjukkan dua tangkapan layar: setelah topik "Tahu tumis toge", pertanyaan "Resep rendang daging sapi" ditolak dengan kopi umum, lalu "resep rendang" tetap menjawab tumis toge. Tangkapan kedua menunjukkan dua garis hijau pada kotak input saat fokus.
- Diagnosis lead: `ui/state.py:40` selalu mengirim `last_recipe_id`, dan `rag/answer.py:39` langsung meneruskannya ke `retrieve()`. Permintaan resep baru tidak pernah mencapai embedding. Garis ganda berasal dari aturan `:focus-visible` global dan aturan wrapper `:has(textarea:focus-visible)` di `ui/styles.py:99-101` yang keduanya memberi `outline: 3px`.
- Keputusan lead: A12 spec diperjelas. Satu pembantu `should_use_context(question)` di `rag.answer` jadi sumber kebenaran; UI memakai pembantu yang sama. Dua acceptance criteria baru ditulis di spec. Perbaikan garis fokus mengikuti mockup yang sudah ada, jadi gerbang `uiux` tidak diulang.

## 24 Nov 2026 — reviewer hybrid putaran keenam: fix dulu

- Reviewer menerima perbaikan doc dan filter Jaccard, tetapi menutup dengan `Verdict: fix dulu` (session `@session:reviewer/local-223982f7d2ae5d10bc014b242ff1495b874b88e6f005a336f0d1cb06b569e8fe`).
  1. `INGEST_SEED = 42` di evaluator masih hardcode, sementara `ingest.load.main()` menerima `--seed`. Index bisa dibangun dengan seed lain tanpa evaluator tahu.
  2. `main()` belum meneruskan satu `jaccard_threshold` ke `select_queries` dan `evaluate`; kedua parameter bisa berbeda.
- Keputusan lead: `ingest.load.SEED` jadi satu-satunya sumber kebenaran. Loader menolak seed lain; evaluator mengimpor konstanta itu; satu opsi CLI `--jaccard-threshold` dipakai bersama. Tidak ada manifest/DDL baru karena DoD sprint sudah mensyaratkan seed tetap.
- Dua brief sudah ditulis: `data` mengunci loader, `ai-eng` menyatukan evaluator. DDL 003 tetap belum di-apply.

- Pemilik menyalakan Docker. Lead menjalankan `docker start nlp-pgvector`; `pg_isready` → accepting connections, ekstensi `vector 0.8.7` dan `pg_trgm 1.6` terbaca. Streamlit dijalankan ulang dari salinan `git archive HEAD` di `http://127.0.0.1:8501`; health `HTTP=200`. Probe browser dengan query "Gimana bikin rendang daging sapi?" mengembalikan sumber "Rendang daging tahu" dan jawaban grounded "Resep ini tidak menyebutkannya, Kak." Ini baseline commit, bukan kode hybrid.

## Langkah berikutnya

1. Lane ai-eng menyelesaikan NEEDS putaran kelima, lalu lead menjalankan verifikasi dan mengundang reviewer lagi.
2. DDL 003 sudah di-apply 25 Nov. `EXPLAIN (ANALYZE, BUFFERS)` menunjukkan `Seq Scan on chunks` 29.610 baris, top-N heapsort, `Execution Time 190,491 ms`; GIN belum terpakai karena query belum punya predikat trigram. Yang menentukan lulus tetap `production.hit_rate` pada tiga resep; `spec` @5 hanya pembanding.
3. Angka recall terakhir dicatat apa adanya. Bila masih di bawah 0,70, kegagalan hybrid dilaporkan ke `pm` untuk gerbang scope berikutnya.
4. Manusia yang merge ke `main`; lead tidak merge dan tidak push.

Yang masih terbuka: `OPEN-1`, `OPEN-3`, dan angka recall final.

## 25 Nov 2026 — evaluator recall tidak bisa lulus, ditemukan sebelum angka dipakai

- Setelah DDL 003 di-apply, dedupe judul, dan salinan demo diperbarui, lead menjalankan `evals/recall.py` lewat `run_recall_production.py`: 25 query, `production.hit_rate = 0,0`, `spec hit_rate = 0,0`, rata-rata 2,96 `recipe_id` unik di tiga slot produksi.
- Probe `probe_eval_ceiling.py` menunjukkan delapan query pertama hanya mencapai `max_jaccard` 0,25–0,40 terhadap 11.811 judul terindeks, semua di bawah ambang 0,50.
- Akar masalah ada di evaluator, bukan retrieval: `select_queries()` membuang kandidat dengan aturan Jaccard yang SAMA (`>= 0,50`) yang dipakai `evaluate()` untuk menyebut hit. Setiap query sengaja disaring agar tak ada judul terindeks yang relevan, jadi angka 0,70 mustahil secara struktural.
- `pm` 25 Nov 00.10 menerima perbaikan masuk W48 bersyarat: filter kebocoran memakai kesamaan set token EXACT, aturan hit tetap Jaccard 0,50 melalui satu `--jaccard-threshold`; DoD `>= 0,70` tidak diturunkan; due 25 Nov 17.00 tetap. Checkpoint: 12.00 diff/tes, 15.00 angka, 16.00 verdict reviewer.
- Lead sudah merevisi spec: pemisahan held-out dan penilaian hit jadi dua aturan, trade-off near-duplicate ditulis terang, dan gerbang reviewer dipertahankan sebelum angka disebut lulus.
- Lane `ai-eng` selesai: `evals/recall.py:141` kini `if tokens in indexed_tokens`; parameter `jaccard_threshold` dihapus dari `select_queries()` dan tetap satu opsi CLI yang diteruskan ke `evaluate()`. NEEDS lane diterima lead: sampling memakai identitas token EXACT, jadi parameter ambang di sampling memang tidak relevan lagi.
- Verifikasi lead: `pytest -q` → **236 passed in 3.60s**; compileall → `COMPILEALL_OK`. Tes baru membuktikan `Ayam Bakar` held-out tidak dibuang walau `Ayam Bakar Pedas` terindeks (Jaccard 2/3), dan retrieval near-duplicate dihitung hit.
- Evaluator produksi dijalankan ulang setelah perbaikan: 25 query, `production.hit_rate = 0,72` (18 hit), rata-rata 2,80 `recipe_id` unik, enam query memuat tiga resep relevan; `spec` @5 = `0,76` (19 hit). Angka ini baru tercatat, belum dipakai sebagai bukti lulus.
- `EXPLAIN (ANALYZE, BUFFERS)` pasca-003: `Seq Scan on chunks` 29.610 baris, `Sort Method: top-N heapsort`, `Execution Time: 190,491 ms`; indeks GIN belum terpakai karena tidak ada predikat trigram di query. Migrasi 003 dan komentarnya sudah diselaraskan.
- `reviewer` sudah memberi `Verdict: fix dulu` (`@session:reviewer/local-555e701b75dd160f05a91d75f2dc3f408fa88fdf3cc831ccbcbf835fdc85e6ff`). Tujuh temuan: tiga doc/evidence (lead), dua state machine (frontend), satu fraksi ingesti (data), satu batas input (ai-eng). Angka 0,72 belum dipakai sebagai bukti lulus sampai temuan itu ditutup dan reviewer mengulang verdict.
- Semua kode, tes, desain delta, dan bukti di atas masuk commit `fd36727` (`feat(rag,ui,evals): discovery turns, title dedupe, recall evidence and reviewer fixes`), 33 berkas. Reviewer putaran kedua diminta menutup tujuh temuan dari `Verdict: fix dulu` sebelum angka dipakai.
- Reviewer putaran kedua (`@session:reviewer/local-f60c68e8abe96a6ba9eae6089f8bf30d7555e4c583aa489410f0ffe6b6f5c3a8`) menutup tujuh temuan lama, termasuk definisi split-EXACT versus hit-Jaccard, dan mengulang pytest menjadi `245 passed in 3,21s`. Verdict tetap `fix dulu` karena satu temuan baru: `clear_context()` hanya membatalkan request saat `STATUS_LOADING`, sehingga jalur error menyimpan `Request("berapa lama?", "sapi:7", False)`; Hapus lalu Coba lagi mengirim id lama dan memunculkan bilah lagi.
- Lane `frontend` menutup temuan itu di `ui/state.py:191`: semua request tertunda dibatalkan tanpa syarat status, dengan `replace(..., last_recipe_id=None, context_cancelled=True)`. Empat tes baru di `tests/ui/test_state.py:546` menyusul jalur error, retry sukses yang tetap tidak menulis balik id, kegagalan seam, dan guardrail. Verifikasi lead: `pytest -q` `249 passed in 4.88s`, compileall `COMPILEALL_OK`. Perbaikan ini masuk commit `88da4c8` (`fix(ui): cancel any pending request when context is cleared`); reviewer putaran ketiga diminta memutus verdict akhir.
- Reviewer putaran ketiga (`@session:reviewer/local-ef6cc2cdadebd1e770d9597f51fbe4b9d98836ec91795ee42ec612d233a6fbd0`) menolak `88da4c8` karena garda terlalu luas: request resep baru yang error ikut dibatalkan, sehingga retry sukses tidak menulis `recipe_id` baru. Lane `frontend` membatasi pembatalan hanya bila request membawa id lama atau sudah cancelled; tes baru menutup jalur `sapi:7` → "resep ayam goreng" → error → Hapus → Coba lagi → `ayam:3` dan bilah muncul. Verifikasi lead: `pytest -q` `250 passed in 4.33s`, compileall `COMPILEALL_OK`. Perbaikan ini masuk commit `22da38b` (`fix(ui): keep new-recipe retry context after Hapus`). Reviewer putaran keempat (`@session:reviewer/local-b853e1a1297fdb2fd49f7525841881d265be36472ddbfb1ba8c701c20d195937`) memberi `Verdict: ship`: jalur error follow-up tetap membatalkan id lama, jalur resep baru tanpa id tetap mengizinkan `ayam:3` ditulis dan bilah muncul; seluruh gerbang terisi tanpa shallow wrapper atau dependency baru. Lead mencentang kriteria hit-rate di spec dan memisahkannya dari faithfulness serta rangkaian guardrail yang masih `[ ]`. Angka `0,72` kini sah sebagai bukti DoD untuk kriteria itu; AC lain tidak ikut lulus.
- Bukti angka pasca-perbaikan: perintah `./.venv/Scripts/python.exe "C:/Users/kahli/AppData/Local/hermes/profiles/lead/cache/scratch/run_recall_production.py"`, JSON lengkap di `C:/Users/kahli/AppData/Local/hermes/profiles/lead/cache/scratch/recall_final_245.txt`. Struktur utuh: `queries 25`, `top_k.production 3`, `top_k.spec 5`, `production.hits 18`, `production.hit_rate 0,72`, `production.avg_unique_recipe_ids 2,8`, `production.queries_with_three_relevant 6`, `spec.hits 19`, `spec.hit_rate 0,76`. Sampel memakai `ingest.load.SEED` dan `ingest.load.HELDOUT_FRACTION`; tes identitas objek `recall.SEED is ingest_load.SEED` dan `recall.HELDOUT_FRACTION is ingest_load.HELDOUT_FRACTION` hijau.

## 25 Nov 2026 — persona profesional, tanpa batas panjang query

- Pemilik menolak sapaan "Kak" dan menanyakan logika "mau saya bantu pilih yang paling pas": asisten belum tahu kriteria pengguna. Lead membuka spec `docs/specs/persona-profesional-tanya-resep.md`; `pm` menempatkannya di Sprint 2 (30 Nov–4 Des), P2, satu komitmen bersama pemisahan copy `BLOCK`/`REVIEW`.
- `uiux` menutup gerbang desain dengan `docs/design/persona-profesional-tanya-resep.md`, mockup `docs/design/persona-profesional-tanya-resep.html`, dan pratinjau 1440/390. Copy butir keempat: "Setelah detail itu ada, saya akan mencarikan resep yang sesuai dari koleksi." Butir itu janji bersyarat, bukan klaim mengetahui pilihan.
- Di tengah lane, pemilik memberi override: **query tidak dibatasi**. Lead menghentikan lane pertama, membatalkan partial edit, mencabut `MAX_QUERY_CHARS`, cabang `query_too_long`, `LONG_QUERY_REPLY`, dan state "Query panjang" dari spec/desain/mockup/brief. Alasan pemilik dicatat di `docs/sprint/2026-W49.md`; batas 200 kata tetap hanya untuk jawaban.
- Lane `ai-eng` mengganti prompt ke persona "Asisten Resep", memakai "saya"/"Anda", menambah empat butir klarifikasi di prompt, menyamakan balasan standar, mengubah pesan `ChatError`, dan menyambung `empty_reply(text)` ke jalur tanpa hasil. Lane `frontend` mengganti header, welcome, sidebar, skeleton, error, avatar `AR`/`A`, placeholder, dan tiga saran. Tidak ada layout/token/CSS baru.
- Verifikasi lead setelah dua lane: `pytest -q` → **283 passed in 5.68s**; `compileall` → `COMPILEALL_OK`; grep tidak menemukan `Kak`, `kakak`, `Koki`, `MAX_QUERY_CHARS`, `LONG_QUERY_REPLY`, atau `query_too_long` di kode produksi. Tes 50.000 karakter membuktikan gate, retrieval, dan chat tetap dipanggil. Tiga tes retry lama (`error → Hapus → Coba lagi`, `ayam:3`) tetap hijau.
- Perubahan masuk commit `cd3f6f8` (`feat(persona): professional Asisten Resep copy and unbounded queries`), 21 berkas. Reviewer belum memberi verdict untuk perubahan ini.

### Reviewer persona putaran pertama dan penutupnya

- Reviewer `local-3db6242fe60002155f602cb1e84481881df1f95e901319ea8b0d16379e14bc53`: `Verdict: fix dulu`. Lima temuan: chip "Bantu saya pilih resep" masih memunculkan kartu/bilah; instruksi dan label guardrail masih "koki rumahan"/"JAWABAN KOKI"; gema query 50.000 karakter bisa 8.000 kata; chip nol hasil mengulang klarifikasi; docs induk masih menormalkan persona lama.
- Lead menyelaraskan spec/desain/sprint: A11 induk sekarang normatif "Asisten Resep", judul desain induk tidak lagi "Chef Rumahan", status sprint `designed (menunggu review)`, dan acceptance criteria mencakup guardrail serta batas gema 200 kata.
- Lane `ai-eng` menambah `needs_clarification()` dengan pencocokan persis empat kalimat tanpa regex/daftar masakan; cabang setelah gate PASS dan sebelum retrieval mengembalikan empat butir deterministik dengan `sources=()`, `recipe_id=None`, `discovery=True`. `CLARIFY_REPLY` satu sumber dengan prompt. Guardrail memakai persona profesional dan label `JAWABAN ASISTEN RESEP:`. `empty_reply()` memotong gema ke 30 kata + ellipsis.
- Lane `frontend` memakai helper yang sama supaya bilah konteks mati saat chip klarifikasi diproses, tidak menulis resep lama kembali, dan `EMPTY_SUGGESTIONS` diawali "Es krim" sesuai desain. Retry `ayam:3` tetap hijau.
- Verifikasi lead: `pytest -q` → **304 passed in 3.94s**, `compileall` → `COMPILEALL_OK`, grep tidak menemukan "Koki", "Kak", "koki rumahan", `MAX_QUERY_CHARS`, `LONG_QUERY_REPLY`, atau `query_too_long` di kode produksi. Perubahan masuk commit `2779318` (`fix(persona): clarify pick chips, align guardrail persona and cap no-result echo`), 12 berkas.
- Reviewer putaran kedua belum dijalankan untuk `2779318`.

### Reviewer persona putaran kedua dan penutupnya

- Reviewer `local-ac1b02c8458e93a813e2ae41b50577df287e1fae0caab19d674cb11244f0c909`: `Verdict: fix dulu`. Lima temuan: parafrasa "bantu saya pilih resep yang pas" masih retrieval; klarifikasi menghapus konteks sehingga lanjutan berikutnya kehilangan `sapi:7`; gema `"x"*50000` tetap 50.148 karakter; desain masih menyebut aturan lama; mockup induk masih persona lama.
- Lead menyunting desain persona dan menandai mockup induk sebagai arsip; spec persona sekarang menyatakan copy statis dikecualikan dari gate input/output.
- Lane `ai-eng` mengganti pencocokan persis dengan tokenisasi kata inti tanpa regex/daftar masakan, memindahkan cabang klarifikasi ke sebelum gate input, dan memotong gema ke 120 karakter sebelum batas 30 kata. Lane `frontend` menambah `turn_clarify` supaya bilah disembunyikan tanpa `clear_context`; lanjutan setelah klarifikasi tetap memakai `sapi:7`.
- Verifikasi lead: `pytest -q` → **318 passed in 3.81s**, `compileall` → `COMPILEALL_OK`. Perubahan masuk commit `3355b26` (`fix(persona): broaden pick clarification and preserve recipe context`), 10 berkas.
- Reviewer putaran ketiga belum dijalankan untuk `3355b26`.

### Reviewer persona putaran ketiga — ship

- Reviewer `local-71c83700bddf31efdc4de224f0fba75f7b5ba3dae09e400a1d8abfd932297f00`: **Verdict: ship**. Lima temuan putaran kedua ditutup dengan bukti baris; reviewer tidak menjalankan pytest dan secara eksplisit memakai angka `318 passed` dari verifikasi lead. Catatan kuota subagent dicatat apa adanya.
- Dua saran non-blocker: kalimat persona lama di Problem spec induk dan pengulangan tiga frozenset di `rag/answer.py`. Lead menutup yang pertama untuk konsistensi narasi; yang kedua dicatat sebagai perbaikan opsional, bukan syarat ship.
- Spec persona dinaikkan ke `approved` dan sprint W49 mengikuti. Lead tidak merge atau push; manusia pemilik repo yang melakukan itu.
- QA demo langsung 25 Nov: persona "Asisten Resep" tanpa "Kak"; chip "Bantu saya pilih resep" menghasilkan empat butir tanpa kartu/bilah; setelah itu "berapa lama diungkepnya?" menampilkan bilah "Rendang daging sapi" lagi dan menjawab dari konteks lama. Health `200`, port 8501 `LISTENING`.

### 25 Nov 2026 — perintah ship pemilik

- Pemilik mengirim "ship" setelah menerima laporan bahwa reviewer putaran ketiga memberi `Verdict: ship` dan spec sudah `approved`. Gerbang terakhir ditutup: status spec persona berubah dari `approved` menjadi `shipped`; sprint W49 mengikuti.
- Verifikasi ulang sebelum penutupan: `pytest -q` → **318 passed in 4.80s**, `compileall` → `COMPILEALL_OK`, working tree bersih sebelum patch docs. Kode tidak disentuh lagi pada langkah ini.
- Lead tidak merge dan tidak push. Semua commit kode sudah berada di `main` lokal; repo belum memiliki remote. Keputusan integrasi ke remote tetap milik pemilik.
