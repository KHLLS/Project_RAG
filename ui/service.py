"""The one seam between the surface and the RAG core.

Streamlit never imports `rag.answer` directly: tests replace `ask` to drive every
route without a database, a network call or a Kenari key.
"""

from __future__ import annotations

from rag.answer import Answer, answer


def ask(query: str, last_recipe_id: str | None) -> Answer:
    return answer(query, last_recipe_id=last_recipe_id)
