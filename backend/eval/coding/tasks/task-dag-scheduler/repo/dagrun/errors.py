from __future__ import annotations


class DagError(Exception):
    pass


class DuplicateTaskError(DagError):
    pass


class MissingTaskError(DagError):
    pass


class CycleError(DagError):
    def __init__(self, cycle: list[str]) -> None:
        self.cycle = cycle
        super().__init__(f"Cycle detected: {' -> '.join(cycle)}")
