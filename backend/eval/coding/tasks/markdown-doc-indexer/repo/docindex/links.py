from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LinkRef:
    text: str
    target_path: str
    anchor: str | None


def extract_links(markdown: str) -> list[LinkRef]:
    return []
