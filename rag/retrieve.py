"""Retrieval seam: hybrid vector+title scoring -> 3 recipes with all chunks.

ADR 0002/OPEN-7: a chunk's rank is `VECTOR_WEIGHT * cosine + LEXICAL_WEIGHT *
trigram(title)` computed in one SQL statement, because pure vector retrieval
scored 0.167 hit-rate@5 on held-out titles while trigram catches spelling and
dish-name variants the multilingual embedding misses.

Spec A5: chunk hits are grouped per `recipe_id` and the three best recipes are
returned with every chunk they own, so ingredients and steps travel together.
The hybrid score orders the recipes too (reviewer finding, 24 Nov): ranking by
cosine distance alone let a chunk with a worse title match win, so the best
chunk `score` per recipe is the first sort key, `distance` the second, and
`first_seen` the last. `loves` and `source_url` are provenance, never ranking
signals.

`retrieve(query, recipe_id=…)` serves follow-up questions (A12): the last recipe
is fetched by id, without embedding the query or rewriting it.

Retrieval runs only on a finished index: `embed.ensure_embedded` is checked at
the entry point, before the `recipe_id` / similarity branch, so a partial
`python -m rag.embed` run fails loudly instead of answering from a subset of the
collection. The `recipe_id` path and the similarity fallback are both gated.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Any, Iterable

from ingest.chunk import normalize_title

from . import db, embed

CHUNK_LIMIT = 12
RECIPE_LIMIT = 3
CHUNK_TYPE_ORDER = {"bahan": 0, "langkah": 1, "lengkap": 2}

# ADR 0002 initial weights. `evals.recall.evaluate` forwards its own weights
# through `retrieve`, so tuning changes one argument, not the SQL by hand.
VECTOR_WEIGHT = 0.5
LEXICAL_WEIGHT = 0.5

_BASE_COLUMNS = (
    "recipe_id",
    "category",
    "title",
    "chunk_type",
    "content",
    "source_url",
    "loves",
)
_SEARCH_COLUMNS = _BASE_COLUMNS + ("distance", "vector_score", "lexical_score", "score")
_RECIPE_COLUMNS = _BASE_COLUMNS


def _weight_literal(value: float) -> str:
    """A finite weight as a SQL literal.

    Weights are constants, not user text, so they are interpolated instead of
    bound: the statement keeps exactly three bind parameters (vector, query,
    limit), and `float()` is the gate that stops a non-number reaching the SQL.
    """
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"bobot harus berupa angka berhingga, bukan {value!r}")
    return f"{number:.6g}"


def _search_sql(vector_weight: float, lexical_weight: float) -> str:
    vector = _weight_literal(vector_weight)
    lexical = _weight_literal(lexical_weight)
    return f"""
SELECT recipe_id, category, title, chunk_type, content, source_url, loves,
       distance,
       1 - distance AS vector_score,
       lexical_score,
       {vector} * (1 - distance) + {lexical} * lexical_score AS score
FROM (
    SELECT recipe_id, category, title, chunk_type, content, source_url, loves,
           embedding <=> %s::vector AS distance,
           similarity(title, %s::text) AS lexical_score
    FROM chunks
    WHERE embedding IS NOT NULL
) AS candidates
ORDER BY score DESC, distance ASC, recipe_id ASC, chunk_type ASC
LIMIT %s
"""


SEARCH_SQL = _search_sql(VECTOR_WEIGHT, LEXICAL_WEIGHT)

RECIPE_SQL = """
SELECT recipe_id, category, title, chunk_type, content, source_url, loves
FROM chunks
WHERE recipe_id = ANY(%s)
ORDER BY recipe_id,
         CASE chunk_type WHEN 'bahan' THEN 0 WHEN 'langkah' THEN 1 ELSE 2 END
