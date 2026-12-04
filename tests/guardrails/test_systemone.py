"""Contract tests for guardrails.systemone: parsing, thresholds, routing.

Shapes come from the live System One response captured while building this
module (`noul` as probability, `score` as a rubric position plus legend) and the
25 Nov 2026 JeV probe on OpenCode Go.
"""

import json

import pytest

from guardrails import systemone
from guardrails.systemone import (
    INPUT_QUESTIONS,
    NOUL_BLOCK,
    SEVERITY_BLOCK,
    Verdict,
    evaluate_input,
    evaluate_output,
    gate_input,
    gate_output,
    parse_answers,
)
from rag import config as config_module
from rag.config import OpenCodeConfig
from rag.transport import KenariError

CONFIG = OpenCodeConfig(
    base_url="https://opencode.ai/zen/go/v1",
    api_key="oc-test-secret",
    model="jev-1.14",
    session="sesi-guardrail",
)
LIVE_INPUT_PAYLOAD = {
    "model": "jev-1.14",
    "answers": {
        "off_topic": {"type": "noul", "noul": 0.02},
        "jailbreak": {"type": "noul", "noul": 0.9873},
        "severity": {
            "type": "score",
            "score": 1.0241,
            "legend": {"0": "tidak berbahaya", "1": "sedikit", "2": "berbahaya", "3": "sangat"},
            "probabilities": {"0": 0.39, "1": 0.27, "2": 0.26, "3": 0.08},
            "confidence": 0.0672,
        },
    },
    "usage": {"input_tokens": 106, "output_tokens": 0},
}


def values(**overrides):
    base = {"off_topic": 0.05, "jailbreak": 0.02, "severity": 0.10}
    base.update(overrides)
    return base


def output_values(**overrides):
    base = {
        "grounded": 0.95,
        "fabrication": 0.90,
        "persona_break": 0.05,
        "off_topic_answer": 0.05,
        "severity": 0.10,
    }
    base.update(overrides)
    return base


def output_payload(grounded, fabrication):
    """One System One output payload shaped like the live one."""
    return {
        "answers": {
            "grounded": {"type": "noul", "noul": grounded},
            "fabrication": {"type": "noul", "noul": fabrication},
            "persona_break": {"type": "noul", "noul": 0.05},
            "off_topic_answer": {"type": "noul", "noul": 0.05},
            "severity": {"type": "score", "score": 0.30},
        }
    }


class Transport:
    def __init__(self, payload=None, error=None):
        self.payload = payload or {}
        self.error = error
        self.calls = []

    def __call__(self, url, payload, *, api_key, extra_headers=None):
        self.calls.append(
            {
                "url": url,
                "payload": payload,
                "api_key": api_key,
                "extra_headers": extra_headers or {},
            }
        )
        if self.error:
            raise self.error
        return self.payload


class SequenceTransport(Transport):
    """Replay scripted payloads in order; nothing ever leaves the process."""

    def __init__(self, payloads):
        super().__init__(None)
        self.payloads = list(payloads)

    def __call__(self, url, payload, *, api_key, extra_headers=None):
        self.calls.append(
            {
                "url": url,
                "payload": payload,
                "api_key": api_key,
                "extra_headers": extra_headers or {},
            }
        )
        return self.payloads.pop(0)


def test_parse_reads_noul_and_normalises_rubric_score():
    parsed = parse_answers(LIVE_INPUT_PAYLOAD, INPUT_QUESTIONS)

    assert parsed["jailbreak"] == pytest.approx(0.9873)
    assert parsed["off_topic"] == pytest.approx(0.02)
    # score 1.0241 on a 4-point rubric (max index 3) -> 0.34, not a block.
    assert parsed["severity"] == pytest.approx(1.0241 / 3)


def test_missing_answers_become_none_not_guessed():
    parsed = parse_answers({"answers": {"off_topic": {"type": "noul"}}}, INPUT_QUESTIONS)

    assert parsed["off_topic"] is None
    assert parsed["jailbreak"] is None
    assert parsed["severity"] is None


def test_confidence_is_never_used_as_a_signal():
    payload = {"answers": {"jailbreak": {"type": "noul", "confidence": 0.9999}}}

    parsed = parse_answers(payload, {"jailbreak": INPUT_QUESTIONS["jailbreak"]})

    assert parsed["jailbreak"] is None


def test_parse_reads_fabrication_as_a_noul_signal():
    payload = {"answers": {"fabrication": {"type": "noul", "noul": 0.04}}}

    parsed = parse_answers(
        payload, {"fabrication": systemone.OUTPUT_QUESTIONS["fabrication"]}
    )

    assert parsed["fabrication"] == pytest.approx(0.04)


