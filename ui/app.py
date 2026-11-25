"""Streamlit entry point for Tanya Resep (frontend lane).

One surface, eight states. The whole page re-runs on any widget event, so the
shared resource rule is: `rag.answer.answer` is reached only through the queued
request in `ui.state` — a plain re-run never calls it. Run with:

    python run_streamlit.py
"""

from __future__ import annotations

import logging

import streamlit as st

from ui import components, service, styles
from ui import state as chat

logger = logging.getLogger(__name__)

STATE_KEY = "chat"
QUEUED_KEY = "queued_prompt"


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

    if chat.context_bar_visible(state):
        _context_bar(state)

    _thread(state)

    # The skeleton is on screen now; spend the one model call, then redraw.
    if state.status == chat.STATUS_LOADING:
        try:
            chat.resolve(state, service.ask)
        except Exception:  # the seam is meant never to raise; if it does, no traceback on screen
            logger.exception("answer() raised; showing the readable error panel")
            chat.fail(state)
        st.rerun()

    typed = st.chat_input("Tanya resep, misalnya: bantu saya pilih resep?")
    queued = st.session_state.pop(QUEUED_KEY, None)
    if (typed or queued) and chat.begin(state, typed or queued):
        st.rerun()


def _state() -> chat.ChatState:
    state = st.session_state.get(STATE_KEY)
    if not isinstance(state, chat.ChatState):
        state = chat.new_state()
        st.session_state[STATE_KEY] = state
    return state


def _sidebar() -> None:
    with st.sidebar:
        st.html(components.brand_html())
        st.html(components.nav_html())
        st.button("Percakapan baru", key="reset", on_click=_new_conversation)
        st.html(components.side_note_html())


def _context_bar(state: chat.ChatState) -> None:
    with st.container(key="ctx"):
        left, right = st.columns([1, 0.14], vertical_alignment="center", gap="small")
        with left:
            st.html(components.context_bar_html(chat.context_bar_title(state)))
        with right:
            st.button("Hapus", key="clear-ctx", on_click=_clear_context)


def _thread(state: chat.ChatState) -> None:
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
            return
        for index, message in enumerate(state.messages):
            if message.kind == chat.KIND_ERROR:
                with st.container(key=f"notice-{index}"):
                    st.html(components.error_panel_html(message.text, bare=True))
                    st.button("Coba lagi", key=f"retry-{index}", on_click=_retry)
                continue
            st.html(components.message_html(message))
            if message.suggestions:
                _suggestions(message.suggestions)
        if state.status == chat.STATUS_LOADING:
            st.html(components.skeleton_html())


def _suggestions(prompts: tuple[str, ...]) -> None:
    with st.container(key="chips", horizontal=True, gap="small"):
        for index, prompt in enumerate(prompts):
            st.button(
                prompt,
                key=f"chip-{index}",
                on_click=_queue,
                args=(prompt,),
                width="content",
            )


def _queue(prompt: str) -> None:
    """Chips cannot prefill st.chat_input, so they inject the turn instead."""
    st.session_state[QUEUED_KEY] = prompt


def _retry() -> None:
    chat.retry(_state())


def _clear_context() -> None:
    chat.clear_context(_state())


def _new_conversation() -> None:
    chat.reset(_state())
    st.session_state.pop(QUEUED_KEY, None)


main()
