"""Streamlit entry point for Tanya Resep (frontend lane).

One surface, eight states. The whole page re-runs on any widget event, so the
shared resource rule is: `rag.answer.answer` is reached only through the queued
request in `ui.state` — a plain re-run never calls it. Run with:

    python run_streamlit.py
"""

from __future__ import annotations

import base64
import logging
import os
import time

import httpx
import streamlit as st

from rag import answer as rag_answer, vision
from ui import components, styles
from ui import state as chat

logger = logging.getLogger(__name__)

STATE_KEY = "chat"
QUEUED_KEY = "queued_prompt"
CAMERA_KEY = "camera_image"


def main() -> None:
    st.set_page_config(
        page_title="Tanya Resep · Asisten Resep",
        layout="wide",
        initial_sidebar_state="auto",
    )
    st.html(styles.CSS)

    state = _state()
    _sidebar()

    st.html(components.header_html())

    live = _thread(state)

    # The progress bubble is on screen now; spend the one model call, then write
    # the approved text into the same slot. REVIEW/BLOCK/EMPTY/ERROR keep their
    # existing components and take the ordinary rerun.
    if state.status == chat.STATUS_PROGRESS:
        try:
            chat.resolve(state, _ask)
        except Exception:  # the seam is meant never to raise; if it does, no traceback on screen
            logger.exception("answer() raised; showing the readable error panel")
            chat.fail(state)
        if state.status == chat.STATUS_STREAMING and live is not None:
            _stream(state, live)
        else:
            st.rerun()

    submitted = st.chat_input(
        "Tanya resep, misalnya: bantu saya pilih resep?",
        accept_file=True,
        file_type=["png", "jpg", "jpeg", "webp"],
    )
    typed, image = _unpack_submission(submitted)
    queued = st.session_state.pop(QUEUED_KEY, None)
    camera_image = st.session_state.pop(CAMERA_KEY, None)
    if camera_image is not None and image is None:
        image = camera_image
    if (typed or queued or image is not None) and chat.begin(
        state, typed or queued or "", image=image
    ):
        st.rerun()


def _unpack_submission(submitted) -> tuple[str, tuple[bytes, str] | None]:
    if submitted is None:
        return "", None
    if isinstance(submitted, str):
        return submitted, None
    text = getattr(submitted, "text", "") or ""
    files = getattr(submitted, "files", None) or []
    if not files:
        return text, None
    uploaded = files[0]
    size = getattr(uploaded, "size", None)
    if isinstance(size, int) and size > vision.MAX_IMAGE_BYTES:
        st.warning(vision.IMAGE_TOO_LARGE_REPLY)
        return text, None
    data = uploaded.getvalue()
    if not data:
        return text, None
    mime = getattr(uploaded, "type", None) or _mime_from_name(getattr(uploaded, "name", ""))
    return text, (data, mime)


def _mime_from_name(name: str) -> str:
    lower = (name or "").lower()
    if lower.endswith(".png"):
        return "image/png"
    if lower.endswith(".webp"):
        return "image/webp"
    return "image/jpeg"


def _ask(query: str, last_recipe_id: str | None, *, pinned: bool = False, **kwargs):
    backend_url = os.getenv("BACKEND_URL", "").strip().rstrip("/")
    if backend_url:
        payload: dict[str, object] = {
            "query": query,
            "last_recipe_id": None if pinned else last_recipe_id,
            "pinned_recipe_id": last_recipe_id if pinned else None,
            "in_conversation": bool(kwargs.get("in_conversation", False)),
            "history": kwargs.get("history"),
        }
        image = kwargs.get("image")
        if image is not None:
            payload["image_b64"] = base64.b64encode(image[0]).decode("ascii")
            payload["image_mime"] = image[1]
        headers = {}
        api_key = os.getenv("BACKEND_API_KEY", "").strip()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        resp = httpx.post(
            f"{backend_url}/ask",
            json=payload,
            headers=headers,
            timeout=120.0,
        )
        resp.raise_for_status()
        data = resp.json()
        return rag_answer.Answer(
            answer=data["answer"],
            sources=tuple(rag_answer.Source(**s) for s in data.get("sources", [])),
            route=data["route"],
            recipe_id=data.get("recipe_id"),
            discovery=bool(data.get("discovery", False)),
        )
    if pinned:
        return rag_answer.answer(query, pinned_recipe_id=last_recipe_id, **kwargs)
    return rag_answer.answer(query, last_recipe_id=last_recipe_id, **kwargs)


