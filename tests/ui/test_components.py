"""Answer-to-HTML: numbers are the model's, text is escaped, states have one shape."""

from __future__ import annotations

import html as html_lib
import re

import pytest

from prompts import chef
from ui import components
from ui import state as chat

from support import pass_answer

# The retired persona: no affectionate address and no old "Koki" label anywhere.
RETIRED_PERSONA = re.compile(r"(?i)kak|koki")
ASSISTANT_AVATAR = '<div class="rq-avatar rq-chef-av" aria-hidden="true">AR</div>'
USER_AVATAR = '<div class="rq-avatar rq-user-av" aria-hidden="true">A</div>'
PRO_TEXT = "Siap. Ini rendang daging sapi dari koleksi."

CHEF_MESSAGES = {
    "text": chat.Message(chat.ROLE_CHEF, kind=chat.KIND_TEXT, text=PRO_TEXT),
    "recipe": chat.Message(
        chat.ROLE_CHEF, kind=chat.KIND_RECIPE, text=PRO_TEXT, title="Rendang Daging Sapi"
    ),
    "followup": chat.Message(
        chat.ROLE_CHEF, kind=chat.KIND_FOLLOWUP, text=PRO_TEXT, title="Rendang Daging Sapi"
    ),
    "discovery": chat.Message(chat.ROLE_CHEF, kind=chat.KIND_DISCOVERY, text=PRO_TEXT),
    "guardrail": chat.Message(chat.ROLE_CHEF, kind=chat.KIND_GUARDRAIL, text=chef.STANDARD_REPLY),
    "empty": chat.Message(chat.ROLE_CHEF, kind=chat.KIND_EMPTY, text=chef.EMPTY_REPLY),
    "error": chat.Message(chat.ROLE_CHEF, kind=chat.KIND_ERROR, text=chef.ERROR_REPLY),
}


def test_parse_separates_lead_ingredients_and_numbered_steps():
    parsed = components.parse_answer(pass_answer().answer)

    assert parsed.lead[0].startswith("Siap.")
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


def test_recipe_message_shows_bahan_cara_and_source_without_forced_db_heading():
    message = chat.Message(
        chat.ROLE_CHEF,
        kind=chat.KIND_RECIPE,
        text=pass_answer().answer,
        title="Rendang Daging Sapi",
    )

    html = components.message_html(message)

    assert "rq-recipe-title" not in html
    assert html.index("Bahan") < html.index("Cara")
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


def test_a_repeated_title_lead_helper_still_drops_matching_lead():
    html = components.render_answer(
        "Rendang Daging Sapi\n\nBahan:\n- daging",
        drop_lead="Rendang Daging Sapi",
    )

    assert "Rendang Daging Sapi" not in html
    assert "Bahan" in html


def test_guardrail_panel_prints_the_standard_copy_verbatim():
    message = chat.Message(chat.ROLE_CHEF, kind=chat.KIND_GUARDRAIL, text=chef.STANDARD_REPLY)

    html = components.message_html(message)

    assert chef.STANDARD_REPLY in html_lib.unescape(html)
    assert 'class="rq-notice rq-guard"' in html


def test_progress_bubble_is_busy_announced_and_has_three_dots():
    html = components.progress_html()

    assert 'aria-busy="true"' in html
    assert 'role="status"' in html
    assert components.PROGRESS_LABEL in html
    assert html.count("<span></span>") == 3
    assert "rq-skel" not in html
    assert "rq-dots" in html


def test_stream_segments_keep_the_text_exactly():
    text = pass_answer().answer

    segments = components.stream_segments(text)

    assert "".join(segments) == text
    assert all(segment.strip() for segment in segments)
    heads = [segment.split()[0] for segment in segments]
    assert heads[0] == "Siap."


def test_stream_segments_respect_the_word_bounds_and_punctuation():
    segments = components.stream_segments("satu dua tiga empat lima enam tujuh delapan sembilan.")

    assert len(segments[0].split()) >= components.STREAM_MIN_WORDS
    assert all(
        len(segment.split()) <= components.STREAM_MAX_WORDS
        for segment in segments[:-1]
    )
    assert segments[-1].rstrip().endswith(".")


def test_two_hundred_words_stay_under_two_seconds():
    text = " ".join(["kata"] * 200)
    segments = components.stream_segments(text)

    assert "".join(segments) == text
    assert len(segments) <= components.STREAM_MAX_SEGMENTS
    delay = components.stream_delay_ms(len(segments))
    assert components.STREAM_MIN_MS <= delay <= components.STREAM_MAX_MS
    assert delay * (len(segments) - 1) < 600


def test_stream_frame_has_one_caret_then_a_source_as_the_last_child():
    message = chat.Message(
        chat.ROLE_CHEF,
        kind=chat.KIND_RECIPE,
        text=pass_answer().answer,
        title="Rendang Daging Sapi",
    )
    segments = components.stream_segments(message.text)

    writing = components.stream_frame_html(message, segments, 1, turn_id=3)
    done = components.stream_frame_html(message, segments, len(segments), turn_id=3)

    assert 'aria-busy="true"' in writing
    assert "rq-recipe-title" not in writing
    assert "rq-caret" in writing
    # Caret sits inline inside the last paragraph/list item, not after `.rq-stream-text`.
    assert '<span class="rq-caret" aria-hidden="true"></span></' in writing
    assert "Berdasarkan resep" not in writing
    assert 'aria-busy="false"' in done
    assert "rq-recipe-title" not in done
    assert "rq-caret" not in done
    assert "Berdasarkan resep: Rendang Daging Sapi" in done
    assert done.index('class="rq-lead"') < done.index("rq-source")
    assert done.count('role="status"') == 1


