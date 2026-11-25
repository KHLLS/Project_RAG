# Streaming Jawaban Asisten Resep

status: shipped untuk bagian SQL hybrid (reviewer putaran keempat `Verdict: ship`, commit lokal; merge menunggu pemilik); bagian UI streaming diimplementasikan atas instruksi langsung pemilik 26 Nov 2026, termasuk perbaikan satu bubble dan format markdown saat menulis; `572 passed`, menunggu review independen (owner `frontend`, fence 5 berkas)
owner: lead
created: 2026-11-25
related: docs/specs/rag-chef-resep-indonesia.md, docs/specs/session-memory-chat-ui.md, docs/adr/0003-opencode-go-chef-gateway.md, docs/adr/0004-jev-systemone-guardrail.md

## Problem

Pengguna menatap layar kosong sampai seluruh jawaban selesai dibuat. Pengukuran 25 Nov 2026 pada query `resep rendang daging sapi` lewat OpenCode Go:

- gerbang input JeV: `2,4–3,6 detik`
- retrieval: `0,42 detik` saat hangat, tetapi `34,4 detik` pada query pertama setelah proses mulai (pemuatan bobot embedding)
- koki DeepSeek: `5,2–20,3 detik`; dengan pemikiran bawaan, `reasoning_content` sekitar `2.200` karakter dan teks pertama baru muncul setelah `13–20 detik`
- gerbang output JeV: `1,9–2,6 detik`

Jadi total yang dirasakan pengguna sering `20–30 detik`, dan hampir separuhnya dipakai model untuk berpikir sebelum menulis.

## Solution

1. Matikan pemikiran pada panggilan chat Go dengan `reasoning_effort: "none"`. Uji langsung: `reasoning_len=0`, teks pertama `4,5 detik`, total `6,3 detik`; delapan jawaban rendang berturut-turut lolos gerbang output.
2. Panaskan model embedding di latar belakang saat proses dimulai, memakai `PROJECT_NLP_WARM_EMBEDDINGS=1`, supaya biaya `17 detik` tidak dibebankan ke giliran pertama. AC diukur setelah pemanasan selesai; rentang waktu tunggu pemanasan `11–62 detik` dicatat terpisah, bukan disamarkan sebagai "aplikasi siap".
3. Tampilkan indikator progres segera setelah pertanyaan dikirim. Setelah gerbang output `PASS`, tampilkan teks yang sudah disetujui secara bertahap di utas chat yang sama.
4. Teks pemikiran tidak pernah ditampilkan. Guardrail input/output, batas 200 kata, sumber, dan memori sesi tidak berubah.

Keputusan ini mengambil opsi aman: teks model tidak boleh tampil sebelum dinilai JeV. Jika pengguna menginginkan token mentah yang bisa ditarik kembali saat guardrail menolak, itu perubahan keputusan dan perlu dicatat ulang.

## Keputusan `pm` 25 Nov 2026 — scope dipotong

- MASUK sekarang: hanya `reasoning_effort="none"`, W49/Sprint 2, P1, digabung ke komitmen `max_tokens` yang sudah ada. Owner `ai-eng`; fence `rag/client.py` dan `tests/rag/test_client.py`. Deadline 2 Des 2026 untuk diff dan tes hijau, 4 Des 2026 untuk bukti review.
- KELUAR sementara: indikator progres dan tampilan bertahap. Syarat masuk lagi: reviewer memberi `ship` untuk paket memori/visual W49 dan `uiux` memberikan angka desain yang bisa diuji. Alasan: `ui/state.py` masih menjadi fence lane lain.
- MASUK W49/Sprint 2, P1: pemanasan model embedding. Owner `ai-eng`, fence `rag/retrieve.py` + `tests/rag/test_retrieve.py`. Keputusan lengkap dan DoD ada di sprint W49 baris 70–76. Alasan: biaya 17 detik terukur pada giliran pertama di proses baru.
- Tetap: guardrail, batas 200 kata, sumber, memori sesi, dan larangan SSE/reasoning mentah tidak dibuka.

