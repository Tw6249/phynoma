from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable

Handler = Callable[[dict[str, Any]], None]


@dataclass
class HandlerError:
    handler: str
    error: Exception


@dataclass
class PublishReport:
    event: str
    delivered: int = 0
    errors: list[HandlerError] = field(default_factory=list)


class EventBus:
    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = defaultdict(list)

    def subscribe(self, event: str, handler: Handler) -> None:
        if handler not in self._handlers[event]:
            self._handlers[event].append(handler)

    def unsubscribe(self, event: str, handler: Handler) -> None:
        if handler in self._handlers[event]:
            self._handlers[event].remove(handler)

    def publish(self, event: str, payload: dict[str, Any]) -> PublishReport:
        report = PublishReport(event=event)
        for handler in self._handlers[event]:
            handler(payload)
            report.delivered += 1
        return report
