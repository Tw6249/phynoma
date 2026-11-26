"""多模型并行众议模式（轻量插件范例）：多位成员彼此隔离并行作答，再由主审交叉质证与综合裁决。"""
from __future__ import annotations

import asyncio
from typing import Any

from ..core import roles
from .base import BaseMode, ModeOutcome, ModeRequest, ModeRuntime
from .spec import ModeCapabilities, ModeExampleSpec, ModeOptionSpec, ModeSpec, RoleSlotSpec, StageSpec


class CouncilMode(BaseMode):
    spec = ModeSpec(
        id="council",
        name="多模型众议",
        short_name="众议",
        tagline="多位模型彼此隔离并行独立作答（防锚定从众），再由主审交叉比对与综合裁决",
        category="deliberation",
        tier="library",
        order=60,
        icon="scale",
        accent_light="217 119 6",
        accent_dark="251 191 36",
        lineup_summary="众议阵容：成员 A ∥ 成员 B（∥ 成员 C）→ 主审综合（只读）",
        roles=[
            RoleSlotSpec(id="explorer", label="成员 A", lineup_key="explorer", tool_access="read_only"),
            RoleSlotSpec(id="critic", label="成员 B", lineup_key="critic", tool_access="read_only"),
            RoleSlotSpec(
                id="executor",
                label="成员 C",
                lineup_key="executor",
                tool_access="read_only",
                optional=True,
                description="开启「加入第 3 位成员」时生效",
            ),
            RoleSlotSpec(id="converger", label="主审综合", lineup_key="converger", fallback_key="critic", tool_access="none"),
        ],
        stages=[
            StageSpec(role="explorer", label="成员 A"),
            StageSpec(role="critic", label="成员 B"),
            StageSpec(role="converger", label="主审综合"),
        ],
        options=[
            ModeOptionSpec(
                key="mode_params.include_third",
                label="加入第 3 位成员",
                kind="bool",
                default=False,
                help="额外让成员 C 独立作答，形成三方并行视角",
            ),
            ModeOptionSpec(
                key="mode_params.blind_synthesis",
                label="匿名综合裁决",
                kind="bool",
                default=True,
                help="向主审隐藏成员模型名，仅标为观点 A/B/C，减少偏见",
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
            load_instructions=True,
        ),
        final_step_roles=["converger"],
        examples=[
            ModeExampleSpec(
                title="技术方案交叉评审",
                desc="让多位模型独立给出架构选型与权衡，再由主审汇总共识与分歧",
                prompt="我们准备把多模式插件持久化做在 SQLite 里，比较「独立强类型表」和「通用 JSON 记录表」的利弊并给出落地方案。",
                icon="scale",
            ),
            ModeExampleSpec(
                title="代码库隐患多视角体检",
                desc="并行只读排查并发、状态机与边界缺陷，交叉核验误报",
                prompt="请阅读当前项目核心代码，独立找出最容易在生产环境触发的 3 个隐蔽并发或状态一致性风险，并给出最小修复思路。",
                icon="shield",
                requires_workspace=True,
            ),
        ],
    )

    async def start(self, rt: ModeRuntime, req: ModeRequest) -> ModeOutcome:
        include_third = bool(rt.param("include_third", False))
        blind = bool(rt.param("blind_synthesis", True))

        members: list[tuple[str, str]] = [("观点 A", "explorer"), ("观点 B", "critic")]
        if include_third:
            members.append(("观点 C", "executor"))

        member_sys_base = roles.prompt("council_member")
        history_block = roles.format_history(req.history)

        async def run_member(seat: str, role: str, idx: int) -> dict[str, Any]:
            branch = rt.fork_branch(f"council-{idx}-{role}")
            hint = rt.tool_hint(role)
            sys_text = member_sys_base + (f"\n\n## 可用只读工具\n{hint}" if hint else "")
            user_text = f"{history_block}## 待评审问题\n{req.task}"
            messages = [
                {"role": "system", "content": sys_text},
                {"role": "user", "content": roles._multimodal_user_content(user_text, rt.ctx.images)},
            ]
            rc = rt.config.lineup.for_role(role)
            answer = await rt.stream_step(
                role,
                messages,
                label=f"{seat}（独立分析）",
                max_rounds_override=8,
                ctx_override=branch,
            )
            return {"seat": seat, "role": role, "model": rc.model, "answer": answer.strip()}

        results = await asyncio.gather(*(run_member(seat, role, i) for i, (seat, role) in enumerate(members, 1)))

        # 收集并行期间主导者发来的任何纠偏意见，直接转交主审参考
        notes, _ = await rt.collect_steering()
        guidance = roles.moderator_guidance(None, rt.ctx.moderator_notes) if (notes or rt.ctx.moderator_notes) else None

        sections: list[str] = []
        for item in results:
            header = f"### {item['seat']}" if blind else f"### {item['seat']}（{item['model']}）"
            sections.append(f"{header}\n{item['answer'] or '（未产出有效文本）'}")

        chair_user = f"{history_block}## 原始问题\n{req.task}\n\n## 各成员独立观点\n\n" + "\n\n---\n\n".join(sections)
        if guidance:
            chair_user += f"\n\n## 主导者（用户）的补充聚焦要求（最高优先级）\n{guidance}"

        chair_messages = [
            {"role": "system", "content": roles.prompt("council_chair")},
            {"role": "user", "content": chair_user},
        ]
        synthesis = await rt.stream_step("converger", chair_messages, label="主审综合裁决")

        await rt.records("council.sessions").create(
            kind="session",
            status="completed",
            title=req.task.strip().splitlines()[0][:60] if req.task.strip() else "多模型众议",
            payload={
                "blind": blind,
                "members": [{"seat": r["seat"], "role": r["role"], "model": r["model"]} for r in results],
            },
        )
        return ModeOutcome(status="completed", output=synthesis)
