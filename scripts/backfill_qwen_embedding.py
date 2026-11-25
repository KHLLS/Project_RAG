"""Backfill `chunks.embedding_qwen` with Qwen3 vectors from the Kenari API.

Operational script, not a runtime path: `rag/embed.py` stays the runtime writer
and lane `ai-eng` owns it. This script exists once, for the shadow-column
migration (spec `embedding-qwen3-kenari`, Solution 2-3; ADR 0005): add
`embedding_qwen vector(1024)`, fill it, then build its HNSW index (005).

Idempotent by construction: rows are selected while `embedding_qwen` is NULL or
has a dimension other than 1024, so a rerun after an interruption writes the
rest and nothing else. One batch is at most 64 texts and commits on its own.

HTTP goes through `rag.transport.post_json`, so there is no new dependency and
the error messages stay status-only. The key, the request headers, and raw
vectors never reach a log line or an exception message.

Run: `python scripts/backfill_qwen_embedding.py --limit 64` with `PG_DSN`,
`KENARI_BASE_URL`, and `KENARI_API_KEY` in the environment or `.env`; the DSN
value is never printed, logged, or stored. `--dry-run` counts pending rows and
writes nothing.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Callable

# `python scripts/backfill_qwen_embedding.py` puts `scripts/` on sys.path, not the
# repo root, so `rag.*` would not import. Run as `-m` would avoid this, but the
# operator command in the spec is the plain path form.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from rag.config import ConfigError, load_env, pg_dsn  # noqa: E402
from rag.db import DatabaseError, connect  # noqa: E402
from rag.transport import KenariError, post_json  # noqa: E402

DEFAULT_MODEL = "qwen3-embedding-0.6b"
EMBEDDING_DIM = 1024
BATCH_SIZE = 64

PENDING_SQL = """
SELECT id, content
FROM chunks
WHERE embedding_qwen IS NULL OR vector_dims(embedding_qwen) <> %s
ORDER BY id
LIMIT %s
"""

COUNT_SQL = """
SELECT count(*)
FROM chunks
WHERE embedding_qwen IS NULL OR vector_dims(embedding_qwen) <> %s
"""

UPDATE_SQL = """
UPDATE chunks
SET embedding_qwen = %s::vector
WHERE id = %s
"""

Logger = Callable[[str], Any]
PostJson = Callable[..., dict[str, Any]]


class BackfillError(RuntimeError):
    """The backfill cannot proceed and the message says what to fix."""


def kenari_settings(values: dict[str, str]) -> tuple[str, str, str]:
    """Return (base_url, api_key, model) from settings; refuse half a config."""
    base_url = (values.get("KENARI_BASE_URL") or "").strip().rstrip("/")
    api_key = (values.get("KENARI_API_KEY") or "").strip()
    model = (values.get("KENARI_EMBEDDING_MODEL") or "").strip() or DEFAULT_MODEL
    if not base_url:
        raise BackfillError(
            "KENARI_BASE_URL belum diset. Isi variabel environment atau baris di "
            ".env repo, lalu jalankan ulang."
        )
    if not api_key:
        raise BackfillError(
            "KENARI_API_KEY belum diset. Isi variabel environment atau baris di "
            ".env repo (berkas itu tidak masuk git), lalu jalankan ulang."
        )
    return base_url, api_key, model


def embed_batch(
    texts: list[str],
    *,
    base_url: str,
    api_key: str,
    model: str = DEFAULT_MODEL,
    post: PostJson | None = None,
) -> list[list[float]]:
    """One `/embeddings` request; vectors in input order, restored via `index`."""
    texts = list(texts)
    if not texts:
        return []
    if len(texts) > BATCH_SIZE:
        raise BackfillError(
            f"satu request embeddings maksimum {BATCH_SIZE} teks; diminta {len(texts)}"
        )

    send = post or post_json
    response = send(
        f"{base_url}/embeddings",
        {"model": model, "input": texts},
        api_key=api_key,
    )

    data = response.get("data")
    if not isinstance(data, list) or len(data) != len(texts):
        got = len(data) if isinstance(data, list) else 0
        raise BackfillError(
            f"respons embeddings tidak lengkap: {got} dari {len(texts)} vektor"
        )

    vectors: list[list[float] | None] = [None] * len(texts)
    for item in data:
        index = item.get("index") if isinstance(item, dict) else None
        embedding = item.get("embedding") if isinstance(item, dict) else None
        if not isinstance(index, int) or not 0 <= index < len(texts):
            raise BackfillError("respons embeddings memuat index di luar rentang input")
        if vectors[index] is not None:
            raise BackfillError(f"respons embeddings memuat index {index} dua kali")
        if not isinstance(embedding, list) or len(embedding) != EMBEDDING_DIM:
            got = len(embedding) if isinstance(embedding, list) else "bukan array"
            raise BackfillError(
                f"respons embeddings memuat vektor {got} dimensi, skema butuh "
                f"{EMBEDDING_DIM}; vektor tidak dipotong atau di-pad"
            )
        vectors[index] = [float(value) for value in embedding]

    if any(vector is None for vector in vectors):
        raise BackfillError("respons embeddings tidak lengkap: ada index yang hilang")
    return [vector for vector in vectors if vector is not None]


def count_pending(conn: Any) -> int:
    with conn.cursor() as cursor:
        cursor.execute(COUNT_SQL, (EMBEDDING_DIM,))
        row = cursor.fetchone()
    return int(row[0])


def backfill(
    conn: Any,
    *,
    base_url: str,
    api_key: str,
    model: str = DEFAULT_MODEL,
    limit: int | None = None,
    dry_run: bool = False,
    batch_size: int = BATCH_SIZE,
    post: PostJson | None = None,
    log: Logger = print,
) -> int:
    """Write pending `embedding_qwen` values; return rows written.

    Each batch commits, so an interruption keeps finished work and the next run
    continues from the pending predicate. No retry loop: a 429 or a 5xx stops the
    run with its status in the message, and the operator reruns it.
    """
    if not 1 <= batch_size <= BATCH_SIZE:
        raise ValueError(f"batch_size must be between 1 and {BATCH_SIZE}, got {batch_size}")

    pending = count_pending(conn)
    log(f"backfill: {pending} chunk menunggu embedding_qwen")
    if dry_run or pending == 0:
        return 0

    written = 0
    while limit is None or written < limit:
        want = batch_size if limit is None else min(batch_size, limit - written)
        with conn.cursor() as cursor:
            cursor.execute(PENDING_SQL, (EMBEDDING_DIM, want))
            rows = cursor.fetchall()
        if not rows:
            break

        vectors = embed_batch(
            [content for _row_id, content in rows],
            base_url=base_url,
            api_key=api_key,
            model=model,
            post=post,
        )
        params = [
            ("[" + ",".join(str(float(value)) for value in vector) + "]", row_id)
            for (row_id, _content), vector in zip(rows, vectors)
        ]
        with conn.cursor() as cursor:
            cursor.executemany(UPDATE_SQL, params)
        conn.commit()

        written += len(rows)
        log(f"backfill: {written} chunk ditulis, {pending - written} tersisa")
    return written


def main(argv: list[str] | None = None, *, env: dict[str, str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Isi chunks.embedding_qwen dengan embedding Qwen3 dari Kenari."
    )
    parser.add_argument("--limit", type=int, default=None, help="berhenti setelah N baris")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="hitung baris yang menunggu, tanpa memanggil API dan tanpa menulis",
    )
    args = parser.parse_args(argv)

    values = load_env(env=env)
    try:
        dsn = pg_dsn(env=values)
        base_url, api_key, model = kenari_settings(values)
    except (ConfigError, BackfillError) as exc:
        print(f"backfill: {exc}")
        return 2

    conn = None
    try:
        conn = connect(dsn)
        written = backfill(
            conn,
            base_url=base_url,
            api_key=api_key,
            model=model,
            limit=args.limit,
            dry_run=args.dry_run,
        )
    except (BackfillError, DatabaseError, KenariError) as exc:
        print(f"backfill: {exc}")
        return 2
    finally:
        if conn is not None:
            conn.close()

    state = "pratinjau" if args.dry_run else "selesai"
    print(f"backfill: {state}, {written} chunk ditulis")
    return 0


if __name__ == "__main__":  # pragma: no cover - operator entry point
    raise SystemExit(main())
