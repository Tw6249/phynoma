"""各角色的消息构造。上下文隔离在这里落实：执行者只拿到规格书。"""
from __future__ import annotations

import json
from datetime import date
from functools import cache
from pathlib import Path

from .contracts import ExecutionSpec, ExperimentPlan, ResearchVerdict, Verdict

PROMPT_DIR = Path(__file__).resolve().parents[2] / "prompts"
HISTORY_CHARS = 4000


@cache
def _prompt_file(name: str) -> str:
    return (PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8")


def prompt(name: str) -> str:
    """角色提示词 + 当天日期（模型不知道今天几号，会把训练数据里的「最新」当成现在）。"""
    return f"{_prompt_file(name)}\n\n今天的日期：{date.today().isoformat()}。"


ATTACH_FILE_CHARS = 20000
ATTACH_TOTAL_CHARS = 60000


def executor_tools_note(tools: list[str]) -> str:
    """告诉收敛者执行者手里有什么工具。tools 是工具名（web_search、read_file、edit_file、run_command…）。"""
    t = set(tools)
    if not t:
        return "## 执行者的工具\n执行者**没有任何工具**，不能上网也不能读写文件：它需要的一切事实都必须写在规格书里。"
    parts = []
    if "web_search" in t:
        parts.append("联网搜索：时效性强或不确定的事实交给执行者核实，不要在规格书里写死")
    if "read_file" in t:
        parts.append("读取用户的工作区文件：规格书里写清要看哪些文件，不必把文件内容抄进来")
    if "edit_file" in t:
        parts.append("修改工作区文件：规格书里写清要改哪些文件、改成什么样，交付物就是这些改动加一段简短说明")
    if "run_command" in t:
        parts.append("在工作区执行命令：把验证方法（要运行的测试或命令、期望结果）写进 steps 和 acceptance_criteria")
    return "## 执行者的工具\n" + "\n".join(f"- {p}" for p in parts)


INSTRUCTION_FILES = ("AGENTS.md", "CLAUDE.md")
INSTRUCTIONS_CHARS = 20000
GLOBAL_INSTRUCTION_PATHS = (
    Path.home() / ".multiagent-studio" / "AGENTS.md",
    Path.home() / ".agents" / "AGENTS.md",
)


def _load_skills_index(root: Path) -> str:
    """懒加载技能目录：只注入名称、路径和简述，完整内容由模型按需用 read_file 读取。"""
    entries: list[str] = []
    seen: set[str] = set()
    for rel_base in (".studio/skills", ".agents/skills"):
        base = root / rel_base
        if not base.is_dir():
            continue
        try:
            children = sorted(base.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for child in children:
            skill_md = child / "SKILL.md"
            if not skill_md.is_file() or child.name in seen:
                continue
            seen.add(child.name)
            desc = ""
            try:
                for line in skill_md.read_text(encoding="utf-8-sig", errors="replace").splitlines()[:15]:
                    s = line.strip()
                    if s.lower().startswith("description:"):
                        desc = s.split(":", 1)[1].strip().strip('"\'')
                        break
                    if s and not s.startswith(("#", "---", "name:")):
                        desc = s[:120]
                        break
            except OSError:
                continue
            rel_path = f"{rel_base}/{child.name}/SKILL.md"
            entries.append(f"- `{child.name}`（{rel_path}）：{desc or '按需 read_file 查看详细步骤'}")
    if not entries:
        return ""
    return "\n\n### 可用项目技能（按需用 read_file 读取）\n" + "\n".join(entries[:20])


def load_instructions(root) -> str:
    """加载全局约定 + 工作区根目录项目约定（AGENTS.md 优先，CLAUDE.md 兜底）+ 技能索引。"""
    parts: list[str] = []
    for gp in GLOBAL_INSTRUCTION_PATHS:
        if gp.is_file():
            try:
                text = gp.read_text(encoding="utf-8-sig", errors="replace").strip()
            except OSError:
                continue
            if text:
                parts.append(f"（来自全局 {gp.name}）\n" + text[:4000])
                break
    root_path = Path(root)
    for name in INSTRUCTION_FILES:
        p = root_path / name
        if p.is_file():
            try:
                text = p.read_text(encoding="utf-8-sig", errors="replace").strip()
            except OSError:
                continue
            if text:
                body = text[:INSTRUCTIONS_CHARS] + "\n…（已截断）" if len(text) > INSTRUCTIONS_CHARS else text
                parts.append(f"（来自 {name}）\n" + body)
                break
    skills = _load_skills_index(root_path)
    if skills:
        parts.append(skills.strip())
    return "\n\n".join(parts)


def instructions_block(text: str) -> str:
    if not text:
        return ""
    return f"\n\n## 项目约定（必须遵守）\n{text}"


def codex_spec_prompt(spec: ExecutionSpec) -> str:
    return ("按下面的执行规格书在当前项目里完成任务。动手前先看相关文件；改完后按规格书的验证方法运行检查。"
            "完成后用简短的中文说明改了哪些文件、怎么验证的、结果如何。\n\n" + spec_markdown(spec))


def codex_rework_prompt(gaps: list[str]) -> str:
    return ("验收没有通过，以下几项未满足。请在刚才的基础上修正，完成后简短说明改了什么：\n"
            + "\n".join(f"- {g}" for g in gaps))


def action_summary(events: list[dict], changes: list[dict]) -> str:
    """一次运行里智能体做了什么（读了哪些文件、改了哪些文件、跑了哪些命令），给下一轮当上下文。"""
    read, cmds = [], []
    for e in events:
        if e["type"] != "tool_call":
            continue
        d = e["data"]
        if d.get("status") in ("running", "awaiting_approval"):
            continue
        if d.get("tool") == "read_file" and d.get("path") and d["path"] not in read:
            read.append(d["path"])
        elif d.get("tool") == "run_command":
            cmd = (d.get("args") or {}).get("command", "")
            code = d.get("exit_code")
            cmds.append(f"`{cmd[:120]}`" + (f"（退出码 {code}）" if code is not None else f"（{d.get('status')}）"))
    parts = []
    if read:
        parts.append("读取：" + "、".join(read[:15]) + ("…" if len(read) > 15 else ""))
    if changes:
        label = {"added": "新增", "modified": "修改", "deleted": "删除"}
        parts.append("改动：" + "、".join(
            f"{c['path']}（{label.get(c['status'], c['status'])} +{c['additions']} -{c['deletions']}）"
            for c in changes[:15]))
    if cmds:
        parts.append("命令：" + "；".join(cmds[-8:]))
    return "\n".join(parts)


def attachments_block(files: list[tuple[str, str | None]]) -> str:
    """用户在输入框里 @ 引用的文件。files: [(相对路径, 内容或 None)]。"""
    if not files:
        return ""
    out, used = ["\n\n## 用户引用的文件"], 0
    for path, content in files:
        if content is None:
            out.append(f"\n### {path}\n（二进制文件或无法读取，未附内容）")
            continue
        room = min(ATTACH_FILE_CHARS, ATTACH_TOTAL_CHARS - used)
        if room <= 0:
            out.append(f"\n### {path}\n（附件总长度已达上限，未附内容，需要时请用工具读取）")
            continue
        body = content if len(content) <= room else content[:room] + "\n…（已截断）"
        used += len(body)
        fence = "````" if "```" in body else "```"
        out.append(f"\n### {path}\n{fence}\n{body}\n{fence}")
    return "\n".join(out)


def format_history(history: list[dict]) -> str:
    """history: [{"user": str, "assistant": str}]，只含最终交付，从不含辩论记录。"""
    if not history:
        return ""
    parts = []
    for i, turn in enumerate(history, 1):
        a = turn.get("assistant") or ""
        if len(a) > HISTORY_CHARS:
            a = a[:HISTORY_CHARS] + "\n…（已截断）"
        block = f"### 第 {i} 轮\n**用户：**\n{turn.get('user', '')}\n\n**最终交付：**\n{a}"
        if turn.get("summary"):
            block += f"\n\n**这一轮的操作：**\n{turn['summary']}"
        parts.append(block)
    return "## 之前的对话（供参考）\n\n" + "\n\n".join(parts) + "\n\n"


def _issues_md(v: Verdict) -> str:
    lines = [f"评分：{v.score}/10"]
    for i in v.issues:
        lines.append(f"- [{i.severity}] {i.problem}\n  建议：{i.fix_hint}")
    if v.strengths:
        lines.append("值得保留：" + "；".join(v.strengths))
    return "\n".join(lines)


def moderator_guidance(user_comment: str | None = None, notes: list[str] | None = None) -> str | None:
    """把初始补充意见与运行中主导者（用户）的插话纠偏合并为高优先级指示块。"""
    items: list[str] = []
    if user_comment and user_comment.strip():
        items.append(user_comment.strip())
    for n in (notes or []):
        s = n.strip()
        if s:
            items.append(s)
    if not items:
        return None
    if len(items) == 1:
        return items[0]
    return "\n".join(f"{i}. {item}" for i, item in enumerate(items, 1))


def discuss_tool_hint(tool_names: set[str]) -> str:
    """纯讨论模式使用的精简只读提示：去掉一切文件编辑、命令执行与编码规范注入。"""
    parts: list[str] = []
    if tool_names & {"list_dir", "read_file", "search_files", "glob_files"}:
        parts.append("可用只读文件工具（list_dir / read_file / search_files / glob_files）按需查阅事实，仅作讨论依据。")
    if tool_names & {"web_search", "web_fetch"}:
        parts.append("可用联网搜索（web_search / web_fetch）核对外部事实或最新资料。")
    return "\n".join(f"- {p}" for p in parts)


def explorer_messages(task: str, history: list[dict], draft: str | None = None,
                      verdict: Verdict | None = None, user_comment: str | None = None,
                      tool_hint: str = "", images: list[dict] | None = None) -> list[dict]:
    user = f"{format_history(history)}## 当前任务\n{task}"
    if draft:
        user += f"\n\n## 你的上一稿（{'中途被打断的草稿' if verdict is None else '上一轮方案'}）\n{draft}"
        if verdict:
            user += f"\n\n## 评审意见\n{_issues_md(verdict)}"
        if user_comment:
            user += f"\n\n## 主导者（用户）的纠偏与补充指示（最高优先级，若先前方向偏离请立即回正）\n{user_comment}"
        user += "\n\n请按修订轮的要求输出完整的修订后方案。"
    elif user_comment:
        user += f"\n\n## 主导者（用户）的纠偏与补充指示（最高优先级，请严格据此调整方向）\n{user_comment}"
    system = prompt("explorer")
    if tool_hint:
        system += ("\n\n## 可用工具（只读）\n" + tool_hint +
                   "\n工具只用来了解现状；你的产出仍然是方案文本，不要输出工具调用的过程记录。")
    return [{"role": "system", "content": system}, {"role": "user", "content": _multimodal_user_content(user, images)}]


def critic_messages(task: str, history: list[dict], draft: str, user_comment: str | None = None,
                    tool_hint: str = "") -> list[dict]:
    user = f"{format_history(history)}## 用户任务\n{task}"
    if user_comment:
        user += f"\n\n## 主导者（用户）的纠偏与补充指示（最高优先级）\n{user_comment}"
    user += f"\n\n## 待评审方案\n{draft}"
    system = prompt("critic")
    if tool_hint:
        system += ("\n\n## 可用工具（只读核查）\n" + tool_hint +
                   "\n请先用只读工具核实提案引用的文件、接口与边界条件是否属实，再给出客观、可操作的评审意见。")
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def converger_messages(task: str, history: list[dict], draft: str, verdict: Verdict, passed: bool,
                       user_comment: str | None = None, executor_tools: list[str] | None = None) -> list[dict]:
    status = "方案已通过评审。" if passed else "**方案未通过评审，辩论已达到轮次上限。请按「未通过」的规则处理。**"
    user = f"{format_history(history)}## 用户任务\n{task}"
    if user_comment:
        user += f"\n\n## 主导者（用户）的纠偏与补充指示（最高优先级）\n{user_comment}"
    user += (f"\n\n## 最终方案\n{draft}\n\n## 最后一次评审\n{_issues_md(verdict)}\n\n"
             f"{executor_tools_note(executor_tools or [])}\n\n{status}")
    return [{"role": "system", "content": prompt("converger")}, {"role": "user", "content": user}]


def discuss_explorer_messages(task: str, history: list[dict], draft: str | None = None,
                              verdict: Verdict | None = None, user_comment: str | None = None,
                              tool_hint: str = "", images: list[dict] | None = None) -> list[dict]:
    user = f"{format_history(history)}## 讨论议题\n{task}"
    if draft:
        label = "上一轮讨论稿（已被主导者中途打断）" if verdict is None else "上一轮讨论稿"
        user += f"\n\n## {label}\n{draft}"
        if verdict:
            user += f"\n\n## 评议者的质疑与建议\n{_issues_md(verdict)}"
        if user_comment:
            user += f"\n\n## 主导者（用户）的最新插话与纠偏（最高优先级，必须立即以此回正方向）\n{user_comment}"
        user += "\n\n请基于最新方向回应核心分歧并输出本轮深化观点（开头务必带「核心观点」提要）。"
    elif user_comment:
        user += f"\n\n## 主导者（用户）的最新插话与纠偏（最高优先级，必须立即以此回正方向）\n{user_comment}"
    system = prompt("discuss_explorer")
    if tool_hint:
        system += "\n\n## 可用只读工具\n" + tool_hint
    return [{"role": "system", "content": system}, {"role": "user", "content": _multimodal_user_content(user, images)}]


def discuss_critic_messages(task: str, history: list[dict], draft: str, user_comment: str | None = None,
                            tool_hint: str = "") -> list[dict]:
    user = f"{format_history(history)}## 讨论议题\n{task}"
    if user_comment:
        user += f"\n\n## 主导者（用户）的最新插话与纠偏（最高优先级）\n{user_comment}"
    user += f"\n\n## 本轮主讲观点\n{draft}"
    system = prompt("discuss_critic")
    if tool_hint:
        system += "\n\n## 可用只读工具\n" + tool_hint
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def discuss_synthesizer_messages(task: str, history: list[dict], draft: str,
                                 verdict: Verdict | None = None, user_comment: str | None = None,
                                 rounds: int = 1, early_converged: bool = False) -> list[dict]:
    user = f"{format_history(history)}## 讨论议题\n{task}"
    if user_comment:
        user += f"\n\n## 主导者（用户）中途的插话与纠偏记录（最高优先级）\n{user_comment}"
    user += f"\n\n## 最终讨论稿（共讨论 {rounds} 轮）\n{draft}"
    if verdict:
        user += f"\n\n## 最后一轮评议\n{_issues_md(verdict)}"
    if early_converged:
        user += "\n\n（主导者已要求提前收敛总结，请直接输出精炼的讨论纪要。）"
    return [{"role": "system", "content": prompt("discuss_synthesizer")}, {"role": "user", "content": user}]


# ---------- 科研探索（Research Mode） ----------

def format_ledger(hypotheses: list[dict]) -> str:
    """把历史假说与实证证伪记录压成紧凑的高信号科学记忆块，防重复已证伪死路。"""
    if not hypotheses:
        return ""
    groups: dict[str, list[dict]] = {"falsified": [], "supported": [], "inconclusive": [], "proposed": []}
    for h in hypotheses[:15]:
        groups.setdefault(h.get("status") or "proposed", []).append(h)
    sections: list[str] = []
    labels = [
        ("falsified", "已证伪（严禁换皮重复，必须吸收反例教训）"),
        ("supported", "已获实验支持（当前幸存机制与基线参考）"),
        ("inconclusive", "证据不足（存在混淆或待复测）"),
        ("proposed", "已登记待检验假说"),
    ]
    for key, title in labels:
        items = groups.get(key) or []
        if not items:
            continue
        lines = [f"### {title}"]
        for h in items[:6]:
            line = f"- **{h.get('title', '未命名')}**：{h.get('claim', '')}"
            if h.get("lesson_learned"):
                line += f"\n  - 科学教训：{h['lesson_learned']}"
            if key == "falsified" and h.get("counterexamples"):
                line += f"\n  - 反例：{'; '.join(h['counterexamples'][:2])}"
            elif key == "supported" and h.get("evidence"):
                line += f"\n  - 关键证据：{'; '.join(h['evidence'][:2])}"
            lines.append(line)
        sections.append("\n".join(lines))
    if not sections:
        return ""
    return "## 已有科研假说与证伪账本（必须参考，禁止重复已证伪路径）\n\n" + "\n\n".join(sections) + "\n\n"


def experiment_plan_markdown(plan: ExperimentPlan) -> str:
    def block(title: str, items: list[str], numbered: bool = False) -> str:
        if not items:
            return ""
        body = "\n".join(f"{i}. {s}" if numbered else f"- {s}" for i, s in enumerate(items, 1))
        return f"\n## {title}\n{body}\n"

    md = (
        f"# 最小实验方案：{plan.title}\n\n"
        f"## 核心机制假说\n{plan.hypothesis}\n\n"
        f"## 量化预测\n{plan.prediction}\n\n"
        f"## 公平对照基线\n{plan.baseline}\n"
    )
    md += block("证伪死刑线（满足任一条即判失败）", plan.falsification_criteria)
    md += block("最小可复现实验步骤", plan.experiment_steps, numbered=True)
    md += block("必须原样报告的硬指标", plan.metrics)
    md += block("已知前提与局限", plan.assumptions)
    return md


def research_report_markdown(plan: ExperimentPlan, verdict: ResearchVerdict, raw_output: str) -> str:
    outcome_cn = {
        "supported": "获得实验支持（Supported）",
        "falsified": "已被实验证伪（Falsified）",
        "inconclusive": "证据不足（Inconclusive）",
    }.get(verdict.outcome, verdict.outcome)
    parts = [
        f"### 科研实证结论：{outcome_cn} · 置信度 {verdict.confidence}/10",
        f"**假说**：{plan.title} — {plan.hypothesis}",
        f"**核心科学教训**：{verdict.lesson_learned}",
    ]
    if verdict.evidence:
        parts.append("**关键定量证据**\n" + "\n".join(f"- {e}" for e in verdict.evidence))
    if verdict.counterexamples:
        parts.append("**反例与失败模式**\n" + "\n".join(f"- {c}" for c in verdict.counterexamples))
    if verdict.confounds:
        parts.append("**代码审计 / 混淆提醒**\n" + "\n".join(f"- {c}" for c in verdict.confounds))
    if verdict.next_hypotheses:
        parts.append("**建议的下一代演进假说**\n" + "\n".join(f"{i}. {n}" for i, n in enumerate(verdict.next_hypotheses, 1)))
    if raw_output.strip():
        parts.append("---\n\n#### 实验执行原始汇报\n" + raw_output.strip())
    return "\n\n".join(parts)


def research_explorer_messages(task: str, history: list[dict], ledger: list[dict],
                               draft: str | None = None, verdict: Verdict | None = None,
                               user_comment: str | None = None, tool_hint: str = "",
                               images: list[dict] | None = None) -> list[dict]:
    user = f"{format_ledger(ledger)}{format_history(history)}## 科研探索问题\n{task}"
    if draft:
        label = "上一轮假说稿（已被主导者中途打断）" if verdict is None else "上一轮假说稿"
        user += f"\n\n## {label}\n{draft}"
        if verdict:
            user += f"\n\n## 冷酷证伪者的拷问与反例\n{_issues_md(verdict)}"
        if user_comment:
            user += f"\n\n## 主导者（用户）的最新纠偏指示（最高优先级，必须立即回正）\n{user_comment}"
        user += "\n\n请直面上述反例与质疑，修补假说或果断切换到更本质的竞争机制，输出完整修订稿（首部保留核心假说与证伪判据）。"
    elif user_comment:
        user += f"\n\n## 主导者（用户）的最新纠偏指示（最高优先级）\n{user_comment}"
    system = prompt("research_explorer")
    if tool_hint:
        system += "\n\n## 可用只读工具\n" + tool_hint
    return [{"role": "system", "content": system}, {"role": "user", "content": _multimodal_user_content(user, images)}]


def research_critic_messages(task: str, history: list[dict], ledger: list[dict],
                             draft: str, user_comment: str | None = None,
                             tool_hint: str = "") -> list[dict]:
    user = f"{format_ledger(ledger)}{format_history(history)}## 科研探索问题\n{task}"
    if user_comment:
        user += f"\n\n## 主导者（用户）的最新纠偏指示（最高优先级）\n{user_comment}"
    user += f"\n\n## 待证伪假说与实验构想\n{draft}"
    system = prompt("research_critic")
    if tool_hint:
        system += "\n\n## 可用只读工具（核查代码与事实）\n" + tool_hint
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def research_designer_messages(task: str, history: list[dict], ledger: list[dict],
                               draft: str, verdict: Verdict, passed: bool,
                               user_comment: str | None = None,
                               has_workspace: bool = True) -> list[dict]:
    env_note = (
        "当前会话已绑定本地工作区：实验执行者可以编写独立脚本（默认在 `experiments/` 下）并通过命令运行获得真实定量输出。"
        if has_workspace
        else "当前会话**未绑定本地工作区**：请依然输出完整、自包含的最小实验方案（含伪代码/步骤与证伪判据），供用户在绑定工作区后一键运行。"
    )
    status = "假说与实验设计已通过证伪审查。" if passed else "**辩论达到轮次上限但仍有未化解的质疑，必须把残留质疑如实写进 assumptions！**"
    user = f"{format_ledger(ledger)}{format_history(history)}## 科研探索问题\n{task}"
    if user_comment:
        user += f"\n\n## 主导者（用户）的最新指示\n{user_comment}"
    user += f"\n\n## 最终假说稿\n{draft}\n\n## 最后一轮证伪拷问\n{_issues_md(verdict)}\n\n## 实验环境\n{env_note}\n\n{status}"
    return [{"role": "system", "content": prompt("research_designer")}, {"role": "user", "content": user}]


def research_executor_messages(plan: ExperimentPlan, tool_hint: str = "") -> list[dict]:
    system = prompt("research_executor") + (f"\n\n## 可用工具\n{tool_hint}" if tool_hint else "")
    return [{"role": "system", "content": system}, {"role": "user", "content": experiment_plan_markdown(plan)}]


def codex_experiment_prompt(plan: ExperimentPlan) -> str:
    return (
        "按下面的最小实验方案在当前项目的 `experiments/` 目录下编写独立、公平、可复现的对照实验并实际运行。"
        "严禁造假、篡改指标或削弱基线；负结果同样珍贵，请原样输出脚本路径、复现命令、基线与假说的真实定量对比数据以及典型失败样本。\n\n"
        + experiment_plan_markdown(plan)
    )


def research_judge_messages(plan: ExperimentPlan, raw_output: str, tool_hint: str = "") -> list[dict]:
    system = prompt("research_judge")
    if tool_hint:
        system += (
            "\n\n## 可用工具（代码审计与实测复核）\n" + tool_hint
            + "\n务必亲自读取刚生成的实验脚本代码，核查基线是否公平、是否存在作弊/硬编码/泄露，必要时重新运行验证后再下裁决。"
        )
    user = f"{experiment_plan_markdown(plan)}\n\n---\n\n## 实验执行原始汇报\n{raw_output}"
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def spec_markdown(spec: ExecutionSpec) -> str:
    def block(title: str, items: list[str], numbered: bool = False) -> str:
        if not items:
            return ""
        body = "\n".join(f"{i}. {s}" if numbered else f"- {s}" for i, s in enumerate(items, 1))
        return f"\n## {title}\n{body}\n"

    md = f"# 执行规格书\n\n## 目标\n{spec.goal}\n\n## 交付物格式\n{spec.deliverable_format}\n"
    if spec.context.strip():
        md += f"\n## 背景信息\n{spec.context}\n"
    md += block("步骤", spec.steps, numbered=True)
    md += block("约束", spec.constraints)
    md += block("验收标准", spec.acceptance_criteria)
    return md


def executor_messages(spec: ExecutionSpec, tool_hint: str = "", previous: str | None = None,
                      gaps: list[str] | None = None) -> list[dict]:
    system = prompt("executor") + (f"\n\n## 可用工具\n{tool_hint}" if tool_hint else "")
    user = spec_markdown(spec)
    if previous is not None and gaps:
        user += ("\n\n---\n\n## 你的上一版交付\n" + previous +
                 "\n\n## 验收未通过的项\n" + "\n".join(f"- {g}" for g in gaps) +
                 "\n\n请输出修订后的**完整**交付物。")
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def verifier_messages(spec: ExecutionSpec, output: str, tool_hint: str = "") -> list[dict]:
    user = ("## 验收标准\n" + "\n".join(f"- {c}" for c in spec.acceptance_criteria) +
            f"\n\n## 交付结果\n{output}")
    system = prompt("verifier")
    if tool_hint:
        system += ("\n\n## 可用工具（实测验收）\n" + tool_hint +
                   "\n不要只凭交付说明盲审！请亲自读取修改后的代码、运行测试或验证命令，再以实测结果为准逐条核对验收标准。")
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _multimodal_user_content(text: str, images: list[dict] | None) -> str | list[dict]:
    if not images:
        return text
    parts: list[dict] = [{"type": "text", "text": text}]
    for img in images[:6]:
        url = (img.get("data_url") or img.get("url") or "").strip()
        if url:
            parts.append({"type": "image_url", "image_url": {"url": url}})
    return parts if len(parts) > 1 else text


def planner_messages(task: str, history: list[dict], tool_hint: str = "",
                     executor_tools: list[str] | None = None,
                     user_comment: str | None = None,
                     images: list[dict] | None = None) -> list[dict]:
    system = (
        "你是一位资深软件架构师，当前处于「规划模式（Plan Mode）」。\n"
        "你的任务是先用只读工具深入调研代码库，摸清相关文件、现有约定、依赖关系与测试方式，"
        "然后产出一份简洁、清晰、可落地的执行计划（包含目标、涉及文件、分步修改方案、边界风险与验证命令）。\n"
        "不要修改文件，不要执行写操作。使用与用户相同的语言。\n\n"
        f"今天的日期：{date.today().isoformat()}。"
    )
    if tool_hint:
        system += "\n\n## 可用工具（只读调研）\n" + tool_hint
    user = f"{format_history(history)}## 用户任务\n{task}\n\n{executor_tools_note(executor_tools or [])}"
    if user_comment:
        user += f"\n\n## 用户的补充修改意见（最高优先级）\n{user_comment}"
    return [{"role": "system", "content": system}, {"role": "user", "content": _multimodal_user_content(user, images)}]


def subagent_messages(task: str, tool_hint: str = "", read_only: bool = True) -> list[dict]:
    mode_note = "你被限制为只读调研/审查子智能体，不得修改文件。" if read_only else "你可以按需修改文件并运行验证命令。"
    system = (
        "你是一个聚焦子任务的子智能体（Subagent）。主智能体把下面这项独立子任务委托给你。\n"
        f"{mode_note}\n"
        "请高效使用工具收集准确证据，最后输出精炼、结构化、可直接供主智能体使用的结论（带上精确文件路径和行号），不要冗长寒暄。\n\n"
        f"今天的日期：{date.today().isoformat()}。"
    )
    if tool_hint:
        system += "\n\n## 可用工具\n" + tool_hint
    return [{"role": "system", "content": system}, {"role": "user", "content": task}]


def direct_messages(task: str, history: list[dict], tool_hint: str = "",
                    images: list[dict] | None = None) -> list[dict]:
    if tool_hint:
        system = prompt("agent") + "\n\n## 可用工具\n" + tool_hint
    else:
        system = (
            "你是一个专业、简洁、乐于助人的助手。使用与用户相同的语言回答。\n\n"
            "这次会话**没有绑定项目文件夹（工作区）**，所以你现在没有读写文件、执行命令的工具。"
            "如果用户要求创建或修改文件、运行命令，先用一句话说明：请在界面左上角的文件夹选择器里选择一个项目文件夹，"
            "然后重新发送这条消息，智能体就会直接把文件写进去。不要让用户手动复制粘贴保存，除非用户明确要求；"
            "也不要声称自己永远无法操作文件。\n\n"
            f"今天的日期：{date.today().isoformat()}。")
    msgs: list[dict] = [{"role": "system", "content": system}]
    for turn in history:
        msgs.append({"role": "user", "content": turn.get("user", "")})
        reply = turn.get("assistant", "")
        if turn.get("summary"):      # 让智能体记得上一轮读过、改过哪些文件，跑过哪些命令
            reply += f"\n\n（这一轮的操作记录）\n{turn['summary']}"
        msgs.append({"role": "assistant", "content": reply})
    msgs.append({"role": "user", "content": _multimodal_user_content(task, images)})
    return msgs


def spec_json(spec: ExecutionSpec) -> str:
    return json.dumps(spec.model_dump(), ensure_ascii=False)
