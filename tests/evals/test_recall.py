"""Contract tests for evals.recall: Jaccard relevance, hit rate, query selection.

No database and no embedding model: `retrieve` is replaced at the module seam
and the query selector is fed rows directly, the same way `ingest.chunk` tests
are fed a stub tokenizer.
"""

import pytest

from evals import recall as recall_module
from evals.recall import (
    DEFAULT_JACCARD,
    evaluate,
    jaccard,
    main,
    select_queries,
    title_tokens,
)
from db.ingest import load as ingest_load
from db.ingest.chunk import normalize_title, split_heldout
from db.ingest.load import word_token_len
from rag.retrieve import RECIPE_LIMIT, Recipe


def recipe(recipe_id, title):
    return Recipe(
        recipe_id=recipe_id,
        title=title,
        category=recipe_id.split(":")[0],
        source_url=f"https://cookpad.com/{recipe_id.replace(':', '/')}",
        loves=0,
        distance=0.1,
        chunks=(),
    )


def title(**overrides):
    row = {
        "recipe_id": "ayam:1",
        "category": "ayam",
        "title": "Ayam Bakar",
        "ingredients": "ayam -- kecap",
        "steps": "bakar ayam",
        "loves": 0,
        "source_url": "https://cookpad.com/ayam/1",
    }
    row.update(overrides)
    return row


def rows(*specs):
    return [
        title(
            recipe_id=f"{category}:{number}",
            category=category,
            title=title_text,
        )
        for category, number, title_text in specs
    ]


# --- Jaccard relevance ------------------------------------------------------


def test_title_tokens_ignore_case_and_whitespace_noise():
    assert title_tokens("  Rendang   Daging ") == {"rendang", "daging"}
    assert title_tokens("") == set()


def test_jaccard_is_symmetric_and_order_insensitive():
    assert jaccard("Ayam Bakar Pedas", "Pedas Ayam Bakar") == 1.0
    assert jaccard("Ayam Bakar", "Ayam Goreng") == pytest.approx(1 / 3)
    assert jaccard("Ayam Bakar", "") == 0.0


# --- evaluate ---------------------------------------------------------------


def test_evaluate_counts_a_hit_when_a_retrieved_title_matches(monkeypatch):
    calls = []

    def fake_retrieve(query, **kwargs):
        calls.append({"query": query, **kwargs})
        return [
            recipe("sapi:1", "Rendang Daging Sapi"),
            recipe("ayam:2", "Ayam Goreng"),
        ]

    monkeypatch.setattr(recall_module, "retrieve", fake_retrieve)

    result = evaluate(object(), ["Rendang daging sapi"])

    assert result["queries"] == 1
    assert result["top_k"] == {"production": RECIPE_LIMIT, "spec": 5}
    for name in ("production", "spec"):
        assert result[name]["hits"] == 1
        assert result[name]["hit_rate"] == 1.0
        assert result[name]["avg_unique_recipe_ids"] == 2.0
        assert result[name]["queries_with_three_relevant"] == 0
    detail = result["results"][0]
    assert detail["query"] == "Rendang daging sapi"
    assert detail["spec"]["hit"] is True
    assert [item["recipe_id"] for item in detail["spec"]["relevant"]] == ["sapi:1"]
    assert detail["production"]["unique_recipe_ids"] == 2
    # One retrieval pass wide enough for the larger k feeds both summaries.
    assert calls[0]["limit"] == max(RECIPE_LIMIT, 5)
    assert calls[0]["conn"] is not None


def test_evaluate_misses_when_no_title_clears_the_threshold(monkeypatch):
    monkeypatch.setattr(
        recall_module,
        "retrieve",
        lambda query, **kwargs: [recipe("ayam:2", "Ayam Goreng")],
    )

    result = evaluate(object(), ["Sate Kambing"])

    assert result["production"]["hits"] == 0
    assert result["spec"]["hits"] == 0
    assert result["spec"]["hit_rate"] == 0.0
    assert result["results"][0]["spec"]["relevant"] == []


def test_threshold_is_a_parameter_not_a_constant(monkeypatch):
    monkeypatch.setattr(
        recall_module,
        "retrieve",
        lambda query, **kwargs: [recipe("ayam:2", "Ayam Goreng")],
    )

    loose = evaluate(object(), ["Sate Ayam"], jaccard_threshold=0.3)

    assert loose["spec"]["hits"] == 1


