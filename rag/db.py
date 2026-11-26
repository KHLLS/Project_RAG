"""PostgreSQL connection seam with optional thread-safe connection reuse.

`psycopg` is imported lazily so tests and the import graph stay offline; the
actionable message is raised where the connection is actually attempted.
`borrow_connection()` reuses one persistent connection across retrieval turns
so TCP/TLS setup (~200 ms) is skipped and `psycopg 3` prepared statements stay
warm.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Any, Iterator

from .config import ConfigError, pg_dsn

_shared_lock = threading.Lock()
_shared_conn: Any = None
_shared_key: tuple[str | None, Any] | None = None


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


def _close_shared_unlocked() -> None:
    global _shared_conn, _shared_key
    conn = _shared_conn
    _shared_conn = None
    _shared_key = None
    if conn is not None:
        close_fn = getattr(conn, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception:
                pass


def close_shared_connection() -> None:
    """Close the shared persistent DB connection if open."""
    with _shared_lock:
        _close_shared_unlocked()


@contextmanager
def borrow_connection(dsn: str | None = None) -> Iterator[Any]:
    """Yield a reusable DB connection, reopening if closed or broken."""
    global _shared_conn, _shared_key
    with _shared_lock:
        key = (dsn, connect)
        if (
            _shared_conn is None
            or _shared_key != key
            or getattr(_shared_conn, "closed", False)
        ):
            _close_shared_unlocked()
            _shared_conn = connect() if dsn is None else connect(dsn)
            _shared_key = key
        conn = _shared_conn
        cacheable = isinstance(getattr(conn, "closed", None), bool)
        if not cacheable:
            _shared_conn = None
            _shared_key = None
        try:
            yield conn
        except Exception as exc:
            if cacheable:
                info = getattr(conn, "info", None)
                tx_status = getattr(info, "transaction_status", None)
                is_db_exc = type(exc).__module__.startswith("psycopg")
                if is_db_exc or getattr(conn, "closed", False) or tx_status == 3:
                    _close_shared_unlocked()
            raise
        finally:
            if not cacheable:
                close_fn = getattr(conn, "close", None)
                if callable(close_fn):
                    close_fn()
