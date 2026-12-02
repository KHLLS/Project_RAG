"""Contract tests for rag.retrieve: grouping, ranking, follow-up path.

No database and no embedding model: the module-level seams are stubbed, which is
exactly what the backend caller does not see. The one exception is the
full-scan-equivalence regression at the bottom, which opens Postgres and is
skipped unless `PG_DSN` is set: proving that the capped candidate plan returns
the same twelve chunks as the statement it replaced needs a server that can run
vectors and trigrams. The offline suite pins the shape of the SQL, the caps, and
the statement order instead of pretending a fake cursor can execute it.
"""

import os
import threading
import time

import pytest

from guardrails import systemone
from db.ingest.chunk import normalize_title
from rag import db
from rag.answer import ROUTE_ERROR, answer
from rag import retrieve as retrieve_module
from rag.embed import EmbeddingIncompleteError
from rag.retrieve import (
    CANDIDATE_SQL,
    CHUNK_LIMIT,
    FULL_SEARCH_SQL,
    LEXICAL_WEIGHT,
    MAX_CANDIDATES,
    RECIPE_LIMIT,
    SEARCH_SQL,
    TRIGRAM_CANDIDATES,
    VECTOR_CANDIDATES,
    VECTOR_WEIGHT,
    _candidates,
    _embed_query,
    _search,
    _search_sql,
    _warmup_enabled,
    group_recipes,
    retrieve,
    warm_up,
)


@pytest.fixture(autouse=True)
def complete_collection(monkeypatch):
    """Default state: every chunk is embedded, so similarity tests are unblocked.

    A test that wants the incomplete case overrides `count_pending` itself.
    """
    monkeypatch.setattr(retrieve_module.embed, "count_pending", lambda conn: 0)


@pytest.fixture(autouse=True)
def unloaded_model(monkeypatch):
    """Every test starts with an empty model cache, so none locks the next one.

    `monkeypatch` restores the module global when the test ends.
    """
    with retrieve_module._model_lock:
        monkeypatch.setattr(retrieve_module, "_model", retrieve_module._UNSET)


def row(
    recipe_id, chunk_type, distance, *, loves=0, title=None, content="isi", score=None
):
    """One search row. `score` defaults to the pure vector score (1 - distance)."""
    return {
        "recipe_id": recipe_id,
        "category": recipe_id.split(":")[0],
        "title": title or recipe_id,
        "chunk_type": chunk_type,
        "content": content,
        "source_url": f"https://cookpad.com/{recipe_id.replace(':', '/')}",
        "loves": loves,
        "distance": distance,
        "score": (None if distance is None else 1 - distance) if score is None else score,
    }


def test_twelve_chunks_group_into_three_recipes():
    rows = [
        row("ayam:1", "bahan", 0.10),
        row("ayam:1", "langkah", 0.30),
        row("sapi:7", "bahan", 0.20),
        row("sapi:7", "langkah", 0.25),
        row("tempe:3", "bahan", 0.22),
        row("tempe:3", "langkah", 0.28),
        row("udang:9", "bahan", 0.90),
        row("udang:9", "langkah", 0.95),
        row("ikan:2", "bahan", 0.91),
        row("ikan:2", "langkah", 0.92),
        row("tahu:4", "bahan", 0.93),
        row("tahu:4", "langkah", 0.94),
    ]

    recipes = group_recipes(rows, RECIPE_LIMIT)

    assert [recipe.recipe_id for recipe in recipes] == ["ayam:1", "sapi:7", "tempe:3"]
    assert len(recipes) == 3
    assert all(len(recipe.chunks) == 2 for recipe in recipes)


def test_loves_never_decides_ranking():
    rows = [
        row("populer:1", "bahan", 0.90, loves=999_999, title="Populer"),
        row("biasa:2", "bahan", 0.10, loves=0, title="Biasa"),
        row("lain:3", "bahan", 0.50, loves=5),
        row("keempat:4", "bahan", 0.70, loves=7),
    ]

    recipes = group_recipes(rows, RECIPE_LIMIT)

    assert recipes[0].recipe_id == "biasa:2"
    assert "populer:1" not in [recipe.recipe_id for recipe in recipes]
    assert recipes[0].loves == 0


def test_chunks_are_ordered_bahan_before_langkah():
    rows = [row("ayam:1", "langkah", 0.2), row("ayam:1", "bahan", 0.3)]

    recipe = group_recipes(rows)[0]

    assert [chunk.chunk_type for chunk in recipe.chunks] == ["bahan", "langkah"]


def test_higher_hybrid_score_outranks_a_closer_vector():
    # `lain:2` sits further from the query (0.60) but its best chunk scores
    # higher because the title trigram matched; distance-only ranking would put
    # `judul:1` (0.05) first.
    rows = [
        row("judul:1", "bahan", 0.05, score=0.30),
        row("judul:1", "langkah", 0.06, score=0.29),
        row("lain:2", "bahan", 0.60, score=0.95),
    ]

    recipes = group_recipes(rows, RECIPE_LIMIT)

    assert [recipe.recipe_id for recipe in recipes] == ["lain:2", "judul:1"]
    assert recipes[0].score == pytest.approx(0.95)
    assert recipes[0].distance == pytest.approx(0.60)
    assert recipes[1].score == pytest.approx(0.30)
    assert recipes[1].distance == pytest.approx(0.05)


def test_best_score_is_the_highest_chunk_score_and_distance_the_lowest():
    rows = [
        row("ayam:1", "bahan", 0.40, score=0.55),
        row("ayam:1", "langkah", 0.10, score=0.62),
    ]

    recipe = group_recipes(rows)[0]

    assert recipe.score == pytest.approx(0.62)
    assert recipe.distance == pytest.approx(0.10)


def test_equal_scores_fall_back_to_distance_then_first_seen():
    rows = [
        row("kalah:1", "bahan", 0.50, score=0.80),
        row("dekat:2", "bahan", 0.20, score=0.80),
        row("seri:3", "bahan", 0.20, score=0.80),
    ]

    ranked = [recipe.recipe_id for recipe in group_recipes(rows)]

    assert ranked == ["dekat:2", "seri:3", "kalah:1"]


def test_duplicate_normalized_title_takes_only_one_of_the_three_slots():
    """A19: tempe:29 and tahu:48 both carry "Tempe & Tahu Bacem"."""
    rows = [
        row("sapi:1", "bahan", 0.2664, title="Sup Iga Sapi", score=0.90),
        row("tempe:29", "bahan", 0.3000, title="Tempe & Tahu Bacem", score=0.70),
        row("tahu:48", "bahan", 0.2800, title="TEMPE &  TAHU BACEM", score=0.72),
        row("ayam:5", "bahan", 0.4000, title="Ayam Goreng", score=0.60),
    ]

    recipes = group_recipes(rows, RECIPE_LIMIT)

    # The higher-scoring duplicate wins the slot, the loser is dropped before
    # the `[:limit]` cut, and the third distinct title still fills slot three.
    assert [recipe.recipe_id for recipe in recipes] == ["sapi:1", "tahu:48", "ayam:5"]
    assert len({normalize_title(recipe.title) for recipe in recipes}) == 3


