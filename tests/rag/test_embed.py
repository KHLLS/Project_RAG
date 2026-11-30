"""Contract tests for rag.embed: Kenari payload, index order, guards, writes.

The HTTP seam is replaced with a fake `post_json`, and psycopg with a fake
connection, so this runs with no network and no DSN. The tests prove what the
runtime sends (`model`, array `input`, bearer key, 60 s timeout), that vectors
are restored to input order through `index`, and that wrong or incomplete
responses fail instead of writing a partial row.
"""

import pytest

from rag import embed as embed_module
from rag.config import KenariEmbeddingConfig
from rag.embed import (
    BATCH_SIZE,
    EMBEDDING_DIM,
    EMBEDDING_TIMEOUT,
    MODEL_NAME,
    PENDING_SQL,
    COUNT_SQL,
    UPDATE_SQL,
    EmbeddingIncompleteError,
    embed_pending,
    embed_texts,
    ensure_embedded,
    vector_literal,
)

MODEL = KenariEmbeddingConfig(
    base_url="https://kenari.test/v1",
    api_key="kenari-secret",
    model=MODEL_NAME,
)


def vector(slot: int = 0) -> list[float]:
    vec = [0.0] * EMBEDDING_DIM
    vec[slot] = 1.0
    return vec


def fake_post(monkeypatch, data, *, calls=None):
    def post(url, payload, *, api_key, timeout):
        if calls is not None:
            calls.append(
                {"url": url, "payload": payload, "api_key": api_key, "timeout": timeout}
            )
        return data

    monkeypatch.setattr(embed_module.transport, "post_json", post)


def test_model_constants_match_the_qwen_contract():
    assert MODEL_NAME == "qwen3-embedding-0.6b"
    assert EMBEDDING_DIM == 1024
    assert BATCH_SIZE == 64
    assert EMBEDDING_TIMEOUT == 60


def test_embed_texts_posts_model_and_input_array_and_restores_index_order(monkeypatch):
    calls = []
    fake_post(
        monkeypatch,
        {
            "data": [
                {"index": 1, "embedding": vector(1)},
                {"index": 0, "embedding": vector(0)},
            ]
        },
        calls=calls,
    )

    vectors = embed_texts(MODEL, ["resep rendang", "resep sate"])

    # The API reordered the two items; `index` puts them back in input order.
    assert vectors == [vector(0), vector(1)]
    assert all(len(item) == EMBEDDING_DIM for item in vectors)
    assert calls == [
        {
            "url": "https://kenari.test/v1/embeddings",
            "payload": {
                "model": MODEL_NAME,
                "input": ["resep rendang", "resep sate"],
            },
            "api_key": "kenari-secret",
            "timeout": 60,
        }
    ]


def test_embed_texts_makes_exactly_one_request(monkeypatch):
    calls = []
    fake_post(monkeypatch, {"data": [{"index": 0, "embedding": vector(0)}]}, calls=calls)

    embed_texts(MODEL, ["ayam"])

    assert len(calls) == 1, "jalur query tidak boleh retry"


def test_embed_texts_refuses_a_vector_that_is_not_1024(monkeypatch):
    fake_post(
        monkeypatch,
        {"data": [{"index": 0, "embedding": [0.0] * 384}]},
    )

    with pytest.raises(ValueError, match="1024"):
        embed_texts(MODEL, ["ayam"])


def test_embed_texts_refuses_a_duplicate_index(monkeypatch):
    fake_post(
        monkeypatch,
        {
            "data": [
                {"index": 0, "embedding": vector(0)},
                {"index": 0, "embedding": vector(1)},
            ]
        },
    )

    with pytest.raises(ValueError, match="dua kali"):
        embed_texts(MODEL, ["ayam", "tempe"])


def test_embed_texts_refuses_a_missing_index(monkeypatch):
    fake_post(monkeypatch, {"data": [{"index": 0, "embedding": vector(0)}]})

    with pytest.raises(ValueError, match="tidak lengkap"):
        embed_texts(MODEL, ["ayam", "tempe"])


def test_embed_texts_refuses_an_index_outside_the_input(monkeypatch):
    fake_post(monkeypatch, {"data": [{"index": 2, "embedding": vector(0)}]})

    with pytest.raises(ValueError, match="di luar rentang"):
        embed_texts(MODEL, ["ayam"])


@pytest.mark.parametrize(
    "bad_vector, match",
    [
        ([float("nan")] + [0.0] * (EMBEDDING_DIM - 1), "tidak berhingga"),
        ([float("inf")] + [0.0] * (EMBEDDING_DIM - 1), "tidak berhingga"),
        ([True] + [0.0] * (EMBEDDING_DIM - 1), "non-numerik"),
        ([0.0] * EMBEDDING_DIM, "ternormalisasi L2"),
        ([0.5] * EMBEDDING_DIM, "ternormalisasi L2"),
    ],
)
def test_embed_texts_refuses_non_finite_or_unnormalized_vectors(monkeypatch, bad_vector, match):
    fake_post(monkeypatch, {"data": [{"index": 0, "embedding": bad_vector}]})

    with pytest.raises(ValueError, match=match):
        embed_texts(MODEL, ["ayam"])


def test_embed_texts_refuses_boolean_index(monkeypatch):
    fake_post(
        monkeypatch,
        {
            "data": [
                {"index": 0, "embedding": vector(0)},
                {"index": True, "embedding": vector(1)},
            ]
        },
    )

    with pytest.raises(ValueError, match="di luar rentang"):
        embed_texts(MODEL, ["ayam", "tempe"])


