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

        # DFS cycle detection along dependency edges (node -> dep)
        state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done
        stack: list[str] = []
        pos: dict[str, int] = {}

        def dfs(name: str) -> None:
            state[name] = 1
            pos[name] = len(stack)
            stack.append(name)
            for dep in sorted(self._nodes[name].deps):
                st = state.get(dep, 0)
                if st == 1:
                    cycle = stack[pos[dep]:] + [dep]
                    raise CycleError(cycle)
                if st == 0:
                    dfs(dep)
            stack.pop()
            pos.pop(name, None)
            state[name] = 2

        for name in sorted(self._nodes):
            if state.get(name, 0) == 0:
                dfs(name)

    def execution_waves(self) -> list[list[str]]:
        self.validate()
        remaining_deps: dict[str, set[str]] = {
            name: set(node.deps) for name, node in self._nodes.items()
        }
        waves: list[list[str]] = []
        while remaining_deps:
            ready = sorted(name for name, deps in remaining_deps.items() if not deps)
            if not ready:
                # Should already be caught by validate()
                raise CycleError(sorted(remaining_deps))
            waves.append(ready)
            ready_set = set(ready)
            for name in ready:
                del remaining_deps[name]
            for deps in remaining_deps.values():
                deps.difference_update(ready_set)
        return waves
