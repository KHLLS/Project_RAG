"""Embed `chunks.content` with Qwen3 0.6B through the Kenari `/embeddings` API.

Spec `embedding-qwen3-kenari` / ADR 0005: 1024 dimensions, one request per batch
of at most 64 texts. No local model library is imported on the runtime path:
`load_model()` returns the cheap Kenari configuration from `rag.config`, and
every vector comes from `rag.transport.post_json`.

Idempotent by construction: a row is picked only while `embedding_qwen` is NULL,
so a rerun after a partial batch writes the rest and nothing else. Width is
guaranteed by the column type `vector(1024)`, not by a runtime check, so the
pending predicate stays a plain NULL test and never scans vector dimensions.
The API is the source of the vectors; results are put back in input order
through each item's `index`, and a missing, duplicated, or wrong-width vector is
an error rather than a silently padded row.

Run: `python -m rag.embed` with `PG_DSN`, `KENARI_BASE_URL`, and `KENARI_API_KEY`
in the environment or in `.env`. This module does not run itself from a test or
from another lane.
"""

from __future__ import annotations

import argparse
import math
import os
import threading
from dataclasses import replace
from typing import Any, Callable, Iterable

from . import db, transport
from .config import ConfigError, embedding_config

MODEL_NAME = "qwen3-embedding-0.6b"
EMBEDDING_DIM = 1024
BATCH_SIZE = 64
EMBEDDING_TIMEOUT = 60

PENDING_SQL = """
SELECT id, content
FROM chunks
WHERE embedding_qwen IS NULL
ORDER BY id
LIMIT %s
"""
"""Rows still waiting for a Qwen vector: a plain NULL test.

Width is not checked here. `chunks.embedding_qwen` is declared `vector(1024)`,
so a non-NULL value already has 1024 dimensions; adding `vector_dims(...)`
would scan 29k rows on every retrieval gate for no possible gain.

Only the LIMIT is bound, hence one parameter at the call site.
"""

COUNT_SQL = """
SELECT count(*)
FROM chunks
WHERE embedding_qwen IS NULL
"""
"""Number of chunks still missing a Qwen vector.

Same reasoning as `PENDING_SQL`: the `vector(1024)` column type guarantees the
width, so the count is a NULL test with no parameters.
"""

UPDATE_SQL = """
UPDATE chunks
SET embedding_qwen = %s::vector, updated_at = now()
WHERE id = %s
"""

Logger = Callable[[str], Any]


class EmbeddingIncompleteError(RuntimeError):
    """Similarity search was asked for while chunks still have no Qwen vector.

    A partially embedded collection answers from a fraction of the recipes
    without failing, so retrieval refuses instead. The message carries the count
    and the fix, never the DSN.
    """

    def __init__(self, pending: int) -> None:
        self.pending = pending
        super().__init__(
            f"Masih ada {pending} chunk tanpa embedding Qwen. Jalankan "
            "python -m rag.embed sampai selesai sebelum bertanya."
        )


def load_model(name: str | None = None) -> Any:
    """Return the Kenari embedding client settings, not a local model.

    Nothing is downloaded and no weights are held; the object is only a
    base URL, key, and model name. `name` overrides `KENARI_EMBEDDING_MODEL`
    for the operator CLI, so the environment stays the default.
    """
    config = embedding_config()
    if name and name != config.model:
        config = replace(config, model=name)
    return config


def embed_texts(
    model: Any,
    texts: Iterable[str],
    *,
    batch_size: int = BATCH_SIZE,
    post: Callable[..., dict[str, Any]] | None = None,
) -> list[list[float]]:
    """Embed `texts` in one `/embeddings` request, returning vectors in input order.

    `batch_size` is capped by `BATCH_SIZE`: the API accepts at most 64 inputs per
    request, so a caller that asks for more is refused instead of split into
    silently repeated calls. There is no retry on this path; a transport or
    response failure surfaces to the caller.
    """
    items = list(texts)
    if not items:
        return []
    limit = min(int(batch_size), BATCH_SIZE)
    if limit < 1:
        raise ValueError(f"batch_size harus >= 1, bukan {batch_size!r}")
    if len(items) > limit:
        raise ValueError(
            f"satu request embeddings maksimum {limit} teks; diminta {len(items)}"
        )

    send = post or transport.post_json
    response = send(
        model.endpoint("embeddings"),
        {"model": model.model, "input": items},
        api_key=model.api_key,
        timeout=EMBEDDING_TIMEOUT,
    )
    return _ordered_vectors(response, len(items))


