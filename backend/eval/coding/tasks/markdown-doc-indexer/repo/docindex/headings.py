from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Heading:
    level: int
    text: str
    slug: str


def slugify(text: str) -> str:
    return text.strip().lower().replace(" ", "-")


def extract_headings(markdown: str) -> list[Heading]:
    out: list[Heading] = []
    for line in markdown.splitlines():
        if line.startswith("# "):
            t = line[2:].strip()
            out.append(Heading(level=1, text=t, slug=slugify(t)))
    return out