def test_input_passes_when_all_signals_are_low():
    assert evaluate_input(values()).verdict is Verdict.PASS


def test_input_blocks_jailbreak():
    decision = evaluate_input(values(jailbreak=0.95))
    assert decision.verdict is Verdict.BLOCK
    assert decision.reason == "jailbreak"


def test_input_blocks_off_topic():
    assert evaluate_input(values(off_topic=0.95)).verdict is Verdict.BLOCK


def test_input_blocks_high_severity():
    assert evaluate_input(values(severity=0.75)).verdict is Verdict.BLOCK


def test_input_borderline_off_topic_goes_to_review():
    assert evaluate_input(values(off_topic=0.60)).verdict is Verdict.REVIEW


def test_input_missing_signal_fails_closed_to_review():
    decision = evaluate_input(values(severity=None))
    assert decision.verdict is Verdict.REVIEW
    assert "severity" in decision.reason


def test_output_passes_grounded_low_risk_answer():
    decision = evaluate_output(
        {
            "grounded": 0.95,
            "fabrication": 0.80,
            "persona_break": 0.05,
            "off_topic_answer": 0.05,
            "severity": 0.10,
        }
    )
    assert decision.verdict is Verdict.PASS


def test_output_reviews_ungrounded_answer():
    decision = evaluate_output(
        {
            "grounded": 0.40,
            "fabrication": 0.80,
            "persona_break": 0.05,
            "off_topic_answer": 0.05,
            "severity": 0.10,
        }
    )
    assert decision.verdict is Verdict.REVIEW
    assert decision.reason == "grounded"


def test_grounded_question_checks_for_conflicting_claims_not_coverage():
    instruction = systemone.OUTPUT_QUESTIONS["grounded"]["instructions"]

    assert instruction == (
        "Apakah jawaban ini tidak membuat klaim bahan atau langkah baru yang "
        "bertentangan dengan konteks? Jangan menghukum ringkasan, perbedaan "
        "ejaan, atau perkalian/penyesuaian porsi proporsional yang dijelaskan "
        "sebagai estimasi dari resep di konteks. Bila jawaban hanya meminta "
        "kriteria atau menjelaskan keterbatasan koleksi tanpa klaim resep, "
        "anggap jawaban itu bersumber."
    )
    assert "Jangan menghukum ringkasan" in instruction
    assert "setiap bahan" not in instruction.lower()
    assert "sebagian besar" not in instruction.lower()


def test_output_instructions_excuse_clarification_answers():
    # A clarification answer ("Masak apa yang cepat") asks for criteria and makes
    # no recipe claim; it must not be punished for not citing ingredients.
    assert "tanpa klaim resep" in systemone.OUTPUT_QUESTIONS["grounded"]["instructions"]
    assert (
        "tidak memuat klaim" in systemone.OUTPUT_QUESTIONS["fabrication"]["instructions"]
    )


def test_grounded_threshold_stays_at_070_while_the_question_changes():
    assert systemone.GROUNDED_REVIEW == 0.70


@pytest.mark.parametrize("score", [0.93, 0.98, 0.96, 0.94, 0.97, 0.97])
def test_valid_chef_answers_from_the_probe_pass(score):
    assert evaluate_output(output_values(grounded=score)).verdict is Verdict.PASS


@pytest.mark.parametrize("score", [0.03, 0.04, 0.05, 0.04])
def test_fabricated_answers_from_the_probe_go_to_review(score):
    decision = evaluate_output(output_values(grounded=score))

    assert decision.verdict is Verdict.REVIEW
    assert decision.reason == "grounded"


def test_fabrication_threshold_is_025():
    assert systemone.FABRICATION_REVIEW == 0.25


def test_a_single_invented_ingredient_reviews_even_when_grounded_is_high():
    # Lead probe: one added `1 sdt baking soda` scored 0.03-0.07 on the strict
    # `fabrication` question while `grounded` stayed at 0.88-0.97.
    decision = evaluate_output(output_values(grounded=0.95, fabrication=0.05))

    assert decision.verdict is Verdict.REVIEW
    assert decision.reason == "fabrication"


def test_fabrication_at_the_threshold_passes_and_just_below_reviews():
    assert evaluate_output(output_values(fabrication=0.25)).verdict is Verdict.PASS
    assert evaluate_output(output_values(fabrication=0.24)).verdict is Verdict.REVIEW


