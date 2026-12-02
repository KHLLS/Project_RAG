"""Tests for the embedded SQLite + sqlite-vec + FTS5 retrieval store."""

from __future__ import annotations

from pathlib import Path

from rag import sqlite_store


def _build_test_db(path: Path) -> None:
    conn = sqlite_store.connect(path)
    try:
        conn.executescript(
            """
            CREATE TABLE chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                recipe_id TEXT NOT NULL,
                category TEXT NOT NULL,
                title TEXT NOT NULL,
                chunk_type TEXT NOT NULL,
                content TEXT NOT NULL,
                source_url TEXT NOT NULL,
                loves INTEGER NOT NULL DEFAULT 0
            );
            CREATE VIRTUAL TABLE chunks_vec USING vec0(
                chunk_id INTEGER PRIMARY KEY,
                embedding float[4] distance_metric=cosine
            );
            CREATE VIRTUAL TABLE chunks_fts USING fts5(
                title,
                content,
                content='chunks',
                content_rowid='id'
            );
            """
        )
        rows = [
            ("r1", "sapi", "Rendang Padang", "bahan", "daging sapi santan serai", "https://ex.test/1", 25, [1.0, 0.0, 0.0, 0.0]),
            ("r1", "sapi", "Rendang Padang", "langkah", "masak hingga mengering", "https://ex.test/1", 25, [0.9, 0.1, 0.0, 0.0]),
            ("r2", "ayam", "Soto Ayam Lamongan", "bahan", "ayam kampung kunyit koya", "https://ex.test/2", 12, [0.0, 1.0, 0.0, 0.0]),
            ("r3", "ayam", "Ayam Goreng Biasa", "bahan", "ayam bawang", "https://ex.test/3", 2, [0.0, 0.8, 0.2, 0.0]),
        ]
        for rid, cat, title, ctype, content, url, loves, vec in rows:
            cur = conn.execute(
                "INSERT INTO chunks (recipe_id, category, title, chunk_type, content, source_url, loves) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (rid, cat, title, ctype, content, url, loves),
            )
            cid = cur.lastrowid
            conn.execute(
                "INSERT INTO chunks_vec (chunk_id, embedding) VALUES (?, ?)",
                (cid, sqlite_store.pack_vector(vec)),
            )
        conn.execute("INSERT INTO chunks_fts(chunks_fts) VALUES('rebuild')")
        conn.commit()
    finally:
        conn.close()


def test_vector_fts_fetch_and_browse(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "recipes.db"
    _build_test_db(db_file)
    monkeypatch.setenv("SQLITE_DB_PATH", str(db_file))
    monkeypatch.delenv("RAG_STORE", raising=False)
    assert sqlite_store.is_active() is True

    conn = sqlite_store.connect()
    try:
        vec_hits = sqlite_store.search_vector(conn, [1.0, 0.0, 0.0, 0.0], limit=2)
        assert vec_hits[0][0] == "r1"
        assert vec_hits[0][7] < 1e-5

        fts_hits = sqlite_store.search_fts(conn, "lamongan kunyit", limit=2)
        assert len(fts_hits) == 1
        assert fts_hits[0][0] == "r2"

        recipe_rows = sqlite_store.fetch_recipe(conn, "r1")
        assert [r[3] for r in recipe_rows] == ["bahan", "langkah"]

        categories = sqlite_store.browse_categories(conn)
        assert categories == [("ayam", "Soto Ayam Lamongan"), ("sapi", "Rendang Padang")]
    finally:
        conn.close()


def test_is_active_respects_rag_store_override(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "recipes.db"
    db_file.write_bytes(b"")
    monkeypatch.setenv("SQLITE_DB_PATH", str(db_file))

    monkeypatch.setenv("RAG_STORE", "postgres")
    assert sqlite_store.is_active() is False

    monkeypatch.setenv("RAG_STORE", "sqlite")
    assert sqlite_store.is_active() is True
