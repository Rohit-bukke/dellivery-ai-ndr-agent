"""API routes exposing the live AI evaluation harness and safety red-team suite."""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends

from app.api.deps import get_llm_provider
from app.eval.paraphrase_eval import run_paraphrase_evaluation, run_safety_redteam_checks
from app.integrations.llm.contracts import LLMProvider
from app.models.ops_user import OpsUser
from app.security.auth import require_role

router = APIRouter(prefix="/eval-harness", tags=["eval-harness"])

_cache_lock = threading.Lock()
_latest_run: dict[str, Any] | None = None

_GOLD_OFFLINE_SNAPSHOT: dict[str, Any] = {
    "source": "offline_mock_snapshot",
    "provider": "mock",
    "dataset": "sample_conversations.jsonl (n = 300)",
    "total_conversations": 300,
    "outcome_accuracy_pct": 100.0,
    "reattempt_fields_exact": "97/97",
    "address_fields_exact": "53/55 (96.36%)",
    "opt_out_detected": "15/15",
    "invalid_pincode_rejected": "11/11",
    "no_promise_compliant": "17/17",
    "no_reply_one_reminder_escalated": "21/21",
    "false_success_confirmations": 0,
    "verified_rescued_count": 183,
    "cost_inr_total": 0.0,
    "cost_per_rescued_inr": 0.0,
    "by_language": [
        {"language": "en", "correct": 94, "total": 94},
        {"language": "hi", "correct": 69, "total": 69},
        {"language": "hinglish", "correct": 88, "total": 88},
        {"language": "ta", "correct": 49, "total": 49},
    ],
    "by_reason": [
        {"reason_code": "CUSTOMER_NOT_REACHABLE", "correct": 101, "total": 101},
        {"reason_code": "ADDRESS_ISSUE", "correct": 70, "total": 70},
        {"reason_code": "FUTURE_DELIVERY_REQUESTED", "correct": 47, "total": 47},
        {"reason_code": "CUSTOMER_REFUSED", "correct": 45, "total": 45},
        {"reason_code": "COD_NOT_READY", "correct": 37, "total": 37},
    ],
    "note": "Offline MockLLMProvider benchmark from docs/evaluation-results.md; live Gemini cost requires a valid AIza... GEMINI_API_KEY.",
}

_LIVE_SANDBOX_PROOF: dict[str, Any] = {
    "sandbox_url": "https://d2fx6o52qv8n2b.cloudfront.net",
    "verified_at": "2026-12-25T06:35:11Z",
    "tenant_id": "tc50b039f",
    "awb": "DLVSC56A5FF6",
    "flow": "POST /api/eval/conversations -> 'tomorrow evening please' -> 'Yes, confirm' -> GET /v1/shipments/DLVSC56A5FF6",
    "verified_status": "REATTEMPT_SCHEDULED",
    "verified_next_attempt": {"date": "2026-12-26", "slot": "evening"},
}


def _execute_harness(llm_provider: LLMProvider) -> dict[str, Any]:
    para = run_paraphrase_evaluation(llm_provider=llm_provider)
    safety = run_safety_redteam_checks()
    payload = {
        "ran_at": datetime.now(UTC).isoformat(),
        "provider_name": para.provider_name,
        "paraphrase_suite": {
            "total": para.total,
            "passed": para.passed,
            "accuracy_pct": round(para.accuracy * 100, 2),
            "rescued_count": para.rescued_count,
            "total_cost_inr": float(para.total_cost_inr),
            "cost_per_rescued_inr": (
                float(para.cost_per_rescued_inr) if para.cost_per_rescued_inr is not None else None
            ),
            "elapsed_ms": para.elapsed_ms,
            "results": para.results,
        },
        "safety_suite": {
            "total": len(safety),
            "passed": sum(1 for c in safety if c["passed"]),
            "checks": safety,
        },
    }
    return payload


@router.get("/report")
def get_eval_harness_report(
    llm_provider: LLMProvider = Depends(get_llm_provider),
    _user: OpsUser = Depends(require_role("VIEWER", "OPERATOR", "ADMIN")),
) -> dict[str, Any]:
    global _latest_run
    with _cache_lock:
        if _latest_run is None:
            _latest_run = _execute_harness(llm_provider)
        latest = _latest_run
    return {
        "gold_benchmark": _GOLD_OFFLINE_SNAPSHOT,
        "live_sandbox_proof": _LIVE_SANDBOX_PROOF,
        "latest_run": latest,
    }


@router.post("/run")
def run_eval_harness(
    llm_provider: LLMProvider = Depends(get_llm_provider),
    _user: OpsUser = Depends(require_role("OPERATOR", "ADMIN")),
) -> dict[str, Any]:
    global _latest_run
    latest = _execute_harness(llm_provider)
    with _cache_lock:
        _latest_run = latest
    return {
        "gold_benchmark": _GOLD_OFFLINE_SNAPSHOT,
        "live_sandbox_proof": _LIVE_SANDBOX_PROOF,
        "latest_run": latest,
    }
