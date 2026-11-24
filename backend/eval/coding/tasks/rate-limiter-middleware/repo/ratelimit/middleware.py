from __future__ import annotations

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
        self._buckets: dict[str, TokenBucket] = {}

    def handle(self, client_id: str, path: str, cost: float = 1.0) -> Response:
        rule = self.router.match(path)
        bucket = self._buckets.setdefault(client_id, TokenBucket(rule.capacity, rule.refill_per_sec, self.clock))
        dec = bucket.consume(cost)
        return Response(status=200 if dec.allowed else 429)
