"""Contract tests for rag.retrieve: grouping, ranking, follow-up path.

No database and no embedding model: the module-level seams are stubbed, which is
exactly what the backend caller does not see.
"""

import pytest

from guardrails import systemone
from ingest.chunk import normalize_title
from rag.answer import ROUTE_ERROR, answer
from rag import retrieve as retrieve_module
from rag.embed import EmbeddingIncompleteError
from rag.retrieve import (
    CHUNK_LIMIT,
    LEXICAL_WEIGHT,
    RECIPE_LIMIT,
    SEARCH_SQL,
    VECTOR_WEIGHT,
    _search,
    group_recipes,
    retrieve,
)


@pytest.fixture(autouse=True)
def complete_collection(monkeypatch):
    """Default state: every chunk is embedded, so similarity tests are unblocked.

    A test that wants the incomplete case overrides `count_pending` itself.
    """
    monkeypatch.setattr(retrieve_module.embed, "count_pending", lambda conn: 0)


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

    assert "embedding <=> %s::vector AS distance" in sql
    assert "similarity(title, %s::text) AS lexical_score" in sql
    assert f"{VECTOR_WEIGHT} * (1 - distance)" in sql
    assert f"{LEXICAL_WEIGHT} * lexical_score" in sql
    assert "AS score" in sql
    assert "embedding IS NOT NULL" in sql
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

        def fetchall(self):
            return []

    class Conn:
        def cursor(self):
            return Cursor()

    _search(Conn(), [0.25] * 384, "rendang padang", 12)

    params = seen["params"]
    assert len(params) == 3
    assert params[0] == "[" + ",".join(["0.25"] * 384) + "]"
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

        def fetchall(self):
            return []

    class Conn:
        def cursor(self):
            return Cursor()

    _search(
        Conn(),
        [0.0] * 384,
        "sate ayam",
        5,
        vector_weight=0.7,
        lexical_weight=0.3,
    )

    assert "0.7 * (1 - distance)" in seen["sql"]
    assert "0.3 * lexical_score" in seen["sql"]
    assert len(seen["params"]) == 3


def test_missing_recipes_yield_empty_list():
    assert group_recipes([]) == []


def test_retrieve_asks_for_twelve_chunks_then_adds_all_recipe_chunks(monkeypatch):
    # The 12 hits miss ayam:1's steps; the follow-up fetch must add them back.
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

    monkeypatch.setattr(retrieve_module, "_embed_query", lambda query: [0.1] * 384)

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
    monkeypatch.setattr(retrieve_module, "_embed_query", lambda query: [0.0] * 384)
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

    monkeypatch.setattr(retrieve_module, "_embed_query", lambda query: [0.0] * 384)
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
