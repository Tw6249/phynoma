"""通用 ACP（Agent Client Protocol）执行适配器：基于 stdio JSON-RPC 2.0 驱动任意 ACP 代理。

严格遵守 ACP 规范（不做特定厂商特判）：
- 客户端 → 代理：`initialize` → `session/new`（或 `session/resume`）→ `session/prompt` →（取消时 `session/cancel`）
- 代理 → 客户端通知：`session/update`（文本流、思考流、工具调用与状态更新）
- 代理 → 客户端请求：`session/request_permission`（诚实映射至 Phynoma 权限与人工审批流）
"""
from __future__ import annotations

import asyncio
import itertools
import json
import os
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any, Awaitable, Callable

from ..gateway import Usage
from .base import EngineCapabilities, EngineError, EngineResult, kill_process_tree

ACP_CAPABILITIES = EngineCapabilities(
    supports_resume=True,
    supports_sandbox=False,
    supports_streaming=True,
    supports_permissions=True,
    supports_mcp=False,
)


class AcpError(EngineError):
    pass


def acp_command_available(command: str) -> bool:
    cmd = (command or "").strip()
    if not cmd:
        return False
    p = Path(cmd).expanduser()
    if p.is_file():
        return True
    return shutil.which(cmd) is not None


def _pick_permission_option(options: list[dict[str, Any]], *, allow: bool, always: bool = False) -> str | None:
    if not options:
        return None
    if allow:
        preferred = ("allow_always", "allow_once", "allow") if always else ("allow_once", "allow_always", "allow")
    else:
        preferred = ("reject_once", "reject_always", "reject", "deny", "cancel")
    for kind in preferred:
        for opt in options:
            if str(opt.get("kind") or "").lower() == kind:
                oid = opt.get("optionId") or opt.get("id")
                if oid is not None:
                    return str(oid)
    for opt in options:
        oid = opt.get("optionId") or opt.get("id")
        if oid is not None:
            return str(oid)
    return None


