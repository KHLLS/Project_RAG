"""Contract tests for `evals.model_compare`.

No network, no database and no `main()`: every test calls the module's pure
helpers with small in-memory fixtures, the same way `tests/evals/test_recall.py`
feeds the selector rows directly. The gateway, the guardrail and the embedding
client are never touched here.
"""

import json

import pytest

from evals import model_compare as mc


# --- balanced folds ---------------------------------------------------------


def test_balanced_folds_covers_every_position_exactly_once():
    folds = mc.balanced_folds(23, 5)

    assert sorted(position for fold in folds for position in fold) == list(range(23))


def test_balanced_folds_sizes_differ_by_at_most_one():
    for count, folds in ((23, 5), (100, 5), (7, 5), (5, 5)):
        sizes = [len(fold) for fold in mc.balanced_folds(count, folds)]

        assert sum(sizes) == count
        assert max(sizes) - min(sizes) <= 1


def test_balanced_folds_is_deterministic_for_a_seed():
    assert mc.balanced_folds(40, 5) == mc.balanced_folds(40, 5)
    assert mc.balanced_folds(40, 5, seed=7) != mc.balanced_folds(40, 5, seed=42)


def test_balanced_folds_rejects_a_non_positive_fold_count():
    with pytest.raises(ValueError, match="lipatan"):
        mc.balanced_folds(10, 0)


def test_fold_assignment_is_one_based_and_matches_the_buckets():
    folds = mc.balanced_folds(11, 4, seed=42)
    assignment = mc.fold_assignment(11, 4, seed=42)

    assert len(assignment) == 11
    assert set(assignment) == {1, 2, 3, 4}
    for number, positions in enumerate(folds, start=1):
        assert all(assignment[position] == number for position in positions)


def test_fold_assignment_leaves_empty_folds_when_queries_are_fewer():
    assignment = mc.fold_assignment(3, 5)

    assert len(assignment) == 3
    assert all(1 <= fold <= 5 for fold in assignment)


# --- cosine ranking ---------------------------------------------------------


def test_cosine_ranks_the_closest_vector_first():
    matrix = mc.normalize_rows([[1.0, 0.0], [0.0, 1.0], [1.0, 1.0]])

    assert mc.rank_by_cosine([0.9, 0.1], matrix, k=3) == [0, 2, 1]


def test_zero_title_vector_scores_zero_and_ranks_last():
    matrix = mc.normalize_rows([[1.0, 0.0], [0.0, 0.0], [1.0, 1.0]])

    assert mc.normalize_rows(matrix)[1].tolist() == [0.0, 0.0]
    assert mc.rank_by_cosine([1.0, 0.0], matrix, k=3) == [0, 2, 1]


def test_zero_query_scores_zero_for_every_title_and_keeps_index_order():
    matrix = mc.normalize_rows([[1.0, 0.0], [0.5, 0.5]])

    assert mc.rank_by_cosine([0.0, 0.0], matrix, k=2) == [0, 1]


def test_rank_never_returns_more_indices_than_there_are_titles():
    matrix = mc.normalize_rows([[1.0, 0.0], [0.0, 1.0]])

    assert mc.rank_by_cosine([1.0, 0.0], matrix, k=5) == [0, 1]


def test_rank_rejects_a_non_positive_k():
    with pytest.raises(ValueError, match="k harus"):
        mc.rank_by_cosine([1.0], [[1.0]], k=0)


def test_mismatched_query_and_matrix_dimensions_are_rejected():
    with pytest.raises(ValueError, match="dimensi"):
        mc.cosine_scores([1.0, 0.0], [[1.0]])


def test_hit_rule_uses_the_recall_jaccard_threshold():
    matches = mc.top_matches(
        "Ayam Bakar", [0, 1], ["Ayam Bakar Pedas", "Sate Kambing"]
    )

    assert matches[0]["jaccard"] == round(2 / 3, 4)
    assert mc.is_hit(matches) is True
    assert mc.is_hit(mc.top_matches("Ayam Bakar", [0], ["Sate Kambing"])) is False


# --- aggregation ------------------------------------------------------------


def test_summarize_reports_mean_min_max_and_sample_stdev():
    stats = mc.summarize([1.0, 2.0, 3.0])

    assert stats == {
        "n": 3,
        "mean": pytest.approx(2.0),
        "min": 1.0,
        "max": 3.0,
        "stdev": pytest.approx(1.0),
    }


def test_summarize_skips_missing_signals():
    stats = mc.summarize([None, 0.5, None, 1.5])

    assert stats["n"] == 2
    assert stats["mean"] == pytest.approx(1.0)
    assert stats["min"] == 0.5
    assert stats["max"] == 1.5


def test_summarize_of_a_single_sample_has_zero_stdev():
    assert mc.summarize([0.25])["stdev"] == 0.0


def test_summarize_of_no_samples_is_zeroed():
    assert mc.summarize([]) == {
        "n": 0,
        "mean": 0.0,
        "min": 0.0,
        "max": 0.0,
        "stdev": 0.0,
    }


def test_recall_spread_ignores_folds_that_never_got_a_query():
    stats = mc.summarize_embedding(
        [{"fold": 1, "verdict": "hit"}],
        folds=5,
        dim=8,
        batch_size=64,
        index_latency=[0.1],
        query_latency=[0.1],
        index_titles=10,
    )

    assert len(stats["folds"]) == 5
    assert stats["recall_at_5"] == {
        "n": 1,
        "mean": 1.0,
        "min": 1.0,
        "max": 1.0,
        "stdev": 0.0,
    }


# --- batching ---------------------------------------------------------------