def test_autoscroll_script_has_valid_js_braces():
    script = components._AUTOSCROLL % (1, 1)
    assert "}})();" not in script
    assert "})();" in script
    assert script.count("{") == script.count("}")
    assert script.count("(") == script.count(")")


ONE_LINE_ANSWER = (
    "Berikut resep Rendang Daging Sapi dari koleksi saya. "
    "**Bahan:** - 500 gr daging sapi - 1/2 buah kelapa "
    "- jeruk limau/nipis "
    "**Bumbu yang dihaluskan:** - 7 siung bawang merah - 3 siung bawang putih "
    "**Langkah:** 1. Cuci bersih daging. 2. Rebus sampai empuk. "
    "3. Masak sampai kuah mengering."
)


def test_a_one_line_answer_still_gets_headings_bullets_and_steps():
    html = components.render_answer(ONE_LINE_ANSWER)

    assert '<h4 class="rq-part-title">Bahan</h4>' in html
    assert '<h4 class="rq-part-title">Bumbu</h4>' in html
    assert '<h4 class="rq-part-title">Cara</h4>' in html
    assert '<ul class="rq-ingredients">' in html
    assert '<ol class="rq-steps">' in html
    assert "1/2 buah kelapa" in html
    assert "jeruk limau/nipis" in html
    assert "**Bahan:**" not in html
    assert "**" not in html


def test_the_final_stream_frame_is_formatted_not_raw_markdown():
    message = chat.Message(
        chat.ROLE_CHEF,
        kind=chat.KIND_RECIPE,
        text=ONE_LINE_ANSWER,
        title="Rendang Daging Sapi",
    )
    segments = components.stream_segments(message.text)

    html = components.stream_frame_html(message, segments, len(segments), turn_id=2)

    assert "<ul" in html
    assert "<ol" in html
    assert "**Bahan:**" not in html
    assert "rq-caret" not in html


def test_stream_frame_escapes_model_markup_and_carries_no_raw_answer_in_script():
    message = chat.Message(
        chat.ROLE_CHEF,
        kind=chat.KIND_RECIPE,
        text='<script>alert("x")</script> **tebal**',
        title=None,
    )
    segments = components.stream_segments(message.text)

    html = components.stream_frame_html(message, segments, len(segments), turn_id=1)

    assert "<script>alert" not in html
    assert "&lt;script&gt;" in html
    assert "window.__rqScroll" in html
    assert message.text not in html.split("<script>", 1)[1]


def test_welcome_asks_a_question_and_names_the_persona():
    html = components.welcome_html()

    assert "Selamat datang. Resep apa yang Anda cari?" in html
    assert "Saya asisten resep." in html


def test_static_surfaces_carry_the_professional_copy_only():
    assert "Asisten Resep · menjawab dari koleksi resep yang tersedia" in components.header_html()
    assert '<p class="rq-brand-sub">Asisten Resep</p>' in components.brand_html()
    assert (
        "Jawaban diambil dari koleksi resep. Saya tidak menambah bahan atau langkah."
        in components.side_note_html()
    )
    assert '<div class="rq-mark" aria-hidden="true">AR</div>' in components.welcome_html()
    assert (
        "Saya asisten resep. Sebutkan hidangan, bahan, atau selera Anda — saya akan "
        "mencari bahan dan langkah dari koleksi yang tersedia."
        in components.welcome_html()
    )


def test_error_panel_uses_the_new_title_and_the_standard_copy():
    html = components.error_panel_html(chef.ERROR_REPLY)

    assert "Jawaban belum tersedia" in html
    assert "Coba lagi" not in html  # the button is a Streamlit widget in the app
    assert chef.ERROR_REPLY in html_lib.unescape(html)


@pytest.mark.parametrize(
    "surface",
    [
        components.header_html,
        components.welcome_html,
        components.brand_html,
        components.side_note_html,
        components.progress_html,
        lambda: components.error_panel_html(chef.ERROR_REPLY),
        lambda: components.guardrail_html(chef.STANDARD_REPLY),
    ],
    ids=["header", "welcome", "brand", "side_note", "progress", "error_panel", "guardrail"],
)
def test_no_retired_persona_word_survives_on_any_static_surface(surface):
    assert RETIRED_PERSONA.search(surface()) is None


@pytest.mark.parametrize("kind", sorted(CHEF_MESSAGES))
def test_no_retired_persona_word_survives_in_any_message_kind(kind):
    assert RETIRED_PERSONA.search(components.message_html(CHEF_MESSAGES[kind])) is None


@pytest.mark.parametrize("kind", sorted(CHEF_MESSAGES))
def test_every_assistant_message_wears_the_ar_avatar(kind):
    assert ASSISTANT_AVATAR in components.message_html(CHEF_MESSAGES[kind])


def test_the_user_bubble_wears_the_letter_a():
    html = components.message_html(chat.Message(chat.ROLE_USER, text="Resep rendang daging sapi"))

    assert USER_AVATAR in html


def test_long_recipe_title_wraps_instead_of_widening_the_page():
    title = "Rendang Daging Sapi Kering" + " Spesial" * 8
    message = chat.Message(chat.ROLE_CHEF, kind=chat.KIND_RECIPE, text="Bahan:\n- a", title=title)

    html = components.message_html(message)

    assert title in html
    assert "rq-source" in html


def test_context_bar_escapes_a_quoted_title():
    html = components.context_bar_html('Rendang "Spesial" <sapi>')

    assert "&quot;Spesial&quot;" in html
    assert "&lt;sapi&gt;" in html
    assert "Sedang dibahas" in html