def test_dedupe_leaves_distinct_titles_in_the_same_order():
    rows = [
        row("ayam:1", "bahan", 0.10, title="Ayam Bakar"),
        row("sapi:7", "bahan", 0.20, title="Rendang Sapi"),
        row("tempe:3", "bahan", 0.22, title="Tempe Orek"),
        row("udang:9", "bahan", 0.90, title="Udang Balado"),
    ]

    ranked = [recipe.recipe_id for recipe in group_recipes(rows, RECIPE_LIMIT)]

    assert ranked == ["ayam:1", "sapi:7", "tempe:3"]



def _flat(sql):
    """SQL with whitespace collapsed: formatting is not the contract."""
    return " ".join(sql.split())


def test_search_sql_fuses_cosine_and_title_trigram_with_both_weights():
    sql = _flat(SEARCH_SQL)

    assert "embedding_qwen <=> %s::vector AS distance" in sql
    assert "similarity(title, %s::text) AS lexical_score" in sql
    assert f"{VECTOR_WEIGHT} * (1 - distance)" in sql
    assert f"{LEXICAL_WEIGHT} * lexical_score" in sql
    assert "AS score" in sql
    assert "embedding_qwen IS NOT NULL" in sql
    # A5/A16: popularity is provenance, never a ranking key.
    assert "loves" not in sql.split("ORDER BY", 1)[1]


def test_search_sql_orders_by_hybrid_score_before_distance():
    order_clause = _flat(SEARCH_SQL.split("ORDER BY", 1)[1])

    keys = ["score DESC", "distance ASC", "recipe_id ASC", "chunk_type ASC"]
    assert order_clause.startswith(keys[0])
    positions = [order_clause.index(key) for key in keys]
    assert positions == sorted(positions)
    assert "LIMIT %s" in order_clause


def test_search_sends_vector_text_and_limit_in_that_order():
    seen = {}

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, params):
            seen["sql"] = sql
            seen["params"] = params

        def fetchone(self):
            return ("40", "session")

        def fetchall(self):
            return []

    class Conn:
        def cursor(self):
            return Cursor()

    _search(Conn(), [0.25] * 1024, "rendang padang", 12)

    params = seen["params"]
    assert len(params) == 3
    assert params[0] == "[" + ",".join(["0.25"] * 1024) + "]"
    assert params[1] == "rendang padang"
    assert params[2] == 12
    assert seen["sql"].count("%s") == 3


def test_search_honours_custom_weights_without_becoming_a_bind_parameter():
    seen = {}

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, params):
            seen["sql"] = _flat(sql)
            seen["params"] = params

        def fetchone(self):
            return ("40", "session")

        def fetchall(self):
            return []

    class Conn:
        def cursor(self):
            return Cursor()

    _search(
        Conn(),
        [0.0] * 1024,
        "sate ayam",
        5,
        vector_weight=0.7,
        lexical_weight=0.3,
    )

    assert "0.7 * (1 - distance)" in seen["sql"]
    assert "0.3 * lexical_score" in seen["sql"]
    assert len(seen["params"]) == 3


class RecordingConn:
    """A connection whose cursors answer the candidate query, then the scored ones.

    `scored_rows` is what both scored statements return. Empty by default, which
    is the case where `_search` cannot prove exactness and runs the fallback:
    tests that care about the index statements locate them by content instead of
    assuming the last statement is the capped one.

    `previous_ef`/`source` are what the setting read answers before the
    widening: `("40", "default")` is a loaded backend at the server default,
    `("100", "session")` a caller that ran `SET`, and `(None, None)` a backend
    that has not loaded pgvector yet. `in_transaction` models an
    autocommit=False connection, whose read has already started a transaction.
    """

    def __init__(
        self,
        candidate_ids=(),
        *,
        fail_fetch=False,
        nearest_count=VECTOR_CANDIDATES,
        similarity_cut=0.2,
        scored_rows=(),
        previous_ef="40",
        source="session",
        in_transaction=False,
        risk_hit=False,
    ):
        self.executed = []
        self.candidate_ids = list(candidate_ids)
        self.fail_fetch = fail_fetch
        self.nearest_count = nearest_count
        self.similarity_cut = similarity_cut
        self.scored_rows = list(scored_rows)
        self.previous_ef = previous_ef
        self.source = source
        self.info = _ConnInfo(2 if in_transaction else 0)  # INTRANS / IDLE
        self.risk_hit = risk_hit

    def cursor(self):
        return RecordingCursor(self)


class _ConnInfo:
    """The slice of `conn.info` the housekeeping code reads."""

    def __init__(self, transaction_status):
        self.transaction_status = transaction_status


class RecordingCursor:
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params):
        self.conn.executed.append((_flat(sql), params))

    def fetchone(self):
        sql, _ = self.conn.executed[-1]
        if sql == _flat(retrieve_module._EF_SEARCH_READ_SQL):
            return (self.conn.previous_ef, self.conn.source)
        if sql == _flat(retrieve_module._RISK_SQL):
            return (self.conn.risk_hit,)
        return None

    def fetchall(self):
        sql, _ = self.conn.executed[-1]
        if sql == _flat(CANDIDATE_SQL):
            if self.conn.fail_fetch:
                raise RuntimeError("koneksi putus saat mengambil kandidat")
            return [
                (rid, self.conn.nearest_count, self.conn.similarity_cut)
                for rid in self.conn.candidate_ids
            ]
        # Both scored statements carry this filter; the candidate statement does
        # not, and the SET/RESET statements never reach `fetchall` in the test.
        if "embedding_qwen IS NOT NULL" in sql:
            return self.conn.scored_rows
        return []


def test_candidate_sql_nominates_from_both_indexes_instead_of_scanning_chunks():
    sql = _flat(CANDIDATE_SQL)

    # HNSW branch: nearest vectors first, capped so the plan stays index-only.
    assert "ORDER BY distance" in sql
    assert f"LIMIT {VECTOR_CANDIDATES}" in sql
    # Trigram branch: the GIN index filters and the branch itself is capped,
    # because the `%` predicate is a similarity floor, not a row limit.
    # `%%` is the psycopg escape; the server receives the `%` operator.
    assert "FROM chunks WHERE title %% %s::text" in sql
    assert f"LIMIT {TRIGRAM_CANDIDATES}" in sql
    assert sql.count("%s") == 3
    assert sql.count("FROM chunks") == 2


