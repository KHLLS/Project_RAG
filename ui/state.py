"""Conversation state for the Streamlit surface, with no Streamlit import.

Streamlit re-runs the whole page on every widget interaction, so the expensive
call (`rag.answer.answer`) must be reached exactly once per turn. The state is a
small explicit machine:

    idle --begin()--> loading --resolve()--> idle | error
    error --retry()--> loading

`resolve()` is a no-op unless status is `loading`, which makes a stray re-run
cost nothing. `begin()` never calls the model: the app renders the skeleton
first, then resolves, so the loading state is a visible state and not an
illusion.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Callable

from prompts import chef
from rag.answer import (
    ROUTE_BLOCK,
    ROUTE_EMPTY,
    ROUTE_ERROR,
    ROUTE_REVIEW,
    Answer,
    is_discovery,
    needs_clarification,
    should_use_context,
)

STATUS_IDLE = "idle"
STATUS_LOADING = "loading"
STATUS_ERROR = "error"

ROLE_USER = "user"
ROLE_CHEF = "chef"

KIND_TEXT = "text"
KIND_RECIPE = "recipe"
KIND_FOLLOWUP = "followup"
KIND_DISCOVERY = "discovery"
KIND_GUARDRAIL = "guardrail"
KIND_EMPTY = "empty"
KIND_ERROR = "error"

# Exactly three, per the design matrix; the copy is the mockup's.
SUGGESTIONS: tuple[str, ...] = (
    "Resep rendang daging sapi",
    "Bantu saya pilih resep",
    "Masak apa yang cepat",
)
EMPTY_SUGGESTIONS: tuple[str, ...] = (
    # Design `persona-profesional-tanya-resep.md:139`: zero results keep the
    # query-advice chips, led by the no-result example. The pick chip belongs to
    # the empty-conversation state and must not come back here.
    "Es krim",
    "Resep rendang daging sapi",
    "Masak apa yang cepat",
)

Ask = Callable[[str, str | None], Answer]


@dataclass
class Message:
    role: str
    kind: str = KIND_TEXT
    text: str = ""
    title: str | None = None
    suggestions: tuple[str, ...] = ()


@dataclass(frozen=True)
class Request:
    """A turn that was queued or failed; retry reuses it verbatim.

    A19: `context_cancelled` is set when the user clicks "Hapus" while this turn
    is loading. The answer may still land, but the old recipe must not come back
    with it.
    """

    prompt: str
    last_recipe_id: str | None
    context_cancelled: bool = False


@dataclass
class ChatState:
    messages: list[Message] = field(default_factory=list)
    last_recipe_id: str | None = None
    last_recipe_title: str | None = None
    status: str = STATUS_IDLE
    request: Request | None = None
    # A18: classification of the turn on screen, kept after the answer lands so a
    # discovery turn hides the context bar in the idle/empty/guardrail/error
    # states too, not only while loading. A clarification turn (the pick chip)
    # shares the flag: it also asks for criteria instead of naming a dish.
    turn_discovery: bool = False
    # Design `persona-profesional-tanya-resep.md:134,149`: a clarification turn
    # hides the bar but does not delete `last_recipe`, so the next follow-up
    # still rides on the dish named before the pick chip.
    turn_clarify: bool = False

    @property
    def conversation_empty(self) -> bool:
        return not self.messages


def new_state() -> ChatState:
    return ChatState()


def begin(state: ChatState, prompt: str) -> bool:
    """Queue one user turn. False when the prompt is blank, so nothing is sent."""
    text = (prompt or "").strip()
    if not text:
        return False
    # A19 (reviewer finding 4): a stale error notice keeps a "Coba lagi" button
    # that would re-arm the *newest* request, not the one it sits under. Drop
    # every old notice before the new user bubble lands; only the latest error
    # can ever be on screen, so its retry is unambiguous.
    state.messages = [message for message in state.messages if message.kind != KIND_ERROR]
    state.messages.append(Message(ROLE_USER, text=text))
    # A12/A18: one helper each decides follow-up and discovery; the UI never
    # guesses from titles or causal words. A discovery turn never carries the
    # recipe on the table, because it asks for ideas instead of that dish.
    # A pick request without criteria ("Bantu saya pilih resep") is answered
    # deterministically before retrieval, so it must not ride on the old recipe
    # either: the bar stays off while its four bullets load. Its recipe is kept,
    # though (design:134,149): a clarification is one hidden turn, not a delete.
    discovery = is_discovery(text)
    clarify = needs_clarification(text)
    state.turn_clarify = clarify
    state.turn_discovery = discovery or clarify
    uses_context = not discovery and not clarify and should_use_context(text)
    state.request = Request(text, state.last_recipe_id if uses_context else None)
    state.status = STATUS_LOADING
    return True


def resolve(state: ChatState, ask: Ask) -> Answer | None:
    """Run the queued turn once and fold the answer into the thread."""
    if state.status != STATUS_LOADING or state.request is None:
        return None
    request = state.request
    answer = ask(request.prompt, request.last_recipe_id)
    _apply(state, request, answer)
    return answer


def retry(state: ChatState) -> bool:
    """Re-arm the failed request, dropping the error notice, not the user turn."""
    if state.status != STATUS_ERROR or state.request is None:
        return False
    state.messages = [message for message in state.messages if message.kind != KIND_ERROR]
    state.status = STATUS_LOADING
    return True


def fail(state: ChatState) -> None:
    """Last resort when the seam itself raises: keep the prompt, show readable copy."""
    if state.request is None:
        return
    state.messages.append(Message(ROLE_CHEF, kind=KIND_ERROR, text=chef.ERROR_REPLY))
    state.status = STATUS_ERROR


def context_bar_visible(state: ChatState) -> bool:
    """Whether the "Sedang dibahas" bar belongs on screen right now.

    A12: the bar may only speak for the recipe the current turn actually uses.
    While a brand-new request is in flight (`request.last_recipe_id is None`) the
    old recipe is still in state, but nothing about this turn depends on it, so
    showing it would claim a continuation the retrieval never took. Follow-ups,
    guardrail refusals, empty results and errors keep the old recipe, so the bar
    comes back as soon as the turn is no longer loading.

    A18: a discovery turn never uses the old recipe at all, so the bar stays off
    screen in every one of its states — loading, full, idle again, empty,
    guardrail and error. `turn_discovery` is the same `is_discovery` verdict the
    turn was queued with, so a retry cannot change it. A clarification turn
    shares the flag, so the pick chip behaves the same way.

    Design:134,149: the clarification share is display only. `clear_context` is
    skipped for that turn, so the recipe is still stored when the bar comes back
    on the follow-up that answers the four bullets.
    """
    if state.turn_discovery:
        return False
    if not (state.last_recipe_id and state.last_recipe_title):
        return False
    if state.status == STATUS_LOADING and state.request is not None:
        return state.request.last_recipe_id is not None
    return True


def clear_context(state: ChatState) -> None:
    """Forget the recipe under discussion; the thread stays readable.

    A19 (reviewer finding 5): a queued request carries the old id and `_apply`
    would write it straight back, so mark it cancelled and drop its id. The
    request outlives the loading status: `_apply`'s error branch returns before
    clearing it, so a failed follow-up still holds `(prompt, old_id)`. Hapus must
    therefore cancel whatever is pending, not only while `STATUS_LOADING`, or
    "Coba lagi" would send the deleted id and restore the bar.

    Reviewer round 3: cancellation is about the *old* recipe only. A request that
    already carried no id (`last_recipe_id is None`) never held the deleted
    recipe, so Hapus must leave it uncancelled — the retry may still name a new
    dish and take its place. Hapus removes the old context; it does not forbid a
    new recipe from setting its own.
    """
    state.last_recipe_id = None
    state.last_recipe_title = None
    if state.request is not None:
        cancelled = (
            state.request.last_recipe_id is not None
            or state.request.context_cancelled
        )
        state.request = replace(
            state.request,
            last_recipe_id=None,
            context_cancelled=cancelled,
        )


def reset(state: ChatState) -> None:
    """New conversation: empty thread, no context, nothing queued."""
    state.messages = []
    state.status = STATUS_IDLE
    state.request = None
    state.turn_discovery = False
    state.turn_clarify = False
    clear_context(state)


def _apply(state: ChatState, request: Request, answer: Answer) -> None:
    if answer.route in (ROUTE_REVIEW, ROUTE_BLOCK):
        # One copy for every refusal: off-topic, jailbreak, REVIEW, blocked output.
        state.messages.append(
            Message(ROLE_CHEF, kind=KIND_GUARDRAIL, text=chef.STANDARD_REPLY)
        )
    elif answer.route == ROUTE_EMPTY:
        state.messages.append(
            Message(
                ROLE_CHEF,
                kind=KIND_EMPTY,
                text=answer.answer or chef.EMPTY_REPLY,
                suggestions=EMPTY_SUGGESTIONS,
            )
        )
    elif answer.route == ROUTE_ERROR:
        # Readable copy only: a driver exception message never reaches the panel.
        state.messages.append(Message(ROLE_CHEF, kind=KIND_ERROR, text=chef.ERROR_REPLY))
        state.status = STATUS_ERROR
        return
    else:
        if answer.discovery:
            # A18: a discovery answer is prose about ideas, not one dish, so no
            # title goes into the message and no source becomes the recipe on the
            # table. An old recipe is forgotten rather than replaced.
            # Design:134,149: a clarification turn is the exception — its bar is
            # hidden for that turn, but `last_recipe` survives, so the follow-up
            # that answers its four bullets still rides on the dish.
            state.messages.append(
                Message(
                    ROLE_CHEF,
                    kind=KIND_DISCOVERY,
                    text=answer.answer,
                    title=None,
                )
            )
            if not state.turn_clarify:
                clear_context(state)
        else:
            title = _top_title(answer)
            if title is None and request.last_recipe_id:
                title = state.last_recipe_title
            state.messages.append(
                Message(
                    ROLE_CHEF,
                    kind=KIND_FOLLOWUP if request.last_recipe_id else KIND_RECIPE,
                    text=answer.answer,
                    title=title,
                )
            )
            if not request.context_cancelled and answer.recipe_id:
                # A19: a cancelled turn still shows its answer, but must not
                # resurrect the recipe the user just deleted.
                state.last_recipe_id = answer.recipe_id
                state.last_recipe_title = title
    state.status = STATUS_IDLE
    state.request = None


def _top_title(answer: Answer) -> str | None:
    if not answer.sources:
        return None
    return answer.sources[0].title
