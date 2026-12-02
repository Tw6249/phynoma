"""强类型契约：角色之间只通过这些结构交接，不靠自然语言解析。"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


# ---------- 角色产出 ----------

class Issue(BaseModel):
    severity: Literal["blocking", "major", "minor"] = Field(
        description="blocking=不修就无法落地；major=明显影响质量；minor=可选优化")
    problem: str = Field(description="具体问题，指向方案中的哪一处")
    fix_hint: str = Field(description="可操作的修改建议")


class Verdict(BaseModel):
    """评审者输出。是否放行不在这里——由代码根据 score 与 blocking 问题计算。"""
    score: int = Field(ge=1, le=10, description="1-10 的可落地性评分")
    issues: list[Issue] = Field(description="发现的问题，按严重度从高到低")
    strengths: list[str] = Field(description="方案中值得保留的部分")


class ExecutionSpec(BaseModel):
    """收敛者输出；执行者唯一能看到的输入。必须自包含。"""
    goal: str = Field(description="一句话说明最终要交付什么")
    deliverable_format: str = Field(description="交付物的形式与结构，例如：一份 Markdown 文档，含三级标题")
    context: str = Field(description="执行者完成任务所必需的背景信息（执行者看不到原始对话），没有则为空字符串")
    steps: list[str] = Field(description="按顺序执行的明确步骤，每步无歧义")
    constraints: list[str] = Field(description="必须遵守的约束与禁止事项")
    acceptance_criteria: list[str] = Field(description="可逐条核对的验收标准")
    unresolved_risks: list[str] = Field(description="未能在辩论中解决、需要使用者留意的风险；没有则为空列表")


class CriterionCheck(BaseModel):
    criterion: str
    met: bool
    note: str = Field(description="未满足时说明差距；满足时可为空字符串")


class Verification(BaseModel):
    checks: list[CriterionCheck]


class ExperimentPlan(BaseModel):
    """科研探索模式的收敛产出：可证伪假说 + 公平基线 + 最小实验设计。"""
    title: str = Field(description="简洁精准的假说名称（不超过 40 字）")
    hypothesis: str = Field(description="精确的因果或算法机制假说陈述")
    prediction: str = Field(description="假说成立时实验中必须出现的量化现象与对照提升")
    baseline: str = Field(description="同等资源条件下的公平对照组/朴素强基线")
    falsification_criteria: list[str] = Field(description="明确无退路的证伪死刑线，满足任一条即判失败")
    experiment_steps: list[str] = Field(description="按顺序实现的最小可复现实验步骤（默认放在 experiments/ 下）")
    metrics: list[str] = Field(description="脚本必须如实打印的定量硬指标列表")
    assumptions: list[str] = Field(default_factory=list, description="当前仍依赖的未解前提或外部局限")


class ResearchVerdict(BaseModel):
    """科学裁决官基于真实实验代码审计与输出数据给出的实证裁决。"""
    outcome: Literal["supported", "falsified", "inconclusive"] = Field(
        description="supported=获真实数据支持；falsified=已被实验证伪；inconclusive=存在混淆或不足无法定论")
    confidence: int = Field(ge=1, le=10, description="1-10 的裁决置信度")
    evidence: list[str] = Field(description="从真实实验输出提取的硬定量对比数据")
    counterexamples: list[str] = Field(default_factory=list, description="观察到的反例、失败样本或崩溃边界")
    confounds: list[str] = Field(default_factory=list, description="代码审计发现的潜在作弊、基线不公或混淆因素")
    lesson_learned: str = Field(description="一句话核心科学教训，将写入长期假说账本指导后续探索")
    next_hypotheses: list[str] = Field(default_factory=list, description="基于本次实证结果长出的 2-3 个下一代假说")


# ---------- 运行配置 ----------

KnownRole = Literal["explorer", "planner", "critic", "converger", "executor", "verifier", "direct", "subagent"]
Role = str
Permission = Literal["read_only", "workspace", "full"]
EngineKind = Literal["builtin", "codex", "claude", "acp"]


class RoleConfig(BaseModel):
    model: str
    effort: str | None = None          # 透传 reasoning_effort；None 表示不发送
    temperature: float | None = None   # 仅在模型接受时生效


class Lineup(BaseModel):
    # 推理强度：实测 high 时发散一轮 ~120s、收敛 ~90s，大部分是推理 token；默认取 medium/low 换速度
    explorer: RoleConfig = RoleConfig(model="group/explorer", effort="medium", temperature=0.9)
    critic: RoleConfig = RoleConfig(model="group/critic", effort="medium")
    converger: RoleConfig | None = RoleConfig(model="group/critic", effort="low")  # None = 与 critic 相同
    executor: RoleConfig = RoleConfig(model="group/executor", effort="low", temperature=0.2)
    direct: RoleConfig | None = None      # None = 与 critic 相同
    extra: dict[str, RoleConfig] = Field(default_factory=dict)  # 扩展模式自定义角色槽位

    def for_role(
        self,
        role: Role,
        *,
        fallback: str | None = None,
        default: RoleConfig | None = None,
    ) -> RoleConfig:
        if role in self.extra:
            return self.extra[role]
        if role in ("converger", "verifier"):
            return self.converger or self.critic
        if role == "direct":
            return self.direct or self.critic
        if role == "planner":
            return self.direct or self.explorer
        if role == "subagent":
            return self.executor
        val = getattr(self, role, None)
        if isinstance(val, RoleConfig):
            return val
        if fallback and fallback != role:
            return self.for_role(fallback, default=default)
        if default is not None:
            return default
        return self.critic


class RunConfig(BaseModel):
    mode: str = "collab"
    lineup: Lineup = Field(default_factory=Lineup)
    max_rounds: int = Field(default=2, ge=1, le=5)
    pass_score: int = Field(default=7, ge=1, le=10)
    require_approval: bool = False
    verify: bool = False
    tools: list[Literal["web_search", "workspace"]] = []   # "workspace" 已废弃：会话绑定工作区即提供文件工具
    permission: Permission = "workspace"
    engine: EngineKind = "builtin"                         # 动手的角色用谁：内置循环 / Codex CLI / Claude Code CLI / ACP 代理
    engine_id: str | None = None                           # 当 engine="acp" 时指定具体的本地 ACP 代理 id
    max_tool_rounds: int = Field(default=50, ge=1, le=200)
    budget_usd: float = Field(default=1.0, gt=0)
    history_turns: int = Field(default=3, ge=0, le=10)
    mode_params: dict[str, Any] = Field(default_factory=dict)  # 各扩展模式专属参数


def verdict_passed(v: Verdict, pass_score: int) -> bool:
    return v.score >= pass_score and not any(i.severity == "blocking" for i in v.issues)
