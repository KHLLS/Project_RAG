"""Contract tests for ingest.chunk: CSV reading, held-out split, chunk building.

Seams under test are the three public functions only. `token_len` is injected so
no embedding model is downloaded here.
"""

import csv

from db.ingest.chunk import iter_recipes, make_chunks, split_heldout

HEADER = ["Title", "Ingredients", "Steps", "Loves", "URL"]
LIMIT = 128


def _words(text):
    """Stub tokenizer: one token per whitespace-separated word."""
    return len(text.split())


def _write_csv(directory, category, rows):
    path = directory / f"dataset-{category}.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADER)
        writer.writerows(rows)
    return path


def _norm(title):
    return " ".join(title.split()).lower()


def test_complete_rows_yield_two_chunks_each(tmp_path):
    _write_csv(
        tmp_path,
        "ayam",
        [
            ["Ayam Woku", "Ayam--Jeruk Nipis", "Cuci ayam. Tumis bumbu.", "1", "/id/resep/1"],
            ["Ayam Bakar", "Ayam--Kecap", "Lumuri ayam. Bakar.", "2", "/id/resep/2"],
            ["Ayam Goreng", "Ayam--Bawang", "Baluri tepung. Goreng.", "3", "/id/resep/3"],
        ],
    )

    recipes = list(iter_recipes(tmp_path))
    chunks = [chunk for recipe in recipes for chunk in make_chunks(recipe, token_len=_words)]

    assert [recipe["loves"] for recipe in recipes] == [1, 2, 3]
    assert len(chunks) == 6
    assert {chunk["chunk_type"] for chunk in chunks} == {"bahan", "langkah"}
    pairs = [(chunk["recipe_id"], chunk["chunk_type"]) for chunk in chunks]
    assert len(set(pairs)) == len(pairs) == 6


def test_empty_steps_yields_exactly_one_lengkap_chunk(tmp_path):
    _write_csv(
        tmp_path,
        "tempe",
        [["Tempe Orek", "Tempe--Kecap Manis", "   ", "0", "/id/resep/9"]],
    )

    recipe = next(iter_recipes(tmp_path))
    chunks = make_chunks(recipe, token_len=_words)

    assert len(chunks) == 1
    assert chunks[0]["chunk_type"] == "lengkap"
    assert "Tempe" in chunks[0]["content"]
    assert "Kecap Manis" in chunks[0]["content"]


def test_same_title_in_different_case_stays_on_one_side(tmp_path):
    _write_csv(
        tmp_path,
        "sapi",
        [
            ["Sate Sapi", "Daging--Kecap", "Bakar sate.", "1", "/u/1"],
            ["sate sapi", "Daging--Kecap", "Bakar sate.", "2", "/u/2"],
            ["SATE SAPI ", "Daging--Kecap", "Bakar sate.", "3", "/u/3"],
            ["Gado-Gado", "Sayur--Kacang", "Rebus sayur.", "4", "/u/4"],
        ],
    )
    rows = list(iter_recipes(tmp_path))

    index_rows, heldout_rows, _ = split_heldout(rows, _words, seed=42, fraction=0.5)

    index_titles = {_norm(row["title"]) for row in index_rows}
    heldout_titles = {_norm(row["title"]) for row in heldout_rows}
    assert index_titles & heldout_titles == set()

    sate_ids = {row["recipe_id"] for row in rows if _norm(row["title"]) == "sate sapi"}
    assert len(sate_ids) == 3
    assert sate_ids <= {row["recipe_id"] for row in heldout_rows}

    _, heldout_again, _ = split_heldout(rows, _words, seed=42, fraction=0.5)
    assert [row["recipe_id"] for row in heldout_again] == [
        row["recipe_id"] for row in heldout_rows
    ]


def test_title_shared_across_categories_never_leaks(tmp_path):
    _write_csv(
        tmp_path,
        "ayam",
        [["Sambal Goreng", "Ayam--Cabai", "Goreng.", "0", "/a/1"]],
    )
    tahu_rows = [["sambal goreng", "Tahu--Cabai", "Goreng.", "0", "/t/1"]]
    tahu_rows += [
        [f"Tahu Biasa {number}", "Tahu--Garam", "Rebus.", "0", f"/t/{number}"]
        for number in range(2, 101)
    ]
    _write_csv(tmp_path, "tahu", tahu_rows)
    rows = list(iter_recipes(tmp_path))

    index_rows, heldout_rows, _ = split_heldout(rows, _words, seed=42, fraction=0.05)

    index_titles = {_norm(row["title"]) for row in index_rows}
    heldout_titles = {_norm(row["title"]) for row in heldout_rows}
    assert index_titles & heldout_titles == set()
    shared = {row["recipe_id"] for row in rows if _norm(row["title"]) == "sambal goreng"}
    assert len(shared) == 2
    assert shared <= {row["recipe_id"] for row in heldout_rows}


def test_recipe_id_does_not_collide_across_categories(tmp_path):
    _write_csv(tmp_path, "ayam", [["Ayam Kecap", "Ayam--Kecap", "Masak.", "0", "/a"]])
    _write_csv(tmp_path, "ikan", [["Ikan Kecap", "Ikan--Kecap", "Masak.", "0", "/b"]])

    rows = list(iter_recipes(tmp_path))
    ids = [row["recipe_id"] for row in rows]

    assert len(ids) == 2
    assert len(set(ids)) == 2
    assert {row["category"] for row in rows} == {"ayam", "ikan"}


