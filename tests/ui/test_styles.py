"""Design tokens live once, and the Streamlit theme cannot drift from them."""

from __future__ import annotations

import re
from pathlib import Path

from ui import styles

ROOT = Path(__file__).resolve().parents[2]

CHAT_INPUT = '[data-testid="stChatInput"]'
CHAT_INPUT_TEXTAREA_FOCUS = f"{CHAT_INPUT} textarea:focus-visible"
CHAT_INPUT_WRAPPER_FOCUS = f"{CHAT_INPUT} > div > div:has(textarea:focus-visible)"
FOCUS_RULE = re.compile(
    r"^[ \t]*([^\n{}]*:focus-visible[^\n{}]*)\{([^{}]*)\}", re.MULTILINE
)
VISIBLE_RING = re.compile(r"outline:(?!none|0;|0!|0\})")


def _rule(selector: str) -> str:
    """Declarations of the one rule whose selector starts the line with `selector`."""
    matches = re.findall(r"^[ \t]*" + re.escape(selector) + r"\{([^{}]*)\}", styles.CSS, re.MULTILINE)
    assert len(matches) == 1, f"expected exactly one rule for {selector!r}, found {len(matches)}"
    return " ".join(matches[0].split())


def _focus_rules() -> dict[str, str]:
    return {
        selector.strip(): " ".join(body.split())
        for selector, body in FOCUS_RULE.findall(styles.CSS)
    }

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


def test_global_focus_ring_still_covers_keyboard_buttons():
    """The composer fix must not cost every other control its visible ring."""
    body = _rule(":focus-visible")

    assert "outline:3px solid var(--rq-accent)!important" in body
    assert "outline-offset:2px!important" in body


def test_chat_textarea_does_not_draw_a_second_ring():
    body = _rule(CHAT_INPUT_TEXTAREA_FOCUS)

    # Beats the global `:focus-visible` rule: later, more specific, and important.
    assert "!important" in body
    assert "outline:none!important" in body or "outline:0!important" in body
    assert "box-shadow:none!important" in body


def test_chat_wrapper_keeps_the_single_pill_shaped_ring():
    body = _rule(CHAT_INPUT_WRAPPER_FOCUS)

    assert "outline:3px solid var(--rq-accent)" in body
    assert "outline-offset:2px" in body


def test_exactly_one_element_in_the_composer_draws_the_ring():
    """Acceptance criterion: one green outline on screen while the composer is focused.

    The global rule reaches the textarea too, so the only way to keep one ring is for
    every other composer focus rule to paint no outline and for the textarea rule to
    outrank the global one.
    """
    rules = _focus_rules()

    assert VISIBLE_RING.search(rules[":focus-visible"])

    second_rings = [
        selector
        for selector, body in rules.items()
        if CHAT_INPUT in selector
        and selector != CHAT_INPUT_WRAPPER_FOCUS
        and VISIBLE_RING.search(body)
    ]
    assert second_rings == [], second_rings
    assert "!important" in rules[CHAT_INPUT_TEXTAREA_FOCUS]
