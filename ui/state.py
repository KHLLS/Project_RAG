"""Conversation state for the Streamlit surface, with no Streamlit import.

Streamlit re-runs the whole page on every widget interaction, so the expensive
call (`rag.answer.answer`) must be reached exactly once per turn. The state is a
small explicit machine:

    idle --begin()--> progress --resolve(PASS)--> streaming --finish_stream()--> idle
                          |--REVIEW / BLOCK / EMPTY--> idle
                          |--ERROR------------------> error --retry()--> progress

`resolve()` is a no-op unless status is `progress`, which makes a stray re-run
cost nothing. `begin()` never calls the model: the app renders the progress
bubble first, then resolves, so the waiting state is visible and not an
illusion. A PASS answer becomes `streaming` only after the output gate approved
it; the app then writes that stored text into the one live bubble. The text is
never raw gateway output, so REVIEW/BLOCK cannot leak a draft.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import re
from typing import Callable

from prompts import chef
from rag import vision
from rag.answer import (
    ROUTE_BLOCK,
    ROUTE_EMPTY,
    ROUTE_ERROR,
    ROUTE_REVIEW,
    Answer,
    is_discovery,
    is_source_reference,
    needs_clarification,
    should_use_context,
    words,
)

STATUS_IDLE = "idle"
# Design `streaming-jawaban-asisten-resep.md:88`: the waiting state is called
# `progress`; the old name stays an alias so existing callers keep reading it.
STATUS_PROGRESS = "progress"
STATUS_LOADING = STATUS_PROGRESS
STATUS_STREAMING = "streaming"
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

# Spec `session-memory-chat-ui.md`: five most recently discussed recipes, newest
# first, for one Streamlit session only.
RECENT_LIMIT = 5

# Title words about the format of a recipe, not the dish: a title that opens with
# one of these (19 of 15.641 do) must not become a name key, or every question
# containing "resep" would match it.
_MEMORY_STOPWORDS = frozenset(
    {"resep", "masak", "masakan", "cara", "bahan", "dan", "yang", "untuk"}
)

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
    image_data_url: str | None = None


@dataclass(frozen=True)
class Request:
    """A turn that was queued or failed; retry reuses it verbatim.

    A19: `cancelled_recipe_id` is the recipe Hapus deleted while this turn was in
    flight. That answer may still land, but it must not bring the deleted dish
    back; a different id is a new dish and may take its place.

    `pinned` distinguishes a dish matched explicitly from `recent_recipes`
    (sent via `pinned_recipe_id`) from an active `last_recipe_id` subject to
    `should_use_context`.
    """

    prompt: str
    last_recipe_id: str | None
    cancelled_recipe_id: str | None = None
    pinned: bool = False
    image: tuple[bytes, str] | None = None


@dataclass
class ChatState:
    messages: list[Message] = field(default_factory=list)
    last_recipe_id: str | None = None
    last_recipe_title: str | None = None
    # Spec `session-memory-chat-ui.md`: `{recipe_id, title}`, newest first, at
    # most five. Only a session's own answers feed it; `new_state()`/`reset()`
    # start empty, so a reload forgets.
    recent_recipes: list[dict[str, str]] = field(default_factory=list)
    status: str = STATUS_IDLE
    request: Request | None = None
    # The message the app is writing into the live bubble, and the turn it
    # belongs to. `stream_index` is None unless status is `streaming`; the text
    # in that message has already passed the output gate. `turn_id` lets the
    # browser lock the autoscroll decision once per turn instead of per segment.
    stream_index: int | None = None
    turn_id: int = 0
    # A18: classification of the turn on screen, kept after the answer lands so a
    # discovery turn hides the context bar in the idle/empty/guardrail/error
    # states too, not only while loading. A clarification turn (the pick chip)
    # shares the flag: it also asks for criteria instead of naming a dish.
    turn_discovery: bool = False
    # Design `persona-profesional-tanya-resep.md:134,149`: a clarification turn
    # hides the bar but does not delete `last_recipe`, so the next follow-up
    # still rides on the dish named before the pick chip.
    turn_clarify: bool = False
    # Spec `session-memory-chat-ui.md` rule 3: only Hapus clears the recipe and
    # the right to read the memory back; a discovery turn clears the pointer but
    # keeps the memory usable. This flag is that difference.
    context_cancelled_by_user: bool = False

    @property
    def conversation_empty(self) -> bool:
        return not self.messages


def new_state() -> ChatState:
    return ChatState()


_OPTION_LINE = re.compile(r"^\s*(\d+)[.)]\s+(.+?)\s*$")
_BOLD_TITLE = re.compile(r"\*\*(.+?)\*\*")
_CHOICE_PROMPT = re.compile(
    r"^\s*(?:(?:pilih|ambil|mau|yang|no\.?|nomor)\s+)*(\d+)"
    r"\s*(?:aja|saja|dong|ya|deh)?\s*[.!?]?\s*$",
    re.IGNORECASE,
)


def _extract_numbered_options(text: str) -> dict[str, str]:
    """Map `'1'` -> dish title from a numbered discovery reply."""
    options: dict[str, str] = {}
    for line in (text or "").splitlines():
        match = _OPTION_LINE.match(line)
        if not match:
            continue
        body = match.group(2).strip()
        if body.endswith("?"):
            continue
        bold = _BOLD_TITLE.search(body)
        if bold:
            title = bold.group(1).strip()
        else:
            title = re.split(r"\s+(?:—|-)\s+|:", body, maxsplit=1)[0].strip()
        if title:
            options[match.group(1)] = title
    return options


def _resolve_numbered_choice(messages: list[Message], text: str) -> str:
    """Turn `'1'` / `'nomor 2'` after a discovery list into `'resep <title>'`."""
    match = _CHOICE_PROMPT.match(text)
    if not match or not messages:
        return text
    last = messages[-1]
    if last.role != ROLE_CHEF or last.kind != KIND_DISCOVERY:
        return text
    chosen = _extract_numbered_options(last.text).get(match.group(1))
    return f"resep {chosen}" if chosen else text


def _image_data_url(image: tuple[bytes, str] | None) -> str | None:
    if image is None or not image[0] or len(image[0]) > vision.MAX_IMAGE_BYTES:
        return None
    return vision.image_data_url(image[0], image[1])


def begin(
    state: ChatState,
    prompt: str,
    *,
    image: tuple[bytes, str] | None = None,
) -> bool:
    """Queue one user turn. False when both prompt and image are empty."""
    text = (prompt or "").strip()
    if not text and image is None:
        return False
    # A new turn supersedes an animation still on screen; its text already
    # passed the gate and stays in the thread, so finishing is lossless.
    if state.status == STATUS_STREAMING:
        finish_stream(state)
    # A19 (reviewer finding 4): a stale error notice keeps a "Coba lagi" button
    # that would re-arm the *newest* request, not the one it sits under. Drop
    # every old notice before the new user bubble lands; only the latest error
    # can ever be on screen, so its retry is unambiguous.
    state.messages = [message for message in state.messages if message.kind != KIND_ERROR]
    query_text = _resolve_numbered_choice(state.messages, text) if text else ""
    display_text = text or "Foto bahan masakan"
    state.messages.append(
        Message(
            ROLE_USER,
            text=display_text,
            image_data_url=_image_data_url(image),
        )
    )
    # A12/A18: one helper each decides follow-up and discovery; the UI never
    # guesses from titles or causal words. A discovery turn never carries the
    # recipe on the table, because it asks for ideas instead of that dish.
    # A pick request without criteria ("Bantu saya pilih resep") is answered
    # deterministically before retrieval, so it must not ride on the old recipe
    # either: the bar stays off while its four bullets load. Its recipe is kept,
    # though (design:134,149): a clarification is one hidden turn, not a delete.
    if image is not None:
        discovery = True
        clarify = False
        recipe_id, pinned = None, False
    else:
        discovery = is_discovery(query_text)
        clarify = needs_clarification(query_text)
        recipe_id, pinned = _resolve_target(state, query_text, discovery, clarify)
    state.turn_clarify = clarify
    state.turn_discovery = discovery or clarify
    state.request = Request(query_text, recipe_id, pinned=pinned, image=image)
    state.status = STATUS_PROGRESS
    state.stream_index = None
    state.turn_id += 1
    return True


def _remembered_recipe(
    recent: list[dict[str, str]], question: str
) -> dict[str, str] | None:
    """The first remembered recipe whose title shares two key words with the question.

    Spec `session-memory-chat-ui.md` rule 1: "bandeng pindang" after a bandeng
    turn is that bandeng, whatever else was discussed later. Two distinct
    non-stopword title words must appear, because one word is too general: `ayam`
    would capture "resep ayam geprek" under "Ayam Kecap Pedas", and `pedas` would
    capture "bahan pedas apa?". The second word (`pindang`, `bacem`, `geprek`)
    carries the information that tells the dishes apart.
    """
    words_in_question = set(words(question))
    for entry in recent:
        core = {
            word
            for word in words(entry.get("title", ""))
            if word not in _MEMORY_STOPWORDS
        }
        if len(core & words_in_question) >= 2:
            return entry
    return None


def _resolve_target(
    state: ChatState, text: str, discovery: bool, clarify: bool
) -> tuple[str | None, bool]:
    """Spec order: remembered dish (pinned), source question, follow-up, else none."""
    if discovery or clarify:
        return None, False
    remembered = _remembered_recipe(state.recent_recipes, text)
    if remembered is not None:
        return remembered["recipe_id"], True
    source_reference = is_source_reference(text)
    if not (source_reference or should_use_context(text)):
        return None, False
    if state.last_recipe_id is not None:
        return state.last_recipe_id, False
    if not source_reference or state.context_cancelled_by_user or not state.recent_recipes:
        return None, False
    return state.recent_recipes[0]["recipe_id"], False


def resolve(state: ChatState, ask: Ask) -> Answer | None:
    """Run the queued turn once and fold the answer into the thread."""
    if state.status != STATUS_PROGRESS or state.request is None:
        return None
    request = state.request
    kwargs: dict[str, object] = {}
    if request.pinned and request.last_recipe_id is not None:
        kwargs["pinned"] = True
    if request.image is not None:
        kwargs["image"] = request.image
    if any(m.role == ROLE_CHEF for m in state.messages):
        kwargs["in_conversation"] = True
        history = [
            {
                "role": "user" if m.role == ROLE_USER else "assistant",
                "content": m.text,
            }
            for m in state.messages[:-1]
            if m.kind not in (KIND_ERROR, KIND_GUARDRAIL) and m.text
        ][-6:]
        if history:
            kwargs["history"] = history
    if kwargs:
        try:
            answer = ask(request.prompt, request.last_recipe_id, **kwargs)
        except TypeError:
            kwargs.pop("in_conversation", None)
            kwargs.pop("history", None)
            if kwargs:
                try:
                    answer = ask(request.prompt, request.last_recipe_id, **kwargs)
                except TypeError:
                    answer = ask(request.prompt, request.last_recipe_id)
            else:
                answer = ask(request.prompt, request.last_recipe_id)
    else:
        answer = ask(request.prompt, request.last_recipe_id)
    _apply(state, request, answer)
    if answer.route != ROUTE_ERROR and request.image is not None:
        state.request = replace(request, image=None)
    return answer


def stream_message(state: ChatState) -> Message | None:
    """The approved message the app should write into the live bubble, if any."""
    if state.status != STATUS_STREAMING or state.stream_index is None:
        return None
    if not 0 <= state.stream_index < len(state.messages):
        return None
    return state.messages[state.stream_index]


def finish_stream(state: ChatState) -> None:
    """Close the live bubble: the whole approved text is already in the message."""
    state.stream_index = None
    if state.status == STATUS_STREAMING:
        state.status = STATUS_IDLE


def retry(state: ChatState) -> bool:
    """Re-arm the failed request, dropping the error notice, not the user turn."""
    if state.status != STATUS_ERROR or state.request is None:
        return False
    state.messages = [message for message in state.messages if message.kind != KIND_ERROR]
    state.status = STATUS_PROGRESS
    state.stream_index = None
    state.turn_id += 1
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

    Design:134,149: the clarification share is display only. The pointer is not
    cleared for that turn, so the recipe is still stored when the bar comes back
    on the follow-up that answers the four bullets.
    """
    if state.turn_discovery:
        return False
    if not (state.last_recipe_id and state.last_recipe_title):
        return False
    if state.status == STATUS_LOADING and state.request is not None:
        return state.request.last_recipe_id is not None
    return True


