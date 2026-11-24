from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RouteRule:
    prefix: str
    capacity: float
    refill_per_sec: float


class RouteMatcher:
    def __init__(self, default_rule: RouteRule) -> None:
        self.default_rule = default_rule
        self._rules: list[RouteRule] = []

    def add_rule(self, rule: RouteRule) -> None:
        self._rules.append(rule)

    def match(self, path: str) -> RouteRule:
        for rule in self._rules:
            if path.startswith(rule.prefix):
                return rule
        return self.default_rule
