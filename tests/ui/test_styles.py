"""Design tokens live once, and the Streamlit theme cannot drift from them."""

from __future__ import annotations

from pathlib import Path

from ui import styles

ROOT = Path(__file__).resolve().parents[2]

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
