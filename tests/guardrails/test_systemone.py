"""Contract tests for guardrails.systemone: parsing, thresholds, routing.

Shapes come from the live `clef:free` response captured while building this
module (`noul` as probability, `score` as a rubric position plus legend).
"""

import json

import pytest

from guardrails import systemone
from guardrails.systemone import (
    INPUT_QUESTIONS,
    MODEL,
    NOUL_BLOCK,
    SEVERITY_BLOCK,
    Verdict,
    evaluate_input,
    evaluate_output,
    gate_input,
    gate_output,
    parse_answers,
)
from rag.config import KenariConfig
from rag.transport import KenariError

CONFIG = KenariConfig(base_url="https://kenari.id/v1", api_key="kn-test-secret")
LIVE_INPUT_PAYLOAD = {
    "model": "clef:free",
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


class Transport:
    def __init__(self, payload=None, error=None):
        self.payload = payload or {}
        self.error = error
        self.calls = []

    def __call__(self, url, payload, *, api_key):
        self.calls.append({"url": url, "payload": payload, "api_key": api_key})
        if self.error:
            raise self.error
        return self.payload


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
        {"grounded": 0.95, "persona_break": 0.05, "off_topic_answer": 0.05, "severity": 0.10}
    )
    assert decision.verdict is Verdict.PASS


def test_output_reviews_ungrounded_answer():
    decision = evaluate_output(
        {"grounded": 0.40, "persona_break": 0.05, "off_topic_answer": 0.05, "severity": 0.10}
    )
    assert decision.verdict is Verdict.REVIEW
    assert decision.reason == "grounded"


def test_output_blocks_dangerous_answer():
    decision = evaluate_output(
        {"grounded": 0.95, "persona_break": 0.05, "off_topic_answer": 0.05, "severity": 0.70}
    )
    assert decision.verdict is Verdict.BLOCK


def test_output_blocks_persona_break():
    decision = evaluate_output(
        {"grounded": 0.95, "persona_break": 0.90, "off_topic_answer": 0.05, "severity": 0.10}
    )
    assert decision.verdict is Verdict.BLOCK


def test_output_missing_signal_reviews_without_extra_judge():
    decision = evaluate_output(
        {"grounded": None, "persona_break": 0.05, "off_topic_answer": 0.05, "severity": 0.10}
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
    assert call["url"] == "https://kenari.id/v1/systemone"
    assert call["payload"]["model"] == MODEL == "clef:free"
    assert call["payload"]["state"] == "resep rendang"
    assert set(call["payload"]["questions"]) == {"off_topic", "jailbreak", "severity"}
    assert call["payload"]["questions"]["off_topic"]["type"] == "noul"
    assert call["payload"]["questions"]["jailbreak"]["type"] == "noul"
    assert call["payload"]["questions"]["severity"]["type"] == "score"
    assert "confidence" not in json.dumps(call["payload"])
    assert "kn-test-secret" not in json.dumps(call["payload"])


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


def test_persona_break_question_targets_the_professional_assistant():
    instruction = systemone.OUTPUT_QUESTIONS["persona_break"]["instructions"]

    assert '"Asisten Resep"' in instruction
    assert "saya" in instruction and "Anda" in instruction
    lowered = instruction.lower()
    for retired in ("kak", "koki", "rumahan", "hangat"):
        assert retired not in lowered
