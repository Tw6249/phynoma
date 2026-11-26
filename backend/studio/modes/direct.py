"""直达智能体模式：单模型直接读代码、改文件、跑命令或快速答复。"""
from __future__ import annotations

from ..core import pipeline
from .base import BaseMode, ModeOutcome, ModeRequest, ModeRuntime
from .spec import ModeCapabilities, ModeSpec, RoleSlotSpec


class DirectMode(BaseMode):
    spec = ModeSpec(
        id="direct",
        name="智能体",
        short_name="智能体",
        tagline="单个模型直接动手：读代码、改文件、跑命令，适合明确的编码任务",
        category="coding",
        tier="primary",
        order=50,
        icon="bot",
        lineup_summary="单模型直达（默认同评审）",
        roles=[
            RoleSlotSpec(
                id="direct",
                label="智能体",
                lineup_key="direct",
                fallback_key="critic",
                tool_access="workspace",
                uses_engine=True,
            ),
        ],
        stages=[],
        options=[],
        capabilities=ModeCapabilities(
            requires_workspace="optional",
            tracks_file_changes=True,
            supports_approval=False,
            supports_steering=True,
            supports_codex_engine=True,
            resumes_codex_thread=True,
            allow_delegate=True,
            allow_ask_user=True,
            load_instructions=True,
        ),
        final_step_roles=["direct", "executor"],
    )

    async def start(self, rt: ModeRuntime, req: ModeRequest) -> ModeOutcome:
        output = await pipeline.direct(rt.ctx, req.task, req.history)
        return ModeOutcome(status="completed", output=output)