def _validated_vector(embedding: Any) -> list[float]:
    if not isinstance(embedding, list) or len(embedding) != EMBEDDING_DIM:
        got = len(embedding) if isinstance(embedding, list) else "bukan array"
        raise ValueError(
            f"respons embeddings memuat vektor {got} dimensi, skema butuh "
            f"{EMBEDDING_DIM}; vektor tidak dipotong atau di-pad"
        )
    parsed: list[float] = []
    squared_sum = 0.0
    for value in embedding:
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise ValueError("respons embeddings memuat nilai vektor non-numerik")
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("respons embeddings memuat nilai vektor tidak berhingga")
        parsed.append(number)
        squared_sum += number * number
    norm = math.sqrt(squared_sum)
    if not 0.95 <= norm <= 1.05:
        raise ValueError(
            f"respons embeddings memuat vektor tidak ternormalisasi L2 (norm={norm:.3f})"
        )
    return parsed


def _ordered_vectors(response: Any, expected: int) -> list[list[float]]:
    """Vectors from the API response, restored to input order via `index`.

    The response is data, not an ordered list: an item carries its own `index`,
    so a server that reorders the batch cannot silently attach the wrong recipe
    to the wrong row. Incomplete data is a hard error, not a partial write.
    """
    data = response.get("data") if isinstance(response, dict) else None
    if not isinstance(data, list) or len(data) != expected:
        got = len(data) if isinstance(data, list) else 0
        raise ValueError(
            f"respons embeddings tidak lengkap: {got} dari {expected} vektor"
        )

    vectors: list[list[float] | None] = [None] * expected
    for item in data:
        if not isinstance(item, dict):
            raise ValueError("respons embeddings memuat item yang bukan objek")
        index = item.get("index")
        if (
            not isinstance(index, int)
            or isinstance(index, bool)
            or not 0 <= index < expected
        ):
            raise ValueError(
                f"respons embeddings memuat index {index!r} di luar rentang input"
            )
        if vectors[index] is not None:
            raise ValueError(f"respons embeddings memuat index {index} dua kali")
        vectors[index] = _validated_vector(item.get("embedding"))

    if any(vector is None for vector in vectors):
        raise ValueError("respons embeddings tidak lengkap: ada index yang hilang")
    return [vector for vector in vectors if vector is not None]


def vector_literal(values: Iterable[float]) -> str:
    """pgvector text literal. Values are floats, never user text."""
    return "[" + ",".join(f"{float(value):.9g}" for value in values) + "]"


def count_pending(conn: Any) -> int:
    """Count chunks whose `embedding_qwen` is still NULL.

    No dimension parameter is sent: `chunks.embedding_qwen` is a `vector(1024)`
    column, so the column type, not this query, is what guarantees the width.
    """
    with conn.cursor() as cursor:
        cursor.execute(COUNT_SQL)
        row = cursor.fetchone()
    return int(row[0])


_verified_lock = threading.Lock()
_verified_conns: set[tuple[int, Any]] = set()


