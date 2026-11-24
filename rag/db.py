"""PostgreSQL connection seam.

`psycopg` is imported lazily so tests and the import graph stay offline; the
actionable message is raised where the connection is actually attempted.
"""

from __future__ import annotations

from typing import Any

from .config import ConfigError, pg_dsn


class DatabaseError(RuntimeError):
    """The recipe database is unreachable or the driver is missing."""


def connect(dsn: str | None = None) -> Any:
    try:
        import psycopg
    except ModuleNotFoundError as exc:  # pragma: no cover - environment guard
        raise DatabaseError(
            "Driver database (psycopg) belum terpasang di environment ini. "
            "Pasang `psycopg[binary]` dari requirements.txt."
        ) from exc

    try:
        target = dsn or pg_dsn()
    except ConfigError as exc:
        raise DatabaseError(str(exc)) from exc

    try:
        return psycopg.connect(target)
    except Exception as exc:
        raise DatabaseError(
            "Tidak bisa terhubung ke database resep. Pastikan container pgvector "
            "berjalan dan PG_DSN benar, lalu coba lagi."
        ) from exc
