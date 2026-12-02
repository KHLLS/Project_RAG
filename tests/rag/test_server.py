"""Tests for `rag.server`: HTTP backend seam for Railway deployment."""

from __future__ import annotations

import base64

from rag import answer as rag_answer, server


def test_handle_ask_forwards_fields_and_serializes_answer(monkeypatch):
    seen = {}

    def fake_answer(query, last_recipe_id=None, **kwargs):
        seen["query"] = query
        seen["last_recipe_id"] = last_recipe_id
        seen.update(kwargs)
        return rag_answer.Answer(
            "Ini resepnya.",
            (rag_answer.Source("sapi:1", "Rendang", "https://example.com", 5),),
            "pass",
            "sapi:1",
            discovery=False,
        )

    monkeypatch.setattr(rag_answer, "answer", fake_answer)
    out = server.handle_ask(
        {
            "query": "resep rendang",
            "in_conversation": True,
            "image_b64": base64.b64encode(b"img").decode("ascii"),
            "image_mime": "image/png",
        }
    )

    assert seen["query"] == "resep rendang"
    assert seen["in_conversation"] is True
    assert seen["image"] == (b"img", "image/png")
    assert out["route"] == "pass"
    assert out["sources"][0]["recipe_id"] == "sapi:1"


def test_authorized_checks_bearer_token_when_configured():
    assert server._authorized({}, "") is True
    assert server._authorized({}, "secret") is False
    assert server._authorized({"Authorization": "Bearer wrong"}, "secret") is False
    assert server._authorized({"Authorization": "Bearer secret"}, "secret") is True
