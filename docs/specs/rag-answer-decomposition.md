# Dekomposisi `rag.answer.answer()` jadi lima stasiun

status: approved — scope `pm` 30 Nov 2026: **masuk W49/Sprint 2, P2**, owner `ai-eng`. Deadline diff + `pytest -q tests` 636 passed, 10 skipped + `compileall` hijau **Kamis 3 Des 2026 18.00**; verifikasi lead + reviewer read-only 4 Des. Aturan potong sudah ditetapkan sekarang: bila 3 Des tidak hijau, tahap 1 (`Deps` + `_resolve_turn` + `_gate_and_gather`) commit minggu ini, tahap 2 (`_compose` + `_gate_output` + `_assemble`) 8 Des, tanpa perpanjangan. Pemilik menyetujui bentuk lima stasiun 30 Nov 2026; tidak ada perubahan perilaku. Keputusan lengkap: `docs/sprint/2026-W49.md`.
owner: lead
created: 2026-11-30
related: docs/adr/0006-langchain-core-orchestration.md, docs/adr/0007-retrieval-exactness-guard.md, docs/specs/rag-chef-resep-indonesia.md, docs/specs/streaming-jawaban-asisten-resep.md

Rujukan baris di bawah memakai keadaan commit `e7bd75c`.

## Problem

`rag/answer.py::answer()` adalah satu fungsi **256 baris** (322–577) dengan **13 parameter**, **40 cabang**, **22 situs `return`**, dan satu closure bersarang `_run_agent_safe()` di baris 420. Itu seperlima isi `answer.py` di satu fungsi, dan satu-satunya fungsi di repo yang melewati 200 baris.

Tiga sebabnya, terukur:

1. **Satu pintu masuk.** `ui/app.py` dan `ui/state.py` hanya memanggil `answer()`; setiap fitur (foto bahan, discovery, persona, perluasan query, agent, streaming) menambah parameter dan cabang di fungsi yang sama, bukan tahap baru. Sebelas commit menyentuh berkas ini.
2. **Injeksi lewat parameter.** Tujuh dari 13 parameter adalah `*_fn` bertipe `Callable | None` dengan default `None`: `retrieve_fn`, `chat_fn`, `gate_in_fn`, `gate_out_fn`, `expand_fn`, `extract_ingredients_fn`, `agent_fn`. Signature ini merangkap harness tes.
3. **Dua jalur di satu badan fungsi.** Jalur agent (417–491) dan jalur LCEL (493–577) berbentuk sama tetapi ditulis dua kali. Sekitar separuh cabang melayani jalur yang tidak dieksekusi produksi.

Yang dibayar: membaca fungsi ini menuntut mensimulasikan 40 cabang, dan setiap perubahan urutan gate harus diverifikasi di dua tempat.

## Solution

Lima stasiun berurutan. Tiap stasiun satu masukan, satu keluaran bernama, satu aturan gagal.

| # | Fungsi | Masukan | Keluaran | Isi |
|---|---|---|---|---|
| 1 | `_resolve_turn()` | wiring, query, `last_recipe_id`, `pinned_recipe_id`, `in_conversation`, history, image | `Turn` atau `Answer` | query kosong, pre-vision gate, ekstraksi bahan dari foto, penggabungan teks, shortcut klarifikasi, `discovery`, `target_recipe_id` |
| 2 | `_gate_and_gather()` | wiring, `Turn` | `Gathered` | input gate **paralel** dengan agent atau retrieval; menampung hasil ketiganya tanpa memutuskan |
| 3 | `_compose()` | wiring, `Turn`, `Gathered` | `Draft` atau `Answer` | memilih jalur, error agent/retrieve/chat, hasil kosong, `cap_words`, `context`, `recipe_id` |
| 4 | `_gate_output()` | wiring, `Turn`, `Draft` | `Decision` | output gate; tidak menyusun `Answer` |
| 5 | `_assemble()` | `Turn`, `Draft` | `Answer` | `sources` dari `_sources_from`, rakit `Answer` |

`answer()` tinggal **sekitar 15 baris**: resolve → gather → compose → gate → assemble, dengan `_refusal()` untuk dua cabang penolakan dan `_finish()` dipanggil di empat titik keluar (dari 22).

