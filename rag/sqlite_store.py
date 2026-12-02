"""Embedded SQLite + sqlite-vec + FTS5 retrieval store (zero external DB)."""

from __future__ import annotations

import os
import re
import sqlite3
import struct
from pathlib import Path
from typing import Any

import sqlite_vec

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "recipes.db"
_FTS_TOKEN = re.compile(r"[0-9A-Za-z_]+")


def db_path() -> Path:
    raw = os.getenv("SQLITE_DB_PATH", "").strip()
    return Path(raw) if raw else DEFAULT_DB_PATH


def is_active() -> bool:
    mode = os.getenv("RAG_STORE", "").strip().lower()
    if mode == "postgres":
        return False
    if mode == "sqlite":
        return True
    return db_path().is_file()


def connect(path: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path or db_path()), check_same_thread=False)
    conn.enable_load_extension(True)
    sqlite_vec.load(conn)
    conn.enable_load_extension(False)
    return conn


def pack_vector(vec: list[float] | tuple[float, ...]) -> bytes:
    return struct.pack(f"{len(vec)}f", *vec)


def search_vector(
    conn: sqlite3.Connection,
    query_vector: list[float],
    limit: int,
) -> list[tuple[str, str, str, str, str, str, int, float]]:
    blob = pack_vector(query_vector)
    rows = conn.execute(
        """
        SELECT c.recipe_id, c.category, c.title, c.chunk_type, c.content,
               c.source_url, c.loves, v.distance
        FROM chunks_vec v
        JOIN chunks c ON c.id = v.chunk_id
        WHERE v.embedding MATCH ? AND k = ?
        ORDER BY v.distance
        """,
        (blob, limit),
    ).fetchall()
    return [
        (r[0], r[1], r[2], r[3], r[4], r[5], int(r[6]), float(r[7]))
        for r in rows
    ]


def _fts_query(query: str) -> str:
    tokens = _FTS_TOKEN.findall((query or "").lower())
    return " OR ".join(dict.fromkeys(tokens)) if tokens else ""


def search_fts(
    conn: sqlite3.Connection,
    query: str,
    limit: int,
) -> list[tuple[str, str, str, str, str, str, int, float]]:
    q = _fts_query(query)
    if not q:
        return []
    rows = conn.execute(
        """
        SELECT c.recipe_id, c.category, c.title, c.chunk_type, c.content,
               c.source_url, c.loves, bm25(chunks_fts, 2.0, 1.0) AS score
        FROM chunks_fts
        JOIN chunks c ON c.id = chunks_fts.rowid
        WHERE chunks_fts MATCH ?
        ORDER BY score
        LIMIT ?
        """,
        (q, limit),
    ).fetchall()
    return [
        (r[0], r[1], r[2], r[3], r[4], r[5], int(r[6]), abs(float(r[7])))
        for r in rows
    ]


def fetch_recipe(
    conn: sqlite3.Connection, recipe_id: str
) -> list[tuple[str, str, str, str, str, str, int, float]]:
    rows = conn.execute(
        """
        SELECT recipe_id, category, title, chunk_type, content, source_url, loves
        FROM chunks
        WHERE recipe_id = ?
        ORDER BY id
        """,
        (recipe_id,),
    ).fetchall()
    return [(r[0], r[1], r[2], r[3], r[4], r[5], int(r[6]), 0.0) for r in rows]


def browse_categories(conn: sqlite3.Connection | None = None) -> list[tuple[str, str]]:
    own = conn is None
    conn = conn or connect()
    try:
        rows = conn.execute(
            """
            SELECT category, title
            FROM chunks
            WHERE loves >= 5
            GROUP BY category
            HAVING loves = MAX(loves)
            ORDER BY category
            """
        ).fetchall()
        return [(str(r[0]), str(r[1])) for r in rows]
    finally:
        if own:
            conn.close()
