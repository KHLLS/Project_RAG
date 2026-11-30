"""Backfill `chunks.embedding_qwen` with Qwen3 vectors from the Kenari API.

Operational wrapper over `rag.config.embedding_config` and `rag.embed`: adds
`--dry-run` for the shadow-column migration (spec `embedding-qwen3-kenari`,
ADR 0005) while reusing the runtime's pending/write loop, SQL predicates, and
vector guards instead of keeping a second copy of the batch loop.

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

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from rag.config import ConfigError, KenariEmbeddingConfig, embedding_config, load_env, pg_dsn  # noqa: E402
from rag.db import DatabaseError, connect  # noqa: E402
from rag.embed import (  # noqa: E402
    BATCH_SIZE,
    EMBEDDING_DIM,
    MODEL_NAME as DEFAULT_MODEL,
    PENDING_SQL,
    UPDATE_SQL,
    check_batch_size,
    embed_texts,
    write_pending,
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
    # The batch guard stays a caller error (ValueError), as it always was;
    # everything the loop raises becomes BackfillError, which `main()` catches.
    check_batch_size(batch_size)
    try:
        return write_pending(
            conn,
            lambda texts: embed_batch(
                texts,
                base_url=base_url,
                api_key=api_key,
                model=model,
                post=post,
            ),
            batch_size=batch_size,
            limit=limit,
            dry_run=dry_run,
            log=log,
            label="backfill",
        )
    except ValueError as exc:
        raise BackfillError(str(exc)) from exc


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