def test_candidate_sql_reports_the_only_cut_it_can_prove():
    """The trigram cut is exact; the HNSW maximum distance is not a cut at all.

    `masakan` proves it: four ids of the exact top 600 were missing from the
    HNSW branch while the branch's own maximum distance (0.1928) sat above the
    closest miss (0.1652). A statement that reported that maximum as a cut
    invited a bound no dropped chunk had to respect, so it is gone.
    """
    sql = _flat(CANDIDATE_SQL)

    assert "count(*) FROM nearest) AS nearest_count" in sql
    assert "max(distance)" not in sql
    assert "distance_cut" not in sql
    # A trigram branch that filled its cap is bounded by its own lowest
    # similarity; one that did not is bounded by the `%` threshold it failed.
    assert f"count(*) FROM lexical) >= {TRIGRAM_CANDIDATES}" in sql
    assert "min(title_similarity) FROM lexical" in sql
    assert "pg_trgm.similarity_threshold" in sql


def test_candidate_sql_orders_the_trigram_branch_by_similarity_before_its_limit():
    """A cap without an order would drop the titles most likely to win."""
    sql = _flat(CANDIDATE_SQL)
    lexical = sql[sql.index("lexical AS (") : sql.index(") AS candidate")]

    assert "similarity(title, %s::text) AS title_similarity" in lexical
    assert "ORDER BY title_similarity DESC, id ASC" in lexical
    assert (
        lexical.index("WHERE title %% %s::text")
        < lexical.index("ORDER BY title_similarity")
        < lexical.index(f"LIMIT {TRIGRAM_CANDIDATES}")
    )


def test_candidate_sql_unions_the_two_branches_into_one_candidate_set():
    sql = _flat(CANDIDATE_SQL)

    assert "SELECT id FROM nearest UNION SELECT id FROM lexical" in sql
    # INTERSECT would keep only the chunks both indexes found, dropping every
    # vector-only and trigram-only candidate, so the plan would answer from a
    # narrower set than the capped branches describe.
    assert "INTERSECT" not in sql


def test_search_accepts_exactly_what_the_two_caps_can_nominate():
    assert MAX_CANDIDATES == VECTOR_CANDIDATES + TRIGRAM_CANDIDATES

    conn = RecordingConn(range(1, MAX_CANDIDATES + 1))

    _search(conn, [0.0] * 1024, "ayam goreng", 12)

    score_sql, _ = _candidate_statement(conn)
    assert "id = ANY(ARRAY[1,2," in score_sql


def test_search_refuses_an_id_list_larger_than_the_caps():
    """29,610 ids is the whole collection: the caps cannot produce that."""
    conn = RecordingConn(range(1, 29_611))

    with pytest.raises(RuntimeError) as excinfo:
        _search(conn, [0.0] * 1024, "ayam", 12)

    message = str(excinfo.value)
    assert "29610" in message
    assert str(MAX_CANDIDATES) in message
    # The refusal happens before any scored statement is built.
    assert not any("id = ANY(ARRAY[" in sql for sql, _ in conn.executed)


def _candidate_statement(conn):
    """The scored statement that carries the id list, wherever it sits."""
    return next(
        (sql, params)
        for sql, params in conn.executed
        if "id = ANY(ARRAY[" in sql
    )


def test_search_scores_only_the_candidates_the_index_paths_nominated():
    conn = RecordingConn([11, 17, 23])

    _search(conn, [0.25] * 1024, "tempe orek", 12)

    score_sql, params = _candidate_statement(conn)
    # The fused score runs over exactly three rows, the ones the index paths
    # returned. A full-collection subquery would have no id list at all.
    assert "id = ANY(ARRAY[11,17,23]::bigint[])" in score_sql
    assert score_sql.count("FROM chunks") == 1
    assert len(params) == 3
    assert params[1] == "tempe orek"
    assert params[2] == 12


def test_search_never_scores_the_whole_collection_when_no_candidate_is_nominated():
    conn = RecordingConn([])

    _search(conn, [0.0] * 1024, "resep yang tidak ada", 12)

    score_sql, _ = _candidate_statement(conn)
    assert "id = ANY(ARRAY[]::bigint[])" in score_sql
    assert score_sql.count("FROM chunks") == 1


def test_candidate_step_opens_the_hnsw_search_to_the_candidate_cap():
    conn = RecordingConn([5])

    _search(conn, [0.0] * 1024, "ayam goreng", 12)

    statements = [sql for sql, _ in conn.executed]
    assert f"SET hnsw.ef_search = {VECTOR_CANDIDATES}" in statements
    # pgvector returns at most ef_search rows, so the cap below it would
    # silently shrink the candidate set if the GUC were left at its 40 default.
    assert any("LIMIT " + str(VECTOR_CANDIDATES) in sql for sql in statements)


def test_candidate_step_restores_a_session_set_value_under_autocommit():
    """One session, 25 queries: `evals.recall` may have set its own value."""
    conn = RecordingConn([5], previous_ef="100", source="session")

    _search(conn, [0.0] * 1024, "ayam goreng", 12)

    statements = [sql for sql, _ in conn.executed]
    widened = statements.index(f"SET hnsw.ef_search = {VECTOR_CANDIDATES}")
    nominated = statements.index(_flat(CANDIDATE_SQL))
    restored = max(
        index for index, sql in enumerate(statements) if sql == "SET hnsw.ef_search = 100"
    )

    assert widened < nominated < restored, statements
    # `RESET` would go to the server default (40) and throw the caller's 100 away.
    assert "RESET hnsw.ef_search" not in statements
    # Restoring runs before the scored statement, so only the candidate query
    # ever sees the widened search.
    assert all("hnsw.ef_search" not in sql for sql in statements[restored + 1 :])


def test_candidate_step_resets_a_session_that_is_at_the_server_default():
    """A `SET 40` would leave an explicit setting where the session had none."""
    conn = RecordingConn([5], previous_ef="40", source="default")

    _search(conn, [0.0] * 1024, "ayam goreng", 12)

    statements = [sql for sql, _ in conn.executed]
    assert "RESET hnsw.ef_search" in statements
    reset = statements.index("RESET hnsw.ef_search")
    assert all("hnsw.ef_search" not in sql for sql in statements[reset + 1 :])
    assert "SET hnsw.ef_search = 40" not in statements


def test_candidate_step_preserves_an_explicit_set_to_the_default_value():
    """Same 40, different source: a caller's `SET 40` must not become a `RESET`."""
    conn = RecordingConn([5], previous_ef="40", source="session")

    _search(conn, [0.0] * 1024, "ayam goreng", 12)

    statements = [sql for sql, _ in conn.executed]
    assert "SET hnsw.ef_search = 40" in statements
    assert "RESET hnsw.ef_search" not in statements


