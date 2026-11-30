# Persona profesional Tanya Resep

Status: shipped (pm 25 Nov: Sprint 2 / 30 Nov sampai 4 Des, P2; uiux 25 Nov menutup desain dan mockup; reviewer putaran ketiga 25 Nov `Verdict: ship`, session `local-71c83700bddf31efdc4de224f0fba75f7b5ba3dae09e400a1d8abfd932297f00`; pemilik 25 Nov memberi perintah ship; lead menutup gerbang pada commit `edf6d9a`)
Pemilik: lead (Hermes)
Tanggal: 2026-11-25
Spec induk: `docs/specs/rag-chef-resep-indonesia.md` (A11 masih berlaku kecuali diganti di sini)

## Scope pm

- Sprint 2, 30 Nov sampai 4 Des; prioritas P2, di bawah grounding/retrieval dan di atas faithfulness.
- Satu komitmen bersama pemisahan copy `BLOCK`/`REVIEW` yang sudah diantrikan, supaya `ui/state.py` tidak disentuh dua kali lintas sprint.
- Owner: lead memegang prompt, balasan standar, dan revisi A11; ai-eng mengunci tes; frontend mengerjakan copy statis; uiux menghasilkan desain dan mockup.
- Deadline: 30 Nov gerbang uiux tutup; 2 Des diff dan pytest hijau; 4 Des bukti masuk review.
- DoD: acceptance criteria di spec ini, bukan laporan "sudah diganti".
- Tidak masuk: faithfulness, retrieval, embedding, skema, runner evaluasi, ekstraksi durasi, dan layout bilah/kartu.
- Semua contoh yang memuat "Kak" di mockup dan semua copy statis UI ikut disunting. OPEN di bawah ditutup: ya.
- Blocker: desain induk dan spec induk masih memakai persona lama; lead wajib menyelaraskan keduanya sebelum review.

## Problem

Jawaban aplikasi masih memanggil pengguna "Kak" dan menawarkan bantuan memilih resep "yang paling pas" sebelum pengguna menyebutkan kebutuhannya. Pemilik ingin persona yang profesional, memakai "saya" dan "Anda", dan tidak mengklaim tahu pilihan yang cocok sebelum ada detail dari pengguna.

Contoh yang memicu perubahan ini: butir keempat pada jawaban berbunyi "Mau saya bantu pilih yang paling pas, Kak?". Kalimat itu terlalu akrab dan menyiratkan pengetahuan yang belum ada.

## Solution

Seluruh copy yang dihasilkan aplikasi memakai persona asisten resep yang profesional. Bila pengguna meminta rekomendasi tanpa kriteria, asisten meminta detail dulu, lalu menjanjikan pencarian yang cocok berdasarkan detail itu. Tidak ada klaim "paling pas", "paling cocok", atau "saya tahu yang terbaik" sebelum kriteria disebut.

## User stories

1. Sebagai pengguna, saya melihat sapaan dan balasan tanpa "Kak", "kakak", atau panggilan akrab lain.
2. Sebagai pengguna, saya diajak memakai "Anda" dan mendengar asisten menyebut "saya", sehingga nadanya profesional.
3. Sebagai pengguna yang bertanya "mau saya bantu pilih yang pas?", saya melihat asisten meminta detail masakan, bahan, atau selera sebelum merekomendasikan satu resep.
4. Sebagai pengguna, saya tetap mendapat jawaban dari koleksi resep bila detail sudah cukup; perubahan persona tidak mengubah aturan grounding dan guardrail.
5. Sebagai pemilik, saya melihat tes yang mengunci copy lama tidak muncul lagi di prompt, balasan standar, dan tampilan awal.

## Implementation decisions

