"""Fixtures shared by the UI tests. No database, network or Kenari key."""

from __future__ import annotations

import pytest

from rag.answer import Answer, Source

SOURCE = Source(
    recipe_id="sapi:7",
    title="Rendang Daging Sapi",
    source_url="https://cookpad.com/id/resep/7",
    loves=12,
)
RECIPE_TEXT = """Siap. Ini rendang daging sapi dari koleksi.

Bahan:
- 500 g daging sapi, potong 4 cm
- 1 liter santan dari 2 butir kelapa

Cara:
1. Haluskan bumbu.
2. Tumis bumbu sampai harum.
3. Masak sampai kuah mengering."""


class Recorder:
    """An `ask` stand-in that returns scripted answers and records the calls."""

    def __init__(self, *answers: Answer) -> None:
        self.answers = list(answers) or [pass_answer()]
        self.calls: list[tuple[str, str | None]] = []

    def __call__(self, prompt: str, last_recipe_id: str | None = None, **kwargs) -> Answer:
        self.calls.append((prompt, last_recipe_id))
        index = min(len(self.calls) - 1, len(self.answers) - 1)
        return self.answers[index]


def pass_answer(**overrides) -> Answer:
    fields = {
        "answer": RECIPE_TEXT,
        "sources": (SOURCE,),
        "route": "pass",
        "recipe_id": "sapi:7",
    }
    fields.update(overrides)
    return Answer(**fields)


@pytest.fixture
def recorder():
    return Recorder(pass_answer())
