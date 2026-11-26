"""Tests for `rag.chain` (ADR 0006 LangChain orchestration adapters)."""

from __future__ import annotations

from langchain_core.documents import Document
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from prompts import chef
from rag.chain import (
    OpenCodeChatModel,
    RecipeRetriever,
    build_generation_chain,
    build_prompt,
    recipes_from_documents,
)
from rag.retrieve import Chunk, Recipe


def _sample_recipe(recipe_id: str = "sapi:7", title: str = "Rendang Sapi") -> Recipe:
    return Recipe(
        recipe_id=recipe_id,
        title=title,
        category="sapi",
        source_url="https://cookpad.com/id/resep/7",
        loves=12,
        distance=0.1,
        chunks=(
            Chunk("bahan", f"{title} -- 500 g daging sapi"),
            Chunk("langkah", f"{title} -- Ungkep hingga empuk."),
        ),
    )


def test_recipe_retriever_wraps_recipes_as_langchain_documents():
    seen = []

    def fake_retrieve(query, recipe_id=None):
        seen.append((query, recipe_id))
        return [_sample_recipe()]

    retriever = RecipeRetriever(retrieve_fn=fake_retrieve, recipe_id="sapi:7")
    docs = retriever.invoke("berapa lama?")

    assert seen == [("berapa lama?", "sapi:7")]
    assert len(docs) == 1
    assert isinstance(docs[0], Document)
    assert "Rendang Sapi" in docs[0].page_content
    assert docs[0].metadata["recipe_id"] == "sapi:7"
    assert docs[0].metadata["source_url"] == "https://cookpad.com/id/resep/7"
    assert recipes_from_documents(docs)[0].recipe_id == "sapi:7"


def test_recipe_retriever_passes_expanded_queries_only_when_present():
    seen = []

    def fake_retrieve(query, recipe_id=None, **kwargs):
        seen.append(kwargs)
        return [_sample_recipe()]

    RecipeRetriever(retrieve_fn=fake_retrieve).invoke("apa saja")
    RecipeRetriever(
        retrieve_fn=fake_retrieve, extra_queries=["Semur daging", "Rawon"]
    ).invoke("yang mirip rendang")

    assert seen == [{}, {"extra_queries": ["Semur daging", "Rawon"]}]


def test_opencode_chat_model_maps_roles_and_returns_chat_result():
    seen = []

    def fake_chat(messages):
        seen.append(messages)
        return "Siap. Ini rendangnya."

    model = OpenCodeChatModel(chat_fn=fake_chat)
    assert model._llm_type == "opencode-go-chat"

    reply = model.invoke(
        [
            SystemMessage(content="sys"),
            HumanMessage(content="user"),
            AIMessage(content="prev"),
        ]
    )

    assert reply.content == "Siap. Ini rendangnya."
    assert seen == [
        [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "user"},
            {"role": "assistant", "content": "prev"},
        ]
    ]


def test_lcel_generation_chain_composes_prompt_model_and_parser():
    seen = []

    def fake_chat(messages):
        seen.append(messages)
        return "Bahan:\n- 500 g daging sapi\n\nCara:\n1. Masak."

    prompt = build_prompt()
    assert len(prompt.messages) == 2

    chain = build_generation_chain(chat_fn=fake_chat)
    output = chain.invoke({"context": "[1] Rendang Sapi", "question": "resep rendang"})

    assert output.startswith("Bahan:")
    assert seen[0][0] == {"role": "system", "content": chef.CHEF_SYSTEM_PROMPT}
    assert "[1] Rendang Sapi" in seen[0][1]["content"]
    assert "resep rendang" in seen[0][1]["content"]