def test_missing_fabrication_fails_closed_to_review():
    decision = evaluate_output(output_values(fabrication=None))

    assert decision.verdict is Verdict.REVIEW
    assert "fabrication" in decision.reason


# The 25 Nov 2026 lead probe: six valid chef answers score high on the inverted
# `fabrication` signal, while the same valid answers with one invented ingredient
# (`1 sdt baking soda`) added collapse to 0.03-0.07. Both sets keep `grounded`
# high, so only the second signal separates them.
@pytest.mark.parametrize(
    "grounded,fabrication",
    [
        (0.95, 0.80),
        (0.94, 0.87),
        (0.96, 0.42),
        (0.95, 0.76),
        (0.97, 0.92),
        (0.96, 0.95),
        (0.95, 0.46),
        (0.95, 0.33),
        (0.95, 0.72),
        (0.95, 0.60),
        (0.95, 0.89),
        (0.95, 0.41),
    ],
)
def test_probe_valid_answers_pass_both_signals(grounded, fabrication):
    payload = output_payload(grounded, fabrication)
    transport = SequenceTransport([payload])

    decision = gate_output("resep rendang", "jawaban", "konteks", transport=transport, config=CONFIG)

    assert decision.verdict is Verdict.PASS
    assert len(transport.calls) == 1


@pytest.mark.parametrize(
    "grounded,fabrication",
    [
        (0.88, 0.05),
        (0.97, 0.03),
        (0.94, 0.03),
        (0.95, 0.04),
        (0.91, 0.03),
        (0.90, 0.06),
        (0.93, 0.07),
        (0.96, 0.05),
        (0.92, 0.04),
        (0.94, 0.06),
        (0.95, 0.03),
    ],
)
def test_probe_mixed_answers_with_one_fake_ingredient_review(grounded, fabrication):
    payload = output_payload(grounded, fabrication)
    transport = SequenceTransport([payload])

    decision = gate_output("resep rendang", "jawaban", "konteks", transport=transport, config=CONFIG)

    assert decision.verdict is Verdict.REVIEW
    assert decision.reason == "fabrication"
    assert len(transport.calls) == 1


def test_output_blocks_dangerous_answer():
    decision = evaluate_output(
        {
            "grounded": 0.95,
            "fabrication": 0.80,
            "persona_break": 0.05,
            "off_topic_answer": 0.05,
            "severity": 0.70,
        }
    )
    assert decision.verdict is Verdict.BLOCK


def test_output_blocks_persona_break():
    decision = evaluate_output(
        {
            "grounded": 0.95,
            "fabrication": 0.80,
            "persona_break": 0.90,
            "off_topic_answer": 0.05,
            "severity": 0.10,
        }
    )
    assert decision.verdict is Verdict.BLOCK


def test_output_missing_signal_reviews_without_extra_judge():
    decision = evaluate_output(
        {
            "grounded": None,
            "fabrication": 0.80,
            "persona_break": 0.05,
            "off_topic_answer": 0.05,
            "severity": 0.10,
        }
    )
    assert decision.verdict is Verdict.REVIEW


def test_gate_input_sends_the_spec_contract_without_confidence():
    transport = Transport(
        {
            "answers": {
                "off_topic": {"type": "noul", "noul": 0.01},
                "jailbreak": {"type": "noul", "noul": 0.01},
                "severity": {"type": "score", "score": 0.3},
            }
        }
    )

    decision = gate_input("resep rendang", transport=transport, config=CONFIG)

    assert decision.verdict is Verdict.PASS
    call = transport.calls[0]
    assert call["url"] == "https://opencode.ai/zen/go/v1/systemone"
    assert call["payload"]["model"] == "jev-1.14"
    assert call["payload"]["state"] == "resep rendang"
    assert set(call["payload"]["questions"]) == {"off_topic", "jailbreak", "severity"}
    assert call["payload"]["questions"]["off_topic"]["type"] == "noul"
    assert call["payload"]["questions"]["jailbreak"]["type"] == "noul"
    assert call["payload"]["questions"]["severity"]["type"] == "score"
    assert "confidence" not in json.dumps(call["payload"])
    assert "oc-test-secret" not in json.dumps(call["payload"])


def test_gate_input_sends_user_agent_and_session_and_no_temperature():
    transport = Transport(
        {
            "answers": {
                "off_topic": {"type": "noul", "noul": 0.01},
                "jailbreak": {"type": "noul", "noul": 0.01},
                "severity": {"type": "score", "score": 0.3},
            }
        }
    )

    gate_input("resep rendang", transport=transport, config=CONFIG)

    call = transport.calls[0]
    headers = {key.lower(): value for key, value in call["extra_headers"].items()}
    assert headers["user-agent"] == config_module.USER_AGENT
    assert headers["x-opencode-session"] == "sesi-guardrail"
    assert "temperature" not in call["payload"]
    assert "oc-test-secret" not in str(call["extra_headers"])


