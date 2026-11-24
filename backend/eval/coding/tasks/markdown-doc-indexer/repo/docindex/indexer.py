from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .headings import Heading


@dataclass
class DocEntry:
    path: str
    meta: dict[str, Any]
    headings: list[Heading]


@dataclass(frozen=True)
class BrokenLink:
    source: str
    target: str
    reason: str  # "missing_file" | "missing_anchor"


@dataclass
class IndexReport:
    docs: dict[str, DocEntry] = field(default_factory=dict)
    broken_links: list[BrokenLink] = field(default_factory=list)
    orphans: list[str] = field(default_factory=list)


def index_docs(root: str | Path, entry: str = "index.md") -> IndexReport:
    return IndexReport()
