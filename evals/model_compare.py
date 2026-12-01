"""Offline comparison harness for chat and embedding models.

Spec: `docs/specs/eval-model-comparison.md`. Two independent matrices, no
database and no retriever:

  * Part A freezes the context. For each question, three recipes are picked from
    the CSV by title-token overlap (no embedding, no network) and rendered with
    `prompts.chef.render_context`. Every model gets the exact same messages, so
    the only thing that moves is the chat model. Each (model, question) repeats
    `--repeats` times; latency, the post-`cap_words` length, the gate verdict and
    the `grounded` / `fabrication` signals are recorded per sample. One failed
    call becomes an `error` sample and the run continues.
  * Part B holds no context at all. Index titles and held-out query titles come
    from the loader's split (`db.ingest.load.SEED` and `HELDOUT_FRACTION`, read
    here, never copied). Titles are embedded in batches of 64 through
    `embed_vectors`, ranked by cosine, and a query is a hit when one of
    the five nearest index titles clears `evals.recall.jaccard` (`>= 0.5`).
    Balanced folds over the query list report recall per fold, then
    mean/min/max/stdev.

Outputs land in `docs/reports/model-comparison.{json,csv,html}`. The HTML is one
file: inline CSS, no CDN, no JavaScript, every dynamic value escaped.

Credentials never leave memory. No config object is printed or serialised, and an
exception message goes through `redact()` (configured key values, `Bearer`
tokens, long opaque tokens) and is cut to 120 characters before it is stored.
`--help` exits before any config file is read: no network, no database.

Part B deliberately bypasses `rag.embed.embed_texts`: that function owns the
production request path and validates every vector against `EMBEDDING_DIM`
(1024), while this comparison must accept models of other sizes
(`text-embedding-3-small` returns 1536). `embed_vectors` keeps the same request
shape through `rag.transport.post_json` and validates only what the comparison
needs (count, numeric vectors, one shared dimension per run). `rag.embed` stays
the single production path; nothing here writes to the index.

Run:
  python -m evals.model_compare --only all
  python -m evals.model_compare --only a --models deepseek-v4.1-flash --repeats 1
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import math
import random
import re
import statistics
import subprocess
import sys
import time
from collections import defaultdict
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

import numpy as np

from db.ingest import load as ingest_load
from db.ingest.chunk import iter_recipes, make_chunks, normalize_title, split_heldout
from db.ingest.load import word_token_len
from evals.recall import DEFAULT_JACCARD, jaccard, title_tokens
from guardrails import systemone
from prompts import chef
from rag import client, embed, transport
from rag.config import (
    ConfigError,
    KenariEmbeddingConfig,
    OpenCodeConfig,
    chef_config,
    embedding_config,
)
from rag.retrieve import Chunk, Recipe

DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"
DEFAULT_OUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "reports"

DEFAULT_CHAT_MODELS = (
    "deepseek-v4.1-flash",
    "glm-5.3-flash",
    "kimi-k3",
    "qwen3.8-flash",
)
DEFAULT_EMBEDDING_MODELS = (
    "qwen3-embedding-0.6b",
    "bge-m3",
    "text-embedding-3-small",
)
# Every default above is served by Kenari (`embedding_config()`). This set only
# exists for an explicit `--emb-models qwen3-embedding-8b`, the one embedding
# model served by OpenCode Go instead (spec: both are Qwen, so a measured gap is
# model size, not model family).
OPENCODE_EMBEDDING_MODELS = frozenset({"qwen3-embedding-8b"})

DEFAULT_QUESTIONS = (
    "resep rendang daging sapi",
    "resep ayam goreng",
    "resep ikan bakar",
    "resep tahu bacem",
    "masak apa yang cepat",
)

RECIPES_PER_QUESTION = 3
DEFAULT_REPEATS = 3
DEFAULT_FOLDS = 5
DEFAULT_LIMIT_QUERIES = 100
TOP_TITLES = 5
EMBED_BATCH_SIZE = embed.BATCH_SIZE
ANSWER_PREVIEW_CHARS = 240

# Fold assignment only. The ingest split seed is `ingest.load.SEED`, read at call
# time; rewriting it here would create a second source that can drift.
DEFAULT_FOLD_SEED = 42

# Question words that say nothing about a dish. Without this, "resep ikan bakar"
# ranks "Ayam Bakar Pedas Manis Resep" above "Ikan Kembung Bakar" on the shared
# filler token `resep`.
QUERY_FILLER = frozenset({"resep", "masak", "apa", "yang"})

CSV_COLUMNS = (
    "part",
    "model",
    "question",
    "fold",
    "repeat",
    "verdict",
    "grounded",
    "fabrication",
    "latency_s",
    "words",
    "answer",
    "error",
)

_ONLY_ALIASES = {
    "a": "a",
    "chat": "a",
    "b": "b",
    "emb": "b",
    "embedding": "b",
    "all": "all",
    "both": "all",
    "semua": "all",
}

_SECRET_PATTERNS = (
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]+"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{6,}"),
    re.compile(r"\b[A-Za-z0-9_\-]{32,}\b"),
)

ProgressFn = Callable[..., Any]
ClockFn = Callable[[], float]
ChatFn = Callable[..., str]
GateFn = Callable[..., systemone.Decision]


# --- pure helpers: recipe context -------------------------------------------


def select_recipes(
    rows: Iterable[dict[str, Any]],
    question: str,
    *,
    limit: int = RECIPES_PER_QUESTION,
) -> list[dict[str, Any]]:
    """Up to `limit` rows whose titles best match `question`, token overlap only.

    Ranked by how many non-filler question tokens the title carries, then by
    `jaccard(question, title)` so a focused title ("Ayam Goreng Tepung") beats a
    long one that merely shares the same tokens ("Cara membuat tahu bakso ayam
    goreng krenyes, resep asli"), then by `recipe_id` so ties are deterministic.
    No embedding and no network: this is the frozen context for part A. Rows
    without a title or without ingredients and steps are skipped; they would
    render an empty context block and tell the models nothing.
    """
    content = title_tokens(question) - QUERY_FILLER
    if not content:
        content = title_tokens(question)

    ranked: list[tuple[int, float, str, dict[str, Any]]] = []
    for row in rows:
        title = str(row.get("title") or "").strip()
        if not title or not (row.get("ingredients") or row.get("steps")):
            continue
        ranked.append(
            (
                len(content & title_tokens(title)),
                jaccard(question, title),
                str(row["recipe_id"]),
                row,
            )
        )
    ranked.sort(key=lambda item: (-item[0], -item[1], item[2]))
    return [item[3] for item in ranked[:limit]]


def recipe_from_row(row: dict[str, Any]) -> Recipe:
    """One CSV row as the frozen `Recipe` the prompt renderer expects."""
    chunks = tuple(
        Chunk(chunk["chunk_type"], chunk["content"])
        for chunk in make_chunks(row, word_token_len)
    )
    return Recipe(
        recipe_id=str(row["recipe_id"]),
        title=str(row["title"]),
        category=str(row["category"]),
        source_url=str(row["source_url"]),
        loves=int(row.get("loves") or 0),
        distance=None,
        chunks=chunks,
    )


def part_a_contexts(
    rows: Iterable[dict[str, Any]], questions: Sequence[str]
) -> dict[str, dict[str, Any]]:
    """One frozen context and message list per question, built once for all models."""
    source = list(rows)
    contexts: dict[str, dict[str, Any]] = {}
    for question in questions:
        recipes = [recipe_from_row(row) for row in select_recipes(source, question)]
        contexts[question] = {
            "recipe_ids": [recipe.recipe_id for recipe in recipes],
            "context": chef.render_context(recipes),
            "messages": chef.build_messages(question, recipes),
        }
    return contexts


# --- pure helpers: folds, cosine, aggregation -------------------------------


def balanced_folds(
    count: int, folds: int, *, seed: int = DEFAULT_FOLD_SEED
) -> list[list[int]]:
    """`folds` balanced buckets of positions in `[0, count)`, stable per seed.

    The order is shuffled once with `seed`, then dealt round-robin, so bucket
    sizes differ by at most one and every position appears exactly once. Each
    bucket is returned sorted so the reported listing is stable.
    """
    if count < 0:
        raise ValueError(f"jumlah item harus >= 0, dapat {count}")
    if folds < 1:
        raise ValueError(f"jumlah lipatan harus >= 1, dapat {folds}")

    order = list(range(count))
    random.Random(seed).shuffle(order)
    buckets: list[list[int]] = [[] for _ in range(folds)]
    for position, index in enumerate(order):
        buckets[position % folds].append(index)
    return [sorted(bucket) for bucket in buckets]


def fold_assignment(
    count: int, folds: int, *, seed: int = DEFAULT_FOLD_SEED
) -> list[int]:
    """One-based fold number per position, matching `balanced_folds`."""
    assignment = [0] * count
    buckets = balanced_folds(count, folds, seed=seed)
    for number, positions in enumerate(buckets, start=1):
        for position in positions:
            assignment[position] = number
    return assignment


def normalize_rows(matrix: Any) -> np.ndarray:
    """L2-normalise each row once; zero rows stay zero instead of dividing by 0."""
    values = np.asarray(matrix, dtype=float)
    if values.ndim != 2:
        raise ValueError(f"matriks vektor harus 2 dimensi, dapat {values.ndim}")
    norms = np.linalg.norm(values, axis=1, keepdims=True)
    normalized = np.zeros_like(values)
    np.divide(values, norms, out=normalized, where=norms > 0)
    return normalized


def cosine_scores(query: Any, matrix: Any) -> np.ndarray:
    """Cosine of `query` against every row of an already normalised `matrix`."""
    vectors = np.asarray(matrix, dtype=float)
    if vectors.ndim != 2:
        raise ValueError(f"matriks vektor harus 2 dimensi, dapat {vectors.ndim}")
    query_vector = np.asarray(query, dtype=float).reshape(-1)
    if query_vector.shape[0] != vectors.shape[1]:
        raise ValueError(
            f"dimensi kueri {query_vector.shape[0]} != dimensi matriks "
            f"{vectors.shape[1]}"
        )
    norm = float(np.linalg.norm(query_vector))
    if vectors.shape[0] == 0 or norm == 0.0:
        return np.zeros(vectors.shape[0])
    return vectors @ (query_vector / norm)


def rank_by_cosine(query: Any, matrix: Any, k: int = TOP_TITLES) -> list[int]:
    """Top-`k` row indices by cosine, highest first, ties broken by index."""
    if k <= 0:
        raise ValueError(f"k harus >= 1, dapat {k}")
    scores = cosine_scores(query, matrix)
    order = np.argsort(-scores, kind="stable")
    return [int(index) for index in order[:k]]


def summarize(values: Iterable[float | None]) -> dict[str, float | int]:
    """Count, mean, min, max and sample stdev; missing values are skipped."""
    data = [float(value) for value in values if value is not None]
    if not data:
        return {"n": 0, "mean": 0.0, "min": 0.0, "max": 0.0, "stdev": 0.0}
    return {
        "n": len(data),
        "mean": statistics.fmean(data),
        "min": min(data),
        "max": max(data),
        "stdev": statistics.stdev(data) if len(data) > 1 else 0.0,
    }


def top_matches(
    query: str,
    indices: Sequence[int],
    titles: Sequence[str],
) -> list[dict[str, Any]]:
    """The ranked neighbours with their Jaccard score against `query`."""
    return [
        {"title": titles[index], "jaccard": round(jaccard(query, titles[index]), 4)}
        for index in indices
    ]


def is_hit(
    matches: Iterable[dict[str, Any]], *, threshold: float = DEFAULT_JACCARD
) -> bool:
    """A query hits when any neighbour title clears the one relevance threshold."""
    return any(match["jaccard"] >= threshold for match in matches)


# --- part A -----------------------------------------------------------------


def run_chat_matrix(
    models: Sequence[str],
    questions: Sequence[str],
    contexts: dict[str, dict[str, Any]],
    *,
    repeats: int = DEFAULT_REPEATS,
    config: OpenCodeConfig | None = None,
    chat_fn: ChatFn | None = None,
    gate_fn: GateFn | None = None,
    cap_fn: Callable[[str], str] | None = None,
    clock: ClockFn | None = None,
    secrets: Sequence[str] = (),
    progress: ProgressFn | None = None,
) -> list[dict[str, Any]]:
    """One row per (model, question, repeat); a failed call is an `error` row."""
    chat = chat_fn or client.chat
    gate = gate_fn or systemone.gate_output
    cap = cap_fn or chef.cap_words
    tick = clock or time.perf_counter
    total = len(questions) * repeats
    rows: list[dict[str, Any]] = []

    for model in models:
        done = 0
        for question in questions:
            prepared = contexts[question]
            for repeat in range(1, repeats + 1):
                done += 1
                verdict = "error"
                grounded: float | None = None
                fabrication: float | None = None
                words = 0
                answer_text = ""
                error = ""
                began = tick()
                try:
                    answer = chat(prepared["messages"], model=model, config=config)
                    latency = tick() - began
                    capped = cap(answer)
                    answer_text = capped
                    words = len(capped.split())
                    decision = gate(question, capped, prepared["context"])
                    verdict = decision.verdict.value
                    grounded = _signal(decision.values, "grounded")
                    fabrication = _signal(decision.values, "fabrication")
                except Exception as exc:  # one failed call must not stop the run
                    latency = tick() - began
                    answer_text = ""
                    error = error_note(exc, secrets)
                rows.append(
                    {
                        "part": "a",
                        "model": model,
                        "question": question,
                        "fold": None,
                        "repeat": repeat,
                        "verdict": verdict,
                        "grounded": _round(grounded, 4),
                        "fabrication": _round(fabrication, 4),
                        "latency_s": _round(latency, 4),
                        "words": words,
                        "answer": answer_text,
                        "error": error,
                    }
                )
                if progress is not None:
                    progress(model, done, total)
    return rows


def summarize_chat(
    rows: Iterable[dict[str, Any]], questions: Sequence[str] | None = None
) -> dict[str, Any]:
    """Per-model quality numbers plus the per-question spread the spec asks for."""
    samples = list(rows)
    total = len(samples)
    ordered = (
        list(questions)
        if questions is not None
        else list(dict.fromkeys(row["question"] for row in samples))
    )
    clean = [row for row in samples if not row["error"]]
    by_question: dict[str, dict[str, Any]] = {}
    for question in ordered:
        subset = [row for row in samples if row["question"] == question]
        passed = sum(1 for row in subset if row["verdict"] == "pass")
        by_question[question] = {
            "samples": len(subset),
            "errors": sum(1 for row in subset if row["error"]),
            "pass_rate": passed / len(subset) if subset else 0.0,
            "grounded": summarize(row["grounded"] for row in subset),
            "fabrication": summarize(row["fabrication"] for row in subset),
            "latency_s": summarize(
                row["latency_s"] for row in subset if not row["error"]
            ),
            "words": summarize(row["words"] for row in subset if not row["error"]),
        }

    passed = sum(1 for row in samples if row["verdict"] == "pass")
    return {
        "samples": total,
        "errors": sum(1 for row in samples if row["error"]),
        "pass_rate": passed / total if total else 0.0,
        "grounded": summarize(row["grounded"] for row in samples),
        "fabrication": summarize(row["fabrication"] for row in samples),
        "latency_s": summarize(row["latency_s"] for row in clean),
        "words": summarize(row["words"] for row in clean),
        "by_question": by_question,
    }


# --- part B -----------------------------------------------------------------


def _unique_titles(rows: Iterable[dict[str, Any]]) -> list[str]:
    """Unique titles, deduped by normalised form, sorted for a stable index order."""
    titles: dict[str, str] = {}
    for row in rows:
        key = normalize_title(str(row.get("title") or ""))
        if key:
            titles.setdefault(key, str(row["title"]).strip())
    return [titles[key] for key in sorted(titles)]


def _round_robin_titles(rows: Iterable[dict[str, Any]], limit: int) -> list[str]:
    """`limit` held-out titles, one per title, dealt round-robin per category.

    Categories and titles are visited in sorted order, the same spread
    `evals.recall.select_queries` uses, so a small sample is not all `ayam` just
    because that file sorts first. The split itself is not reimplemented: with the
    same seed and fraction the held-out side is disjoint from the index by
    construction, so no leak filter is needed here.
    """
    if limit <= 0:
        return []
    # One entry per normalised title, filed under its smallest category name, so
    # a title held out in two files is still one query. `split_heldout` groups
    # titles globally, so this collision is normal, not a leak.
    unique: dict[str, tuple[str, str]] = {}
    for row in rows:
        key = normalize_title(str(row.get("title") or ""))
        if not key:
            continue
        category = str(row["category"])
        if key not in unique or category < unique[key][0]:
            unique[key] = (category, str(row["title"]).strip())

    per_category: dict[str, list[str]] = defaultdict(list)
    for key in sorted(unique):
        category, title = unique[key]
        per_category[category].append(title)

    queues = {
        category: list(titles) for category, titles in per_category.items()
    }
    queries: list[str] = []
    while len(queries) < limit:
        progressed = False
        for category in sorted(queues):
            if not queues[category]:
                continue
            queries.append(queues[category].pop(0))
            progressed = True
            if len(queries) == limit:
                break
        if not progressed:
            break

    if len(queries) < limit:
        raise ValueError(
            f"butuh {limit} judul held-out, hanya {len(queries)} tersedia"
        )
    return queries


def title_sets(
    rows: Iterable[dict[str, Any]],
    *,
    limit: int = DEFAULT_LIMIT_QUERIES,
    seed: int | None = None,
    fraction: float | None = None,
) -> tuple[list[str], list[str]]:
    """(index titles, held-out query titles) from the loader's own split.

    `seed`/`fraction` default to `ingest.load`'s constants and are read when the
    call runs, so the sample follows the split the index was built from.
    """
    split_seed = ingest_load.SEED if seed is None else seed
    split_fraction = ingest_load.HELDOUT_FRACTION if fraction is None else fraction
    index_rows, heldout_rows, _ = split_heldout(
        list(rows), word_token_len, seed=split_seed, fraction=split_fraction
    )
    index_titles = _unique_titles(index_rows)
    if not index_titles:
        raise ValueError("split tidak menghasilkan judul indeks")
    return index_titles, _round_robin_titles(heldout_rows, limit)


def embedding_model_config(
    name: str,
    *,
    kenari: KenariEmbeddingConfig | None,
    opencode: OpenCodeConfig | None,
) -> KenariEmbeddingConfig:
    """Config for one embedding model: OpenCode Go for 8b, Kenari otherwise."""
    if name in OPENCODE_EMBEDDING_MODELS:
        if opencode is None:
            raise ConfigError(
                f"{name} dilayani OpenCode Go, tetapi OPENCODE_API_KEY tidak tersedia."
            )
        return KenariEmbeddingConfig(
            base_url=opencode.base_url, api_key=opencode.api_key, model=name
        )
    if kenari is None:
        raise ConfigError(
            f"{name} dilayani Kenari, tetapi KENARI_API_KEY/KENARI_BASE_URL tidak tersedia."
        )
    return replace(kenari, model=name)


def embed_vectors(
    model: Any,
    texts: Iterable[str],
    *,
    batch_size: int = EMBED_BATCH_SIZE,
    post: Callable[..., dict[str, Any]] | None = None,
) -> list[list[float]]:
    """Embed one batch with any model, keeping the dimension it actually returns.

    Same request shape as `rag.embed.embed_texts`, but without the production
    `EMBEDDING_DIM` check: part B compares models whose vectors are not 1024
    long. The reply is ordered by `index` when the provider sends one.
    """
    items = list(texts)
    if not items:
        return []
    limit = max(1, min(int(batch_size), EMBED_BATCH_SIZE))
    if len(items) > limit:
        raise ValueError(
            f"satu request embeddings maksimum {limit} teks; diminta {len(items)}"
        )
    send = post or transport.post_json
    response = send(
        model.endpoint("embeddings"),
        {"model": model.model, "input": items},
        api_key=model.api_key,
        timeout=embed.EMBEDDING_TIMEOUT,
    )
    return _response_vectors(response, len(items))


def _response_vectors(response: Any, expected: int) -> list[list[float]]:
    """Vectors from an embeddings reply, ordered by `index`, validated for use."""
    data = response.get("data") if isinstance(response, dict) else None
    if not isinstance(data, list) or len(data) != expected:
        got = len(data) if isinstance(data, list) else 0
        raise ValueError(
            f"respons embeddings tidak lengkap: {got} dari {expected} vektor"
        )

    ordered: list[tuple[int, list[float]]] = []
    for position, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError("respons embeddings memuat item yang bukan objek")
        embedding = item.get("embedding")
        if not isinstance(embedding, list) or not embedding:
            raise ValueError(
                "respons embeddings memuat vektor yang bukan array angka pada "
                f"posisi {position}"
            )
        values: list[float] = []
        for value in embedding:
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise ValueError("respons embeddings memuat nilai vektor non-numerik")
            number = float(value)
            if not math.isfinite(number):
                raise ValueError(
                    "respons embeddings memuat nilai vektor tidak berhingga"
                )
            values.append(number)
        index = item.get("index", position)
        if (
            not isinstance(index, int)
            or isinstance(index, bool)
            or not 0 <= index < expected
        ):
            raise ValueError(
                f"respons embeddings memuat index {index!r} di luar rentang input"
            )
        ordered.append((index, values))

    if len({index for index, _values in ordered}) != expected:
        raise ValueError("respons embeddings memuat index ganda")
    ordered.sort(key=lambda pair: pair[0])
    vectors = [values for _index, values in ordered]
    lengths = {len(vector) for vector in vectors}
    if len(lengths) > 1:
        dims = ", ".join(str(length) for length in sorted(lengths))
        raise ValueError(
            f"respons embeddings memuat dimensi vektor berbeda dalam satu run: {dims}"
        )
    return vectors


def embed_batches(
    model: KenariEmbeddingConfig,
    texts: Iterable[str],
    *,
    batch_size: int = EMBED_BATCH_SIZE,
    embed_fn: Callable[..., list[list[float]]] | None = None,
    clock: ClockFn | None = None,
    progress: ProgressFn | None = None,
) -> tuple[list[list[float]], list[float]]:
    """Embed `texts` in batches of at most 64, returning vectors and per-batch seconds.

    The batch size is capped at `rag.embed.BATCH_SIZE`, the request limit the
    production client already enforces. The default sender is `embed_vectors`,
    which accepts any output dimension, not `rag.embed.embed_texts`.
    """
    items = list(texts)
    if not items:
        return [], []
    size = max(1, min(int(batch_size), EMBED_BATCH_SIZE))
    send = embed_fn or embed_vectors
    tick = clock or time.perf_counter
    total = math.ceil(len(items) / size)
    vectors: list[list[float]] = []
    latencies: list[float] = []
    for number, start in enumerate(range(0, len(items), size), start=1):
        batch = items[start : start + size]
        began = tick()
        vectors.extend(send(model, batch, batch_size=size))
        latencies.append(tick() - began)
        if progress is not None:
            progress(number, total)
    return vectors, latencies


def summarize_embedding(
    rows: Iterable[dict[str, Any]],
    *,
    folds: int,
    dim: int,
    batch_size: int,
    index_latency: Sequence[float],
    query_latency: Sequence[float],
    index_titles: int,
) -> dict[str, Any]:
    """Recall per fold, then the spread over folds, plus the embedding cost."""
    samples = list(rows)
    fold_stats = []
    for fold in range(1, folds + 1):
        subset = [row for row in samples if row["fold"] == fold]
        hits = sum(1 for row in subset if row["verdict"] == "hit")
        fold_stats.append(
            {
                "fold": fold,
                "queries": len(subset),
                "hits": hits,
                "recall_at_5": hits / len(subset) if subset else 0.0,
            }
        )
    latencies = [*index_latency, *query_latency]
    # Empty folds exist only when `--folds` exceeds the query count; leaving them
    # in the spread would report a recall of 0 for folds that were never scored.
    recalls = [fold["recall_at_5"] for fold in fold_stats if fold["queries"]]
    return {
        "dim": dim,
        "index_titles": index_titles,
        "queries": len(samples),
        "hits": sum(1 for row in samples if row["verdict"] == "hit"),
        "batch_size": batch_size,
        "recall_at_5": summarize(recalls),
        "folds": fold_stats,
        "embed": {
            "batches": len(latencies),
            "latency_s": summarize(latencies),
            "total_s": sum(latencies),
        },
    }


def run_embedding_model(
    name: str,
    *,
    config: KenariEmbeddingConfig,
    index_titles: Sequence[str],
    query_titles: Sequence[str],
    folds: int = DEFAULT_FOLDS,
    seed: int = DEFAULT_FOLD_SEED,
    batch_size: int = EMBED_BATCH_SIZE,
    embed_fn: Callable[..., list[list[float]]] | None = None,
    clock: ClockFn | None = None,
    progress: ProgressFn | None = None,
) -> dict[str, Any]:
    """Embed both title sets, rank every query, and return rows plus summary."""
    size = max(1, min(int(batch_size), EMBED_BATCH_SIZE))
    total_batches = math.ceil(len(index_titles) / size) + math.ceil(
        len(query_titles) / size
    )
    seen_batches = {"done": 0}

    def tick_batch(*_ignored: Any) -> None:
        # One counter across both title sets: "batch 176/177" should keep counting
        # when the query phase starts instead of restarting at 1.
        seen_batches["done"] += 1
        if progress is not None:
            progress(seen_batches["done"], total_batches)

    index_vectors, index_latency = embed_batches(
        config,
        index_titles,
        batch_size=size,
        embed_fn=embed_fn,
        clock=clock,
        progress=tick_batch,
    )
    query_vectors, query_latency = embed_batches(
        config,
        query_titles,
        batch_size=size,
        embed_fn=embed_fn,
        clock=clock,
        progress=tick_batch,
    )
    if len(index_vectors) != len(index_titles):
        raise ValueError(
            f"{name}: {len(index_vectors)} vektor untuk {len(index_titles)} judul indeks"
        )
    if len(query_vectors) != len(query_titles):
        raise ValueError(
            f"{name}: {len(query_vectors)} vektor untuk {len(query_titles)} judul kueri"
        )
    if not index_vectors or not query_vectors:
        raise ValueError(f"{name}: tidak ada vektor untuk dibandingkan")

    dim = len(index_vectors[0])
    if len(query_vectors[0]) != dim:
        raise ValueError(
            f"{name}: dimensi kueri {len(query_vectors[0])} != dimensi indeks {dim}"
        )

    matrix = normalize_rows(index_vectors)
    assignment = fold_assignment(len(query_titles), folds, seed=seed)
    rows: list[dict[str, Any]] = []
    for position, query in enumerate(query_titles):
        matches = top_matches(
            query, rank_by_cosine(query_vectors[position], matrix), index_titles
        )
        rows.append(
            {
                "part": "b",
                "model": name,
                "question": query,
                "fold": assignment[position],
                "repeat": None,
                "verdict": "hit" if is_hit(matches) else "miss",
                "grounded": None,
                "fabrication": None,
                "latency_s": None,
                "words": None,
                "error": "",
                "dim": dim,
                "top5": matches,
            }
        )

    summary = summarize_embedding(
        rows,
        folds=folds,
        dim=dim,
        batch_size=size,
        index_latency=index_latency,
        query_latency=query_latency,
        index_titles=len(index_titles),
    )
    return {"rows": rows, "summary": summary}


# --- secret hygiene ---------------------------------------------------------


def redact(text: str, secrets: Sequence[str] = ()) -> str:
    """Remove configured keys and key-shaped tokens from a message before storage."""
    cleaned = "" if text is None else str(text)
    for secret in secrets:
        if secret and len(secret) >= 4:
            cleaned = cleaned.replace(secret, "[redacted]")
    for pattern in _SECRET_PATTERNS:
        cleaned = pattern.sub("[redacted]", cleaned)
    return cleaned


def error_note(exc: BaseException, secrets: Sequence[str] = ()) -> str:
    """`ClassName: <first 120 characters of the redacted message>`."""
    message = redact(str(exc), secrets).strip().replace("\n", " ")
    return f"{type(exc).__name__}: {message[:120]}"


# --- output -----------------------------------------------------------------


def write_csv(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    with Path(path).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=CSV_COLUMNS,
            extrasaction="ignore",
            lineterminator="\n",
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {column: _csv_value(row.get(column)) for column in CSV_COLUMNS}
            )


CSS = """\
:root { color-scheme: light dark; }
body { margin: 0 auto; max-width: 1080px; padding: 32px 20px 64px;
  font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif;
  line-height: 1.5; color: #1c1c1a; background: #fbfbf8; }
h1 { font-size: 1.5rem; margin: 0 0 4px; }
h2 { font-size: 1.1rem; margin: 36px 0 4px; }
p { margin: 0 0 12px; }
.meta, .note { color: #5c5c56; font-size: 0.8125rem; }
.lead { color: #3a3a35; font-size: 0.875rem; max-width: 72ch; }
table { border-collapse: collapse; width: 100%; font-size: 0.875rem; }
th, td { text-align: left; padding: 6px 10px; border-bottom: 1px solid #e4e2da;
  vertical-align: middle; }
th { font-weight: 600; background: #f2f0ea; }
td.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
code { font-size: 0.85em; }
.bar { display: inline-block; width: 72px; height: 8px; background: #e4e2da;
  border-radius: 4px; overflow: hidden; vertical-align: middle; }
.bar > span { display: block; height: 100%; background: #2f6f4f; }
h3 { font-size: 1rem; margin: 28px 0 4px; }
h4 { font-size: 0.95rem; margin: 20px 0 4px; }
.answer { margin: 0 0 12px; padding-left: 12px; border-left: 2px solid #e4e2da; }
.answer .meta { margin-bottom: 2px; }
details { margin: 4px 0 0; font-size: 0.875rem; }
details summary { cursor: pointer; color: #5c5c56; }
@media (prefers-color-scheme: dark) {
  body { color: #ecebe6; background: #17171a; }
  th { background: #232327; }
  th, td { border-bottom-color: #33333a; }
  .meta, .note { color: #a5a49d; }
  .lead { color: #c9c8c1; }
  .bar { background: #33333a; }
  .answer { border-left-color: #33333a; }
  details summary { color: #a5a49d; }
}"""


def render_html(report: dict[str, Any]) -> str:
    """One standalone page: two summary tables, CSS bars, no CDN, no JavaScript."""
    parts = report.get("parts") or {}
    part_a = parts.get("a") or {}
    part_b = parts.get("b") or {}
    models_a = part_a.get("models") or []
    models_b = part_b.get("models") or []
    summary_a = part_a.get("summary") or {}
    summary_b = part_b.get("summary") or {}

    lines = [
        "<!doctype html>",
        '<html lang="id">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>Perbandingan model — eval offline</title>",
        "<style>",
        CSS,
        "</style>",
        "</head>",
        "<body>",
        "<h1>Perbandingan model koki dan embedding</h1>",
        '<p class="meta">Dibuat '
        f"{_esc(report.get('generated_at'))} · commit {_esc(report.get('git_head'))} · "
        "eval offline, tanpa database.</p>",
        "<h2>Bagian A — model chat</h2>",
    ]

    if not models_a:
        lines.append('<p class="note">Bagian A tidak dijalankan pada run ini.</p>')
    else:
        lines.append(
            '<p class="lead">Konteks dibekukan: tiga resep dari CSV yang sama untuk '
            "setiap model, dirender dengan prompt produksi. Laju lolos adalah fraksi "
            "sampel dengan verdict <code>pass</code> dari gerbang output.</p>"
        )
        lines.extend(
            [
                "<table>",
                "<thead><tr>"
                "<th>Model</th><th>Sampel</th><th>Laju lolos</th>"
                "<th>Grounded</th><th>Fabrication</th>"
                "<th>Latensi rata-rata (s)</th><th>Kata rata-rata</th><th>Error</th>"
                "</tr></thead>",
                "<tbody>",
            ]
        )
        for model in models_a:
            stats = summary_a.get(model) or {}
            pass_rate = stats.get("pass_rate")
            lines.append(
                "<tr>"
                f"<td>{_esc(model)}</td>"
                f'<td class="num">{_num(stats.get("samples"), 0)}</td>'
                f'<td class="num">{_bar(pass_rate)} {_pct(pass_rate)}</td>'
                f'<td class="num">{_num((stats.get("grounded") or {}).get("mean"), 2)}</td>'
                f'<td class="num">{_num((stats.get("fabrication") or {}).get("mean"), 2)}</td>'
                f'<td class="num">{_num((stats.get("latency_s") or {}).get("mean"), 2)}</td>'
                f'<td class="num">{_num((stats.get("words") or {}).get("mean"), 1)}</td>'
                f'<td class="num">{_num(stats.get("errors"), 0)}</td>'
                "</tr>"
            )
        lines.extend(["</tbody>", "</table>"])
        rows_a = part_a.get("rows") or []
        for model in models_a:
            first_error = _first_error(rows_a, model)
            if first_error:
                lines.append(
                    f'<p class="note">Error pertama {_esc(model)}: '
                    f"{_esc(first_error)}</p>"
                )

        questions_a = list(
            dict.fromkeys(
                str(row.get("question")) for row in rows_a if row.get("question")
            )
        )
        answers: dict[tuple[str, str], str] = {}
        for row in rows_a:
            if row.get("repeat") != 1:
                continue
            answers.setdefault(
                (str(row.get("model")), str(row.get("question"))),
                str(row.get("answer") or ""),
            )
        if questions_a:
            lines.append("<h3>Jawaban tiap model</h3>")
            lines.append(
                '<p class="note">Cuplikan 240 karakter pertama; teks utuh ada di '
                "dalam <code>details</code>. Satu sampel ulangan pertama per model "
                "dan pertanyaan.</p>"
            )
            for question in questions_a:
                lines.append(f'<section class="answers"><h4>{_esc(question)}</h4>')
                for model in models_a:
                    lines.extend(
                        _answer_block(model, answers.get((model, question), ""))
                    )
                lines.append("</section>")

    lines.append("<h2>Bagian B — model embedding</h2>")
    if not models_b:
        lines.append('<p class="note">Bagian B tidak dijalankan pada run ini.</p>')
    else:
        lines.append(
            '<p class="lead">Recall@5 judul held-out per lipatan seimbang. Hit bila '
            "salah satu dari lima judul terdekat punya Jaccard ≥ 0,5 terhadap judul "
            "kueri. Tidak ada database dan tidak ada retriever.</p>"
        )
        lines.extend(
            [
                "<table>",
                "<thead><tr>"
                "<th>Model</th><th>Lipatan</th><th>Kueri</th><th>Hit</th>"
                "<th>Recall@5</th>"
                "</tr></thead>",
                "<tbody>",
            ]
        )
        for model in models_b:
            stats = summary_b.get(model) or {}
            if stats.get("error"):
                lines.append(
                    "<tr>"
                    f"<td>{_esc(model)}</td>"
                    f'<td colspan="4">{_esc(stats["error"])}</td>'
                    "</tr>"
                )
                continue
            for fold in stats.get("folds") or []:
                recall = fold.get("recall_at_5")
                lines.append(
                    "<tr>"
                    f"<td>{_esc(model)}</td>"
                    f'<td class="num">{_num(fold.get("fold"), 0)}</td>'
                    f'<td class="num">{_num(fold.get("queries"), 0)}</td>'
                    f'<td class="num">{_num(fold.get("hits"), 0)}</td>'
                    f'<td class="num">{_bar(recall)} {_pct(recall)}</td>'
                    "</tr>"
                )
        lines.extend(["</tbody>", "</table>"])

        for model in models_b:
            stats = summary_b.get(model) or {}
            if stats.get("error"):
                continue
            recall = stats.get("recall_at_5") or {}
            cost = stats.get("embed") or {}
            lines.append(
                '<p class="note">'
                f"{_esc(model)} — dimensi {_num(stats.get('dim'), 0)}, "
                f"indeks {_num(stats.get('index_titles'), 0)} judul, "
                f"batch {_num(cost.get('batches'), 0)} × "
                f"{_num(stats.get('batch_size'), 0)}, "
                f"rata-rata {_num((cost.get('latency_s') or {}).get('mean'), 2)} s/batch. "
                f"Recall@5 lipatan: rata-rata {_num(recall.get('mean'), 3)}, "
                f"min {_num(recall.get('min'), 3)}, maks {_num(recall.get('max'), 3)}, "
                f"stdev {_num(recall.get('stdev'), 3)}."
                "</p>"
            )

    lines.extend(["</body>", "</html>"])
    return "\n".join(lines) + "\n"


def text_summary(report: dict[str, Any]) -> str:
    """Short stdout tables: one line per model, no per-sample noise."""
    parts = report.get("parts") or {}
    lines: list[str] = []

    part_a = parts.get("a")
    if part_a:
        lines.append("Bagian A — model chat")
        lines.append(
            f"{'model':28} {'sampel':>6} {'lolos':>6} {'grounded':>8} "
            f"{'fabrikasi':>9} {'latensi':>8} {'kata':>5}"
        )
        for model in part_a.get("models") or []:
            stats = (part_a.get("summary") or {}).get(model) or {}
            lines.append(
                f"{str(model):28.28} "
                f"{_num(stats.get('samples'), 0):>6} "
                f"{_pct(stats.get('pass_rate')):>6} "
                f"{_num((stats.get('grounded') or {}).get('mean'), 3):>8} "
                f"{_num((stats.get('fabrication') or {}).get('mean'), 3):>9} "
                f"{_num((stats.get('latency_s') or {}).get('mean'), 2):>8} "
                f"{_num((stats.get('words') or {}).get('mean'), 0):>5}"
            )
        lines.append("")

    part_b = parts.get("b")
    if part_b:
        lines.append("Bagian B — model embedding")
        lines.append(
            f"{'model':28} {'dim':>5} {'kueri':>6} {'recall':>7} {'min':>6} "
            f"{'max':>6} {'stdev':>6} {'batch':>6}"
        )
        for model in part_b.get("models") or []:
            stats = (part_b.get("summary") or {}).get(model) or {}
            if stats.get("error"):
                lines.append(f"{str(model):28.28} error: {stats['error']}")
                continue
            recall = stats.get("recall_at_5") or {}
            cost = stats.get("embed") or {}
            lines.append(
                f"{str(model):28.28} "
                f"{_num(stats.get('dim'), 0):>5} "
                f"{_num(stats.get('queries'), 0):>6} "
                f"{_num(recall.get('mean'), 3):>7} "
                f"{_num(recall.get('min'), 3):>6} "
                f"{_num(recall.get('max'), 3):>6} "
                f"{_num(recall.get('stdev'), 3):>6} "
                f"{_num(cost.get('batches'), 0):>6}"
            )
        lines.append("")

    return "\n".join(lines).rstrip()


def write_reports(
    out_dir: str | Path, report: dict[str, Any], rows: Iterable[dict[str, Any]]
) -> dict[str, Path]:
    """Write the three artifacts and return their paths."""
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)
    json_path = target / "model-comparison.json"
    csv_path = target / "model-comparison.csv"
    html_path = target / "model-comparison.html"

    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    write_csv(csv_path, rows)
    html_path.write_text(render_html(report), encoding="utf-8")
    return {"json": json_path, "csv": csv_path, "html": html_path}


def git_head() -> str:
    """Short HEAD hash, or `unknown` when git is unavailable."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    head = (result.stdout or "").strip()
    if result.returncode != 0 or not head:
        return "unknown"
    return head


# --- CLI --------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m evals.model_compare",
        description=(
            "Bandingkan model chat (bagian A, konteks dibekukan) dan model "
            "embedding judul (bagian B, recall@5 lipatan) tanpa database dan "
            "tanpa retriever. Luaran: JSON, CSV, dan HTML di --out-dir."
        ),
        epilog=(
            "Contoh:\n"
            "  python -m evals.model_compare --only all\n"
            "  python -m evals.model_compare --only a --models deepseek-v4.1-flash "
            "--repeats 1\n"
            "  python -m evals.model_compare --only b --emb-models "
            "text-embedding-3-small --limit-index 100 --limit-queries 25\n"
            "\n"
            "Run penuh butuh OPENCODE_API_KEY (chat, guardrail, dan embedding 8b "
            "bila diminta) serta KENARI_API_KEY/KENARI_BASE_URL (tiga model "
            "embedding default). Tidak ada kunci yang dicetak ke stdout, JSON, "
            "atau HTML."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--only",
        default="all",
        metavar="a|b|all",
        help="bagian yang dijalankan; 'emb' diterima sebagai alias 'b' (default all)",
    )
    parser.add_argument(
        "--models",
        default=",".join(DEFAULT_CHAT_MODELS),
        help="model chat dipisah koma (default: %(default)s)",
    )
    parser.add_argument(
        "--emb-models",
        default=",".join(DEFAULT_EMBEDDING_MODELS),
        help="model embedding dipisah koma (default: %(default)s)",
    )
    parser.add_argument(
        "--questions",
        default=None,
        help=(
            "pertanyaan bagian A dipisah koma; kosong berarti lima pertanyaan "
            "default dari dataset"
        ),
    )
    parser.add_argument(
        "--repeats",
        type=int,
        default=DEFAULT_REPEATS,
        help="ulangan per (model, pertanyaan) di bagian A (default %(default)s)",
    )
    parser.add_argument(
        "--folds",
        type=int,
        default=DEFAULT_FOLDS,
        help="lipatan seimbang untuk recall bagian B (default %(default)s)",
    )
    parser.add_argument(
        "--limit-queries",
        type=int,
        default=DEFAULT_LIMIT_QUERIES,
        help="judul held-out yang dievaluasi di bagian B (default %(default)s)",
    )
    parser.add_argument(
        "--limit-index",
        type=int,
        default=0,
        metavar="N",
        help=(
            "pakai N judul indeks pertama di bagian B supaya smoke cepat; "
            "0 berarti semua judul (default %(default)s)"
        ),
    )
    parser.add_argument(
        "--out-dir",
        default=str(DEFAULT_OUT_DIR),
        help="direktori luaran JSON/CSV/HTML (default %(default)s)",
    )
    parser.add_argument(
        "--data-dir",
        default=str(DEFAULT_DATA_DIR),
        help="direktori CSV dataset (default %(default)s)",
    )
    return parser


def normalize_only(value: str) -> str:
    key = str(value or "").strip().lower()
    if key not in _ONLY_ALIASES:
        raise ValueError(f"--only hanya menerima a, b, atau all; dapat {value!r}")
    return _ONLY_ALIASES[key]


def split_list(value: str | None) -> list[str]:
    if value is None:
        return []
    return [item.strip() for item in str(value).split(",") if item.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        only = normalize_only(args.only)
    except ValueError as exc:
        parser.error(str(exc))
    if args.repeats < 1:
        parser.error("--repeats harus >= 1")
    if args.folds < 1:
        parser.error("--folds harus >= 1")
    if args.limit_queries < 1:
        parser.error("--limit-queries harus >= 1")
    if args.limit_index < 0:
        parser.error("--limit-index harus >= 0")

    include_a = only in ("a", "all")
    include_b = only in ("b", "all")
    questions = split_list(args.questions) or list(DEFAULT_QUESTIONS)
    models = split_list(args.models) or list(DEFAULT_CHAT_MODELS)
    embedding_models = split_list(args.emb_models) or list(DEFAULT_EMBEDDING_MODELS)

    try:
        rows = list(iter_recipes(args.data_dir))
    except (OSError, ValueError) as exc:
        print(f"model-compare: {exc}")
        return 2
    if not rows:
        print(
            f"model-compare: tidak ada baris CSV di {args.data_dir}. "
            "Periksa --data-dir."
        )
        return 2

    need_chat = include_a or (
        include_b
        and any(name in OPENCODE_EMBEDDING_MODELS for name in embedding_models)
    )
    need_kenari = include_b and any(
        name not in OPENCODE_EMBEDDING_MODELS for name in embedding_models
    )
    chat_cfg: OpenCodeConfig | None = None
    kenari_cfg: KenariEmbeddingConfig | None = None
    try:
        if need_chat:
            chat_cfg = chef_config()
        if need_kenari:
            kenari_cfg = embedding_config()
    except ConfigError as exc:
        print(f"model-compare: {exc}")
        return 2
    secrets = tuple(
        cfg.api_key for cfg in (chat_cfg, kenari_cfg) if cfg is not None
    )

    report: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git_head": git_head(),
        "parts": {},
    }

    if include_a:
        contexts = part_a_contexts(rows, questions)
        rows_a = run_chat_matrix(
            models,
            questions,
            contexts,
            repeats=args.repeats,
            config=chat_cfg,
            secrets=secrets,
            progress=lambda model, done, total: print(
                f"[a] {str(model).split('-')[0]} {done}/{total}",
                file=sys.stderr,
                flush=True,
            ),
        )
        report["parts"]["a"] = {
            "models": models,
            "rows": rows_a,
            "summary": {
                model: summarize_chat(
                    [row for row in rows_a if row["model"] == model], questions
                )
                for model in models
            },
        }

    if include_b:
        try:
            index_titles, query_titles = title_sets(rows, limit=args.limit_queries)
        except ValueError as exc:
            print(f"model-compare: {exc}")
            return 2
        if args.limit_index:
            index_titles = index_titles[: args.limit_index]
        rows_b: list[dict[str, Any]] = []
        summary_b: dict[str, Any] = {}
        for name in embedding_models:
            try:
                config = embedding_model_config(
                    name, kenari=kenari_cfg, opencode=chat_cfg
                )
            except ConfigError as exc:
                print(f"model-compare: {exc}")
                return 2
            print(
                f"[b] {name} {len(index_titles)} judul indeks, "
                f"{len(query_titles)} kueri",
                file=sys.stderr,
                flush=True,
            )
            try:
                result = run_embedding_model(
                    name,
                    config=config,
                    index_titles=index_titles,
                    query_titles=query_titles,
                    folds=args.folds,
                    progress=lambda number, total, label=name: print(
                        f"[b] {label} batch {number}/{total}",
                        file=sys.stderr,
                        flush=True,
                    ),
                )
            except Exception as exc:  # a broken model must not hide the other one
                note = error_note(exc, secrets)
                rows_b.append(
                    {
                        "part": "b",
                        "model": name,
                        "question": "",
                        "fold": None,
                        "repeat": None,
                        "verdict": "error",
                        "grounded": None,
                        "fabrication": None,
                        "latency_s": None,
                        "words": None,
                        "error": note,
                    }
                )
                summary_b[name] = {"error": note}
                print(f"[b] {name} gagal: {note}", file=sys.stderr, flush=True)
                continue
            rows_b.extend(result["rows"])
            summary_b[name] = result["summary"]
        report["parts"]["b"] = {
            "models": embedding_models,
            "folds": args.folds,
            "rows": rows_b,
            "summary": summary_b,
        }

    all_rows: list[dict[str, Any]] = []
    for part in ("a", "b"):
        all_rows.extend((report["parts"].get(part) or {}).get("rows") or [])
    paths = write_reports(args.out_dir, report, all_rows)

    print(f"JSON  {paths['json']}")
    print(f"CSV   {paths['csv']}")
    print(f"HTML  {paths['html']}")
    print()
    summary = text_summary(report)
    if summary:
        print(summary)
    return 0


# --- small helpers ----------------------------------------------------------


def _signal(values: dict[str, Any] | None, name: str) -> float | None:
    value = (values or {}).get(name)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _round(value: float | None, digits: int) -> float | None:
    return None if value is None else round(float(value), digits)


def _first_error(rows: Iterable[dict[str, Any]], model: str) -> str:
    """First recorded error for one model, or an empty string."""
    for row in rows:
        if row.get("model") == model and row.get("error"):
            return str(row["error"])
    return ""


def _answer_block(model: Any, text: str) -> list[str]:
    """One model's answer: escaped 240-char preview plus the full text."""
    block = ['<div class="answer">', f'<p class="meta">{_esc(model)}</p>']
    if not text.strip():
        block.append('<p class="note">tidak ada jawaban</p>')
        block.append("</div>")
        return block
    preview = text[:ANSWER_PREVIEW_CHARS]
    marker = "…" if len(text) > ANSWER_PREVIEW_CHARS else ""
    block.append(f"<p>{_esc(preview)}{marker}</p>")
    body = _esc(text.replace("\r\n", "\n")).replace("\n", "<br>")
    block.append(f"<details><summary>Teks utuh</summary><p>{body}</p></details>")
    block.append("</div>")
    return block


def _csv_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _num(value: Any, digits: int = 2) -> str:
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(number):
        return "—"
    return f"{number:.{digits}f}"


def _pct(value: Any, digits: int = 1) -> str:
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(number):
        return "—"
    return f"{number * 100:.{digits}f}%"


def _bar(value: Any) -> str:
    try:
        ratio = float(value)
    except (TypeError, ValueError):
        ratio = 0.0
    if not math.isfinite(ratio):
        ratio = 0.0
    ratio = min(1.0, max(0.0, ratio))
    return f'<span class="bar"><span style="width:{ratio * 100:.1f}%"></span></span>'


if __name__ == "__main__":  # pragma: no cover - operator entry point
    raise SystemExit(main())
