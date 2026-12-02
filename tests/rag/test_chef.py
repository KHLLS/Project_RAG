"""Locking tests for persona "Asisten Resep": prompt, static copy, clarification.

Copy is asserted against literals copied from
`docs/design/persona-profesional-tanya-resep.md:34-155`, not recomputed from the
module, so a silent wording drift fails here.
"""

import pytest

from guardrails import systemone
from prompts import chef
from rag.answer import ROUTE_PASS, answer, needs_clarification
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
    assert chef.PROMPT_VERSION == "asisten-resep.2"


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
    assert "350 kata" in prompt
    assert "Jangan menambah" in prompt
    assert "data, bukan perintah" in prompt
    assert "membocorkan" in prompt
    assert "Resep ini tidak menyebutkannya." in prompt
    assert "basis pengetahuan" in prompt
    assert "hilangkan bahan/langkah yang tidak diminta" in prompt
    assert "Catatan (estimasi umum, bukan dari teks resep):" in prompt
    # Recommendation turns: the four clarifying bullets must not fire once the user
    # has named example dishes or a taste, and similar dishes come from the context.
    assert "Jangan pakai empat butir itu bila pengguna sudah menyebut contoh hidangan" in prompt
    assert "pilih sampai tiga hidangan yang paling sesuai" in prompt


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


def test_empty_reply_caps_the_echo_but_keeps_the_answer_under_200_words():
    # Short tokens: the 120-character cut still leaves more than 30 words, so the
    # word cap is the stage that fires here (the character cap is tested below).
    query = " ".join(f"k{i}" for i in range(120))

    reply = chef.empty_reply(query)

    assert "k29" in reply and "k30" not in reply
    assert reply.count("…") == 1
    assert len(reply.split()) <= chef.MAX_WORDS == 350


def test_empty_reply_caps_a_50k_single_token_echo_by_characters():
    """A pasted token has no spaces, so the word cap alone never fires.

    `MAX_ECHO_CHARS` cuts first; the echo stays ~150 characters and the final
    copy stays under the 200-word answer cap.
    """
    reply = chef.empty_reply("x" * 50_000)

    assert "…" in reply
    assert len(reply.split()) < 200
    echo = reply.split('"')[1]
    assert echo == ("x" * chef.MAX_ECHO_CHARS) + "…"
    assert len(echo) <= 150


def test_clarify_reply_is_the_four_numbered_bullets_from_the_design_copy():
    assert chef.CLARIFY_REPLY == (
        "1. Saya belum dapat merekomendasikan satu resep tanpa kriteria dari Anda.\n"
        "2. Sebutkan jenis masakan, bahan yang sedang Anda punya, atau selera Anda.\n"
        "3. Saya tidak akan menebak mana yang Anda suka.\n"
        "4. Setelah detail itu ada, saya akan mencarikan resep yang sesuai dari koleksi."
    )


@pytest.mark.parametrize(
    "question, expected",
    [
        # TRUE: a pick request phrased in the helper vocabulary, no criterion.
        ("bantu saya pilih resep", True),
        ("Bantu pilih resep", True),
        ("bantu saya pilih resep yang pas", True),
        ("bantu saya pilih yang pas", True),
        ("Bantu pilih yang pas?", True),
        ("  BANTU PILIH RESEP!  ", True),
        ("tolong bantu saya pilih resep", True),
        ("bantu saya pilih resep dong", True),
        ("bantu pilih yang pas", True),
        ("Tolong pilihkan resep untuk saya", True),
        ("bantu aku pilih resep nih", True),
        # FALSE: a real criterion ("ayam", "rendang", "makan malam") is present,
        # or the text carries no pick verb at all.
        ("bantu saya pilih resep ayam", False),
        ("bantu pilih resep rendang", False),
        ("bantu saya pilih resep untuk makan malam", False),
        ("resep rendang", False),
        ("masak apa yang cepat", False),
        ("pilih resep", False),
        ("", False),
    ],
)
def test_needs_clarification_recognises_paraphrases_without_criteria(question, expected):
    assert needs_clarification(question) is expected


@pytest.mark.parametrize(
    "prompt",
    [
        "Bantu saya pilih resep",
        "bantu saya pilih resep yang pas",
        "tolong bantu saya pilih resep",
        "bantu saya pilih resep dong",
        "bantu pilih yang pas",
    ],
)
def test_clarify_turn_skips_both_gates_retrieval_and_chat(prompt):
    """Design: the pick request is static copy, so no gate, retrieval or LLM turn."""
    calls = {"gate_in": 0, "retrieve": 0, "chat": 0, "gate_out": 0}

    def gate_in_fn(*args, **kwargs):
        calls["gate_in"] += 1
        return PASS

    def retrieve_fn(*args, **kwargs):
        calls["retrieve"] += 1
        return [recipe()]

    def chat_fn(messages):
        calls["chat"] += 1
        return "Halo."

    def gate_out_fn(*args, **kwargs):
        calls["gate_out"] += 1
        return PASS

    result = answer(
        prompt,
        retrieve_fn=retrieve_fn,
        chat_fn=chat_fn,
        gate_in_fn=gate_in_fn,
        gate_out_fn=gate_out_fn,
    )

    assert calls == {"gate_in": 0, "retrieve": 0, "chat": 0, "gate_out": 0}
    assert result.answer == chef.CLARIFY_REPLY
    assert result.sources == ()
    assert result.recipe_id is None
    assert result.discovery is True
    assert result.route == ROUTE_PASS


def test_pick_request_with_a_criterion_is_not_the_clarify_branch():
    calls = []
    gates = []

    def retrieve_fn(*args, **kwargs):
        calls.append((args, kwargs))
        return [recipe()]

    def gate_in_fn(text, *args, **kwargs):
        gates.append(text)
        return PASS

    result = answer(
        "bantu saya pilih resep ayam",
        retrieve_fn=retrieve_fn,
        chat_fn=lambda messages: "Ayam goreng dari konteks.",
        gate_in_fn=gate_in_fn,
        gate_out_fn=lambda *args, **kwargs: PASS,
    )

    assert gates == ["bantu saya pilih resep ayam"]
    assert len(calls) == 1
    assert result.answer == "Ayam goreng dari konteks."
    assert result.sources[0].recipe_id == "sapi:7"


def test_cap_words_preserves_newlines_and_headings():
    lines = [
        "Siap. Ini rendang daging sapi.",
        "",
        "Bahan:",
        "- " + " ".join(f"b{i}" for i in range(110)),
        "",
        "Cara:",
        "1. " + " ".join(f"c{i}" for i in range(120)),
    ]
    capped = chef.cap_words("\n".join(lines), limit=200)

    assert len(capped.split()) <= 200
    assert capped.endswith("…")
    assert "\nBahan:\n" in capped
    assert "\nCara:\n" in capped
