from __future__ import annotations

import math
import os
import sys
import threading
from dataclasses import dataclass, replace
from typing import Any, Iterable

from db.ingest.chunk import normalize_title

from . import db, embed, sqlite_store

CHUNK_LIMIT = 12
RECIPE_LIMIT = 3
CHUNK_TYPE_ORDER = {"bahan": 0, "langkah": 1, "lengkap": 2}

# One cap per candidate index: vector stays under 700 (~30k rows; at 800 the planner trades HNSW
# for a parallel seq scan). Trigram caps a similarity floor, not a row limit (`ayam` matched 984).
VECTOR_CANDIDATES = 600
TRIGRAM_CANDIDATES = 600

# The most ids the two branches can hand to the scored statement; `_search` refuses
# anything larger, so an id list that slipped past the caps cannot reach SQL text.
MAX_CANDIDATES = VECTOR_CANDIDATES + TRIGRAM_CANDIDATES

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
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"bobot harus berupa angka berhingga, bukan {value!r}")
    if number < 0:
        raise ValueError(f"bobot tidak boleh negatif, bukan {value!r}")
    return f"{number:.6g}"


def _sql_weights(
    vector_weight: float, lexical_weight: float
) -> tuple[float, float]:
    return (
        float(_weight_literal(vector_weight)),
        float(_weight_literal(lexical_weight)),
    )


def _search_sql(
    vector_weight: float, lexical_weight: float, *, candidates: bool = True
) -> str:
    vector = _weight_literal(vector_weight)
    lexical = _weight_literal(lexical_weight)
    id_filter = "      AND id = ANY(ARRAY[{ids}]::bigint[])\n" if candidates else ""
    return f"""
SELECT recipe_id, category, title, chunk_type, content, source_url, loves,
       distance,
       1 - distance AS vector_score,
       lexical_score,
       {vector} * (1 - distance) + {lexical} * lexical_score AS score
FROM (
    SELECT recipe_id, category, title, chunk_type, content, source_url, loves,
           embedding_qwen <=> %s::vector AS distance,
           similarity(title, %s::text) AS lexical_score
    FROM chunks
    WHERE embedding_qwen IS NOT NULL
{id_filter}) AS candidates
ORDER BY score DESC, distance ASC, recipe_id ASC, chunk_type ASC
LIMIT %s
"""


def _candidate_sql() -> str:
    return f"""
WITH nearest AS (
    SELECT id, embedding_qwen <=> %s::vector AS distance
    FROM chunks
    ORDER BY distance
    LIMIT {VECTOR_CANDIDATES}
),
lexical AS (
    SELECT id, similarity(title, %s::text) AS title_similarity
    FROM chunks
    WHERE title %% %s::text
    ORDER BY title_similarity DESC, id ASC
    LIMIT {TRIGRAM_CANDIDATES}
)
SELECT candidate.id,
       cut.nearest_count,
       cut.similarity_cut
FROM (
    SELECT id FROM nearest
    UNION
    SELECT id FROM lexical
) AS candidate
CROSS JOIN (
    SELECT (SELECT count(*) FROM nearest) AS nearest_count,
           CASE
               WHEN (SELECT count(*) FROM lexical) >= {TRIGRAM_CANDIDATES}
               THEN (SELECT min(title_similarity) FROM lexical)
               ELSE current_setting('pg_trgm.similarity_threshold')::float8
           END AS similarity_cut
) AS cut
"""


SEARCH_SQL = _search_sql(VECTOR_WEIGHT, LEXICAL_WEIGHT)
# The pre-refactor statement over every embedded chunk; `_search` falls back to
# it when the candidates cannot be proven to hold the top twelve, so the winner never changes.
FULL_SEARCH_SQL = _search_sql(VECTOR_WEIGHT, LEXICAL_WEIGHT, candidates=False)
CANDIDATE_SQL = _candidate_sql()

# `hnsw.ef_search` caps the rows an index scan may return; below the LIMIT the candidate set
# would silently shrink. Widening scope and restore live in `_candidates`/`_restore_statement`.
_EF_SEARCH_RESET_SQL = "RESET hnsw.ef_search"
# `SHOW` in function form plus the setting's real source; both are NULL while the
# backend has not loaded pgvector: the parameter is unknown, not "never set here".
_EF_SEARCH_READ_SQL = """
SELECT current_setting('hnsw.ef_search', true),
       (SELECT source FROM pg_settings WHERE name = 'hnsw.ef_search')
"""
# psycopg.pq.TransactionStatus values, read from libpq's local status, not a SQL
# probe: a failed transaction rejects every statement, including the one asking.
_IDLE = 0
_INERROR = 3