def test_three_distinct_relevant_recipe_ids_are_counted(monkeypatch):
    monkeypatch.setattr(
        recall_module,
        "retrieve",
        lambda query, **kwargs: [
            recipe("sapi:1", "Rendang Daging"),
            recipe("sapi:2", "Rendang Padang"),
            recipe("sapi:3", "Rendang Ayam"),
            recipe("ayam:4", "Sate Ayam"),
        ],
    )

    result = evaluate(object(), ["Rendang"])

    assert result["spec"]["queries_with_three_relevant"] == 1
    assert result["spec"]["avg_unique_recipe_ids"] == 4.0
    # Production only sees the first three recipes.
    assert result["production"]["queries_with_three_relevant"] == 1
    assert result["production"]["avg_unique_recipe_ids"] == 3.0


def test_production_and_spec_summaries_slice_the_same_ranking(monkeypatch):
    hits_past_third = [
        recipe("ayam:2", "Ayam Goreng"),
        recipe("ayam:3", "Sate Ayam"),
        recipe("sapi:1", "Rendang Daging"),
        recipe("sapi:2", "Rendang Padang"),
        recipe("sapi:3", "Rendang Ayam"),
    ]
    monkeypatch.setattr(
        recall_module, "retrieve", lambda query, **kwargs: hits_past_third
    )

    result = evaluate(object(), ["Rendang"])

    assert result["production"]["hits"] == 1
    assert result["production"]["queries_with_three_relevant"] == 0
    assert result["spec"]["hits"] == 1
    assert result["spec"]["queries_with_three_relevant"] == 1
    assert result["production"]["avg_unique_recipe_ids"] == 3.0
    assert result["spec"]["avg_unique_recipe_ids"] == 5.0


def test_top_k_and_weights_are_forwarded_to_retrieve(monkeypatch):
    seen = {}

    def fake_retrieve(query, **kwargs):
        seen.update(kwargs)
        return []

    monkeypatch.setattr(recall_module, "retrieve", fake_retrieve)

    result = evaluate(
        object(),
        ["Rendang"],
        spec_top_k=4,
        vector_weight=0.7,
        lexical_weight=0.3,
    )

    assert seen["limit"] == 4
    assert seen["vector_weight"] == 0.7
    assert seen["lexical_weight"] == 0.3
    assert result["top_k"] == {"production": RECIPE_LIMIT, "spec": 4}


def test_production_k_is_not_a_caller_parameter():
    """Production k is always RECIPE_LIMIT; only the spec comparator moves."""
    with pytest.raises(TypeError):
        evaluate(object(), [], top_k=5)


def test_non_positive_spec_top_k_is_rejected():
    with pytest.raises(ValueError):
        evaluate(object(), [], spec_top_k=0)


def test_duplicate_recipe_ids_are_not_double_counted(monkeypatch):
    monkeypatch.setattr(
        recall_module,
        "retrieve",
        lambda query, **kwargs: [
            recipe("sapi:1", "Rendang Daging"),
            recipe("sapi:1", "Rendang Daging"),
        ],
    )

    result = evaluate(object(), ["Rendang"])

    assert result["production"]["avg_unique_recipe_ids"] == 1.0
    assert result["spec"]["avg_unique_recipe_ids"] == 1.0
    assert result["spec"]["queries_with_three_relevant"] == 0


def test_empty_query_list_returns_zeroed_summary_without_dividing_by_zero():
    zeroed = {
        "hits": 0,
        "hit_rate": 0.0,
        "avg_unique_recipe_ids": 0.0,
        "queries_with_three_relevant": 0,
    }

    result = evaluate(object(), [])

    assert result == {
        "queries": 0,
        "top_k": {"production": RECIPE_LIMIT, "spec": 5},
        "production": zeroed,
        "spec": zeroed,
        "results": [],
    }


# --- one source for the split ----------------------------------------------


def test_split_constants_are_the_loader_objects_not_copies():
    """Identity, not equality: a second `0.05` literal is equal but not the same.

    The loader owns the split (`ingest.load.SEED`, `ingest.load.HELDOUT_FRACTION`)
    and its guards reject any other value. If the evaluator writes the number
    again, the two can drift and the recall number describes a different split
    than the index was built from.
    """
    assert recall_module.SEED is ingest_load.SEED
    assert recall_module.HELDOUT_FRACTION is ingest_load.HELDOUT_FRACTION