def _state() -> chat.ChatState:
    state = st.session_state.get(STATE_KEY)
    if not isinstance(state, chat.ChatState):
        state = chat.new_state()
        st.session_state[STATE_KEY] = state
    elif state.status == chat.STATUS_STREAMING:
        # A rerun interrupted the animation: the approved text is already stored
        # whole in its message, so close the bubble instead of leaving it live.
        chat.finish_stream(state)
    return state


def _sidebar() -> None:
    with st.sidebar:
        st.html(components.brand_html())
        st.html(components.nav_html())
        st.button("Percakapan baru", key="reset", on_click=_new_conversation)
        with st.popover("Foto bahan (Kamera)"):
            snap = st.camera_input("Arahkan kamera ke bahan masakan", key="camera_input")
            if snap is not None and st.button("Cari resep dari foto ini", key="send_camera"):
                st.session_state[CAMERA_KEY] = (
                    snap.getvalue(),
                    getattr(snap, "type", None) or "image/jpeg",
                )
                st.rerun()
        st.html(components.side_note_html())


def _thread(state: chat.ChatState):
    # `height` is not the visual height: CSS owns that (`styles.py`, formula
    # `calc(100vh - 322px)` with `!important`). Streamlit 1.67 only turns
    # `autoscroll` on when the proto carries `pixelHeight`, and it refuses before
    # the frontend sees the key, so the value must exist. 322 is chosen to match
    # the formula's constant, not to size the box. See the regression test in
    # `tests/ui/test_app.py`.
    with st.container(key="thread", border=False, autoscroll=True, height=322):
        if state.conversation_empty:
            st.html(components.welcome_html())
            _suggestions(chat.SUGGESTIONS)
            return None
        _thread_messages(state)
        # The live bubble keeps one slot from progress through writing: the
        # frames only replace this slot's content, so the bubble never moves and
        # no second chef bubble is appended.
        live = st.empty()
        if state.status == chat.STATUS_PROGRESS:
            live.html(components.progress_html())
        return live


def _thread_messages(state: chat.ChatState) -> None:
    """Draw the stored thread. The message the live slot owns is not drawn here."""
    for index, message in enumerate(state.messages):
        # `_apply()` stores the approved answer and points `stream_index` at it.
        # Drawing that message here too would put two identical chef bubbles on
        # the page; the live slot is the only place a streaming answer appears.
        if state.status == chat.STATUS_STREAMING and index == state.stream_index:
            continue
        if message.kind == chat.KIND_ERROR:
            with st.container(key=f"notice-{index}"):
                st.html(components.error_panel_html(message.text, bare=True))
                st.button("Coba lagi", key=f"retry-{index}", on_click=_retry)
            continue
        st.html(components.message_html(message))
        if message.suggestions:
            _suggestions(message.suggestions, prefix=f"msg-{index}")


def _stream(state: chat.ChatState, live) -> None:
    """Write the gate-approved message into the live slot, one segment at a time."""
    message = chat.stream_message(state)
    if message is None:
        chat.finish_stream(state)
        return
    segments = components.stream_segments(message.text)
    if not segments:
        chat.finish_stream(state)
        return
    delay = _stream_delay_ms(len(segments))
    for count in range(1, len(segments) + 1):
        live.html(
            components.stream_frame_html(
                message, segments, count, turn_id=state.turn_id
            ),
            unsafe_allow_javascript=True,
        )
        if count < len(segments) and delay:
            time.sleep(delay / 1000)
    chat.finish_stream(state)


def _stream_delay_ms(count: int) -> int:
    """Production cadence, with an env override so tests do not sleep."""
    raw = os.environ.get("PROJECT_NLP_STREAM_DELAY_MS")
    if raw is not None:
        try:
            return max(0, int(raw))
        except ValueError:
            pass
    return components.stream_delay_ms(count)


def _suggestions(prompts: tuple[str, ...], *, prefix: str = "") -> None:
    container_key = f"chips-{prefix}" if prefix else "chips"
    button_prefix = f"chip-{prefix}-" if prefix else "chip-"
    with st.container(key=container_key, horizontal=True, gap="small"):
        for index, prompt in enumerate(prompts):
            st.button(
                prompt,
                key=f"{button_prefix}{index}",
                on_click=_queue,
                args=(prompt,),
                width="content",
            )


def _queue(prompt: str) -> None:
    """Chips cannot prefill st.chat_input, so they inject the turn instead."""
    st.session_state[QUEUED_KEY] = prompt


def _retry() -> None:
    chat.retry(_state())


def _new_conversation() -> None:
    chat.reset(_state())
    st.session_state.pop(QUEUED_KEY, None)


main()