@pytest.mark.parametrize(
    ("previous_ef", "source"),
    [(None, None), ("", None)],
)
def test_candidate_step_resets_when_the_backend_does_not_know_the_parameter(
    previous_ef, source
):
    """NULL here means pgvector is not loaded yet, not that the session is clean."""
    conn = RecordingConn([5], previous_ef=previous_ef, source=source)

    _search(conn, [0.0] * 1024, "ayam goreng", 12)

    statements = [sql for sql, _ in conn.executed]
    assert "RESET hnsw.ef_search" in statements
    reset = statements.index("RESET hnsw.ef_search")
    assert all("hnsw.ef_search" not in sql for sql in statements[reset + 1 :])
    assert "SET hnsw.ef_search = 0" not in statements


def test_candidate_step_scopes_the_widening_to_the_callers_transaction():
    """`SET LOCAL` keeps a caller's transaction-scoped value from leaking out.

    A plain `SET` here would promote the caller's `SET LOCAL 20` to a session
    setting that survives commit; the restore must use `SET LOCAL` too.
    """
    conn = RecordingConn(
        [5], previous_ef="20", source="session", in_transaction=True
    )

    _search(conn, [0.0] * 1024, "ayam goreng", 12)

    statements = [sql for sql, _ in conn.executed]
    widened = statements.index(f"SET LOCAL hnsw.ef_search = {VECTOR_CANDIDATES}")
    nominated = statements.index(_flat(CANDIDATE_SQL))
    restored = max(
        index
        for index, sql in enumerate(statements)
        if sql == "SET LOCAL hnsw.ef_search = 20"
    )

    assert widened < nominated < restored, statements
    assert f"SET hnsw.ef_search = {VECTOR_CANDIDATES}" not in statements
    assert "SET hnsw.ef_search = 20" not in statements
    assert "RESET hnsw.ef_search" not in statements


def test_candidate_step_restores_to_default_inside_a_transaction_when_unknown():
    """pgvector may register only during the candidate query: restore to default."""
    conn = RecordingConn(
        [5], previous_ef=None, source=None, in_transaction=True
    )

    _search(conn, [0.0] * 1024, "ayam goreng", 12)

    statements = [sql for sql, _ in conn.executed]
    assert "SET LOCAL hnsw.ef_search TO DEFAULT" in statements
    assert f"SET hnsw.ef_search = {VECTOR_CANDIDATES}" not in statements


def test_candidate_step_restores_the_hnsw_search_even_when_the_fetch_fails():
    conn = RecordingConn([5], fail_fetch=True, previous_ef="100")

    with pytest.raises(RuntimeError):
        _search(conn, [0.0] * 1024, "ayam goreng", 12)

    assert conn.executed[-1][0] == "SET hnsw.ef_search = 100"


def test_custom_weights_keep_the_candidate_cap_and_the_three_binds():
    conn = RecordingConn([5, 6])

    _search(
        conn,
        [0.0] * 1024,
        "sate ayam",
        5,
        vector_weight=0.7,
        lexical_weight=0.3,
    )

    score_sql, params = _candidate_statement(conn)
    assert "0.7 * (1 - distance)" in score_sql
    assert "0.3 * lexical_score" in score_sql
    assert "id = ANY(ARRAY[5,6]::bigint[])" in score_sql
    assert len(params) == 3


def test_missing_recipes_yield_empty_list():
    assert group_recipes([]) == []


def scored_row(recipe_id, score, *, distance=0.2):
    """One row of the scored statement, in `_SEARCH_COLUMNS` order."""
    return (
        recipe_id,
        recipe_id.split(":")[0],
        recipe_id,
        "bahan",
        "isi",
        f"https://cookpad.com/{recipe_id.replace(':', '/')}",
        0,
        distance,
        1 - distance,
        0.0,
        score,
    )


def _full_scan_statements(conn):
    """Statements that scored every embedded chunk (the pre-refactor path)."""
    return [
        sql
        for sql, _ in conn.executed
        if "similarity(title, %s::text) AS lexical_score" in sql and "id = ANY" not in sql
    ]


def test_capped_rows_are_trusted_when_a_zero_distance_chunk_cannot_reach_the_twelfth():
    """Twelfth 0.79 against a ceiling of 0.70: no query beyond the two statements."""
    conn = RecordingConn(
        range(1, 13),
        similarity_cut=0.40,
        scored_rows=[scored_row(f"ayam:{n}", 0.90 - n * 0.01) for n in range(12)],
    )

    _search(conn, [0.0] * 1024, "ayam goreng", 12)

    assert _full_scan_statements(conn) == []
    assert not any("id <> ALL" in sql for sql, _ in conn.executed)


def test_capped_rows_are_trusted_when_the_exact_band_holds_no_dropped_chunk():
    """Twelfth 0.60 is under the ceiling, so the band query decides; it is empty."""
    conn = RecordingConn(
        range(1, 13),
        similarity_cut=0.30,
        scored_rows=[scored_row(f"ayam:{n}", 0.60 - n * 0.002) for n in range(12)],
        risk_hit=False,
    )

    _search(conn, [0.0] * 1024, "resep ayam goreng", 12)

    assert _full_scan_statements(conn) == []
    band = next(sql for sql, _ in conn.executed if "id <> ALL" in sql)
    assert "embedding_qwen <=> %s::vector <= %s" in band
    # The band is derived from the twelfth score, not from an HNSW distance.
    assert "distance_cut" not in band


def test_full_scan_answers_when_the_exact_band_contains_a_dropped_chunk():
    """The `masakan` case: a chunk outside both branches can still beat the cut."""
    conn = RecordingConn(
        range(1, 13),
        similarity_cut=0.30,
        scored_rows=[scored_row(f"ayam:{n}", 0.36 - n * 0.004) for n in range(12)],
        risk_hit=True,
    )

    _search(conn, [0.0] * 1024, "resep", 12)

    assert _full_scan_statements(conn) != []
    full, params = conn.executed[-1]
    assert "id = ANY" not in full
    assert "0.5 * (1 - distance)" in full
    assert "LIMIT %s" in full
    assert len(params) == 3


