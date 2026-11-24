from __future__ import annotations

import math
from dataclasses import dataclass, field

from .bucket import TokenBucket
from .clock import Clock
from .router import RouteMatcher


@dataclass
class Response:
    status: int
    headers: dict[str, str] = field(default_factory=dict)


class RateLimitMiddleware:
    def __init__(self, router: RouteMatcher, clock: Clock) -> None:
        self.router = router
        self.clock = clock
        self._buckets: dict[tuple[str, str], TokenBucket] = {}

    def handle(self, client_id: str, path: str, cost: float = 1.0) -> Response:
        rule = self.router.match(path)
        key = (client_id, rule.prefix)
        bucket = self._buckets.get(key)
        if bucket is None:
            bucket = TokenBucket(rule.capacity, rule.refill_per_sec, self.clock)
            self._buckets[key] = bucket
        dec = bucket.consume(cost)
        headers = {
            "X-RateLimit-Limit": str(int(rule.capacity)),
            "X-RateLimit-Remaining": str(int(math.floor(dec.remaining))),
        }
        if dec.allowed:
            return Response(status=200, headers=headers)
        headers["Retry-After"] = str(max(1, math.ceil(dec.retry_after)))
        return Response(status=429, headers=headers)
