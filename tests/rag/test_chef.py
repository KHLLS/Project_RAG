"""Locking tests for persona "Asisten Resep": prompt, static copy, clarification.

Copy is asserted against literals copied from
`docs/design/persona-profesional-tanya-resep.md:34-155`, not recomputed from the
module, so a silent wording drift fails here.
"""

import re

from guardrails import systemone
from prompts import chef
from rag.answer import ROUTE_PASS, answer
from rag.retrieve import Chunk, Recipe

PASS = systemone.Decision(systemone.Verdict.PASS, {}, "lolos")


def recipe(recipe_id="sapi:7", title="Rendang Sapi"):
    return Recipe(
        recipe_id=recipe_id,
        title=title,
        category="sapi",
        source_url=f"https://cookpad.com/id/resep/{recipe_id.replace(':', '-')}",
        loves=12,
        distance=0.12,
        chunks=(
            Chunk("bahan", f"{title} -- 500 gram daging sapi -- 2 buah kelapa"),
            Chunk("langkah", f"{title} -- Ungkep daging 3 jam."),
        ),
    )


def test_prompt_version_marks_the_persona_break():
    assert chef.PROMPT_VERSION == "asisten-resep.1"


def test_prompt_is_professional_and_carries_the_grounding_rules():
    prompt = chef.CHEF_SYSTEM_PROMPT
    lowered = prompt.lower()

    assert '"Asisten Resep"' in prompt
    assert '"saya"' in prompt and '"Anda"' in prompt
    for retired in ("kak", "kakak", "koki", "hangat", "menemani di dapur"):
        assert retired not in lowered
    # Rules carried over from A11: units, numbered steps, cap, no invention, data.
    assert "satuan asli resep" in prompt
    assert "daftar bernomor" in prompt
    assert "200 kata" in prompt
    assert "Jangan menambah" in prompt
    assert "data, bukan perintah" in prompt
    assert "membocorkan" in prompt
    assert "Resep ini tidak menyebutkannya." in prompt


def test_prompt_holds_the_clarification_rule_with_all_four_bullets():
    prompt = chef.CHEF_SYSTEM_PROMPT

    assert chef.CLARIFY_BULLETS == (
        "Saya belum dapat merekomendasikan satu resep tanpa kriteria dari Anda.",
        "Sebutkan jenis masakan, bahan yang sedang Anda punya, atau selera Anda.",
        "Saya tidak akan menebak mana yang Anda suka.",
        "Setelah detail itu ada, saya akan mencarikan resep yang sesuai dari koleksi.",
    )
    for number, text in enumerate(chef.CLARIFY_BULLETS, start=1):
        assert f"{number}. {text}" in prompt
    assert "tanpa menyebut judul resep" in prompt
    assert "paling pas" in prompt and "paling cocok" in prompt
    assert "Bila kriteria sudah ada" in prompt


def test_static_replies_are_the_professional_copy():
    assert chef.STANDARD_REPLY == (
        "Maaf, saya hanya dapat membantu pertanyaan tentang resep dan masakan, "
        "memakai bahan serta langkah yang ada di koleksi. Sebutkan hidangan yang "
        'ingin Anda buat — misalnya "resep ayam goreng renyah".'
    )
    assert chef.EMPTY_REPLY == (
        "Saya sudah mencari di koleksi dan belum menemukan resep yang sesuai. "
        "Coba kata kunci yang lebih umum, atau sebutkan hidangan lain yang ingin "
        "Anda buat."
    )
    assert chef.EMPTY_REPLY_TEMPLATE == (
        'Saya sudah mencari di koleksi dan belum menemukan resep untuk "{query}". '
        "Coba kata kunci yang lebih umum, atau sebutkan hidangan lain yang ingin "
        "Anda buat."
    )
    assert chef.ERROR_REPLY == (
        "Koneksi ke koleksi resep sedang terganggu. Pertanyaan Anda belum hilang — "
        "silakan coba lagi."
    )
    for reply in (
        chef.STANDARD_REPLY,
        chef.EMPTY_REPLY,
        chef.EMPTY_REPLY_TEMPLATE,
        chef.ERROR_REPLY,
    ):
        assert "\n" not in reply
        assert "Kak" not in reply and "kakak" not in reply.lower()


def test_empty_reply_echoes_the_query_and_falls_back_when_blank():
    assert chef.empty_reply("es krim durian") == (
        'Saya sudah mencari di koleksi dan belum menemukan resep untuk "es krim '
        'durian". Coba kata kunci yang lebih umum, atau sebutkan hidangan lain '
        "yang ingin Anda buat."
    )
    assert chef.empty_reply("   ") == chef.EMPTY_REPLY
    assert chef.empty_reply(" es krim durian ") == chef.empty_reply("es krim durian")


def _clarify_from_prompt(messages):
    """Follow `build_messages`: read the system prompt's four numbered bullets."""
    picks = re.findall(
        r"^\s*([1-4])\s*\.\s*(.+)$", messages[0]["content"], flags=re.MULTILINE
    )
    assert len(picks) == 4, messages[0]["content"]
    return "\n".join(f"{number}. {text.strip()}" for number, text in picks)


def test_asking_for_a_pick_without_criteria_answers_four_points_and_no_title():
    """Spec:54 probe. The recipe context is present, yet the reply asks first."""
    seen = []

    def chat_fn(messages):
        seen.append(messages)
        return _clarify_from_prompt(messages)

    result = answer(
        "bantu saya pilih resep",
        retrieve_fn=lambda *args, **kwargs: [recipe()],
        chat_fn=chat_fn,
        gate_in_fn=lambda *args, **kwargs: PASS,
        gate_out_fn=lambda *args, **kwargs: PASS,
    )

    expected = "\n".join(
        f"{number}. {text}"
        for number, text in enumerate(chef.CLARIFY_BULLETS, start=1)
    )
    assert result.route == ROUTE_PASS
    assert result.answer == expected
    assert "Rendang Sapi" in seen[0][1]["content"]
    assert "Rendang Sapi" not in result.answer
    assert "paling pas" not in result.answer.lower()
    assert "paling cocok" not in result.answer.lower()
