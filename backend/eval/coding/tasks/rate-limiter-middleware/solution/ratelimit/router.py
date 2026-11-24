from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RouteRule:
    prefix: str
    capacity: float
    refill_per_sec: float


def _normalize_prefix(prefix: str) -> str:
    if prefix == "/":
        return "/"
    return prefix.rstrip("/") or "/"


def _matches_prefix(path: str, prefix: str) -> bool:
    norm = _normalize_prefix(prefix)
    if norm == "/":
        return path.startswith("/")
    return path == norm or path.startswith(norm + "/")


class RouteMatcher:
    def __init__(self, default_rule: RouteRule) -> None:
        self.default_rule = default_rule
        self._rules: list[RouteRule] = []

    def add_rule(self, rule: RouteRule) -> None:
        self._rules.append(rule)

    def match(self, path: str) -> RouteRule:
        best: RouteRule | None = None
        best_len = -1
        for rule in self._rules:
            if _matches_prefix(path, rule.prefix):
                plen = len(_normalize_prefix(rule.prefix))
                if plen > best_len:
                    best = rule
                    best_len = plen
        return best if best is not None else self.default_rule