def test_embed_batches_caps_each_request_at_the_production_batch_size():
    sent = []

    def fake_embed(model, texts, *, batch_size):
        sent.append(list(texts))
        return [[float(len(text))] for text in texts]

    vectors, latencies = mc.embed_batches(
        object(), [f"judul-{number}" for number in range(140)], embed_fn=fake_embed
    )

    assert [len(batch) for batch in sent] == [64, 64, 12]
    assert len(vectors) == 140
    assert len(latencies) == 3


# --- context selection ------------------------------------------------------


def row(recipe_id, title, category=None, ingredients="bahan", steps="langkah"):
    return {
        "recipe_id": recipe_id,
        "category": category or recipe_id.split(":")[0],
        "title": title,
        "ingredients": ingredients,
        "steps": steps,
        "loves": 0,
        "source_url": f"https://cookpad.com/{recipe_id}",
    }


def test_select_recipes_prefers_a_focused_title_over_a_longer_overlap():
    rows = [
        row("tahu:2", "Cara membuat tahu bakso ayam goreng krenyes, resep asli"),
        row("ayam:1", "Ayam Goreng Tepung"),
    ]

    picked = mc.select_recipes(rows, "resep ayam goreng", limit=1)

    assert [item["recipe_id"] for item in picked] == ["ayam:1"]


def test_select_recipes_ignores_question_filler_words():
    rows = [
        row("ayam:1", "Ayam Bakar Pedas Manis Resep :Nila Sari"),
        row("ikan:2", "Ikan Kembung Bakar"),
    ]

    picked = mc.select_recipes(rows, "resep ikan bakar", limit=1)

    assert [item["recipe_id"] for item in picked] == ["ikan:2"]


def test_select_recipes_breaks_ties_on_recipe_id():
    rows = [row("ikan:9", "Ikan Bakar"), row("ikan:3", "Ikan Bakar")]

    picked = mc.select_recipes(rows, "ikan bakar", limit=2)

    assert [item["recipe_id"] for item in picked] == ["ikan:3", "ikan:9"]


def test_select_recipes_skips_rows_without_ingredients_and_steps():
    rows = [
        row("ayam:1", "Ayam Goreng", ingredients="", steps=""),
        row("ayam:2", "Ayam Goreng"),
    ]

    picked = mc.select_recipes(rows, "ayam goreng", limit=3)

    assert [item["recipe_id"] for item in picked] == ["ayam:2"]


# --- secret hygiene ---------------------------------------------------------


def test_error_note_keeps_the_class_and_caps_the_message_at_120_characters():
    note = mc.error_note(RuntimeError("x " * 300))

    assert note.startswith("RuntimeError: ")
    assert note == "RuntimeError: " + ("x " * 60)


def test_error_note_redacts_the_configured_key():
    key = "sk-live-suppersecret-0123456789"

    note = mc.error_note(RuntimeError(f"gateway rejected Bearer {key}"), secrets=(key,))

    assert key not in note
    assert "0123456789" not in note
    assert "[redacted]" in note


def test_redact_drops_a_key_shaped_token_that_was_never_configured():
    cleaned = mc.redact("failed with sk-live-abc123456789")

    assert "sk-live-abc123456789" not in cleaned
    assert "[redacted]" in cleaned


# --- HTML and JSON output ---------------------------------------------------


def chat_row(error="", verdict="pass", model="deepseek-v4.1-flash"):
    return {
        "part": "a",
        "model": model,
        "question": "resep rendang daging sapi",
        "fold": None,
        "repeat": 1,
        "verdict": verdict,
        "grounded": 0.9,
        "fabrication": 0.8,
        "latency_s": 3.21,
        "words": 120,
        "error": error,
    }


def report(models=("deepseek-v4.1-flash",), rows=None):
    rows = list(rows or [chat_row()])
    summary = {model: mc.summarize_chat(rows, ["resep rendang daging sapi"]) for model in models}
    return {
        "generated_at": "2026-12-01T00:00:00+00:00",
        "git_head": "298bf9f",
        "parts": {
            "a": {"models": list(models), "rows": rows, "summary": summary},
            "b": {
                "models": ["qwen3-embedding-0.6b"],
                "folds": 2,
                "rows": [],
                "summary": {
                    "qwen3-embedding-0.6b": mc.summarize_embedding(
                        [
                            {"fold": 1, "verdict": "hit"},
                            {"fold": 2, "verdict": "miss"},
                        ],
                        folds=2,
                        dim=1024,
                        batch_size=64,
                        index_latency=[0.4],
                        query_latency=[0.2],
                        index_titles=11094,
                    )
                },
            },
        },
    }


def test_html_escapes_model_names_questions_and_errors():
    hostile = "<script>alert('x')</script>"
    rows = [
        chat_row(model=hostile, error="<img src=x onerror=alert(1)>"),
        chat_row(),
    ]
    page = mc.render_html(report(models=(hostile, "deepseek-v4.1-flash"), rows=rows))

    assert "<script" not in page.lower()
    assert "&lt;script&gt;" in page
    assert "<img" not in page
    assert "&lt;img" in page


def test_html_is_standalone_without_cdn_or_javascript():
    page = mc.render_html(report())

    assert "<script" not in page.lower()
    assert "http://" not in page and "https://" not in page
    assert "<style>" in page
    assert "Bagian A" in page and "Bagian B" in page


def test_report_artifacts_cannot_carry_a_configured_key():
    key = "knr-live-abcdefghijklmnopqrstuvwxyz012345"
    note = mc.error_note(RuntimeError(f"boom {key}"), secrets=(key,))
    rows = [chat_row(error=note, verdict="error")]

    document = report(rows=rows)
    blob = json.dumps(document, ensure_ascii=False) + mc.render_html(document)

    assert key not in blob
    assert "abcdefghijklmnopqrstuvwxyz012345" not in blob
