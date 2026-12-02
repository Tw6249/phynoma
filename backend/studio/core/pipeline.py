"""编排内核：两段式状态机。

    deliberate(task) → ExecutionSpec      发散 ↔ 评审 循环 + 收敛
    execute(spec)    → 交付物              只看规格书（上下文隔离），可选工具与验收

两段之间就是人工审批的切口：暂停 = 保存规格书；恢复 = 用（可能被改过的）规格书调用 execute。
内核不碰数据库，所有可观测的东西都通过 emit(type, data) 发出。
"""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from pydantic import BaseModel, Field

from . import codex, roles
from .engines import acp as acp_engine
from .engines import claude as claude_engine
from .engines.base import EngineError, build_portable_handoff
from .engines.registry import EngineSettings, find_acp_agent
from .contracts import (
    ExecutionSpec,
    ExperimentPlan,
    ResearchVerdict,
    Role,
    RoleConfig,
    RunConfig,
    Verdict,
    Verification,
    verdict_passed,
)
from .gateway import CallResult, MagpieGateway, Usage
from .tools import ToolBox

Emit = Callable[[str, dict], Awaitable[None]]
FLUSH_CHARS = 16
FLUSH_SECONDS = 0.032
DEFAULT_CONTEXT_WINDOW = 128000
MICRO_COMPACT_RATIO = 0.55
AUTO_COMPACT_RATIO = 0.80
MICRO_COMPACT_KEEP_TOOLS = 6


class BudgetExceeded(Exception):
    pass


class Cancelled(Exception):
    pass


class SteerInterrupt(Exception):
    """主导者在中途插入纠偏指示，立即打断当前偏离的步骤并转向新方向。"""

    def __init__(self, step_id: str = "", partial: str = ""):
        super().__init__(step_id)
        self.step_id = step_id
        self.partial = partial


@dataclass
class RunContext:
    run_id: str
    gateway: MagpieGateway
    config: RunConfig
    emit: Emit
    cancel: asyncio.Event = field(default_factory=asyncio.Event)
    toolbox: ToolBox | None = None
    spent_usd: float = 0.0
    tokens: int = 0
    cost_unknown: bool = False
    step_counter: int = 0
    route_seq: int = 0
    seen_routes: set = field(default_factory=set)   # 已结束步骤的路由 id，防止把迟到的旧路由算到新步骤上
    picked: dict = field(default_factory=dict)      # step_id → 路由组实际命中的模型
    instructions: str = ""                          # 工作区的 AGENTS.md（项目约定）
    codex_thread: str | None = None                 # Codex 执行器的会话 id（续接用）
    claude_session: str | None = None               # Claude Code CLI 会话 id（续接用）
    acp_session: str | None = None                  # ACP 代理会话 id（续接用）
    previous_engine: str | None = None              # 上一轮实际使用的执行引擎标识（用于判断是否触发便携交接）
    engine_settings: EngineSettings | None = None   # Claude / ACP 引擎配置
    goal_criteria: str | None = None                # /goal 持续目标验收标准
    goal_met: bool = False                          # /goal 是否已在本轮达成
    steering: asyncio.Queue[str] | None = None      # 运行中途的用户纠偏消息队列
    steering_event: asyncio.Event = field(default_factory=asyncio.Event)  # 有新纠偏消息到达时立即唤醒
    moderator_notes: list[str] = field(default_factory=list)              # 本次运行累积的主导者插话纠偏
    converge_requested: bool = False                # 主导者是否要求提前收敛总结（/converge）
    images: list[dict] | None = None                # 用户附带的多模态图片
    route_session: str | None = None                # 并行分支隔离路由会话键；None 时复用 run_id
    parent: RunContext | None = None                # 并行分支指向父上下文，共享步骤编号与取消状态

    @property
    def session_key(self) -> str:
        return self.route_session or self.run_id

    def next_step(self, role: str) -> str:
        if self.parent is not None:
            return self.parent.next_step(role)
        self.step_counter += 1
        return f"{self.step_counter:02d}-{role}"

    def check(self) -> None:
        if self.parent is not None:
            self.parent.check()
        if self.cancel.is_set():
            raise Cancelled()
        if self.spent_usd >= self.config.budget_usd:
            raise BudgetExceeded()


@dataclass
class Deliberation:
    spec: ExecutionSpec
    draft: str
    verdict: Verdict
    passed: bool
    rounds: int


@dataclass
class Discussion:
    summary: str
    draft: str
    verdict: Verdict | None
    rounds: int
    early_converged: bool = False


@dataclass
class ResearchProposal:
    plan: ExperimentPlan
    draft: str
    verdict: Verdict
    passed: bool
    rounds: int


async def prime_route(ctx: RunContext) -> None:
    """续跑（审批后、补充意见重辩）时，把本会话已有的最新路由标记为旧路由。"""
    r = await ctx.gateway.route(ctx.session_key)
    if r:
        ctx.route_seq = int(r.get("seq") or 0)
        if r.get("route"):
            ctx.seen_routes.add(r["route"].get("id"))


# ---------- 单步调用 ----------

async def _watch_route(ctx: RunContext, step_id: str, role: str) -> None:
    """长轮询 /v1/magpie/route，在首个 token 之前报告路由组实际命中的模型（及容灾切换）。"""
    last = None
    while True:
        r = await ctx.gateway.route(ctx.session_key, after=ctx.route_seq, wait=30)
        if r is None:
            await asyncio.sleep(1)
            continue
        ctx.route_seq = max(ctx.route_seq, int(r.get("seq") or 0))
        route = r.get("route") or {}
        if route.get("id") in ctx.seen_routes:
            continue
        tries = route.get("tries") or []
        model = route.get("model") or (tries[-1].get("model") if tries else None)
        if model and model != last:
            last = model
            ctx.picked[step_id] = model
            await ctx.emit("route_resolved", {
                "step_id": step_id, "role": role, "asked": route.get("asked"), "picked": model,
                "group": route.get("group"),
                "tries": [{"model": t.get("model"), "status": t.get("status"), "ms": t.get("ms")} for t in tries]})


async def _begin(ctx: RunContext, role: Role, rnd: int | None, label: str,
                 rc_override: RoleConfig | None = None) -> tuple[str, Any, float, asyncio.Task]:
    ctx.check()
    rc = rc_override or ctx.config.lineup.for_role(role)
    step_id = ctx.next_step(role)
    await ctx.emit("step_start", {"step_id": step_id, "role": role, "round": rnd, "model": rc.model,
                                  "effort": rc.effort, "label": label})
    watcher = asyncio.create_task(_watch_route(ctx, step_id, role))
    return step_id, rc, time.monotonic(), watcher


async def _end(ctx: RunContext, step_id: str, role: str, rc, usage: Usage, t0: float,
               watcher: asyncio.Task, content: str | None = None, extra: dict | None = None) -> None:
    watcher.cancel()
    final = await ctx.gateway.route(ctx.session_key)
    actual = rc.model
    tries: list = []
    if final and final.get("route"):
        ctx.route_seq = max(ctx.route_seq, int(final.get("seq") or 0))
        ctx.seen_routes.add(final["route"].get("id"))
        actual = final["route"].get("model") or actual
        tries = final["route"].get("tries") or []
    cost = await ctx.gateway.cost(actual, usage)
    target = ctx.parent or ctx
    if cost is None:
        target.cost_unknown = True
        ctx.cost_unknown = True
    target.spent_usd += cost or 0.0
    target.tokens += usage.total
    if target is not ctx:
        ctx.spent_usd += cost or 0.0
        ctx.tokens += usage.total
    await ctx.emit("step_end", {
        "step_id": step_id, "role": role, "model": actual, "usage": usage.as_dict(),
        "cost_usd": cost, "ms": int((time.monotonic() - t0) * 1000), "fallbacks": max(len(tries) - 1, 0),
        "content": content, "run_cost_usd": target.spent_usd, **(extra or {})})


