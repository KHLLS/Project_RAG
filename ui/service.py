"""The one seam between the surface and the RAG core.

Streamlit never imports `rag.answer` directly: tests replace `ask` to drive every
route without a database, a network call or a Kenari key.
"""

from __future__ import annotations

from rag.answer import Answer, answer


def ask(
    query: str,
    last_recipe_id: str | None,
    *,
    pinned: bool = False,
    in_conversation: bool = False,
    history: list[dict[str, str]] | None = None,
    image: tuple[bytes, str] | None = None,
) -> Answer:
    if pinned:
        return answer(
            query,
            pinned_recipe_id=last_recipe_id,
            in_conversation=in_conversation,
            history=history,
            image=image,
        )
    return answer(
        query,
        last_recipe_id=last_recipe_id,
        in_conversation=in_conversation,
        history=history,
        image=image,
    )