def test_embed_texts_refuses_more_than_64_texts(monkeypatch):
    fake_post(monkeypatch, {"data": []})

    with pytest.raises(ValueError, match="64"):
        embed_texts(MODEL, [f"resep {n}" for n in range(BATCH_SIZE + 1)])


def test_embed_texts_returns_empty_for_an_empty_batch(monkeypatch):
    def explode(*args, **kwargs):
        raise AssertionError("batch kosong tidak boleh memanggil API")

    monkeypatch.setattr(embed_module.transport, "post_json", explode)

    assert embed_texts(MODEL, []) == []


def test_vector_literal_is_pgvector_text():
    assert vector_literal([0.5, -1, 0.0]) == "[0.5,-1,0]"


def test_sql_targets_embedding_qwen_with_a_plain_null_gate():
    for sql in (PENDING_SQL, COUNT_SQL):
        assert "embedding_qwen IS NULL" in sql
        assert "vector_dims" not in sql
        assert "%s" not in sql.split("LIMIT")[0]
    assert "%s" in PENDING_SQL  # LIMIT stays bound
    assert "SET embedding_qwen = %s::vector" in UPDATE_SQL
    assert "SET embedding = " not in UPDATE_SQL


def test_count_pending_sends_no_parameters():
    seen = []

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, params=None):
            seen.append((sql, params))

        def fetchone(self):
            return (0,)

    class Conn:
        def cursor(self):
            return Cursor()

    assert embed_module.count_pending(Conn()) == 0
    assert seen == [(COUNT_SQL, None)]


def test_ensure_embedded_fails_closed_and_names_the_fix(monkeypatch):
    monkeypatch.setattr(embed_module, "count_pending", lambda conn: 7)

    with pytest.raises(EmbeddingIncompleteError) as excinfo:
        ensure_embedded(object())

    message = str(excinfo.value)
    assert "7" in message
    assert "python -m rag.embed" in message
    assert "postgresql://" not in message


def test_ensure_embedded_caches_verified_open_connection(monkeypatch):
    calls = []

    def fake_count(conn):
        calls.append(conn)
        return 0

    monkeypatch.setattr(embed_module, "count_pending", fake_count)

    class OpenConn:
        closed = False

    conn = OpenConn()
    try:
        ensure_embedded(conn)
        ensure_embedded(conn)
        assert len(calls) == 1
    finally:
        with embed_module._verified_lock:
            embed_module._verified_conns.discard((id(conn), fake_count))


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
            self._rows = list(self.conn.pending.items())[: params[0]]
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


def test_embed_pending_writes_only_pending_rows_and_commits(monkeypatch):
    calls = []

    def fake_embed_texts(model, texts, **kwargs):
        calls.append(list(texts))
        return [vector(0) for _ in texts]

    monkeypatch.setattr(embed_module, "embed_texts", fake_embed_texts)
    conn = FakeConn({1: "Ayam Woku", 2: "Tempe Bacem"})
    log = []

    written = embed_pending(conn, MODEL, batch_size=10, log=log.append)

    assert written == 2
    assert calls == [["Ayam Woku", "Tempe Bacem"]]
    assert conn.written == [1, 2]
    assert conn.pending == {}
    assert conn.commits == 1
    assert any("2 chunk menunggu" in line for line in log)


def test_embed_pending_is_idempotent_on_second_run(monkeypatch):
    calls = []

    def fake_embed_texts(model, texts, **kwargs):
        calls.append(list(texts))
        return [vector(0) for _ in texts]

    monkeypatch.setattr(embed_module, "embed_texts", fake_embed_texts)
    conn = FakeConn({1: "Ayam Woku"})

    first = embed_pending(conn, MODEL, batch_size=10, log=lambda line: None)
    second = embed_pending(conn, MODEL, batch_size=10, log=lambda line: None)

    assert first == 1
    assert second == 0
    assert len(calls) == 1


def test_embed_pending_respects_limit(monkeypatch):
    monkeypatch.setattr(
        embed_module,
        "embed_texts",
        lambda model, texts, **kwargs: [vector(0) for _ in texts],
    )
    conn = FakeConn({1: "a", 2: "b", 3: "c"})

    written = embed_pending(conn, MODEL, batch_size=2, limit=1, log=lambda line: None)

    assert written == 1
    assert conn.written == [1]
    assert set(conn.pending) == {2, 3}


def test_embed_pending_dry_run_counts_and_writes_nothing(monkeypatch):
    def explode(model, texts, **kwargs):
        raise AssertionError("dry-run tidak boleh memanggil API")

    monkeypatch.setattr(embed_module, "embed_texts", explode)
    conn = FakeConn({1: "Ayam Woku"})
    log = []

    written = embed_pending(conn, MODEL, dry_run=True, log=log.append)

    assert written == 0
    assert conn.written == []
    assert conn.commits == 0
    assert conn.pending == {1: "Ayam Woku"}
    assert any("1 chunk menunggu" in line for line in log)


def test_embed_pending_defaults_to_the_runtime_transport(monkeypatch):
    calls = []
    fake_post(monkeypatch, {"data": [{"index": 0, "embedding": vector(0)}]}, calls=calls)
    conn = FakeConn({1: "Ayam Woku"})

    written = embed_pending(conn, MODEL, log=lambda line: None)

    assert written == 1
    assert [call["url"] for call in calls] == ["https://kenari.test/v1/embeddings"]
    assert conn.written == [1]
