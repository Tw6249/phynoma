from __future__ import annotations

import copy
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
                failed_deps = [d for d in node.deps if results[d].status != "ok"]
                if failed_deps:
                    results[name] = TaskResult(
                        name=name,
                        status="skipped",
                        error=f"upstream failed: {', '.join(sorted(failed_deps))}",
                    )
                    continue

                dep_outputs = {d: copy.deepcopy(results[d].output) for d in node.deps}
                key = self.cache.compute_key(name, node.inputs, dep_outputs) if self.cache else None
                if self.cache and key is not None:
                    hit, cached_val = self.cache.get(key)
                    if hit:
                        results[name] = TaskResult(name=name, status="ok", output=cached_val, cached=True)
                        continue

                try:
                    out = node.fn(copy.deepcopy(node.inputs), dep_outputs)
                except Exception as exc:  # noqa: BLE001
                    results[name] = TaskResult(name=name, status="failed", error=str(exc))
                    continue

                if self.cache and key is not None:
                    self.cache.set(key, out)
                results[name] = TaskResult(name=name, status="ok", output=out, cached=False)
        return RunSummary(results=results, waves=waves)
