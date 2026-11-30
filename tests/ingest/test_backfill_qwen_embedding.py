"""Tests for `scripts/backfill_qwen_embedding.py`: payload, order, guards, writes.

The seams under test are `embed_batch` (texts -> vectors, given a `post` double)
and `backfill` (pending rows -> `embedding_qwen`, given a connection double).
Both are injected, so no test opens a socket, reads `.env`, or touches a real
database. The fake connection recomputes "pending" from the stored dimension,
which is what makes a rerun a continuation rather than a rewrite.

Why the order test matters: pgvector writes are positional, so a response sorted
by anything other than `index` would silently pair a recipe with another
recipe's vector. The API is allowed to return items out of order; only `index`
is trusted.
"""

import pytest

from db.ingest import backfill_qwen_embedding as backfill


KENARI_URL = "https://kenari.test/v1"
TEXTS = ["resep rendang daging sapi", "resep soto ayam bening"]


def _unit(slot: int = 0) -> list[float]:
    vec = [0.0] * backfill.EMBEDDING_DIM
    vec[slot % backfill.EMBEDDING_DIM] = 1.0
    return vec


def _post_returning(data):
    """A `post_json` double that answers with `data` and records the call."""

    def post(url, payload, *, api_key, timeout=None):
        post.calls.append((url, payload, api_key))
        return {"data": data}

    post.calls = []
    return post


def _ok_post(url, payload, *, api_key, timeout=None):
    return {
        "data": [
            {"index": index, "embedding": _unit(index)}
            for index in range(len(payload["input"]))
        ]
    }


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
        self.conn.statements.append(sql)
        if "count(*)" in sql:
            self._one = (len(self.conn.pending()),)
        elif "select id, content" in sql.lower():
            self._rows = self.conn.pending()[: params[0]]
        else:  # pragma: no cover - anything else means the script grew a query
            raise AssertionError(f"unexpected SQL: {sql}")

    def fetchone(self):
        return self._one

    def fetchall(self):
        return list(self._rows)

    def executemany(self, sql, params_list):
        self.conn.statements.append(sql)
        for literal, row_id in params_list:
            dims = literal.strip("[]").count(",") + 1
            content, _dims = self.conn.rows[row_id]
            self.conn.rows[row_id] = (content, dims)
            self.conn.updates += 1


class FakeConn:
    """Rows keyed by id, value `(content, dims)`. `dims=None` means pending."""

    def __init__(self, rows):
        self.rows = dict(rows)
        self.statements = []
        self.commits = 0
        self.updates = 0

    def pending(self):
        return [
            (row_id, content)
            for row_id, (content, dims) in sorted(self.rows.items())
            if dims != backfill.EMBEDDING_DIM
        ]

    def cursor(self):
        return FakeCursor(self)

    def commit(self):
        self.commits += 1

    def close(self):
        pass


def _conn(count):
    return FakeConn({row_id: (f"teks {row_id}", None) for row_id in range(1, count + 1)})


# --- request shape -----------------------------------------------------------


def test_one_request_carries_the_model_and_an_input_array():
    post = _post_returning(
        [
            {"index": 0, "embedding": _unit(0)},
            {"index": 1, "embedding": _unit(1)},
        ]
    )

    vectors = backfill.embed_batch(
        TEXTS, base_url=KENARI_URL, api_key="k-test", post=post
    )

    assert len(post.calls) == 1
    url, payload, api_key = post.calls[0]
    assert url == f"{KENARI_URL}/embeddings"
    assert payload == {"model": "qwen3-embedding-0.6b", "input": TEXTS}
    assert api_key == "k-test"
    assert [len(vector) for vector in vectors] == [backfill.EMBEDDING_DIM] * 2


def test_result_order_follows_the_index_field_not_the_response_order():
    post = _post_returning(
        [
            {"index": 1, "embedding": _unit(1)},
            {"index": 0, "embedding": _unit(0)},
        ]
    )

    vectors = backfill.embed_batch(
        TEXTS, base_url=KENARI_URL, api_key="k", post=post
    )

    assert vectors[0][0] == 1.0 and vectors[0][1] == 0.0
    assert vectors[1][1] == 1.0 and vectors[1][0] == 0.0


def test_a_single_request_is_capped_at_64_texts():
    with pytest.raises(backfill.BackfillError, match="64"):
        backfill.embed_batch(
            ["teks"] * 65, base_url=KENARI_URL, api_key="k", post=_ok_post
        )
    assert backfill.BATCH_SIZE == 64


# --- vector guards -----------------------------------------------------------


def test_a_vector_that_is_not_1024_dimensions_is_rejected():
    post = _post_returning([{"index": 0, "embedding": [0.1, 0.2, 0.3]}])

    with pytest.raises(backfill.BackfillError, match="1024"):
        backfill.embed_batch(["satu"], base_url=KENARI_URL, api_key="k", post=post)


def test_a_duplicate_index_is_rejected():
    post = _post_returning(
        [
            {"index": 0, "embedding": _unit(0)},
            {"index": 0, "embedding": _unit(1)},
        ]
    )

    with pytest.raises(backfill.BackfillError, match="index"):
        backfill.embed_batch(TEXTS, base_url=KENARI_URL, api_key="k", post=post)


