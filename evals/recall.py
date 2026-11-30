"""Recall@k for the hybrid retriever, measured against held-out recipe titles.

Ad-hoc report generation, not part of the answer path. It answers one question:
for titles the index never saw, how often does retrieval surface a recipe whose
title is the same dish? Relevance is the Jaccard index of normalised title
tokens (`>= jaccard_threshold`), the same definition the OPEN-7 baseline used.

Seams:
  * `evaluate(conn, queries, …) -> dict` is the measurement. It reuses
    `rag.retrieve` through the supplied connection, so the number reflects the
    statement the app actually runs, not a copy of it. One retrieval pass feeds
    two summaries: `production` (the `RECIPE_LIMIT` recipes the app returns, the
    only number that gates A14) and `spec` (recall@5, a comparator, since
    positions four and five never reach the user).
  * `select_queries(rows, …)` picks the sample deterministically through
    `ingest.chunk.split_heldout`; the split is not reimplemented here. Two seeds
    are in play: `seed` chooses the eval sample, while `index_seed` defaults to
    `ingest.load.SEED` — the loader's own seed — and is read when the call runs,
    so the evaluator follows the index that was actually built instead of a copy
    frozen at import. Leak filtering is not the hit rule: a candidate is dropped
    only when its title token set equals an indexed title's token set. An
    indexed title must be absent from the sample, but a different title that
    merely shares tokens is a legitimate recall target; filtering with the hit
    threshold would delete every query that can score and pin hit-rate to zero.

The split constants are the loader's, not the evaluator's: `SEED` and
`HELDOUT_FRACTION` below are aliases of `ingest.load.SEED` and
`ingest.load.HELDOUT_FRACTION` — the same objects, asserted by identity in the
tests — so `ingest.load` is the only place a split value can change. The
loader's `_require_locked_seed` and `_require_locked_fraction` refuse any other
value before touching the database, so there is no index built from a split
this evaluator does not measure.

`--jaccard-threshold` (default `DEFAULT_JACCARD`) is the single relevance
threshold, and it is a hit rule only: `evaluate`/`_measure` read it, while
sampling compares exact title token sets and takes no threshold.

No Kenari and no network: the only external dependency is the caller's database
connection. The CLI takes a data directory and prints one JSON summary; it never
prints a DSN or a credential.

Run: `python -m evals.recall --limit 25 --seed 42` with `PG_DSN` set, after
migration 003 is applied and every chunk is embedded. `--top-k` only moves the
`spec` number; `production` always follows `RECIPE_LIMIT`. `--jaccard-threshold`
moves the hit rule only; the sample is chosen by exact title identity.
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

from db.ingest import load as ingest_load
from db.ingest.chunk import iter_recipes, normalize_title, split_heldout
from db.ingest.load import word_token_len
from rag import db
from rag.retrieve import LEXICAL_WEIGHT, RECIPE_LIMIT, VECTOR_WEIGHT, retrieve

DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"
DEFAULT_LIMIT = 25
DEFAULT_JACCARD = 0.5
DEFAULT_TOP_K = 5

# Aliases, not values: `ingest.load` owns the split, and the ingest guards
# refuse any other seed or fraction. Rewriting either number here would create
# a second source that can drift from the index that was actually built.
SEED = ingest_load.SEED
HELDOUT_FRACTION = ingest_load.HELDOUT_FRACTION


def title_tokens(title: str) -> set[str]:
    """Title as a token set: lowercased, whitespace-collapsed, order-free."""
    return set(normalize_title(title or "").split())


def jaccard(left: str, right: str) -> float:
    """Token overlap in [0, 1]; 0 when either title has no token.

    This is the one relevance formula: `_measure` scores every retrieved title
    with it, and nothing else compares titles by similarity.
    """
    first, second = title_tokens(left), title_tokens(right)
    if not first or not second:
        return 0.0
    return len(first & second) / len(first | second)


def select_queries(
    rows: Iterable[dict[str, Any]],
    *,
    limit: int = DEFAULT_LIMIT,
    seed: int = SEED,
    index_seed: int | None = None,
    fraction: float = HELDOUT_FRACTION,
    category: str | None = None,
) -> list[str]:
    """Up to `limit` held-out titles, one per title token set, spread per category.

    `seed` decides which titles are held out and therefore sampled. `index_seed`
    decides which titles the database indexed, so leak filtering reads the index
    side of *that* split. It defaults to `ingest.load.SEED`, resolved when the
    call runs: the loader owns the seed it built the index with, and a copy
    taken at import would describe an index that may not exist. Both keys are
    token sets, not normalised strings. `fraction` defaults to the loader's
    `HELDOUT_FRACTION` for the same reason: the index and the sample must be cut
    from one split, and the loader refuses any other fraction.

    A candidate is dropped only when its title token set equals an indexed
    title's token set, because a held-out title must be absent from the index.
    That identity is exact on purpose: an indexed "Ayam Bakar Pedas" and a
    held-out "Ayam Bakar" are different dishes, and 2/3 is a valid recall
    target, so reusing the hit threshold here would delete every query that can
    score and pin hit-rate to zero. The threshold belongs to `evaluate` alone.
    When both seeds match, the two sides are disjoint by construction and
    nothing is dropped; with a different eval seed a title can be held out for
    evaluation yet already sit in the index, and such a query is dropped.
    Categories are visited in sorted order, round-robin, which keeps a small
    sample from being all `ayam` just because that file sorts first.

    Duplicates are keyed on the exact token set (order-free, so "Bakar Ayam" and
    "Ayam Bakar" count once); empty titles are dropped. `seen` holds only
    accepted titles, so one rejection never blocks a later candidate.

    Raises `ValueError` naming the shortfall when fewer than `limit` usable
    candidates are left, instead of returning a quietly smaller sample.
    """
    if limit <= 0:
        return []

    index_seed = ingest_load.SEED if index_seed is None else index_seed
    rows = list(rows)
    indexed_rows, _, _ = split_heldout(
        rows, word_token_len, seed=index_seed, fraction=fraction
    )
    _, heldout_rows, _ = split_heldout(
        rows, word_token_len, seed=seed, fraction=fraction
    )
    indexed_tokens = {
        tokens
        for tokens in (frozenset(title_tokens(row["title"])) for row in indexed_rows)
        if tokens
    }

    per_category: dict[str, list[str]] = defaultdict(list)
    seen: set[frozenset[str]] = set()
    for row in heldout_rows:
        if category and row["category"] != category:
            continue
        tokens = frozenset(title_tokens(row["title"]))
        if not tokens or tokens in seen:
            continue
        if tokens in indexed_tokens:
            continue
        seen.add(tokens)
        per_category[row["category"]].append(str(row["title"]).strip())

    available = sum(len(titles) for titles in per_category.values())
    if available < limit:
        raise ValueError(
            f"butuh {limit} judul held-out, hanya {available} tersedia untuk "
            f"seed={seed}, category={category or 'semua'}"
        )

    queues = {name: list(titles) for name, titles in per_category.items()}
    queries: list[str] = []
    while len(queries) < limit:
        progressed = False
        for name in sorted(queues):
            if not queues[name]:
                continue
            queries.append(queues[name].pop(0))
            progressed = True
            if len(queries) == limit:
                break
        if not progressed:
            break
    return queries


def _measure(
    query: str, recipes: list[Any], jaccard_threshold: float
) -> dict[str, Any]:
    """One query at one k: hit, relevant titles, distinct recipe ids."""
    unique_ids: list[str] = []
    relevant: list[dict[str, Any]] = []
    for recipe in recipes:
        recipe_id = str(recipe.recipe_id)
        if recipe_id not in unique_ids:
            unique_ids.append(recipe_id)
        score = jaccard(query, str(recipe.title or ""))
        if score >= jaccard_threshold:
            relevant.append(
                {
                    "recipe_id": recipe_id,
                    "title": str(recipe.title or ""),
                    "jaccard": round(score, 4),
                }
            )
    return {
        "hit": bool(relevant),
        "relevant": relevant,
        "unique_recipe_ids": len(unique_ids),
    }


def _summary(measurements: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(measurements)
    hits = sum(1 for item in measurements if item["hit"])
    return {
        "hits": hits,
        "hit_rate": hits / total if total else 0.0,
        "avg_unique_recipe_ids": (
            sum(item["unique_recipe_ids"] for item in measurements) / total
            if total
            else 0.0
        ),
        "queries_with_three_relevant": sum(
            1
            for item in measurements
            if len({entry["recipe_id"] for entry in item["relevant"]}) >= 3
        ),
    }


def evaluate(
    conn: Any,
    queries: Iterable[str],
    *,
    jaccard_threshold: float = DEFAULT_JACCARD,
    spec_top_k: int = DEFAULT_TOP_K,
    vector_weight: float = VECTOR_WEIGHT,
    lexical_weight: float = LEXICAL_WEIGHT,
) -> dict[str, Any]:
    """Measure hit-rate over `queries` at production k and at the spec comparator.

    Each query goes through `rag.retrieve` with `conn`, so the embedding gate and
    the hybrid statement are exactly the ones the app uses. A retrieved recipe is
    relevant when its stored title (read back from the database row) has
    `jaccard >= jaccard_threshold` against the query title.

    Production k is always `RECIPE_LIMIT`, the number of recipes the app returns,
    and is not a parameter: the headline number must match what a user sees. Only
    `spec_top_k` is caller-controlled, and `spec` is a comparator (recall@5 in
    A14), not the gate. One retrieval pass with `max(RECIPE_LIMIT, spec_top_k)`
    feeds both: the returned ranking is the same prefix, so slicing it per k
    costs no extra query.

    Returns `queries`, `top_k` (both k values), `production` and `spec`
    summaries, and `results` with one dict per query holding the same
    `hit`/`relevant`/`unique_recipe_ids` triple under each summary name.
    """
    query_list = list(queries)
    if spec_top_k <= 0:
        raise ValueError(f"spec_top_k harus > 0, dapat {spec_top_k}")

    fetch_k = max(RECIPE_LIMIT, spec_top_k)
    results: list[dict[str, Any]] = []
    production: list[dict[str, Any]] = []
    spec: list[dict[str, Any]] = []

    for query in query_list:
        recipes = retrieve(
            query,
            conn=conn,
            limit=fetch_k,
            vector_weight=vector_weight,
            lexical_weight=lexical_weight,
        )
        at_production = _measure(query, recipes[:RECIPE_LIMIT], jaccard_threshold)
        at_spec = _measure(query, recipes[:spec_top_k], jaccard_threshold)
        production.append(at_production)
        spec.append(at_spec)
        results.append(
            {"query": query, "production": at_production, "spec": at_spec}
        )

    return {
        "queries": len(query_list),
        "top_k": {"production": RECIPE_LIMIT, "spec": spec_top_k},
        "production": _summary(production),
        "spec": _summary(spec),
        "results": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Ukur recall hibrida pada judul held-out: angka produksi "
            f"(RECIPE_LIMIT={RECIPE_LIMIT}) dan angka spec (--top-k, default "
            f"{DEFAULT_TOP_K})."
        )
    )
    parser.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--category", default=None)
    parser.add_argument(
        "--jaccard-threshold",
        type=float,
        default=DEFAULT_JACCARD,
        help=(
            "satu-satunya ambang relevansi, dipakai sebagai aturan hit di "
            "evaluate; pemilihan sampel memakai identitas judul exact, bukan "
            f"ambang ini (default {DEFAULT_JACCARD})"
        ),
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=DEFAULT_TOP_K,
        help=(
            "k untuk ringkasan `spec` (default 5, pembanding A14); ringkasan "
            "`production` selalu memakai RECIPE_LIMIT"
        ),
    )
    args = parser.parse_args(argv)

    try:
        queries = select_queries(
            iter_recipes(args.data_dir),
            limit=args.limit,
            seed=args.seed,
            category=args.category,
        )
    except ValueError as exc:
        print(f"recall: {exc}")
        return 2
    if not queries:
        print(
            "recall: tidak ada judul held-out untuk dipilih. Periksa --data-dir, "
            "--category, dan --limit."
        )
        return 2

    conn = None
    try:
        conn = db.connect()
        result = evaluate(
            conn,
            queries,
            jaccard_threshold=args.jaccard_threshold,
            spec_top_k=args.top_k,
        )
    except db.DatabaseError as exc:
        print(f"recall: {exc}")
        return 3
    except Exception as exc:  # incomplete index reports its own actionable text
        print(f"recall: {exc}")
        return 4
    finally:
        if conn is not None:
            conn.close()

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover - operator entry point
    raise SystemExit(main())