def test_guard_and_sql_share_one_rounded_weight_at_the_band_boundary():
    """0.5000006 reaches SQL as 0.500001; the guard must reason with that value.

    A twelfth score of 0.6500008 sits above the ceiling the unrounded weight
    implies (0.6500006) and below the one the SQL literal implies (0.650001), so
    a guard on the caller's float would trust the capped rows and never look for
    the dropped chunk at distance zero that still beats them. The band query has
    to run, and its threshold has to be the one the rounded weight derives; the
    full scan then answers because that chunk exists.
    """
    conn = RecordingConn(
        range(1, 13),
        similarity_cut=0.30,
        scored_rows=[scored_row(f"ayam:{n}", 0.7600008 - n * 0.01) for n in range(12)],
        risk_hit=True,
    )

    _search(
        conn,
        [0.0] * 1024,
        "resep ayam",
        12,
        vector_weight=0.5000006,
        lexical_weight=0.5,
    )

    score_sql, _ = _candidate_statement(conn)
    assert "0.500001 * (1 - distance)" in score_sql

    band = [entry for entry in conn.executed if "id <> ALL" in entry[0]]
    assert band, "band harus jalan; bobot guard tidak boleh memakai 0.5000006"
    expected = 1 - (0.6500008 - 0.5 * 0.30) / 0.500001 + 1e-6
    assert band[0][1][2] == pytest.approx(expected, abs=1e-9)
    # Only a distance-zero chunk can still win; that is the band this query asks.
    assert 0 < band[0][1][2] < 2e-6
    assert _full_scan_statements(conn) != []


def test_negative_weights_are_refused_before_any_statement_runs():
    """A negative vector weight inverts the score, so no ceiling can bound it."""
    with pytest.raises(ValueError) as excinfo:
        _search_sql(-0.5, 0.5)

    assert "negatif" in str(excinfo.value)

    conn = RecordingConn([5])
    with pytest.raises(ValueError):
        _search(conn, [0.0] * 1024, "ayam goreng", 12, vector_weight=-0.5)

    assert conn.executed == []

    # The default weights are untouched: only the caller-supplied sign is refused.
    assert VECTOR_WEIGHT == 0.5 and LEXICAL_WEIGHT == 0.5


def test_full_scan_answers_when_the_vector_branch_did_not_fill():
    conn = RecordingConn(
        [1],
        nearest_count=VECTOR_CANDIDATES - 1,
        scored_rows=[scored_row("ayam:1", 0.9)],
    )

    _search(conn, [0.0] * 1024, "ayam", 12)

    assert _full_scan_statements(conn) != []


def test_full_scan_answers_when_the_cap_returns_fewer_rows_than_asked():
    conn = RecordingConn([1, 2], scored_rows=[scored_row("ayam:1", 0.9)])

    _search(conn, [0.0] * 1024, "ayam", 12)

    assert _full_scan_statements(conn) != []


def test_retrieve_asks_for_twelve_chunks_then_adds_all_recipe_chunks(monkeypatch):
    hits = [
        row("ayam:1", "bahan", 0.10),
        row("sapi:7", "bahan", 0.20),
        row("sapi:7", "langkah", 0.25),
        row("tempe:3", "bahan", 0.22),
        row("tempe:3", "langkah", 0.28),
    ]
    extra = [row("ayam:1", "langkah", None)]
    full = hits + extra
    seen = {}

    monkeypatch.setattr(retrieve_module, "_embed_query", lambda query: [0.1] * 1024)

    def fake_search(conn, vector, query, limit, **kwargs):
        seen["limit"] = limit
        seen["vector"] = vector
        seen["query"] = query
        return hits

    def fake_fetch(conn, recipe_ids):
        seen["fetch_ids"] = recipe_ids
        return [item for item in full if item["recipe_id"] in recipe_ids]

    monkeypatch.setattr(retrieve_module, "_search", fake_search)
    monkeypatch.setattr(retrieve_module, "_fetch_chunks", fake_fetch)

    recipes = retrieve("resep ayam", conn=object())

    assert seen["limit"] == CHUNK_LIMIT == 12
    assert seen["query"] == "resep ayam"
    assert seen["fetch_ids"] == ["ayam:1", "sapi:7", "tempe:3"]
    assert [recipe.recipe_id for recipe in recipes] == ["ayam:1", "sapi:7", "tempe:3"]
    # Every chunk of the chosen recipes is present, not only the 12 hits:
    # ayam:1's steps were missing from the hits and come back from the fetch.
    assert [chunk.chunk_type for chunk in recipes[0].chunks] == ["bahan", "langkah"]
    assert recipes[0].distance == pytest.approx(0.10)
    assert recipes[0].score == pytest.approx(0.90)


def test_similarity_refuses_to_answer_while_embeddings_are_pending(monkeypatch):
    monkeypatch.setattr(retrieve_module.embed, "count_pending", lambda conn: 1234)

    def explode(*args, **kwargs):
        raise AssertionError("pencarian tidak boleh jalan di atas koleksi setengah jadi")

    monkeypatch.setattr(retrieve_module, "_embed_query", explode)
    monkeypatch.setattr(retrieve_module, "_search", explode)

    with pytest.raises(EmbeddingIncompleteError) as excinfo:
        retrieve("resep rendang", conn=object())

    message = str(excinfo.value)
    assert "1234" in message
    assert "python -m rag.embed" in message
    assert "postgresql://" not in message


def test_similarity_runs_when_every_chunk_is_embedded(monkeypatch):
    monkeypatch.setattr(retrieve_module, "_embed_query", lambda query: [0.0] * 1024)
    monkeypatch.setattr(
        retrieve_module,
        "_search",
        lambda conn, vector, query, limit, **kwargs: [row("sapi:7", "bahan", 0.2)],
    )
    monkeypatch.setattr(retrieve_module, "_fetch_chunks", lambda conn, ids: [])

    recipes = retrieve("resep rendang", conn=object())

    assert recipes[0].recipe_id == "sapi:7"


def test_follow_up_path_is_blocked_while_embeddings_are_pending(monkeypatch):
    monkeypatch.setattr(retrieve_module.embed, "count_pending", lambda conn: 1000)

    def explode(*args, **kwargs):
        raise AssertionError("_fetch_chunks tidak boleh jalan saat indeks belum lengkap")

    monkeypatch.setattr(retrieve_module, "_fetch_chunks", explode)

    with pytest.raises(EmbeddingIncompleteError) as excinfo:
        retrieve("berapa lama diungkepnya?", recipe_id="sapi:7", conn=object())

    assert excinfo.value.pending == 1000


def test_follow_up_uses_recipe_id_without_embedding_or_search(monkeypatch):
    rows = [row("sapi:7", "bahan", None), row("sapi:7", "langkah", None)]
    calls = {"fetch": 0}

    def explode(*args, **kwargs):
        raise AssertionError("jalur lanjutan tidak boleh embed atau search")

    def fake_fetch(conn, recipe_ids):
        calls["fetch"] += 1
        assert recipe_ids == ["sapi:7"]
        return rows

    monkeypatch.setattr(retrieve_module, "_embed_query", explode)
    monkeypatch.setattr(retrieve_module, "_search", explode)
    monkeypatch.setattr(retrieve_module, "_fetch_chunks", fake_fetch)

    recipes = retrieve("berapa lama diungkepnya?", recipe_id="sapi:7", conn=object())

    assert calls["fetch"] == 1
    assert len(recipes) == 1
    assert recipes[0].recipe_id == "sapi:7"
    assert recipes[0].distance is None
    assert [chunk.chunk_type for chunk in recipes[0].chunks] == ["bahan", "langkah"]


