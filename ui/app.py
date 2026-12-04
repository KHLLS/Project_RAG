"""Streamlit entry point for Tanya Resep (frontend lane).

One surface, eight states. The whole page re-runs on any widget event, so the
shared resource rule is: `rag.answer.answer` is reached only through the queued
request in `ui.state` — a plain re-run never calls it. Run with:

    python run_streamlit.py
"""

from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import logging
import os
from pathlib import Path
import sys
import time

_ROOT = str(Path(__file__).resolve().parent.parent)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import httpx
import streamlit as st

from rag import answer as rag_answer, config as rag_config, vision
from ui import components, styles
from ui import state as chat

logger = logging.getLogger(__name__)

STATE_KEY = "chat"
QUEUED_KEY = "queued_prompt"
CAMERA_KEY = "camera_image"
MODELS_KEY = "models"
ACTIVE_MODEL_KEY = "active_model"
COMPARE_MODE_KEY = "compare_mode"
COMPARE_RESULTS_KEY = "compare_results"

DEFAULT_MODEL_SPEC: dict[str, str] = {
    "label": "DeepSeek V4.1 Flash (Default)",
    "model": rag_config.DEFAULT_OPENCODE_MODEL,
    "base_url": "",
    "api_key": "",
}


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

    if st.session_state.get(COMPARE_MODE_KEY):
        _compare_view()
        return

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


def _models() -> list[dict[str, str]]:
    models = st.session_state.get(MODELS_KEY)
    if not isinstance(models, list) or not models:
        models = [dict(DEFAULT_MODEL_SPEC)]
        st.session_state[MODELS_KEY] = models
    return models


def _active_model_spec() -> dict[str, str]:
    models = _models()
    chosen = st.session_state.get(ACTIVE_MODEL_KEY)
    for item in models:
        if item["label"] == chosen:
            return item
    return models[0]


def _model_overrides(spec: dict[str, str]) -> dict[str, str]:
    is_default = (
        spec["model"] == rag_config.DEFAULT_OPENCODE_MODEL
        and not spec["base_url"]
        and not spec["api_key"]
    )
    if is_default:
        return {}
    out: dict[str, str] = {"model": spec["model"]}
    if spec["base_url"]:
        out["model_base_url"] = spec["base_url"]
    if spec["api_key"]:
        out["model_api_key"] = spec["api_key"]
    return out


