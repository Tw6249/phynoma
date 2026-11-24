from __future__ import annotations

from dataclasses import dataclass

from .clock import Clock


@dataclass(frozen=True)
class BucketDecision:
    allowed: bool
    remaining: float
    retry_after: float


class TokenBucket:
    def __init__(self, capacity: float, refill_per_sec: float, clock: Clock) -> None:
        if capacity <= 0:
            raise ValueError("capacity must be > 0")
        if refill_per_sec <= 0:
            raise ValueError("refill_per_sec must be > 0")
        self.capacity = float(capacity)
        self.refill_per_sec = float(refill_per_sec)
        self.clock = clock
        self._tokens = float(capacity)
        self._last_ts = float(clock.now())

    def _refill(self) -> None:
        now = float(self.clock.now())
        elapsed = max(0.0, now - self._last_ts)
        if elapsed > 0:
            self._tokens = min(self.capacity, self._tokens + elapsed * self.refill_per_sec)
            self._last_ts = now

    def consume(self, tokens: float = 1.0) -> BucketDecision:
        if tokens <= 0:
            raise ValueError("tokens must be > 0")
        self._refill()
        if self._tokens >= tokens:
            self._tokens -= tokens
            return BucketDecision(allowed=True, remaining=self._tokens, retry_after=0.0)
        needed = tokens - self._tokens
        retry_after = needed / self.refill_per_sec
        return BucketDecision(allowed=False, remaining=self._tokens, retry_after=retry_after)
