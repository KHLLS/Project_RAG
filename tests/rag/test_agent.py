"""Tests for `rag.agent`: SatuSenti-style tool-calling ReAct loop."""

from __future__ import annotations

import json

from rag import agent
from rag.retrieve import Chunk, Recipe


def _recipe(recipe_id="sapi:7", title="Rendang Daging"):
    return Recipe(
        recipe_id=recipe_id,
        title=title,
        category="sapi",
        source_url="https://cookpad.com/id/resep/7",
        loves=12,
        distance=0.1,
        chunks=(Chunk("bahan", f"{title} -- 500 gr daging sapi"),),
    )


def test_agent_calls_cari_resep_and_returns_final_answer():
    calls = []
    seen_queries = []

    def fake_complete(messages, tools=None):
        calls.append(messages)
        if len(calls) == 1:
            return {
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "cari_resep",
                            "arguments": json.dumps({"queries": ["Rendang", "Ayam Pop"]}),
                        },
                    }
                ],
            }
        return {"content": "Ini pilihan masakan Padang: 1. Rendang Daging."}

    def fake_retrieve(query, *, recipe_id=None, extra_queries=None):
        seen_queries.append((query, extra_queries))
        return [_recipe()]

    result = agent.run_agent(
        "resep masakan padang",
        chat_completion_fn=fake_complete,
        retrieve_fn=fake_retrieve,
    )

    assert seen_queries == [("resep masakan padang", ["Rendang", "Ayam Pop"])]
    assert "Rendang Daging" in result.answer
    assert len(result.recipes) == 1
    assert result.used_tools is True


def test_agent_calls_jelajahi_koleksi_and_forwards_history():
    calls = []

    def fake_complete(messages, tools=None):
        calls.append(messages)
        if len(calls) == 1:
            return {
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_b",
                        "type": "function",
                        "function": {"name": "jelajahi_koleksi", "arguments": "{}"},
                    }
                ],
            }
        return {"content": "Di koleksi ada kategori ayam, sapi, dan tempe."}

    result = agent.run_agent(
        "ada apa saja memangnya?",
        history=[{"role": "user", "content": "resep masakan padang"}],
        chat_completion_fn=fake_complete,
        browse_fn=lambda: "- sapi: misalnya Rendang Daging",
    )

    assert calls[0][1] == {"role": "user", "content": "resep masakan padang"}
    assert "sapi" in result.context
    assert "ayam" in result.answer


def test_agent_forces_final_answer_without_tools_after_max_steps():
    calls = []

    def fake_complete(messages, tools=None):
        calls.append(tools)
        if tools:
            return {
                "content": "",
                "tool_calls": [
                    {
                        "id": f"call_{len(calls)}",
                        "type": "function",
                        "function": {"name": "jelajahi_koleksi", "arguments": "{}"},
                    }
                ],
            }
        return {"content": "Ini ringkasan koleksi yang sudah saya kumpulkan."}

    result = agent.run_agent(
        "ada apa saja?",
        chat_completion_fn=fake_complete,
        browse_fn=lambda: "- sapi: Rendang",
    )

    assert len(calls) == agent.MAX_AGENT_STEPS + 1
    assert calls[-1] is None
    assert "ringkasan koleksi" in result.answer


def test_scale_ingredients_and_agent_tool():
    out = agent.scale_ingredients(
        5,
        [
            "1 kg daging sapi",
            "2 btg serai",
            "2 bungkus bumbu instan",
            "1 liter santan",
            "garam secukupnya",
        ],
    )
    assert "5 kg daging sapi" in out
    assert "6,8 btg serai" in out
    assert "6,8 bungkus bumbu instan" in out
    assert "4 liter santan" in out
    assert "garam secukupnya" in out

    calls = []

    def fake_complete(messages, tools=None):
        calls.append(messages)
        if len(calls) == 1:
            return {
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_s",
                        "type": "function",
                        "function": {
                            "name": "hitung_skala_takaran",
                            "arguments": json.dumps(
                                {"faktor": 5, "takaran": ["1 kg daging", "2 bungkus bumbu instan"]}
                            ),
                        },
                    }
                ],
            }
        return {"content": "Estimasi untuk 5 kg daging: sekitar 6,8 bungkus bumbu instan."}

    result = agent.run_agent(
        "kalau 5 kg daging berapa bumbunya?",
        chat_completion_fn=fake_complete,
    )
    assert "6,8 bungkus bumbu instan" in result.context
    assert "6,8 bungkus" in result.answer
