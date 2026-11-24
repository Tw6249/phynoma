请补全 `ratelimit` 限流中间件库（`ratelimit/clock.py`、`ratelimit/bucket.py`、`ratelimit/router.py`、`ratelimit/middleware.py`）：

1. **可注入时钟（`ratelimit/clock.py`）**：
   - 保留 `Clock` 协议与 `FakeClock(start=0.0)`（支持 `now() -> float` 与 `advance(seconds: float)`，负增量抛出 `ValueError`）。
2. **令牌桶（`ratelimit/bucket.py`）**：
   - `TokenBucket(capacity: float, refill_per_sec: float, clock: Clock)`：
     - 初始令牌数等于 `capacity`（允许初始突发）。`capacity <= 0` 或 `refill_per_sec <= 0` 应抛出 `ValueError`。
     - `consume(tokens: float = 1.0) -> BucketDecision(allowed, remaining, retry_after)`：
       - 先按经过的时间 `max(0.0, clock.now() - last_ts) * refill_per_sec` 补充令牌，上限不超过 `capacity`。
       - 若当前令牌 `>= tokens`，扣除并返回 `allowed=True, remaining=<剩余令牌>, retry_after=0.0`。
       - 否则不扣令牌，返回 `allowed=False, remaining=<当前令牌>, retry_after=(tokens - current) / refill_per_sec`。
3. **路由规则匹配（`ratelimit/router.py`）**：
   - `RouteMatcher(default_rule: RouteRule)` + `add_rule(rule: RouteRule)`：
     - 按**最长前缀匹配**返回最匹配的 `RouteRule`；注意路径边界语义：规则前缀 `"/api"` 可以匹配 `"/api"` 和 `"/api/users"`，但**不能**误匹配 `"/apiv2"`（`prefix == "/"` 匹配所有以 `"/"` 开头的路径）。
     - 没有任何规则命中时返回 `default_rule`。
4. **限流中间件（`ratelimit/middleware.py`）**：
   - `RateLimitMiddleware(router: RouteMatcher, clock: Clock)`：
     - `handle(client_id: str, path: str, cost: float = 1.0) -> Response`：
       - 按 `(client_id, matched_rule.prefix)` 维度独立维护 `TokenBucket`（不同客户端互不影响；命中同一规则的不同子路径共享该规则的配额）。
       - 允许时返回 `status=200`，响应头包含：
         - `"X-RateLimit-Limit"`: `str(int(rule.capacity))`
         - `"X-RateLimit-Remaining"`: `str(int(math.floor(decision.remaining)))`
       - 拒绝时返回 `status=429`，响应头除上述两项外还必须包含：
         - `"Retry-After"`: `str(max(1, math.ceil(decision.retry_after)))`

不要安装任何第三方包。