def test_unknown_last_recipe_falls_back_to_similarity(monkeypatch):
    calls = []

    def fake_fetch(conn, recipe_ids):
        calls.append(tuple(recipe_ids))
        if tuple(recipe_ids) == ("hilang:1",):
            return []
        return [row("sapi:7", "bahan", None)]

    monkeypatch.setattr(retrieve_module, "_embed_query", lambda query: [0.0] * 1024)
    monkeypatch.setattr(
        retrieve_module,
        "_search",
        lambda conn, vector, query, limit, **kwargs: [row("sapi:7", "bahan", 0.2)],
    )
    monkeypatch.setattr(retrieve_module, "_fetch_chunks", fake_fetch)

    recipes = retrieve("lanjut", recipe_id="hilang:1", conn=object())

    assert recipes[0].recipe_id == "sapi:7"
    assert calls[0] == ("hilang:1",)


def test_answer_turns_incomplete_index_into_error_route(monkeypatch):
    """The real retrieve_fn, not a stub, still fails closed inside answer()."""
    pending = 1000

    class StubConn:
        def close(self):
            pass

    monkeypatch.setenv("RAG_STORE", "postgres")
    monkeypatch.setattr(retrieve_module.db, "connect", lambda: StubConn())
    monkeypatch.setattr(retrieve_module.embed, "count_pending", lambda conn: pending)

    def no_chat(messages):
        raise AssertionError("chat tidak boleh dipanggil saat indeks belum lengkap")

    result = answer(
        "berapa lama diungkepnya?",
        last_recipe_id="sapi:7",
        retrieve_fn=retrieve,
        chat_fn=no_chat,
        gate_in_fn=lambda text, *args, **kwargs: systemone.Decision(
            systemone.Verdict.PASS, {}, "lolos"
        ),
    )

    assert result.route == ROUTE_ERROR
    assert str(pending) in result.answer
    assert "python -m rag.embed" in result.answer
    assert result.sources == ()


def test_warm_up_loads_the_model_once_per_process(monkeypatch):
    loads = []
    model = object()

    def explode(*args, **kwargs):
        raise AssertionError("warm_up hanya menyiapkan konfigurasi, tidak meng-encode")

    monkeypatch.setattr(
        retrieve_module.embed, "load_model", lambda: loads.append(1) or model
    )
    monkeypatch.setattr(retrieve_module.embed, "embed_texts", explode)

    warm_up()

    assert loads == [1]
    assert retrieve_module._model is model

    warm_up()

    assert loads == [1], "panggilan kedua tidak boleh memuat ulang"


def test_embed_query_reuses_the_model_loaded_by_warm_up(monkeypatch):
    loads = []
    encoded = []
    model = object()

    monkeypatch.setattr(
        retrieve_module.embed, "load_model", lambda: loads.append(1) or model
    )

    def fake_embed_texts(used_model, texts, **kwargs):
        encoded.append((used_model, list(texts)))
        return [[0.5] * 1024]

    monkeypatch.setattr(retrieve_module.embed, "embed_texts", fake_embed_texts)

    warm_up()
    vector = _embed_query("resep rendang")

    assert loads == [1]
    assert encoded == [(model, ["resep rendang"])]
    assert vector == [0.5] * 1024


def test_first_query_loads_once_when_warm_up_never_ran(monkeypatch):
    """Default deploy (flag unset) keeps the lazy path: one load, then reuse."""
    loads = []
    model = object()

    monkeypatch.setattr(
        retrieve_module.embed, "load_model", lambda: loads.append(1) or model
    )
    monkeypatch.setattr(
        retrieve_module.embed, "embed_texts", lambda used, texts, **kwargs: [[0.0] * 1024]
    )

    _embed_query("pertama")
    _embed_query("kedua")

    assert loads == [1]


def test_warmup_enabled_needs_flag_1_and_no_pytest(monkeypatch):
    sentinel = {"rag.retrieve": object()}

    monkeypatch.setenv("PROJECT_NLP_WARM_EMBEDDINGS", "1")
    assert _warmup_enabled(sentinel)

    monkeypatch.setenv("PROJECT_NLP_WARM_EMBEDDINGS", " 1 ")
    assert _warmup_enabled({})

    monkeypatch.setenv("PROJECT_NLP_WARM_EMBEDDINGS", "0")
    assert not _warmup_enabled(sentinel)

    monkeypatch.delenv("PROJECT_NLP_WARM_EMBEDDINGS")
    assert not _warmup_enabled(sentinel)

    monkeypatch.setenv("PROJECT_NLP_WARM_EMBEDDINGS", "1")
    assert not _warmup_enabled({"pytest": object()})


def test_warmup_enabled_default_reads_sys_modules(monkeypatch):
    """Under pytest the real `sys.modules` already carries `pytest`, so no warm-up."""
    monkeypatch.setenv("PROJECT_NLP_WARM_EMBEDDINGS", "1")

    assert _warmup_enabled() is False


def test_warm_up_and_first_query_share_one_model_when_they_race(monkeypatch):
    """The lock exists so a racing first question reuses the warm-up load."""
    loading = threading.Event()
    release = threading.Event()
    loads = []
    encoded = []
    errors = []
    model = object()

    def fake_load_model():
        loads.append(1)
        loading.set()
        assert release.wait(5), "pemuatan model tidak pernah dilepas"
        return model

    def fake_embed_texts(used_model, texts, **kwargs):
        encoded.append((used_model, list(texts)))
        return [[0.0] * 1024 for _ in texts]

    def no_dsn():
        raise AssertionError("warm-up dan query tidak boleh membuka koneksi database")

    monkeypatch.setattr(retrieve_module.embed, "load_model", fake_load_model)
    monkeypatch.setattr(retrieve_module.embed, "embed_texts", fake_embed_texts)
    monkeypatch.setattr(retrieve_module.db, "connect", no_dsn)

    def run(fn, *args):
        try:
            fn(*args)
        except BaseException as exc:  # noqa: BLE001 - re-asserted below
            errors.append(exc)

    warm = threading.Thread(target=run, args=(warm_up,), name="warm")
    warm.start()
    assert loading.wait(5), "warm_up tidak memulai pemuatan"

    query = threading.Thread(
        target=run, args=(_embed_query, "resep rendang"), name="query"
    )
    query.start()
    time.sleep(0.05)
    assert query.is_alive(), "query selesai sebelum model dilepas"
    assert encoded == [], "query tidak boleh meng-encode sebelum model selesai dimuat"

    release.set()
    warm.join(5)
    query.join(5)

    assert not warm.is_alive() and not query.is_alive()
    assert errors == []
    assert loads == [1]
    assert encoded == [(model, ["resep rendang"])]
    assert retrieve_module._model is model


