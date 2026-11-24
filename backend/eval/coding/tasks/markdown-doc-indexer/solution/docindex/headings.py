from __future__ import annotations

import re
from dataclasses import dataclass

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")


@dataclass(frozen=True)
class Heading:
    level: int
    text: str
    slug: str


def slugify(text: str) -> str:
    lowered = text.strip().lower()
    cleaned = re.sub(r"[^a-z0-9\s-]", "", lowered)
    dashed = re.sub(r"[\s]+", "-", cleaned)
    collapsed = re.sub(r"-{2,}", "-", dashed)
    return collapsed.strip("-")


def extract_headings(markdown: str) -> list[Heading]:
    out: list[Heading] = []
    counts: dict[str, int] = {}
    in_fence: str | None = None

    for line in markdown.splitlines():
        fm = _FENCE_RE.match(line)
        if fm:
            marker = fm.group(1)[0]
            if in_fence is None:
                in_fence = marker
            elif in_fence == marker:
                in_fence = None
            continue
        if in_fence is not None:
            continue
        m = _HEADING_RE.match(line)
        if not m:
            continue
        level = len(m.group(1))
        text = m.group(2).strip()
        base = slugify(text)
        n = counts.get(base, 0)
        counts[base] = n + 1
        slug = base if n == 0 else f"{base}-{n}"
        out.append(Heading(level=level, text=text, slug=slug))
    return out
