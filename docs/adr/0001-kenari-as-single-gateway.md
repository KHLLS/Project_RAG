# 0001 Kenari sebagai satu gateway untuk koki dan guardrail

**Status:** accepted
**Tanggal:** 2026-11-24

## Context

Spec awal memakai OpenRouter untuk koki dan System One/TypeSafe untuk guardrail dengan satu kunci. Pemilik membatalkan OpenRouter 24 Nov dan menaruh `KENARI_API_KEY` serta `KENARI_BASE_URL` di `.env` yang tidak masuk git. Kenari menyediakan chat yang kompatibel dengan OpenAI dan antarmuka System One di satu base URL, termasuk model gratis.

## Decision

Semua panggilan model aplikasi memakai Kenari. Koki memakai model tetap `deepseek-v4-1-flash` lewat chat completions. Guardrail memakai `clef:free` lewat System One dengan pertanyaan `noul` dan `score`. Tidak ada `typesafe-sdk` dan tidak ada `OPENROUTER_API_KEY` di aplikasi. Rantai fallback guardrail tidak dinyalakan sampai pemilik mengizinkan.

## Consequences

Yang mudah: satu kunci, satu base URL, dan biaya Rp0 untuk kedua jalur selama model gratis tersedia. Probe live 24 Nov atas `clef:free` memberi `noul = 0,993` dengan 38 token input dan 0 token output.

Yang sulit: route `kenari-free` bukan model tetap, jadi versi jawaban bisa berganti dan angka evaluasi harus menyebut model yang aktif saat pengukuran. Itulah sebabnya koki memakai model eksplisit sejak 24 Nov; pemilik memilih `deepseek-v4-1-flash` dan menolak `laguna-xs-2-1:free`. Antarmuka System One punya kontrak sendiri, bukan SDK OpenAI atau Anthropic, sehingga klien guardrail ditulis terpisah dari klien koki.

Yang tidak bisa dilakukan: memakai `clef:free` sebagai model chat, atau memakai `kenari-free` sebagai guardrail. Gateway menolak keduanya.