def test_select_queries_asks_the_split_for_the_loader_values_by_default(
    monkeypatch,
):
    """Both splits are asked for the loader's own seed and fraction.

    The loader split and the eval split are resolved when the call runs, so the
    defaults must be the loader's objects; a hardcoded copy (even one that
    compares equal) is a second source that can drift.
    """
    seen: list[dict[str, object]] = []

    def fake_split(rows, token_len, **kwargs):
        seen.append(kwargs)
        return [], [], {}

    monkeypatch.setattr(recall_module, "split_heldout", fake_split)

    with pytest.raises(ValueError, match="hanya 0 tersedia"):
        select_queries([], limit=1)

    assert len(seen) == 2
    for kwargs in seen:
        assert kwargs["seed"] is ingest_load.SEED
        assert kwargs["fraction"] is ingest_load.HELDOUT_FRACTION


# --- deterministic held-out query selection --------------------------------


def corpus():
    """Synthetic rows whose titles are unique token sets, not near-duplicates.

    Every title carries tokens no other row shares, so no two rows are the same
    title once tokens are compared; that keeps the sample size predictable. The
    number offset keeps the two categories apart too.
    """
    return rows(
        *[
            (
                category,
                number,
                f"Masakan {category.title()} {offset + number} "
                f"Varian{offset + number} Daerah{offset + number}",
            )
            for offset, category in ((0, "ayam"), (200, "sapi"))
            for number in range(1, 201)
        ]
    )


def test_select_queries_takes_held_out_titles_only():
    data = corpus()
    _, heldout, _ = split_heldout(data, word_token_len, seed=42)
    heldout_titles = {normalize_title(row["title"]) for row in heldout}
    index_titles = {normalize_title(row["title"]) for row in data} - heldout_titles

    queries = select_queries(data, limit=6)

    assert len(queries) == min(6, len(heldout_titles))
    assert len(queries) > 0
    assert len({normalize_title(query) for query in queries}) == len(queries)
    assert all(normalize_title(query) in heldout_titles for query in queries)
    assert all(normalize_title(query) not in index_titles for query in queries)


def test_select_queries_is_deterministic_for_a_seed():
    data = corpus()

    first = select_queries(data, limit=8, seed=42)
    second = select_queries(data, limit=8, seed=42)

    assert first == second


def test_select_queries_respects_limit_and_category():
    data = corpus()

    only_sapi = select_queries(data, limit=5, category="sapi")

    assert 0 < len(only_sapi) <= 5
    sapi_titles = {normalize_title(row["title"]) for row in data if row["category"] == "sapi"}
    assert all(normalize_title(query) in sapi_titles for query in only_sapi)


def test_select_queries_spreads_across_categories():
    queries = select_queries(corpus(), limit=4)

    categories = [query.split()[1].lower() for query in queries]
    assert categories[:2] == ["ayam", "sapi"]


def test_select_queries_raises_when_the_corpus_has_no_heldout_titles():
    with pytest.raises(ValueError, match="hanya 0 tersedia"):
        select_queries([], limit=5)


def test_select_queries_with_zero_limit_returns_nothing():
    assert select_queries([], limit=0) == []


def test_select_queries_raises_when_fewer_candidates_than_asked(monkeypatch):
    data = corpus()
    _, heldout, _ = split_heldout(data, word_token_len, seed=42)
    available = len({normalize_title(row["title"]) for row in heldout})

    with pytest.raises(ValueError) as excinfo:
        select_queries(data, limit=available + 5)

    message = str(excinfo.value)
    assert f"butuh {available + 5}" in message
    assert f"hanya {available} tersedia" in message


def test_seed_42_never_selects_a_title_the_index_contains():
    data = corpus()
    index_rows, _, _ = split_heldout(data, word_token_len, seed=42)
    index_titles = {normalize_title(row["title"]) for row in index_rows}

    queries = select_queries(data, limit=8, seed=42)

    assert len(queries) == 8
    assert all(normalize_title(query) not in index_titles for query in queries)


def _forced_split(monkeypatch, by_seed):
    """Patch `split_heldout` with one answer per seed, recording the seeds asked.

    A patch that ignores `kwargs['seed']` returns the same split for the eval
    seed and the ingest seed, so it cannot tell them apart — the exact confusion
    that let the collision filter look correct while testing nothing.
    """
    calls = []

    def fake_split(*args, **kwargs):
        seed = kwargs.get("seed", args[2] if len(args) > 2 else ingest_load.SEED)
        calls.append(seed)
        index_rows, heldout_rows = by_seed[seed]
        return index_rows, heldout_rows, {}

    monkeypatch.setattr(recall_module, "split_heldout", fake_split)
    return calls