## Keputusan pemilik 26 Nov 2026 — UI streaming dikerjakan

- Permintaan langsung pemilik: output AI belum stream; jawaban harus muncul bertahap agar tidak menunggu paragraf terakhir. `docs/sprint/2026-W49.md` mencatat keputusan `pm` 26 Nov yang memasukkan UI streaming ke W49; log wrapper `ask pm` pada sesi ini kosong, jadi catatan sprint dipakai sebagai konteks dan **bukan** bukti kutipan baru. Instruksi pemilik adalah dasar kerja yang mengikat.
- Premis 25 Nov "reviewer paket memori/visual masih `fix dulu`" sudah tidak berlaku: `docs/PROGRESS.md:376` mencatat reviewer final `proc_984729aadfe7` **`Verdict: ship`**, enam temuan lama tertutup, dan gerbang `frontend` dinyatakan terbuka. Paket itu ada di commit `31c24fa`; `git status --short ui/ tests/ui/` bersih sebelum lane mulai.
- UI streaming masuk W49/Sprint 2, P1, owner `frontend`, fence `ui/state.py`, `ui/app.py`, `ui/styles.py`, `ui/components.py`, `tests/ui/`. Tanpa `NEEDS: ai-eng`: `answer()` tetap satu panggilan per giliran dan mengembalikan teks final yang sudah lolos gerbang.
- DoD memakai angka desain: state `progress` tampil sebelum `answer()` kembali; caret 2×18px lalu hilang setelah segmen terakhir; kontras terburuk 6,31:1; `thread` `clientHeight` 578px @1440×900 dan `scrollWidth < viewport` @390×844; nol karakter jawaban di DOM pada `REVIEW`/`BLOCK`; autoscroll hanya bila jarak awal ≤24px dari dasar; `height=322` dan `calc(100vh - 322px)!important` tidak berubah; `autoscroll=True` tetap; nol dependency baru; `prefers-reduced-motion` membuat titik dan caret statis.
- Angka desain "200 kata <2 detik" diukur lane: 200 kata dipotong 3–8 kata per segmen, batas 31 segmen, jeda 60–120 ms, total di bawah 2 detik. Bila tidak tercapai, angka desain yang dikoreksi, bukan DoD.
- A15 spec induk direvisi agar tidak lagi menulis "streaming tidak masuk sprint ini".

## User stories

1. Sebagai pengguna, saya melihat indikator bahwa pertanyaan sedang diproses segera setelah saya mengirimnya.
2. Sebagai pengguna, saya melihat jawaban muncul bertahap setelah pemeriksaan selesai, tanpa menunggu paragraf terakhir tersusun.
3. Sebagai pengguna, saya tidak melihat teks pemikiran internal atau bahasa Inggris dari proses model.
4. Sebagai pengguna, ketika guardrail menolak, saya hanya melihat jawaban standar — tidak ada potongan jawaban model yang sempat tampil.
5. Sebagai pengguna pertama setelah aplikasi dinyalakan, saya tidak menunggu pemuatan model embedding.
6. Sebagai pengguna, jalur kosong, klarifikasi, error, dan coba lagi tetap berperilaku seperti sekarang.

## Temuan tambahan setelah `reasoning_effort` masuk

Pada proses baru, `resep ayam goreng` pertama total `29,91 detik`: gate input `2,18 detik`, retrieval `17,06 detik`, koki `3,75 detik`, gate output `2,33 detik`. Giliran kedua total `8,34 detik` dengan retrieval `0,43 detik`. QA browser: jawaban pertama `45,15 detik`, putaran kedua `31,24 detik`. Artinya koki bukan lagi penyebab utama; pemuatan bobot `SentenceTransformer` yang mendominasi. `pm` sudah memutuskan pemanasan embedding masuk W49/Sprint 2, P1, dengan fence `rag/retrieve.py` + `tests/rag/test_retrieve.py` dan tanpa `ui/`. Keputusan lengkap ada di sprint W49. Lead memilih pemicu lewat env flag `PROJECT_NLP_WARM_EMBEDDINGS=1` yang dibaca saat modul diimpor; thread daemon memuat model di latar belakang. Alasan: tidak menyentuh `ui/` dan tes tidak membayar biaya 17 detik.

