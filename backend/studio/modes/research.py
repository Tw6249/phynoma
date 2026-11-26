"""科研探索模式：第一性原理假说 ⇄ 红队证伪 → 最小对照实验 → 代码审计实证裁决 → 假说账本。"""
from __future__ import annotations

from ..core import pipeline, roles
from ..core.contracts import ExperimentPlan, Verdict
from .base import ArtifactEnvelope, BaseMode, ModeOutcome, ModeRequest, ModeRuntime, ResumeRequest
from .spec import ApprovalActionSpec, ModeCapabilities, ModeOptionSpec, ModeSpec, PanelSpec, RoleSlotSpec, StageSpec


class ResearchMode(BaseMode):
    spec = ModeSpec(
        id="research",
        name="科研探索",
        short_name="科研探索",
        tagline="假说 ⇄ 红队证伪 → 最小对照实验 → 代码审计实证裁决，沉淀跨轮次假设账本",
        category="research",
        tier="primary",
        order=10,
        icon="flask",
        accent_light="13 148 136",
        accent_dark="45 212 191",
        lineup_summary="科研阵容：假说探索 ⇄ 红队证伪 → 实验设计 → 对照执行",
        roles=[
            RoleSlotSpec(id="explorer", label="假说", lineup_key="explorer", tool_access="read_only"),
            RoleSlotSpec(id="critic", label="证伪", lineup_key="critic", tool_access="read_only"),
            RoleSlotSpec(id="converger", label="设计", lineup_key="converger", fallback_key="critic", tool_access="none"),
            RoleSlotSpec(id="executor", label="实验", lineup_key="executor", tool_access="workspace", uses_engine=True),
        ],
        stages=[
            StageSpec(role="explorer", label="假说探索"),
            StageSpec(role="critic", label="红队证伪"),
            StageSpec(role="converger", label="实验设计"),
            StageSpec(role="executor", label="对照执行"),
            StageSpec(role="verifier", label="实证裁决"),
        ],
        options=[
            ModeOptionSpec(
                key="max_rounds",
                label="最多证伪轮次",
                kind="int",
                default=3,
                min=1,
                max=5,
                help="假说探索 ⇄ 红队证伪的轮次上限",
            ),
            ModeOptionSpec(
                key="require_approval",
                label="实验前确认",
                kind="bool",
                default=True,
                help="实验方案收敛后先停下，支持修改、质疑或仅存入账本",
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
        artifact_kinds=["experiment_plan"],
        panels=[PanelSpec(id="hypotheses", label="假设账本")],
        final_step_roles=[],
        default_overrides={"max_rounds": 3, "require_approval": True},
    )

    async def _record_proposed(self, rt: ModeRuntime, plan: ExperimentPlan, lesson: str) -> dict | None:
        if rt.store is None:
            return None
        hyp = rt.store.create_hypothesis(
            rt.scope_key or rt.conversation_id or rt.ctx.run_id,
            rt.conversation_id,
            run_id=rt.ctx.run_id,
            title=plan.title,
            claim=plan.hypothesis,
            prediction=plan.prediction,
            baseline=plan.baseline,
            falsification_criteria=plan.falsification_criteria,
            status="proposed",
            lesson_learned=lesson,
        )
        await rt.emit("hypothesis_saved", {"hypothesis": hyp})
        return hyp

    async def _run_experiment(self, rt: ModeRuntime, plan: ExperimentPlan) -> ModeOutcome:
        output, rv = await pipeline.research_execute_and_judge(rt.ctx, plan)
        if rt.store is not None:
            hyp = rt.store.create_hypothesis(
                rt.scope_key or rt.conversation_id or rt.ctx.run_id,
                rt.conversation_id,
                run_id=rt.ctx.run_id,
                title=plan.title,
                claim=plan.hypothesis,
                prediction=plan.prediction,
                baseline=plan.baseline,
                falsification_criteria=plan.falsification_criteria,
                status=rv.outcome,
                confidence=rv.confidence,
                evidence=rv.evidence,
                counterexamples=rv.counterexamples,
                confounds=rv.confounds,
                lesson_learned=rv.lesson_learned,
                next_hypotheses=rv.next_hypotheses,
            )
            await rt.emit("hypothesis_saved", {"hypothesis": hyp})
        return ModeOutcome(status="completed", output=output)

    async def _propose(
        self,
        rt: ModeRuntime,
        req: ModeRequest | ResumeRequest,
        *,
        prior_draft: str | None = None,
        prior_verdict: Verdict | None = None,
        comment: str | None = None,
    ) -> ModeOutcome:
        scope = rt.scope_key or rt.conversation_id or rt.ctx.run_id
        ledger = rt.store.list_hypotheses(scope, limit=15) if rt.store is not None else []
        prop = await pipeline.research_propose(
            rt.ctx,
            req.task,
            req.history,
            ledger,
            prior_draft=prior_draft,
            prior_verdict=prior_verdict,
            user_comment=comment,
            on_draft=rt.save_draft,
        )
        plan = prop.plan
        data = plan.model_dump()
        await rt.save_spec(data)
        if not rt.has_workspace:
            await self._record_proposed(
                rt,
                plan,
                "当前会话未绑定本地工作区，已登记假说与实验方案待实证检验。",
            )
            output = (
                "> 当前会话未绑定本地工作区，该假说与最小实验蓝图已自动登记至「假设账本」（状态：待检验）。"
                "绑定项目文件夹后即可在科研探索模式下自动编写并运行对照实验。\n\n"
                + roles.experiment_plan_markdown(plan)
            )
            return ModeOutcome(status="completed", output=output)
        if rt.config.require_approval:
            return ModeOutcome(
                status="awaiting_approval",
                artifact=ArtifactEnvelope(
                    kind="experiment_plan",
                    title=plan.title,
                    data=data,
                    editable=True,
                    forced=not prop.passed,
                    actions=[
                        ApprovalActionSpec(id="execute", label="运行对照实验", primary=True, requires_workspace=True),
                        ApprovalActionSpec(id="record_only", label="仅登记假说"),
                    ],
                ),
                checkpoint={"phase": "await_experiment_plan", "forced": not prop.passed},
            )
        return await self._run_experiment(rt, plan)

    async def start(self, rt: ModeRuntime, req: ModeRequest) -> ModeOutcome:
        return await self._propose(rt, req)

    async def resume(self, rt: ModeRuntime, req: ResumeRequest) -> ModeOutcome:
        if req.kind == "revise":
            prior_verdict = Verdict.model_validate(req.stored_verdict) if req.stored_verdict else None
            return await self._propose(
                rt,
                req,
                prior_draft=req.stored_draft,
                prior_verdict=prior_verdict,
                comment=req.comment,
            )
        raw = req.edited_artifact if req.edited_artifact is not None else req.stored_spec
        plan = ExperimentPlan.model_validate(raw)
        if req.action == "record_only":
            await self._record_proposed(rt, plan, "已登记假说与最小实验设计，等待实证检验。")
            return ModeOutcome(status="completed", output=roles.experiment_plan_markdown(plan))
        return await self._run_experiment(rt, plan)
