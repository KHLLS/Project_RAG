"""Write recipe chunks into the pgvector `chunks` table (lane data).

Spec A2/A3/A4/A6/A16/A17. This module only builds rows and writes them;
`embedding` stays NULL and lane `ai-eng` fills it (`rag/embed.py` picks rows
whose embedding is NULL). No DDL here: `db/migrations/001_chunks.sql` owns the
table.

Two seams:
  * `plan_load(rows, token_len, seed, fraction) -> (chunks, report)` is pure.
    It splits the corpus, builds chunks for the index side only, and returns
    the counts the operator log needs. Held-out rows never leave this step.
  * `write_chunks(conn, chunks, batch_size, log) -> (inserted, skipped)` writes
    through a caller-supplied connection, one commit per batch.

Idempotent by construction: the table's UNIQUE (`recipe_id`, `chunk_type`) plus
`ON CONFLICT DO NOTHING` means a rerun inserts the missing rows and reports the
rest as skipped, so an interrupted run resumes by running it again.

The chunk window is measured with `word_token_len` (one token per word), the
same proxy the contract numbers were verified with (PROGRESS 24 Nov). That is a
lower bound on the model's tokens, so `rag/embed.py` still owns the exact
128-token check with the real tokenizer. `token_len` is injected, so nothing
here imports sentence-transformers and the loader stays offline.

Run: `python -m ingest.load` with `PG_DSN` in the environment. The DSN value is
never printed, logged, or stored.

`SEED` is the one ingest seed (spec A6: the held-out split must not move between
runs). `--seed` exists only so the run states which seed it used; `main()` rejects
any value other than `SEED` before touching the database, and the evaluator
imports this same constant instead of hardcoding a second copy.

`HELDOUT_FRACTION` is locked the same way for the same reason: the evaluator
(`evals/recall.py`) measures recall against a 5% held-out split, so `--fraction`
only accepts `HELDOUT_FRACTION`. A smaller fraction would leave evaluator
queries inside the index and the recall number would rise without retrieval
improving. Both guards run in `main()` before `_connect()`, so a rejected value
never reaches the database.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Any, Callable, Iterable

from .chunk import iter_recipes, make_chunks, split_heldout

DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"
SEED = 42
HELDOUT_FRACTION = 0.05
BATCH_SIZE = 500

# Only the columns the loader owns; `embedding` is deliberately absent so it
# keeps its NULL and stays visible to the embedding lane.
INSERT_SQL = """
INSERT INTO chunks
    (recipe_id, category, title, chunk_type, content, source_url, loves)