# --- the statement the candidate plan replaced ------------------------------
#
# `FULL_SEARCH_SQL` is the pre-refactor statement: the same fused formula and
# final order over every embedded chunk, built by the same function as
# `SEARCH_SQL` so the formula has one source. It doubles as the fallback
# `_search` runs when the capped candidate set cannot be proven exact, which is
# why the test below can compare the two answers instead of trusting a claim.
PG_DSN = os.environ.get("PG_DSN")
needs_postgres = pytest.mark.skipif(
    not PG_DSN,
    reason=(
        "regresi ini menjalankan SQL lama dan baru di server yang punya pgvector "
        "dan pg_trgm; set PG_DSN untuk menjalankannya"
    ),
)


def _legacy_rows(conn, literal, query, limit):
    with conn.cursor() as cursor:
        cursor.execute(FULL_SEARCH_SQL, (literal, query, limit))
        rows = cursor.fetchall()
    # recipe_id, chunk_type, distance, score — column positions of SEARCH_SQL.
    return [(row[0], row[3], float(row[7]), float(row[10])) for row in rows]


def _query_vector(conn, query):
    """A real query embedding, read from the collection so no model is needed."""
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT embedding_qwen::text FROM chunks WHERE title %% %s::text "
            "ORDER BY similarity(title, %s::text) DESC, id ASC LIMIT 1",
            (query, query),
        )
        row = cursor.fetchone()
    assert row is not None, f"tidak ada judul yang cocok untuk {query!r}"
    return [float(value) for value in row[0].strip("[]").split(",")]


@needs_postgres
@pytest.mark.parametrize(
    "query",
    [
        "ayam",  # generic, trigram branch capped: 984 matches
        "resep ayam goreng",  # dominant, trigram branch not capped
        "resep",  # weak: the old number one sits outside both caps
        "masakan",  # weak, diverged at rank seven before the fallback
        "tempe",  # generic, 1,898 trigram matches
    ],
)
def test_capped_candidates_reproduce_the_full_scan_top_twelve(query):
    """The reviewer's open question: does the capped plan still return the 12?

    Each query is checked against the statement that scored all 29,610 chunks.
    The comparison is on `recipe_id`, `chunk_type`, their order, and the fused
    score, so a different chunk, a different order, or a different formula fails
    here. `resep` and `masakan` are the cases where the capped rows alone *do*
    differ, so they only pass because `_search` detects it and falls back. The
    same equality has to hold for every query, whether the guard trusts the
    capped rows or sends it to the full statement.

    No query embedding is computed: the vector is taken from the collection, so
    the only input this test cannot fix is the data itself. It therefore asserts
    the collection is non-trivial and that both sides return a full `CHUNK_LIMIT`
    before comparing, instead of passing on an empty database.
    """
    assert "id = ANY" in SEARCH_SQL
    assert "id = ANY" not in FULL_SEARCH_SQL

    conn = db.connect()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM chunks")
            assert cursor.fetchone()[0] > 1000
            cursor.execute("SHOW hnsw.ef_search")
            ef_before = cursor.fetchone()[0]

        vector = _query_vector(conn, query)
        literal = retrieve_module.embed.vector_literal(vector)

        legacy = _legacy_rows(conn, literal, query, CHUNK_LIMIT)
        assert len(legacy) == CHUNK_LIMIT

        hits = _search(conn, vector, query, CHUNK_LIMIT)

        assert [(hit["recipe_id"], hit["chunk_type"]) for hit in hits] == [
            (row[0], row[1]) for row in legacy
        ]
        assert [hit["score"] for hit in hits] == [
            pytest.approx(row[3], abs=1e-12) for row in legacy
        ]

        # A session setting that outlived this call would widen the next query
        # on the same connection — `evals.recall` reuses one for 25 of them.
        with conn.cursor() as cursor:
            cursor.execute("SHOW hnsw.ef_search")
            assert cursor.fetchone()[0] == ef_before
    finally:
        conn.close()


class _StatementLog:
    """A live connection whose cursors record every SQL string sent through them.

    Same `executed` shape as `RecordingConn`, so `_full_scan_statements` and
    `_candidate_statement` read it without a second implementation. Everything
    else — `info`, `commit`, `rollback` — is the real connection.
    """

    def __init__(self, conn):
        self._conn = conn
        self.executed = []

    def cursor(self):
        return _StatementLogCursor(self._conn.cursor(), self.executed)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _StatementLogCursor:
    def __init__(self, cursor, executed):
        self._cursor = cursor
        self._executed = executed

    def __enter__(self):
        self._cursor.__enter__()
        return self

    def __exit__(self, *exc):
        return self._cursor.__exit__(*exc)

    def execute(self, sql, params=()):
        self._executed.append((_flat(sql), params))
        return self._cursor.execute(sql, params)

    def fetchall(self):
        return self._cursor.fetchall()

    def fetchone(self):
        return self._cursor.fetchone()


_NEAREST_CUT_SQL = (
    "SELECT max(distance) FROM ("
    "  SELECT embedding_qwen <=> %s::vector AS distance FROM chunks"
    "  ORDER BY distance LIMIT %s"
    ") AS nearest"
)


def _exact_top_neighbours(conn, literal, k):
    """The true `k` nearest chunks: an index scan would answer approximately too."""
    with conn.cursor() as cursor:
        cursor.execute("SET LOCAL enable_indexscan = off")
        cursor.execute("SET LOCAL enable_bitmapscan = off")
        cursor.execute(
            "SELECT id, embedding_qwen <=> %s::vector AS distance FROM chunks "
            "ORDER BY distance LIMIT %s",
            (literal, k),
        )
        return [(row[0], float(row[1])) for row in cursor.fetchall()]


@needs_postgres
def test_candidate_step_restores_the_callers_ef_search_on_a_live_connection():
    """The caller's 100 must come back, not the server default 40."""
    conn = db.connect()
    try:
        conn.autocommit = True
        with conn.cursor() as cursor:
            cursor.execute("SET hnsw.ef_search = 100")

        vector = _query_vector(conn, "ayam")
        literal = retrieve_module.embed.vector_literal(vector)

        ids, nearest, _ = _candidates(conn, literal, "ayam")

        assert ids, "kandidat kosong: premise tes tidak terpenuhi"
        assert nearest == VECTOR_CANDIDATES
        with conn.cursor() as cursor:
            cursor.execute("SELECT current_setting('hnsw.ef_search', true)")
            assert cursor.fetchone()[0] == "100"
    finally:
        conn.close()


