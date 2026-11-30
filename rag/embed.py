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

COUNT_SQL = """
SELECT count(*)
FROM chunks
WHERE embedding_qwen IS NULL
"""
UPDATE_SQL = """
UPDATE chunks
SET embedding_qwen = %s::vector, updated_at = now()
WHERE id = %s
"""

Logger = Callable[[str], Any]


class EmbeddingIncompleteError(RuntimeError):

    def __init__(self, pending: int) -> None:
        self.pending = pending
        super().__init__(
            f"Masih ada {pending} chunk tanpa embedding Qwen. Jalankan "
            "python -m rag.embed sampai selesai sebelum bertanya."
        )


def load_model(name: str | None = None) -> Any:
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
    with conn.cursor() as cursor:
        cursor.execute(COUNT_SQL)
        row = cursor.fetchone()
    return int(row[0])


_verified_lock = threading.Lock()
_verified_conns: set[tuple[int, Any]] = set()


def ensure_embedded(conn: Any) -> None:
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
