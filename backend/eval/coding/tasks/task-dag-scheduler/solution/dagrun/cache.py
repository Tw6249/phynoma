from __future__ import annotations

import copy
import hashlib
import json
from typing import Any


class HashCache:
    def __init__(self) -> None:
        self._store: dict[str, Any] = {}

    def compute_key(self, name: str, inputs: dict[str, Any], dep_outputs: dict[str, Any]) -> str:
        payload = json.dumps(
            {"name": name, "inputs": inputs, "dep_outputs": dep_outputs},
            sort_keys=True,
            separators=(",", ":"),
            default=repr,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def get(self, key: str) -> tuple[bool, Any]:
        if key in self._store:
            return True, copy.deepcopy(self._store[key])
        return False, None

    def set(self, key: str, value: Any) -> None:
        self._store[key] = copy.deepcopy(value)
