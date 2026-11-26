"""HTML builders for the chat surface. Pure string functions, no Streamlit.

The chef answer arrives as prose (max 200 words, prompt A11), not as structured
data, so `parse_answer` reads the shape it was told to write: a lead sentence,
then `Bahan` and `Cara`. Numbers written by the model are kept (`<li value>`),
never recounted here. Everything user- or model-authored is escaped first and
only then gets the small amount of inline bold it may contain.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field

from prompts import chef

from . import state

_NUMBERED = re.compile(r"^(\d{1,3})[.)]\s+(.+)$")
_BULLET = re.compile(r"^[-*\u2022\u00b7\u2013\u2014]\s+(.+)$")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_MD_HEADING = re.compile(r"^#{1,6}\s*")
_TIP = re.compile(r"^\**\s*tips\b", re.IGNORECASE)

_HEADINGS = {
    "bahan": "Bahan",
    "bahan bahan": "Bahan",
    "bahan-bahan": "Bahan",
    "bumbu": "Bumbu",
    "bumbu halus": "Bumbu",
    "bumbu yang dihaluskan": "Bumbu",
    "cara": "Cara",
    "cara membuat": "Cara",
    "cara masak": "Cara",
    "langkah": "Cara",
    "langkah langkah": "Cara",
    "langkah-langkah": "Cara",
    "langkah memasak": "Cara",
}

# Models sometimes write the whole answer on one line: `... koleksi saya.
# **Bahan:** - 500 gr ...`. These turn the separators back into line breaks so
# the line-based parser above can see the shape. Only whitespace in front of a
# marker is touched: `1/2`, `limau/nipis` and hyphenated words stay whole.
_NEWLINE_BEFORE_HEADING = re.compile(
    r"[ \t]+(?=\*\*\s*(?:bahan(?:\s+bahan)?|bumbu|langkah(?:\s+langkah)?|"
    r"cara(?:\s+(?:membuat|masak))?|tips)[^*:\n]*:\*\*)",
    re.IGNORECASE,
)
_NEWLINE_BEFORE_BULLET = re.compile(r"[ \t]+(?=[-*\u2022\u00b7]\s)")
_NEWLINE_BEFORE_STEP = re.compile(r"[ \t]+(?=\d{1,3}[.)]\s)")


def _break_inline_markers(text: str) -> str:
    """Put a newline before a heading, bullet or step number written inline."""
    flat = (text or "").replace("\r", "")
    flat = _NEWLINE_BEFORE_HEADING.sub("\n", flat)
    flat = _NEWLINE_BEFORE_BULLET.sub("\n", flat)
    return _NEWLINE_BEFORE_STEP.sub("\n", flat)


@dataclass(frozen=True)
class Item:
    text: str
    number: int | None = None
    listed: bool = False


@dataclass(frozen=True)
class Section:
    title: str
    items: tuple[Item, ...]
    ordered: bool = False


@dataclass(frozen=True)
class ParsedAnswer:
    lead: tuple[str, ...] = ()
    sections: tuple[Section, ...] = ()
    tips: tuple[str, ...] = ()


@dataclass
class _SectionBuilder:
    title: str
    items: list[Item] = field(default_factory=list)
    ordered: bool = False


def parse_answer(text: str) -> ParsedAnswer:
    lead: list[str] = []
    sections: list[_SectionBuilder] = []
    tips: list[str] = []
    buffer: list[str] = []
    current: _SectionBuilder | None = None

    def flush_paragraph() -> None:
        if not buffer:
            return
        paragraph = " ".join(part for part in buffer if part).strip()
        buffer.clear()
        if not paragraph:
            return
        if current is None:
            lead.append(paragraph)
        else:
            current.items.append(Item(paragraph))

    def open_section(title: str) -> _SectionBuilder:
        nonlocal current
        builder = _SectionBuilder(title)
        sections.append(builder)
        current = builder
        return builder

    for raw in _break_inline_markers(text).split("\n"):
        line = raw.strip()
        if not line:
            flush_paragraph()
            continue
        if _TIP.match(line) and ":" in line:
            flush_paragraph()
            tips.append(line)
            continue
        heading = _heading(line)
        if heading is not None:
            flush_paragraph()
            open_section(heading)
            continue
        numbered = _NUMBERED.match(line)
        if numbered:
            flush_paragraph()
            builder = current or open_section("")
            builder.ordered = True
            builder.items.append(Item(numbered.group(2).strip(), int(numbered.group(1)), True))
            continue
        bullet = _BULLET.match(line)
        if bullet:
            flush_paragraph()
            builder = current or open_section("")
            builder.items.append(Item(bullet.group(1).strip(), None, True))
            continue
        buffer.append(line)

    flush_paragraph()
    return ParsedAnswer(
        lead=tuple(lead),
        sections=tuple(
            Section(builder.title, tuple(builder.items), builder.ordered)
            for builder in sections
            if builder.items
        ),
        tips=tuple(tips),
    )


def _heading(line: str) -> str | None:
    candidate = _MD_HEADING.sub("", line).strip()
    if candidate.startswith("**") and candidate.endswith("**"):
        candidate = candidate[2:-2].strip()
    key = candidate.rstrip(":").strip().casefold()
    return _HEADINGS.get(key)


def inline(text: str) -> str:
    """Escape, then allow the one emphasis mark the prompt uses."""
    return _BOLD.sub(r"<strong>\1</strong>", html.escape(text or "", quote=True))


def _items_html(section: Section) -> str:
    if section.ordered:
        rows = []
        for item in section.items:
            value = f' value="{item.number}"' if item.number is not None else ""
            rows.append(f"<li{value}>{inline(item.text)}</li>")
        return '<ol class="rq-steps">' + "".join(rows) + "</ol>"
    if any(item.listed for item in section.items):
        rows = "".join(f"<li>{inline(item.text)}</li>" for item in section.items)
        return '<ul class="rq-ingredients">' + rows + "</ul>"
    return "".join(f'<p class="rq-lead">{inline(item.text)}</p>' for item in section.items)


def render_answer(text: str, *, drop_lead: str | None = None) -> str:
    parsed = parse_answer(text)
    lead = list(parsed.lead)
    if drop_lead and lead and _same(lead[0], drop_lead):
        lead = lead[1:]
    parts = [f'<p class="rq-lead">{inline(paragraph)}</p>' for paragraph in lead]
    for section in parsed.sections:
        parts.append('<section class="rq-part">')
        if section.title:
            parts.append(f'<h4 class="rq-part-title">{html.escape(section.title)}</h4>')
        parts.append(_items_html(section))
        parts.append("</section>")
    for tip in parsed.tips:
        parts.append(f'<p class="rq-tip">{inline(tip)}</p>')
    return "".join(parts)


def _same(left: str, right: str) -> bool:
    return re.sub(r"\s+", " ", left).strip().casefold() == re.sub(
        r"\s+", " ", right
    ).strip().casefold()


def _row(avatar_class: str, avatar_text: str, body: str) -> str:
    return (
        '<div class="rq-row">'
        f'<div class="rq-avatar {avatar_class}" aria-hidden="true">{avatar_text}</div>'
        f'<div class="rq-body">{body}</div>'
        "</div>"
    )


def header_html() -> str:
    return (
        '<header class="rq-head">'
        '<h1 class="rq-app-title">Tanya Resep</h1>'
        '<p class="rq-sub">Asisten Resep · menjawab dari koleksi resep yang tersedia</p>'
        "</header>"
    )


def welcome_html() -> str:
    return (
        '<section class="rq-welcome">'
        '<div class="rq-mark" aria-hidden="true">AR</div>'
        '<h2 class="rq-hello">Selamat datang. Resep apa yang Anda cari?</h2>'
        '<p class="rq-welcome-text">Saya asisten resep. Sebutkan hidangan, bahan, atau '
        "selera Anda — saya akan mencari bahan dan langkah dari koleksi yang tersedia.</p>"
        "</section>"
    )


def brand_html() -> str:
    return (
        '<div class="rq-brand"><span class="rq-brand-name">Tanya Resep</span>'
        '<p class="rq-brand-sub">Asisten Resep</p></div>'
    )


def nav_html() -> str:
    return '<span class="rq-nav-active">Percakapan</span>'


def side_note_html() -> str:
    return (
        '<p class="rq-side-note">Jawaban diambil dari koleksi resep. '
        "Saya tidak menambah bahan atau langkah.</p>"
    )


def context_bar_html(title: str) -> str:
    return (
        '<div class="rq-context">'
        '<span class="rq-context-label">Sedang dibahas</span>'
        f'<span class="rq-context-title" title="{html.escape(title, quote=True)}">'
        f"{html.escape(title)}</span>"
        "</div>"
    )


PROGRESS_LABEL = "Saya sedang mencari resep dan menyiapkan jawabannya…"

# Display segmentation for the approved text. These are not gateway tokens: the
# whole answer already passed the output gate before the first one is rendered.
STREAM_MIN_WORDS = 3
STREAM_MAX_WORDS = 8
# 31 segments at the 60 ms floor keep a 200-word answer under two seconds; very
# long answers merge adjacent segments instead of stretching the cadence.
STREAM_MAX_SEGMENTS = 31
STREAM_MIN_MS = 15
STREAM_MAX_MS = 35
STREAM_BUDGET_MS = 450

_TOKEN = re.compile(r"\S+\s*")
_SENTENCE_END = (".", "!", "?", "…")

# Autoscroll decision, locked once per turn. The script carries no model text;
# the text itself is escaped server-side into the frame.
_AUTOSCROLL = """<script>
(function(){
  var t=document.querySelector('.st-key-thread');
  if(!t)return;
  var m=window.matchMedia('(max-width: 820px)').matches;
  var s=window.__rqScroll;
  if(!s||s.turn!==%d){
    s={turn:%d,mobile:m,stick:!m&&(t.scrollHeight-t.scrollTop-t.clientHeight)<=24};
    window.__rqScroll=s;
  }
  if(s.stick&&!s.mobile){t.scrollTop=t.scrollHeight;}
})();
</script>"""

_LAST_BLOCK_END = re.compile(r"(</(?:p|li)>)(?!.*</(?:p|li)>)", re.DOTALL)


def _with_inline_caret(rendered_html: str) -> str:
    caret = '<span class="rq-caret" aria-hidden="true"></span>'
    updated, count = _LAST_BLOCK_END.subn(rf"{caret}\1", rendered_html, count=1)
    return updated if count else rendered_html + caret


def _word_count(text: str) -> int:
    return len(re.findall(r"\S+", text))


def stream_segments(text: str) -> tuple[str, ...]:
    """Cut approved prose into display segments of 3-8 words or to punctuation.

    Whitespace is kept exactly: `"".join(stream_segments(text)) == text`. A
    sentence end closes a segment once it has enough words, and an eight-word
    run closes one regardless. When the result would exceed `STREAM_MAX_SEGMENTS`
    (only very long answers), the smallest neighbouring pair is merged so the
    total can still stay under two seconds; that is a display compromise, never
    a guardrail decision.
    """
    segments: list[str] = []
    current: list[str] = []
    words = 0
    for token in _TOKEN.findall(text or ""):
        current.append(token)
        words += 1
        if words >= STREAM_MAX_WORDS or (
            words >= STREAM_MIN_WORDS and token.rstrip().endswith(_SENTENCE_END)
        ):
            segments.append("".join(current))
            current = []
            words = 0
    if current:
        segments.append("".join(current))
    while len(segments) > STREAM_MAX_SEGMENTS:
        best = min(
            range(len(segments) - 1),
            key=lambda index: _word_count(segments[index])
            + _word_count(segments[index + 1]),
        )
        segments[best : best + 2] = [segments[best] + segments[best + 1]]
    return tuple(segments)


def stream_delay_ms(count: int) -> int:
    """Milliseconds between segments: 60-120 ms, tuned to a 1.9 s budget."""
    if count <= 0:
        return STREAM_MIN_MS
    return max(STREAM_MIN_MS, min(STREAM_MAX_MS, STREAM_BUDGET_MS // count))


def _live_status(text: str) -> str:
    return f'<p class="rq-sr-only" role="status" aria-live="polite">{text}</p>'


def _source_text(message: state.Message) -> str:
    if not message.title:
        return ""
    label = "Berdasarkan resep" if message.kind == state.KIND_RECIPE else "Masih merujuk"
    return f"{label}: {message.title}"


def progress_html() -> str:
    """The waiting bubble that replaces the skeleton; no answer text is in it."""
    body = (
        '<article class="rq-bubble rq-chef-b" aria-busy="true">'
        f'<p class="rq-progress-label">{PROGRESS_LABEL}</p>'
        '<div class="rq-dots" aria-hidden="true"><span></span><span></span>'
        "<span></span></div></article>"
        + _live_status("Pertanyaan sedang diproses.")
    )
    return _row("rq-chef-av", "AR", body)


def stream_frame_html(
    message: state.Message,
    segments: tuple[str, ...],
    count: int,
    *,
    turn_id: int,
) -> str:
    """One frame of the live bubble: the formatted answer up to `count`, caret, source.

    The text comes from the stored, gate-approved message and goes through the
    same `render_answer` as the settled bubble, so a one-line answer shows its
    headings and lists while it streams; nothing is escaped twice and no
    markdown reaches the frame. The only script is the fixed autoscroll helper.
    Source appears only in the final frame, as the last child of the bubble.
    """
    text = "".join(segments[:count])
    done = count >= len(segments)
    rendered = render_answer(text)
    if not done:
        rendered = _with_inline_caret(rendered)
    source = ""
    if done:
        label = _source_text(message)
        if label:
            source = f'<p class="rq-source">{html.escape(label)}</p>'
    if done:
        status = _live_status("Jawaban selesai.")
    elif count == 1:
        status = _live_status("Jawaban sedang ditulis.")
    else:
        status = _live_status("")
    body = (
        f'<article class="rq-bubble rq-chef-b" aria-busy="{"false" if done else "true"}">'
        f'<div class="rq-stream-text">{rendered}</div>'
        f"{source}</article>"
        f"{status}{_AUTOSCROLL % (turn_id, turn_id)}"
    )
    return _row("rq-chef-av", "AR", body)


def error_panel_html(message: str, *, bare: bool = False) -> str:
    """The retry button is a Streamlit widget, so the app can wrap this panel.

    `bare` drops the panel fill, for the case where the app's container already
    supplies the danger-soft surface and holds the button.
    """
    classes = "rq-notice rq-error rq-error-inline" if bare else "rq-notice rq-error"
    return (
        f'<div class="{classes}">'
        '<p class="rq-error-title">Jawaban belum tersedia</p>'
        f"<p>{inline(message or chef.ERROR_REPLY)}</p>"
        "</div>"
    )


def guardrail_html(message: str) -> str:
    return _row(
        "rq-chef-av",
        "AR",
        f'<div class="rq-notice rq-guard"><p>{inline(message)}</p></div>',
    )


def message_html(message: state.Message) -> str:
    """One thread message as HTML. Chips are widgets, so they live in the app."""
    if message.role == state.ROLE_USER:
        img = ""
        if message.image_data_url:
            img = (
                f'<img class="rq-user-img" src="{html.escape(message.image_data_url, quote=True)}" '
                'alt="Foto bahan masakan" />'
            )
        return _row(
            "rq-user-av",
            "A",
            f'<div class="rq-bubble rq-user-b">{img}{inline(message.text)}</div>',
        )
    if message.kind == state.KIND_GUARDRAIL:
        return guardrail_html(message.text)
    if message.kind == state.KIND_ERROR:
        return _row("rq-chef-av", "AR", error_panel_html(message.text))
    if message.kind == state.KIND_EMPTY:
        return _row(
            "rq-chef-av",
            "AR",
            f'<div class="rq-bubble rq-chef-b">{render_answer(message.text)}</div>',
        )
    if message.kind == state.KIND_DISCOVERY:
        # A18: discovery asks for ideas, so this card is prose only. It never
        # emits `rq-recipe-title` or `rq-source` — no heading, neutral or not.
        return _row(
            "rq-chef-av",
            "AR",
            f'<div class="rq-bubble rq-chef-b">{render_answer(message.text)}</div>',
        )
    body = render_answer(message.text)
    source = ""
    label = _source_text(message)
    if label:
        source = f'<p class="rq-source">{html.escape(label)}</p>'
    return _row(
        "rq-chef-av",
        "AR",
        f'<article class="rq-bubble rq-chef-b">{body}{source}</article>',
    )