## Implementation decisions

- Satu seam untuk UI tetap dipertahankan: antarmuka antara permukaan dan inti RAG tidak berubah nama dan tidak diakses lintas lapis. Seam itu boleh mengembalikan teks final yang bisa diiterasi, bukan iterator mentah dari gateway. Alasan: satu pintu lebih murah diuji daripada dua.
- Opsi `reasoning_effort="none"` menjadi bawaan koki, bukan opsi per permintaan UI. Alasan: ukuran pemikiran terukur dan tidak memberi manfaat pada jawaban resep.
- Tampilan bertahap memakai teks yang sudah lolos guardrail, bukan aliran token langsung. Alasan: guardrail output adalah gerbang; menjawab sebelum lolos berarti memutar gerbang itu.
- Pemuatan model embedding memakai env flag `PROJECT_NLP_WARM_EMBEDDINGS=1` dan thread daemon di dalam `rag/retrieve.py`; `pytest` tidak menyalakan thread itu. Deployment yang didukung adalah satu proses Streamlit, bukan `gunicorn --preload`/multi-worker. Alasan: tidak menyentuh `ui/` yang masih fence lane lain, dan balapan warm-up vs giliran pertama ditutup di satu seam.
- Transport JSON tetap dipakai untuk koki. SSE mentah tidak diperkenalkan. Alasan: tidak ada konsumen yang boleh melihat teks sebelum guardrail, jadi SSE hanya menambah kompleksitas.
- Tidak ada dependency baru; stdlib dan Streamlit yang sudah terpasang cukup.
- Ambang guardrail, prompt persona, batas kata, peringkat retrieval, dan memori sesi tidak disentuh.

## Acceptance criteria

