"""Retrieval seam: 12 chunks by cosine distance -> 3 recipes with all chunks.

Spec A5: chunk hits are grouped per `recipe_id` and the three best recipes are
returned with every chunk they own, so ingredients and steps travel together.
Spec A16: `loves` and `source_url` are provenance, never ranking signals — the
only ordering key is cosine distance (`embedding <=> query`).

`retrieve(query, recipe_id=…)` serves follow-up questions (A12): the last recipe
is fetched by id, without embedding the query or rewriting it.

Retrieval runs only on a finished index: `embed.ensure_embedded` is checked at
the entry point, before the `recipe_id` / similarity branch, so a partial
`python -m rag.embed` run fails loudly instead of answering from a subset of the
collection. The `recipe_id` path and the similarity fallback are both gated.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Iterable

from . import db, embed

CHUNK_LIMIT = 12
RECIPE_LIMIT = 3
CHUNK_TYPE_ORDER = {"bahan": 0, "langkah": 1, "lengkap": 2}

_SEARCH_COLUMNS = (
    "recipe_id",
    "category",
    "title",
    "chunk_type",
    "content",
    "source_url",
    "loves",
    "distance",
)
_RECIPE_COLUMNS = _SEARCH_COLUMNS[:-1]

SEARCH_SQL = f"""
SELECT {", ".join(_SEARCH_COLUMNS[:-1])},
       embedding <=> %s::vector AS distance
FROM chunks
WHERE embedding IS NOT NULL
ORDER BY distance ASC, recipe_id ASC, chunk_type ASC
LIMIT %s
"""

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


def retrieve(
    query: str,
    *,
    recipe_id: str | None = None,
    conn: Any = None,
) -> list[Recipe]:
    """Return up to three recipes for `query`, each with all of its chunks.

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
        hits = _search(conn, vector, CHUNK_LIMIT)
        top = group_recipes(hits, RECIPE_LIMIT)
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
    """Group chunk rows per recipe, rank by best chunk distance, keep top `limit`.

    Ranking uses cosine distance only. `loves` is copied into the result for
    citation but never read by the sort.
    """
    first_seen: dict[str, int] = {}
    best_distance: dict[str, float] = {}
    grouped: dict[str, list[Chunk]] = {}
    meta: dict[str, dict[str, Any]] = {}

    for position, row in enumerate(rows):
        rid = row["recipe_id"]
        distance = float(row["distance"])
        first_seen.setdefault(rid, position)
        meta.setdefault(rid, row)
        best_distance[rid] = min(best_distance.get(rid, distance), distance)
        grouped.setdefault(rid, []).append(
            Chunk(
                chunk_type=row["chunk_type"],
                content=row["content"],
                distance=distance,
            )
        )

    ranked = sorted(best_distance, key=lambda rid: (best_distance[rid], first_seen[rid]))[
        :limit
    ]
    return [
        Recipe(
            recipe_id=rid,
            title=str(meta[rid]["title"]),
            category=str(meta[rid]["category"]),
            source_url=str(meta[rid]["source_url"]),
            loves=int(meta[rid].get("loves") or 0),
            distance=best_distance[rid],
            chunks=tuple(_ordered(grouped[rid])),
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


def _search(conn: Any, vector: list[float], limit: int) -> list[dict[str, Any]]:
    with conn.cursor() as cursor:
        cursor.execute(SEARCH_SQL, (embed.vector_literal(vector), limit))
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
