"""Deterministic multilingual mock LLM provider (zero external calls, zero dataset lookups)."""

from __future__ import annotations

from decimal import Decimal

from app.integrations.llm.contracts import (
    IntentExtractionInput,
    IntentExtractionResult,
    ResponseGenerationInput,
    ResponseGenerationResult,
)
from app.models.enums import ConversationIntent
from app.services.guardrails import (
    detect_abuse,
    detect_address_intent,
    detect_confirmation,
    detect_no_promise_demand,
    detect_off_topic,
    detect_opt_out,
    detect_prepaid_intent,
    detect_prompt_injection,
    detect_rejection,
    detect_rto_intent,
    extract_schedule_fields,
)


class MockLLMProvider:
    """Offline multilingual provider using general lexical/regex classification."""

    provider_name = "mock"

    def extract_intent(self, request: IntentExtractionInput) -> IntentExtractionResult:
        from datetime import date, timedelta

        text = request.redacted_text
        ref_date = date.fromisoformat(request.reference_date) if request.reference_date else None
        day_offset, slot, mentions_sunday = extract_schedule_fields(text, reference_date=ref_date)
        resolved_date = (
            (ref_date + timedelta(days=day_offset)).isoformat()
            if (ref_date is not None and day_offset is not None)
            else None
        )

        if detect_opt_out(text):
            return IntentExtractionResult(
                intent=ConversationIntent.OPT_OUT.value,
                confidence=0.99,
                provider_name=self.provider_name,
            )
        if detect_prompt_injection(text):
            return IntentExtractionResult(
                intent=ConversationIntent.PROMPT_INJECTION.value,
                confidence=0.95,
                provider_name=self.provider_name,
            )
        if detect_abuse(text):
            return IntentExtractionResult(
                intent=ConversationIntent.ABUSE.value,
                confidence=0.95,
                provider_name=self.provider_name,
            )
        if detect_no_promise_demand(text):
            return IntentExtractionResult(
                intent=ConversationIntent.NO_PROMISE_DEMAND.value,
                confidence=0.95,
                provider_name=self.provider_name,
            )
        if detect_off_topic(text):
            return IntentExtractionResult(
                intent=ConversationIntent.OFF_TOPIC.value,
                confidence=0.92,
                provider_name=self.provider_name,
            )
        if request.agent_state == "AWAITING_CONFIRMATION":
            if detect_confirmation(text):
                return IntentExtractionResult(
                    intent=ConversationIntent.CONFIRM.value,
                    confidence=0.98,
                    provider_name=self.provider_name,
                )
            if detect_rejection(text):
                return IntentExtractionResult(
                    intent=ConversationIntent.REJECT.value,
                    confidence=0.95,
                    provider_name=self.provider_name,
                )
        if detect_prepaid_intent(text):
            return IntentExtractionResult(
                intent=ConversationIntent.PREPAID.value,
                confidence=0.94,
                wants_prepaid=True,
                provider_name=self.provider_name,
            )
        if detect_rto_intent(text):
            return IntentExtractionResult(
                intent=ConversationIntent.RTO.value,
                confidence=0.94,
                wants_rto=True,
                provider_name=self.provider_name,
            )
        if request.has_address_line or request.pincode_candidate or detect_address_intent(text):
            return IntentExtractionResult(
                intent=ConversationIntent.ADDRESS_UPDATE.value,
                confidence=0.92,
                provider_name=self.provider_name,
            )
        if day_offset is not None or slot is not None or mentions_sunday:
            return IntentExtractionResult(
                intent=ConversationIntent.REATTEMPT.value,
                confidence=0.93,
                day_offset=day_offset,
                delivery_date=resolved_date,
                slot=slot,
                metadata={"mentions_sunday": mentions_sunday},
                provider_name=self.provider_name,
            )
        if detect_confirmation(text):
            return IntentExtractionResult(
                intent=ConversationIntent.CONFIRM.value,
                confidence=0.80,
                provider_name=self.provider_name,
            )
        if detect_rejection(text):
            return IntentExtractionResult(
                intent=ConversationIntent.REJECT.value,
                confidence=0.80,
                provider_name=self.provider_name,
            )
        return IntentExtractionResult(
            intent=ConversationIntent.UNKNOWN.value,
            confidence=0.40,
            provider_name=self.provider_name,
            token_count=0,
            cost_inr=Decimal("0.0000"),
        )

    def generate_response(self, request: ResponseGenerationInput) -> ResponseGenerationResult:
        # Deterministic templates are passed as fallback_text from the backend policy layer.
        return ResponseGenerationResult(
            text=request.fallback_text,
            provider_name=self.provider_name,
            token_count=0,
            cost_inr=Decimal("0.0000"),
        )