def test_boolean_index_and_unnormalized_vector_are_rejected():
    with pytest.raises(backfill.BackfillError, match="index"):
        backfill.embed_batch(
            ["satu", "dua"],
            base_url=KENARI_URL,
            api_key="k",
            post=_post_returning(
                [
                    {"index": 0, "embedding": _unit(0)},
                    {"index": True, "embedding": _unit(1)},
                ]
            ),
        )

    with pytest.raises(backfill.BackfillError, match="ternormalisasi L2"):
        backfill.embed_batch(
            ["satu"],
            base_url=KENARI_URL,
            api_key="k",
            post=_post_returning([{"index": 0, "embedding": [0.0] * backfill.EMBEDDING_DIM}]),
        )


def test_rejection_message_never_echoes_the_key_or_the_vector():
    secret = "kenari-secret-value"
    post = _post_returning([{"index": 0, "embedding": [123.456] * 7}])

    with pytest.raises(backfill.BackfillError) as excinfo:
        backfill.embed_batch(["satu"], base_url=KENARI_URL, api_key=secret, post=post)

    message = str(excinfo.value)
    assert secret not in message
    assert "123.456" not in message


# --- settings ----------------------------------------------------------------


def test_default_model_is_qwen3_embedding_0_6b():
    base_url, api_key, model = backfill.kenari_settings(
        {"KENARI_BASE_URL": "https://kenari.test/v1/", "KENARI_API_KEY": "k"}
    )

    assert (base_url, api_key, model) == (
        "https://kenari.test/v1",
        "k",
        "qwen3-embedding-0.6b",
    )
    assert backfill.EMBEDDING_DIM == 1024


def test_settings_refuse_to_run_without_a_key():
    with pytest.raises(backfill.BackfillError, match="KENARI_API_KEY"):
        backfill.kenari_settings({"KENARI_BASE_URL": "https://kenari.test/v1"})


# --- backfill writes ---------------------------------------------------------


def test_backfill_writes_embedding_qwen_in_batches_and_commits_each_batch():
    conn = _conn(5)

    written = backfill.backfill(
        conn, base_url=KENARI_URL, api_key="k", batch_size=2, post=_ok_post,
        log=lambda line: None,
    )

    assert written == 5
    assert conn.updates == 5
    assert conn.commits == 3  # 2 + 2 + 1
    assert [dims for _content, dims in conn.rows.values()] == [1024] * 5
    assert all("embedding_qwen" in sql for sql in conn.statements)


def test_update_statement_targets_the_shadow_column():
    assert "embedding_qwen" in backfill.UPDATE_SQL
    assert "updated_at = now()" in backfill.UPDATE_SQL
    assert "%s::vector" in backfill.UPDATE_SQL
    assert "WHERE id = %s" in backfill.UPDATE_SQL
    assert "embedding_qwen IS NULL" in " ".join(backfill.PENDING_SQL.split())
    assert "vector_dims" not in backfill.PENDING_SQL


def test_limit_writes_that_many_rows_and_a_rerun_continues():
    conn = _conn(3)

    first = backfill.backfill(
        conn, base_url=KENARI_URL, api_key="k", limit=2, post=_ok_post,
        log=lambda line: None,
    )

    assert first == 2
    assert len(conn.pending()) == 1

    second = backfill.backfill(
        conn, base_url=KENARI_URL, api_key="k", post=_ok_post, log=lambda line: None
    )

    assert second == 1
    assert conn.pending() == []
    assert conn.updates == 3, "finished rows must not be embedded twice"


def test_dry_run_counts_and_writes_nothing():
    conn = _conn(4)
    calls = []

    written = backfill.backfill(
        conn,
        base_url=KENARI_URL,
        api_key="k",
        dry_run=True,
        post=lambda *args, **kwargs: calls.append(args) or {},
        log=lambda line: None,
    )

    assert written == 0
    assert calls == []
    assert conn.updates == 0
    assert conn.commits == 0
    assert len(conn.pending()) == 4


def test_a_batch_size_above_64_is_refused():
    conn = _conn(1)

    with pytest.raises(ValueError, match="64"):
        backfill.backfill(
            conn, base_url=KENARI_URL, api_key="k", batch_size=65, post=_ok_post
        )


def test_a_rejected_vector_leaves_the_rows_untouched():
    conn = _conn(1)
    post = _post_returning([{"index": 0, "embedding": [0.1]}])

    with pytest.raises(backfill.BackfillError):
        backfill.backfill(
            conn, base_url=KENARI_URL, api_key="k", post=post, log=lambda line: None
        )

    assert conn.updates == 0
    assert conn.commits == 0
    assert len(conn.pending()) == 1


# --- entry point -------------------------------------------------------------


def test_main_without_pg_dsn_fails_before_connecting(monkeypatch, capsys):
    connects = []
    monkeypatch.setattr(backfill, "connect", lambda dsn: connects.append(dsn))

    code = backfill.main(["--dry-run"], env={})

    assert code == 2
    assert connects == []
    assert "PG_DSN" in capsys.readouterr().out


def test_main_reads_env_from_its_argument_and_runs_the_backfill(monkeypatch):
    conn = _conn(2)
    connects = []

    monkeypatch.setattr(backfill, "connect", lambda dsn: connects.append(dsn) or conn)
    monkeypatch.setattr(backfill, "post_json", _ok_post)

    code = backfill.main(
        [],
        env={
            "PG_DSN": "postgresql://u:p@127.0.0.1:5433/nlp_recipes",
            "KENARI_BASE_URL": KENARI_URL,
            "KENARI_API_KEY": "k",
        },
    )

    assert code == 0
    assert connects == ["postgresql://u:p@127.0.0.1:5433/nlp_recipes"]
    assert conn.updates == 2
    assert conn.pending() == []