def _estimate_tokens(messages: list[dict]) -> int:
    total = 0
    for m in messages:
        c = m.get("content")
        if isinstance(c, str):
            total += max(len(c) // 3, 1)
        elif isinstance(c, list):
            for part in c:
                if part.get("type") == "text":
                    total += max(len(part.get("text") or "") // 3, 1)
                elif part.get("type") == "image_url":
                    total += 1000
        for tc in m.get("tool_calls") or []:
            fn = tc.get("function") or {}
            total += (len(fn.get("name") or "") + len(fn.get("arguments") or "")) // 3 + 12
        total += 6
    return total


def _micro_compact(messages: list[dict], keep_recent: int = MICRO_COMPACT_KEEP_TOOLS) -> int:
    """零成本微压缩：把较早的工具输出折叠成单行摘要，保留最近几次工具结果完整可读。"""
    tool_indices = [i for i, m in enumerate(messages) if m.get("role") == "tool"]
    if len(tool_indices) <= keep_recent:
        return 0
    collapsed = 0
    for idx in tool_indices[:-keep_recent]:
        content = messages[idx].get("content")
        if not isinstance(content, str) or len(content) <= 500 or content.startswith("[已折叠旧工具输出"):
            continue
        first_line = content.splitlines()[0][:140] if content.splitlines() else ""
        messages[idx] = {
            **messages[idx],
            "content": f"[已折叠旧工具输出（原长 {len(content)} 字符）：{first_line}]",
        }
        collapsed += 1
    return collapsed


async def _auto_compact(ctx: RunContext, step_id: str, rc: RoleConfig, messages: list[dict],
                        context_limit: int, force: bool = False) -> bool:
    """上下文治理：先尝试微压缩，超过高水位或手动 /compact 时由模型生成紧凑工作记忆摘要。"""
    before = _estimate_tokens(messages)
    if not force and before < int(context_limit * MICRO_COMPACT_RATIO):
        return False
    collapsed = _micro_compact(messages)
    after_micro = _estimate_tokens(messages)
    if not force and after_micro < int(context_limit * AUTO_COMPACT_RATIO):
        if collapsed:
            await ctx.emit("compaction", {"step_id": step_id, "kind": "micro",
                                          "before_tokens": before, "after_tokens": after_micro,
                                          "collapsed_messages": collapsed})
        return collapsed > 0
    if len(messages) <= 4:
        return False
    head = messages[:2]        # system + 原始用户任务
    keep = 2 if (force and len(messages) <= 6) else 4
    tail_keep = messages[-keep:]  # 最近几条工具/助手交互
    middle = messages[2:-keep]
    if not middle:
        return False
    transcript_parts: list[str] = []
    for m in middle:
        role_name = m.get("role", "")
        body = m.get("content") or ""
        if isinstance(body, list):
            body = " ".join(p.get("text", "") for p in body if p.get("type") == "text")
        if m.get("tool_calls"):
            calls = ", ".join(tc.get("function", {}).get("name", "") for tc in m["tool_calls"])
            body = f"[调用工具: {calls}] {body}"
        transcript_parts.append(f"{role_name}: {str(body)[:800]}")
    transcript = "\n".join(transcript_parts)[:24000]
    summary_text = ""
    complete_fn = getattr(ctx.gateway, "complete", None)
    if complete_fn is not None:
        try:
            sum_msgs = [
                {"role": "system", "content": "请把下面的智能体工作过程压缩成简洁的工作记忆（中文，不超过 1200 字），"
                                              "保留：1) 已读/已改的文件与关键发现 2) 已跑命令与报错 3) 当前进度与剩余待办。不要丢失具体路径和符号名。"},
                {"role": "user", "content": transcript},
            ]
            res = await complete_fn(rc.model, sum_msgs, session=ctx.run_id, max_tokens=1200)
            summary_text = (res.content or "").strip()
        except Exception:
            summary_text = ""
    if not summary_text:
        summary_text = "（自动规则压缩的工作记录）\n" + "\n".join(transcript_parts[-12:])
    messages[:] = [
        *head,
        {"role": "user", "content": f"## 已压缩的先前工作上下文\n{summary_text}\n\n请基于以上进度继续完成任务，不要重复已完成的工作。"},
        *tail_keep,
    ]
    after = _estimate_tokens(messages)
    await ctx.emit("compaction", {"step_id": step_id, "kind": "summary",
                                  "before_tokens": before, "after_tokens": after,
                                  "collapsed_messages": len(middle)})
    return True


async def _drain_steering(ctx: RunContext, step_id: str, msgs: list[dict]) -> tuple[bool, bool]:
    """非阻塞读取用户在中途发送的纠偏消息。返回 (是否有新指令注入, 是否请求立即压缩)。"""
    if ctx.steering is None:
        return False, False
    raw: list[str] = []
    while True:
        try:
            text = ctx.steering.get_nowait().strip()
        except asyncio.QueueEmpty:
            break
        if text:
            raw.append(text)
    ctx.steering_event.clear()
    injected = False
    force_compact = False
    for text in raw:
        if text.lower() == "/compact":
            force_compact = True
            await ctx.emit("steering", {"step_id": step_id, "message": "/compact（已请求压缩上下文）"})
            continue
        if text.lower() in ("/converge", "/总结"):
            ctx.converge_requested = True
            await ctx.emit("steering", {"step_id": step_id, "message": "提前收敛并总结共识", "kind": "converge"})
            continue
        ctx.moderator_notes.append(text)
        await ctx.emit("steering", {"step_id": step_id, "message": text, "kind": "moderator"})
        msgs.append({"role": "user", "content": f"## 用户在中途补充的新指示（请立即据此调整方向）\n{text}"})
        injected = True
    return injected, force_compact


async def _collect_steering(ctx: RunContext, step_id: str = "") -> tuple[list[str], bool]:
    """收集所有待处理的主导者插话并写入 ctx.moderator_notes，返回 (本次新指示列表, 是否请求提前收敛)。"""
    if ctx.steering is None:
        return [], ctx.converge_requested
    raw: list[str] = []
    while True:
        try:
            text = ctx.steering.get_nowait().strip()
        except asyncio.QueueEmpty:
            break
        if text:
            raw.append(text)
    ctx.steering_event.clear()
    notes: list[str] = []
    for text in raw:
        if text.lower() == "/compact":
            await ctx.emit("steering", {"step_id": step_id, "message": "/compact（已请求压缩上下文）"})
            continue
        if text.lower() in ("/converge", "/总结"):
            ctx.converge_requested = True
            await ctx.emit("steering", {"step_id": step_id, "message": "提前收敛并总结共识", "kind": "converge"})
            continue
        ctx.moderator_notes.append(text)
        notes.append(text)
        await ctx.emit("steering", {"step_id": step_id, "message": text, "kind": "moderator"})
    return notes, ctx.converge_requested


async def _await_or_steer(ctx: RunContext, coro, *, watch_steer: bool = True):
    """等待一个异步调用（如流式下一块或结构化输出），一旦主导者插话则立即打断并抛出 SteerInterrupt。"""
    if not watch_steer or ctx.steering is None:
        return await coro
    if ctx.steering_event.is_set():
        coro.close()
        raise SteerInterrupt()
    main_task = asyncio.ensure_future(coro)
    steer_task = asyncio.create_task(ctx.steering_event.wait())
    try:
        done, _ = await asyncio.wait({main_task, steer_task}, return_when=asyncio.FIRST_COMPLETED)
        if main_task in done:
            return main_task.result()
        main_task.cancel()
        try:
            await main_task
        except (asyncio.CancelledError, StopAsyncIteration):
            pass
        raise SteerInterrupt()
    except BaseException:
        if not main_task.done():
            main_task.cancel()
            try:
                await main_task
            except BaseException:
                pass
        raise
    finally:
        if not steer_task.done():
            steer_task.cancel()


async def _stream_step(ctx: RunContext, role: Role, messages: list[dict], rnd: int | None = None,
                       label: str = "", *, max_rounds_override: int | None = None,
                       rc_override: RoleConfig | None = None,
                       interrupt_on_steer: bool = False) -> str:
    """流式调用；该角色有工具时进入「调用工具 → 回填结果 → 再调用」的智能体循环。"""
    step_id, rc, t0, watcher = await _begin(ctx, role, rnd, label, rc_override=rc_override)
    usage = Usage()
    partial_cost = 0.0           # 本步已花费的估算，用于循环中途的预算检查
    full: list[str] = []
    buf: list[str] = []
    reasoning_full: list[str] = []
    reasoning_buf: list[str] = []
    last_flush = time.monotonic()
    last_r_flush = time.monotonic()

    async def flush() -> None:
        nonlocal last_flush
        if buf:
            await ctx.emit("token", {"step_id": step_id, "role": role, "delta": "".join(buf)})
            buf.clear()
        last_flush = time.monotonic()

    async def flush_reasoning() -> None:
        nonlocal last_r_flush
        if reasoning_buf:
            await ctx.emit("reasoning", {"step_id": step_id, "role": role, "delta": "".join(reasoning_buf)})
            reasoning_buf.clear()
        last_r_flush = time.monotonic()

    tools = await ctx.toolbox.specs(role) if ctx.toolbox else []
    max_rounds = (max_rounds_override if max_rounds_override is not None else ctx.config.max_tool_rounds) if tools else 0
    ctx_win_fn = getattr(ctx.gateway, "context_window", None)
    context_limit = (await ctx_win_fn(rc.model) if ctx_win_fn else None) or DEFAULT_CONTEXT_WINDOW
    msgs = list(messages)
    last_prompt_tokens = 0
    pending_compact = False
    steer_pivots = 0
    watch_steer = ctx.steering is not None
    try:
        tool_round = 0
        while tool_round <= max_rounds:
            last_round = tool_round >= max_rounds
            if interrupt_on_steer and ctx.steering_event.is_set():
                partial = "".join(full).strip()
                extra: dict[str, Any] = {"interrupted": True}
                if reasoning_full:
                    extra["reasoning"] = "".join(reasoning_full).strip()
                await _end(ctx, step_id, role, rc, usage, t0, watcher, content=partial, extra=extra)
                raise SteerInterrupt(step_id=step_id, partial=partial)
            _, fc = await _drain_steering(ctx, step_id, msgs) if not interrupt_on_steer else (False, False)
            force_compact = pending_compact or fc
            pending_compact = False
            if force_compact or last_prompt_tokens >= int(context_limit * MICRO_COMPACT_RATIO):
                await _auto_compact(ctx, step_id, rc, msgs, context_limit, force=force_compact)
            else:
                await _auto_compact(ctx, step_id, rc, msgs, context_limit, force=False)
            result: CallResult | None = None
            stream = ctx.gateway.stream(
                rc.model, msgs, session=ctx.session_key, effort=rc.effort, temperature=rc.temperature,
                tools=tools or None, tool_choice="none" if (tools and last_round) else None)
            aiter = stream.__aiter__()
            interrupted_stream = False
            turn_chunks: list[str] = []
            try:
                while True:
                    try:
                        kind, val = await _await_or_steer(ctx, aiter.__anext__(), watch_steer=watch_steer)
                    except StopAsyncIteration:
                        break
                    except SteerInterrupt:
                        interrupted_stream = True
                        break
                    if ctx.cancel.is_set():
                        raise Cancelled()
                    if kind == "reasoning":
                        reasoning_full.append(val)
                        reasoning_buf.append(val)
                        if sum(map(len, reasoning_buf)) >= FLUSH_CHARS or time.monotonic() - last_r_flush >= FLUSH_SECONDS:
                            await flush_reasoning()
                    elif kind == "delta":
                        if reasoning_buf:
                            await flush_reasoning()
                        turn_chunks.append(val)
                        full.append(val)
                        buf.append(val)
                        if sum(map(len, buf)) >= FLUSH_CHARS or time.monotonic() - last_flush >= FLUSH_SECONDS:
                            await flush()
                    elif kind in ("result", "done"):
                        result = val
            finally:
                if hasattr(stream, "aclose"):
                    try:
                        await stream.aclose()
                    except Exception:
                        pass
            await flush_reasoning()
            await flush()
            if interrupted_stream:
                partial = "".join(full).strip()
                if interrupt_on_steer:
                    extra_int: dict[str, Any] = {"interrupted": True}
                    if reasoning_full:
                        extra_int["reasoning"] = "".join(reasoning_full).strip()
                    await _end(ctx, step_id, role, rc, usage, t0, watcher, content=partial, extra=extra_int)
                    raise SteerInterrupt(step_id=step_id, partial=partial)
                partial_turn = "".join(turn_chunks).strip()
                if partial_turn:
                    msgs.append({"role": "assistant", "content": partial_turn})
                steered, fc_int = await _drain_steering(ctx, step_id, msgs)
                pending_compact = pending_compact or fc_int
                if steered and steer_pivots < 4:
                    steer_pivots += 1
                    if full and not full[-1].endswith("\n"):
                        full.append("\n\n")
                        buf.append("\n\n")
                    continue
                break
            assert result is not None
            usage.prompt += result.usage.prompt
            usage.completion += result.usage.completion
            usage.cached += result.usage.cached
            last_prompt_tokens = result.usage.prompt or last_prompt_tokens
            if not result.tool_calls or last_round:
                if interrupt_on_steer:
                    break
                # 如果模型刚结束这一轮时用户发来了纠偏消息，再续一轮处理纠偏
                steered, _ = await _drain_steering(ctx, step_id, msgs)
                if steered and steer_pivots < 4:
                    steer_pivots += 1
                    msgs.insert(-1, {"role": "assistant", "content": result.content or ""})
                    if not last_round:
                        tool_round += 1
                    continue
                break
            partial_cost += await ctx.gateway.cost(ctx.picked.get(step_id, rc.model), result.usage) or 0.0
            if ctx.spent_usd + partial_cost >= ctx.config.budget_usd:
                ctx.spent_usd += partial_cost
                ctx.tokens += usage.total
                raise BudgetExceeded()
            msgs.append({"role": "assistant", "content": result.content or None, "tool_calls": result.tool_calls})
            parsed_calls: list[tuple[dict, str, dict, bool]] = []
            for tc in result.tool_calls:
                name = tc["function"]["name"]
                try:
                    args = json.loads(tc["function"]["arguments"] or "{}")
                except ValueError:
                    args = {}
                ro = ctx.toolbox.is_read_only(name, args) if ctx.toolbox else False
                parsed_calls.append((tc, name, args, ro))

            async def run_one(tc: dict, name: str, args: dict) -> tuple[str, str]:
                if ctx.cancel.is_set():
                    raise Cancelled()
                base: dict[str, Any] = {"step_id": step_id, "id": tc["id"], "tool": name, "args": args}
                if isinstance(args.get("path"), str):
                    base["path"] = args["path"]
                await ctx.emit("tool_call", {**base, "status": "running"})
                res = await ctx.toolbox.call(name, args, role=role, step_id=step_id,  # type: ignore[union-attr]
                                             call_id=tc["id"])
                if res.path is not None:
                    base["path"] = res.path
                await ctx.emit("tool_call", {**base, "status": res.status, "preview": res.text[:400],
                                             "exit_code": res.exit_code})
                return tc["id"], res.text

            # 连续的只读工具调用并发执行，写文件/命令工具保持串行，同时严格保留 tool_call_id 顺序
            idx = 0
            while idx < len(parsed_calls):
                if ctx.cancel.is_set():
                    raise Cancelled()
                if parsed_calls[idx][3]:
                    batch: list[tuple[dict, str, dict]] = []
                    while idx < len(parsed_calls) and parsed_calls[idx][3]:
                        tc, name, args, _ = parsed_calls[idx]
                        batch.append((tc, name, args))
                        idx += 1
                    if len(batch) > 1:
                        results = await asyncio.gather(*(run_one(tc, name, args) for tc, name, args in batch))
                    else:
                        results = [await run_one(*batch[0])]
                    for tc_id, text in results:
                        msgs.append({"role": "tool", "tool_call_id": tc_id, "content": text})
                else:
                    tc, name, args, _ = parsed_calls[idx]
                    idx += 1
                    tc_id, text = await run_one(tc, name, args)
                    msgs.append({"role": "tool", "tool_call_id": tc_id, "content": text})

            if interrupt_on_steer and ctx.steering_event.is_set():
                partial = "".join(full).strip()
                extra_tool: dict[str, Any] = {"interrupted": True}
                if reasoning_full:
                    extra_tool["reasoning"] = "".join(reasoning_full).strip()
                await _end(ctx, step_id, role, rc, usage, t0, watcher, content=partial, extra=extra_tool)
                raise SteerInterrupt(step_id=step_id, partial=partial)
            _, fc_after = await _drain_steering(ctx, step_id, msgs) if not interrupt_on_steer else (False, False)
            pending_compact = pending_compact or fc_after
            if full and not full[-1].endswith("\n"):
                full.append("\n\n")
                buf.append("\n\n")
            tool_round += 1
    except SteerInterrupt:
        raise
    except BaseException:
        watcher.cancel()
        raise
    content = "".join(full).strip()
    extra = {"reasoning": "".join(reasoning_full).strip()} if reasoning_full else None
    await _end(ctx, step_id, role, rc, usage, t0, watcher, content=content, extra=extra)
    return content


CODEX_KIND = {"add": ("write_file", "added"), "update": ("edit_file", "modified"), "delete": ("delete_file", "deleted")}


async def _codex_step(ctx: RunContext, role: Role, prompt: str, label: str) -> str:
    """把这一步交给 Codex CLI：它自己读写文件、跑命令（在它的沙箱里），我们翻译事件、统计用量、记录改动。"""
    tb = ctx.toolbox
    if not tb or not tb.workspace:
        raise codex.CodexError("Codex 执行器需要先在左上角选择工作区（项目文件夹）")
    ws = tb.workspace
    step_id, rc, t0, watcher = await _begin(ctx, role, None, label)
    if tb.tracker and ctx.config.permission != "read_only":
        await asyncio.to_thread(tb.tracker.begin_snapshot)       # Codex 改哪些文件事先不知道：先拍整库快照
    proc = codex.CodexProcess(ws.root, prompt, model=rc.model, effort=rc.effort, permission=ctx.config.permission,
                              session=ctx.run_id, key=ctx.gateway.key, gateway_root=ctx.gateway.root,
                              resume_thread=ctx.codex_thread)
    usage = Usage()
    texts: list[str] = []
    try:
        async for ev in proc.events(ctx.cancel):
            t = ev.get("type")
            if t == "thread.started":
                ctx.codex_thread = ev.get("thread_id") or ctx.codex_thread
            elif t in ("item.started", "item.completed"):
                await _codex_item(ctx, step_id, role, ev["item"], t == "item.completed", ws.root, texts)
            elif t == "turn.completed":
                u = ev.get("usage") or {}
                usage.prompt += int(u.get("input_tokens") or 0)
                usage.cached += int(u.get("cached_input_tokens") or 0)
                usage.completion += int(u.get("output_tokens") or 0)
            elif t == "turn.failed":
                raise codex.CodexError(str((ev.get("error") or {}).get("message") or ev)[:800])
            elif t == "error":
                # 顶层 error 多是可恢复的提示（例如「Reconnecting... 1/5」），Codex 会自己重试；
                # 真正失败时会有 turn.failed 或非 0 退出码。这里只展示，不终止。
                await ctx.emit("tool_call", {"step_id": step_id, "id": f"notice-{len(texts)}-{time.monotonic()}",
                                             "tool": "codex", "args": {}, "status": "error",
                                             "preview": str(ev.get("message") or ev)[:400]})
        if ctx.cancel.is_set():
            raise Cancelled()
    except BaseException:
        watcher.cancel()
        proc.kill()
        raise
    content = "\n\n".join(texts).strip()
    await _end(ctx, step_id, role, rc, usage, t0, watcher, content=content,
               extra={"engine": "codex", "thread_id": ctx.codex_thread})
    return content


async def _codex_item(ctx: RunContext, step_id: str, role: str, item: dict, completed: bool, root, texts: list) -> None:
    kind = item.get("type")
    iid = item.get("id", "")
    if kind == "agent_message" and completed:
        text = (item.get("text") or "").strip()
        if text:
            texts.append(text)
            await ctx.emit("token", {"step_id": step_id, "role": role, "delta": text + "\n\n"})
    elif kind == "command_execution":
        args = {"command": codex.display_command(item.get("command") or "")}
        base = {"step_id": step_id, "id": iid, "tool": "run_command", "args": args}
        if not completed:
            await ctx.emit("tool_call", {**base, "status": "running"})
            return
        out = (item.get("aggregated_output") or "").replace("\r\n", "\n")
        if out:
            await ctx.emit("tool_output", {"step_id": step_id, "id": iid, "text": out[-20000:]})
        code = item.get("exit_code")
        await ctx.emit("tool_call", {**base, "status": "done" if code == 0 else "error", "exit_code": code,
                                     "preview": out[-400:]})
        await ctx.emit("file_changed", {"path": "", "change": "modified"})
    elif kind == "file_change":
        for i, ch in enumerate(item.get("changes") or []):
            tool, change = CODEX_KIND.get(ch.get("kind"), ("edit_file", "modified"))
            rel = codex.rel_path(ch.get("path", ""), root)
            status = "running" if not completed else ("done" if item.get("status") == "completed" else "error")
            await ctx.emit("tool_call", {"step_id": step_id, "id": f"{iid}:{i}", "tool": tool, "args": {"path": rel},
                                         "path": rel, "status": status})
            if completed and status == "done":
                await ctx.emit("file_changed", {"path": rel, "change": change})
    elif kind in ("mcp_tool_call", "web_search", "todo_list"):
        tool = {"web_search": "web_search", "todo_list": "plan"}.get(
            kind, f"{item.get('server', 'mcp')}.{item.get('tool', '')}")
        args = {k: v for k, v in item.items() if k in ("query", "arguments", "items")}
        await ctx.emit("tool_call", {"step_id": step_id, "id": iid, "tool": tool, "args": args,
                                     "status": "done" if completed else "running"})
    elif kind == "error" and completed:
        msg = item.get("message") or ""
        if "metadata" not in msg.lower():               # 模型元数据缺失的提示不打扰用户
            await ctx.emit("tool_call", {"step_id": step_id, "id": iid, "tool": "codex", "args": {},
                                         "status": "error", "preview": msg[:400]})


def _use_codex(ctx: RunContext) -> bool:
    return ctx.config.engine == "codex"


def _engine_key(cfg: RunConfig) -> str:
    if cfg.engine == "acp":
        aid = (cfg.engine_id or "").removeprefix("acp:").strip()
        return f"acp:{aid}" if aid else "acp"
    return cfg.engine


def _use_external_engine(ctx: RunContext) -> bool:
    return ctx.config.engine in ("codex", "claude", "acp")


def _external_engine_label(ctx: RunContext) -> str:
    if ctx.config.engine == "codex":
        return "Codex"
    if ctx.config.engine == "claude":
        return "Claude Code"
    if ctx.config.engine == "acp":
        ag = find_acp_agent(ctx.engine_settings or EngineSettings(), ctx.config.engine_id)
        return ag.name if ag else "ACP"
    return "内置"


async def _claude_step(ctx: RunContext, role: Role, prompt: str, label: str) -> str:
    """把步骤交给本机 Claude Code CLI，翻译流式事件、统计用量与改动快照。"""
    tb = ctx.toolbox
    if not tb or not tb.workspace:
        raise claude_engine.ClaudeCodeError("Claude Code 执行器需要先在左上角选择工作区（项目文件夹）")
    ws = tb.workspace
    step_id, rc, t0, watcher = await _begin(ctx, role, None, label)
    if tb.tracker and ctx.config.permission != "read_only":
        await asyncio.to_thread(tb.tracker.begin_snapshot)
    settings = ctx.engine_settings or EngineSettings()
    try:
        res = await claude_engine.run_claude_step(
            workspace=ws.root,
            prompt=prompt,
            model=rc.model,
            permission=ctx.config.permission,
            resume_session=ctx.claude_session,
            step_id=step_id,
            role=role,
            emit=ctx.emit,
            cancel=ctx.cancel,
            binary_override=settings.claude_binary or None,
            config_dir=settings.claude_config_dir or None,
            env_overrides=settings.claude_env or None,
            extra_args=settings.claude_extra_args or None,
        )
        if ctx.cancel.is_set():
            raise Cancelled()
    except BaseException:
        watcher.cancel()
        raise
    if res.thread_id:
        ctx.claude_session = res.thread_id
    watcher.cancel()
    target = ctx.parent or ctx
    cost = res.cost_usd
    if cost is None:
        cost = await ctx.gateway.cost(rc.model, res.usage)
    if cost is None:
        target.cost_unknown = True
        ctx.cost_unknown = True
    target.spent_usd += cost or 0.0
    target.tokens += res.usage.total
    if target is not ctx:
        ctx.spent_usd += cost or 0.0
        ctx.tokens += res.usage.total
    await ctx.emit("step_end", {
        "step_id": step_id, "role": role, "model": rc.model, "usage": res.usage.as_dict(),
        "cost_usd": cost, "ms": int((time.monotonic() - t0) * 1000), "fallbacks": 0,
        "content": res.content, "run_cost_usd": target.spent_usd,
        "engine": "claude", "thread_id": ctx.claude_session,
    })
    return res.content


async def _acp_step(ctx: RunContext, role: Role, prompt: str, label: str) -> str:
    """把步骤交给配置的本地 ACP（Agent Client Protocol）代理。"""
    tb = ctx.toolbox
    if not tb or not tb.workspace:
        raise acp_engine.AcpError("ACP 执行器需要先在左上角选择工作区（项目文件夹）")
    settings = ctx.engine_settings or EngineSettings()
    agent = find_acp_agent(settings, ctx.config.engine_id)
    if agent is None:
        raise acp_engine.AcpError("未找到可用的 ACP 代理配置，请先在设置中心 → 执行引擎中添加本地 ACP 命令")
    ws = tb.workspace
    step_id, rc, t0, watcher = await _begin(ctx, role, None, label)
    if tb.tracker and ctx.config.permission != "read_only":
        await asyncio.to_thread(tb.tracker.begin_snapshot)
    proc = acp_engine.AcpProcess(ws.root, agent.command, agent.args, agent.env)
    try:
        res = await proc.run_prompt(
            prompt=prompt,
            permission=ctx.config.permission,
            resume_session=ctx.acp_session,
            step_id=step_id,
            role=role,
            emit=ctx.emit,
            approve=tb.approve,
            cancel=ctx.cancel,
            agent_label=f"acp:{agent.id}",
        )
        if ctx.cancel.is_set():
            raise Cancelled()
    except BaseException:
        watcher.cancel()
        raise
    if res.thread_id:
        ctx.acp_session = res.thread_id
    watcher.cancel()
    target = ctx.parent or ctx
    cost = await ctx.gateway.cost(rc.model, res.usage)
    if cost is None:
        target.cost_unknown = True
        ctx.cost_unknown = True
    target.spent_usd += cost or 0.0
    target.tokens += res.usage.total
    if target is not ctx:
        ctx.spent_usd += cost or 0.0
        ctx.tokens += res.usage.total
    await ctx.emit("step_end", {
        "step_id": step_id, "role": role, "model": agent.name, "usage": res.usage.as_dict(),
        "cost_usd": cost, "ms": int((time.monotonic() - t0) * 1000), "fallbacks": 0,
        "content": res.content, "run_cost_usd": target.spent_usd,
        "engine": f"acp:{agent.id}", "thread_id": ctx.acp_session,
    })
    return res.content


async def _external_engine_step(ctx: RunContext, role: Role, prompt: str, label: str) -> str:
    if ctx.config.engine == "codex":
        return await _codex_step(ctx, role, prompt, label)
    if ctx.config.engine == "claude":
        return await _claude_step(ctx, role, prompt, label)
    if ctx.config.engine == "acp":
        return await _acp_step(ctx, role, prompt, label)
    raise EngineError(f"未知的外部执行引擎：{ctx.config.engine}")


async def _structured_step(ctx: RunContext, role: Role, messages: list[dict], schema: type[BaseModel],
                           rnd: int | None = None, label: str = "", *,
                           interrupt_on_steer: bool = False) -> tuple[Any, str]:
    step_id, rc, t0, watcher = await _begin(ctx, role, rnd, label)
    try:
        obj, res = await _await_or_steer(
            ctx,
            ctx.gateway.structured(rc.model, messages, schema, session=ctx.session_key, effort=rc.effort),
            watch_steer=interrupt_on_steer,
        )
    except SteerInterrupt:
        await _end(ctx, step_id, role, rc, Usage(), t0, watcher, extra={"interrupted": True})
        raise SteerInterrupt(step_id=step_id)
    except BaseException:
        watcher.cancel()
        raise
    await _end(ctx, step_id, role, rc, res.usage, t0, watcher, extra={"structured": obj.model_dump()})
    return obj, step_id


async def _tool_assisted_structured_step(ctx: RunContext, role: Role, messages: list[dict], schema: type[BaseModel],
                                         rnd: int | None = None, label: str = "",
                                         investigate_label: str = "", max_rounds: int = 6, *,
                                         interrupt_on_steer: bool = False) -> tuple[Any, str]:
    """当角色拥有工具（如 Critic 读代码核查、Verifier 亲自跑测试）时，先工具取证再输出强类型结构化结论。"""
    if ctx.toolbox and ctx.toolbox.names_for(role):
        findings = await _stream_step(ctx, role, messages, rnd, investigate_label or f"{label}（取证）",
                                      max_rounds_override=max_rounds, interrupt_on_steer=interrupt_on_steer)
        if findings:
            messages = [*messages, {"role": "assistant", "content": findings},
                        {"role": "user", "content": "请严格基于上面的工具核查/实测结果，输出最终结构化结论。"}]
    return await _structured_step(ctx, role, messages, schema, rnd, label, interrupt_on_steer=interrupt_on_steer)


async def run_subagent(ctx: RunContext, task: str, *, read_only: bool = True,
                       model: str | None = None, call_id: str = "") -> str:
    """动态派生一个隔离上下文的子智能体，共享预算与取消信号，返回聚焦结论。"""
    parent_tb = ctx.toolbox
    sub_tb = None
    if parent_tb is not None:
        sub_tb = ToolBox(
            ctx.gateway, ctx.run_id,
            web_search=parent_tb.search is not None,
            workspace=parent_tb.workspace,
            permission="read_only" if read_only else parent_tb.permission,
            tracker=parent_tb.tracker,
            emit=ctx.emit,
            approve=parent_tb.approve,
            cancel=ctx.cancel,
            policy=parent_tb.policy,
            on_allow_prefix=parent_tb.on_allow_prefix,
            hooks=parent_tb.hooks,
            mcp=parent_tb.mcp,
            spill_dir=parent_tb.spill_dir,
            allow_subagent_write=not read_only,
        )
    sub_ctx = RunContext(
        run_id=ctx.run_id, gateway=ctx.gateway, config=ctx.config, emit=ctx.emit,
        cancel=ctx.cancel, toolbox=sub_tb, spent_usd=ctx.spent_usd, tokens=ctx.tokens,
        cost_unknown=ctx.cost_unknown, step_counter=ctx.step_counter,
        route_seq=ctx.route_seq, seen_routes=ctx.seen_routes, picked=ctx.picked,
        instructions=ctx.instructions,
    )
    rc_override = RoleConfig(model=model, effort="low") if model else None
    hint = _hint(sub_ctx, "subagent")
    short_label = f"子智能体（{'只读' if read_only else '读写'}）"
    try:
        out = await _stream_step(
            sub_ctx, "subagent", roles.subagent_messages(task, hint, read_only=read_only),
            label=short_label, max_rounds_override=12, rc_override=rc_override,
        )
    finally:
        ctx.step_counter = max(ctx.step_counter, sub_ctx.step_counter)
        ctx.spent_usd = max(ctx.spent_usd, sub_ctx.spent_usd)
        ctx.tokens = max(ctx.tokens, sub_ctx.tokens)
        ctx.cost_unknown = ctx.cost_unknown or sub_ctx.cost_unknown
    return out or "（子智能体未产出文本结论）"


# ---------- 两段式管线 ----------

async def discuss(ctx: RunContext, task: str, history: list[dict], *,
                  user_comment: str | None = None,
                  on_draft: Callable[[str, Verdict | None], Awaitable[None]] | None = None) -> Discussion:
    """纯多轮研讨管线：发散 ⇄ 评议多轮充分讨论 → 汇总共识纪要。
    不注入执行类提示词，不生成 ExecutionSpec，不进入执行阶段；支持主导者随时插话纠偏或 /converge 提前收敛。
    """
    cfg = ctx.config
    explorer_hint = roles.discuss_tool_hint(ctx.toolbox.names_for("explorer")) if ctx.toolbox else ""
    critic_hint = roles.discuss_tool_hint(ctx.toolbox.names_for("critic")) if ctx.toolbox else ""
    draft: str | None = None
    verdict: Verdict | None = None
    rnd = 0
    max_r = cfg.max_rounds
    steer_extensions = 0

    def guidance() -> str | None:
        return roles.moderator_guidance(user_comment, ctx.moderator_notes)

    while True:
        while rnd < max_r and not ctx.converge_requested:
            await _collect_steering(ctx)
            if ctx.converge_requested and draft:
                break
            rnd += 1
            revising = draft is not None
            try:
                draft = await _stream_step(
                    ctx, "explorer",
                    roles.discuss_explorer_messages(task, history, draft, verdict, guidance(), explorer_hint,
                                                    images=ctx.images),
                    rnd, "回应与深化" if revising else "观点发散",
                    interrupt_on_steer=True,
                )
            except SteerInterrupt as si:
                if si.partial:
                    draft = si.partial
                verdict = None
                await _collect_steering(ctx, si.step_id)
                if ctx.converge_requested and draft:
                    break
                if steer_extensions < 3:
                    steer_extensions += 1
                    rnd -= 1
                continue

            new_notes, want_converge = await _collect_steering(ctx)
            if want_converge and draft:
                break
            if new_notes and steer_extensions < 3:
                steer_extensions += 1
                verdict = None
                rnd -= 1
                continue

            try:
                verdict, critic_step = await _tool_assisted_structured_step(
                    ctx, "critic",
                    roles.discuss_critic_messages(task, history, draft, guidance(), critic_hint),
                    Verdict, rnd, "评议与质疑", investigate_label="只读核查", max_rounds=4,
                    interrupt_on_steer=True,
                )
            except SteerInterrupt as si:
                await _collect_steering(ctx, si.step_id)
                if ctx.converge_requested:
                    break
                if rnd >= max_r and steer_extensions < 3:
                    steer_extensions += 1
                    max_r += 1
                continue

            passed = verdict_passed(verdict, cfg.pass_score)
            await ctx.emit("verdict", {"step_id": critic_step, "round": rnd,
                                       "score": verdict.score, "passed": passed,
                                       "issues": [i.model_dump() for i in verdict.issues],
                                       "strengths": verdict.strengths})
            if on_draft:
                await on_draft(draft, verdict)

            post_notes, want_converge = await _collect_steering(ctx, critic_step)
            if want_converge:
                break
            if post_notes:
                if rnd >= max_r and steer_extensions < 3:
                    steer_extensions += 1
                    max_r += 1
                continue
            full_consensus = passed and (cfg.max_rounds == 1 or rnd >= 2 or (verdict.score >= 9 and not verdict.issues))
            if full_consensus:
                break

        if not draft:
            draft = await _stream_step(
                ctx, "explorer",
                roles.discuss_explorer_messages(task, history, None, None, guidance(), explorer_hint,
                                                images=ctx.images),
                max(rnd, 1), "观点发散",
                interrupt_on_steer=False,
            )

        try:
            summary = await _stream_step(
                ctx, "converger",
                roles.discuss_synthesizer_messages(task, history, draft, verdict, guidance(),
                                                   rounds=max(rnd, 1), early_converged=ctx.converge_requested),
                None, "汇总讨论共识",
                interrupt_on_steer=True,
            )
            return Discussion(summary=summary, draft=draft, verdict=verdict,
                              rounds=max(rnd, 1), early_converged=ctx.converge_requested)
        except SteerInterrupt as si:
            await _collect_steering(ctx, si.step_id)
            if ctx.converge_requested or steer_extensions >= 3:
                summary = await _stream_step(
                    ctx, "converger",
                    roles.discuss_synthesizer_messages(task, history, draft, verdict, guidance(),
                                                       rounds=max(rnd, 1), early_converged=ctx.converge_requested),
                    None, "汇总讨论共识",
                    interrupt_on_steer=False,
                )
                return Discussion(summary=summary, draft=draft, verdict=verdict,
                                  rounds=max(rnd, 1), early_converged=ctx.converge_requested)
            steer_extensions += 1
            max_r = rnd + 1


async def deliberate(ctx: RunContext, task: str, history: list[dict], *, prior_draft: str | None = None,
                     prior_verdict: Verdict | None = None, user_comment: str | None = None,
                     on_draft: Callable[[str, Verdict | None], Awaitable[None]] | None = None) -> Deliberation:
    cfg = ctx.config
    draft, verdict, passed = prior_draft, prior_verdict, False
    task = task + roles.instructions_block(ctx.instructions)   # 发散、评审、收敛都要知道项目约定
    explorer_hint = ctx.toolbox.hint("explorer") if ctx.toolbox else ""
    critic_hint = ctx.toolbox.hint("critic") if ctx.toolbox else ""
    executor_tools = sorted(ctx.toolbox.names_for("executor")) if ctx.toolbox else []
    if _use_external_engine(ctx) and ctx.toolbox and ctx.toolbox.workspace:
        executor_tools = ["read_file", "edit_file", "run_command"]     # 外部引擎自带的能力
    rnd = 0
    max_r = cfg.max_rounds
    steer_extensions = 0

    def guidance() -> str | None:
        return roles.moderator_guidance(user_comment, ctx.moderator_notes)

    while True:
        while rnd < max_r and not ctx.converge_requested:
            await _collect_steering(ctx)
            if ctx.converge_requested and draft and verdict:
                break
            rnd += 1
            revising = draft is not None
            try:
                draft = await _stream_step(
                    ctx, "explorer",
                    roles.explorer_messages(task, history, draft, verdict, guidance(), explorer_hint, images=ctx.images),
                    rnd, "修订提案" if revising else "发散提案",
                    interrupt_on_steer=True,
                )
            except SteerInterrupt as si:
                if si.partial:
                    draft = si.partial
                verdict = None
                await _collect_steering(ctx, si.step_id)
                if steer_extensions < 3:
                    steer_extensions += 1
                    rnd -= 1
                continue

            new_notes, want_converge = await _collect_steering(ctx)
            if new_notes and not want_converge and steer_extensions < 3:
                steer_extensions += 1
                verdict = None
                rnd -= 1
                continue

            try:
                verdict, critic_step = await _tool_assisted_structured_step(
                    ctx, "critic",
                    roles.critic_messages(task, history, draft, guidance(), critic_hint),
                    Verdict, rnd, "评审", investigate_label="评审核查", max_rounds=6,
                    interrupt_on_steer=True,
                )
            except SteerInterrupt as si:
                await _collect_steering(ctx, si.step_id)
                if rnd >= max_r and steer_extensions < 3:
                    steer_extensions += 1
                    max_r += 1
                continue

            passed = verdict_passed(verdict, cfg.pass_score)
            await ctx.emit("verdict", {"step_id": critic_step, "round": rnd,
                                       "score": verdict.score, "passed": passed,
                                       "issues": [i.model_dump() for i in verdict.issues],
                                       "strengths": verdict.strengths})
            if on_draft:
                await on_draft(draft, verdict)

            post_notes, want_converge = await _collect_steering(ctx, critic_step)
            if want_converge:
                break
            if post_notes:
                if rnd >= max_r and steer_extensions < 3:
                    steer_extensions += 1
                    max_r += 1
                continue
            if passed:
                break

        assert draft is not None
        if verdict is None:
            verdict = Verdict(score=cfg.pass_score, issues=[], strengths=["按主导者指示直接收敛"])
            passed = True
        try:
            spec, _ = await _structured_step(
                ctx, "converger",
                roles.converger_messages(task, history, draft, verdict, passed, guidance(),
                                         executor_tools=executor_tools),
                ExecutionSpec, None, "收敛为规格书",
                interrupt_on_steer=True,
            )
        except SteerInterrupt as si:
            await _collect_steering(ctx, si.step_id)
            if steer_extensions < 3 and not ctx.converge_requested:
                steer_extensions += 1
                max_r = rnd + 1
                continue
            spec, _ = await _structured_step(
                ctx, "converger",
                roles.converger_messages(task, history, draft, verdict, passed, guidance(),
                                         executor_tools=executor_tools),
                ExecutionSpec, None, "收敛为规格书",
                interrupt_on_steer=False,
            )
        if not passed and not spec.unresolved_risks:
            # 代码兜底：强制收敛时风险清单绝不能为空
            spec.unresolved_risks = [f"[{i.severity}] {i.problem}" for i in verdict.issues
                                     if i.severity in ("blocking", "major")] or ["辩论未通过评审，结果可能不完整。"]
        await ctx.emit("spec_ready", {"spec": spec.model_dump(), "forced": not passed, "rounds": rnd})
        return Deliberation(spec=spec, draft=draft, verdict=verdict, passed=passed, rounds=rnd)


async def research_propose(
    ctx: RunContext,
    task: str,
    history: list[dict],
    ledger: list[dict],
    *,
    prior_draft: str | None = None,
    prior_verdict: Verdict | None = None,
    user_comment: str | None = None,
    on_draft: Callable[[str, Verdict | None], Awaitable[None]] | None = None,
) -> ResearchProposal:
    """科研探索前半段：第一性原理假说 ⇄ 红队证伪 → 最小可证伪对照实验设计。"""
    cfg = ctx.config
    has_workspace = bool(ctx.toolbox and ctx.toolbox.workspace)
    explorer_hint = ctx.toolbox.hint("explorer") if ctx.toolbox else ""
    critic_hint = ctx.toolbox.hint("critic") if ctx.toolbox else ""
    draft: str | None = prior_draft
    verdict: Verdict | None = prior_verdict
    passed = False
    rnd = 0
    max_r = cfg.max_rounds
    steer_extensions = 0

    def guidance() -> str | None:
        return roles.moderator_guidance(user_comment, ctx.moderator_notes)

    while True:
        while rnd < max_r and not ctx.converge_requested:
            await _collect_steering(ctx)
            if ctx.converge_requested and draft:
                break
            rnd += 1
            revising = draft is not None
            try:
                draft = await _stream_step(
                    ctx, "explorer",
                    roles.research_explorer_messages(
                        task, history, ledger, draft, verdict, guidance(), explorer_hint, images=ctx.images,
                    ),
                    rnd, "修订假说" if revising else "提出假说",
                    interrupt_on_steer=True,
                )
            except SteerInterrupt as si:
                if si.partial:
                    draft = si.partial
                verdict = None
                await _collect_steering(ctx, si.step_id)
                if ctx.converge_requested and draft:
                    break
                if steer_extensions < 3:
                    steer_extensions += 1
                    rnd -= 1
                continue

            new_notes, want_converge = await _collect_steering(ctx)
            if want_converge and draft:
                break
            if new_notes and steer_extensions < 3:
                steer_extensions += 1
                verdict = None
                rnd -= 1
                continue

            try:
                verdict, critic_step = await _tool_assisted_structured_step(
                    ctx, "critic",
                    roles.research_critic_messages(task, history, ledger, draft, guidance(), critic_hint),
                    Verdict, rnd, "红队证伪", investigate_label="实验与文献核查", max_rounds=6,
                    interrupt_on_steer=True,
                )
            except SteerInterrupt as si:
                await _collect_steering(ctx, si.step_id)
                if ctx.converge_requested:
                    break
                if rnd >= max_r and steer_extensions < 3:
                    steer_extensions += 1
                    max_r += 1
                continue

            passed = verdict_passed(verdict, cfg.pass_score)
            await ctx.emit("verdict", {"step_id": critic_step, "round": rnd,
                                       "score": verdict.score, "passed": passed,
                                       "issues": [i.model_dump() for i in verdict.issues],
                                       "strengths": verdict.strengths})
            if on_draft:
                await on_draft(draft, verdict)

            post_notes, want_converge = await _collect_steering(ctx, critic_step)
            if want_converge:
                break
            if post_notes:
                if rnd >= max_r and steer_extensions < 3:
                    steer_extensions += 1
                    max_r += 1
                continue
            if passed:
                break

        assert draft is not None
        if verdict is None:
            verdict = Verdict(score=cfg.pass_score, issues=[], strengths=["按主导者指示直接收敛为实验方案"])
            passed = True
        try:
            plan, _ = await _structured_step(
                ctx, "converger",
                roles.research_designer_messages(
                    task, history, ledger, draft, verdict, passed, guidance(), has_workspace=has_workspace,
                ),
                ExperimentPlan, None, "设计最小对照实验",
                interrupt_on_steer=True,
            )
        except SteerInterrupt as si:
            await _collect_steering(ctx, si.step_id)
            if steer_extensions < 3 and not ctx.converge_requested:
                steer_extensions += 1
                max_r = rnd + 1
                continue
            plan, _ = await _structured_step(
                ctx, "converger",
                roles.research_designer_messages(
                    task, history, ledger, draft, verdict, passed, guidance(), has_workspace=has_workspace,
                ),
                ExperimentPlan, None, "设计最小对照实验",
                interrupt_on_steer=False,
            )
        if not passed and not plan.assumptions:
            plan.assumptions = [f"[{i.severity}] {i.problem}" for i in verdict.issues
                                if i.severity in ("blocking", "major")] or ["假说辩论未完全通过红队证伪，实证时须重点核查。"]
        await ctx.emit("experiment_plan", {"plan": plan.model_dump(), "forced": not passed, "rounds": rnd})
        return ResearchProposal(plan=plan, draft=draft, verdict=verdict, passed=passed, rounds=rnd)


async def research_execute_and_judge(ctx: RunContext, plan: ExperimentPlan) -> tuple[str, ResearchVerdict]:
    """科研探索后半段：运行公平对照实验 → 实证裁决官代码审计与复核 → 生成结构化裁决与研究报告。"""
    if _use_external_engine(ctx):
        eng_label = _external_engine_label(ctx)
        raw_output = await _external_engine_step(
            ctx, "executor", roles.codex_experiment_prompt(plan), f"运行对照实验（{eng_label}）",
        )
    else:
        hint = _hint(ctx, "executor")
        raw_output = await _stream_step(
            ctx, "executor", roles.research_executor_messages(plan, hint), label="运行对照实验",
        )
    verifier_hint = _hint(ctx, "verifier")
    rv, judge_step = await _tool_assisted_structured_step(
        ctx, "verifier", roles.research_judge_messages(plan, raw_output, verifier_hint),
        ResearchVerdict, label="实证裁决", investigate_label="审计代码与复核数据", max_rounds=8,
    )
    await ctx.emit("research_verdict", {
        "step_id": judge_step,
        "plan_title": plan.title,
        "verdict": rv.model_dump(),
    })
    report = roles.research_report_markdown(plan, rv, raw_output)
    return report, rv


async def plan_spec(ctx: RunContext, task: str, history: list[dict], *,
                    user_comment: str | None = None) -> ExecutionSpec:
    """轻量 Plan Mode：单智能体只读调研后直接产出可执行规格书，跳过笨重的四角色辩论。"""
    task_with_rules = task + roles.instructions_block(ctx.instructions)
    planner_hint = ctx.toolbox.hint("planner") if ctx.toolbox else ""
    executor_tools = sorted(ctx.toolbox.names_for("executor")) if ctx.toolbox else []
    if _use_external_engine(ctx) and ctx.toolbox and ctx.toolbox.workspace:
        executor_tools = ["read_file", "edit_file", "run_command"]
    plan_draft = await _stream_step(
        ctx, "planner",
        roles.planner_messages(task_with_rules, history, planner_hint, executor_tools,
                               user_comment=user_comment, images=ctx.images),
        label="只读调研与规划",
    )
    placeholder = Verdict(score=10, issues=[], strengths=["轻量规划模式直接调研生成"])
    spec, _ = await _structured_step(
        ctx, "converger",
        roles.converger_messages(task_with_rules, history, plan_draft, placeholder, True,
                                 user_comment, executor_tools=executor_tools),
        ExecutionSpec, None, "生成执行计划",
    )
    await ctx.emit("spec_ready", {"spec": spec.model_dump(), "forced": False, "rounds": 1})
    return spec


def _hint(ctx: RunContext, role: str) -> str:
    """工具说明 + 项目约定（AGENTS.md）。"""
    hint = ctx.toolbox.hint(role) if ctx.toolbox else ""
    return hint + roles.instructions_block(ctx.instructions) if hint else hint


async def execute(ctx: RunContext, spec: ExecutionSpec) -> str:
    if _use_external_engine(ctx):
        eng_label = _external_engine_label(ctx)
        output = await _external_engine_step(ctx, "executor", roles.codex_spec_prompt(spec), f"执行（{eng_label}）")
    else:
        hint = _hint(ctx, "executor")
        output = await _stream_step(ctx, "executor", roles.executor_messages(spec, hint), label="执行")
    if ctx.config.verify and spec.acceptance_criteria:
        verifier_hint = ctx.toolbox.hint("verifier") if ctx.toolbox else ""
        for attempt in (1, 2):
            v, _ = await _tool_assisted_structured_step(
                ctx, "verifier", roles.verifier_messages(spec, output, verifier_hint),
                Verification, label="验收", investigate_label="实测验收", max_rounds=8)
            gaps = [f"{c.criterion}：{c.note}" for c in v.checks if not c.met]
            await ctx.emit("verification", {"attempt": attempt, "passed": not gaps,
                                            "checks": [c.model_dump() for c in v.checks]})
            if not gaps or attempt == 2:
                break
            if _use_external_engine(ctx):          # 续接同一个外部引擎会话返工，它记得自己刚才做了什么
                eng_label = _external_engine_label(ctx)
                output = await _external_engine_step(ctx, "executor", roles.codex_rework_prompt(gaps), f"按验收意见返工（{eng_label}）")
            else:
                output = await _stream_step(ctx, "executor", roles.executor_messages(spec, hint, output, gaps),
                                            label="按验收意见返工")
    return output


class GoalCheck(BaseModel):
    met: bool = Field(description="当前交付物与工作区状态是否已满足持续目标的全部验收条件")
    reason: str = Field(description="已满足的证据，或尚未满足的具体差距")
    next_instruction: str = Field(default="", description="未满足时，下一步应该直接执行的修正指令；已满足时留空")


async def direct(ctx: RunContext, task: str, history: list[dict]) -> str:
    cur_engine = _engine_key(ctx.config)
    switched = bool(ctx.previous_engine and ctx.previous_engine != cur_engine and history)
    budget = (ctx.engine_settings.handoff_token_budget if ctx.engine_settings else 16000)

    async def _run_once(prompt_text: str, run_history: list[dict], *, round_idx: int = 1) -> str:
        if _use_external_engine(ctx):
            has_native_session = (
                (ctx.config.engine == "codex" and bool(ctx.codex_thread))
                or (ctx.config.engine == "claude" and bool(ctx.claude_session))
                or (ctx.config.engine == "acp" and bool(ctx.acp_session))
            )
            if has_native_session and not (switched and round_idx == 1):
                ext_prompt = prompt_text
            elif switched and round_idx == 1:
                handoff = build_portable_handoff(
                    run_history,
                    source_engine=ctx.previous_engine,
                    target_engine=cur_engine,
                    token_budget=budget,
                )
                await ctx.emit("engine_handoff", {
                    "from_engine": ctx.previous_engine,
                    "to_engine": cur_engine,
                    "turns": len(run_history),
                })
                ext_prompt = handoff + prompt_text
            else:
                ext_prompt = (roles.format_history(run_history) + prompt_text) if run_history else prompt_text
            eng_label = _external_engine_label(ctx)
            suffix = f" · 目标第 {round_idx} 轮" if round_idx > 1 else ""
            return await _external_engine_step(ctx, "direct", ext_prompt, f"智能体（{eng_label}{suffix}）")

        hint = _hint(ctx, "direct")
        eff_task = prompt_text
        eff_history = run_history
        if switched and round_idx == 1 and run_history:
            handoff = build_portable_handoff(
                run_history,
                source_engine=ctx.previous_engine,
                target_engine=cur_engine,
                token_budget=budget,
            )
            await ctx.emit("engine_handoff", {
                "from_engine": ctx.previous_engine,
                "to_engine": cur_engine,
                "turns": len(run_history),
            })
            eff_task = handoff + prompt_text
            eff_history = []
        base_label = "智能体" if hint else "直答"
        label = f"{base_label} · 目标第 {round_idx} 轮" if round_idx > 1 else base_label
        return await _stream_step(ctx, "direct", roles.direct_messages(eff_task, eff_history, hint, images=ctx.images), label=label)

    # 无 /goal 时保持原有单轮路径，零额外开销
    if not ctx.goal_criteria:
        return await _run_once(task, history, round_idx=1)

    max_goal_iters = 5
    goal_text = ctx.goal_criteria.strip()
    cur_prompt = f"{task}\n\n## 持续目标验收标准（/goal）\n{goal_text}\n请主动验证是否满足上述目标。"
    output = ""
    working_history = list(history)
    for it in range(1, max_goal_iters + 1):
        ctx.check()
        await ctx.emit("goal_progress", {"iteration": it, "max_iterations": max_goal_iters, "goal": goal_text, "status": "running"})
        output = await _run_once(cur_prompt, working_history, round_idx=it)
        check_msgs = [
            {
                "role": "system",
                "content": (
                    "你是持续目标（/goal）核验器。判断智能体最新输出是否已经明确满足目标验收标准。"
                    "如果输出中仍有失败测试、未完成步骤或待办项，请判 met=false 并给出下一步聚焦指令。"
                ),
            },
            {
                "role": "user",
                "content": f"## 目标标准\n{goal_text}\n\n## 第 {it} 轮最新交付\n{output[-8000:]}",
            },
        ]
        try:
            verdict, _ = await _structured_step(ctx, "verifier", check_msgs, GoalCheck, it, f"目标核验（第 {it} 轮）")
        except Exception:
            await ctx.emit("goal_progress", {"iteration": it, "max_iterations": max_goal_iters, "goal": goal_text, "status": "stopped"})
            break
        await ctx.emit("goal_progress", {
            "iteration": it,
            "max_iterations": max_goal_iters,
            "goal": goal_text,
            "status": "met" if verdict.met else ("max_reached" if it >= max_goal_iters else "continuing"),
            "reason": verdict.reason,
        })
        if verdict.met:
            ctx.goal_met = True
            break
        if it >= max_goal_iters:
            break
        working_history = [*working_history, {"user": cur_prompt, "assistant": output}]
        cur_prompt = (
            f"持续目标尚未达成：{verdict.reason}\n\n"
            f"下一步指令：{verdict.next_instruction or '请继续修复并验证直到完全满足目标。'}\n\n"
            f"目标标准：{goal_text}"
        )
    return output
