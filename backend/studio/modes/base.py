"""模式插件基类与运行时内核门面（ModeRuntime）。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Literal

from pydantic import BaseModel, Field

from ..core import pipeline
from ..core.contracts import Role, RoleConfig, Verdict
from .spec import ApprovalActionSpec, ModeSpec


class ArtifactEnvelope(BaseModel):
    """审批闸门或阶段交付的结构化产物封装。"""
    kind: str                                        # "execution_spec" | "experiment_plan" | ...
    title: str = ""
    data: dict[str, Any]
    editable: bool = True
    forced: bool = False
    actions: list[ApprovalActionSpec] = Field(default_factory=list)


class ModeRequest(BaseModel):
    task: str
    history: list[dict[str, Any]] = Field(default_factory=list)
    scope_key: str = ""
    conversation_id: str = ""
    has_workspace: bool = False


class ResumeRequest(BaseModel):
    kind: Literal["approve", "revise"]
    action: str = "execute"
    edited_artifact: dict[str, Any] | None = None
    comment: str | None = None
    checkpoint: dict[str, Any] = Field(default_factory=dict)
    stored_spec: dict[str, Any] | None = None
    stored_draft: str | None = None
    stored_verdict: dict[str, Any] | None = None
    task: str = ""
    history: list[dict[str, Any]] = Field(default_factory=list)
    scope_key: str = ""
    conversation_id: str = ""
    has_workspace: bool = False


class ModeOutcome(BaseModel):
    status: Literal["completed", "awaiting_approval"]
    output: str = ""
    artifact: ArtifactEnvelope | None = None
    checkpoint: dict[str, Any] = Field(default_factory=dict)


class RecordsHandle:
    """模式作用域内的通用结构化记录句柄（底层落入 SQLite mode_records 表）。"""

    def __init__(self, store: Any | None, namespace: str, scope_key: str,
                 conversation_id: str, run_id: str, emit: pipeline.Emit):
        self._store = store
        self.namespace = namespace
        self.scope_key = scope_key
        self.conversation_id = conversation_id
        self.run_id = run_id
        self._emit = emit

    def list(self, *, kind: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        if self._store is None:
            return []
        return self._store.list_mode_records(self.namespace, self.scope_key, kind=kind, limit=limit)

    async def create(
        self,
        *,
        kind: str = "record",
        status: str = "",
        title: str = "",
        payload: dict[str, Any] | None = None,
        emit_event: bool = True,
    ) -> dict[str, Any] | None:
        if self._store is None:
            return None
        rec = self._store.create_mode_record(
            self.namespace,
            self.scope_key,
            conversation_id=self.conversation_id or None,
            run_id=self.run_id,
            kind=kind,
            status=status,
            title=title,
            payload=payload or {},
        )
        if emit_event:
            await self._emit("mode_record_saved", {"record": rec})
        return rec

    async def update(self, rec_id: str, **fields: Any) -> dict[str, Any] | None:
        if self._store is None:
            return None
        rec = self._store.update_mode_record(rec_id, **fields)
        if rec:
            await self._emit("mode_record_saved", {"record": rec})
        return rec


@dataclass
class ModeRuntime:
    """底座向所有模式暴露的统一内核 API，隔离底层 RunManager / Store 细节。"""
    ctx: pipeline.RunContext
    scope_key: str = ""
    conversation_id: str = ""
    store: Any | None = None
    on_save_draft: Callable[[str, Verdict | None], Awaitable[None]] | None = None
    on_save_spec: Callable[[dict[str, Any]], Awaitable[None]] | None = None
    extras: dict[str, Any] = field(default_factory=dict)

    @property
    def config(self):
        return self.ctx.config

    @property
    def has_workspace(self) -> bool:
        return bool(self.ctx.toolbox and self.ctx.toolbox.workspace)

    def param(self, name: str, default: Any = None) -> Any:
        return self.ctx.config.mode_params.get(name, default)

    def tool_hint(self, role: str) -> str:
        return self.ctx.toolbox.hint(role) if self.ctx.toolbox else ""

    async def emit(self, event_type: str, data: dict[str, Any]) -> None:
        await self.ctx.emit(event_type, data)

    async def save_draft(self, draft: str, verdict: Verdict | None) -> None:
        if self.on_save_draft:
            await self.on_save_draft(draft, verdict)

    async def save_spec(self, data: dict[str, Any]) -> None:
        if self.on_save_spec:
            await self.on_save_spec(data)

    def records(self, namespace: str) -> RecordsHandle:
        return RecordsHandle(self.store, namespace, self.scope_key, self.conversation_id, self.ctx.run_id, self.ctx.emit)

    def fork_branch(self, branch_tag: str) -> pipeline.RunContext:
        """派生隔离路由会话的子上下文，供 asyncio.gather 并行执行多角色步骤而不串扰路由。"""
        return pipeline.RunContext(
            run_id=self.ctx.run_id,
            gateway=self.ctx.gateway,
            config=self.ctx.config,
            emit=self.ctx.emit,
            cancel=self.ctx.cancel,
            toolbox=self.ctx.toolbox,
            spent_usd=self.ctx.spent_usd,
            tokens=self.ctx.tokens,
            cost_unknown=self.ctx.cost_unknown,
            instructions=self.ctx.instructions,
            images=self.ctx.images,
            route_session=f"{self.ctx.run_id}:{branch_tag}",
            parent=self.ctx,
        )

    async def stream_step(
        self,
        role: Role,
        messages: list[dict[str, Any]],
        *,
        rnd: int | None = None,
        label: str = "",
        max_rounds_override: int | None = None,
        rc_override: RoleConfig | None = None,
        interrupt_on_steer: bool = False,
        ctx_override: pipeline.RunContext | None = None,
    ) -> str:
        return await pipeline._stream_step(
            ctx_override or self.ctx,
            role,
            messages,
            rnd,
            label,
            max_rounds_override=max_rounds_override,
            rc_override=rc_override,
            interrupt_on_steer=interrupt_on_steer,
        )

    async def structured_step(
        self,
        role: Role,
        messages: list[dict[str, Any]],
        schema: type[BaseModel],
        *,
        rnd: int | None = None,
        label: str = "",
        interrupt_on_steer: bool = False,
        ctx_override: pipeline.RunContext | None = None,
    ) -> tuple[Any, str]:
        return await pipeline._structured_step(
            ctx_override or self.ctx,
            role,
            messages,
            schema,
            rnd,
            label,
            interrupt_on_steer=interrupt_on_steer,
        )

    async def collect_steering(self, step_id: str = "") -> tuple[list[str], bool]:
        return await pipeline._collect_steering(self.ctx, step_id)


class BaseMode(ABC):
    """所有内置与扩展模式的统一协议。"""
    spec: ModeSpec

    @abstractmethod
    async def start(self, rt: ModeRuntime, req: ModeRequest) -> ModeOutcome:
        """启动一次新运行。"""

    async def resume(self, rt: ModeRuntime, req: ResumeRequest) -> ModeOutcome:
        """从 awaiting_approval 恢复（审批通过或打回修订）。"""
        raise NotImplementedError(f"模式 {self.spec.id!r} 不支持审批/恢复流程。")
