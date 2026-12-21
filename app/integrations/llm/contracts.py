"""LLM provider abstraction for intent extraction and language-aware response generation."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol


@dataclass(frozen=True)
class IntentExtractionInput:
    """PII-redacted input passed to an LLM provider."""

    redacted_text: str
    reason_code: str
    language: str
    agent_state: str
    pending_action_type: str | None = None
    # Non-PII structural hints extracted locally before scrubbing street address lines.
    has_address_line: bool = False
    has_landmark: bool = False
    pincode_candidate: str | None = None


@dataclass(frozen=True)
class IntentExtractionResult:
    intent: str
    confidence: float
    day_offset: int | None = None
    slot: str | None = None
    wants_prepaid: bool = False
    wants_rto: bool = False
    provider_name: str = "mock"
    token_count: int = 0
    cost_inr: Decimal = Decimal("0.0000")
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ResponseGenerationInput:
    """PII-redacted instruction context for generating a customer reply."""

    decision: str
    language: str
    reason_code: str
    fallback_text: str
    context: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ResponseGenerationResult:
    text: str
    provider_name: str = "mock"
    token_count: int = 0
    cost_inr: Decimal = Decimal("0.0000")


class LLMProvider(Protocol):
    """Provider interface satisfied by GeminiLLMProvider and MockLLMProvider."""

    provider_name: str

    def extract_intent(self, request: IntentExtractionInput) -> IntentExtractionResult:
        """Classify intent and non-PII slot/date signals from redacted text."""

    def generate_response(self, request: ResponseGenerationInput) -> ResponseGenerationResult:
        """Render a concise, polite, policy-compliant reply in the target language."""
