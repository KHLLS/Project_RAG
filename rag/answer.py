"""The seam the backend calls: `answer(query, last_recipe_id=None) -> Answer`.

Order (spec A9, A10, A12, A15, persona spec):
1. a pick request without criteria ("bantu saya pilih resep yang pas", any
   phrasing in helper vocabulary) returns the four-point clarification copy.
   That copy is static and already approved, so it is exempt from the input
   gate, retrieval, the chef call and the output gate — this is not a new
   attribution step;
2. guardrail input (System One) — BLOCK/REVIEW return the standard answer and no
   chef LLM call is made;
3. retrieval, or the recipe by id for a follow-up (only when
   `should_use_context` says so, or when the UI sent an explicit id for a
   remembered dish and the question neither asks for ideas nor names a new
   recipe or a source), without query rewriting; a discovery question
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

from langchain_core.runnables import RunnableLambda, RunnableParallel

from guardrails import systemone
from prompts import chef

from . import agent, chain, client, expand, retrieve as retrieve_module, vision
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


def words(question: str) -> list[str]:
    """Lowercase, punctuation to spaces, then split. No regex.

    Public because the UI uses the same tokenizer for its context rules instead
    of keeping a copy.
    """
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
    tokens = words(question)
    if not any(token in _CLARIFY_TRIGGERS for token in tokens):
        return False
    if not any(token in _CLARIFY_PICK for token in tokens):
        return False
    return all(token in _CLARIFY_ALLOWED for token in tokens)


# A12: follow-up detection without an LLM, regex, or a dish list. Continuation
# markers point at the recipe already on the table; a new-recipe marker wins
# even when both appear, so "resep rendang" does not answer the old tahu dish.
# Words are matched as whole tokens (via `words()`), while the `-nya` suffix
# checks `token.endswith("nya")` with common non-suffix words excluded so
# phrases like "ayam goreng renyah" or "tanpa minyak" stay new-recipe queries.
_CONTEXT_WORDS = frozenset(
    {
        "berapa",
        "takaran",
        "bahan",
        "langkah",
        "lama",
        "selanjutnya",
        "diganti",
        "ganti",
        "itu",
        "tadi",
        "ini",
        "nya",  # e.g. tokenized "link-nya"
    }
)
_NYA_NON_SUFFIX = frozenset({"tanya", "nanya", "punya", "hanya"})

_NEW_RECIPE_MARKERS = (
    "resep",
    "bikin",
    "cara bikin",
    "gimana bikin",
    "bagaimana membuat",
)

# A source/link question points at the recipe already on the table, even when
# the sentence also says "resep" ("mau liat resep aslinya"), so these paired
# phrases are checked before `_NEW_RECIPE_MARKERS`. An inflected form alone
# ("sumbernya") is not enough: "sumbernya resep ayam goreng dong" names a new
# dish, so it must stay a new-recipe request.
_SOURCE_REF_PAIRS = (
    "resep aslinya",
    "resep postingannya",
)

# Inflected forms checked after the new-recipe check: a bare `-nya` marker such
# as "linknya" points at the recipe on the table when no new recipe is named.
_SOURCE_REF_MARKERS = (
    "aslinya",
    "postingannya",
    "sumbernya",
    "tautannya",
    "linknya",
)

_SOURCE_REF_BARE_MARKERS = (
    "tautan",
    "link",
    "sumber",
    "source",
    "postingan",
)

# Request words that may surround a bare source marker: "kasih link dong" still
# asks for the source. The bare form counts only when *every* token of the
# question is in this set, so a sentence that names another dish ("kasih link
# ayam goreng") never reuses `last_recipe_id` through a bare `link`. Tokens come
# from `words()`, so punctuation separates: "(link)" qualifies, "link-nya" does
# not (its `nya` is continuation vocabulary, not a request word).
_SOURCE_ONLY = frozenset(_SOURCE_REF_BARE_MARKERS) | frozenset(
    {
        "kasih",
        "minta",
        "beri",
        "kirim",
        "tampilkan",
        "tolong",
        "boleh",
        "dong",
        "ya",
        "sih",
        "deh",
        "mana",
        "yang",
    }
)


def _mentions_source(text: str) -> bool:
    """Whether the question carries any source/link vocabulary.

    `answer()` uses it to refuse an id sent by the UI: a source question either
    points at the recipe on the table (settled by `should_use_context`) or names
    another dish ("kasih link ayam goreng"), and the latter must not ride on the
    hint. Lowercase substring, like the rest of this module.
    """
    lowered = (text or "").lower()
    return any(
        marker in lowered
        for marker in (
            *_SOURCE_REF_PAIRS,
            *_SOURCE_REF_MARKERS,
            *_SOURCE_REF_BARE_MARKERS,
        )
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
    # Recommendation words: "yang mirip X tapi bukan X" asks for other dishes, so
    # it must not ride on the recipe on the table.
    "mirip",
    "rekomendasi",
    "alternatif",
    "serupa",
    "sejenis",
    "selain",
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


def is_source_reference(question: str) -> bool:
    """Whether the question asks for the source/link of the recipe on the table.

    One predicate for `should_use_context` and the UI, so neither keeps its own
    marker table. A paired source phrase ("resep aslinya", "resep
    postingannya") points at the recipe already being discussed and wins even
    though the sentence says "resep". An inflected marker alone ("sumbernya")
    does not: when a new-recipe marker is present without such a pair,
    "sumbernya resep ayam goreng dong" is a request for the named new dish. A
    bare form ("tautan", "link") counts only when no new-recipe marker is
    present, so "kasih tautan" is a follow-up but "kasih link resep ayam
    goreng" is not. The bare form is tokenised with the public `words()`, the
    same rule the UI uses, so punctuation is a separator: "(link)" is the bare
    form, while "link-nya" is two tokens and its `nya` is continuation
    vocabulary (handled by `should_use_context`), not a request word.
    """
    text = (question or "").lower()
    if any(pair in text for pair in _SOURCE_REF_PAIRS):
        return True
    if any(marker in text for marker in _NEW_RECIPE_MARKERS):
        return False
    if any(marker in text for marker in _SOURCE_REF_MARKERS):
        return True
    tokens = set(words(text))
    return bool(tokens) and tokens <= _SOURCE_ONLY


def should_use_context(question: str) -> bool:
    """Whether `last_recipe_id` may be reused for this question (A12, A18).

    Order matters. A discovery question is always False: it asks for new ideas,
    so the recipe on the table must not answer it, even when a continuation
    marker slips in ("masak yang praktis, bahannya apa?"). A source reference
    (`is_source_reference`) is True before the new-recipe check: it points at
    the recipe already on the table, and the word "resep" in that sentence is
    not a request for a new one. A new-recipe marker is then False. Otherwise a
    continuation marker is True. Matching is lowercase substring on purpose:
    deterministic and cheap.
    The acknowledged gap (A12 OPEN) is a different dish named without "resep",
    e.g. "bahan rendang" while the session context is tahu tumis toge.
    """
    text = (question or "").lower()
    if is_discovery(text):
        return False
    if is_source_reference(text):
        return True
    if any(marker in text for marker in _NEW_RECIPE_MARKERS):
        return False
    return any(
        token in _CONTEXT_WORDS
        or (token.endswith("nya") and token not in _NYA_NON_SUFFIX)
        for token in words(text)
    )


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
    pinned_recipe_id: str | None = None,
    in_conversation: bool = False,
    history: list[dict[str, str]] | None = None,
    image: tuple[bytes, str] | None = None,
    retrieve_fn: Callable[..., list[Any]] | None = None,
    chat_fn: Callable[..., str] | None = None,
    gate_in_fn: Callable[..., systemone.Decision] | None = None,
    gate_out_fn: Callable[..., systemone.Decision] | None = None,
    expand_fn: Callable[[str], list[str]] | None = None,
    extract_ingredients_fn: Callable[[bytes, str], list[str]] | None = None,
    agent_fn: Callable[..., agent.AgentResult] | None = None,
) -> Answer:
    """Answer one cooking question through the LangChain LCEL seam and System One gates.

    `expand_fn` names extra dishes to search for a recommendation question. It
    defaults to the model-backed expander only when the real retrieval is in use,
    so a caller that injects its own `retrieve_fn` keeps full control of it.
    """
    use_agent = agent_fn is not None or (retrieve_fn is None and chat_fn is None)
    if expand_fn is None and retrieve_fn is None and not use_agent:
        expand_fn = expand.expand_queries
    retrieve_fn = retrieve_fn or retrieve_module.retrieve
    chat_fn = chat_fn or client.chat
    gate_in_fn = gate_in_fn or systemone.gate_input
    gate_out_fn = gate_out_fn or systemone.gate_output
    extract_ingredients_fn = extract_ingredients_fn or vision.extract_ingredients

    started = time.perf_counter()
    text = (query or "").strip()
    if not text and image is None:
        return _finish(Answer(chef.EMPTY_REPLY, (), ROUTE_EMPTY, last_recipe_id), started)

    if image is not None:
        if text:
            pre_gate = _safe_gate(gate_in_fn, _gate_input_text(text, target_recipe_id=None))
            if pre_gate.verdict is not systemone.Verdict.PASS:
                logger.info(
                    "answer route=%s reason=%s stage=pre_vision prompt=%s",
                    pre_gate.verdict.value,
                    pre_gate.reason,
                    chef.PROMPT_VERSION,
                )
                return _finish(
                    Answer(chef.STANDARD_REPLY, (), pre_gate.verdict.value, None),
                    started,
                )
        try:
            ingredients = extract_ingredients_fn(image[0], image[1])
        except (vision.ImageTooLargeError, vision.InvalidImageError) as exc:
            logger.info("answer route=empty stage=vision reason=%s", type(exc).__name__)
            return _finish(Answer(str(exc), (), ROUTE_EMPTY, discovery=True), started)
        except KenariError as exc:
            logger.warning("answer route=error stage=vision error=%s", type(exc).__name__)
            return _finish(Answer(str(exc), (), ROUTE_ERROR, discovery=True), started)
        except Exception:
            logger.exception("answer route=error stage=vision")
            return _finish(Answer(chef.ERROR_REPLY, (), ROUTE_ERROR, discovery=True), started)
        if not ingredients:
            if not text:
                return _finish(
                    Answer(chef.VISION_EMPTY_REPLY, (), ROUTE_EMPTY, discovery=True),
                    started,
                )
        else:
            joined = ", ".join(ingredients)
            text = (
                f"{text} (bahan dari foto: {joined})"
                if text
                else f"Rekomendasi masakan dari bahan: {joined}"
            )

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

    discovery = is_discovery(text)
    target_recipe_id = _target_recipe_id(
        text,
        discovery=discovery,
        last_recipe_id=last_recipe_id,
        pinned_recipe_id=pinned_recipe_id,
    )

    if use_agent:
        gate = _safe_gate(
            gate_in_fn,
            _gate_input_text(
                text,
                target_recipe_id=target_recipe_id,
                in_conversation=in_conversation,
            ),
        )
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
        run_fn = agent_fn or agent.run_agent
        try:
            agent_res = run_fn(
                text,
                history=history,
                last_recipe_id=target_recipe_id or last_recipe_id,
            )
        except KenariError as exc:
            logger.warning("answer route=error stage=agent error=%s", type(exc).__name__)
            return _finish(
                Answer(str(exc), (), ROUTE_ERROR, discovery=discovery), started
            )
        except Exception:
            logger.exception("answer route=error stage=agent")
            return _finish(
                Answer(chef.ERROR_REPLY, (), ROUTE_ERROR, discovery=discovery), started
            )
        recipes = list(agent_res.recipes)
        reply = chef.cap_words(agent_res.answer)
        if not reply:
            return _finish(
                Answer(chef.empty_reply(text), (), ROUTE_EMPTY, discovery=discovery),
                started,
            )
        context = agent_res.context or "Jawaban perkenalan atau klarifikasi tanpa klaim resep."
        top_recipe_id = recipes[0].recipe_id if recipes else None
        is_multi_or_browse = discovery or len(recipes) != 1
        gate_out = _safe_gate(gate_out_fn, text, reply, context)
        if gate_out.verdict is not systemone.Verdict.PASS:
            logger.info(
                "answer route=%s reason=%s recipe=%s prompt=%s",
                gate_out.verdict.value,
                gate_out.reason,
                top_recipe_id,
                chef.PROMPT_VERSION,
            )
            return _finish(
                Answer(chef.STANDARD_REPLY, (), gate_out.verdict.value, None),
                started,
            )
        sources = tuple(
            Source(
                recipe_id=r.recipe_id,
                title=r.title,
                source_url=r.source_url,
                loves=r.loves,
            )
            for r in recipes
        )
        return _finish(
            Answer(
                reply,
                sources,
                ROUTE_PASS,
                recipe_id=None if is_multi_or_browse else top_recipe_id,
                discovery=is_multi_or_browse,
            ),
            started,
        )

    outcome = RunnableParallel(
        gate=RunnableLambda(
            lambda q: _safe_gate(
                gate_in_fn,
                _gate_input_text(
                    q,
                    target_recipe_id=target_recipe_id,
                    in_conversation=in_conversation,
                ),
            )
        ),
        retrieval=RunnableLambda(
            lambda q: _safe_retrieve(
                retrieve_fn,
                q,
                target_recipe_id,
                discovery,
                expand_fn=expand_fn if discovery else None,
            )
        ),
    ).invoke(text)

    gate = outcome["gate"]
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

    recipes, retrieve_error = outcome["retrieval"]
    if retrieve_error is not None:
        return _finish(retrieve_error, started)

    if not recipes:
        # A non-empty query with zero results echoes the query (design copy:
        # "belum menemukan resep untuk X"); a blank query keeps the generic line.
        return _finish(
            Answer(chef.empty_reply(text), (), ROUTE_EMPTY, discovery=discovery),
            started,
        )

    top_recipe_id = recipes[0].recipe_id
    context = chef.render_context(recipes)
    generation_chain = chain.build_generation_chain(chat_fn=chat_fn)
    try:
        reply = generation_chain.invoke({"context": context, "question": text})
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
    gate_out = _safe_gate(gate_out_fn, text, reply, context)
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
                recipe_id=None,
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
    )


def _target_recipe_id(
    text: str,
    *,
    discovery: bool,
    last_recipe_id: str | None,
    pinned_recipe_id: str | None,
) -> str | None:
    """Resolve which recipe id (if any) retrieval should fetch by id.

    `pinned_recipe_id` comes from session memory when the UI already matched a
    remembered dish name; a new-recipe marker or source mention still overrides
    it unless `should_use_context` confirms a follow-up. Plain `last_recipe_id`
    is used only when `should_use_context` says the turn is a follow-up.
    """
    if discovery:
        return None
    lowered = text.lower()
    if (
        pinned_recipe_id is not None
        and not any(marker in lowered for marker in _NEW_RECIPE_MARKERS)
        and not _mentions_source(text)
    ):
        return pinned_recipe_id
    if should_use_context(text):
        return last_recipe_id if last_recipe_id is not None else pinned_recipe_id
    return None


def _gate_input_text(
    text: str, *, target_recipe_id: str | None, in_conversation: bool = False
) -> str:
    """Attach conversation context for `gate_input` on follow-ups or active threads."""
    if target_recipe_id is not None:
        return (
            "Konteks: pengguna baru saja melihat resep masakan.\n"
            f"Pesan pengguna: {text}"
        )
    if in_conversation:
        return (
            "Konteks: percakapan dengan Asisten Resep.\n"
            f"Pesan pengguna: {text}"
        )
    return text


def _safe_expand(
    expand_fn: Callable[[str], list[str]] | None, text: str
) -> list[str]:
    """Extra dish names for a recommendation turn; a failing expander adds none."""
    if expand_fn is None:
        return []
    try:
        return list(expand_fn(text) or [])
    except Exception:
        logger.warning("answer stage=expand skipped: expander failed")
        return []


def _safe_retrieve(
    retrieve_fn: Callable[..., list[Any]],
    text: str,
    target_recipe_id: str | None,
    discovery: bool,
    *,
    expand_fn: Callable[[str], list[str]] | None = None,
) -> tuple[list[Any], Answer | None]:
    try:
        extra_queries = _safe_expand(expand_fn, text)
        docs = chain.RecipeRetriever(
            retrieve_fn=retrieve_fn,
            recipe_id=target_recipe_id,
            extra_queries=extra_queries,
        ).invoke(text)
        return chain.recipes_from_documents(docs), None
    except EmbeddingIncompleteError as exc:
        logger.warning("answer route=error stage=retrieve pending=%d", exc.pending)
        return [], Answer(str(exc), (), ROUTE_ERROR, discovery=discovery)
    except (DatabaseError, KenariError) as exc:
        logger.warning("answer route=error stage=retrieve error=%s", type(exc).__name__)
        return [], Answer(str(exc), (), ROUTE_ERROR, discovery=discovery)
    except ConfigError:
        logger.exception("answer route=error stage=retrieve config")
        return [], Answer(chef.ERROR_REPLY, (), ROUTE_ERROR, discovery=discovery)
    except Exception:
        logger.exception("answer route=error stage=retrieve")
        return [], Answer(chef.ERROR_REPLY, (), ROUTE_ERROR, discovery=discovery)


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


def _finish(result: Answer, started: float) -> Answer:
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
