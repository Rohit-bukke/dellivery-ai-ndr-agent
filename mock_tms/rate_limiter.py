"""Sliding-window per-API-key rate limiter for Mock TMS (default 30 req/min)."""

from __future__ import annotations

import math
import threading
import time
from collections import defaultdict, deque


class SlidingWindowRateLimiter:
    """Thread-safe sliding window limiter enforcing requests per 60-second window."""

    def __init__(self, limit_per_minute: int = 30, window_seconds: float = 60.0) -> None:
        self.limit_per_minute = limit_per_minute
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check_and_consume(self, key: str, *, now: float | None = None) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds)."""
        current = time.monotonic() if now is None else now
        cutoff = current - self.window_seconds
        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.limit_per_minute:
                oldest = bucket[0]
                retry_after = max(1, math.ceil((oldest + self.window_seconds) - current))
                return False, retry_after
            bucket.append(current)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