def context_bar_title(state: ChatState) -> str:
    """The title the "Sedang dibahas" bar must show for the current turn.

    Reviewer round 6: while loading, the turn may ride on a remembered dish that
    is not the pointer (`lele rica rica` after bandeng), and `last_recipe_title`
    still names the dish before it. Read the title from the request's id first;
    every stored entry has one, because `_store_answer` refuses an unnamed id.
    """
    if state.status == STATUS_LOADING and state.request is not None:
        recipe_id = state.request.last_recipe_id
        if recipe_id is not None:
            for entry in state.recent_recipes:
                if entry["recipe_id"] == recipe_id and entry["title"]:
                    return entry["title"]
    return state.last_recipe_title or ""


def clear_context(state: ChatState) -> None:
    """Hapus: forget the recipe and revoke the right to read the memory back.

    A19 (reviewer finding 5): a queued request carries the old id and `_apply`
    would write it straight back, so the request is marked with the id it held.
    The request outlives the loading status: `_apply`'s error branch returns
    before clearing it, so a failed follow-up still holds `(prompt, old_id)`.
    Hapus must therefore cancel whatever is pending, not only while
    `STATUS_LOADING`, or "Coba lagi" would send the deleted id and restore the bar.

    Reviewer round 3: cancellation is about the *old* recipe only. A request that
    already carried no id (`last_recipe_id is None`) never held the deleted
    recipe, so it stays uncancelled and its answer may still set a new context.
    `_store_answer` tells the two ids apart through `cancelled_recipe_id`.
    """
    _forget_pointer(state)
    state.context_cancelled_by_user = True
    request = state.request
    if request is None or request.last_recipe_id is None:
        return
    state.request = replace(
        request,
        last_recipe_id=None,
        cancelled_recipe_id=request.last_recipe_id,
        pinned=False,
    )


