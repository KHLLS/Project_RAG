"""Tests for sidebar model manager, switching active model, and compare mode."""

from __future__ import annotations

from pathlib import Path

import pytest

from rag.answer import Answer
from support import pass_answer

app_testing = pytest.importorskip("streamlit.testing.v1")

ROOT = Path(__file__).resolve().parents[2]
APP = str(ROOT / "ui" / "app.py")


def test_add_model_and_compare_models(monkeypatch) -> None:
    from rag import answer as rag_answer

    seen_models: list[str | None] = []

    def fake_answer(prompt: str, last_recipe_id=None, **kwargs) -> Answer:
        model = kwargs.get("model")
        seen_models.append(model)
        return pass_answer(answer=f"Jawaban dari {model or 'default'} untuk {prompt}")

    monkeypatch.setattr(rag_answer, "answer", fake_answer)
    monkeypatch.delenv("BACKEND_URL", raising=False)

    at = app_testing.AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    assert len(at.session_state["models"]) == 1

    # Add a custom model in sidebar
    at.text_input(key="new_model_id").set_value("glm-5")
    at.text_input(key="new_model_label").set_value("GLM-5")
    at.button(key="add_model_btn").click().run()
    assert not at.exception
    assert len(at.session_state["models"]) == 2
    assert at.session_state["active_model"] == "GLM-5"

    # Switch to compare mode and run comparison on both models
    at.toggle(key="compare_mode").set_value(True).run()
    assert not at.exception
    at.text_input(key="compare_prompt").set_value("Resep rendang")
    at.run()
    at.button(key="run_compare_btn").click().run()
    assert not at.exception

    results = at.session_state["compare_results"]
    assert len(results) == 1
    assert results[0]["prompt"] == "Resep rendang"
    rows = results[0]["rows"]
    assert len(rows) == 2
    assert {r["model"] for r in rows} == {"deepseek-v4.1-flash", "glm-5"}
    assert all(r["route"] == "pass" and r["words"] > 0 and r["latency_s"] >= 0 for r in rows)
    assert set(seen_models) == {None, "glm-5"}