- Persona baru menggantikan sapaan pada prompt koki, balasan standar (`BLOCK`/`REVIEW`, kosong, galat), dan copy statis antarmuka. Alasan: persona yang setengah berubah lebih buruk daripada persona lama, karena pengguna melihat dua gaya dalam satu percakapan.
- **OVERRIDE pemilik 25 Nov:** tidak ada batas panjang query. `MAX_QUERY_CHARS`, cabang awal `query_too_long`, `LONG_QUERY_REPLY`, dan tes/state terkait dihapus. Alasan: pemilik meminta query tidak dibatasi. Batas 200 kata tetap berlaku pada jawaban, bukan pada pertanyaan. Konsekuensi: query sangat panjang tetap lewat gate → retrieval → koki; bila model menolak, pengguna melihat copy galat standar.
- Gunakan "saya" untuk asisten dan "Anda" untuk pengguna. Alasan: ini register profesional yang diminta pemilik; tidak memakai "kak", "kakak", "bung", atau panggilan sejenisnya.
- Aturan klarifikasi ditaruh di prompt koki untuk variasi berbasis niat, tetapi permintaan "bantu/pilih resep" tanpa kriteria dijawab deterministik dari empat butir SEBELUM gate input maupun retrieval. Alasan: copy itu sudah disetujui dan statis, jadi tidak boleh memanggil model, menghasilkan kartu resep, atau menampilkan bilah konteks hanya untuk mengulangnya; gate keluaran tidak dipakai untuk copy statis ini.
- Bila pertanyaan meminta pilihan tanpa kriteria, jawaban meminta satu atau lebih detail: jenis masakan, bahan yang tersedia, atau selera. Alasan: asisten hanya mengetahui isi koleksi setelah pengguna memberi kriteria; menjanjikan pencarian boleh, menyatakan hasil terbaik belum boleh.
- Kopi statis dan prompt diuji lewat tes yang sama dengan jalur produksi. Alasan: prompt yang berubah tanpa tes hanya berubah sampai sesi berikutnya di-compact.
- Tidak mengubah retrieval, embedding, skema database, atau runner evaluasi; untuk permintaan pilih tanpa kriteria, retrieval justru dilewati. Instruksi dan label persona pada guardrail ikut diselaraskan. Alasan: guardrail yang masih menyebut "koki rumahan" bisa menolak jawaban profesional yang sah.
- **Keputusan sementara:** label persona "Chef Rumahan" diganti "Asisten Resep" di header dan deskripsi. Alasan: "Chef Rumahan" membawa kesan akrab yang bertentangan dengan register baru. Jalur koreksi: bila `uiux` atau pemilik mempertahankan label lama, ganti hanya sapaannya, bukan seluruh copy.
- **Keputusan uiux 25 Nov:** daftar contoh pertanyaan ikut disunting; semua permukaan memakai register profesional. Alasan: satu permukaan yang masih memakai persona lama membuat pengguna melihat dua gaya dalam satu percakapan.
- **Keputusan uiux 25 Nov:** label persona "Chef Rumahan" diganti "Asisten Resep". Alasan: label lama membawa register akrab yang bertentangan dengan persona baru.
- Sumber kebenaran copy: `docs/design/persona-profesional-tanya-resep.md:34-155`. Acuan visual: `docs/design/persona-profesional-tanya-resep.html` (mandiri, tanpa jaringan, telah di-QC pada 1440px dan 390px).

## Acceptance criteria

- [ ] Tidak ada string "Kak", "kakak", "Kakak", atau "Koki" di prompt koki, balasan standar, instruksi dan label guardrail, copy statis UI, dan contoh pada desain yang dipakai implementasi.
- [ ] Prompt koki memuat aturan eksplisit: minta detail dulu bila pengguna meminta pilihan tanpa kriteria, dan dilarang menyatakan satu resep paling pas sebelum kriteria itu ada.
- [ ] Pertanyaan "bantu pilih yang pas" tanpa detail menghasilkan jawaban yang meminta detail dan tidak menyebut satu judul resep sebagai pilihan terbaik; dibuktikan lewat probe langsung ke `answer()` dengan koki atau stub yang mengikuti prompt. Permintaan persis "bantu saya pilih resep" tidak memanggil retrieval, mengembalikan `sources=()` dan `recipe_id=None`, serta tidak menampilkan kartu atau bilah konteks.
- [ ] Pertanyaan resep spesifik dengan detail yang cukup tetap menghasilkan jawaban grounded dari koleksi; tidak ada perubahan pada kontrak `Answer`, route, atau bilah konteks.
- [ ] Tidak ada batas panjang query: 50.000 karakter melewati gate, retrieval, dan pemanggilan chat; tidak ada `MAX_QUERY_CHARS`, `LONG_QUERY_REPLY`, `reason=query_too_long`, atau tes yang menuntut penolakan karena panjang. Bila jalur tanpa hasil menggema query, gema itu dipotong sehingga jawaban akhir tetap maksimal 200 kata.
- [ ] Tes penuh repo lulus dan compileall bersih setelah perubahan copy.
- [ ] Mockup desain diperbarui dengan copy profesional sebelum lane frontend menyentuh `ui/`.

## Out of scope

- Mengganti model koki, gateway, atau guardrail. Itu sudah ditutup di A7/A8/A9 dan tidak berubah di sini.
- Menambah ekstraksi durasi atau ranking resep tercepat. Dataset tidak punya kolom durasi; itu butuh spec dan keputusan scope baru.
- Menyentuh data ter-ingest, migrasi, atau runner recall.
- Mengubah format bilah "Sedang dibahas" dan kartu resep. Perubahan persona tidak boleh menyamar sebagai perubahan layout.
