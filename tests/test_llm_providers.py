"""Tests for LLM provider abstraction and Gemini REST adapter (mocked HTTP transport)."""

from __future__ import annotations

import json
from decimal import Decimal

import httpx

from app.core.config import Settings
from app.integrations.llm import (
    GeminiLLMProvider,
    IntentExtractionInput,
    MockLLMProvider,
    ResponseGenerationInput,
    build_llm_provider,
)


def test_factory_selects_mock_without_gemini_key() -> None:
    settings = Settings(llm_provider="auto", gemini_api_key="")
    provider = build_llm_provider(settings)
    assert isinstance(provider, MockLLMProvider)


def test_gemini_provider_scrubs_pii_and_calculates_cost() -> None:
    captured_body: dict = {}

    def fake_handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_body
        captured_body = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "intent": "REATTEMPT",
                                            "confidence": 0.96,
                                            "day_offset": 1,
                                            "slot": "morning",
                                            "wants_prepaid": False,
                                            "wants_rto": False,
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ],
                "usageMetadata": {"promptTokenCount": 200, "candidatesTokenCount": 50},
            },
        )

    with httpx.Client(transport=httpx.MockTransport(fake_handler)) as client:
        provider = GeminiLLMProvider(
            api_key="test-fake-gemini-key",
            input_cost_inr_per_1k=0.01,
            output_cost_inr_per_1k=0.04,
            http_client=client,
        )
        res = provider.extract_intent(
            IntentExtractionInput(
                redacted_text="Please call 9000000011 tomorrow morning at Flat 10, Sample Road",
                reason_code="CUSTOMER_NOT_REACHABLE",
                language="en",
                agent_state="GREETED",
            )
        )
    sent_text = json.dumps(captured_body)
    assert "9000000011" not in sent_text
    assert "Flat 10" not in sent_text
    assert res.intent == "REATTEMPT"
    assert res.day_offset == 1
    assert res.slot == "morning"
    assert res.token_count == 250
    # 0.2 * 0.01 + 0.05 * 0.04 = 0.0040
    assert res.cost_inr == Decimal("0.0040")


def test_gemini_response_generation() -> None:
    def fake_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": "Please confirm tomorrow morning."}]}}],
                "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 10},
            },
        )

    with httpx.Client(transport=httpx.MockTransport(fake_handler)) as client:
        provider = GeminiLLMProvider(api_key="test-fake-key", http_client=client)
        out = provider.generate_response(
            ResponseGenerationInput(
                decision="AWAITING_CONFIRMATION_REATTEMPT",
                language="en",
                reason_code="CUSTOMER_NOT_REACHABLE",
                fallback_text="Fallback",
            )
        )
    assert out.text == "Please confirm tomorrow morning."
    assert out.token_count == 110
