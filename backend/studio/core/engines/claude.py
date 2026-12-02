"""Claude Code CLI 执行适配器：驱动本机已认证的 `claude` CLI（BYOS）或自定义网关配置。

- 被动可用性检测：仅查可执行文件，绝不启动会话或触发登录流程。
- 原生权限映射：
  - read_only → --permission-mode plan + --allowedTools Read,Glob,Grep,WebFetch,WebSearch
  - workspace → --permission-mode acceptEdits
  - full      → --permission-mode bypassPermissions
- 多轮续接：保存 `claude_session` ID 并通过 `--resume <session_id>` 续接。
- 隔离与多账号：支持在设置中指定独立的 `CLAUDE_CONFIG_DIR` 与环境变量覆盖（如 OpenRouter）。
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable

from ..gateway import Usage
from .base import EngineCapabilities, EngineError, EngineResult, kill_process_tree

CLAUDE_CAPABILITIES = EngineCapabilities(
    supports_resume=True,
    supports_sandbox=True,
    supports_streaming=True,
    supports_permissions=True,
    supports_mcp=True,
)

# 将 Claude Code 工具名归一化为 Phynoma 通用工具名（便于前端统一展示文件跳转和变更统计）
CLAUDE_TOOL_MAP = {
    "Read": "read_file",
    "Edit": "edit_file",
    "MultiEdit": "edit_file",
    "Write": "write_file",
    "NotebookEdit": "edit_file",
    "Bash": "run_command",
    "Glob": "glob_files",
    "Grep": "search_files",
    "LS": "list_dir",
    "WebSearch": "web_search",
    "WebFetch": "web_fetch",
    "TodoWrite": "plan",
    "Task": "delegate",
}

_FILE_WRITE_TOOLS = {"Edit", "MultiEdit", "Write", "NotebookEdit"}


class ClaudeCodeError(EngineError):
    pass


def claude_command(binary_override: str | None = None) -> list[str]:
    """被动查找本机 Claude Code CLI，支持 STUDIO_CLAUDE_CMD 或设置中的路径覆盖。"""
    if env_cmd := os.getenv("STUDIO_CLAUDE_CMD"):
        return env_cmd.split()
    if binary_override and binary_override.strip():
        expanded = str(Path(binary_override.strip()).expanduser())
        if Path(expanded).exists():
            return [expanded]
        found = shutil.which(expanded)
        if found:
            return [found]
        raise ClaudeCodeError(f"找不到配置的 Claude CLI：{binary_override}")

    extra_bins: list[str] = []
    if os.name != "nt":
        home = Path.home()
        extra_bins = [
            "/opt/homebrew/bin",
            "/usr/local/bin",
            str(home / ".local" / "bin"),
            str(home / ".npm-global" / "bin"),
            str(home / ".volta" / "bin"),
            str(home / ".claude" / "local"),
        ]
    else:
        home = Path.home()
        extra_bins = [
            str(home / ".local" / "bin"),
            str(home / "AppData" / "Roaming" / "npm"),
        ]
    search_path = os.pathsep.join([os.environ.get("PATH", ""), *extra_bins])
    shim = shutil.which("claude", path=search_path)
    if shim:
        return [shim]
    raise ClaudeCodeError("未找到 Claude Code CLI。安装：npm install -g @anthropic-ai/claude-code")


def available(binary_override: str | None = None) -> bool:
    try:
        claude_command(binary_override)
        return True
    except ClaudeCodeError:
        return False


def _rel_path(raw: str, root: Path) -> str:
    if not raw:
        return ""
    try:
        return Path(raw).resolve().relative_to(root.resolve()).as_posix()
    except (ValueError, OSError):
        return raw


def _is_valid_claude_model(model: str | None) -> bool:
    if not model:
        return False
    m = model.strip()
    if not m or m.lower() == "default" or m.startswith(("group/", "auto/")):
        return False
    # 常见 Anthropic / Claude 模型名或用户显式别名（sonnet/opus/haiku/claude-*）
    low = m.lower()
    base = low.rsplit("/", 1)[-1]
    return base.startswith("claude") or base in ("sonnet", "opus", "haiku")


def _normalize_claude_model(model: str) -> str:
    m = model.strip()
    if "/" in m and m.lower().startswith("anthropic/"):
        return m.split("/", 1)[1]
    return m


class ClaudeProcess:
    """一次 `claude -p --output-format stream-json` 执行进程。"""

    def __init__(
        self,
        workspace: Path,
        prompt: str,
        *,
        model: str | None = None,
        permission: str = "workspace",
        resume_session: str | None = None,
        binary_override: str | None = None,
        config_dir: str | None = None,
        env_overrides: dict[str, str] | None = None,
        extra_args: list[str] | None = None,
    ):
        self.workspace = workspace
        self.prompt = prompt
        self.proc: subprocess.Popen | None = None

        args = [
            *claude_command(binary_override),
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
            "--include-partial-messages",
        ]
        if permission == "read_only":
            args += ["--permission-mode", "plan", "--allowedTools", "Read,Glob,Grep,WebFetch,WebSearch"]
        elif permission == "full":
            args += ["--permission-mode", "bypassPermissions"]
        else:
            args += ["--permission-mode", "acceptEdits"]

        if _is_valid_claude_model(model):
            args += ["--model", _normalize_claude_model(model or "")]
        if resume_session:
            args += ["--resume", resume_session]
        if extra_args:
            args += [str(a) for a in extra_args if str(a).strip()]

        self.args = args
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "NO_COLOR": "1"}
        if config_dir and config_dir.strip():
            env["CLAUDE_CONFIG_DIR"] = str(Path(config_dir.strip()).expanduser())
        for k, v in (env_overrides or {}).items():
            if k:
                env[str(k)] = str(v)
        self.env = env

    async def events(self, cancel: asyncio.Event | None = None) -> AsyncIterator[dict[str, Any]]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[str | None] = asyncio.Queue()
        popen_kwargs: dict[str, Any] = {
            "cwd": str(self.workspace),
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "env": self.env,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        else:
            popen_kwargs["start_new_session"] = True

        self.proc = subprocess.Popen(self.args, **popen_kwargs)
        assert self.proc.stdin and self.proc.stdout and self.proc.stderr
        try:
            self.proc.stdin.write(self.prompt.encode("utf-8"))
            self.proc.stdin.close()
        except OSError:
            pass

        stderr_tail: list[str] = []

        def read_stdout() -> None:
            for raw in self.proc.stdout:  # type: ignore[union-attr]
                loop.call_soon_threadsafe(queue.put_nowait, raw.decode("utf-8", "replace"))
            loop.call_soon_threadsafe(queue.put_nowait, None)

        def read_stderr() -> None:
            for raw in self.proc.stderr:  # type: ignore[union-attr]
                stderr_tail.append(raw.decode("utf-8", "replace"))
                del stderr_tail[:-40]

        threading.Thread(target=read_stdout, daemon=True).start()
        threading.Thread(target=read_stderr, daemon=True).start()
        try:
            while True:
                getter = asyncio.ensure_future(queue.get())
                waits = {getter}
                if cancel is not None:
                    waits.add(asyncio.ensure_future(cancel.wait()))
                done, pending = await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
                for p in pending:
                    p.cancel()
                if getter not in done:
                    self.kill()
                    return
                line = getter.result()
                if line is None:
                    break
                s = line.strip()
                if not s.startswith("{"):
                    continue
                try:
                    yield json.loads(s)
                except ValueError:
                    continue
        finally:
            if self.proc.poll() is None:
                self.kill()

        code = await asyncio.to_thread(self.proc.wait)
        if code != 0 and not (cancel and cancel.is_set()):
            detail = "".join(stderr_tail)[-800:].strip() or "无输出"
            raise ClaudeCodeError(f"Claude Code 退出码 {code}：{detail}")

    def kill(self) -> None:
        kill_process_tree(self.proc)


async def run_claude_step(
    *,
    workspace: Path,
    prompt: str,
    model: str | None,
    permission: str,
    resume_session: str | None,
    step_id: str,
    role: str,
    emit: Callable[[str, dict[str, Any]], Awaitable[None]],
    cancel: asyncio.Event | None = None,
    binary_override: str | None = None,
    config_dir: str | None = None,
    env_overrides: dict[str, str] | None = None,
    extra_args: list[str] | None = None,
) -> EngineResult:
    """运行一次 Claude Code 步骤并把流式事件翻译为 Phynoma 标准事件流。"""
    proc = ClaudeProcess(
        workspace,
        prompt,
        model=model,
        permission=permission,
        resume_session=resume_session,
        binary_override=binary_override,
        config_dir=config_dir,
        env_overrides=env_overrides,
        extra_args=extra_args,
    )
    session_id = resume_session
    usage = Usage()
    cost_usd: float | None = None
    streamed_chunks: list[str] = []
    final_result_text = ""
    tool_meta: dict[str, tuple[str, str]] = {}  # tool_use_id -> (orig_name, rel_path)
    seen_stream_text = False

    try:
        async for ev in proc.events(cancel):
            etype = ev.get("type")
            if ev.get("session_id"):
                session_id = str(ev["session_id"])

            if etype == "stream_event":
                inner = ev.get("event") or {}
                if inner.get("type") == "content_block_delta":
                    delta = inner.get("delta") or {}
                    dtype = delta.get("type")
                    if dtype == "text_delta" and delta.get("text"):
                        seen_stream_text = True
                        chunk = str(delta["text"])
                        streamed_chunks.append(chunk)
                        await emit("token", {"step_id": step_id, "role": role, "delta": chunk})
                    elif dtype == "thinking_delta" and delta.get("thinking"):
                        await emit("reasoning", {"step_id": step_id, "role": role, "delta": str(delta["thinking"])})

            elif etype == "assistant":
                msg = ev.get("message") or {}
                for block in msg.get("content") or []:
                    if not isinstance(block, dict):
                        continue
                    btype = block.get("type")
                    if btype == "text" and block.get("text") and not seen_stream_text:
                        chunk = str(block["text"])
                        streamed_chunks.append(chunk)
                        await emit("token", {"step_id": step_id, "role": role, "delta": chunk})
                    elif btype == "tool_use":
                        tid = str(block.get("id") or f"claude-tool-{len(tool_meta) + 1}")
                        raw_name = str(block.get("name") or "tool")
                        inp = block.get("input") if isinstance(block.get("input"), dict) else {}
                        mapped = CLAUDE_TOOL_MAP.get(raw_name, raw_name)
                        raw_path = str(inp.get("file_path") or inp.get("path") or "")
                        rel = _rel_path(raw_path, workspace) if raw_path else ""
                        tool_meta[tid] = (raw_name, rel)
                        args_out = dict(inp)
                        if rel and "path" not in args_out:
                            args_out["path"] = rel
                        payload: dict[str, Any] = {
                            "step_id": step_id,
                            "id": tid,
                            "tool": mapped,
                            "args": args_out,
                            "status": "running",
                        }
                        if rel:
                            payload["path"] = rel
                        await emit("tool_call", payload)

            elif etype == "user":
                msg = ev.get("message") or {}
                for block in msg.get("content") or []:
                    if not isinstance(block, dict) or block.get("type") != "tool_result":
                        continue
                    tid = str(block.get("tool_use_id") or "")
                    raw_name, rel = tool_meta.get(tid, ("tool", ""))
                    mapped = CLAUDE_TOOL_MAP.get(raw_name, raw_name)
                    is_err = bool(block.get("is_error"))
                    content_val = block.get("content")
                    if isinstance(content_val, list):
                        out_text = "\n".join(
                            str(p.get("text") or "") for p in content_val if isinstance(p, dict) and p.get("type") == "text"
                        )
                    else:
                        out_text = str(content_val or "")
                    if out_text and mapped == "run_command":
                        await emit("tool_output", {"step_id": step_id, "id": tid, "text": out_text[-20000:]})
                    done_payload: dict[str, Any] = {
                        "step_id": step_id,
                        "id": tid,
                        "tool": mapped,
                        "args": {"path": rel} if rel else {},
                        "status": "error" if is_err else "done",
                        "preview": out_text[-400:],
                    }
                    if rel:
                        done_payload["path"] = rel
                    await emit("tool_call", done_payload)
                    if not is_err:
                        if raw_name in _FILE_WRITE_TOOLS and rel:
                            await emit("file_changed", {"path": rel, "change": "modified"})
                        elif raw_name == "Bash":
                            await emit("file_changed", {"path": "", "change": "modified"})

            elif etype == "result":
                if ev.get("is_error"):
                    raise ClaudeCodeError(str(ev.get("result") or ev.get("error") or "Claude Code 执行失败")[:800])
                if isinstance(ev.get("result"), str) and ev["result"].strip():
                    final_result_text = ev["result"].strip()
                u = ev.get("usage") or {}
                usage.prompt += int(u.get("input_tokens") or 0)
                usage.cached += int(u.get("cache_read_input_tokens") or 0)
                usage.completion += int(u.get("output_tokens") or 0)
                if isinstance(ev.get("total_cost_usd"), (int, float)):
                    cost_usd = float(ev["total_cost_usd"])
    except BaseException:
        proc.kill()
        raise

    content = "".join(streamed_chunks).strip() or final_result_text
    if final_result_text and not streamed_chunks:
        await emit("token", {"step_id": step_id, "role": role, "delta": final_result_text})
    return EngineResult(
        content=content,
        usage=usage,
        thread_id=session_id,
        engine="claude",
        cost_usd=cost_usd,
    )
