"""Backfill `chunks.embedding_qwen` with Qwen3 vectors from the Kenari API.

Operational wrapper over `rag.config.embedding_config` and `rag.embed`: adds
`--dry-run` for the shadow-column migration (spec `embedding-qwen3-kenari`,
ADR 0005) while reusing the runtime's SQL predicates, vector guards, and
`vector_literal`.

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

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from rag.config import ConfigError, KenariEmbeddingConfig, embedding_config, load_env, pg_dsn  # noqa: E402
from rag.db import DatabaseError, connect  # noqa: E402
from rag.embed import (  # noqa: E402
    BATCH_SIZE,
    COUNT_SQL,
    EMBEDDING_DIM,
    MODEL_NAME as DEFAULT_MODEL,
    PENDING_SQL,
    UPDATE_SQL,
    count_pending,
    embed_texts,
    vector_literal,
)
from rag.transport import KenariError, post_json  # noqa: E402

Logger = Callable[[str], Any]
PostJson = Callable[..., dict[str, Any]]


class BackfillError(RuntimeError):
    """The backfill cannot proceed and the message says what to fix."""


def kenari_settings(values: dict[str, str]) -> tuple[str, str, str]:
    """Return (base_url, api_key, model) via `rag.config.embedding_config`."""
    try:
        cfg = embedding_config(env=values)
    except ConfigError as exc:
        raise BackfillError(str(exc)) from exc
    return cfg.base_url, cfg.api_key, cfg.model


def embed_batch(
    texts: list[str],
    *,
    base_url: str,
    api_key: str,
    model: str = DEFAULT_MODEL,
    post: PostJson | None = None,
) -> list[list[float]]:
    """Delegate `/embeddings` call and vector validation to `rag.embed`."""
    cfg = KenariEmbeddingConfig(
        base_url=base_url.rstrip("/"),
        api_key=api_key,
        model=model,
    )
    try:
        return embed_texts(cfg, texts, post=post or post_json)
    except ValueError as exc:
        raise BackfillError(str(exc)) from exc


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
    """Write pending `embedding_qwen` values; return rows written."""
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
            cursor.execute(PENDING_SQL, (want,))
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
            (vector_literal(vector), row_id)
            for (row_id, _content), vector in zip(rows, vectors)
        ]
        with conn.cursor() as cursor:
            cursor.executemany(UPDATE_SQL, params)
        conn.commit()

        written += len(rows)
        remaining = max(0, pending - written)
        log(f"backfill: {written} chunk ditulis, {remaining} tersisa")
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