def test_colliding_seed_drops_the_title_the_index_already_has(monkeypatch):
    shared = title(recipe_id="ayam:1", category="ayam", title="Ayam Bakar")
    clean = title(recipe_id="sapi:9", category="sapi", title="Rendang Sapi")
    calls = _forced_split(
        monkeypatch,
        {
            ingest_load.SEED: ([shared], [clean]),  # what the database indexed
            43: ([], [shared, clean]),  # eval sample for `--seed 43`
        },
    )

    queries = select_queries([shared, clean], limit=1, seed=43)

    assert queries == ["Rendang Sapi"]
    assert normalize_title(queries[0]) != normalize_title(shared["title"])
    # The eval seed chooses the sample; the ingest seed decides collisions.
    assert calls == [ingest_load.SEED, 43]


def test_collision_uses_token_set_so_word_order_does_not_hide_the_leak(monkeypatch):
    """The index holds "Bakar Ayam"; the held-out candidate is "Ayam Bakar".

    Relevance is Jaccard over token sets, so those two are the same query and
    retrieval would score 1.0 by matching the indexed recipe. A key built from
    the normalised string misses it; a key built from the token set does not.
    """
    indexed = title(recipe_id="ayam:1", category="ayam", title="Bakar Ayam")
    clean = title(recipe_id="sapi:9", category="sapi", title="Rendang Sapi")
    reordered = title(recipe_id="ayam:2", category="ayam", title="Ayam Bakar")
    _forced_split(
        monkeypatch,
        {ingest_load.SEED: ([indexed], []), 43: ([], [reordered, clean])},
    )

    queries = select_queries([indexed, reordered, clean], limit=1, seed=43)

    assert queries == ["Rendang Sapi"]


def test_same_seed_keeps_a_heldout_title_that_shares_tokens_with_the_index(
    monkeypatch,
):
    """Indexed "Ayam Bakar Pedas" and held-out "Ayam Bakar" on the same seed.

    Jaccard is 2/3, which is a hit, but the titles are not the same title: the
    held-out recipe is a legitimate recall target, not a leak of an indexed one.
    Only an exact token-set collision is a leak.
    """
    indexed = title(recipe_id="ayam:1", category="ayam", title="Ayam Bakar Pedas")
    candidate = title(recipe_id="ayam:2", category="ayam", title="Ayam Bakar")
    _forced_split(monkeypatch, {ingest_load.SEED: ([indexed], [candidate])})

    assert jaccard(candidate["title"], indexed["title"]) == pytest.approx(2 / 3)
    assert jaccard(candidate["title"], indexed["title"]) >= DEFAULT_JACCARD

    queries = select_queries([indexed, candidate], limit=1)

    assert queries == ["Ayam Bakar"]


def test_evaluate_counts_a_hit_against_a_near_duplicate_indexed_title(monkeypatch):
    """The kept query can score a hit through the production path."""
    monkeypatch.setattr(
        recall_module,
        "retrieve",
        lambda query, **kwargs: [recipe("ayam:1", "Ayam Bakar Pedas")],
    )

    result = evaluate(object(), ["Ayam Bakar"])

    assert result["production"]["hit_rate"] == 1.0
    assert result["spec"]["hit_rate"] == 1.0
    assert result["results"][0]["production"]["hit"] is True


def test_partial_token_overlap_keeps_the_candidate(monkeypatch):
    """Different titles are not duplicates, even at 2/5 shared tokens."""
    indexed = title(
        recipe_id="ayam:1",
        category="ayam",
        title="Ayam Bakar Pedas Lombok Khas",
    )
    candidate = title(recipe_id="ayam:2", category="ayam", title="Ayam Bakar")
    clean = title(recipe_id="sapi:9", category="sapi", title="Rendang Sapi")
    _forced_split(
        monkeypatch,
        {ingest_load.SEED: ([indexed], []), 43: ([], [candidate, clean])},
    )

    assert jaccard(candidate["title"], indexed["title"]) == pytest.approx(0.4)

    queries = select_queries([indexed, candidate, clean], limit=2, seed=43)

    assert queries == ["Ayam Bakar", "Rendang Sapi"]


