from __future__ import annotations

import posixpath
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .frontmatter import parse_frontmatter
from .headings import Heading, extract_headings
from .links import LinkRef, extract_links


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


def _resolve_rel(source_rel: str, target_path: str) -> str | None:
    if not target_path:
        return source_rel
    if target_path.startswith("/"):
        norm = posixpath.normpath(target_path.lstrip("/"))
    else:
        base_dir = posixpath.dirname(source_rel)
        norm = posixpath.normpath(posixpath.join(base_dir, target_path)) if base_dir else posixpath.normpath(target_path)
    if norm == ".." or norm.startswith("../"):
        return None
    return norm


def index_docs(root: str | Path, entry: str = "index.md") -> IndexReport:
    root_path = Path(root).resolve()
    report = IndexReport()
    raw_links: dict[str, list[LinkRef]] = {}
    slug_sets: dict[str, set[str]] = {}

    for md in sorted(root_path.rglob("*.md")):
        rel = md.relative_to(root_path).as_posix()
        text = md.read_text(encoding="utf-8")
        meta, body = parse_frontmatter(text)
        headings = extract_headings(body)
        report.docs[rel] = DocEntry(path=rel, meta=meta, headings=headings)
        slug_sets[rel] = {h.slug for h in headings}
        raw_links[rel] = extract_links(body)

    adj: dict[str, set[str]] = {p: set() for p in report.docs}
    for src, links in raw_links.items():
        for lk in links:
            raw_display = f"{lk.target_path}#{lk.anchor}" if lk.anchor is not None else lk.target_path
            resolved = _resolve_rel(src, lk.target_path)
            if resolved is None or resolved not in report.docs:
                report.broken_links.append(BrokenLink(source=src, target=raw_display, reason="missing_file"))
                continue
            if lk.anchor is not None and lk.anchor not in slug_sets[resolved]:
                report.broken_links.append(BrokenLink(source=src, target=raw_display, reason="missing_anchor"))
                continue
            if resolved != src:
                adj[src].add(resolved)

    visited: set[str] = set()
    if entry in report.docs:
        q: deque[str] = deque([entry])
        visited.add(entry)
        while q:
            cur = q.popleft()
            for nxt in sorted(adj.get(cur, ())):
                if nxt not in visited:
                    visited.add(nxt)
                    q.append(nxt)

    report.orphans = sorted(p for p in report.docs if p not in visited)
    return report