@needs_postgres
def test_candidate_step_keeps_a_transaction_local_value_local_across_commit():
    """`SET LOCAL 20` must expire at commit; a plain restore `SET 20` would persist.

    The lead's probe: the old restore promoted the transaction-local value into
    a session setting, so `LOCAL_AFTER_COMMIT` was still 20.
    """
    conn = db.connect()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SET LOCAL hnsw.ef_search = 20")
            cursor.execute("SELECT current_setting('hnsw.ef_search')")
            assert cursor.fetchone()[0] == "20"

        literal = retrieve_module.embed.vector_literal([0.0] * 1024)
        ids, nearest, _ = _candidates(conn, literal, "ayam")
        assert ids, "kandidat kosong: premise tes tidak terpenuhi"
        # The `SET LOCAL` widening has to be in effect for the candidate query,
        # not silently ignored the way a `SET LOCAL` outside a transaction is.
        assert nearest == VECTOR_CANDIDATES

        with conn.cursor() as cursor:
            cursor.execute("SELECT current_setting('hnsw.ef_search')")
            assert cursor.fetchone()[0] == "20", "nilai lokal harus dipulihkan dulu"
        conn.commit()

        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT current_setting('hnsw.ef_search'), "
                "(SELECT source FROM pg_settings WHERE name = 'hnsw.ef_search')"
            )
            value, source = cursor.fetchone()
            assert value == "40", "SET LOCAL 20 harus hilang setelah commit"
            assert source == "default"
    finally:
        conn.close()


@needs_postgres
def test_candidate_step_returns_a_fresh_session_to_the_default_source():
    """A session at the server default must not be left with an explicit `SET 40`."""
    conn = db.connect()
    try:
        conn.autocommit = True
        with conn.cursor() as cursor:
            # Loading pgvector is what registers the parameter, as the read
            # comment documents; only then does `pg_settings` have a source.
            cursor.execute("SELECT '[1,2,3]'::vector <=> '[1,2,3]'::vector")
            cursor.execute(
                "SELECT current_setting('hnsw.ef_search'), "
                "(SELECT source FROM pg_settings WHERE name = 'hnsw.ef_search')"
            )
            assert cursor.fetchone() == ("40", "default")

        literal = retrieve_module.embed.vector_literal([0.0] * 1024)
        ids, _, _ = _candidates(conn, literal, "ayam")
        assert ids, "kandidat kosong: premise tes tidak terpenuhi"

        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT current_setting('hnsw.ef_search'), "
                "(SELECT source FROM pg_settings WHERE name = 'hnsw.ef_search')"
            )
            assert cursor.fetchone() == ("40", "default")
    finally:
        conn.close()


@needs_postgres
def test_housekeeping_does_not_replace_the_error_that_aborted_the_transaction(
    monkeypatch,
):
    """`RESET` in a failed transaction raised `InFailedSqlTransaction` instead.

    The 1/0 probe is injected into `CANDIDATE_SQL`, so the failure happens after
    the widening, exactly where the restore used to run. The assertion is on the
    error the server sent (`DivisionByZero`, sqlstate 22012), not on housekeeping,
    and the caller's session value survives its own rollback.
    """
    import psycopg

    conn = db.connect()
    try:
        conn.autocommit = True
        with conn.cursor() as cursor:
            cursor.execute("SET hnsw.ef_search = 100")
        conn.autocommit = False

        with conn.cursor() as cursor:
            with pytest.raises(psycopg.Error) as control:
                cursor.execute("SELECT 1 / 0")
        conn.rollback()

        monkeypatch.setattr(
            retrieve_module,
            "CANDIDATE_SQL",
            CANDIDATE_SQL.replace("SELECT candidate.id,", "SELECT candidate.id, 1 / 0,"),
        )

        literal = retrieve_module.embed.vector_literal([0.0] * 1024)
        with pytest.raises(psycopg.Error) as failure:
            _candidates(conn, literal, "ayam")

        assert type(failure.value) is type(control.value)
        assert getattr(failure.value, "sqlstate", None) == "22012"
        assert type(failure.value).__name__ != "InFailedSqlTransaction"

        conn.rollback()
        with conn.cursor() as cursor:
            cursor.execute("SELECT current_setting('hnsw.ef_search', true)")
            assert cursor.fetchone()[0] == "100"
    finally:
        conn.close()


@needs_postgres
def test_a_missed_neighbour_closer_than_the_hnsw_cut_keeps_the_top_twelve():
    """The guard can no longer lean on a distance the HNSW branch did not return.

    `Minyak Ayam` is one of the queries where the HNSW branch misses a true
    top-600 neighbour at a smaller distance than the maximum it reports, and its
    twelfth capped score (0.635) sits under the zero-distance ceiling (0.65), so
    the exact band query is what has to clear it. The premise is asserted first,
    so a data change cannot turn this into a vacuous pass. The capped twelve must
    equal the full scan, the band query must run, and `FULL_SEARCH_SQL` must not.
    """
    conn = db.connect()
    try:
        query = "Minyak Ayam"
        vector = _query_vector(conn, query)
        literal = retrieve_module.embed.vector_literal(vector)

        ids, nearest, similarity_cut = _candidates(conn, literal, query)
        assert nearest == VECTOR_CANDIDATES

        with conn.cursor() as cursor:
            cursor.execute(f"SET LOCAL hnsw.ef_search = {VECTOR_CANDIDATES}")
            cursor.execute(_NEAREST_CUT_SQL, (literal, VECTOR_CANDIDATES))
            hnsw_cut = float(cursor.fetchone()[0])
        conn.commit()

        exact = _exact_top_neighbours(conn, literal, VECTOR_CANDIDATES)
        conn.commit()
        assert len(exact) == VECTOR_CANDIDATES

        nominated = set(ids)
        missed = [distance for rid, distance in exact if rid not in nominated]
        closer_than_cut = [distance for distance in missed if distance < hnsw_cut]
        assert closer_than_cut, (
            "premise: HNSW harus luput satu tetangga top-600 yang lebih dekat "
            f"dari cut {hnsw_cut:.4f}"
        )

        log = _StatementLog(conn)
        hits = _search(log, vector, query, CHUNK_LIMIT)

        assert _full_scan_statements(log) == [], "jalur normal tidak boleh full scan"
        assert _candidate_statement(log) is not None
        assert len(hits) == CHUNK_LIMIT

        # The exact band query, not the free ceiling, is what cleared this one.
        assert any("id <> ALL" in sql for sql, _ in log.executed)
        ceiling = VECTOR_WEIGHT + LEXICAL_WEIGHT * similarity_cut
        assert float(hits[-1]["score"]) <= ceiling

        legacy = _legacy_rows(conn, literal, query, CHUNK_LIMIT)
        assert [(hit["recipe_id"], hit["chunk_type"]) for hit in hits] == [
            (row[0], row[1]) for row in legacy
        ]
        assert [hit["score"] for hit in hits] == [
            pytest.approx(row[3], abs=1e-12) for row in legacy
        ]
    finally:
        conn.close()