def _forget_pointer(state: ChatState) -> None:
    """Drop the recipe on the table; the memory fallback stays usable.

    Discovery forgets the pointer while keeping `recent_recipes`, and Hapus uses
    the same reset before revoking the fallback on top of it.
    """
    state.last_recipe_id = None
    state.last_recipe_title = None


def reset(state: ChatState) -> None:
    """New conversation: empty thread, no context, nothing queued."""
    state.messages = []
    state.status = STATUS_IDLE
    state.request = None
    state.stream_index = None
    state.turn_discovery = False
    state.turn_clarify = False
    _forget_pointer(state)
    # The Hapus mark is sticky through discovery, so only a new conversation
    # revokes it without a recipe answer.
    state.context_cancelled_by_user = False
    state.recent_recipes = []


def _apply(state: ChatState, request: Request, answer: Answer) -> None:
    # The card follows the answer, not the request: `answer()` may ignore the id
    # the UI sent and retrieve a different dish, so `Masih merujuk` is honest only
    # when the answer kept the id that was sent. `resep ayam geprek` after "Ayam
    # Kecap Pedas" must render as a recipe card with its own title and source.
    # Spec:40: an explicit recipe request keeps its heading even when the answer
    # repeats the remembered id, because the user asked for that recipe again.
    followup = (
        bool(answer.recipe_id)
        and answer.recipe_id == request.last_recipe_id
        and should_use_context(request.prompt)
    )
    # The title this answer is about: the dish it answered with, or, for a
    # follow-up, the one already on the table.
    title = _top_title(answer)
    if title is None and followup:
        title = state.last_recipe_title
    if answer.route in (ROUTE_REVIEW, ROUTE_BLOCK):
        # One copy for every refusal: off-topic, jailbreak, REVIEW, blocked output.
        # A guardrail refusal must never change "Sedang dibahas" or recent_recipes.
        state.messages.append(
            Message(ROLE_CHEF, kind=KIND_GUARDRAIL, text=chef.STANDARD_REPLY)
        )
        # A18: a discovery turn ends the context even when the gate refuses it.
        # Without this the bar hides but the pointer survives, and the next
        # "bahannya apa?" sends the old id and brings the dish back. A
        # clarification is the exception: its recipe must survive the turn.
        if state.turn_discovery and not state.turn_clarify:
            _forget_pointer(state)
    elif answer.route == ROUTE_EMPTY:
        state.messages.append(
            Message(
                ROLE_CHEF,
                kind=KIND_EMPTY,
                text=answer.answer or chef.EMPTY_REPLY,
                suggestions=EMPTY_SUGGESTIONS,
            )
        )
        # A18, same rule as REVIEW/BLOCK: a discovery turn that finds nothing
        # forgets the pointer too, or the old recipe returns on the follow-up.
        if state.turn_discovery and not state.turn_clarify:
            _forget_pointer(state)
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
                _forget_pointer(state)
        else:
            state.messages.append(
                Message(
                    ROLE_CHEF,
                    kind=KIND_FOLLOWUP if followup else KIND_RECIPE,
                    text=answer.answer,
                    title=title,
                )
            )
            _store_answer(state, request, answer, title)
        # The output gate approved this text. Hold it in the message and let the
        # app write that stored text into the live bubble; `Answer.answer` has
        # already been through the guardrail, so no draft can reach the DOM.
        state.status = STATUS_STREAMING
        state.stream_index = len(state.messages) - 1
        state.request = None
        return
    # REVIEW/BLOCK and EMPTY are terminal panels, not writing: their copy is
    # already in the message and no segment is ever cut from `answer.answer`.
    state.status = STATUS_IDLE
    state.stream_index = None
    state.request = None