class AcpProcess:
    """一次 ACP stdio JSON-RPC 2.0 会话进程。"""

    def __init__(
        self,
        workspace: Path,
        command: str,
        args: list[str] | None = None,
        env_overrides: dict[str, str] | None = None,
    ):
        self.workspace = workspace
        self.command = command
        self.args = [str(a) for a in (args or [])]
        self.env = {**os.environ, "PYTHONIOENCODING": "utf-8", "NO_COLOR": "1"}
        for k, v in (env_overrides or {}).items():
            if k:
                self.env[str(k)] = str(v)
        self.proc: subprocess.Popen | None = None
        self._ids = itertools.count(1)
        self._pending: dict[Any, asyncio.Future[Any]] = {}
        self._write_lock = asyncio.Lock()
        self._stderr_tail: list[str] = []

    def _start(self) -> None:
        resolved = str(Path(self.command).expanduser())
        exe = resolved if Path(resolved).is_file() else (shutil.which(self.command) or self.command)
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
        try:
            self.proc = subprocess.Popen([exe, *self.args], **popen_kwargs)
        except OSError as exc:
            raise AcpError(f"无法启动 ACP 代理 `{self.command}`：{exc}") from exc

    async def _send_json(self, obj: dict[str, Any]) -> None:
        if not self.proc or not self.proc.stdin:
            raise AcpError("ACP 进程未启动")
        line = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
        async with self._write_lock:
            try:
                await asyncio.to_thread(self._write_bytes, line)
            except OSError as exc:
                raise AcpError(f"写入 ACP stdin 失败：{exc}") from exc

    def _write_bytes(self, data: bytes) -> None:
        assert self.proc and self.proc.stdin
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    async def request(self, method: str, params: dict[str, Any] | None = None, *, timeout: float = 600.0) -> Any:
        req_id = next(self._ids)
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Any] = loop.create_future()
        self._pending[req_id] = fut
        await self._send_json({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}})
        try:
            return await asyncio.wait_for(fut, timeout=timeout)
        finally:
            self._pending.pop(req_id, None)

    async def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        await self._send_json({"jsonrpc": "2.0", "method": method, "params": params or {}})

    async def respond(self, req_id: Any, result: dict[str, Any]) -> None:
        await self._send_json({"jsonrpc": "2.0", "id": req_id, "result": result})

    async def respond_error(self, req_id: Any, code: int, message: str) -> None:
        await self._send_json({"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}})

    def kill(self) -> None:
        kill_process_tree(self.proc)

    async def run_prompt(
        self,
        *,
        prompt: str,
        permission: str,
        resume_session: str | None,
        step_id: str,
        role: str,
        emit: Callable[[str, dict[str, Any]], Awaitable[None]],
        approve: Callable[[dict[str, Any]], Awaitable[str]] | None = None,
        cancel: asyncio.Event | None = None,
        agent_label: str = "acp",
    ) -> EngineResult:
        self._start()
        assert self.proc and self.proc.stdout and self.proc.stderr
        loop = asyncio.get_running_loop()
        incoming: asyncio.Queue[str | None] = asyncio.Queue()

        def read_stdout() -> None:
            for raw in self.proc.stdout:  # type: ignore[union-attr]
                loop.call_soon_threadsafe(incoming.put_nowait, raw.decode("utf-8", "replace"))
            loop.call_soon_threadsafe(incoming.put_nowait, None)

        def read_stderr() -> None:
            for raw in self.proc.stderr:  # type: ignore[union-attr]
                self._stderr_tail.append(raw.decode("utf-8", "replace"))
                del self._stderr_tail[:-40]

        threading.Thread(target=read_stdout, daemon=True).start()
        threading.Thread(target=read_stderr, daemon=True).start()

        chunks: list[str] = []
        usage = Usage()
        session_id: str | None = None
        always_approve = False

        async def handle_server_request(msg: dict[str, Any]) -> None:
            nonlocal always_approve
            rid = msg.get("id")
            method = str(msg.get("method") or "")
            params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
            if method == "session/request_permission":
                options = params.get("options") if isinstance(params.get("options"), list) else []
                tc = params.get("toolCall") if isinstance(params.get("toolCall"), dict) else {}
                kind = str(tc.get("kind") or "").lower()
                title = str(tc.get("title") or kind or "ACP 工具请求")

                if permission == "full" or always_approve:
                    oid = _pick_permission_option(options, allow=True, always=True)
                    await self.respond(rid, {"outcome": {"outcome": "selected", "optionId": oid}} if oid else {"outcome": {"outcome": "cancelled"}})
                    return
                if kind in ("read", "search", "think", "fetch"):
                    oid = _pick_permission_option(options, allow=True)
                    await self.respond(rid, {"outcome": {"outcome": "selected", "optionId": oid}} if oid else {"outcome": {"outcome": "cancelled"}})
                    return
                if permission == "read_only":
                    oid = _pick_permission_option(options, allow=False)
                    await self.respond(rid, {"outcome": {"outcome": "selected", "optionId": oid}} if oid else {"outcome": {"outcome": "cancelled"}})
                    return
                if permission == "workspace" and kind in ("edit", "write", "create", "delete"):
                    oid = _pick_permission_option(options, allow=True)
                    await self.respond(rid, {"outcome": {"outcome": "selected", "optionId": oid}} if oid else {"outcome": {"outcome": "cancelled"}})
                    return

                # 其余写/命令操作走 Phynoma 人工审批卡
                if approve is not None:
                    tc_id = str(tc.get("toolCallId") or f"acp-perm-{rid}")
                    decision = await approve({
                        "step_id": step_id,
                        "tool_call_id": tc_id,
                        "kind": "command",
                        "command": title,
                        "cwd": str(self.workspace),
                    })
                    if decision == "always":
                        always_approve = True
                    allow = decision in ("approve", "always", "allow_prefix")
                    oid = _pick_permission_option(options, allow=allow, always=(decision == "always"))
                    await self.respond(rid, {"outcome": {"outcome": "selected", "optionId": oid}} if oid else {"outcome": {"outcome": "cancelled"}})
                else:
                    oid = _pick_permission_option(options, allow=False)
                    await self.respond(rid, {"outcome": {"outcome": "selected", "optionId": oid}} if oid else {"outcome": {"outcome": "cancelled"}})
            else:
                await self.respond_error(rid, -32601, f"Method not supported by Phynoma ACP client: {method}")

        async def handle_notification(msg: dict[str, Any]) -> None:
            method = str(msg.get("method") or "")
            if method != "session/update":
                return
            params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
            upd = params.get("update") if isinstance(params.get("update"), dict) else params
            utype = str(upd.get("sessionUpdate") or upd.get("type") or "")

            if utype in ("agent_message_chunk", "message_chunk"):
                content = upd.get("content")
                text = ""
                if isinstance(content, dict) and content.get("type") == "text":
                    text = str(content.get("text") or "")
                elif isinstance(content, str):
                    text = content
                elif isinstance(upd.get("text"), str):
                    text = upd["text"]
                if text:
                    chunks.append(text)
                    await emit("token", {"step_id": step_id, "role": role, "delta": text})
            elif utype in ("agent_thought_chunk", "thought_chunk"):
                content = upd.get("content")
                text = str(content.get("text") or "") if isinstance(content, dict) else str(upd.get("text") or "")
                if text:
                    await emit("reasoning", {"step_id": step_id, "role": role, "delta": text})
            elif utype in ("tool_call", "tool_call_update"):
                tid = str(upd.get("toolCallId") or upd.get("id") or "acp-tool")
                title = str(upd.get("title") or upd.get("kind") or "tool")
                raw_status = str(upd.get("status") or "in_progress").lower()
                status = (
                    "done" if raw_status in ("completed", "done")
                    else "error" if raw_status in ("failed", "error")
                    else "running"
                )
                kind = str(upd.get("kind") or "")
                mapped = {
                    "read": "read_file",
                    "edit": "edit_file",
                    "write": "write_file",
                    "delete": "delete_file",
                    "execute": "run_command",
                    "search": "search_files",
                }.get(kind, title)
                await emit("tool_call", {
                    "step_id": step_id,
                    "id": tid,
                    "tool": mapped,
                    "args": upd.get("rawInput") if isinstance(upd.get("rawInput"), dict) else {"title": title},
                    "status": status,
                    "preview": str(upd.get("rawOutput") or "")[-400:] if upd.get("rawOutput") else undefined_none(),
                })
                if status == "done" and kind in ("edit", "write", "delete", "execute"):
                    await emit("file_changed", {"path": "", "change": "modified"})

        async def pump() -> None:
            while True:
                line = await incoming.get()
                if line is None:
                    err = AcpError("ACP 代理进程提前退出" + (f"：{''.join(self._stderr_tail)[-500:].strip()}" if self._stderr_tail else ""))
                    for fut in list(self._pending.values()):
                        if not fut.done():
                            fut.set_exception(err)
                    return
                s = line.strip()
                if not s.startswith("{"):
                    continue
                try:
                    msg = json.loads(s)
                except ValueError:
                    continue
                if "method" in msg and "id" in msg:
                    asyncio.create_task(handle_server_request(msg))
                elif "method" in msg:
                    await handle_notification(msg)
                elif "id" in msg:
                    fut = self._pending.get(msg["id"])
                    if fut and not fut.done():
                        if "error" in msg and msg["error"] is not None:
                            err_obj = msg["error"]
                            emsg = err_obj.get("message") if isinstance(err_obj, dict) else str(err_obj)
                            fut.set_exception(AcpError(f"ACP 错误：{emsg}"))
                        else:
                            fut.set_result(msg.get("result"))

        pump_task = asyncio.create_task(pump())
        cancel_task: asyncio.Task | None = None
        if cancel is not None:
            async def _watch_cancel() -> None:
                await cancel.wait()
                if session_id:
                    try:
                        await self.notify("session/cancel", {"sessionId": session_id})
                    except Exception:
                        pass
                self.kill()
            cancel_task = asyncio.create_task(_watch_cancel())

        try:
            await self.request("initialize", {
                "protocolVersion": 1,
                "clientCapabilities": {},
                "clientInfo": {"name": "phynoma", "version": "0.3.0"},
            }, timeout=30.0)

            resumed = False
            if resume_session:
                try:
                    res = await self.request("session/resume", {
                        "sessionId": resume_session,
                        "cwd": str(self.workspace),
                        "mcpServers": [],
                    }, timeout=30.0)
                    session_id = str((res or {}).get("sessionId") or resume_session)
                    resumed = True
                except AcpError:
                    resumed = False

            if not resumed:
                res = await self.request("session/new", {
                    "cwd": str(self.workspace),
                    "mcpServers": [],
                }, timeout=30.0)
                session_id = str((res or {}).get("sessionId") or "")
                if not session_id:
                    raise AcpError("ACP 代理未返回 sessionId")

            prompt_res = await self.request("session/prompt", {
                "sessionId": session_id,
                "prompt": [{"type": "text", "text": prompt}],
            }, timeout=1800.0)

            if isinstance(prompt_res, dict):
                u = prompt_res.get("usage") or {}
                if isinstance(u, dict):
                    usage.prompt += int(u.get("inputTokens") or u.get("input_tokens") or 0)
                    usage.completion += int(u.get("outputTokens") or u.get("output_tokens") or 0)
                    usage.cached += int(u.get("cachedInputTokens") or u.get("cached_tokens") or 0)
        finally:
            if cancel_task and not cancel_task.done():
                cancel_task.cancel()
            self.kill()
            if not pump_task.done():
                pump_task.cancel()

        return EngineResult(
            content="".join(chunks).strip(),
            usage=usage,
            thread_id=session_id,
            engine=agent_label,
        )


def undefined_none() -> str:
    return ""
