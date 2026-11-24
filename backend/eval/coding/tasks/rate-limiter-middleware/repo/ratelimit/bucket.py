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
        self.capacity = float(capacity)
        self.refill_per_sec = float(refill_per_sec)
        self.clock = clock
        self._tokens = float(capacity)

    def consume(self, tokens: float = 1.0) -> BucketDecision:
        if self._tokens >= tokens:
            self._tokens -= tokens
            return BucketDecision(True, self._tokens, 0.0)
        return BucketDecision(False, self._tokens, 1.0)
