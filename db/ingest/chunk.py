"""Pure chunking helpers for the recipe corpus.

No database, no network, and no embedding model in this module. The tokenizer is
injected as `token_len(text) -> int`, so ingestion can pass the real model and
tests can pass a stub.

Chunk contract (spec A2, A3, A4, A6):
  * `Ingredients` and `Steps` become one `bahan` chunk and one `langkah` chunk.
  * A row with either column empty becomes a single `lengkap` chunk from the
    column that is filled. A row with both empty yields no chunk.
  * Every `content` starts with the recipe title and stays within
    `MAX_TOKENS` tokens. The tail past the limit is dropped at an item
    (`--`), sentence, or word boundary, in that order, so that the
    (`recipe_id`, `chunk_type`) uniqueness invariant holds: never more than
    one chunk per type per recipe. A title that alone exceeds the window is
    clipped at the same boundaries and keeps at most half the window, so the
    body still contributes.
"""

import csv
import math
import random
import re
from collections import Counter, defaultdict
from pathlib import Path

MAX_TOKENS = 128
ITEM_SEP = " -- "
TITLE_SEP = "\n"
CSV_HEADER = ["Title", "Ingredients", "Steps", "Loves", "URL"]
CSV_GLOB = "dataset-*.csv"
# Files are named `dataset-<kategori>.csv`; the chunk contract stores the
# category alone (`ayam`, `ikan`, ...), matching the eight categories in spec
# OPEN-4. The prefix is file-naming noise, not part of the id.
FILE_PREFIX = "dataset-"

_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


def iter_recipes(data_dir):
    """Yield one dict per CSV row, in file order, grouped by file name.

    Categories are read in sorted file order so repeated runs produce the same
    row sequence.
    """
    for path in sorted(Path(data_dir).glob(CSV_GLOB)):
        category = _category(path)
        with path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames != CSV_HEADER:
                raise ValueError(
                    f"{path.name}: unexpected header {reader.fieldnames}, "
                    f"expected {CSV_HEADER}"
                )
            for line_number, row in enumerate(reader, start=1):
                yield {
                    "recipe_id": f"{category}:{line_number}",
                    "category": category,
                    "title": (row["Title"] or "").strip(),
                    "ingredients": (row["Ingredients"] or "").strip(),
                    "steps": (row["Steps"] or "").strip(),
                    "loves": _to_int(row.get("Loves")),
                    "source_url": (row["URL"] or "").strip(),
                }


def split_heldout(rows, token_len, seed=42, fraction=0.05):
    """Split rows into (index_rows, heldout_rows, report).

    The split is per category and grouped by normalized title, so every row
    sharing a title lands on the same side. Grouping is global: a title held out
    in one category is held out in every category, otherwise a recipe with the
    same title in another file would leak into the index. Groups are visited in
    a fixed shuffled order derived from `seed` and the category name; a group is
    taken into the held-out side until at least `fraction` of that category's
    rows is held out. Whole groups mean the held-out share overshoots slightly
    rather than splitting a title across both sides.

    The report counts rows for `total`, `heldout`, `index` and chunk types
    (`bahan`, `langkah`, `lengkap`) over the whole corpus, independent of the
    split. `truncated` counts index chunks whose tail past MAX_TOKENS was
    dropped (spec A17), so it needs the same `token_len` the caller will embed
    with.
    """
    if not 0.0 <= fraction <= 1.0:
        raise ValueError(f"fraction must be within [0, 1], got {fraction}")

    rows = list(rows)
    groups = defaultdict(lambda: defaultdict(list))
    category_rows = Counter()
    for row in rows:
        groups[row["category"]][normalize_title(row["title"])].append(row)
        category_rows[row["category"]] += 1

    heldout_titles = set()
    for category in sorted(groups):
        titles = sorted(groups[category])
        candidates = [title for title in titles if title not in heldout_titles]
        random.Random(f"{seed}:{category}").shuffle(candidates)
        target = math.ceil(fraction * category_rows[category])
        taken = sum(
            len(groups[category][title])
            for title in titles
            if title in heldout_titles
        )
        for title in candidates:
            if taken >= target:
                break
            heldout_titles.add(title)
            taken += len(groups[category][title])

    index_rows = []
    heldout_rows = []
    for row in rows:
        if normalize_title(row["title"]) in heldout_titles:
            heldout_rows.append(row)
        else:
            index_rows.append(row)

    chunk_types = Counter()
    for row in rows:
        chunk_types.update(_chunk_types(row))

    report = {
        "total": len(rows),
        "bahan": chunk_types["bahan"],
        "langkah": chunk_types["langkah"],
        "lengkap": chunk_types["lengkap"],
        "heldout": len(heldout_rows),
        "index": len(index_rows),
        "truncated": sum(
            1
            for row in index_rows
            for chunk in make_chunks(row, token_len)
            if chunk["truncated"]
        ),
    }
    return index_rows, heldout_rows, report


