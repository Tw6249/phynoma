from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .cache import HashCache
from .graph import TaskGraph


@dataclass
class TaskResult:
    name: str
    status: str  # "ok" | "failed" | "skipped"
    output: Any = None
    cached: bool = False
    error: str | None = None


@dataclass
class RunSummary:
    results: dict[str, TaskResult]
    waves: list[list[str]]


class DagRunner:
    def __init__(self, cache: HashCache | None = None) -> None:
        self.cache = cache

    def run(self, graph: TaskGraph) -> RunSummary:
        waves = graph.execution_waves()
        results: dict[str, TaskResult] = {}
        for wave in waves:
            for name in wave:
                node = graph.get(name)
                dep_out = {d: results[d].output for d in node.deps if d in results}
                out = node.fn(node.inputs, dep_out)
                results[name] = TaskResult(name=name, status="ok", output=out)
        return RunSummary(results=results, waves=waves)
