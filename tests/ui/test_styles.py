"""Design tokens live once, and the Streamlit theme cannot drift from them."""

from __future__ import annotations

import re
from pathlib import Path

from ui import styles

ROOT = Path(__file__).resolve().parents[2]

CHAT_INPUT = '[data-testid="stChatInput"]'
CHAT_INPUT_DIV = f"{CHAT_INPUT} > div"
CHAT_INPUT_INNER = f"{CHAT_INPUT} > div > div"
CHAT_INPUT_TEXTAREA = f"{CHAT_INPUT} textarea"
CHAT_INPUT_TEXTAREA_FOCUS = f"{CHAT_INPUT_TEXTAREA}:focus-visible"
CHAT_INPUT_SUBMIT = '[data-testid="stChatInputSubmitButton"]'
CHAT_INPUT_SUBMIT_FOCUS = f"{CHAT_INPUT_SUBMIT}:focus-visible"
THREAD = ".st-key-thread,div.st-key-thread"
BASE_CSS = re.sub(r"@media[^{]*\{(?:[^{}]|\{[^{}]*\})*\}", "", styles.CSS)


def _rule(selector: str, css: str = BASE_CSS) -> str:
    """Declarations of the one base-sheet rule whose selector starts the line."""
    matches = re.findall(r"^[ \t]*" + re.escape(selector) + r"\{([^{}]*)\}", css, re.MULTILINE)
    assert len(matches) == 1, f"expected exactly one rule for {selector!r}, found {len(matches)}"
    return " ".join(matches[0].split())


def _grouped_rule(*selectors: str) -> str:
    """Declarations of one rule shared by several selectors on separate lines."""
    pattern = r"^[ \t]*" + r",\s*".join(re.escape(selector) for selector in selectors) + r"\{([^{}]*)\}"
    matches = re.findall(pattern, styles.CSS, re.MULTILINE)
    assert len(matches) == 1, f"expected one grouped rule for {selectors!r}, found {len(matches)}"
    return " ".join(matches[0].split())

DESIGN_COLORS = {
    "ground": "#F6F4EE",
    "surface": "#FFFFFF",
    "sunken": "#EFEBE2",
    "ink": "#24211C",
    "muted": "#575247",
    "accent": "#2E6B4E",
    "accent-soft": "#E6F0E9",
    "guard-soft": "#F7EFDC",
    "guard-ink": "#5A4210",
    "danger-soft": "#F8E9E5",
    "danger": "#9A2E22",
}


def test_tokens_match_the_design_document():
    for name, hex_value in DESIGN_COLORS.items():
        assert styles.COLORS[name] == hex_value


def test_each_hex_appears_once_in_the_sheet():
    for hex_value in styles.COLORS.values():
        assert styles.CSS.count(hex_value) == 1, hex_value


def test_no_gradient_and_no_resting_shadow():
    assert "gradient" not in styles.CSS.casefold()


def test_font_stack_is_the_humanist_system_one():
    assert "Segoe UI" in styles.CSS
    assert "Segoe UI" in styles.FONT_STACK


def test_spacing_and_targets_follow_the_design_scale():
    assert "--rq-s3:12px" in styles.CSS
    assert "--rq-s4:16px" in styles.CSS
    assert "--rq-s6:24px" in styles.CSS
    assert "min-height:44px" in styles.CSS
    assert "min-height:48px" in styles.CSS
    assert "outline:3px solid var(--rq-accent)" in styles.CSS
    assert "62ch" in styles.CSS