def test_content_is_title_prefixed_and_within_token_limit(tmp_path):
    ingredients = "--".join(f"bahan item {number} secukupnya" for number in range(60))
    _write_csv(
        tmp_path,
        "sapi",
        [["Rendang Panjang", ingredients, "Masak. Aduk.", "0", "/r"]],
    )

    recipe = next(iter_recipes(tmp_path))
    chunks = make_chunks(recipe, token_len=_words)

    for chunk in chunks:
        assert chunk["content"].startswith("Rendang Panjang")
        assert _words(chunk["content"]) <= LIMIT

    bahan = next(chunk for chunk in chunks if chunk["chunk_type"] == "bahan")
    assert bahan["truncated"] is True
    body = bahan["content"].split("\n", 1)[1]
    kept_items = body.split(" -- ")
    original_items = [f"bahan item {number} secukupnya" for number in range(60)]
    assert all(item in original_items for item in kept_items[:-1])
    assert original_items[0] in kept_items


def test_oversized_single_item_is_cut_at_word_boundary(tmp_path):
    steps = " ".join(["Langkah"] * 300)
    _write_csv(tmp_path, "tempe", [["Tempe Panjang", "Tempe", steps, "0", "/t"]])

    recipe = next(iter_recipes(tmp_path))
    chunk = next(
        chunk for chunk in make_chunks(recipe, token_len=_words)
        if chunk["chunk_type"] == "langkah"
    )

    assert _words(chunk["content"]) <= LIMIT
    body = chunk["content"].split("\n", 1)[1]
    assert body.split(" ")[-1] == "Langkah"
    assert chunk["truncated"] is True


def test_oversized_title_keeps_part_of_title_and_body(tmp_path):
    title = " ".join(["Judul"] * 130)
    ingredients = "--".join(f"bahan {number} halus" for number in range(40))
    _write_csv(tmp_path, "kambing", [[title, ingredients, "Masak.", "0", "/k"]])

    recipe = next(iter_recipes(tmp_path))
    bahan = next(
        chunk
        for chunk in make_chunks(recipe, token_len=_words)
        if chunk["chunk_type"] == "bahan"
    )

    head, separator, body = bahan["content"].partition("\n")
    assert _words(bahan["content"]) <= LIMIT
    assert separator == "\n"
    assert head and head != title and title.startswith(head)
    assert set(head.split()) == {"Judul"}
    assert body.strip()
    assert body.split()[-1].isalnum()
    assert "bahan" in body
    assert bahan["truncated"] is True


def test_report_counts_rows_and_chunk_types(tmp_path):
    _write_csv(
        tmp_path,
        "udang",
        [
            ["Udang Saus", "Udang--Saus", "Tumis udang.", "0", "/u/1"],
            ["Udang Bakar", "Udang--Jeruk", "Bakar udang.", "0", "/u/2"],
            ["Udang Goreng", "Udang--Tepung", "Goreng udang.", "0", "/u/3"],
            ["Udang Kukus", "Udang--Jahe", "", "0", "/u/4"],
            ["Udang Rebus", "", "Rebus udang.", "0", "/u/5"],
        ],
    )
    rows = list(iter_recipes(tmp_path))

    index_rows, heldout_rows, report = split_heldout(rows, _words, seed=7, fraction=0.2)

    assert set(report) >= {
        "total",
        "bahan",
        "langkah",
        "lengkap",
        "heldout",
        "index",
        "truncated",
    }
    assert report["total"] == 5
    assert report["bahan"] == 3
    assert report["langkah"] == 3
    assert report["lengkap"] == 2
    assert report["index"] == len(index_rows)
    assert report["heldout"] == len(heldout_rows)
    assert report["index"] + report["heldout"] == report["total"]
    assert 0 < report["heldout"] < report["total"]


def test_report_counts_truncated_chunks_from_index_rows_only(tmp_path):
    long_body = "--".join(f"bahan item {number} secukupnya" for number in range(60))
    _write_csv(
        tmp_path,
        "kambing",
        [
            ["Kambing Kecap", "Kambing--Kecap", "Masak.", "0", "/k/1"],
            ["Kambing Panjang", long_body, "Masak.", "0", "/k/2"],
        ],
    )
    rows = list(iter_recipes(tmp_path))

    _, all_heldout, heldout_report = split_heldout(
        rows, _words, seed=1, fraction=1.0
    )
    assert len(all_heldout) == 2
    assert heldout_report["index"] == 0
    assert heldout_report["truncated"] == 0

    _, none_heldout, index_report = split_heldout(rows, _words, seed=1, fraction=0.0)
    assert none_heldout == []
    assert index_report["index"] == 2
    assert index_report["truncated"] == 1


def test_unparseable_loves_defaults_to_zero(tmp_path):
    _write_csv(tmp_path, "ikan", [["Ikan Asin", "Ikan--Garam", "Goreng.", "n/a", "/i"]])

    recipe = next(iter_recipes(tmp_path))

    assert recipe["loves"] == 0
