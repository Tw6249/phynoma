from __future__ import annotations

import re
from dataclasses import dataclass

_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_INLINE_CODE_RE = re.compile(r"`[^`]*`")
_LINK_RE = re.compile(r"(?<!!)\[([^\]]+)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")


@dataclass(frozen=True)
class LinkRef:
    text: str
    target_path: str
    anchor: str | None


def extract_links(markdown: str) -> list[LinkRef]:
    out: list[LinkRef] = []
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
        cleaned = _INLINE_CODE_RE.sub("", line)
        for m in _LINK_RE.finditer(cleaned):
            text = m.group(1)
            raw_target = m.group(2).strip()
            lower = raw_target.lower()
            if lower.startswith(("http://", "https://", "mailto:")):
                continue
            if "#" in raw_target:
                path_part, anchor = raw_target.split("#", 1)
            else:
                path_part, anchor = raw_target, None
            out.append(LinkRef(text=text, target_path=path_part, anchor=anchor))
    return out
