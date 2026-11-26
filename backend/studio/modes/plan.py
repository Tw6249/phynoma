"""规划执行模式：单智能体只读调研产出可执行规格书，批准后再动手修改。"""
from __future__ import annotations

from ..core import pipeline
from ..core.contracts import ExecutionSpec
from .base import ArtifactEnvelope, BaseMode, ModeOutcome, ModeRequest, ModeRuntime, ResumeRequest
from .spec import ApprovalActionSpec, ModeCapabilities, ModeSpec, RoleSlotSpec, StageSpec


class PlanMode(BaseMode):
    spec = ModeSpec(
        id="plan",
        name="规划执行",
        short_name="规划执行",
        tagline="单智能体只读调研产出计划，等你批准后再动手修改代码",
        category="coding",
        tier="primary",
        order=40,
        icon="compass",
        accent_light="99 102 241",
        accent_dark="129 140 248",
        lineup_summary="单模型规划 → 审批 → 执行",
        roles=[
            RoleSlotSpec(
                id="direct",
                label="规划 / 执行",
                lineup_key="direct",
                fallback_key="critic",
                tool_access="workspace",
                uses_engine=True,
            ),
        ],
        stages=[
            StageSpec(role="planner", label="只读规划"),
            StageSpec(role="executor", label="执行落地"),
            StageSpec(role="verifier", label="验收"),
        ],
        options=[],
        capabilities=ModeCapabilities(
            requires_workspace="optional",
            tracks_file_changes=True,
            supports_approval=True,
            supports_steering=True,
            supports_codex_engine=True,
            allow_delegate=True,
            allow_ask_user=True,
            load_instructions=True,
        ),
        artifact_kinds=["execution_spec"],
        final_step_roles=["executor", "direct"],
    )

    async def _propose(self, rt: ModeRuntime, task: str, history: list[dict],
                       comment: str | None = None) -> ModeOutcome:
        spec = await pipeline.plan_spec(rt.ctx, task, history, user_comment=comment)
        data = spec.model_dump()
        await rt.save_spec(data)
        return ModeOutcome(
            status="awaiting_approval",
            artifact=ArtifactEnvelope(
                kind="execution_spec",
                title=spec.goal,
                data=data,
                editable=True,
                forced=False,
                actions=[ApprovalActionSpec(id="execute", label="批准并执行", primary=True)],
            ),
            checkpoint={"phase": "await_spec"},
        )

    async def start(self, rt: ModeRuntime, req: ModeRequest) -> ModeOutcome:
        return await self._propose(rt, req.task, req.history)

    async def resume(self, rt: ModeRuntime, req: ResumeRequest) -> ModeOutcome:
        if req.kind == "revise":
            return await self._propose(rt, req.task, req.history, comment=req.comment)
        raw = req.edited_artifact if req.edited_artifact is not None else req.stored_spec
        spec = ExecutionSpec.model_validate(raw)
        output = await pipeline.execute(rt.ctx, spec)
        return ModeOutcome(status="completed", output=output)