def _ask(
    query: str,
    last_recipe_id: str | None,
    *,
    pinned: bool = False,
    model_spec: dict[str, str] | None = None,
    **kwargs,
):
    overrides = _model_overrides(model_spec or _active_model_spec())
    backend_url = os.getenv("BACKEND_URL", "").strip().rstrip("/")
    if backend_url:
        payload: dict[str, object] = {
            "query": query,
            "last_recipe_id": None if pinned else last_recipe_id,
            "pinned_recipe_id": last_recipe_id if pinned else None,
            "in_conversation": bool(kwargs.get("in_conversation", False)),
            "history": kwargs.get("history"),
            **overrides,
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
        return rag_answer.answer(query, pinned_recipe_id=last_recipe_id, **overrides, **kwargs)
    return rag_answer.answer(query, last_recipe_id=last_recipe_id, **overrides, **kwargs)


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
        models = _models()
        labels = [m["label"] for m in models]
        pending_model = st.session_state.pop("pending_active_model", None)
        if pending_model in labels:
            st.session_state[ACTIVE_MODEL_KEY] = pending_model
        elif st.session_state.get(ACTIVE_MODEL_KEY) not in labels:
            st.session_state[ACTIVE_MODEL_KEY] = labels[0]
        st.selectbox("Model aktif", options=labels, key=ACTIVE_MODEL_KEY)
        with st.popover("Tambah / Kelola Model"):
            new_model = st.text_input(
                "Model ID",
                placeholder="mis. glm-5, gpt-4o-mini",
                key="new_model_id",
            )
            new_label = st.text_input(
                "Nama tampilan (opsional)",
                placeholder="mis. GLM-5",
                key="new_model_label",
            )
            new_url = st.text_input(
                "Base URL (opsional)",
                placeholder="Kosongkan = OpenCode Go",
                key="new_model_url",
            )
            new_key = st.text_input(
                "API Key (opsional)",
                type="password",
                placeholder="Kosongkan = OPENCODE_API_KEY",
                key="new_model_key",
            )
            if st.button("Simpan Model", key="add_model_btn", use_container_width=True):
                mid = new_model.strip()
                if not mid:
                    st.warning("Model ID wajib diisi.")
                else:
                    label = new_label.strip() or mid
                    if label in labels:
                        st.warning(f"Model '{label}' sudah ada.")
                    else:
                        models.append(
                            {
                                "label": label,
                                "model": mid,
                                "base_url": new_url.strip(),
                                "api_key": new_key.strip(),
                            }
                        )
                        st.session_state["pending_active_model"] = label
                        st.rerun()
            if len(models) > 1:
                st.divider()
                st.caption("Model tambahan:")
                for idx, item in enumerate(models[1:], start=1):
                    col_name, col_del = st.columns([3, 1])
                    col_name.caption(f"{item['label']} (`{item['model']}`)")
                    if col_del.button("Hapus", key=f"del_model_{idx}"):
                        removed = models.pop(idx)
                        if st.session_state.get(ACTIVE_MODEL_KEY) == removed["label"]:
                            st.session_state["pending_active_model"] = models[0]["label"]
                        st.rerun()
        st.toggle("Bandingkan Model", key=COMPARE_MODE_KEY)
        st.html(components.side_note_html())


def _run_one_compare(prompt: str, spec: dict[str, str]) -> dict[str, object]:
    started = time.perf_counter()
    try:
        ans = _ask(prompt, None, model_spec=spec)
        elapsed = round(time.perf_counter() - started, 2)
        return {
            "label": spec["label"],
            "model": spec["model"],
            "latency_s": elapsed,
            "words": len((ans.answer or "").split()),
            "sources": list(ans.sources),
            "route": ans.route,
            "answer": ans.answer,
            "error": "",
        }
    except Exception as exc:
        elapsed = round(time.perf_counter() - started, 2)
        return {
            "label": spec["label"],
            "model": spec["model"],
            "latency_s": elapsed,
            "words": 0,
            "sources": [],
            "route": "error",
            "answer": "",
            "error": str(exc),
        }


def _compare_view() -> None:
    st.subheader("Bandingkan Hasil Antar Model")
    models = _models()
    by_label = {m["label"]: m for m in models}
    labels = list(by_label.keys())
    if len(labels) < 2:
        st.info(
            "Tambahkan minimal 1 model lain di sidebar → **Tambah / Kelola Model** "
            "untuk membandingkan hasil secara berdampingan."
        )
    selected = st.multiselect(
        "Pilih model",
        options=labels,
        default=labels[:2],
        key="compare_selected",
    )
    prompt = st.text_input(
        "Pertanyaan resep untuk diuji",
        placeholder="Contoh: Resep rendang daging sapi",
        key="compare_prompt",
    )
    if st.button(
        "Jalankan Perbandingan",
        key="run_compare_btn",
        type="primary",
        disabled=not selected or not prompt.strip(),
    ):
        specs = [by_label[name] for name in selected if name in by_label]
        with st.spinner(f"Menjalankan {len(specs)} model secara paralel..."):
            with ThreadPoolExecutor(max_workers=len(specs)) as pool:
                rows = list(pool.map(lambda s: _run_one_compare(prompt.strip(), s), specs))
        history = st.session_state.setdefault(COMPARE_RESULTS_KEY, [])
        history.insert(0, {"prompt": prompt.strip(), "rows": rows})

    runs = st.session_state.get(COMPARE_RESULTS_KEY) or []
    for run_idx, run in enumerate(runs):
        rows = run["rows"]
        if not rows:
            continue
        ok_rows = [r for r in rows if not r["error"]]
        fastest = min((r["latency_s"] for r in ok_rows), default=None)
        header = f"Prompt: {run['prompt']}"
        container = st.container() if run_idx == 0 else st.expander(header, expanded=False)
        with container:
            if run_idx == 0:
                st.markdown(f"**{header}**")
            table = [
                {
                    "Model": f"{r['label']} (Tercepat)"
                    if fastest is not None and r["latency_s"] == fastest and not r["error"]
                    else r["label"],
                    "Model ID": r["model"],
                    "Latency (s)": r["latency_s"],
                    "Kata": r["words"],
                    "Sumber": len(r["sources"]),
                    "Route": r["route"],
                }
                for r in rows
            ]
            st.dataframe(table, use_container_width=True, hide_index=True)
            cols = st.columns(len(rows))
            for col, r in zip(cols, rows):
                with col:
                    with st.container(border=True):
                        st.markdown(f"**{r['label']}**")
                        st.caption(
                            f"⏱ {r['latency_s']}s · {r['words']} kata · "
                            f"{len(r['sources'])} sumber · `{r['route']}`"
                        )
                        if r["error"]:
                            st.error(r["error"])
                        else:
                            st.markdown(r["answer"])
                            if r["sources"]:
                                st.caption("Sumber:")
                                for src in r["sources"]:
                                    if getattr(src, "source_url", ""):
                                        st.markdown(f"- [{src.title}]({src.source_url})")
                                    else:
                                        st.markdown(f"- {src.title}")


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
