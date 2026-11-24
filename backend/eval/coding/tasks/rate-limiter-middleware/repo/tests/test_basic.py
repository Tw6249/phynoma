from ratelimit import FakeClock, RateLimitMiddleware, RouteMatcher, RouteRule


def test_allows_first_request():
    clock = FakeClock()
    matcher = RouteMatcher(RouteRule("/", capacity=2, refill_per_sec=1))
    mw = RateLimitMiddleware(matcher, clock)
    assert mw.handle("u1", "/hello").status == 200
