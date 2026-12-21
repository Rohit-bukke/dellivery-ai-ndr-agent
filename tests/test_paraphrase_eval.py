"""Unconditional held-out paraphrase test (runs on a fresh clone without data/raw/)."""

from __future__ import annotations

from app.eval.paraphrase_eval import run_paraphrase_evaluation


def test_held_out_paraphrase_eval_passes_all_cases() -> None:
    report = run_paraphrase_evaluation()
    assert report.total == 20
    assert report.failed == [], f"Paraphrase failures: {report.failed}"
    assert report.accuracy == 1.0
    assert report.rescued_count == 14