- [x] Payload chat mengirim `reasoning_effort="none"` dan respons tidak memuat `reasoning_content` — dibuktikan dengan transport stub dan probe langsung.
- [x] Lima panggilan `resep rendang daging sapi` berturut-turut berakhir di `route=pass`, dengan waktu koki di bawah `12 detik` per panggilan.
- [x] Setelah pemanasan selesai lewat `run_streamlit.py`, retrieval pertama di bawah `5 detik` (probe tanpa env eksplisit: `0,87 detik`; tiga proses sebelumnya `1,12 / 0,62 / 0,52 detik`; baseline tanpa pemanasan `15,39 detik`). Pemanasan embedding dinyatakan selesai sebagai baris tersendiri: `SEBELUM_LAUNCHER flag=None` → `SESUDAH_LAUNCHER flag='1'`, `485 passed`, `COMPILEALL_OK`.
- [x] Retrieval kedua `≤0,5 detik`. Sebelum perbaikan: 10 panggilan `0,87 / 0,49 / 0,49 / 0,53 / 0,62 / 0,60 / 0,55 / 0,56 / 0,55 / 0,58 detik`, p50 `0,56 detik`; tahap `_search` SQL `0,509–0,685 detik`. Sesudah perbaikan: `0,55 / 0,22 / 0,21 / 0,20 / 0,19 / 0,25 / 0,22 / 0,20 / 0,19 / 0,27 detik`, p50 `0,22 detik`. Angka pertama `0,55 detik` masih di atas ambang tetapi p95 bukan gerbang; delapan panggilan berikutnya `0,19–0,27 detik`. EXPLAIN sesudah: `Index Scan chunks_embedding_hnsw_idx` dan `Bitmap Index Scan chunks_title_trgm_idx` membentuk 897 kandidat, lalu skor memakai `Bitmap Index Scan chunks_pkey`. Recall produksi tetap `hit_rate 0,72` atas 25 query. Verifikasi ulang pasca-perbaikan reviewer: median 10 panggilan `0,23 detik` (`0,47 / 0,23 / 0,23 / 0,23 / 0,23 / 0,23 / 0,24 / 0,22 / 0,23 / 0,30`), `507 passed in 8,67s`, recall tidak turun, EXPLAIN kandidat `61,204 ms` dan skor `15,341 ms`. Working-tree diff HEAD `2ccd98f` hash `8a1a1ee1841905b6915ea18f6612bf1b83685e9611a15a57494628abb0a84551`; output `C:/Users/kahli/AppData/Local/hermes/profiles/lead/cache/scratch/verification_sql_reviewer_fix_final.txt`. Tiket: `docs/specs/streaming-jawaban-asisten-resep/tickets/01-optimasi-sql-hybrid.md`. Verdict reviewer putaran kedua `fix dulu` (`@session:reviewer/local-1b319828ae7b753dbef8cd91eb9f15b1e09c93173db90747fe421985319410e0`): putaran ketiga reviewer menutup keempat temuan sebelumnya tetapi menemukan pembulatan bobot, kelemahan tes bound, dan kebocoran scope `SET LOCAL`; ketiganya sudah diperbaiki, lead mengukur ulang `521 passed in 11,98s` dengan median `0,34 detik` dan recall `0,72`, verdict reviewer putaran keempat masih berjalan.
- [x] UI menampilkan indikator progres sebelum teks jawaban muncul, lalu menampilkan teks bertahap; tidak ada `reasoning_content` di DOM. Bukti browser 26 Nov 2026 setelah perbaikan format: progres terlihat `0,3 detik` @1440 dan @390; caret pertama `6,5 detik` @1440, `5,4 detik` @390; frame final berisi heading `Bahan/Bumbu/Cara` dan 25 item daftar, tanpa `**Bahan:**` mentah; hanya **satu** bubble chef (`rq-bubble rq-chef-b`); `aria-busy=false`; nol `stException`. Teks final `1.024` karakter @1440.
- [x] Pada kasus `review` dan `block`, tidak ada potongan jawaban model yang tampil — hanya jawaban standar.
- [x] Jalur klarifikasi, kosong, error, dan coba lagi lolos regresi.
- [x] `pytest -q` lulus dan `compileall` bersih — `572 passed, 10 skipped in 10.04s`; `COMPILEALL_EXIT 0`; `git diff --check` exit 0.
- [x] QA browser lolos pada lebar `1440px` dan `390px`: @1440×900 satu bubble, `scrollWidth 1440 = viewport`, nol exception; @390×844 thread `overflow: visible`, row `358px` di viewport `390px`, `scrollWidth 390 = viewport`, satu bubble, nol exception. Caret tampil lalu hilang; sumber muncul.
- [x] Tidak ada kunci, DSN, atau token di dokumen, kode, dan log.

## Out of scope

- Streaming token mentah dari gateway ke layar dan penampilan `reasoning_content`.
- Menurunkan atau menaikkan ambang JeV, mengubah pertanyaan guardrail, atau mematikan guardrail output.
- Tombol berhenti membuat jawaban.
- Model fallback, jalur Inference PAYG, atau top up saldo.
- Mengubah peringkat hybrid retrieval atau memotong konteks resep — kecuali tiket 01 yang boleh mengubah cara menghitung kandidat asalkan hasil dan urutan akhir tetap sama.
- Perbaikan bug `kasih tautan` — itu lane terpisah.
- Menulis langsung ke `main`; lead tidak merge dan tidak push.

Keputusan lead 25 Nov 2026: opsi aman "guardrail dulu, baru tampil" dikunci sebelum kode ditulis, sehingga `OPEN` tidak memblokir bagian `reasoning_effort`. Pertanyaan tentang token mentah tetap terbuka bila pemilik mengubah keputusan; bila itu terjadi, spec ini direvisi dulu.
