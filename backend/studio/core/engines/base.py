"""统一执行引擎基础抽象、跨引擎便携上下文交接（Portable Handoff）与子进程树清理。"""
from __future__ import annotations

import os
import signal
import subprocess
from dataclasses import dataclass, field
from typing import Any

from ..gateway import Usage

DEFAULT_HANDOFF_TOKEN_BUDGET = 16000
MIN_HANDOFF_TOKEN_BUDGET = 1024
MAX_HANDOFF_TOKEN_BUDGET = 64000


class EngineError(RuntimeError):
    """外部执行引擎（Codex / Claude Code / ACP）运行期错误。"""


@dataclass(frozen=True)
class EngineCapabilities:
    supports_resume: bool = False
    supports_sandbox: bool = False
    supports_streaming: bool = True
    supports_permissions: bool = True
    supports_mcp: bool = False

    def as_dict(self) -> dict[str, bool]:
        return {
            "supports_resume": self.supports_resume,
            "supports_sandbox": self.supports_sandbox,
            "supports_streaming": self.supports_streaming,
            "supports_permissions": self.supports_permissions,
            "supports_mcp": self.supports_mcp,
        }


@dataclass
class EngineResult:
    content: str
    usage: Usage = field(default_factory=Usage)
    thread_id: str | None = None
    engine: str = "builtin"
    cost_usd: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def kill_process_tree(proc: subprocess.Popen | None) -> None:
    """跨平台终止子进程及其派生进程树（Windows taskkill /T /F；POSIX killpg）。"""
    if proc is None or proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        return
    except OSError:
        try:
            proc.kill()
        except OSError:
            return


def _approx_tokens(text: str) -> int:
    # 保守估算：约 3 个字符 ≈ 1 token（兼顾中英文混排）
    return max(len(text) // 3, 1) if text else 0


def _format_turn(index: int, turn: dict[str, Any], *, max_assistant_chars: int = 3200) -> str:
    user_text = (turn.get("user") or "").strip()
    assistant_text = (turn.get("assistant") or "").strip()
    if len(assistant_text) > max_assistant_chars:
        assistant_text = assistant_text[:max_assistant_chars] + "\n…（已截断）"
    lines = [f"### 第 {index} 轮", f"**用户：**\n{user_text}"]
    if assistant_text:
        lines.append(f"**回复：**\n{assistant_text}")
    if turn.get("summary"):
        lines.append(f"**工具与改动摘要：**\n{turn['summary']}")
    return "\n\n".join(lines)


def build_portable_handoff(
    history: list[dict[str, Any]],
    *,
    source_engine: str | None = None,
    target_engine: str = "builtin",
    token_budget: int = DEFAULT_HANDOFF_TOKEN_BUDGET,
) -> str:
    """构造跨引擎便携上下文交接块（借鉴 T3 Code Portable Handoff）。

    策略：
    - 短历史完整保留；
    - 长历史在 token 预算内优先保留：第 1 轮原始需求 + 最近若干轮对话与文件/命令操作摘要；
    - 绝不裁剪当前新请求本身；若省略中间轮次则明确标注省略计数。
    """
    if not history:
        return ""
    budget = max(MIN_HANDOFF_TOKEN_BUDGET, min(int(token_budget), MAX_HANDOFF_TOKEN_BUDGET))
    formatted = [_format_turn(i, t) for i, t in enumerate(history, 1)]
    total_tokens = sum(_approx_tokens(b) for b in formatted)

    header = (
        f"## 跨引擎上下文交接（从 `{source_engine}` 切换至 `{target_engine}`）\n"
        "以下为本会话此前已完成的对话与工作区操作摘要，请在此基础上无缝继续完成用户的新任务。\n\n"
        if source_engine and source_engine != target_engine
        else "## 之前的对话上下文（便携交接）\n\n"
    )
    if total_tokens <= budget:
        return header + "\n\n".join(formatted) + "\n\n"

    # 预算受限：优先保留首轮（原始目标，超预算时紧凑截断） + 从最新一轮往前贪心纳入
    kept_blocks: dict[int, str] = {}
    used = _approx_tokens(header)
    first_block = formatted[0]
    first_cap_tokens = max(int(budget * 0.30), 256)
    if _approx_tokens(first_block) > first_cap_tokens:
        first_block = first_block[: first_cap_tokens * 3] + "\n…（首轮已按预算精简）"
    kept_blocks[0] = first_block
    used += _approx_tokens(first_block)

    for idx in range(len(formatted) - 1, 0, -1):
        cost = _approx_tokens(formatted[idx])
        if used + cost > budget:
            if len(kept_blocks) == 1:
                remain = max(budget - used, 256)
                kept_blocks[idx] = formatted[idx][: remain * 3] + "\n…（已按预算截断）"
            break
        kept_blocks[idx] = formatted[idx]
        used += cost

    ordered = sorted(kept_blocks.keys())
    parts: list[str] = []
    prev = -1
    for idx in ordered:
        if prev >= 0 and idx > prev + 1:
            skipped = idx - prev - 1
            parts.append(f"（…为满足上下文预算，已省略中间 {skipped} 轮历史，关键文件请按需直接读取工作区…）")
        parts.append(kept_blocks[idx])
        prev = idx

    return header + "\n\n".join(parts) + "\n\n"
