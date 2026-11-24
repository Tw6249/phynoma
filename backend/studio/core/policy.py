"""命令权限规则引擎：支持允许/拒绝前缀白名单与危险命令拦截。"""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from typing import Literal

Decision = Literal["allow", "deny", "ask"]

DEFAULT_ALLOW_PREFIXES: list[str] = [
    "git status",
    "git diff",
    "git log",
    "git branch",
    "git show",
    "pytest",
    "python -m pytest",
    "rg",
]

# 高危命令模式：即便启用了 auto_approve 或白名单也不应静默放行
DANGEROUS_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\brm\s+-[^\s]*r[^\s]*f[^\s]*\s+(/|~|\$HOME|\*)\b", re.IGNORECASE),
    re.compile(r"\bRemove-Item\b.*-Recurse.*-Force.*\s+([A-Za-z]:\\|/|\*)", re.IGNORECASE),
    re.compile(r"\bgit\s+push\b.*(--force|\s-f\b)", re.IGNORECASE),
    re.compile(r"\bgit\s+reset\s+--hard\b", re.IGNORECASE),
    re.compile(r"\bgit\s+clean\s+-[^\s]*f", re.IGNORECASE),
    re.compile(r"\b(format|mkfs|dd\s+if=|shutdown|reboot|Stop-Computer|Restart-Computer)\b", re.IGNORECASE),
]

_SUBEXPR_RE = re.compile(r"(\$\(|`|<|>|\n|\r)")
_SPLIT_RE = re.compile(r"\s*(?:&&|\|\||;|\|)\s*")


def _normalize(cmd: str) -> str:
    return " ".join(cmd.strip().split())


def _matches_prefix(segment: str, prefix: str) -> bool:
    seg = _normalize(segment).lower()
    pre = _normalize(prefix).lower()
    if not pre:
        return False
    return seg == pre or seg.startswith(pre + " ")


def extract_prefix(command: str) -> str:
    """为「允许此类命令」提取稳定的命令前缀，如 `pytest tests/a.py` -> `pytest`，`git diff HEAD` -> `git diff`。"""
    cmd = _normalize(command)
    if not cmd:
        return ""
    try:
        parts = shlex.split(cmd, posix=False)
    except ValueError:
        parts = cmd.split()
    if not parts:
        return ""
    first = parts[0].strip('"\'')
    if len(parts) >= 2 and first.lower() in {"git", "npm", "pnpm", "yarn", "npx", "uv", "cargo", "go", "docker", "pip"}:
        sub = parts[1].strip('"\'')
        if not sub.startswith("-"):
            return f"{first} {sub}"
    if len(parts) >= 3 and first.lower() in {"python", "python3", "py"} and parts[1] == "-m":
        return f"{first} -m {parts[2].strip('\"\'')}"
    return first


@dataclass
class CommandPolicy:
    allow: list[str] = field(default_factory=list)
    deny: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict | None) -> "CommandPolicy":
        if not isinstance(data, dict):
            return cls()
        allow = [str(x).strip() for x in (data.get("allow") or []) if str(x).strip()]
        deny = [str(x).strip() for x in (data.get("deny") or []) if str(x).strip()]
        return cls(allow=allow, deny=deny)

    def to_dict(self) -> dict[str, list[str]]:
        return {"allow": list(self.allow), "deny": list(self.deny)}

    def is_dangerous(self, command: str) -> bool:
        return any(rx.search(command) for rx in DANGEROUS_PATTERNS)

    def evaluate(self, command: str) -> Decision:
        cmd = command.strip()
        if not cmd:
            return "deny"
        segments = [s for s in _SPLIT_RE.split(cmd) if s.strip()]
        for seg in segments:
            for rule in self.deny:
                if _matches_prefix(seg, rule):
                    return "deny"
        if self.is_dangerous(cmd):
            return "ask"
        if not self.allow:
            return "ask"
        if _SUBEXPR_RE.search(cmd):
            return "ask"
        if segments and all(any(_matches_prefix(seg, rule) for rule in self.allow) for seg in segments):
            return "allow"
        return "ask"

    def add_allow(self, prefix: str) -> str:
        clean = _normalize(prefix)
        if clean and clean.lower() not in {p.lower() for p in self.allow}:
            self.allow.append(clean)
        return clean
