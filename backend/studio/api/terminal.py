"""用户在右侧「终端」标签或项目动作脚本里执行的命令：每条命令一个进程，输出缓存在内存供 SSE 订阅。"""
from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import AsyncIterator

from ..workspace.fs import Workspace
from ..workspace.proc import Process

KEEP = 50                # 最多保留最近 50 条命令的输出
MAX_OUTPUT = 2_000_000   # 单条命令最多缓存 2MB 输出


@dataclass
class Term:
    id: str
    command: str
    proc: Process
    workspace_id: str = ""
    conversation_id: str | None = None
    script_id: str | None = None
    script_name: str | None = None
    stop_on_settle: bool = False
    chunks: list[str] = field(default_factory=list)
    size: int = 0
    exit: dict | None = None
    signal: asyncio.Event = field(default_factory=asyncio.Event)
    done_event: asyncio.Event = field(default_factory=asyncio.Event)
    created: float = field(default_factory=time.time)


class TerminalManager:
    def __init__(self) -> None:
        self.terms: dict[str, Term] = {}

    def start(
        self,
        ws: Workspace,
        command: str,
        *,
        workspace_id: str = "",
        conversation_id: str | None = None,
        script_id: str | None = None,
        script_name: str | None = None,
        stop_on_settle: bool = False,
    ) -> str:
        tid = f"t-{uuid.uuid4().hex[:10]}"

        async def on_output(text: str) -> None:
            if term.size < MAX_OUTPUT:
                term.chunks.append(text)
                term.size += len(text)
                self._notify(term)

        term = Term(
            id=tid,
            command=command,
            proc=Process(command, ws.root, on_output),
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            script_id=script_id,
            script_name=script_name,
            stop_on_settle=stop_on_settle,
        )
        self.terms[tid] = term
        asyncio.create_task(self._run(term))
        for old in sorted(self.terms.values(), key=lambda t: t.created)[:-KEEP]:
            if old.exit is not None:
                self.terms.pop(old.id, None)
        return tid

    async def wait(self, tid: str, timeout: float = 120.0) -> dict | None:
        term = self.terms.get(tid)
        if not term:
            return None
        try:
            await asyncio.wait_for(term.done_event.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            pass
        return term.exit

    def stop_for_settle(self, *, workspace_id: str | None = None, conversation_id: str | None = None) -> list[str]:
        """当线程标记为 Settle 时，停止关联的 `stopOnSettle: true` 后台脚本进程。"""
        stopped: list[str] = []
        for term in list(self.terms.values()):
            if term.exit is not None or not term.stop_on_settle:
                continue
            matched = (
                (conversation_id and term.conversation_id == conversation_id)
                or (workspace_id and term.workspace_id == workspace_id and not term.conversation_id)
            )
            if matched:
                term.proc.kill()
                stopped.append(term.id)
        return stopped

    def list_running(self, workspace_id: str | None = None) -> list[dict]:
        out: list[dict] = []
        for term in sorted(self.terms.values(), key=lambda t: t.created, reverse=True):
            if term.exit is not None:
                continue
            if workspace_id and term.workspace_id != workspace_id:
                continue
            out.append({
                "id": term.id,
                "command": term.command,
                "script_id": term.script_id,
                "script_name": term.script_name,
                "workspace_id": term.workspace_id,
                "conversation_id": term.conversation_id,
                "stop_on_settle": term.stop_on_settle,
                "created": term.created,
            })
        return out

    async def _run(self, term: Term) -> None:
        try:
            res = await term.proc.run(timeout=3600)
            term.exit = {"code": res.exit_code, "ms": res.ms, "killed": res.killed}
        except Exception as e:  # noqa: BLE001
            term.chunks.append(f"\n启动失败：{e}\n")
            term.exit = {"code": None, "ms": 0, "killed": False}
        term.done_event.set()
        self._notify(term)

    def _notify(self, term: Term) -> None:
        term.signal.set()
        term.signal = asyncio.Event()

    def kill(self, tid: str) -> None:
        term = self.terms.get(tid)
        if not term:
            raise KeyError(tid)
        term.proc.kill()

    async def stream(self, tid: str) -> AsyncIterator[tuple[str, dict] | None]:
        term = self.terms.get(tid)
        if not term:
            raise KeyError(tid)
        sent = 0
        while True:
            waiter = term.signal
            while sent < len(term.chunks):
                yield "output", {"text": term.chunks[sent].replace("\r\n", "\n")}
                sent += 1
            if term.exit is not None and sent >= len(term.chunks):
                yield "exit", term.exit
                return
            try:
                await asyncio.wait_for(waiter.wait(), timeout=15)
            except asyncio.TimeoutError:
                yield None