def test_reordered_duplicate_is_not_selected_twice(monkeypatch):
    """Two held-out rows whose tokens are the same but in a different order."""
    first = title(recipe_id="ayam:1", category="ayam", title="Ayam Bakar")
    second = title(recipe_id="sapi:2", category="sapi", title="Bakar Ayam")
    clean = title(recipe_id="sapi:9", category="sapi", title="Rendang Sapi")
    _forced_split(
        monkeypatch,
        {ingest_load.SEED: ([], []), 43: ([], [first, second, clean])},
    )

    queries = select_queries([first, second, clean], limit=2, seed=43)

    assert queries == ["Ayam Bakar", "Rendang Sapi"]


def test_colliding_seed_fails_loudly_when_every_candidate_is_indexed(monkeypatch):
    shared = title(recipe_id="ayam:1", category="ayam", title="Ayam Bakar")
    _forced_split(
        monkeypatch,
        {ingest_load.SEED: ([shared], []), 43: ([], [shared])},
    )

    with pytest.raises(ValueError) as excinfo:
        select_queries([shared], limit=1, seed=43)

    message = str(excinfo.value)
    assert "butuh 1" in message
    assert "hanya 0 tersedia" in message


def test_eval_seed_43_finds_no_usable_title_once_the_ingest_split_is_respected():
    """Real splits, no patch: seed 43 holds out titles seed 42 already indexed."""
    data = corpus()
    indexed_42, _, _ = split_heldout(data, word_token_len, seed=ingest_load.SEED)
    _, heldout_43, _ = split_heldout(data, word_token_len, seed=43)
    indexed_titles = {normalize_title(row["title"]) for row in indexed_42}
    usable = [
        row
        for row in heldout_43
        if normalize_title(row["title"]) not in indexed_titles
    ]
    assert usable == [], "fixture guard: every seed-43 title must be indexed at 42"

    with pytest.raises(ValueError, match="hanya 0 tersedia"):
        select_queries(data, limit=1, seed=43)


def test_index_seed_default_is_read_from_ingest_load_at_call_time(monkeypatch):
    """The default index seed is `ingest.load.SEED`, not a copy frozen at import.

    The loader owns the seed it built the index with. Patching it to 7 and
    leaving `index_seed` unset must make the collision filter read the seed-7
    index side; a module constant would still ask for split 42 and keep
    "Ayam Bakar", a title that index already contains.
    """
    shared = title(recipe_id="ayam:1", category="ayam", title="Ayam Bakar")
    clean = title(recipe_id="sapi:9", category="sapi", title="Rendang Sapi")
    monkeypatch.setattr(ingest_load, "SEED", 7)
    calls = _forced_split(
        monkeypatch,
        {
            7: ([shared], []),  # index the loader actually built
            42: ([], [shared, clean]),  # the stale seed: nothing indexed
            43: ([], [shared, clean]),  # eval sample
        },
    )

    queries = select_queries([shared, clean], limit=1, seed=43)

    assert calls == [7, 43]
    assert queries == ["Rendang Sapi"]


# --- CLI wiring -------------------------------------------------------------


def test_main_forwards_the_hit_threshold_and_still_uses_one_cli_option(monkeypatch):
    """`--jaccard-threshold` is the only relevance threshold, and it is a hit rule.

    The sample filter compares exact token sets, so it takes no threshold; the
    CLI keeps one option and hands that value to `evaluate` alone.
    """
    seen: dict[str, dict[str, object]] = {}

    class FakeConnection:
        closed = False

        def close(self):
            self.closed = True

    conn = FakeConnection()

    def fake_select(rows, **kwargs):
        seen["select"] = kwargs
        return ["Rendang Daging"]

    def fake_evaluate(connection, queries, **kwargs):
        seen["evaluate"] = kwargs
        return {"queries": len(queries)}

    monkeypatch.setattr(recall_module, "iter_recipes", lambda data_dir: [])
    monkeypatch.setattr(recall_module, "select_queries", fake_select)
    monkeypatch.setattr(recall_module, "evaluate", fake_evaluate)
    monkeypatch.setattr(recall_module.db, "connect", lambda: conn)

    assert main(["--limit", "1", "--jaccard-threshold", "0.8"]) == 0

    assert seen["evaluate"]["jaccard_threshold"] == 0.8
    assert "jaccard_threshold" not in seen["select"]
    assert conn.closed is True