def ensure_embedded(conn: Any) -> None:
    """Raise `EmbeddingIncompleteError` unless every chunk has a Qwen vector.

    "Complete" means no NULL `embedding_qwen`: the column is `vector(1024)`, so
    the type guarantees the width and this gate is a cheap NULL test, not a
    per-row dimension scan. Retrieval calls this before touching the vector
    index: a half-built index silently ranks from a subset, which reads like a
    wrong answer rather than a setup problem.

    Once verified `0` on a real open persistent connection (`conn.closed is
    False`), subsequent queries on that connection skip the extra round-trip.
    """
    cacheable = getattr(conn, "closed", None) is False
    key = (id(conn), count_pending)
    if cacheable:
        with _verified_lock:
            if key in _verified_conns:
                return
    pending = count_pending(conn)
    if pending > 0:
        raise EmbeddingIncompleteError(pending)
    if cacheable:
        with _verified_lock:
            _verified_conns.add(key)


def check_batch_size(batch_size: int) -> None:
    """Refuse a batch the API cannot accept. One message for both callers."""
    if not 1 <= batch_size <= BATCH_SIZE:
        raise ValueError(
            f"batch_size harus antara 1 dan {BATCH_SIZE}, bukan {batch_size!r}"
        )


def write_pending(
    conn: Any,
    embed_fn: Callable[[list[str]], list[list[float]]],
    *,
    batch_size: int = BATCH_SIZE,
    limit: int | None = None,
    dry_run: bool = False,
    log: Logger = print,
    label: str = "embed",
) -> int:
    """Write vectors batch by batch until no pending row remains.

    One loop serves `embed_pending` and the operator backfill; each caller
    brings its own `embed_fn`. `dry_run` counts and logs without calling
    `embed_fn` or writing. Every batch commits, so an interruption keeps
    finished work and the next run continues from the pending predicate.
    """
    check_batch_size(batch_size)

    pending = count_pending(conn)
    log(f"{label}: {pending} chunk menunggu embedding Qwen")
    if dry_run or pending == 0:
        return 0

    written = 0
    while pending and (limit is None or written < limit):
        want = batch_size if limit is None else min(batch_size, limit - written)
        with conn.cursor() as cursor:
            cursor.execute(PENDING_SQL, (want,))
            rows = cursor.fetchall()
        if not rows:
            break

        vectors = embed_fn([content for _row_id, content in rows])
        with conn.cursor() as cursor:
            cursor.executemany(
                UPDATE_SQL,
                [
                    (vector_literal(vector), row_id)
                    for (row_id, _content), vector in zip(rows, vectors)
                ],
            )
        conn.commit()

        written += len(rows)
        pending = max(0, pending - len(rows))
        log(f"{label}: {written} chunk ditulis, {pending} tersisa")
    return written


def embed_pending(
    conn: Any,
    model: Any,
    *,
    batch_size: int = BATCH_SIZE,
    limit: int | None = None,
    log: Logger = print,
    dry_run: bool = False,
    post: Callable[..., dict[str, Any]] | None = None,
) -> int:
    """Write embeddings batch by batch until no pending row remains.

    Returns the number of rows written. `post=None` keeps the runtime transport,
    `rag.transport.post_json`; `dry_run` only counts and logs.
    """
    return write_pending(
        conn,
        lambda texts: embed_texts(model, texts, batch_size=batch_size, post=post),
        batch_size=batch_size,
        limit=limit,
        dry_run=dry_run,
        log=log,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Embed pending recipe chunks into pgvector.")
    parser.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    parser.add_argument("--limit", type=int, default=None, help="stop after this many rows")
    parser.add_argument("--model", default=None, help="override KENARI_EMBEDDING_MODEL")
    args = parser.parse_args(argv)

    if not (os.environ.get("PG_DSN") or "").strip():
        print("PG_DSN belum diset; arahkan ke container pgvector lalu jalankan ulang.")
        return 2

    try:
        model = load_model(args.model)
    except ConfigError as exc:
        print(f"embed: {exc}")
        return 2

    conn = db.connect()
    try:
        written = embed_pending(
            conn, model, batch_size=args.batch_size, limit=args.limit
        )
    finally:
        conn.close()
    print(f"embed: selesai, {written} chunk ditulis")
    return 0


if __name__ == "__main__":  # pragma: no cover - operator entry point
    raise SystemExit(main())
