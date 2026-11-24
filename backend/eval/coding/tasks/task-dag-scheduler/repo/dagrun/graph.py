from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from .errors import CycleError, DuplicateTaskError, MissingTaskError

TaskFn = Callable[[dict[str, Any], dict[str, Any]], Any]


@dataclass
class TaskNode:
    name: str
    fn: TaskFn
    deps: list[str] = field(default_factory=list)
    inputs: dict[str, Any] = field(default_factory=dict)


class TaskGraph:
    def __init__(self) -> None:
        self._nodes: dict[str, TaskNode] = {}

    def add_task(self, node: TaskNode) -> None:
        if node.name in self._nodes:
            raise DuplicateTaskError(node.name)
        self._nodes[node.name] = node

    def get(self, name: str) -> TaskNode:
        return self._nodes[name]

    def names(self) -> list[str]:
        return sorted(self._nodes)

    def validate(self) -> None:
        for node in self._nodes.values():
            for dep in node.deps:
                if dep not in self._nodes:
                    raise MissingTaskError(f"{node.name} depends on missing task {dep}")

    def execution_waves(self) -> list[list[str]]:
        self.validate()
        return [self.names()]
