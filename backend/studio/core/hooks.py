"""确定性工具生命周期钩子（PreToolUse / PostToolUse）。

从工作区 `.studio/hooks.json` 加载配置：
{
  "pre_tool":  [{"name": "block-env", "tools": ["edit_file", "write_file"], "glob": "*.env*", "command": "..."}],
  "post_tool": [{"name": "ruff", "tools": ["edit_file", "write_file"], "glob": "*.py", "command": "ruff check {path}", "timeout": 15}]
}
- pre_tool 返回非 0 退出码时阻止工具执行，并把输出反馈给模型。
- post_tool 在工具执行成功后运行，若返回非 0（或配置 always_append=true），将输出附加到工具结果供模型立即修复。
"""
from __future__ import annotations

import fnmatch
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..workspace.proc import Process, tail


@dataclass
class HookSpec:
    name: str
    command: str
    tools: list[str] = field(default_factory=list)
    glob: str | None = None
    timeout: int = 20
    always_append: bool = False

    def matches(self, tool: str, path: str | None) -> bool:
        if self.tools and tool not in self.tools:
            return False
        if self.glob:
            if not path:
                return False
            name = Path(path).name
            if not (fnmatch.fnmatch(path, self.glob) or fnmatch.fnmatch(name, self.glob)):
                return False
        return True

    def render_command(self, tool: str, args: dict[str, Any], path: str | None) -> str:
        return (
            self.command
            .replace("{tool}", tool)
            .replace("{path}", path or "")
            .replace("{command}", str(args.get("command") or ""))
        )


class HookRunner:
    def __init__(self, root: Path, pre_tool: list[HookSpec] | None = None, post_tool: list[HookSpec] | None = None):
        self.root = root
        self.pre_tool = pre_tool or []
        self.post_tool = post_tool or []

    @classmethod
    def load(cls, root: Path | None) -> "HookRunner | None":
        if root is None:
            return None
        cfg_path = root / ".studio" / "hooks.json"
        if not cfg_path.is_file():
            return None
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(raw, dict):
            return None
        pre = cls._parse_list(raw.get("pre_tool"))
        post = cls._parse_list(raw.get("post_tool"))
        if not pre and not post:
            return None
        return cls(root, pre, post)

    @staticmethod
    def _parse_list(items: Any) -> list[HookSpec]:
        out: list[HookSpec] = []
        if not isinstance(items, list):
            return out
        for i, item in enumerate(items):
            if not isinstance(item, dict) or not item.get("command"):
                continue
            out.append(HookSpec(
                name=str(item.get("name") or f"hook-{i + 1}"),
                command=str(item["command"]),
                tools=[str(t) for t in (item.get("tools") or [])],
                glob=str(item["glob"]) if item.get("glob") else None,
                timeout=min(max(int(item.get("timeout") or 20), 1), 120),
                always_append=bool(item.get("always_append", False)),
            ))
        return out

    async def run_pre(self, tool: str, args: dict[str, Any], path: str | None = None) -> tuple[bool, str]:
        """返回 (allowed, message)。任一 pre_tool 钩子退出码非 0 即阻止执行。"""
        for hook in self.pre_tool:
            if not hook.matches(tool, path):
                continue
            cmd = hook.render_command(tool, args, path)
            res = await Process(cmd, self.root).run(timeout=hook.timeout)
            if res.exit_code != 0:
                msg = tail(res.output, 4000).strip() or f"退出码 {res.exit_code}"
                return False, f"PreToolUse 钩子 [{hook.name}] 阻止了 {tool}：\n{msg}"
        return True, ""

    async def run_post(self, tool: str, args: dict[str, Any], path: str | None = None) -> str:
        """执行所有匹配的 post_tool 钩子，收集失败或要求回传的诊断输出。"""
        notes: list[str] = []
        for hook in self.post_tool:
            if not hook.matches(tool, path):
                continue
            cmd = hook.render_command(tool, args, path)
            res = await Process(cmd, self.root).run(timeout=hook.timeout)
            out = tail(res.output, 4000).strip()
            if res.exit_code != 0:
                notes.append(f"[PostToolUse 钩子 {hook.name} 报错（退出码 {res.exit_code}）]\n{out or '（无输出）'}")
            elif hook.always_append and out:
                notes.append(f"[PostToolUse 钩子 {hook.name}]\n{out}")
        return "\n\n".join(notes)