# The exact half of the guard: any non-candidate inside the distance band that could still beat
# the twelfth? No index answers a cosine range scan; ~0.08 s vs the ~0.21 s full statement.
_RISK_SQL = """
SELECT EXISTS (
    SELECT 1
    FROM chunks
    WHERE id <> ALL(%s::bigint[])
      AND embedding_qwen IS NOT NULL
      AND embedding_qwen <=> %s::vector <= %s
)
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
_model_lock = threading.Lock()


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
    extra_queries: Iterable[str] | None = None,
) -> list[Recipe]:
    if conn is None and sqlite_store.is_active():
        return _retrieve_sqlite(
            query,
            recipe_id=recipe_id,
            limit=limit,
            vector_weight=vector_weight,
            lexical_weight=lexical_weight,
            extra_queries=extra_queries,
        )
    if conn is None:
        with db.borrow_connection() as shared:
            return retrieve(
                query,
                recipe_id=recipe_id,
                conn=shared,
                limit=limit,
                vector_weight=vector_weight,
                lexical_weight=lexical_weight,
                extra_queries=extra_queries,
            )

    embed.ensure_embedded(conn)
    if recipe_id:
        rows = _fetch_chunks(conn, [recipe_id])
        if rows:
            return _recipes_from_rows(rows, limit=1)

    extra = [item.strip() for item in (extra_queries or ()) if item and item.strip()]
    if extra:
        top = _search_many(
            conn,
            [*extra, query],
            limit,
            vector_weight=vector_weight,
            lexical_weight=lexical_weight,
        )
    else:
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


def _retrieve_sqlite(
    query: str,
    *,
    recipe_id: str | None,
    limit: int,
    vector_weight: float,
    lexical_weight: float,
    extra_queries: Iterable[str] | None,
) -> list[Recipe]:
    sconn = sqlite_store.connect()
    try:
        if recipe_id:
            rows = _sqlite_fetch_chunks(sconn, [recipe_id])
            if rows:
                return _recipes_from_rows(rows, limit=1)
        extra = [item.strip() for item in (extra_queries or ()) if item and item.strip()]
        if extra:
            queries = [*extra, query]
            vectors = _embed_queries(queries)
            ranked = [
                group_recipes(
                    _sqlite_search(
                        sconn,
                        vec,
                        q,
                        CHUNK_LIMIT,
                        vector_weight=vector_weight,
                        lexical_weight=lexical_weight,
                    ),
                    limit,
                )
                for q, vec in zip(queries, vectors)
            ]
            top = _interleave(ranked, limit)
        else:
            vector = _embed_query(query)
            hits = _sqlite_search(
                sconn,
                vector,
                query,
                CHUNK_LIMIT,
                vector_weight=vector_weight,
                lexical_weight=lexical_weight,
            )
            top = group_recipes(hits, limit)
        if not top:
            return []
        fetched = _by_recipe(_sqlite_fetch_chunks(sconn, [r.recipe_id for r in top]))
        return [
            replace(recipe, chunks=fetched.get(recipe.recipe_id, recipe.chunks))
            for recipe in top
        ]
    finally:
        sconn.close()


def _sqlite_search(
    sconn: Any,
    vector: list[float],
    query: str,
    limit: int,
    *,
    vector_weight: float,
    lexical_weight: float,
) -> list[dict[str, Any]]:
    pool = max(limit * 4, 40)
    vec_rows = sqlite_store.search_vector(sconn, vector, pool) if vector_weight > 0 else []
    fts_rows = sqlite_store.search_fts(sconn, query, pool) if lexical_weight > 0 else []
    scores: dict[tuple[str, str, int], float] = {}
    distances: dict[tuple[str, str, int], float] = {}
    meta: dict[tuple[str, str, int], tuple[Any, ...]] = {}
    for idx, row in enumerate(vec_rows):
        key = (row[0], row[3], hash(row[4]))
        scores[key] = scores.get(key, 0.0) + vector_weight / (60 + idx + 1)
        distances[key] = float(row[7])
        meta.setdefault(key, row)
    for idx, row in enumerate(fts_rows):
        key = (row[0], row[3], hash(row[4]))
        scores[key] = scores.get(key, 0.0) + lexical_weight / (60 + idx + 1)
        distances.setdefault(key, 1.0)
        meta.setdefault(key, row)
    ranked_keys = sorted(scores, key=lambda k: (-scores[k], distances[k]))[:limit]
    return [
        {
            "recipe_id": meta[k][0],
            "category": meta[k][1],
            "title": meta[k][2],
            "chunk_type": meta[k][3],
            "content": meta[k][4],
            "source_url": meta[k][5],
            "loves": meta[k][6],
            "distance": distances[k],
            "score": scores[k],
        }
        for k in ranked_keys
    ]


def _sqlite_fetch_chunks(sconn: Any, recipe_ids: list[str]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for rid in recipe_ids:
        for r in sqlite_store.fetch_recipe(sconn, rid):
            rows.append(
                {
                    "recipe_id": r[0],
                    "category": r[1],
                    "title": r[2],
                    "chunk_type": r[3],
                    "content": r[4],
                    "source_url": r[5],
                    "loves": r[6],
                }
            )
    return rows


def _search_many(
    conn: Any,
    queries: list[str],
    limit: int,
    *,
    vector_weight: float,
    lexical_weight: float,
) -> list[Recipe]:
    """Search each query separately, then take the best recipe of each in turn."""
    vectors = _embed_queries(queries)
    ranked = [
        group_recipes(
            _search(
                conn,
                vector,
                query,
                CHUNK_LIMIT,
                vector_weight=vector_weight,
                lexical_weight=lexical_weight,
            ),
            limit,
        )
        for query, vector in zip(queries, vectors)
    ]
    return _interleave(ranked, limit)


def _interleave(ranked: list[list[Recipe]], limit: int) -> list[Recipe]:
    """Round-robin over per-query rankings, skipping a recipe or title already taken."""
    picked: list[Recipe] = []
    seen_ids: set[str] = set()
    seen_titles: set[str] = set()
    depth = max((len(recipes) for recipes in ranked), default=0)
    for rank in range(depth):
        for recipes in ranked:
            if rank >= len(recipes):
                continue
            recipe = recipes[rank]
            title = normalize_title(recipe.title)
            if recipe.recipe_id in seen_ids or title in seen_titles:
                continue
            seen_ids.add(recipe.recipe_id)
            seen_titles.add(title)
            picked.append(recipe)
            if len(picked) == limit:
                return picked
    return picked


def group_recipes(rows: Iterable[dict[str, Any]], limit: int = RECIPE_LIMIT) -> list[Recipe]:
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


def _warmup_enabled(modules: Any = None) -> bool:
    """True only when the operator opted in and this is not a test run.

    `modules` defaults to `sys.modules` and is a parameter so a test can hand in
    its own mapping instead of mutating the interpreter's import table.
    """
    return (
        (os.getenv("PROJECT_NLP_WARM_EMBEDDINGS") or "").strip() == "1"
        and "pytest" not in (sys.modules if modules is None else modules)
    )


def _get_model() -> Any:
    global _model
    if _model is _UNSET:
        with _model_lock:
            if _model is _UNSET:
                _model = embed.load_model()
    return _model


def warm_up() -> None:
    _get_model()


def _embed_query(query: str) -> list[float]:
    return embed.embed_texts(_get_model(), [query])[0]


def _embed_queries(queries: list[str]) -> list[list[float]]:
    """All queries in one `/embeddings` request, vectors in input order."""
    return embed.embed_texts(_get_model(), queries)


def _search(
    conn: Any,
    vector: list[float],
    query: str,
    limit: int,
    *,
    vector_weight: float = VECTOR_WEIGHT,
    lexical_weight: float = LEXICAL_WEIGHT,
) -> list[dict[str, Any]]:
    vector_weight, lexical_weight = _sql_weights(vector_weight, lexical_weight)
    default_weights = (vector_weight, lexical_weight) == (VECTOR_WEIGHT, LEXICAL_WEIGHT)
    sql = (
        (SEARCH_SQL, FULL_SEARCH_SQL)
        if default_weights
        else (
            _search_sql(vector_weight, lexical_weight),
            _search_sql(vector_weight, lexical_weight, candidates=False),
        )
    )
    vector_literal = embed.vector_literal(vector)
    candidate_ids, nearest_count, similarity_cut = _candidates(
        conn, vector_literal, query
    )
    if len(candidate_ids) > MAX_CANDIDATES:
        raise RuntimeError(
            f"kandidat {len(candidate_ids)} melebihi batas {MAX_CANDIDATES} "
            f"(VECTOR_CANDIDATES={VECTOR_CANDIDATES}, "
            f"TRIGRAM_CANDIDATES={TRIGRAM_CANDIDATES}); periksa CANDIDATE_SQL"
        )
    rows = _scored(
        conn,
        sql[0].format(ids=",".join(str(int(rid)) for rid in candidate_ids)),
        (vector_literal, query, limit),
    )
    if not _capped_rows_are_safe(
        conn,
        rows,
        candidate_ids,
        vector_literal,
        limit=limit,
        nearest_count=nearest_count,
        similarity_cut=similarity_cut,
        vector_weight=vector_weight,
        lexical_weight=lexical_weight,
    ):
        rows = _scored(conn, sql[1], (vector_literal, query, limit))
    return rows


def _scored(conn: Any, sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
    with conn.cursor() as cursor:
        cursor.execute(sql, params)
        rows = cursor.fetchall()
    return [_row(row, _SEARCH_COLUMNS) for row in rows]


def _capped_rows_are_safe(
    conn: Any,
    rows: list[dict[str, Any]],
    candidate_ids: list[int],
    vector_literal: str,
    *,
    limit: int,
    nearest_count: int,
    similarity_cut: float | None,
    vector_weight: float,
    lexical_weight: float,
) -> bool:

    if similarity_cut is None:
        return False
    if nearest_count < VECTOR_CANDIDATES:
        return False
    if not rows or len(rows) < limit:
        return False
    twelfth = float(rows[-1]["score"])
    cut = float(similarity_cut)
    if twelfth > vector_weight + lexical_weight * cut:
        return True
    if vector_weight <= 0:
        return False
    risk_distance = 1 - (twelfth - lexical_weight * cut) / vector_weight
    with conn.cursor() as cursor:
        # The 1e-6 margin covers float noise between this formula and the server's
        # evaluation, so a chunk at the band's edge is checked, not skipped.
        cursor.execute(_RISK_SQL, (candidate_ids, vector_literal, risk_distance + 1e-6))
        return not cursor.fetchone()[0]


def _candidates(
    conn: Any, vector_literal: str, query: str
) -> tuple[list[int], int, float | None]:
    """Candidate ids plus the cut that bounds everything they left out.

    `hnsw.ef_search` may be one of 25 calls on the same connection
    (`evals.recall`), and the caller may already have set the parameter itself.
    The value and its real source are read first, the widening is scoped to the
    transaction the caller holds (or to the statement, under autocommit), and
    the previous value is written back afterwards, including on failure. A
    `SET LOCAL 20` therefore expires at commit as its author intended, a plain
    `SET 100` survives, and a session at the default gets `RESET` rather than an
    explicit setting it never had.

    Restoring is skipped when the transaction is already in error, and its own
    failure never replaces the failure that got us there: housekeeping must not
    turn the caller's `DivisionByZero` into `InFailedSqlTransaction`.
    """
    with conn.cursor() as cursor:
        previous, source = _read_ef_search(cursor)
        local = _in_transaction(conn)
        cursor.execute(_widen_statement(local=local), ())
        try:
            cursor.execute(CANDIDATE_SQL, (vector_literal, query, query))
            rows = cursor.fetchall()
        except BaseException:
            try:
                _restore_ef_search(conn, cursor, previous, source, local=local)
            except Exception:
                pass
            raise
        _restore_ef_search(conn, cursor, previous, source, local=local)
    if not rows:
        return [], 0, None
    _, nearest_count, similarity_cut = rows[0]
    return (
        [row[0] for row in rows],
        int(nearest_count),
        float(similarity_cut),
    )


def _read_ef_search(cursor: Any) -> tuple[str | None, str | None]:
    """The current `hnsw.ef_search` and where it came from.

    Both are None while the backend has not loaded pgvector: the parameter does
    not exist yet. That is different from a session that left it at the server
    default, which reports `('40', 'default')`; the old comment read the NULL as
    "never set", which would have hidden the default a `RESET` must keep.

    `source` is 'session' for both `SET` and `SET LOCAL` (PostgreSQL 17), so it
    separates the default from an explicit value but not the two scopes;
    `_in_transaction` supplies the scope, and this value is only used for the
    autocommit `RESET`/`SET` choice.
    """
    cursor.execute(_EF_SEARCH_READ_SQL, ())
    value, source = cursor.fetchone()
    return (
        None if value is None else str(value),
        None if source is None else str(source),
    )


def _in_transaction(conn: Any) -> bool:
    """True when the caller already holds a transaction we can scope the GUC to.

    psycopg reports IDLE after an autocommit statement and INTRANS once a
    non-autocommit connection has started one (which the read above does). A
    fake connection in the offline tests may not expose `info`; then there is
    no transaction to restore into and the plain `SET` path is taken.
    """
    status = getattr(getattr(conn, "info", None), "transaction_status", None)
    if status is None:
        return False
    return int(status) not in (_IDLE, _INERROR)


def _widen_statement(*, local: bool) -> str:
    """Open the HNSW search to the candidate cap, scoped to the caller's work.

    `SET LOCAL` inside a transaction leaves the session value untouched, so a
    caller's `SET LOCAL 20` is not promoted to a persisted `SET 20`; on an
    autocommit connection `SET LOCAL` would be ignored, so a plain `SET` is the
    only form that reaches the candidate query.
    """
    scope = "LOCAL " if local else ""
    return f"SET {scope}hnsw.ef_search = {VECTOR_CANDIDATES}"


def _restore_statement(
    previous: str | None, source: str | None, *, local: bool
) -> str:
    """The statement that puts `hnsw.ef_search` back where the caller had it.

    Inside a transaction the restore is `SET LOCAL` to the value that was in
    effect; the session value is never modified, so the caller's transaction
    scope survives. If the backend did not know the parameter before the
    widening (None), `TO DEFAULT` is exact once pgvector has registered it.

    Under autocommit there is no transaction to scope to: a value the session
    really set is restored with `SET`, while the server default (or a parameter
    that only just loaded) gets `RESET`, so no explicit setting is invented.

    The value comes from the server as an integer string and is parsed with
    `int()` before it reaches SQL text, the same gate the candidate ids pass.
    """
    try:
        value = int(previous)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        value = None
    if local:
        if value is None or value <= 0:
            return "SET LOCAL hnsw.ef_search TO DEFAULT"
        return f"SET LOCAL hnsw.ef_search = {value}"
    if value is not None and value > 0 and source == "session":
        return f"SET hnsw.ef_search = {value}"
    return _EF_SEARCH_RESET_SQL


def _transaction_aborted(conn: Any) -> bool:
    """True while the server refuses statements because the transaction failed."""
    status = getattr(getattr(conn, "info", None), "transaction_status", None)
    return status is not None and int(status) == _INERROR


def _restore_ef_search(
    conn: Any,
    cursor: Any,
    previous: str | None,
    source: str | None,
    *,
    local: bool,
) -> None:
    if _transaction_aborted(conn):
        return
    cursor.execute(_restore_statement(previous, source, local=local), ())


def _fetch_chunks(conn: Any, recipe_ids: list[str]) -> list[dict[str, Any]]:
    if not recipe_ids:
        return []
    with conn.cursor() as cursor:
        cursor.execute(RECIPE_SQL, (list(recipe_ids),))
        rows = cursor.fetchall()
    return [_row(row, _RECIPE_COLUMNS) for row in rows]


def _row(values: Any, columns: tuple[str, ...]) -> dict[str, Any]:
    return dict(zip(columns, values))


def _startup_warm_up() -> None:
    """Resolve Kenari embedding settings and gently wake System One at startup."""
    warm_up()
    try:
        from guardrails import systemone

        systemone.gate_input("resep")
    except Exception:
        pass


# Opt-in warm-up (embedding settings plus guardrail wake) on a daemon thread; off
# unless the operator sets the flag, so tests and `python -m rag.embed` never warm here.
if _warmup_enabled():
    threading.Thread(
        target=_startup_warm_up, name="embedding-warmup", daemon=True
    ).start()
