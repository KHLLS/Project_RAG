# 0003 OpenCode Go sebagai satu gateway (koki); guardrail menyusul di ADR 0004

**Status:** accepted, judul diperbaiki 25 Nov 2026
**Tanggal:** 2026-11-25

## Context

ADR 0001 memakai Kenari untuk koki dan guardrail karena keduanya tersedia di satu base URL. Pemilik 25 Nov menyatakan sudah berlangganan OpenCode Go dan meminta model di aplikasi Project_NLP memakai OpenCode. `OPENCODE_API_KEY` sudah ada di `.env` yang tidak masuk git.

Probe lead terhadap `https://opencode.ai/zen/go/v1/models` menunjukkan `jev-1.14` tersedia, tetapi model itu bertipe `decision`: keluaran `decision`, endpoint `systemone`, tidak mendukung chat-completions, reasoning, atau temperature. Jadi `jev-1.14` tidak bisa dijadikan koki resep. Model chat yang tersedia dan paling dekat dengan pilihan pemilik sebelumnya adalah `deepseek-v4.1-flash` lewat chat-completions. Probe lead: 600 token → `finish_reason=length` dengan reasoning 1.305 karakter; 1.600 dan 4.096 → `stop` dengan teks 679–858 karakter.

## Decision

Koki memakai `deepseek-v4.1-flash` lewat OpenAI-compatible endpoint OpenCode Go, base URL default `https://opencode.ai/zen/go/v1`, kunci dari `OPENCODE_API_KEY`, dan header `x-opencode-session` yang stabil per sesi aplikasi. Saat ADR ini ditulis, konfigurasi koki masih dipisahkan dari `kenari_config()`; 25 Nov konfigurasi disatukan di `OpenCodeConfig` dan guardrail ikut pindah ke `jev-1.14` (ADR 0004), jadi ADR 0001 tidak lagi berlaku. `jev-1.14` tidak dipakai untuk koki; tempatnya jalur decision/guardrail dengan kontrak `systemone`, bukan `chat/completions`.

Alasan satu baris: langganan OpenCode Go sudah dibayar pemilik, jadi memakai model chat di sana menghilangkan ketergantungan koki pada kuota Kenari tanpa mengganti perilaku model.

Base URL kanonik untuk paket Go menurut dokumentasi OpenCode adalah `https://opencode.ai/inference/go/openai/v1`; aplikasi saat ini memakai alias `https://opencode.ai/zen/go/v1` yang masih melayani kunci yang sama. URL `https://opencode.ai/inference/openai/v1` dari contoh Inference API adalah jalur pay-as-you-go: probe 25 Nov dengan kunci ini mengembalikan HTTP 402 `Insufficient balance`, jadi tidak dipakai.

## Consequences

Yang mudah: kontrak `chat(messages)` tidak berubah; UI, RAG, retrieval, dan prompt tidak perlu tahu gateway mana yang dipakai. Kunci OpenCode dan Kenari dulunya terpisah; sejak ADR 0004 aplikasi hanya memakai `OPENCODE_API_KEY`. Tidak ada dependency baru; `urllib` stdlib sudah dipakai transport.

Yang perlu dijaga: endpoint Go menolak request tanpa `User-Agent` yang wajar dan tanpa `x-opencode-session` (masing-masing 403 dan 400). Transport harus mengirim keduanya tanpa mencetak kunci. Nilai `max_tokens` tetap 4.096. Mulai 25 Nov, `reasoning_effort="none"` menjadi bawaan karena pemikiran bawaan menunda teks pertama 13–20 detik; delapan jawaban rendang dengan opsi itu tetap lolos guardrail output. Alasan satu baris: latensi di luar teks jawaban tidak berguna bagi pengguna.

Guardrail kemudian ikut dipindah ke `jev-1.14` lewat `systemone` pada 25 Nov setelah pemilik mengoreksi maksudnya (lihat ADR 0004). ADR 0001 tidak lagi berlaku untuk jalur mana pun dalam aplikasi ini.