def make_chunks(recipe, token_len):
    """Build the chunks for one recipe. Embedding is added by the caller."""
    chunk_types = _chunk_types(recipe)
    if chunk_types == ("bahan", "langkah"):
        bodies = (("bahan", recipe["ingredients"]), ("langkah", recipe["steps"]))
    elif chunk_types == ("lengkap",):
        bodies = (("lengkap", recipe["ingredients"] or recipe["steps"]),)
    else:
        return []

    chunks = []
    for chunk_type, body in bodies:
        content, truncated = _compose(recipe["title"], body, token_len)
        chunks.append(
            {
                "recipe_id": recipe["recipe_id"],
                "category": recipe["category"],
                "title": recipe["title"],
                "chunk_type": chunk_type,
                "content": content,
                "source_url": recipe["source_url"],
                "loves": recipe["loves"],
                "truncated": truncated,
            }
        )
    return chunks


def normalize_title(title):
    """Lowercase and collapse whitespace so title variants group together."""
    return " ".join(title.split()).lower()


def _category(path):
    return path.stem.removeprefix(FILE_PREFIX)


def _to_int(value):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


def _chunk_types(recipe):
    has_ingredients = bool(recipe["ingredients"])
    has_steps = bool(recipe["steps"])
    if has_ingredients and has_steps:
        return ("bahan", "langkah")
    if has_ingredients or has_steps:
        return ("lengkap",)
    return ()


def _compose(title, body, token_len):
    """Return (content, truncated): title-prefixed text within MAX_TOKENS.

    A title that alone overflows the window is clipped like any other oversized
    text and keeps at most half the window, so the body still lands in the
    chunk instead of being dropped along with the title (spec A4, A17).
    """
    head = title + TITLE_SEP
    title_truncated = token_len(head) > MAX_TOKENS
    if title_truncated:
        head = _fit_fragment("", title, token_len, limit=MAX_TOKENS // 2) + TITLE_SEP

    items = _split_items(body)
    kept = _longest_fitting(head, items, ITEM_SEP, token_len)
    truncated = title_truncated or len(kept) < len(items)
    if len(kept) < len(items):
        prefix = head + (ITEM_SEP.join(kept) + ITEM_SEP if kept else "")
        fragment = _fit_fragment(prefix, items[len(kept)], token_len)
        if fragment:
            kept.append(fragment)
    return (head + ITEM_SEP.join(kept)).rstrip(), truncated


def _split_items(body):
    return [item.strip() for item in body.split("--") if item.strip()]


def _fit_fragment(prefix, item, token_len, limit=MAX_TOKENS):
    """Longest leading fragment of one oversized item, at a natural boundary."""
    sentences = [part for part in _SENTENCE_RE.split(item) if part]
    if len(sentences) > 1:
        kept = _longest_fitting(prefix, sentences, " ", token_len, limit)
        if kept:
            return " ".join(kept)
    words = item.split()
    kept = _longest_fitting(prefix, words, " ", token_len, limit)
    if kept:
        return " ".join(kept)
    return _clip_chars(item, token_len, prefix=prefix, limit=limit)


def _longest_fitting(prefix, units, joiner, token_len, limit=MAX_TOKENS):
    """Longest prefix of `units` whose joined text fits after `prefix`.

    Token counts are monotonic in the number of units for a real tokenizer, but
    boundary merges can move the count by one. The final check keeps the
    MAX_TOKENS invariant exact rather than trusting the search.
    """
    low, high = 0, len(units)
    while low < high:
        middle = (low + high + 1) // 2
        if token_len(prefix + joiner.join(units[:middle])) <= limit:
            low = middle
        else:
            high = middle - 1
    while low and token_len(prefix + joiner.join(units[:low])) > limit:
        low -= 1
    return units[:low]


def _clip_chars(text, token_len, prefix="", limit=MAX_TOKENS):
    """Last resort for a single unbreakable token: cut characters, not words."""
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if token_len(prefix + text[:middle]) <= limit:
            low = middle
        else:
            high = middle - 1
    while low and token_len(prefix + text[:low]) > limit:
        low -= 1
    return text[:low]
