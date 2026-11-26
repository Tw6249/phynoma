"""多视角协作模式：发散 ⇄ 评审 → 收敛为规格书 → 可选审批 → 上下文隔离执行与验收。"""
from __future__ import annotations

from ..core import pipeline
from ..core.contracts import ExecutionSpec, Verdict
from .base import ArtifactEnvelope, BaseMode, ModeOutcome, ModeRequest, ModeRuntime, ResumeRequest
from .spec import ApprovalActionSpec, ModeCapabilities, ModeOptionSpec, ModeSpec, RoleSlotSpec, StageSpec


class CollabMode(BaseMode):
    spec = ModeSpec(
        id="collab",
        name="协作执行",
        short_name="协作执行",
        tagline="发散 → 评审 → 收敛 → 执行，适合需要直接产出交付物或落地的任务",
        category="coding",
        tier="primary",
        order=30,
        icon="users",
        accent_light="139 92 246",
        accent_dark="167 139 250",
        lineup_summary="协作阵容：发散 → 评审 → 收敛 → 执行",
        roles=[
            RoleSlotSpec(id="explorer", label="发散", lineup_key="explorer", tool_access="read_only"),
            RoleSlotSpec(id="critic", label="评审", lineup_key="critic", tool_access="read_only"),
            RoleSlotSpec(id="converger", label="收敛", lineup_key="converger", fallback_key="critic", tool_access="none"),
            RoleSlotSpec(id="executor", label="执行", lineup_key="executor", tool_access="workspace", uses_engine=True),
        ],
        stages=[
            StageSpec(role="explorer", label="发散"),
            StageSpec(role="critic", label="评审"),
            StageSpec(role="converger", label="收敛"),
            StageSpec(role="executor", label="执行"),
            StageSpec(role="verifier", label="验收"),
        ],
        options=[
            ModeOptionSpec(
                key="max_rounds",
                label="最多辩论轮次",
                kind="int",
                default=2,
                min=1,
                max=5,
                help="发散 ⇄ 评议的轮次上限",
            ),
            ModeOptionSpec(
                key="require_approval",
                label="执行前审批",
                kind="bool",
                default=False,
                help="规格书收敛后先停下，等你确认或修改",
            ),
            ModeOptionSpec(
                key="verify",
                label="执行后验收",
                kind="bool",
                default=False,
                help="逐条核对验收标准，不过关返工一次",
            ),
        ],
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

    async def _deliberate(
        self,
        rt: ModeRuntime,
        task: str,
        history: list[dict],
        *,
        prior_draft: str | None = None,
        prior_verdict: Verdict | None = None,
        comment: str | None = None,
    ) -> ModeOutcome:
        d = await pipeline.deliberate(
            rt.ctx,
            task,
            history,
            prior_draft=prior_draft,
            prior_verdict=prior_verdict,
            user_comment=comment,
            on_draft=rt.save_draft,
        )
        data = d.spec.model_dump()
        await rt.save_spec(data)
        if rt.config.require_approval:
            return ModeOutcome(
                status="awaiting_approval",
                artifact=ArtifactEnvelope(
                    kind="execution_spec",
                    title=d.spec.goal,
                    data=data,
                    editable=True,
                    forced=not d.passed,
                    actions=[ApprovalActionSpec(id="execute", label="批准并执行", primary=True)],
                ),
                checkpoint={"phase": "await_spec", "forced": not d.passed},
            )
        output = await pipeline.execute(rt.ctx, d.spec)
        return ModeOutcome(status="completed", output=output)

    async def start(self, rt: ModeRuntime, req: ModeRequest) -> ModeOutcome:
        return await self._deliberate(rt, req.task, req.history)

    async def resume(self, rt: ModeRuntime, req: ResumeRequest) -> ModeOutcome:
        if req.kind == "revise":
            prior_verdict = Verdict.model_validate(req.stored_verdict) if req.stored_verdict else None
            return await self._deliberate(
                rt,
                req.task,
                req.history,
                prior_draft=req.stored_draft,
                prior_verdict=prior_verdict,
                comment=req.comment,
            )
        raw = req.edited_artifact if req.edited_artifact is not None else req.stored_spec
        spec = ExecutionSpec.model_validate(raw)
        output = await pipeline.execute(rt.ctx, spec)
        return ModeOutcome(status="completed", output=output)
