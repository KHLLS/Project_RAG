"""LangChain (`langchain-core`) orchestration adapters for the RAG pipeline (ADR 0006).

Wraps `rag.retrieve` as a `BaseRetriever` and `rag.client` as a `BaseChatModel`,
composed with `ChatPromptTemplate` and `StrOutputParser` into an LCEL chain.
System One (`jev-1.14`) remains outside the chain as pre-/post-gates.
Seam for injected `retrieve_fn`/`chat_fn`; production bypasses it via `rag.agent.run_agent`.
"""

from __future__ import annotations

from typing import Any, Callable

from langchain_core.callbacks import (
    CallbackManagerForLLMRun,
    CallbackManagerForRetrieverRun,
)
from langchain_core.documents import Document
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.output_parsers import StrOutputParser
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.retrievers import BaseRetriever
from langchain_core.runnables import Runnable
from pydantic import Field

from prompts import chef

from . import client, retrieve as retrieve_module

RetrieveFn = Callable[..., list[Any]]
ChatFn = Callable[..., str]


class RecipeRetriever(BaseRetriever):
    """LangChain retriever wrapping the PostgreSQL hybrid vector+trigram seam."""

    retrieve_fn: RetrieveFn = Field(default=retrieve_module.retrieve)
    recipe_id: str | None = None
    extra_queries: list[str] = Field(default_factory=list)

    def _get_relevant_documents(
        self,
        query: str,
        *,
        run_manager: CallbackManagerForRetrieverRun | None = None,
    ) -> list[Document]:
        # Extra dish names are passed only when there are some, so a retrieve
        # function that does not know about them keeps its two-argument shape.
        extra = {"extra_queries": self.extra_queries} if self.extra_queries else {}
        recipes = self.retrieve_fn(query, recipe_id=self.recipe_id, **extra)
        return [
            Document(
                page_content=chef.render_context([recipe]),
                metadata={
                    "recipe_id": recipe.recipe_id,
                    "title": recipe.title,
                    "category": recipe.category,
                    "source_url": recipe.source_url,
                    "loves": recipe.loves,
                    "recipe": recipe,
                },
            )
            for recipe in recipes
        ]


def recipes_from_documents(documents: list[Document]) -> list[Any]:
    """Extract the underlying `Recipe` objects preserved on retrieved `Document`s."""
    return [doc.metadata["recipe"] for doc in documents if "recipe" in doc.metadata]


class OpenCodeChatModel(BaseChatModel):
    """LangChain chat model adapter over `rag.client.chat` (OpenCode Go)."""

    chat_fn: ChatFn = Field(default=client.chat)

    @property
    def _llm_type(self) -> str:
        return "opencode-go-chat"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        payload = [_message_dict(message) for message in messages]
        text = self.chat_fn(payload)
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=text))])


def _message_dict(message: BaseMessage) -> dict[str, str]:
    if isinstance(message, SystemMessage):
        role = "system"
    elif isinstance(message, HumanMessage):
        role = "user"
    elif isinstance(message, AIMessage):
        role = "assistant"
    else:
        role = "user"
    content = message.content if isinstance(message.content, str) else str(message.content)
    return {"role": role, "content": content}


def build_prompt() -> ChatPromptTemplate:
    """Prompt template holding the versioned Asisten Resep instructions."""
    escaped_system = chef.CHEF_SYSTEM_PROMPT.replace("{", "{{").replace("}", "}}")
    return ChatPromptTemplate.from_messages(
        [
            ("system", escaped_system),
            ("human", "RESEP KONTEKS:\n{context}\n\nPERTANYAAN PENGGUNA:\n{question}"),
        ]
    )


def build_generation_chain(*, chat_fn: ChatFn | None = None) -> Runnable[dict[str, str], str]:
    """LCEL generation chain: `ChatPromptTemplate | OpenCodeChatModel | StrOutputParser`."""
    return build_prompt() | OpenCodeChatModel(chat_fn=chat_fn or client.chat) | StrOutputParser()
