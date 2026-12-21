"""Thread-safe outbound token bucket rate limiter for TMS API calls."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable


class TokenBucketRateLimiter:
    """Enforces an outbound ceiling below the TMS 30 requests/minute limit.

    Supports injectable clock and sleep functions for fast deterministic tests.
    """

    def __init__(
        self,
        rate_per_minute: int = 25,
        *,
        capacity: int | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        if rate_per_minute < 1:
            raise ValueError("rate_per_minute must be >= 1")
        self.rate_per_minute = rate_per_minute
        self._refill_per_second = rate_per_minute / 60.0
        self.capacity = float(capacity if capacity is not None else rate_per_minute)
        self._tokens = self.capacity
        self._clock = clock
        self._sleeper = sleeper
        self._last_refill = self._clock()
        self._lock = threading.Lock()
        self.total_wait_seconds: float = 0.0
        self.total_acquired: int = 0

    def _refill_locked(self, now: float) -> None:
        elapsed = max(0.0, now - self._last_refill)
        if elapsed > 0:
            self._tokens = min(self.capacity, self._tokens + elapsed * self._refill_per_second)
            self._last_refill = now

    def try_acquire(self, tokens: float = 1.0) -> bool:
        """Attempt to consume tokens without sleeping."""
        with self._lock:
            self._refill_locked(self._clock())
            if self._tokens >= tokens:
                self._tokens -= tokens
                self.total_acquired += 1
                return True
            return False

    def acquire(self, tokens: float = 1.0) -> float:
        """Block until tokens are available, returning total seconds waited."""
        waited = 0.0
        while True:
            with self._lock:
                now = self._clock()
                self._refill_locked(now)
                if self._tokens >= tokens:
                    self._tokens -= tokens
                    self.total_acquired += 1
                    self.total_wait_seconds += waited
                    return waited
                deficit = tokens - self._tokens
                sleep_for = deficit / self._refill_per_second
            self._sleeper(sleep_for)
            waited += sleep_for


class KeyedTokenBucketRateLimiter:
    """Maintains an independent TokenBucketRateLimiter per API key hash.

    Ensures one tenant's traffic never consumes another tenant's 30 req/min quota
    and avoids storing plaintext API keys in memory maps.
    """

    def __init__(
        self,
        rate_per_minute: int = 25,
        *,
        capacity: int | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self.rate_per_minute = rate_per_minute
        self.capacity = capacity
        self._clock = clock
        self._sleeper = sleeper
        self._lock = threading.Lock()
        self._buckets: dict[str, TokenBucketRateLimiter] = {}

    def for_key(self, api_key: str) -> TokenBucketRateLimiter:
        from app.security.crypto import hash_api_key

        bucket_id = hash_api_key(api_key or "__default__")
        with self._lock:
            limiter = self._buckets.get(bucket_id)
            if limiter is None:
                limiter = TokenBucketRateLimiter(
                    rate_per_minute=self.rate_per_minute,
                    capacity=self.capacity,
                    clock=self._clock,
                    sleeper=self._sleeper,
                )
                self._buckets[bucket_id] = limiter
            return limiter

    def bucket_count(self) -> int:
        with self._lock:
            return len(self._buckets)