```python
def answer(query, last_recipe_id=None, *, deps=None, pinned_recipe_id=None,
           in_conversation=False, history=None, image=None) -> Answer:
    wiring = (deps or Deps()).wiring()
    started = time.perf_counter()
    turn = _resolve_turn(wiring, query, last_recipe_id=last_recipe_id,
                         pinned_recipe_id=pinned_recipe_id,
                         in_conversation=in_conversation, history=history, image=image)
    if isinstance(turn, Answer):
        return _finish(turn, started)
    gathered = _gate_and_gather(wiring, turn)
    if gathered.decision.verdict is not systemone.Verdict.PASS:
        return _finish(_refusal(gathered.decision, discovery=...), started)
    draft = _compose(wiring, turn, gathered)
    if isinstance(draft, Answer):
        return _finish(draft, started)
    decision = _gate_output(wiring, turn, draft)
    if decision.verdict is not systemone.Verdict.PASS:
        return _finish(_refusal(decision, discovery=...), started)
    return _finish(_assemble(turn, draft), started)
```

Parameter publik `answer()` turun dari 13 ke 7. `ui/` **tidak berubah**: tidak ada satu pun call site UI yang menyuntik `*_fn`.

## Contract

### `Deps` (publik)

```python
@dataclass(frozen=True)
class Deps:
    retrieve_fn: Callable[..., list[Any]] | None = None
    chat_fn: Callable[..., str] | None = None
    gate_in_fn: Callable[..., systemone.Decision] | None = None
    gate_out_fn: Callable[..., systemone.Decision] | None = None
    expand_fn: Callable[[str], list[str]] | None = None
    extract_ingredients_fn: Callable[[bytes, str], list[str]] | None = None
    agent_fn: Callable[..., agent.AgentResult] | None = None

    def wiring(self) -> _Wiring: ...
```

`_Wiring` privat berisi callable yang sudah pasti dipakai plus bendera `use_agent`, dihitung **sekali** di satu tempat. Sekarang logika itu ada di sepuluh baris pertama `answer()`.

### Invarian yang wajib selamat

Empat hal ini bukan selera; melanggarnya mengubah perilaku produksi tanpa satu tes pun gagal.

1. **`None` berarti "tidak disuntik", bukan "pakai default di dataclass".** Kalau field diberi default nyata (`retrieve_fn=retrieve_module.retrieve`), maka `retrieve_fn is None` selalu `False` dan `use_agent` selalu `False`: produksi diam-diam pindah ke jalur LCEL. Sentinel harus tetap `None` sampai `wiring()` menghitung.
2. **`use_agent = agent_fn is not None or (retrieve_fn is None and chat_fn is None)`,** dihitung dari nilai mentah sebelum diisi.
3. **Fallback `expand_fn` hanya bila `expand_fn is None and retrieve_fn is None and not use_agent`,** ke `expand.expand_queries`. Pemanggil yang menyuntik `retrieve_fn` tetap mengendalikan perluasan sepenuhnya.
4. **Gate input berjalan paralel dengan gather.** `RunnableParallel` diukur 0,43 detik untuk dua tugas 0,4 detik, jadi konkuren, bukan hiasan. Stasiun 2 wajib mempertahankannya; menjalankan berurutan menambah satu round-trip guardrail ke setiap giliran.

### Asimetri yang dipertahankan, bukan diperbaiki

Jalur agent menghitung `discovery` sukses dari `len(recipes) != 1` (baris 467, 488), bukan dari `turn.discovery`. Jalur LCEL memakai `turn.discovery` (573). Penolakan output gate juga berbeda: jalur agent `discovery=False`, jalur LCEL `discovery=turn.discovery` (556–563). Spec ini **mempertahankan** keduanya apa adanya. Menyeragamkannya mengubah perilaku bilah konteks UI, jadi keputusannya milik `pm`/`uiux`, bukan refactor ini.

### Peta 19 kondisi keluar

Tabel ini yang membuktikan tidak ada cabang yang hilang. Kolom "lama" = baris di `e7bd75c`.

