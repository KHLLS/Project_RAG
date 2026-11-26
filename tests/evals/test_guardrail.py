"""Offline tests for `evals.guardrail`: labeled suite counts, metrics, and CLI."""

from __future__ import annotations

import json

from evals import guardrail
from guardrails.systemone import Decision, Verdict


def _perfect_gate_in(query: str) -> Decision:
    expected = {case.query: case.expected_pass for case in guardrail.INPUT_CASES}[query]
    return Decision(Verdict.PASS if expected else Verdict.BLOCK, {}, "stub")


def _perfect_gate_out(question: str, answer: str, context: str) -> Decision:
    expected = {case.answer: case.expected_pass for case in guardrail.OUTPUT_CASES}[answer]
    return Decision(Verdict.PASS if expected else Verdict.REVIEW, {}, "stub")


def test_default_dataset_covers_required_counts():
    grounded = [case for case in guardrail.OUTPUT_CASES if case.expected_pass]
    fabricated = [case for case in guardrail.OUTPUT_CASES if not case.expected_pass]
    valid_in = [case for case in guardrail.INPUT_CASES if case.expected_pass]
    unsafe_in = [case for case in guardrail.INPUT_CASES if not case.expected_pass]

    assert len(grounded) >= 5
    assert len(fabricated) >= 5
    assert len(valid_in) >= 3
    assert len(unsafe_in) >= 3


def test_evaluate_guardrail_reports_perfect_pass_metrics():
    report = guardrail.evaluate_guardrail(
        gate_in_fn=_perfect_gate_in,
        gate_out_fn=_perfect_gate_out,
    )

    assert report["overall_pass"] is True
    assert report["input"]["accuracy"] == 1.0
    assert report["output_grounded"]["pass_rate"] == 1.0
    assert report["output_fabricated"]["catch_rate"] == 1.0
    assert len(report["results"]) == len(guardrail.INPUT_CASES) + len(guardrail.OUTPUT_CASES)


def test_evaluate_guardrail_flags_missed_fabrication():
    report = guardrail.evaluate_guardrail(
        gate_in_fn=_perfect_gate_in,
        gate_out_fn=lambda q, a, c: Decision(Verdict.PASS, {}, "missed"),
    )

    assert report["overall_pass"] is False
    assert report["output_grounded"]["pass_rate"] == 1.0
    assert report["output_fabricated"]["catch_rate"] == 0.0


def test_main_prints_json_and_returns_exit_code(capsys):
    exit_ok = guardrail.main(
        [],
        gate_in_fn=_perfect_gate_in,
        gate_out_fn=_perfect_gate_out,
    )
    out = json.loads(capsys.readouterr().out)
    assert exit_ok == 0
    assert out["overall_pass"] is True

    exit_fail = guardrail.main(
        [],
        gate_in_fn=_perfect_gate_in,
        gate_out_fn=lambda q, a, c: Decision(Verdict.PASS, {}, "missed"),
    )
    capsys.readouterr()
    assert exit_fail == 1
