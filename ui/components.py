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
    "cara": "Cara",
    "cara membuat": "Cara",
    "cara masak": "Cara",
    "langkah": "Cara",
    "langkah langkah": "Cara",
    "langkah-langkah": "Cara",
    "langkah memasak": "Cara",
}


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

    for raw in (text or "").replace("\r", "").split("\n"):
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


def skeleton_html() -> str:
    return _row(
        "rq-chef-av",
        "AR",
        '<div class="rq-bubble rq-chef-b" role="status" aria-busy="true" aria-live="polite">'
        '<p class="rq-loading">Saya sedang mencari di koleksi…</p>'
        '<div class="rq-skel rq-w90"></div><div class="rq-skel rq-w70"></div>'
        '<div class="rq-skel rq-w55"></div>'
        "</div>",
    )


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
        return _row(
            "rq-user-av",
            "A",
            f'<div class="rq-bubble rq-user-b">{inline(message.text)}</div>',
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
    body = render_answer(message.text, drop_lead=message.title)
    is_recipe = message.kind == state.KIND_RECIPE
    title = (
        f'<h3 class="rq-recipe-title">{html.escape(message.title)}</h3>'
        if message.title and is_recipe
        else ""
    )
    source = ""
    if message.title:
        label = "Berdasarkan resep" if is_recipe else "Masih merujuk"
        source = f'<p class="rq-source">{label}: {html.escape(message.title)}</p>'
    return _row(
        "rq-chef-av",
        "AR",
        f'<article class="rq-bubble rq-chef-b">{title}{body}{source}</article>',
    )
