"""The seam the backend calls: `answer(query, last_recipe_id=None) -> Answer`.

Order (spec A9, A10, A12, A15, persona spec):
1. a pick request without criteria ("bantu saya pilih resep yang pas", any
   phrasing in helper vocabulary) returns the four-point clarification copy.
   That copy is static and already approved, so it is exempt from the input
   gate, retrieval, the chef call and the output gate — this is not a new
   attribution step;
2. guardrail input (System One) — BLOCK/REVIEW return the standard answer and no
   chef LLM call is made;
3. retrieval, or the last recipe by id for a follow-up (only when
   `should_use_context` says so), without query rewriting; a discovery question
   (A18) always takes normal retrieval and leaves `Answer.recipe_id` empty so
   the UI never stores a context the answer did not settle on;
4. context plus citations, one chef chat call;
5. guardrail output on the final answer, not per token.

Failures are returned as a readable message with route `error`; no stack trace
reaches the caller. Logs carry route, recipe ids, latency and prompt version,
never a credential or the API key.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from guardrails import systemone
from prompts import chef

from . import client, retrieve as retrieve_module
from .config import ConfigError
from .db import DatabaseError
from .embed import EmbeddingIncompleteError
from .transport import KenariError

logger = logging.getLogger(__name__)

ROUTE_PASS = "pass"
ROUTE_REVIEW = "review"
ROUTE_BLOCK = "block"
ROUTE_EMPTY = "empty"
ROUTE_ERROR = "error"

# Spec `persona-profesional-tanya-resep`: a pick request whose only words are
# helpers ("bantu/tolong") and the act of picking, with no criterion. The
# vocabulary is closed on purpose: any token outside it ("ayam", "rendang",
# "makan malam") is a criterion, so that question stays a normal retrieval turn.
# No regex and no dish list: the module only knows helper words.
_CLARIFY_TRIGGERS = frozenset({"bantu", "tolong"})
_CLARIFY_PICK = frozenset({"pilih", "pilihkan"})
_CLARIFY_ALLOWED = frozenset(
    {
        "bantu",
        "tolong",
        "pilih",
        "pilihkan",
        "resep",
        "yang",
        "pas",
        "paling",
        "saya",
        "aku",
        "anda",
        "dong",
        "nih",
        "kan",
        "mau",
        "coba",
        "untuk",
        "mohon",
    }
)


def _words(question: str) -> list[str]:
    """Lowercase, punctuation to spaces, then split. No regex."""
    spaced = "".join(
        char if char.isalnum() else " " for char in (question or "").lower()
    )
    return spaced.split()


def needs_clarification(question: str) -> bool:
    """Whether the question asks for a pick without any criterion, in any phrasing.

    True when a helper word ("bantu"/"tolong") and a pick word ("pilih"/
    "pilihkan") are present and every word is helper vocabulary. A word outside
    that vocabulary is treated as a criterion, so "bantu saya pilih resep ayam"
    is a normal retrieval question. Matching is deterministic tokens, not a
    regex and not a dish list.
    """
    words = _words(question)
    if not any(word in _CLARIFY_TRIGGERS for word in words):
        return False
    if not any(word in _CLARIFY_PICK for word in words):
        return False
    return all(word in _CLARIFY_ALLOWED for word in words)


# A12: follow-up detection without an LLM, regex, or a dish list. Continuation
# markers point at the recipe already on the table; a new-recipe marker wins
# even when both appear, so "resep rendang" does not answer the old tahu dish.
_CONTEXT_MARKERS = (
    "berapa",
    "takaran",
    "bahan",
    "langkah",
    "lama",
    "selanjutnya",
    "itu",
    "tadi",
    "ini",
    "nya",  # the `-nya` suffix, e.g. "diungkepnya"
)

_NEW_RECIPE_MARKERS = (
    "resep",
    "bikin",
    "cara bikin",
    "gimana bikin",
    "bagaimana membuat",
)

# A18: a discovery question asks for ideas, not one named dish, so the UI renders
# a prose card and clears the context bar. `apa yang cepat` is covered by
# `cepat`. A new-recipe marker wins over every entry here, so "resep rendang
# cepat" stays a specific recipe. The dataset has no duration column, so this
# predicate never implies a fastest-recipe ranking.
_DISCOVERY_MARKERS = (
    "masak apa",
    "cepat",
    "praktis",
    "maneh",
    "bergizi",
    "murah",
    "mudah",
    "gampang",
    "simpel",
    "sehat",
)


def is_discovery(question: str) -> bool:
    """Whether the question asks for ideas instead of one named dish (A18).

    False when a new-recipe marker is present, so "resep rendang cepat" is still
    a specific recipe, and False for a pure follow-up like "berapa lama
    diungkepnya?" because it carries no discovery marker. Matching is lowercase
    substring, the same deterministic rule as `should_use_context`.
    """
    text = (question or "").lower()
    if any(marker in text for marker in _NEW_RECIPE_MARKERS):
        return False
    return any(marker in text for marker in _DISCOVERY_MARKERS)


def should_use_context(question: str) -> bool:
    """Whether `last_recipe_id` may be reused for this question (A12, A18).

    True only when a continuation marker is present and no new-recipe marker
    is. Matching is lowercase substring on purpose: deterministic and cheap.
    A discovery question is always False: it asks for new ideas, so the recipe
    on the table must not answer it, even when a continuation marker slips in
    ("masak yang praktis, bahannya apa?").
    The acknowledged gap (A12 OPEN) is a different dish named without "resep",
    e.g. "bahan rendang" while the session context is tahu tumis toge.
    """
    text = (question or "").lower()
    if any(marker in text for marker in _NEW_RECIPE_MARKERS):
        return False
    if is_discovery(text):
        return False
    return any(marker in text for marker in _CONTEXT_MARKERS)


@dataclass(frozen=True)
class Source:
    recipe_id: str
    title: str
    source_url: str
    loves: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "recipe_id": self.recipe_id,
            "title": self.title,
            "source_url": self.source_url,
            "loves": self.loves,
        }


@dataclass(frozen=True)
class Answer:
    answer: str
    sources: tuple[Source, ...] = field(default_factory=tuple)
    route: str = ROUTE_PASS
    recipe_id: str | None = None
    discovery: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "answer": self.answer,
            "sources": [source.as_dict() for source in self.sources],
            "route": self.route,
            "recipe_id": self.recipe_id,
            "discovery": self.discovery,
        }


def answer(
    query: str,
    last_recipe_id: str | None = None,
    *,
    retrieve_fn: Callable[..., list[Any]] | None = None,
    chat_fn: Callable[..., str] | None = None,
    gate_in_fn: Callable[..., systemone.Decision] | None = None,
    gate_out_fn: Callable[..., systemone.Decision] | None = None,
) -> Answer:
    """Answer one cooking question. Dependencies are injectable for tests."""
    retrieve_fn = retrieve_fn or retrieve_module.retrieve
    chat_fn = chat_fn or client.chat
    gate_in_fn = gate_in_fn or systemone.gate_input
    gate_out_fn = gate_out_fn or systemone.gate_output

    started = time.perf_counter()
    text = (query or "").strip()
    if not text:
        return _finish(Answer(chef.EMPTY_REPLY, (), ROUTE_EMPTY, last_recipe_id), started)

    if needs_clarification(text):
        # Design: a pick request without criteria is static approved copy, not a
        # turn to attribute. It is exempt from the input gate, retrieval, the
        # chef call and the output gate; no sources and no recipe id, so the UI
        # keeps its context bar off.
        logger.info(
            "answer route=pass reason=clarification prompt=%s", chef.PROMPT_VERSION
        )
        return _finish(
            Answer(chef.CLARIFY_REPLY, (), ROUTE_PASS, None, discovery=True), started
        )

    gate = _safe_gate(gate_in_fn, text)
    if gate.verdict is not systemone.Verdict.PASS:
        logger.info(
            "answer route=%s reason=%s prompt=%s",
            gate.verdict.value,
            gate.reason,
            chef.PROMPT_VERSION,
        )
        return _finish(
            Answer(chef.STANDARD_REPLY, (), gate.verdict.value, None), started
        )


    use_context = last_recipe_id is not None and should_use_context(text)
    discovery = is_discovery(text)

    try:
        recipes = retrieve_fn(
            text, recipe_id=last_recipe_id if use_context else None
        )
    except EmbeddingIncompleteError as exc:
        # Setup problem, not a user problem: say what is missing and how to fix it.
        logger.warning("answer route=error stage=retrieve pending=%d", exc.pending)
        return _finish(
            Answer(str(exc), (), ROUTE_ERROR, discovery=discovery), started
        )
    except (DatabaseError, KenariError) as exc:
        logger.warning("answer route=error stage=retrieve error=%s", type(exc).__name__)
        return _finish(
            Answer(str(exc), (), ROUTE_ERROR, discovery=discovery), started
        )
    except ConfigError:
        logger.exception("answer route=error stage=retrieve config")
        return _finish(
            Answer(chef.ERROR_REPLY, (), ROUTE_ERROR, discovery=discovery), started
        )
    except Exception:
        logger.exception("answer route=error stage=retrieve")
        return _finish(
            Answer(chef.ERROR_REPLY, (), ROUTE_ERROR, discovery=discovery), started
        )

    if not recipes:
        # A non-empty query with zero results echoes the query (design copy:
        # "belum menemukan resep untuk X"); a blank query keeps the generic line.
        return _finish(
            Answer(chef.empty_reply(text), (), ROUTE_EMPTY, discovery=discovery),
            started,
        )

    top_recipe_id = recipes[0].recipe_id
    messages = chef.build_messages(text, recipes)
    try:
        reply = chat_fn(messages)
    except KenariError as exc:
        logger.warning("answer route=error stage=chat error=%s", type(exc).__name__)
        return _finish(
            Answer(str(exc), (), ROUTE_ERROR, discovery=discovery), started
        )
    except Exception:
        logger.exception("answer route=error stage=chat")
        return _finish(
            Answer(chef.ERROR_REPLY, (), ROUTE_ERROR, discovery=discovery), started
        )

    reply = chef.cap_words(reply)
    gate_out = _safe_gate(
        gate_out_fn, text, reply, chef.render_context(recipes)
    )
    if gate_out.verdict is not systemone.Verdict.PASS:
        logger.info(
            "answer route=%s reason=%s recipe=%s prompt=%s",
            gate_out.verdict.value,
            gate_out.reason,
            top_recipe_id,
            chef.PROMPT_VERSION,
        )
        return _finish(
            Answer(
                chef.STANDARD_REPLY,
                (),
                gate_out.verdict.value,
                recipe_id=None if discovery else top_recipe_id,
                discovery=discovery,
            ),
            started,
        )

    sources = tuple(
        Source(
            recipe_id=recipe.recipe_id,
            title=recipe.title,
            source_url=recipe.source_url,
            loves=recipe.loves,
        )
        for recipe in recipes
    )
    return _finish(
        Answer(
            reply,
            sources,
            ROUTE_PASS,
            recipe_id=None if discovery else top_recipe_id,
            discovery=discovery,
        ),
        started,
        recipes=recipes,
    )


def _safe_gate(gate_fn: Callable[..., systemone.Decision], *args: Any) -> systemone.Decision:
    """A guardrail that raises fails closed to REVIEW, without a fallback model."""
    try:
        decision = gate_fn(*args)
    except Exception:
        logger.exception("guardrail tidak tersedia; memakai REVIEW")
        return systemone.Decision(
            systemone.Verdict.REVIEW, {}, "guardrail tidak tersedia"
        )
    if not isinstance(decision, systemone.Decision):
        logger.error("guardrail mengembalikan tipe tak dikenal: %s", type(decision))
        return systemone.Decision(
            systemone.Verdict.REVIEW, {}, "guardrail mengembalikan tipe tak dikenal"
        )
    return decision


def _finish(
    result: Answer, started: float, *, recipes: list[Any] | None = None
) -> Answer:
    logger.info(
        "answer route=%s recipe=%s discovery=%s sources=%s elapsed_ms=%d prompt=%s",
        result.route,
        result.recipe_id,
        result.discovery,
        [source.recipe_id for source in result.sources],
        int((time.perf_counter() - started) * 1000),
        chef.PROMPT_VERSION,
    )
    return result
