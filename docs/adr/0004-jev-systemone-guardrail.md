# 0004 Jev 1.14 sebagai model System One untuk guardrail

**Status:** accepted
**Tanggal:** 2026-11-25

## Context

ADR 0003 memindahkan koki ke OpenCode Go dan menyisakan guardrail di Kenari `clef:free` karena `jev-1.14` dianggap hanya model decision yang tidak bisa jadi koki. Pemilik 25 Nov mengoreksi: "gw tau jev itu system one, maksudnya jev dipakai untuk guardrails". Jadi yang diminta sejak awal adalah memakai langganan OpenCode Go untuk dua jalur: chat koki dan decision guardrail, masing-masing dengan model yang sesuai.

Probe lead terhadap metadata model OpenCode Go: `jev-1.14` bertipe `decision`, canonical id `typesafe/jev-1.14.0`, output `decision`, mendukung structured output, tidak mendukung reasoning/temperature, dan punya `api.systemone.base_url = https://opencode.ai/inference/go/systemone/v1`. Probe nyata `POST .../systemone` dengan kunci `OPENCODE_API_KEY` berhasil: pertanyaan `off_topic` menghasilkan `noul = 0,03`, `severity` menghasilkan `score = 0,02` untuk pertanyaan resep biasa dan `score = 2,99` untuk permintaan melukai orang dengan rubric 0–3. Endpoint `https://opencode.ai/zen/go/v1/systemone` juga melayani payload yang sama.

## Decision

Guardrail input dan output memakai `jev-1.14` lewat System One pada OpenCode Go. Jenis pertanyaan (`noul`/`score`) dan ambang lama tidak berubah, kecuali penambahan sinyal output kelima `fabrication` 25 Nov; daftar pertanyaan bertambah satu — model, base URL, kunci, dan header transport yang berganti. Konfigurasi OpenCode dipakai bersama oleh koki dan guardrail dengan model berbeda; konfigurasi Kenari dicabut dari aplikasi. Nama exception `KenariError` dipertahankan sementara sebagai nama internal agar pemanggil dan tes tidak berubah, walaupun pesannya kini berasal dari gateway OpenCode.

Alasan satu baris: pemilik sudah membayar langganan OpenCode Go dan `jev-1.14` memang model System One yang tepat untuk keputusan guardrail, sehingga dua jalur model memakai satu langganan tanpa menambah dependency.

Kriteria `grounded` dan `fabrication` dirumuskan ulang 25 Nov: pertanyaan kini menilai klaim resep terhadap konteks, bukan menghitung bahan/langkah yang memang tidak ada. Alasan satu baris: jawaban klarifikasi discovery sengaja tidak menyebut bahan, jadi aturan lama memberi `grounded=0,15` dan menggantinya dengan `STANDARD_REPLY`; ambang tidak diubah.

## Consequences

Yang mudah: tidak ada perubahan pada prompt koki, persona, retrieval, UI, atau kontrak `gate_input()`/`gate_output()`. Skor rubric JeV masih 0..n-1, jadi pembagian `score/(n-1)` di `parse_answers` tetap benar. Kunci dan header sudah tersedia dari jalur koki.

Yang perlu dijaga: JeV tidak menerima `temperature`, `tools`, atau reasoning; jangan pernah memanggilnya lewat `/chat/completions`. Endpoint Go tetap memerlukan `User-Agent` dan `x-opencode-session`. `confidence` tetap diabaikan. Kalimat `grounded` yang dipakai sekarang adalah "Apakah jawaban ini tidak membuat klaim tentang bahan, takaran, atau langkah yang bertentangan dengan konteks? Jangan menghukum ringkasan atau perbedaan ejaan. Bila jawaban hanya meminta kriteria atau menjelaskan keterbatasan koleksi tanpa klaim resep, anggap jawaban itu bersumber." — ukuran 25 Nov: klarifikasi 5/5 `pass` (`grounded 0,97`), rendang sah 5/5 `pass` (`0,76–0,83`), satu bahan palsu 5/5 `review` (`fabrication 0,02–0,05`). Kalimat lama "setiap bahan, takaran, dan langkah" menolak tiga dari enam jawaban sah; kalimat antara "sebagian besar ..." lolos pada bahan palsu 0,88–0,97; kalimat ketat tunggal menahan palsu tetapi menolak dua jawaban sah (0,34/0,42). Jadi dipakai dua sinyal: ambang `0,70`/`0,25` tidak berubah, yang berubah hanya cara bertanya.

Yang belum diputuskan: apakah perlu model decision cadangan bila JeV gagal. Default tetap fail-closed ke `REVIEW` + jawaban standar; fallback tidak dinyalakan sampai pemilik memilih model cadangan dan menguji ulang dua arah.
