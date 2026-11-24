from __future__ import annotations

from typing import Any


class HashCache:
    def __init__(self) -> None:
        self._store: dict[str, Any] = {}

    def compute_key(self, name: str, inputs: dict[str, Any], dep_outputs: dict[str, Any]) -> str:
        return name

    def get(self, key: str) -> tuple[bool, Any]:
        if key in self._store:
            return True, self._store[key]
        return False, None

    def set(self, key: str, value: Any) -> None:
        self._store[key] = value
