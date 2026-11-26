"""命令行入口：python -m studio.cli "任务" [选项]

在终端里分色打印辩论过程与最终交付，结束时打印成本。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import uuid
from pathlib import Path

from .core import pipeline, roles
from .core.contracts import ExecutionSpec, Lineup, RoleConfig, RunConfig
from .core.gateway import MagpieGateway
from .core.roles import spec_markdown
from .core.tools import ToolBox
from .modes import ModeRequest, ModeRuntime, ResumeRequest, default_registry
from .workspace.changes import ChangeTracker
from .workspace.fs import Workspace

COLORS = {"explorer": "\033[95m", "critic": "\033[96m", "converger": "\033[94m", "executor": "\033[92m",
          "verifier": "\033[93m", "direct": "\033[92m", "planner": "\033[95m", "subagent": "\033[96m"}
NAMES = {"explorer": "发散", "critic": "评审", "converger": "收敛", "executor": "执行", "verifier": "验收",
         "direct": "直答", "planner": "规划", "subagent": "子智能体"}
DIM, BOLD, RESET, YELLOW, RED = "\033[2m", "\033[1m", "\033[0m", "\033[93m", "\033[91m"
SNAPSHOTS = Path(os.getenv("STUDIO_DATA", Path(__file__).resolve().parents[2] / "data")) / "snapshots"


def printer(show_tokens: bool):
    async def emit(t: str, d: dict) -> None:
        role = d.get("role", "")
        c = COLORS.get(role, "")
        if t == "step_start":
            rnd = f" · 第 {d['round']} 轮" if d.get("round") else ""
            print(f"\n{c}{BOLD}▶ {NAMES.get(role, role)}{rnd} · {d.get('label', '')}{RESET} {DIM}[{d['model']}]{RESET}")
        elif t == "route_resolved":
            print(f"{DIM}  ↳ 命中 {d['picked']}{RESET}")
        elif t == "token" and show_tokens:
            print(f"{c}{d['delta']}{RESET}", end="", flush=True)
        elif t == "tool_call":
            if d["status"] == "running":
                print(f"\n{DIM}  🔧 {d['tool']} {json.dumps(d['args'], ensure_ascii=False)[:120]}{RESET}")
            elif d["status"] in ("denied", "error"):
                print(f"{YELLOW}  ↳ {d['status']}: {(d.get('preview') or '')[:160]}{RESET}")
        elif t == "tool_output" and show_tokens:
            print(f"{DIM}{d['text']}{RESET}", end="", flush=True)
        elif t == "step_end":
            cost = f"${d['cost_usd']:.4f}" if d.get("cost_usd") is not None else "价格未知"
            u = d["usage"]
            print(f"\n{DIM}  ✓ {d['model']} · 入 {u['prompt']} / 出 {u['completion']} tok · {cost} · "
                  f"{d['ms'] / 1000:.1f}s{RESET}")
        elif t == "verdict":
            mark = "✅ 通过" if d["passed"] else "❌ 打回"
            print(f"{c}  评分 {d['score']}/10 {mark}{RESET}")
            for i in d["issues"]:
                print(f"{c}  - [{i['severity']}] {i['problem']}{RESET}")
        elif t == "spec_ready":
            tag = f"{YELLOW}（强制收敛）{RESET}" if d["forced"] else ""
            print(f"\n{BOLD}📋 规格书已就绪{tag}{RESET}")
            print(DIM + spec_markdown(ExecutionSpec(**d["spec"])) + RESET)
            for r in d["spec"]["unresolved_risks"]:
                print(f"{YELLOW}  ⚠ {r}{RESET}")
        elif t == "verification":
            print(f"{COLORS['verifier']}  验收{'通过' if d['passed'] else '未通过'}："
                  f"{sum(c['met'] for c in d['checks'])}/{len(d['checks'])}{RESET}")
    return emit


async def main_async(a: argparse.Namespace) -> int:
    gw = MagpieGateway()
    try:
        hello = await gw.hello()
        if not hello:
            print(f"{RED}找不到 Magpie 网关（{gw.root}）。请先启动 Magpie。{RESET}")
            return 2
        lineup = Lineup()
        for role in ("explorer", "critic", "executor"):
            if m := getattr(a, role):
                setattr(lineup, role, RoleConfig(model=m, effort=getattr(lineup, role).effort,
                                                 temperature=getattr(lineup, role).temperature))
        cfg = RunConfig(mode=a.mode, lineup=lineup, max_rounds=a.rounds, pass_score=a.pass_score,
                        require_approval=a.approve, verify=a.verify, tools=a.tools, budget_usd=a.budget,
                        permission=a.permission, engine=a.engine)
        registry = default_registry()
        mode = registry.require(cfg.mode)
        caps = mode.spec.capabilities
        run_id = f"cli-{uuid.uuid4().hex[:10]}"
        emit = printer(not a.quiet and not a.json)
        ws = Workspace(a.workspace) if a.workspace else None
        tracker = ChangeTracker(SNAPSHOTS, run_id, ws) if (ws and caps.tracks_file_changes) else None

        async def approve(d: dict) -> str:
            if a.json:
                return "deny"
            prefix = d.get("prefix") or ""
            ans = await asyncio.to_thread(
                input,
                f"\n{YELLOW}执行命令？{RESET} {d['command']}\n[y=批准 / p=允许前缀({prefix}) / a=本次都批准 / n=拒绝] ",
            )
            return {"y": "approve", "p": "allow_prefix", "a": "always"}.get(ans.strip().lower(), "deny")

        toolbox = ToolBox(
            gw, run_id, web_search="web_search" in cfg.tools, workspace=ws,
            permission=caps.forced_permission or a.permission,
            tracker=tracker, emit=emit, approve=approve, spill_dir=SNAPSHOTS / run_id / "outputs",
        )
        ctx = pipeline.RunContext(
            run_id=run_id, gateway=gw, config=cfg, emit=emit, toolbox=toolbox,
            instructions=roles.load_instructions(ws.root) if (ws and caps.load_instructions) else "",
        )

        async def delegate(sub_task: str, read_only: bool, model: str | None, call_id: str) -> str:
            return await pipeline.run_subagent(ctx, sub_task, read_only=read_only, model=model, call_id=call_id)

        if caps.allow_delegate:
            toolbox.delegate_fn = delegate
        if not a.json:
            print(f"{DIM}Magpie {hello.get('version')} · run {run_id}{RESET}")
        rt = ModeRuntime(ctx=ctx, scope_key=str(ws.root) if ws else run_id)
        try:
            outcome = await mode.start(rt, ModeRequest(task=a.task, history=[], scope_key=rt.scope_key, has_workspace=bool(ws)))
            while outcome.status == "awaiting_approval":
                edited = outcome.artifact.data if outcome.artifact else None
                if a.approve and not a.json:
                    ans = input(f"\n{BOLD}批准执行？[Y/n/e=编辑 JSON] {RESET}").strip().lower()
                    if ans == "n":
                        print("已取消。")
                        return 0
                    if ans == "e" and edited is not None:
                        p = Path(f"{run_id}.artifact.json")
                        p.write_text(json.dumps(edited, ensure_ascii=False, indent=2), encoding="utf-8")
                        input(f"已写出 {p}，编辑后回车继续…")
                        edited = json.loads(p.read_text(encoding="utf-8"))
                outcome = await mode.resume(
                    rt,
                    ResumeRequest(
                        kind="approve",
                        action="execute",
                        edited_artifact=edited,
                        stored_spec=edited,
                        checkpoint=outcome.checkpoint,
                        task=a.task,
                        history=[],
                        scope_key=rt.scope_key,
                        has_workspace=bool(ws),
                    ),
                )
            output = outcome.output
        except pipeline.BudgetExceeded:
            if a.json:
                print(json.dumps({"status": "budget_exceeded", "run_id": run_id, "cost_usd": ctx.spent_usd, "tokens": ctx.tokens}, ensure_ascii=False))
            else:
                print(f"\n{RED}超出单次预算 ${cfg.budget_usd}，已停止。{RESET}")
            return 3
        finally:
            if tracker:
                await asyncio.to_thread(tracker.end_snapshot)
            await toolbox.aclose()
        changes = tracker.changes(with_content=False) if tracker else []
        if a.json:
            print(json.dumps({
                "status": "completed", "run_id": run_id, "output": output,
                "tokens": ctx.tokens, "cost_usd": ctx.spent_usd, "changes": changes,
            }, ensure_ascii=False))
        elif a.quiet:
            print("\n" + output)
        if not a.json:
            unknown = "（部分价格未知）" if ctx.cost_unknown else ""
            print(f"\n{BOLD}── 完成 · {ctx.tokens} tok · ${ctx.spent_usd:.4f}{unknown}{RESET}")
        if a.out:
            Path(a.out).write_text(output, encoding="utf-8")
        return 0
    finally:
        await gw.aclose()


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="多智能体协作（命令行）")
    p.add_argument("task")
    p.add_argument("--mode", choices=default_registry().ids(), default="collab")
    p.add_argument("--engine", choices=["builtin", "codex"], default="builtin")
    p.add_argument("--rounds", type=int, default=2)
    p.add_argument("--pass-score", type=int, default=7)
    p.add_argument("--verify", action="store_true", help="执行后按验收标准核对，不过关返工一次")
    p.add_argument("--tools", nargs="*", default=[], choices=["web_search"])
    p.add_argument("--workspace", help="项目文件夹：智能体可以读写其中的文件、执行命令")
    p.add_argument("--permission", choices=["read_only", "workspace", "full"], default="workspace",
                   help="read_only=只读；workspace=改文件自动、命令需确认；full=全部自动")
    p.add_argument("--budget", type=float, default=1.0, help="单次运行美元上限")
    p.add_argument("--approve", action="store_true", help="执行前人工确认规格书")
    p.add_argument("--explorer"), p.add_argument("--critic"), p.add_argument("--executor")
    p.add_argument("--quiet", action="store_true", help="不打印流式 token，只打印最终结果")
    p.add_argument("--json", action="store_true", help="以 JSON 格式输出结果（适用于 CI/Headless）")
    p.add_argument("--out", help="把最终交付写入文件")
    sys.exit(asyncio.run(main_async(p.parse_args())))


if __name__ == "__main__":
    main()