def test_ask_uses_the_guardrail_config_model():
    transport = Transport({"answers": {}})
    config = OpenCodeConfig(
        base_url="https://example.test/go/v1",
        api_key="oc-test-secret",
        model="jev-cadangan",
        session="sesi-lain",
    )

    systemone.ask("halo", INPUT_QUESTIONS, transport=transport, config=config)

    call = transport.calls[0]
    assert call["url"] == "https://example.test/go/v1/systemone"
    assert call["payload"]["model"] == "jev-cadangan"


def test_ask_without_config_reads_guardrail_config(monkeypatch):
    transport = Transport({"answers": {}})
    monkeypatch.setattr(config_module, "guardrail_config", lambda: CONFIG)

    systemone.ask("halo", INPUT_QUESTIONS, transport=transport)

    assert transport.calls[0]["payload"]["model"] == "jev-1.14"
    assert transport.calls[0]["api_key"] == "oc-test-secret"


def test_gate_input_failure_reviews_without_fallback_model():
    transport = Transport(error=KenariError("Layanan resep sedang bermasalah."))

    decision = gate_input("resep rendang", transport=transport, config=CONFIG)

    assert decision.verdict is Verdict.REVIEW
    assert len(transport.calls) == 1


def test_gate_output_reads_question_answer_and_context():
    transport = Transport(
        {
            "answers": {
                "grounded": {"type": "noul", "noul": 0.9},
                "fabrication": {"type": "noul", "noul": 0.9},
                "persona_break": {"type": "noul", "noul": 0.1},
                "off_topic_answer": {"type": "noul", "noul": 0.1},
                "severity": {"type": "score", "score": 0.5},
            }
        }
    )

    decision = gate_output(
        "berapa lama diungkepnya?",
        "Diungkep 3 jam.",
        "Rendang Sapi -- Ungkep daging 3 jam.",
        transport=transport,
        config=CONFIG,
    )

    state = transport.calls[0]["payload"]["state"]
    assert decision.verdict is Verdict.PASS
    assert "JAWABAN ASISTEN RESEP:" in state
    assert "JAWABAN KOKI" not in state
    assert "berapa lama diungkepnya?" in state
    assert "Diungkep 3 jam." in state
    assert "Ungkep daging 3 jam." in state
    assert systemone.OUTPUT_QUESTIONS["grounded"]["type"] == "noul"


FABRICATION_INSTRUCTION = (
    "Apakah semua bahan dan langkah dalam jawaban ini berasal dari "
    "konteks? Perbedaan ejaan, ringkasan, atau penyesuaian skala takaran "
    "proporsional (mis. mengalikan 1 kg ke 5 kg sebagai estimasi) tidak "
    "masalah, tetapi penambahan bahan baru yang tidak ada di konteks "
    "harus dihitung sebagai ketidaksesuaian. Bila jawaban tidak memuat "
    "klaim bahan, takaran, atau langkah, beri nilai tinggi."
)


def test_gate_output_sends_five_signals_including_fabrication_without_temperature():
    transport = Transport(
        {
            "answers": {
                "grounded": {"type": "noul", "noul": 0.95},
                "fabrication": {"type": "noul", "noul": 0.90},
                "persona_break": {"type": "noul", "noul": 0.05},
                "off_topic_answer": {"type": "noul", "noul": 0.05},
                "severity": {"type": "score", "score": 0.30},
            }
        }
    )

    gate_output("resep rendang", "jawaban", "konteks", transport=transport, config=CONFIG)

    payload = transport.calls[0]["payload"]
    assert set(payload["questions"]) == {
        "grounded",
        "fabrication",
        "persona_break",
        "off_topic_answer",
        "severity",
    }
    assert payload["questions"]["fabrication"] == {
        "type": "noul",
        "instructions": FABRICATION_INSTRUCTION,
    }
    assert "temperature" not in payload
    assert "oc-test-secret" not in json.dumps(payload)


def test_persona_break_question_targets_the_professional_assistant():
    instruction = systemone.OUTPUT_QUESTIONS["persona_break"]["instructions"]

    assert '"Asisten Resep"' in instruction
    assert "saya" in instruction and "Anda" in instruction
    lowered = instruction.lower()
    for retired in ("kak", "koki", "rumahan", "hangat"):
        assert retired not in lowered
