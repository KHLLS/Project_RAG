"""Tests for `rag.expand`: dish names for recommendation questions, best effort."""

from __future__ import annotations

from rag import expand


def test_parse_strips_list_marks_and_limits_to_three():
    reply = "1. Semur daging\n- Rawon\n* Gulai sapi.\nSoto betawi"

    assert expand.parse_queries(reply) == ["Semur daging", "Rawon", "Gulai sapi"]


def test_parse_drops_blanks_duplicates_and_rambling_lines():
    reply = "Semur daging\n\nsemur daging\n" + "x" * 200

    assert expand.parse_queries(reply) == ["Semur daging"]


def test_expand_sends_the_question_with_the_dish_name_prompt():
    seen = []

    def chat(messages):
        seen.append(messages)
        return "Semur daging\nRawon"

    names = expand.expand_queries("yang mirip rendang tapi berkuah", chat_fn=chat)

    assert names == ["Semur daging", "Rawon"]
    assert seen[0][0] == {"role": "system", "content": expand.EXPAND_PROMPT}
    assert seen[0][1] == {"role": "user", "content": "yang mirip rendang tapi berkuah"}
    assert "tidak mau" in expand.EXPAND_PROMPT


def test_expand_returns_nothing_when_the_model_call_fails():
    def chat(messages):
        raise RuntimeError("down")

    assert expand.expand_queries("apa saja", chat_fn=chat) == []
