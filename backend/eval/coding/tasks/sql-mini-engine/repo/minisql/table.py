from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class Table:
    name: str
    columns: list[str]
    rows: list[dict[str, Any]]
