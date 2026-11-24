"""Embed `chunks.content` with the 384-dim multilingual model and write pgvector.

Spec A1: `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, L2
normalised, `max_seq_length = 128`. Idempotent by construction: a row is picked
only while `embedding` is NULL or has a dimension other than 384, so a rerun
after a partial batch writes the rest and nothing else.

The model and `psycopg` are imported lazily, so importing this module (and the
tests that stub them) needs no download and no network.

Run: `python -m rag.embed` with `PG_DSN` in the environment. This module does
not run itself from a test or from another lane.
"""

from __future__ import annotations

import argparse
import os
from typing import Any, Callable, Iterable

from . import db

MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
EMBEDDING_DIM = 384
MAX_SEQ_LENGTH = 128
BATCH_SIZE = 64

PENDING_SQL = """
SELECT id, content
FROM chunks
WHERE embedding IS NULL OR vector_dims(embedding) <> %s
ORDER BY id
LIMIT %s
"""

COUNT_SQL = """
SELECT count(*)
FROM chunks
WHERE embedding IS NULL OR vector_dims(embedding) <> %s
"""

UPDATE_SQL = """
UPDATE chunks
SET embedding = %s::vector, updated_at = now()
WHERE id = %s
"""

Logger = Callable[[str], Any]


class EmbeddingIncompleteError(RuntimeError):
    """Similarity search was asked for while chunks still have no vector.

    A partially embedded collection answers from a fraction of the recipes
    without failing, so retrieval refuses instead. The message carries the count
    and the fix, never the DSN.
    """

    def __init__(self, pending: int) -> None:
        self.pending = pending
        super().__init__(
            f"Masih ada {pending} chunk tanpa embedding. Jalankan "
            "python -m rag.embed sampai selesai sebelum bertanya."
        )


def load_model(name: str = MODEL_NAME) -> Any:
    """Load the embedding model with the token window the chunks were cut for."""
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(name)
    model.max_seq_length = MAX_SEQ_LENGTH
    return model


def embed_texts(model: Any, texts: Iterable[str], *, batch_size: int = BATCH_SIZE) -> list[list[float]]:
    """Normalised 384-dim vectors for `texts`, in input order."""
    vectors = model.encode(
        list(texts),
        batch_size=batch_size,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=False,
    )
    result = [[float(value) for value in row] for row in vectors]
    for vector in result:
        if len(vector) != EMBEDDING_DIM:
            raise ValueError(
                f"model menghasilkan vektor {len(vector)} dimensi, skema butuh {EMBEDDING_DIM}"
            )
    return result


def vector_literal(values: Iterable[float]) -> str:
    """pgvector text literal. Values are floats, never user text."""
    return "[" + ",".join(f"{float(value):.9g}" for value in values) + "]"


def count_pending(conn: Any) -> int:
    with conn.cursor() as cursor:
        cursor.execute(COUNT_SQL, (EMBEDDING_DIM,))
        row = cursor.fetchone()
    return int(row[0])


def ensure_embedded(conn: Any) -> None:
    """Raise `EmbeddingIncompleteError` unless every chunk carries a 384-dim vector.

    Retrieval calls this before touching the vector index: a half-built index
    silently ranks from a subset, which reads like a wrong answer rather than a
    setup problem.
    """
    pending = count_pending(conn)
    if pending > 0:
        raise EmbeddingIncompleteError(pending)


def embed_pending(
    conn: Any,
    model: Any,
    *,
    batch_size: int = BATCH_SIZE,
    limit: int | None = None,
    log: Logger = print,
) -> int:
    """Write embeddings batch by batch until no pending row remains.

    Returns the number of rows written. Each batch commits, so an interruption
    keeps finished work and the next run continues from the pending predicate.
    """
    written = 0
    pending = count_pending(conn)
    log(f"embed: {pending} chunk menunggu embedding")
    while pending and (limit is None or written < limit):
        want = batch_size if limit is None else min(batch_size, limit - written)
        with conn.cursor() as cursor:
            cursor.execute(PENDING_SQL, (EMBEDDING_DIM, want))
            rows = cursor.fetchall()
        if not rows:
            break

        vectors = embed_texts(model, [row[1] for row in rows], batch_size=batch_size)
        with conn.cursor() as cursor:
            cursor.executemany(
                UPDATE_SQL,
                [(vector_literal(vector), row[0]) for row, vector in zip(rows, vectors)],
            )
        conn.commit()

        written += len(rows)
        pending -= len(rows)
        log(f"embed: {written} chunk ditulis, {pending} tersisa")
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Embed pending recipe chunks into pgvector.")
    parser.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    parser.add_argument("--limit", type=int, default=None, help="stop after this many rows")
    parser.add_argument("--model", default=MODEL_NAME)
    args = parser.parse_args(argv)

    if not (os.environ.get("PG_DSN") or "").strip():
        print("PG_DSN belum diset; arahkan ke container pgvector lalu jalankan ulang.")
        return 2

    conn = db.connect()
    try:
        model = load_model(args.model)
        written = embed_pending(
            conn, model, batch_size=args.batch_size, limit=args.limit
        )
    finally:
        conn.close()
    print(f"embed: selesai, {written} chunk ditulis")
    return 0


if __name__ == "__main__":  # pragma: no cover - operator entry point
    raise SystemExit(main())