VALUES (%s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (recipe_id, chunk_type) DO NOTHING
"""

# `is_nullable` confirms the column can still take the loader's NULL. The
# migration currently says NOT NULL, so this check turns a raw
# NotNullViolation into an instruction instead of a stack trace.
NULLABLE_SQL = """
SELECT is_nullable
FROM information_schema.columns
WHERE table_schema = current_schema()
  AND table_name = 'chunks'
  AND column_name = 'embedding'
"""

Logger = Callable[[str], Any]


class LoadError(RuntimeError):
    """The load cannot proceed and the message says what to fix."""


def word_token_len(text: str) -> int:
    """Tokenizer proxy: one token per whitespace-separated word."""
    return len(text.split())


def plan_load(
    rows: Iterable[dict],
    token_len: Callable[[str], int],
    *,
    seed: int = SEED,
    fraction: float = HELDOUT_FRACTION,
) -> tuple[list[dict], dict]:
    """Return (index chunks, report) for the corpus. No database involved."""
    index_rows, heldout_rows, report = split_heldout(
        rows, token_len, seed=seed, fraction=fraction
    )
    chunks = [
        chunk for row in index_rows for chunk in make_chunks(row, token_len)
    ]
    planned = {
        **report,
        "heldout": len(heldout_rows),
        "index": len(index_rows),
        "chunks": len(chunks),
        "empty": sum(1 for chunk in chunks if not chunk["content"].strip()),
    }
    return chunks, planned


def write_chunks(
    conn: Any,
    chunks: Iterable[dict],
    *,
    batch_size: int = BATCH_SIZE,
    log: Logger = print,
) -> tuple[int, int]:
    """Write `chunks` in batches; return (inserted, skipped).

    Each batch commits, so an interruption keeps finished work and the next run
    continues from the rows the unique key says are missing.
    """
    if batch_size < 1:
        raise ValueError(f"batch_size must be at least 1, got {batch_size}")

    inserted = 0
    processed = 0
    batch: list[tuple] = []
    for chunk in chunks:
        batch.append(_row(chunk))
        if len(batch) >= batch_size:
            processed += len(batch)
            inserted += _write_batch(conn, batch)
            batch = []
            log(f"load: {inserted} baris ditulis, {processed} diproses")

    if batch:
        processed += len(batch)
        inserted += _write_batch(conn, batch)
        log(f"load: {inserted} baris ditulis, {processed} diproses")
    return inserted, processed - inserted


def run(
    conn: Any,
    rows: Iterable[dict],
    token_len: Callable[[str], int] = word_token_len,
    *,
    seed: int = SEED,
    fraction: float = HELDOUT_FRACTION,
    batch_size: int = BATCH_SIZE,
    log: Logger = print,
) -> dict:
    """Check the schema, plan the index side, write it, return the counts."""
    _require_nullable_embedding(conn)

    chunks, report = plan_load(rows, token_len, seed=seed, fraction=fraction)
    log(
        f"load: {report['total']} baris CSV, {report['heldout']} held-out, "
        f"{report['index']} baris ter-index"
    )
    log(
        f"load: {report['chunks']} chunk dibangun "
        f"(bahan {report['bahan']}, langkah {report['langkah']}, "
        f"lengkap {report['lengkap']}, truncated {report['truncated']}, "
        f"konten kosong {report['empty']})"
    )

    inserted, skipped = write_chunks(
        conn, chunks, batch_size=batch_size, log=log
    )
    written = {
        **report,
        "inserted": inserted,
        "skipped": skipped,
    }
    log(f"load: {inserted} baris baru, {skipped} dilewati (sudah ada)")
    return written


def _row(chunk: dict) -> tuple:
    return (
        chunk["recipe_id"],
        chunk["category"],
        chunk["title"],
        chunk["chunk_type"],
        chunk["content"],
        chunk["source_url"],
        chunk["loves"],
    )


def _write_batch(conn: Any, batch: list[tuple]) -> int:
    inserted = 0
    with conn.cursor() as cursor:
        for params in batch:
            cursor.execute(INSERT_SQL, params)
            inserted += cursor.rowcount
    conn.commit()
    return inserted


def _require_nullable_embedding(conn: Any) -> None:
    with conn.cursor() as cursor:
        cursor.execute(NULLABLE_SQL)
        row = cursor.fetchone()
    if row is None:
        raise LoadError(
            "Tabel chunks tidak ditemukan. Jalankan db/migrations/001_chunks.sql "
            "lebih dulu; lane data tidak membuat tabel atau menjalankan DDL."
        )
    if row[0] != "YES":
        raise LoadError(
            "Kolom chunks.embedding masih NOT NULL, jadi baris tanpa embedding "
            "tidak bisa ditulis. Lane data tidak menjalankan DDL: minta lane db "
            "menjalankan `ALTER TABLE chunks ALTER COLUMN embedding DROP NOT NULL` "
            "(kontrak: load menulis embedding NULL, ai-eng yang mengisi)."
        )


def _require_locked_seed(seed: int) -> None:
    """Refuse any ingest seed other than `SEED`; the split must not move."""
    if seed != SEED:
        raise LoadError(
            f"Seed ingesti terkunci ke {SEED}, tetapi --seed {seed} diminta. "
            f"Index dan held-out harus dibangun dengan SEED = {SEED} saja, "
            "karena evaluator membaca konstanta yang sama (ingest.load.SEED)."
        )


def _require_locked_fraction(fraction: float) -> None:
    """Refuse any held-out fraction other than `HELDOUT_FRACTION`.

    The evaluator measures recall against the 5% split named by this constant. An
    index built from a different fraction is not the index that number describes:
    held-out rows could stay in the index and recall would rise without the
    retriever improving.
    """
    if fraction != HELDOUT_FRACTION:
        raise LoadError(
            f"Fraksi held-out terkunci ke {HELDOUT_FRACTION}, tetapi "
            f"--fraction {fraction} diminta. Index harus dibangun dari split "
            f"yang sama dengan yang dibaca evaluator (evals/recall.py: "
            f"HELDOUT_FRACTION = {HELDOUT_FRACTION}); fraksi lain membuat baris "
            "held-out tetap ter-index dan angka recall naik palsu."
        )


def _connect() -> Any:
    dsn = (os.environ.get("PG_DSN") or "").strip()
    if not dsn:
        raise LoadError(
            "PG_DSN belum diset. Arahkan ke container pgvector proyek lalu "
            "jalankan ulang."
        )
    try:
        import psycopg
    except ModuleNotFoundError as exc:  # pragma: no cover - environment guard
        raise LoadError(
            "Driver database (psycopg) belum terpasang. Pasang `psycopg[binary]` "
            "dari requirements.txt."
        ) from exc
    try:
        return psycopg.connect(dsn)
    except Exception as exc:
        raise LoadError(
            "Tidak bisa terhubung ke database resep. Pastikan container pgvector "
            "berjalan dan PG_DSN benar, lalu coba lagi."
        ) from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Muat chunk resep ke tabel pgvector `chunks`."
    )
    parser.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    parser.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    parser.add_argument(
        "--seed",
        type=int,
        default=SEED,
        help=f"Seed ingesti; terkunci ke {SEED} (spec A6). Nilai lain ditolak.",
    )
    parser.add_argument(
        "--fraction",
        type=float,
        default=HELDOUT_FRACTION,
        help=(
            f"Fraksi held-out; terkunci ke {HELDOUT_FRACTION} (spec A6) karena "
            "evaluator membaca split yang sama. Nilai lain ditolak sebelum DB "
            "disentuh."
        ),
    )
    args = parser.parse_args(argv)

    conn = None
    try:
        _require_locked_seed(args.seed)
        _require_locked_fraction(args.fraction)
        conn = _connect()
        stats = run(
            conn,
            iter_recipes(args.data_dir),
            seed=args.seed,
            fraction=args.fraction,
            batch_size=args.batch_size,
        )
    except LoadError as exc:
        print(f"load: {exc}")
        return 3
    finally:
        if conn is not None:
            conn.close()

    print(f"load: selesai, {stats['inserted']} baris baru")
    return 0


if __name__ == "__main__":  # pragma: no cover - operator entry point
    raise SystemExit(main())
