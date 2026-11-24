"""用户在右侧「终端」标签里直接执行的命令：每条命令一个进程，输出缓存在内存里供 SSE 订阅。"""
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
    chunks: list[str] = field(default_factory=list)
    size: int = 0
    exit: dict | None = None
    signal: asyncio.Event = field(default_factory=asyncio.Event)
    created: float = field(default_factory=time.time)


class TerminalManager:
    def __init__(self) -> None:
        self.terms: dict[str, Term] = {}

    def start(self, ws: Workspace, command: str) -> str:
        tid = f"t-{uuid.uuid4().hex[:10]}"

        async def on_output(text: str) -> None:
            if term.size < MAX_OUTPUT:
                term.chunks.append(text)
                term.size += len(text)
                self._notify(term)

        term = Term(id=tid, command=command, proc=Process(command, ws.root, on_output))
        self.terms[tid] = term
        asyncio.create_task(self._run(term))
        for old in sorted(self.terms.values(), key=lambda t: t.created)[:-KEEP]:
            if old.exit is not None:
                self.terms.pop(old.id, None)
        return tid

    async def _run(self, term: Term) -> None:
        try:
            res = await term.proc.run(timeout=3600)
            term.exit = {"code": res.exit_code, "ms": res.ms, "killed": res.killed}
        except Exception as e:  # noqa: BLE001
            term.chunks.append(f"\n启动失败：{e}\n")
            term.exit = {"code": None, "ms": 0, "killed": False}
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