"""

_UNSET = object()

_model: Any = _UNSET


@dataclass(frozen=True)
class Chunk:
    chunk_type: str
    content: str
    distance: float | None = None


@dataclass(frozen=True)
class Recipe:
    recipe_id: str
    title: str
    category: str
    source_url: str
    loves: int
    distance: float | None
    chunks: tuple[Chunk, ...]
    score: float | None = None


def retrieve(
    query: str,
    *,
    recipe_id: str | None = None,
    conn: Any = None,
    limit: int = RECIPE_LIMIT,
    vector_weight: float = VECTOR_WEIGHT,
    lexical_weight: float = LEXICAL_WEIGHT,
) -> list[Recipe]:
    """Return up to `limit` recipes for `query`, each with all of its chunks.

    With `recipe_id`, the follow-up path is taken: those chunks are fetched by
    id and no query embedding or similarity search happens. If the id no longer
    exists, retrieval falls back to the similarity path.

    The embedding gate runs before that branch, so both the `recipe_id` path and
    the similarity fallback raise `embed.EmbeddingIncompleteError` while any
    chunk is still without an embedding.
    """
    owns_conn = conn is None
    if owns_conn:
        conn = db.connect()
    try:
        embed.ensure_embedded(conn)
        if recipe_id:
            rows = _fetch_chunks(conn, [recipe_id])
            if rows:
                return _recipes_from_rows(rows, limit=1)

        vector = _embed_query(query)
        hits = _search(
            conn,
            vector,
            query,
            CHUNK_LIMIT,
            vector_weight=vector_weight,
            lexical_weight=lexical_weight,
        )
        top = group_recipes(hits, limit)
        if not top:
            return []
        fetched = _by_recipe(_fetch_chunks(conn, [recipe.recipe_id for recipe in top]))
        return [
            replace(recipe, chunks=fetched.get(recipe.recipe_id, recipe.chunks))
            for recipe in top
        ]
    finally:
        if owns_conn:
            conn.close()


def group_recipes(rows: Iterable[dict[str, Any]], limit: int = RECIPE_LIMIT) -> list[Recipe]:
    """Group chunk rows per recipe, rank by best hybrid score, keep top `limit`.

    The fused vector+trigram `score` decides the recipe order, not only which 12
    chunks enter grouping: a recipe whose best chunk scores higher ranks first
    even when that chunk's cosine distance is larger. `distance` stays on the
    result and is the second sort key, so equal scores fall back to the closer
    vector; `first_seen` (the chunk order the SQL returned) is the last resort.
    `loves` is copied into the result for citation but never read by the sort.

    A19: recipes are deduplicated on the normalized title before the `limit` cut,
    so two `recipe_id`s carrying "Tempe & Tahu Bacem" (tempe:29, tahu:48) cannot
    fill two of the three slots. The representative is whichever duplicate the
    sort already put first — best score, then closest, then earliest — and its
    chunks are left untouched.
    """
    first_seen: dict[str, int] = {}
    best_distance: dict[str, float] = {}
    best_score: dict[str, float] = {}
    grouped: dict[str, list[Chunk]] = {}
    meta: dict[str, dict[str, Any]] = {}

    for position, row in enumerate(rows):
        rid = row["recipe_id"]
        distance = float(row["distance"])
        score = float(row["score"])
        first_seen.setdefault(rid, position)
        meta.setdefault(rid, row)
        best_distance[rid] = min(best_distance.get(rid, distance), distance)
        best_score[rid] = max(best_score.get(rid, score), score)
        grouped.setdefault(rid, []).append(
            Chunk(
                chunk_type=row["chunk_type"],
                content=row["content"],
                distance=distance,
            )
        )

    ranked: list[str] = []
    seen_titles: set[str] = set()
    for rid in sorted(
        best_score,
        key=lambda rid: (-best_score[rid], best_distance[rid], first_seen[rid]),
    ):
        title_key = normalize_title(str(meta[rid]["title"]))
        if title_key in seen_titles:
            continue
        seen_titles.add(title_key)
        ranked.append(rid)
    ranked = ranked[:limit]
    return [
        Recipe(
            recipe_id=rid,
            title=str(meta[rid]["title"]),
            category=str(meta[rid]["category"]),
            source_url=str(meta[rid]["source_url"]),
            loves=int(meta[rid].get("loves") or 0),
            distance=best_distance[rid],
            chunks=tuple(_ordered(grouped[rid])),
            score=best_score[rid],
        )
        for rid in ranked
    ]


def _ordered(chunks: list[Chunk]) -> list[Chunk]:
    return sorted(
        chunks,
        key=lambda chunk: CHUNK_TYPE_ORDER.get(chunk.chunk_type, len(CHUNK_TYPE_ORDER)),
    )


def _recipes_from_rows(rows: list[dict[str, Any]], limit: int) -> list[Recipe]:
    """Build recipes from rows that carry no distance (follow-up path)."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(row["recipe_id"], []).append(row)
    recipes = []
    for rid, items in list(grouped.items())[:limit]:
        meta = items[0]
        recipes.append(
            Recipe(
                recipe_id=rid,
                title=str(meta["title"]),
                category=str(meta["category"]),
                source_url=str(meta["source_url"]),
                loves=int(meta.get("loves") or 0),
                distance=None,
                chunks=tuple(
                    _ordered(
                        [
                            Chunk(
                                chunk_type=item["chunk_type"],
                                content=item["content"],
                            )
                            for item in items
                        ]
                    )
                ),
            )
        )
    return recipes


def _by_recipe(rows: Iterable[dict[str, Any]]) -> dict[str, tuple[Chunk, ...]]:
    grouped: dict[str, list[Chunk]] = {}
    for row in rows:
        grouped.setdefault(row["recipe_id"], []).append(
            Chunk(chunk_type=row["chunk_type"], content=row["content"])
        )
    return {rid: tuple(_ordered(chunks)) for rid, chunks in grouped.items()}


def _embed_query(query: str) -> list[float]:
    global _model
    if _model is _UNSET:
        _model = embed.load_model()
    return embed.embed_texts(_model, [query])[0]


def _search(
    conn: Any,
    vector: list[float],
    query: str,
    limit: int,
    *,
    vector_weight: float = VECTOR_WEIGHT,
    lexical_weight: float = LEXICAL_WEIGHT,
) -> list[dict[str, Any]]:
    """Rank chunks by fused vector/trigram score.

    Bind order is fixed by the statement text: the vector literal, then the
    query text for `similarity(title, …)`, then the limit. Weights are module or
    caller constants and are part of the SQL, never a bind parameter.
    """
    sql = (
        SEARCH_SQL
        if (vector_weight, lexical_weight) == (VECTOR_WEIGHT, LEXICAL_WEIGHT)
        else _search_sql(vector_weight, lexical_weight)
    )
    with conn.cursor() as cursor:
        cursor.execute(sql, (embed.vector_literal(vector), query, limit))
        rows = cursor.fetchall()
    return [_row(row, _SEARCH_COLUMNS) for row in rows]


def _fetch_chunks(conn: Any, recipe_ids: list[str]) -> list[dict[str, Any]]:
    if not recipe_ids:
        return []
    with conn.cursor() as cursor:
        cursor.execute(RECIPE_SQL, (list(recipe_ids),))
        rows = cursor.fetchall()
    return [_row(row, _RECIPE_COLUMNS) for row in rows]


def _row(values: Any, columns: tuple[str, ...]) -> dict[str, Any]:
    return dict(zip(columns, values))