def _store_answer(
    state: ChatState, request: Request, answer: Answer, title: str | None
) -> None:
    """Make this answer's recipe the pointer and the newest memory entry.

    A19: a cancelled turn still shows its answer, but the recipe the user just
    deleted must not come back with it. Reviewer round 3: only that id is
    blocked; an answer naming a different dish is new information and takes the
    place the user cleared, so a follow-up in flight cannot strand the memory.

    OpenCode reviewer round 4: a REVIEW/BLOCK answer carries the refused id but
    no sources, so `title` is empty. Do not overwrite the title the pointer or
    the memory already holds for that same dish; the bar and rule 1 both read it.
    """
    if not answer.recipe_id or answer.recipe_id == request.cancelled_recipe_id:
        return
    if title is None and answer.recipe_id == state.last_recipe_id:
        title = state.last_recipe_title
    if title is None:
        title = _existing_title(state, answer.recipe_id)
    # Reviewer round 6: a REVIEW/BLOCK answer for a dish neither the pointer nor
    # the memory can name has no title. Writing it would move the bar to an
    # unnamed dish and spend one of the five memory slots on it; five refusals
    # would evict a real recipe. The refusal message is already stored.
    if title is None:
        return
    state.last_recipe_id = answer.recipe_id
    state.last_recipe_title = title
    state.context_cancelled_by_user = False
    _remember(state, answer.recipe_id, title)


def _existing_title(state: ChatState, recipe_id: str) -> str | None:
    """The non-empty title the memory already holds for `recipe_id`, if any."""
    for entry in state.recent_recipes:
        if entry["recipe_id"] == recipe_id and entry["title"]:
            return entry["title"]
    return None


def _remember(state: ChatState, recipe_id: str, title: str | None) -> None:
    """Put `recipe_id` first and drop the oldest entry past five.

    Spec `session-memory-chat-ui.md`: a later answer with the same recipe moves
    its entry to the front instead of duplicating it, so six distinct dishes
    leave five and the sixth evicts the oldest. OpenCode reviewer round 4: an
    empty title (a gate refusal with no source) keeps the old one for the same
    recipe instead of erasing it.
    """
    existing = _existing_title(state, recipe_id) or ""
    entry = {"recipe_id": recipe_id, "title": title or existing}
    rest = [item for item in state.recent_recipes if item["recipe_id"] != recipe_id]
    state.recent_recipes = [entry, *rest][:RECENT_LIMIT]


def _top_title(answer: Answer) -> str | None:
    if not answer.sources:
        return None
    return answer.sources[0].title
