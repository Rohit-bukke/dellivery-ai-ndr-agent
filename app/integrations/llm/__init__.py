"""LLM provider exports and factory."""

from app.core.config import Settings
from app.integrations.llm.contracts import (
    IntentExtractionInput,
    IntentExtractionResult,
    LLMProvider,
    ResponseGenerationInput,
    ResponseGenerationResult,
)
from app.integrations.llm.gemini_provider import GeminiLLMProvider
from app.integrations.llm.mock_provider import MockLLMProvider


def build_llm_provider(settings: Settings) -> LLMProvider:
    """Select Gemini when configured, otherwise deterministic MockLLMProvider."""
    mode = settings.llm_provider.strip().lower()
    if mode == "gemini":
        return GeminiLLMProvider(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
            timeout_seconds=settings.gemini_timeout_seconds,
            input_cost_inr_per_1k=settings.gemini_input_cost_inr_per_1k,
            output_cost_inr_per_1k=settings.gemini_output_cost_inr_per_1k,
        )
    if mode == "auto" and settings.gemini_api_key.strip():
        return GeminiLLMProvider(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
            timeout_seconds=settings.gemini_timeout_seconds,
            input_cost_inr_per_1k=settings.gemini_input_cost_inr_per_1k,
            output_cost_inr_per_1k=settings.gemini_output_cost_inr_per_1k,
        )
    return MockLLMProvider()


__all__ = [
    "GeminiLLMProvider",
    "IntentExtractionInput",
    "IntentExtractionResult",
    "LLMProvider",
    "MockLLMProvider",
    "ResponseGenerationInput",
    "ResponseGenerationResult",
    "build_llm_provider",
]