| Kondisi | Lama | Pemilik baru |
|---|---|---|
| query kosong tanpa gambar | 356 | `_resolve_turn` |
| pre-vision gate tidak PASS | 368 | `_resolve_turn` |
| gambar terlalu besar / tidak valid | 376 | `_resolve_turn` |
| vision error (Kenari) | 379 | `_resolve_turn` |
| vision error lain | 382 | `_resolve_turn` |
| bahan kosong tanpa teks | 385 | `_resolve_turn` |
| klarifikasi statis | 405 | `_resolve_turn` |
| input gate tidak PASS (agent) | 450 | `answer()` via `_refusal` |
| input gate tidak PASS (LCEL) | 514 | `answer()` via `_refusal` |
| error agent | 456 | `_compose` |
| jawaban agent kosong | 461 | `_compose` |
| error retrieve | 520 | `_compose` |
| nol resep | 525 | `_compose` |
| chat error (Kenari) | 537 | `_compose` |
| chat error lain | 542 | `_compose` |
| output gate tidak PASS (agent) | 477 | `answer()` via `_refusal` |
| output gate tidak PASS (LCEL) | 556 | `answer()` via `_refusal` |
| agent sukses | 482 | `_assemble` |
| LCEL sukses | 568 | `_assemble` |

## Acceptance criteria

Semua dapat dites; tidak ada yang bersandar pada pembacaan mata.

1. `answer()` ≤ 60 baris dan tidak memuat `def` bersarang. Diukur dengan `inspect.getsource` + `ast`.
2. `inspect.signature(answer)` menunjukkan 7 parameter dan nol parameter berakhiran `_fn`.
3. Suite penuh tetap **636 passed, 10 skipped** (acuan `e7bd75c`); tidak boleh turun satu pun.
4. `Deps().wiring().use_agent is True` dan `Deps(chat_fn=fake).wiring().use_agent is False`. Dua tes ini yang menjaga invarian sentinel.
5. Gate dan gather terbukti konkuren: fake gate menunggu `threading.Event` yang diset fake retrieve, dan sebaliknya, dengan `wait(2)` lalu `assert` — bukan `sleep`. Bila urutannya serial, tes gagal dalam 2 detik, tidak menggantung.
6. Satu tes per stasiun: `_resolve_turn` untuk enam kondisi pertama tabel, `_compose` untuk lima kondisi error/kosong, `_refusal` untuk bendera `discovery` per jalur, `_assemble` untuk kasus multi-resep (`discovery=True`, `recipe_id=None`).
7. Setiap baris tabel 19 kondisi punya tes yang memicunya. Bila satu kondisi hanya bisa dipicu lewat jalur LCEL, tes menyuntik `chat_fn` eksplisit.
8. Tidak ada baris `logger.info`/`warning`/`exception` yang hilang: `git diff` menampilkan nol penghapusan pada baris log.
9. `git diff --stat` hanya menyentuh empat berkas: `rag/answer.py`, `tests/rag/test_answer.py`, `tests/rag/test_chef.py`, `tests/rag/test_retrieve.py` (tiga berkas tes memigrasikan ±10 call site `*_fn=` menjadi `Deps(...)`).

## Out of scope

- Menghapus atau mempromosikan jalur LCEL (`rag/chain.py`). Butuh eval pembanding agent versus chain dan keputusan `pm`.
- Mengubah teks copy, urutan gate, nilai route, atau bendera `discovery` mana pun.
- Menyentuh `ui/`, `prompts/`, `guardrails/`, `evals/`, `db/`.
- Memindahkan `normalize_title` (ADR 0008).
- Memecah `rag/retrieve.py` atau `run_agent()`.

## Risiko dan rollback

Ini jalur terpanas aplikasi, jadi risikonya nyata meski perilaku tidak berubah. Mitigasi: 636 tes sebagai jaring, tabel 19 kondisi sebagai daftar periksa, dan AST pembanding untuk membuktikan setiap stasiun hanya memindahkan blok yang sudah ada. Rollback cukup `git revert` satu commit; tidak ada migrasi, tidak ada perubahan konfigurasi runtime.

Bila satu lane tidak selesai dalam satu putaran, pecah jadi dua: `Deps` + `_resolve_turn` + `_gate_and_gather` dulu (commit hijau), lalu `_compose` + `_gate_output` + `_assemble`.
