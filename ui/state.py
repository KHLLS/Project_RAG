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

from dataclasses import dataclass, field
from typing import Callable

from prompts import chef
from rag.answer import ROUTE_BLOCK, ROUTE_EMPTY, ROUTE_ERROR, ROUTE_REVIEW, Answer

STATUS_IDLE = "idle"
STATUS_LOADING = "loading"
STATUS_ERROR = "error"

ROLE_USER = "user"
ROLE_CHEF = "chef"

KIND_TEXT = "text"
KIND_RECIPE = "recipe"
KIND_FOLLOWUP = "followup"
KIND_GUARDRAIL = "guardrail"
KIND_EMPTY = "empty"
KIND_ERROR = "error"

# Exactly three, per the design matrix; the copy is the mockup's.
SUGGESTIONS: tuple[str, ...] = (
    "Resep rendang daging sapi",
    "Masak apa yang cepat",
    "Ayam goreng renyah",
)
EMPTY_SUGGESTIONS: tuple[str, ...] = (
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
    """A turn that was queued or failed; retry reuses it verbatim."""

    prompt: str
    last_recipe_id: str | None


@dataclass
class ChatState:
    messages: list[Message] = field(default_factory=list)
    last_recipe_id: str | None = None
    last_recipe_title: str | None = None
    status: str = STATUS_IDLE
    request: Request | None = None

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
    state.messages.append(Message(ROLE_USER, text=text))
    state.request = Request(text, state.last_recipe_id)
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


def clear_context(state: ChatState) -> None:
    """Forget the recipe under discussion; the thread stays readable."""
    state.last_recipe_id = None
    state.last_recipe_title = None


def reset(state: ChatState) -> None:
    """New conversation: empty thread, no context, nothing queued."""
    state.messages = []
    state.status = STATUS_IDLE
    state.request = None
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
        if answer.recipe_id:
            state.last_recipe_id = answer.recipe_id
            state.last_recipe_title = title
    state.status = STATUS_IDLE
    state.request = None


def _top_title(answer: Answer) -> str | None:
    if not answer.sources:
        return None
    return answer.sources[0].title
