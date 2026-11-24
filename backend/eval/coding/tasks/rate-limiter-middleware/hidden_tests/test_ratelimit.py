import pytest
from ratelimit import FakeClock, RateLimitMiddleware, RouteMatcher, RouteRule, TokenBucket


def test_token_bucket_refill_cap_and_retry_after():
    clock = FakeClock(100.0)
    with pytest.raises(ValueError):
        TokenBucket(0, 1, clock)
    with pytest.raises(ValueError):
        TokenBucket(5, 0, clock)

    b = TokenBucket(capacity=3, refill_per_sec=0.5, clock=clock)
    assert b.consume(2).remaining == pytest.approx(1.0)
    assert b.consume(1).remaining == pytest.approx(0.0)
    denied = b.consume(1)
    assert denied.allowed is False
    assert denied.retry_after == pytest.approx(2.0)

    clock.advance(1.0)  # +0.5 tokens
    denied2 = b.consume(1)
    assert denied2.allowed is False
    assert denied2.retry_after == pytest.approx(1.0)

    clock.advance(100.0)  # capped at capacity=3
    ok = b.consume(1)
    assert ok.allowed is True
    assert ok.remaining == pytest.approx(2.0)


def test_longest_prefix_and_boundary_matching():
    default = RouteRule("/", capacity=10, refill_per_sec=5)
    matcher = RouteMatcher(default)
    matcher.add_rule(RouteRule("/api", capacity=5, refill_per_sec=1))
    matcher.add_rule(RouteRule("/api/v1/search", capacity=2, refill_per_sec=0.5))
    matcher.add_rule(RouteRule("/api/v1", capacity=4, refill_per_sec=1))

    assert matcher.match("/api/v1/search/docs").prefix == "/api/v1/search"
    assert matcher.match("/api/v1/users").prefix == "/api/v1"
    assert matcher.match("/api/health").prefix == "/api"
    assert matcher.match("/api").prefix == "/api"
    # Boundary safety: /apiv2 must NOT match /api
    assert matcher.match("/apiv2/users").prefix == "/"


def test_middleware_headers_and_retry_after():
    clock = FakeClock(0.0)
    matcher = RouteMatcher(RouteRule("/", capacity=10, refill_per_sec=1))
    matcher.add_rule(RouteRule("/search", capacity=2, refill_per_sec=0.4))
    mw = RateLimitMiddleware(matcher, clock)

    r1 = mw.handle("alice", "/search/q1")
    assert r1.status == 200
    assert r1.headers["X-RateLimit-Limit"] == "2"
    assert r1.headers["X-RateLimit-Remaining"] == "1"
    assert "Retry-After" not in r1.headers

    r2 = mw.handle("alice", "/search/q2")
    assert r2.status == 200
    assert r2.headers["X-RateLimit-Remaining"] == "0"

    r3 = mw.handle("alice", "/search/q3")
    assert r3.status == 429
    assert r3.headers["X-RateLimit-Limit"] == "2"
    assert r3.headers["X-RateLimit-Remaining"] == "0"
    # need 1.0 token at 0.4/s => 2.5s => ceil = 3
    assert r3.headers["Retry-After"] == "3"

    clock.advance(2.5)
    r4 = mw.handle("alice", "/search/q4")
    assert r4.status == 200


def test_client_and_route_isolation():
    clock = FakeClock(0.0)
    matcher = RouteMatcher(RouteRule("/", capacity=10, refill_per_sec=1))
    matcher.add_rule(RouteRule("/api/a", capacity=1, refill_per_sec=0.1))
    matcher.add_rule(RouteRule("/api/b", capacity=1, refill_per_sec=0.1))
    mw = RateLimitMiddleware(matcher, clock)

    assert mw.handle("c1", "/api/a/1").status == 200
    assert mw.handle("c1", "/api/a/2").status == 429
    # Same client hitting a different route rule gets its own bucket
    assert mw.handle("c1", "/api/b/1").status == 200
    # Different client hitting /api/a gets its own bucket
    assert mw.handle("c2", "/api/a/1").status == 200
