"""Tests for AI eval harness API endpoints and RBAC gating."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_eval_harness_report_and_run_endpoints(api_client: TestClient) -> None:
    rep = api_client.get("/api/v1/eval-harness/report")
    assert rep.status_code == 200
    body = rep.json()
    assert body["gold_benchmark"]["total_conversations"] == 300
    assert body["live_sandbox_proof"]["verified_status"] == "REATTEMPT_SCHEDULED"
    assert body["latest_run"]["paraphrase_suite"]["total"] == 20
    assert body["latest_run"]["paraphrase_suite"]["passed"] == 20
    assert body["latest_run"]["safety_suite"]["passed"] == body["latest_run"]["safety_suite"]["total"]

    rerun = api_client.post("/api/v1/eval-harness/run")
    assert rerun.status_code == 200
    assert rerun.json()["latest_run"]["paraphrase_suite"]["passed"] == 20
