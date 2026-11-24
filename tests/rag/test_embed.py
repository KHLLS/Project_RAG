"""Contract tests for rag.embed: batching, idempotency, vector literal.

A fake model and a fake connection stand in for sentence-transformers and
psycopg, so this runs with no download and no DSN.
"""

import pytest

from rag.embed import (
    EMBEDDING_DIM,
    embed_pending,
    embed_texts,
    vector_literal,
)


class FakeModel:
    def __init__(self):
        self.calls = []

    def encode(self, texts, **kwargs):
        self.calls.append({"texts": list(texts), "kwargs": kwargs})
        return [[0.0] * (EMBEDDING_DIM - 1) + [1.0] for _ in texts]


class WrongModel:
    def encode(self, texts, **kwargs):
        return [[0.0, 1.0] for _ in texts]


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn
        self._one = None
        self._rows = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        if "count(*)" in sql:
            self._one = (len(self.conn.pending),)
        elif "SELECT id, content" in sql:
            self._rows = list(self.conn.pending.items())[: params[1]]
        else:
            self.conn.executed.append(sql)

    def fetchone(self):
        return self._one

    def fetchall(self):
        return self._rows

    def executemany(self, sql, params):
        for literal, row_id in params:
            assert literal.startswith("[") and literal.endswith("]")
            self.conn.written.append(row_id)
            self.conn.pending.pop(row_id, None)


class FakeConn:
    def __init__(self, pending):
        self.pending = dict(pending)
        self.written = []
        self.commits = 0
        self.executed = []

    def cursor(self):
        return FakeCursor(self)

    def commit(self):
        self.commits += 1


def test_embed_texts_is_l2_normalised_and_384_wide():
    model = FakeModel()

    vectors = embed_texts(model, ["ayam", "tempe"])

    assert len(vectors) == 2
    assert all(len(vector) == EMBEDDING_DIM for vector in vectors)
    assert model.calls[0]["kwargs"]["normalize_embeddings"] is True


def test_wrong_dimension_fails_loudly():
    with pytest.raises(ValueError, match="384"):
        embed_texts(WrongModel(), ["ayam"])


def test_vector_literal_is_pgvector_text():
    assert vector_literal([0.5, -1, 0.0]) == "[0.5,-1,0]"


def test_embed_pending_writes_only_pending_rows_and_commits():
    conn = FakeConn({1: "Ayam Woku", 2: "Tempe Bacem"})
    log = []

    written = embed_pending(conn, FakeModel(), batch_size=10, log=log.append)

    assert written == 2
    assert conn.written == [1, 2]
    assert conn.pending == {}
    assert conn.commits == 1
    assert any("2 chunk menunggu" in line for line in log)


def test_embed_pending_is_idempotent_on_second_run():
    conn = FakeConn({1: "Ayam Woku"})
    model = FakeModel()

    first = embed_pending(conn, model, batch_size=10, log=lambda line: None)
    second = embed_pending(conn, model, batch_size=10, log=lambda line: None)

    assert first == 1
    assert second == 0
    assert len(model.calls) == 1


def test_embed_pending_respects_limit():
    conn = FakeConn({1: "a", 2: "b", 3: "c"})

    written = embed_pending(conn, FakeModel(), batch_size=2, limit=1, log=lambda line: None)

    assert written == 1
    assert conn.written == [1]
    assert set(conn.pending) == {2, 3}