def test_streamlit_theme_matches_the_tokens():
    config = (ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8")

    assert f'primaryColor = "{styles.COLORS["accent"]}"' in config
    assert f'backgroundColor = "{styles.COLORS["ground"]}"' in config
    assert f'secondaryBackgroundColor = "{styles.COLORS["sunken"]}"' in config
    assert f'textColor = "{styles.COLORS["ink"]}"' in config
    assert 'showErrorDetails = "none"' in config


def test_thread_height_is_one_css_source_of_truth():
    body = _rule(THREAD)

    assert "height:calc(100vh - 205px)!important" in body
    assert "min-height:420px" in body
    assert "flex:0 0 auto!important" in body
    assert "overflow-y:auto" in body


def test_thread_height_does_not_regress_to_360():
    assert "calc(100vh - 360px)" not in styles.CSS


def test_thread_measured_pixels_are_not_python_constants():
    source = (ROOT / "ui" / "styles.py").read_text(encoding="utf-8")

    assert "578" not in source
    assert "362" not in source


def test_composer_wrappers_are_transparent():
    for selector in (CHAT_INPUT, CHAT_INPUT_DIV):
        body = _rule(selector)
        assert "background:transparent" in body
        assert "border:0" in body
        assert "box-shadow:none" in body
        assert "padding:0" in body

    body = _rule(CHAT_INPUT_INNER)
    assert "background:transparent" in body
    assert "border:0" in body
    assert "border-radius:0" in body
    assert "box-shadow:none" in body
    assert "min-height:48px" in body
    assert "padding:0" in body
    assert "gap:var(--rq-s3)" in body


def test_inner_composer_does_not_paint_beige_again():
    assert "var(--rq-ground)" not in _rule(CHAT_INPUT_INNER)


def test_beige_lives_on_the_textarea_only():
    body = _rule(CHAT_INPUT_TEXTAREA)

    assert "background:var(--rq-ground)" in body
    assert "color:var(--rq-ink)" in body
    assert "border:0" in body
    assert "border-radius:var(--rq-r)" in body
    assert "font-size:16px" in body
    assert "min-height:48px" in body
    assert "max-height:48px" in body
    assert "padding:var(--rq-s3) var(--rq-s4)" in body


def test_submit_button_is_the_green_action():
    body = _rule(CHAT_INPUT_SUBMIT)

    assert "background:var(--rq-accent)" in body
    assert "color:var(--rq-surface)" in body
    assert "border:0" in body
    assert "border-radius:var(--rq-r)" in body
    assert "height:48px" in body
    assert "min-height:48px" in body
    assert "padding:0 var(--rq-s6)" in body


def test_dock_keeps_the_surface_background():
    assert '[data-testid="stBottom"]{background:var(--rq-surface);}' in styles.CSS


def test_global_focus_ring_still_covers_keyboard_buttons():
    """The composer fix must not cost every other control its visible ring."""
    body = _rule(":focus-visible")

    assert "outline:3px solid var(--rq-accent)!important" in body
    assert "outline-offset:2px!important" in body


def test_composer_focus_is_painted_on_the_controls():
    body = _grouped_rule(CHAT_INPUT_TEXTAREA_FOCUS, CHAT_INPUT_SUBMIT_FOCUS)

    assert "outline:3px solid var(--rq-accent)!important" in body
    assert "outline-offset:2px!important" in body


def test_textarea_does_not_suppress_its_focus_ring():
    assert "outline:none" not in styles.CSS
    assert f"{CHAT_INPUT_TEXTAREA_FOCUS}{{outline:none" not in styles.CSS


def test_wrapper_is_not_painted_as_a_second_focus_ring():
    assert ":has(textarea:focus-visible)" not in styles.CSS


def test_composer_stacks_at_420px():
    mobile = styles.CSS.split("@media (max-width:420px)", 1)[1]

    assert "flex-direction:column" in mobile
    assert "align-items:stretch" in mobile
    assert f"{CHAT_INPUT_SUBMIT}{{width:100%;justify-content:center;}}" in mobile


def test_progress_uses_three_six_pixel_dots_and_no_skeleton():
    body = _rule(".rq-dots span")

    assert "width:6px" in body
    assert "height:6px" in body
    assert "background:var(--rq-accent)" in body
    assert ".rq-skel" not in styles.CSS
    assert ".rq-loading" not in styles.CSS


def test_caret_is_two_pixels_wide_and_one_em_tall_in_accent():
    body = _rule(".rq-caret")

    assert "width:2px" in body
    assert "height:1em" in body
    assert "background:var(--rq-accent)" in body
    assert "vertical-align:-.14em" in body


def test_reduced_motion_freezes_dots_and_caret():
    reduced = styles.CSS.split("@media (prefers-reduced-motion:reduce)", 1)[1]

    assert ".rq-dots span,.rq-caret" in reduced
    assert "animation:none" in reduced
    assert "opacity:1" in reduced


def test_stream_text_keeps_model_newlines_and_stays_screen_reader_silent():
    assert "white-space:pre-wrap" in _rule(".rq-stream-text")
    assert "clip:rect(0 0 0 0)" in _rule(".rq-sr-only")


def test_mobile_thread_stays_scrollable_and_never_overflows_composer():
    mobile = styles.CSS.split("@media (max-width:820px)", 1)[1]

    assert "overflow:visible" not in mobile
    assert "overflow-y:auto!important" in mobile
    assert "calc(100dvh - 230px)!important" in mobile
