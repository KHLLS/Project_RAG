"""Answer-to-HTML: numbers are the model's, text is escaped, states have one shape."""

from __future__ import annotations

import html as html_lib

from prompts import chef
from ui import components
from ui import state as chat

from support import pass_answer


def test_parse_separates_lead_ingredients_and_numbered_steps():
    parsed = components.parse_answer(pass_answer().answer)

    assert parsed.lead[0].startswith("Siap, Kak.")
    titles = [section.title for section in parsed.sections]
    assert titles == ["Bahan", "Cara"]
    assert parsed.sections[0].ordered is False
    assert len(parsed.sections[0].items) == 2
    assert parsed.sections[1].ordered is True
    assert [item.number for item in parsed.sections[1].items] == [1, 2, 3]


def test_numbers_written_by_the_model_are_kept_not_recounted():
    html = components.render_answer("Cara:\n2. Panaskan minyak.\n7. Goreng ayam.")

    assert '<li value="2">' in html
    assert '<li value="7">' in html
    assert '<li value="1">' not in html


def test_tip_line_becomes_the_accent_panel():
    html = components.render_answer("Bahan:\n- garam\n\n**Tips koki:** kecilkan api dulu.")

    assert 'class="rq-tip"' in html
    assert "<strong>Tips koki:</strong>" in html


def test_model_text_is_escaped_before_any_markup():
    html = components.render_answer('<script>alert("x")</script> & **tebal**')

    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "&amp;" in html
    assert "<strong>tebal</strong>" in html


def test_recipe_message_shows_title_bahan_cara_and_a_source_sentence():
    message = chat.Message(
        chat.ROLE_CHEF,
        kind=chat.KIND_RECIPE,
        text=pass_answer().answer,
        title="Rendang Daging Sapi",
    )

    html = components.message_html(message)

    assert html.index("rq-recipe-title") < html.index("Bahan") < html.index("Cara")
    assert "Berdasarkan resep: Rendang Daging Sapi" in html
    assert "skor" not in html.casefold()
    assert "confidence" not in html.casefold()
    assert 'class="rq-steps"' in html  # numbered steps, not a bullet list


def test_followup_message_has_no_second_recipe_title():
    message = chat.Message(
        chat.ROLE_CHEF,
        kind=chat.KIND_FOLLOWUP,
        text="Untuk rendang tadi, diungkep 1,5 jam.",
        title="Rendang Daging Sapi",
    )

    html = components.message_html(message)

    assert "rq-recipe-title" not in html
    assert "Masih merujuk: Rendang Daging Sapi" in html


def test_a_repeated_title_lead_is_dropped():
    message = chat.Message(
        chat.ROLE_CHEF,
        kind=chat.KIND_RECIPE,
        text="Rendang Daging Sapi\n\nBahan:\n- daging",
        title="Rendang Daging Sapi",
    )

    html = components.message_html(message)

    assert html.count("Rendang Daging Sapi") == 2  # the heading and the source line


def test_guardrail_panel_prints_the_standard_copy_verbatim():
    message = chat.Message(chat.ROLE_CHEF, kind=chat.KIND_GUARDRAIL, text=chef.STANDARD_REPLY)

    html = components.message_html(message)

    assert chef.STANDARD_REPLY in html_lib.unescape(html)
    assert 'class="rq-notice rq-guard"' in html


def test_skeleton_is_busy_and_announced():
    html = components.skeleton_html()

    assert 'aria-busy="true"' in html
    assert 'role="status"' in html
    assert "Koki sedang menyiapkan jawaban" in html
    assert html.count("rq-skel") == 3


def test_welcome_asks_a_question_and_names_the_persona():
    html = components.welcome_html()

    assert "Halo, Kak." in html
    assert "asisten resep rumahan" in html


def test_long_recipe_title_wraps_instead_of_widening_the_page():
    title = "Rendang Daging Sapi Kering" + " Spesial" * 8
    message = chat.Message(chat.ROLE_CHEF, kind=chat.KIND_RECIPE, text="Bahan:\n- a", title=title)

    html = components.message_html(message)

    assert title in html
    assert "rq-recipe-title" in html


def test_context_bar_escapes_a_quoted_title():
    html = components.context_bar_html('Rendang "Spesial" <sapi>')

    assert "&quot;Spesial&quot;" in html
    assert "&lt;sapi&gt;" in html
    assert "Sedang dibahas" in html
