from __future__ import annotations

import copy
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
        snapshot = list(self._handlers.get(event, ()))
        for handler in snapshot:
            try:
                handler(copy.deepcopy(payload))
                report.delivered += 1
            except Exception as exc:  # noqa: BLE001
                name = getattr(handler, "__name__", repr(handler))
                report.errors.append(HandlerError(handler=name, error=exc))
        return report
