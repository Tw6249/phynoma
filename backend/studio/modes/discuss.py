"""多轮讨论模式：只读发散 ⇄ 评议多轮探讨 → 汇总共识纪要，不执行写操作。"""
from __future__ import annotations

from ..core import pipeline
from .base import BaseMode, ModeOutcome, ModeRequest, ModeRuntime
from .spec import ModeCapabilities, ModeOptionSpec, ModeSpec, RoleSlotSpec, StageSpec


class DiscussMode(BaseMode):
    spec = ModeSpec(
        id="discuss",
        name="多轮讨论",
        short_name="多轮讨论",
        tagline="发散 ⇄ 评议多轮充分探讨 → 汇总共识，不执行写操作且精简执行提示词",
        category="deliberation",
        tier="primary",
        order=20,
        icon="message",
        accent_light="14 165 233",
        accent_dark="56 189 248",
        lineup_summary="讨论阵容：发散 ⇄ 评议 → 总结（不执行）",
        roles=[
            RoleSlotSpec(id="explorer", label="发散", lineup_key="explorer", tool_access="read_only"),
            RoleSlotSpec(id="critic", label="评议", lineup_key="critic", tool_access="read_only"),
            RoleSlotSpec(id="converger", label="总结", lineup_key="converger", fallback_key="critic", tool_access="none"),
        ],
        stages=[
            StageSpec(role="explorer", label="发散提案"),
            StageSpec(role="critic", label="评议质询"),
            StageSpec(role="converger", label="汇总共识"),
        ],
        options=[
            ModeOptionSpec(
                key="max_rounds",
                label="最多讨论轮次",
                kind="int",
                default=3,
                min=1,
                max=5,
                help="发散 ⇄ 评议的轮次上限",
            ),
        ],
        capabilities=ModeCapabilities(
            requires_workspace="optional",
            forced_permission="read_only",
            tracks_file_changes=False,
            supports_approval=False,
            supports_steering=True,
            supports_codex_engine=False,
            allow_delegate=False,
            allow_ask_user=False,
            load_instructions=False,
        ),
        final_step_roles=["converger"],
        default_overrides={"max_rounds": 3},
    )

    async def start(self, rt: ModeRuntime, req: ModeRequest) -> ModeOutcome:
        disc = await pipeline.discuss(rt.ctx, req.task, req.history, on_draft=rt.save_draft)
        return ModeOutcome(status="completed", output=disc.summary)
