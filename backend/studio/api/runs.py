"""运行管理器：在后台任务里驱动管线，事件先落库再通知订阅者。"""
from __future__ import annotations

import asyncio
import logging
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, AsyncIterator

from ..core import pipeline, roles
from ..core.contracts import ExecutionSpec, ExperimentPlan, RunConfig, Verdict
from ..core.engines.registry import load_engine_settings
from ..core.gateway import MagpieGateway
from ..core.policy import CommandPolicy, DEFAULT_ALLOW_PREFIXES
from ..core.tools import ToolBox
from ..modes import ModeRegistry, ModeRequest, ModeRuntime, ResumeRequest, default_registry
from ..store.db import TERMINAL, Store
from ..workspace.changes import ChangeTracker
from ..workspace.fs import PathError, Workspace

log = logging.getLogger("studio.runs")
STREAM_END_TYPES = ("done", "await_approval")


class RunManager:
    def __init__(
        self,
        store: Store,
        gateway: MagpieGateway,
        snapshots_dir: Path,
        *,
        modes: ModeRegistry | None = None,
    ):
        self.store = store
        self.gateway = gateway
        self.snapshots_dir = snapshots_dir
        self.modes = modes or default_registry()
        self.tasks: dict[str, asyncio.Task] = {}
        self.cancels: dict[str, asyncio.Event] = {}
        self.signals: dict[str, asyncio.Event] = {}
        self._subs: dict[str, set[asyncio.Queue[dict | None]]] = {}
        self.approvals: dict[str, tuple[str, asyncio.Future]] = {}   # approval_id → (run_id, future)
        self.questions: dict[str, tuple[str, asyncio.Future]] = {}   # question_id → (run_id, future)
        self.steerings: dict[str, asyncio.Queue[str]] = {}           # run_id → 运行中纠偏队列
        self.run_images: dict[str, list[dict]] = {}                  # run_id → 多模态图片附件
        self.steer_events: dict[str, asyncio.Event] = {}             # run_id → 立即唤醒流式/结构化步骤的信号

    # ---------- 命令权限规则 ----------

    def command_policy(self) -> CommandPolicy:
        raw = self.store.get_setting("command_rules")
        if raw is None:
            return CommandPolicy(allow=[], deny=[])
        return CommandPolicy.from_dict(raw)

    def save_command_policy(self, policy: CommandPolicy) -> dict[str, list[str]]:
        data = policy.to_dict()
        self.store.set_setting("command_rules", data)
        return data

    def add_allow_prefix(self, prefix: str) -> None:
        policy = self.command_policy()
        policy.add_allow(prefix)
        self.save_command_policy(policy)

    # ---------- 工作区与改动 ----------

    def workspace_of(self, rid: str) -> Workspace | None:
        run = self.store.get_run(rid)
        conv = self.store.get_conversation(run["conversation_id"]) if run else None
        if not conv or not conv.get("workspace"):
            return None
        try:
            return Workspace(conv["workspace"])
        except PathError:
            return None

    def tracker(self, rid: str, workspace: Workspace | None = None) -> ChangeTracker:
        return ChangeTracker(self.snapshots_dir, rid, workspace)

    def changes(self, rid: str, with_content: bool = True) -> list[dict]:
        return self.tracker(rid).changes(with_content)

    def revert(self, rid: str) -> list[str]:
        if self.active(rid):
            raise ValueError("运行还在进行，不能撤销")
        return self.tracker(rid).revert()

    def revert_file(self, rid: str, rel: str) -> bool:
        if self.active(rid):
            raise ValueError("运行还在进行，不能撤销")
        return self.tracker(rid).revert_file(rel)

    def rewind(self, cid: str, run_id: str) -> dict:
        """将对话与工作区代码同步回退到 run_id 执行前的检查点（倒序撤销改动并删除该轮及后续轮次）。"""
        runs = self.store.runs_of(cid)
        for r in runs:
            if self.active(r["id"]):
                raise ValueError("当前会话还有运行正在进行，请先停止再回退")
        idx = next((i for i, r in enumerate(runs) if r["id"] == run_id), -1)
        if idx < 0:
            raise KeyError(run_id)
        first_target = runs[idx]
        target_runs = runs[idx:]
        reverted_files: list[str] = []
        for r in reversed(target_runs):
            try:
                reverted_files.extend(self.tracker(r["id"]).revert())
            except OSError:
                log.exception("rewind revert failed for %s", r["id"])
        removed_ids = [r["id"] for r in target_runs]
        self.store.delete_runs(removed_ids)
        for rid in removed_ids:
            shutil.rmtree(self.snapshots_dir / rid, ignore_errors=True)
        self.store.touch_conversation(cid)
        return {
            "removed_runs": removed_ids,
            "reverted_files": sorted(set(reverted_files)),
            "restored_message": first_target.get("message") or "",
            "restored_attachments": first_target.get("attachments") or [],
        }

    def fork(
        self,
        cid: str,
        run_id: str,
        *,
        include_run: bool = True,
        workspace: str | None = None,
        title: str | None = None,
    ) -> dict:
        """从指定轮次创建分支会话，复制截止该轮（或之前）的对话与快照视图。"""
        runs = self.store.runs_of(cid)
        target = next((r for r in runs if r["id"] == run_id), None)
        if target is None:
            raise KeyError(run_id)
        new_conv, id_pairs = self.store.fork_conversation(
            cid, run_id, include_run=include_run, workspace=workspace, title=title,
        )
        for old_rid, new_rid in id_pairs:
            src_snap = self.snapshots_dir / old_rid
            if src_snap.is_dir():
                try:
                    shutil.copytree(src_snap, self.snapshots_dir / new_rid, dirs_exist_ok=True)
                except OSError:
                    log.exception("fork snapshot copy failed for %s -> %s", old_rid, new_rid)
        return {
            "conversation": new_conv,
            "copied_runs": len(id_pairs),
            "seed_message": "" if include_run else (target.get("message") or ""),
        }

    # ---------- 工具审批 ----------

    async def request_approval(self, rid: str, data: dict) -> str:
        run_row = self.store.get_run(rid)
        if run_row:
            self._wake_if_snoozed(run_row["conversation_id"])
        aid = f"ap-{uuid.uuid4().hex[:10]}"
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self.approvals[aid] = (rid, fut)
        await self.emit(rid, "approval_request", {**data, "approval_id": aid})
        cancel = self.cancels.get(rid)
        waits = {fut} | ({asyncio.ensure_future(cancel.wait())} if cancel else set())
        try:
            await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
        except asyncio.CancelledError:
            cur_task = asyncio.current_task()
            if cur_task is not None:
                cur_task.uncancel()
            await self.emit(rid, "approval_resolved", {"approval_id": aid, "decision": "deny"})
            raise pipeline.Cancelled()
        finally:
            for w in waits:
                if w is not fut and not w.done():
                    w.cancel()
            self.approvals.pop(aid, None)
        decision = fut.result() if fut.done() else "deny"
        await self.emit(rid, "approval_resolved", {"approval_id": aid, "decision": decision})
        return decision

    def resolve_approval(self, rid: str, aid: str, decision: str) -> None:
        item = self.approvals.get(aid)
        if not item or item[0] != rid:
            raise KeyError(aid)
        if decision not in ("approve", "deny", "always", "allow_prefix"):
            raise ValueError(f"无效的决定：{decision}")
        if not item[1].done():
            item[1].set_result(decision)

    # ---------- 主动澄清提问 & 运行中纠偏 ----------

    async def request_question(self, rid: str, data: dict) -> str:
        run_row = self.store.get_run(rid)
        if run_row:
            self._wake_if_snoozed(run_row["conversation_id"])
        qid = f"q-{uuid.uuid4().hex[:10]}"
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self.questions[qid] = (rid, fut)
        await self.emit(rid, "question_request", {**data, "question_id": qid})
        cancel = self.cancels.get(rid)
        waits = {fut} | ({asyncio.ensure_future(cancel.wait())} if cancel else set())
        try:
            await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
        except asyncio.CancelledError:
            cur_task = asyncio.current_task()
            if cur_task is not None:
                cur_task.uncancel()
            await self.emit(rid, "question_resolved", {"question_id": qid, "answer": "（已取消）"})
            raise pipeline.Cancelled()
        finally:
            for w in waits:
                if w is not fut and not w.done():
                    w.cancel()
            self.questions.pop(qid, None)
        answer = fut.result() if fut.done() else "（已取消）"
        await self.emit(rid, "question_resolved", {"question_id": qid, "answer": answer})
        return answer

    def answer_question(self, rid: str, qid: str, answer: str) -> None:
        item = self.questions.get(qid)
        if not item or item[0] != rid:
            raise KeyError(qid)
        if not item[1].done():
            item[1].set_result(answer.strip() or "（无补充）")

    def steer(self, rid: str, message: str) -> None:
        if not self.active(rid):
            raise ValueError("运行当前未在进行中，无法中途纠偏")
        q = self.steerings.setdefault(rid, asyncio.Queue())
        q.put_nowait(message)
        if message.strip().lower() != "/compact":
            self.steer_events.setdefault(rid, asyncio.Event()).set()

    # ---------- 事件 ----------

    def _signal(self, rid: str) -> asyncio.Event:
        return self.signals.setdefault(rid, asyncio.Event())

    def _emit_sync(self, rid: str, type_: str, data: dict) -> None:
        rec = self.store.append_event_record(rid, type_, data)
        subs = self._subs.get(rid)
        if subs:
            for q in list(subs):
                q.put_nowait(rec)
        ev = self.signals.pop(rid, None)
        if ev:
            ev.set()

    @staticmethod
    def _scope_key(conv: dict | None) -> str:
        if not conv:
            return ""
        ws_path = conv.get("workspace")
        if ws_path:
            try:
                return str(Path(ws_path).resolve())
            except OSError:
                return str(ws_path)
        return str(conv["id"])

    async def emit(self, rid: str, type_: str, data: dict) -> None:
        self._emit_sync(rid, type_, data)

    def active(self, rid: str) -> bool:
        t = self.tasks.get(rid)
        return bool(t and not t.done())

    def active_run_of(self, cid: str) -> str | None:
        for rid in list(self.tasks.keys()):
            if not self.active(rid):
                continue
            r = self.store.get_run(rid)
            if r and r.get("conversation_id") == cid:
                return rid
        return None

    def has_active_run_in_workspace(self, root: Path) -> bool:
        """检查给定工作区目录上是否有正在执行的运行（Shared Checkout Guard，防止运行中切换分支）。"""
        try:
            target = root.resolve()
        except OSError:
            target = root
        for rid in list(self.tasks.keys()):
            if not self.active(rid):
                continue
            ws = self.workspace_of(rid)
            if ws is not None and ws.root == target:
                return True
        return False

    def _wake_if_snoozed(self, cid: str) -> None:
        conv = self.store.get_conversation(cid)
        if conv and conv.get("lifecycle_state") == "snoozed":
            self.store.set_conversation_lifecycle(cid, "active")

    def _format_referenced_threads(self, message: str, current_cid: str) -> str:
        """解析消息中引用的 `@thread:<id>`（支持跨线程按需带入摘要上下文）。"""
        refs = list(dict.fromkeys(re.findall(r"@thread:([a-zA-Z0-9_-]{6,32})", message)))[:4]
        if not refs:
            return ""
        blocks: list[str] = []
        for ref_id in refs:
            if ref_id == current_cid:
                continue
            c = self.store.get_conversation(ref_id)
            if not c:
                continue
            runs = [r for r in self.store.runs_of(ref_id) if r.get("status") == "completed"][-3:]
            lines = [f"### 引用会话：{c['title']}（ID: {ref_id}）"]
            for r in runs:
                u = (r.get("message") or "").strip()[:400]
                a = (r.get("final_output") or "").strip()[:1200]
                lines.append(f"- **提问**：{u}\n- **结论**：{a}")
                if r.get("summary"):
                    lines.append(f"- **操作记录**：{r['summary'][:500]}")
            blocks.append("\n".join(lines))
        if not blocks:
            return ""
        return "\n\n## 用户引用的其他会话上下文\n\n" + "\n\n".join(blocks)

    def _side_chat_parent_context(self, conv: dict | None) -> str:
        """如果当前是侧边提问（Side Chat），把父线程最近几轮浓缩为只读参考背景。"""
        if not conv or not conv.get("side_parent_id"):
            return ""
        parent_id = str(conv["side_parent_id"])
        parent = self.store.get_conversation(parent_id)
        if not parent:
            return ""
        runs = [r for r in self.store.runs_of(parent_id) if r.get("status") == "completed"][-4:]
        if not runs:
            return ""
        parts = [f"## 主线程参考上下文（侧边提问，标题：{parent['title']}）"]
        for i, r in enumerate(runs, 1):
            u = (r.get("message") or "").strip()[:500]
            a = (r.get("final_output") or "").strip()[:1500]
            parts.append(f"### 主线程第 {i} 轮\n**用户**：{u}\n**回答**：{a}")
            if r.get("summary"):
                parts.append(f"**操作**：{r['summary'][:500]}")
        return "\n\n".join(parts) + "\n\n"

    def drain_next_queued(self, cid: str) -> dict | None:
        """若当前会话已空闲且存在排队消息，自动出队启动下一轮。"""
        if self.active_run_of(cid):
            return None
        conv = self.store.get_conversation(cid)
        if not conv or conv.get("lifecycle_state") == "archived":
            return None
        item = self.store.pop_next_queued(cid)
        if not item:
            return None
        cfg = RunConfig.model_validate(item["config"])
        return self.start(
            cid,
            item["message"],
            cfg,
            item.get("attachments") or [],
            images=item.get("images") or [],
        )

    async def stream(self, rid: str, after: int = 0) -> AsyncIterator[dict | None]:
        """产出事件；None 表示心跳。实时事件直接经内存队列零轮询推送，历史事件一次性从库里补齐。"""
        last = after
        q: asyncio.Queue[dict | None] = asyncio.Queue()
        subs = self._subs.setdefault(rid, set())
        subs.add(q)
        try:
            evs = self.store.events(rid, last)
            for e in evs:
                last = e["seq"]
                yield e
            if evs and evs[-1]["type"] in STREAM_END_TYPES and not self.active(rid):
                return
            if not evs and not self.active(rid):
                run = self.store.get_run(rid)
                if not run or run["status"] in TERMINAL or run["status"] == "awaiting_approval":
                    return
            while True:
                try:
                    item = await asyncio.wait_for(q.get(), timeout=15)
                except asyncio.TimeoutError:
                    if not self.active(rid):
                        run = self.store.get_run(rid)
                        if not run or run["status"] in TERMINAL or run["status"] == "awaiting_approval":
                            return
                    yield None
                    continue
                if item is None:
                    tail = self.store.events(rid, last)
                    for e in tail:
                        last = e["seq"]
                        yield e
                    if not self.active(rid):
                        return
                    continue
                if item["seq"] <= last:
                    continue
                last = item["seq"]
                yield item
                if item["type"] in STREAM_END_TYPES:
                    return
        finally:
            subs.discard(q)
            if not subs:
                self._subs.pop(rid, None)

    # ---------- 生命周期 ----------

    def recover(self) -> None:
        """服务重启时仍标记为 running 的运行已无人驱动：标记失败并补发 done。"""
        for run in self.store.orphaned_runs():
            rid = run["id"]
            self.store.append_event(rid, "error", {"message": "服务重启，运行被中断。"})
            self.store.append_event(rid, "done", {"status": "failed", "error": "服务重启，运行被中断。",
                                                  "cost_usd": run["cost_usd"], "tokens": run["tokens"]})
            self.store.update_run(rid, status="failed", error="服务重启，运行被中断。")

    def start(self, conversation_id: str, message: str, config: RunConfig,
              attachments: list[str] | None = None, images: list[dict] | None = None) -> dict:
        self.modes.require(config.mode)
        conv = self.store.get_conversation(conversation_id)
        if conv:
            state = conv.get("lifecycle_state") or "active"
            if state == "archived":
                raise ValueError("该会话已归档，请先取消归档后再发送消息")
            if state in ("settled", "snoozed"):
                self.store.set_conversation_lifecycle(conversation_id, "active")
        run = self.store.create_run(conversation_id, message, config.model_dump(), attachments)
        if images:
            self.run_images[run["id"]] = images
        try:
            ChangeTracker.gc(self.snapshots_dir, keep=50)
        except OSError:
            pass
        self._spawn(run["id"], "start")
        return run

    def approve(
        self,
        rid: str,
        spec: ExecutionSpec | None = None,
        *,
        experiment_plan: ExperimentPlan | None = None,
        record_only: bool = False,
        artifact: dict[str, Any] | None = None,
        action: str | None = None,
    ) -> None:
        run = self._require(rid, "awaiting_approval")
        cfg_mode = (run.get("config") or {}).get("mode", "collab")
        mode = self.modes.require(cfg_mode)
        mode_state = run.get("mode_state") or {}
        artifact_kind = mode_state.get("artifact_kind") or (
            mode.spec.artifact_kinds[0] if mode.spec.artifact_kinds else "execution_spec"
        )
        provided: dict[str, Any] | None = None
        if artifact is not None:
            provided = artifact
        elif experiment_plan is not None:
            provided = experiment_plan.model_dump()
        elif spec is not None:
            provided = spec.model_dump()
        final_data = provided if provided is not None else run["spec"]
        edited = provided is not None and final_data != run["spec"]
        resolved_action = action or ("record_only" if record_only else "execute")
        self.store.update_run(rid, spec=final_data, status="running")
        if resolved_action != "record_only":
            ev_payload: dict[str, Any] = {
                "edited": edited,
                "action": resolved_action,
                "artifact": {"kind": artifact_kind, "data": final_data},
            }
            if artifact_kind == "experiment_plan":
                ev_payload["experiment_plan"] = final_data
            else:
                ev_payload["spec"] = final_data
            self._emit_sync(rid, "spec_approved", ev_payload)
        self._spawn(
            rid,
            "resume",
            resume_kind="approve",
            action=resolved_action,
            edited_artifact=final_data,
        )

    def revise(self, rid: str, comment: str) -> None:
        run = self._require(rid, "awaiting_approval")
        self.store.update_run(rid, status="running")
        self._spawn(rid, "resume", resume_kind="revise", comment=comment)

    async def cancel(self, rid: str) -> None:
        run = self.store.get_run(rid)
        if not run:
            raise KeyError(rid)
        if self.active(rid):
            ev = self.cancels.get(rid)
            already = bool(ev and ev.is_set())
            if ev:
                ev.set()                     # 唤醒等待中的命令审批/提问/子进程
            task = self.tasks.get(rid)
            if task and not task.done() and not already:
                task.cancel()                # 立即打断阻塞中的 HTTP 流式等待或结构化模型调用
        elif run["status"] in ("running", "awaiting_approval"):
            self.store.update_run(rid, status="cancelled")
            await self.emit(rid, "done", {"status": "cancelled", "cost_usd": run["cost_usd"],
                                          "tokens": run["tokens"]})

    async def shutdown(self) -> None:
        for ev in self.cancels.values():
            ev.set()
        for task in list(self.tasks.values()):
            if not task.done():
                task.cancel()
        if self.tasks:
            await asyncio.wait(list(self.tasks.values()), timeout=5)

    def _require(self, rid: str, status: str) -> dict:
        run = self.store.get_run(rid)
        if not run:
            raise KeyError(rid)
        if run["status"] != status or self.active(rid):
            raise ValueError(f"运行当前状态为 {run['status']}，不能执行该操作")
        return run

    def _spawn(self, rid: str, phase: str, **kw) -> None:
        self.cancels[rid] = asyncio.Event()
        self.tasks[rid] = asyncio.create_task(self._drive(rid, phase, **kw), name=f"{rid}:{phase}")

    # ---------- 驱动 ----------

    async def _drive(
        self,
        rid: str,
        phase: str,
        *,
        resume_kind: str | None = None,
        action: str = "execute",
        edited_artifact: dict[str, Any] | None = None,
        comment: str | None = None,
    ) -> None:
        run = self.store.get_run(rid)
        assert run
        cfg = RunConfig.model_validate(run["config"])
        mode = self.modes.require(cfg.mode)
        caps = mode.spec.capabilities

        async def emit(t: str, d: dict) -> None:
            await self.emit(rid, t, d)

        ws = self.workspace_of(rid)

        async def approve(data: dict) -> str:
            return await self.request_approval(rid, data)

        async def ask(data: dict) -> str:
            return await self.request_question(rid, data)

        steering_q = self.steerings.setdefault(rid, asyncio.Queue())
        steer_ev = self.steer_events.setdefault(rid, asyncio.Event())
        effective_perm = caps.forced_permission or cfg.permission
        toolbox = ToolBox(
            self.gateway, rid, web_search="web_search" in cfg.tools, workspace=ws,
            permission=effective_perm,
            tracker=(self.tracker(rid, ws) if ws else None) if caps.tracks_file_changes else None,
            emit=emit, approve=approve, cancel=self.cancels[rid],
            policy=self.command_policy(), on_allow_prefix=self.add_allow_prefix,
            spill_dir=self.snapshots_dir / rid / "outputs",
            ask=ask if caps.allow_ask_user else None,
        )
        ctx = pipeline.RunContext(run_id=rid, gateway=self.gateway, config=cfg, emit=emit,
                                  cancel=self.cancels[rid], toolbox=toolbox,
                                  spent_usd=run["cost_usd"], tokens=run["tokens"],
                                  cost_unknown=run["cost_unknown"], step_counter=self.store.step_count(rid),
                                  steering=steering_q, steering_event=steer_ev,
                                  images=self.run_images.get(rid))

        async def delegate(sub_task: str, read_only: bool, model: str | None, call_id: str) -> str:
            return await pipeline.run_subagent(ctx, sub_task, read_only=read_only, model=model, call_id=call_id)

        if caps.allow_delegate:
            toolbox.delegate_fn = delegate
        t0 = time.monotonic()

        def persist(**extra) -> None:
            self.store.update_run(rid, cost_usd=ctx.spent_usd, tokens=ctx.tokens, cost_unknown=int(ctx.cost_unknown),
                                  steps=ctx.step_counter,
                                  active_ms=run["active_ms"] + int((time.monotonic() - t0) * 1000), **extra)

        def totals() -> dict:
            out = {"cost_usd": ctx.spent_usd, "tokens": ctx.tokens, "cost_unknown": ctx.cost_unknown,
                   "active_ms": run["active_ms"] + int((time.monotonic() - t0) * 1000)}
            if ws:
                try:
                    out["changes"] = self.changes(rid, with_content=False)
                except OSError:
                    out["changes"] = []
            return out

        # 用户 @ 引用的文件：内容附在任务后面（每次阶段开始时重新读取，拿到的是最新内容）
        conv_init = self.store.get_conversation(run["conversation_id"])
        task = run["message"]
        if ws and run.get("attachments"):
            files = []
            for rel in run["attachments"]:
                try:
                    files.append((rel, ws.read_text(rel).text))
                except (OSError, UnicodeError, PathError):
                    files.append((rel, None))
            task += roles.attachments_block(files)
        task += self._format_referenced_threads(run["message"], run["conversation_id"])
        if conv_init and conv_init.get("side_parent_id"):
            task = self._side_chat_parent_context(conv_init) + task

        if ws and caps.load_instructions:
            ctx.instructions = roles.load_instructions(ws.root)
        ctx.engine_settings = load_engine_settings(self.store)
        if conv_init and conv_init.get("goal_status") == "active" and conv_init.get("goal_text"):
            ctx.goal_criteria = str(conv_init["goal_text"])

        cur_engine_key = pipeline._engine_key(cfg)
        if phase == "start":
            prev_eng = self.store.last_engine_state(rid)
            if prev_eng:
                ctx.previous_engine = prev_eng.get("engine")
                if caps.resumes_codex_thread and prev_eng.get("engine") == cur_engine_key:
                    if cfg.engine == "codex":
                        ctx.codex_thread = prev_eng.get("codex_thread")
                    elif cfg.engine == "claude":
                        ctx.claude_session = prev_eng.get("claude_session")
                    elif cfg.engine == "acp":
                        ctx.acp_session = prev_eng.get("acp_session")
                elif cfg.engine == "codex" and caps.resumes_codex_thread and prev_eng.get("codex_thread") and not prev_eng.get("engine"):
                    ctx.codex_thread = prev_eng.get("codex_thread")
        elif run.get("engine_state"):
            es = run["engine_state"] or {}
            ctx.codex_thread = es.get("codex_thread")
            ctx.claude_session = es.get("claude_session")
            ctx.acp_session = es.get("acp_session")
        plain_persist = persist

        async def finish(**extra) -> None:
            """阶段结束：合并整库快照里发现的改动（命令或外部引擎造成的），记录操作摘要，再落库。"""
            adopted: list[str] = []
            if toolbox.tracker:
                try:
                    adopted = await asyncio.to_thread(toolbox.tracker.end_snapshot)
                except OSError:
                    log.exception("snapshot diff failed for %s", rid)
            if adopted:
                await self.emit(rid, "file_changed", {"path": "", "change": "modified"})
            changes = self.changes(rid, with_content=False) if ws else []
            summary = roles.action_summary(self.store.events(rid), changes)
            if summary:
                extra["summary"] = summary
            eng_state: dict[str, Any] = {}
            if ctx.codex_thread:
                eng_state["codex_thread"] = ctx.codex_thread
            if ctx.claude_session:
                eng_state["claude_session"] = ctx.claude_session
            if ctx.acp_session:
                eng_state["acp_session"] = ctx.acp_session
            if eng_state:
                extra["engine_state"] = eng_state
            plain_persist(**extra)

        try:
            if not (phase == "resume" and resume_kind == "approve" and action == "record_only"):
                await pipeline.prime_route(ctx)
            history = self.store.history_before(rid, cfg.history_turns)
            conv = self.store.get_conversation(run["conversation_id"])
            scope_key = self._scope_key(conv) or run["conversation_id"]

            async def save_draft(draft: str, verdict: Verdict | None) -> None:
                self.store.update_run(rid, draft=draft, verdict=verdict.model_dump() if verdict else None)

            async def save_spec(data: dict[str, Any]) -> None:
                self.store.update_run(rid, spec=data)

            rt = ModeRuntime(
                ctx=ctx,
                scope_key=scope_key,
                conversation_id=run["conversation_id"],
                store=self.store,
                on_save_draft=save_draft,
                on_save_spec=save_spec,
            )
            if phase == "start":
                outcome = await mode.start(
                    rt,
                    ModeRequest(
                        task=task,
                        history=history,
                        scope_key=scope_key,
                        conversation_id=run["conversation_id"],
                        has_workspace=bool(ws),
                    ),
                )
            else:
                outcome = await mode.resume(
                    rt,
                    ResumeRequest(
                        kind="revise" if resume_kind == "revise" else "approve",
                        action=action,
                        edited_artifact=edited_artifact,
                        comment=comment,
                        checkpoint=run.get("mode_state") or {},
                        stored_spec=run.get("spec"),
                        stored_draft=run.get("draft"),
                        stored_verdict=run.get("verdict"),
                        task=task,
                        history=history,
                        scope_key=scope_key,
                        conversation_id=run["conversation_id"],
                        has_workspace=bool(ws),
                    ),
                )

            if outcome.status == "awaiting_approval":
                checkpoint = dict(outcome.checkpoint)
                approval_payload: dict[str, Any] = {
                    "forced": bool(outcome.artifact.forced) if outcome.artifact else False,
                    **totals(),
                }
                if outcome.artifact is not None:
                    checkpoint["artifact_kind"] = outcome.artifact.kind
                    approval_payload["artifact"] = outcome.artifact.model_dump()
                    if outcome.artifact.kind == "experiment_plan":
                        approval_payload["experiment_plan"] = outcome.artifact.data
                    else:
                        approval_payload["spec"] = outcome.artifact.data
                await finish(status="awaiting_approval", mode_state=checkpoint)
                await self.emit(rid, "await_approval", approval_payload)
                return

            output = outcome.output
            if outcome.checkpoint:
                self.store.update_run(rid, mode_state=outcome.checkpoint)
            if ctx.goal_met and ctx.goal_criteria:
                self.store.set_conversation_goal(run["conversation_id"], ctx.goal_criteria, "completed")
            await finish(status="completed", final_output=output)
            self.store.touch_conversation(run["conversation_id"])
            completed_ok = True
            await self.emit(rid, "done", {"status": "completed", "final_output": output, **totals()})
        except (pipeline.Cancelled, asyncio.CancelledError):
            completed_ok = False
            cur_task = asyncio.current_task()
            if cur_task is not None:
                cur_task.uncancel()
            await finish(status="cancelled")
            await self.emit(rid, "done", {"status": "cancelled", **totals()})
        except pipeline.BudgetExceeded:
            completed_ok = False
            self._wake_if_snoozed(run["conversation_id"])
            msg = f"已达到单次预算上限 ${cfg.budget_usd:.2f}（已花费 ${ctx.spent_usd:.4f}），运行已停止。"
            await finish(status="failed", error=msg)
            await self.emit(rid, "budget_exceeded", {"spent_usd": ctx.spent_usd, "limit_usd": cfg.budget_usd})
            await self.emit(rid, "done", {"status": "failed", "error": msg, **totals()})
        except Exception as e:  # noqa: BLE001
            completed_ok = False
            self._wake_if_snoozed(run["conversation_id"])
            log.exception("run %s failed", rid)
            msg = f"{type(e).__name__}: {e}"
            await finish(status="failed", error=msg)
            await self.emit(rid, "error", {"message": msg})
            await self.emit(rid, "done", {"status": "failed", "error": msg, **totals()})
        finally:
            await toolbox.aclose()
            self.tasks.pop(rid, None)
            self.cancels.pop(rid, None)
            self.steerings.pop(rid, None)
            self.steer_events.pop(rid, None)
            for q in list(self._subs.get(rid, ())):
                q.put_nowait(None)
            cur = self.store.get_run(rid)
            if not cur or cur["status"] in TERMINAL:
                self.run_images.pop(rid, None)
            if ev := self.signals.pop(rid, None):   # 让订阅者立刻发现任务已结束
                ev.set()
            if locals().get("completed_ok"):
                try:
                    self.drain_next_queued(run["conversation_id"])
                except Exception:
                    log.exception("drain queued message failed for %s", run["conversation_id"])
