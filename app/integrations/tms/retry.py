"""Bounded exponential backoff retry policy for transient TMS failures."""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable
from dataclasses import dataclass

from app.core.exceptions import (
    TMSAmbiguousOutcomeError,
    TMSClientError,
    TMSRateLimitError,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RetryPolicy:
    max_retries: int = 3
    base_delay_seconds: float = 0.5
    max_delay_seconds: float = 8.0
    jitter_ratio: float = 0.2

    def compute_delay(self, attempt_index: int, *, retry_after: float | None = None) -> float:
        """Compute bounded exponential delay for 0-based retry attempt index."""
        if retry_after is not None and retry_after >= 0:
            return min(retry_after, self.max_delay_seconds)
        raw = min(self.base_delay_seconds * (2**attempt_index), self.max_delay_seconds)
        if self.jitter_ratio > 0 and raw > 0:
            jitter = random.uniform(-self.jitter_ratio * raw, self.jitter_ratio * raw)
            return max(0.0, raw + jitter)
        return raw


def execute_with_retry[T](
    operation: Callable[[int], T],
    *,
    policy: RetryPolicy,
    operation_name: str,
    sleeper: Callable[[float], None] = time.sleep,
) -> tuple[T, int]:
    """Execute operation with bounded retries on explicitly retryable TMS errors.

    Never retries TMSAmbiguousOutcomeError or non-retryable 4xx TMSClientError.
    Returns (result, total_attempts).
    """
    attempt = 0
    while True:
        attempt += 1
        try:
            return operation(attempt), attempt
        except TMSAmbiguousOutcomeError:
            # Ambiguous write outcome: caller MUST mark UNKNOWN and reconcile before retrying.
            logger.warning(
                "TMS operation returned ambiguous outcome; aborting retries",
                extra={"operation": operation_name, "attempt": attempt},
            )
            raise
        except TMSClientError as exc:
            if not exc.retryable or attempt > policy.max_retries:
                raise
            retry_after = exc.retry_after if isinstance(exc, TMSRateLimitError) else None
            delay = policy.compute_delay(attempt - 1, retry_after=retry_after)
            logger.warning(
                "Retrying transient TMS error",
                extra={
                    "operation": operation_name,
                    "attempt": attempt,
                    "max_retries": policy.max_retries,
                    "http_status": exc.http_status,
                    "delay_seconds": round(delay, 3),
                },
            )
            if delay > 0:
                sleeper(delay)
