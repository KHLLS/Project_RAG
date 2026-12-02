"""Export local pgvector `chunks` + `embedding_qwen` into `data/recipes.db`."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rag import db, sqlite_store


def main() -> int:
    out = sqlite_store.db_path()
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        out.unlink()

    sconn = sqlite_store.connect(out)
    sconn.execute("PRAGMA journal_mode=WAL;")
    sconn.execute("PRAGMA synchronous=OFF;")
    sconn.execute(
        """
        CREATE TABLE chunks (
            id INTEGER PRIMARY KEY,
            recipe_id TEXT NOT NULL,
            category TEXT NOT NULL,
            title TEXT NOT NULL,
            chunk_type TEXT NOT NULL,
            content TEXT NOT NULL,
            source_url TEXT NOT NULL,
            loves INTEGER NOT NULL
        );
        """
    )
    sconn.execute("CREATE INDEX idx_chunks_recipe_id ON chunks(recipe_id);")
    sconn.execute("CREATE INDEX idx_chunks_category ON chunks(category);")
    sconn.execute(
        "CREATE VIRTUAL TABLE chunks_vec USING vec0("
        "chunk_id INTEGER PRIMARY KEY, "
        "embedding float[1024] distance_metric=cosine);"
    )
    sconn.execute(
        "CREATE VIRTUAL TABLE chunks_fts USING fts5("
        "title, content, content='chunks', content_rowid='id');"
    )

    total = 0
    with db.connect() as pconn:
        with pconn.cursor(name="export_chunks") as cur:
            cur.itersize = 1000
            cur.execute(
                """
                SELECT recipe_id, category, title, chunk_type, content,
                       source_url, loves, embedding_qwen::text
                FROM chunks
                WHERE embedding_qwen IS NOT NULL
                ORDER BY id
                """
            )
            batch_chunks = []
            batch_vecs = []
            for row in cur:
                total += 1
                rid, cat, title, ctype, content, url, loves, vec_txt = row
                vec = json.loads(vec_txt)
                batch_chunks.append((total, rid, cat, title, ctype, content, url, int(loves)))
                batch_vecs.append((total, sqlite_store.pack_vector(vec)))
                if len(batch_chunks) >= 1000:
                    sconn.executemany(
                        "INSERT INTO chunks VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        batch_chunks,
                    )
                    sconn.executemany(
                        "INSERT INTO chunks_vec(chunk_id, embedding) VALUES (?, ?)",
                        batch_vecs,
                    )
                    sconn.commit()
                    batch_chunks.clear()
                    batch_vecs.clear()
                    print(f"exported {total} chunks...", flush=True)
            if batch_chunks:
                sconn.executemany(
                    "INSERT INTO chunks VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    batch_chunks,
                )
                sconn.executemany(
                    "INSERT INTO chunks_vec(chunk_id, embedding) VALUES (?, ?)",
                    batch_vecs,
                )
                sconn.commit()

    print("building fts5 index...", flush=True)
    sconn.execute("INSERT INTO chunks_fts(chunks_fts) VALUES('rebuild');")
    sconn.execute("PRAGMA journal_mode=DELETE;")
    sconn.commit()
    sconn.close()
    size_mb = out.stat().st_size / (1024 * 1024)
    print(f"done: {total} chunks -> {out} ({size_mb:.1f} MB)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
