"""编码评估：同一批带隐藏测试的小项目任务，比较不同的「谁来动手」组合。

    python -m eval.coding.run_coding_eval [--arms a,b] [--tasks id1,id2] [--concurrency 4] [--repeat 1]

每个 (任务, 组合)：
  1. 把 tasks/<id>/repo 复制到临时工作区，走与界面完全相同的生产路径（RunManager → 工具 / Codex → 快照）。
  2. 运行结束后把 hidden_tests 复制到工作区的 _eval_tests/，用 pytest 打分：通过率、是否全部通过。
  3. 记录成本（按 Magpie 目录价与实际命中模型）、耗时、token、工具调用次数。

安全：评估用独立的 Key（不占应用每周额度）；智能体的命令用 backend/.venv 的 Python（带 pytest）；
设置 PIP_NO_INDEX=1，禁止下载安装任何包。
输出：eval/results/coding-<时间>/{report.md, results.json, runs/<组合>/<任务>/}
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

from studio.api.runs import RunManager
from studio.core import codex
from studio.core.contracts import Lineup, RoleConfig, RunConfig
from studio.core.gateway import MagpieGateway
from studio.store.db import Store

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[1]
VENV_SCRIPTS = BACKEND / ".venv" / ("Scripts" if os.name == "nt" else "bin")
VENV_PY = VENV_SCRIPTS / ("python.exe" if os.name == "nt" else "python")
EVAL_KEY = "magpie-multiagent-studio-eval"

SOL = "my-gpt/gpt-6.2-sol"
DS_PRO = "deepseek/deepseek-v4-pro"


def _direct(model: str, effort: str | None, **kw) -> RunConfig:
    return RunConfig(mode="direct", lineup=Lineup(direct=RoleConfig(model=model, effort=effort)), budget_usd=2.0, **kw)


ARMS: dict[str, RunConfig] = {
    # 内置智能体循环：两个模型，分离「模型」与「执行框架」的影响
    "agent-deepseek": _direct(DS_PRO, "high", permission="full"),
    "agent-sol": _direct(SOL, "medium", permission="full"),
    # 轻量 Plan Mode：先只读探索规划，再进入执行与验证
    "plan-deepseek": RunConfig(mode="plan", permission="full", budget_usd=2.0, verify=True,
                               lineup=Lineup(explorer=RoleConfig(model=DS_PRO, effort="high"),
                                             executor=RoleConfig(model=DS_PRO, effort="high"))),
    "plan-sol": RunConfig(mode="plan", permission="full", budget_usd=2.0, verify=True,
                          lineup=Lineup(explorer=RoleConfig(model=SOL, effort="medium"),
                                        executor=RoleConfig(model=SOL, effort="medium"))),
    # Codex CLI：同一个 Sol，命令在 Codex 的沙箱里（workspace-write，不逐条询问）
    "codex-sol": _direct(SOL, "medium", permission="workspace", engine="codex"),
    # Codex + DeepSeek：分离「Codex 框架」与「模型价格」对成本的影响
    "codex-deepseek": _direct(DS_PRO, "high", permission="workspace", engine="codex"),
    # 协作：默认阵容（执行者是 DeepSeek Flash），以及执行交给 Codex(Sol)
    "collab": RunConfig(mode="collab", permission="full", max_rounds=2, budget_usd=2.0),
    "collab-codex": RunConfig(mode="collab", permission="workspace", engine="codex", max_rounds=2, budget_usd=2.0,
                              lineup=Lineup(executor=RoleConfig(model=SOL, effort="medium"))),
}


def load_tasks(only: set[str] | None) -> list[dict]:
    tasks = []
    for d in sorted((HERE / "tasks").iterdir()):
        if not (d / "task.md").exists() or (only and d.name not in only):
            continue
        meta = {}
        if (d / "meta.yaml").exists():
            import yaml
            meta = yaml.safe_load((d / "meta.yaml").read_text(encoding="utf-8")) or {}
        tasks.append({"id": d.name, "dir": d, "task": (d / "task.md").read_text(encoding="utf-8").strip(), **meta})
    return tasks


def score(ws: Path, hidden: Path) -> dict:
    dst = ws / "_eval_tests"
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(hidden, dst)
    xml = ws / "_eval_junit.xml"
    try:
        p = subprocess.run([str(VENV_PY), "-m", "pytest", "_eval_tests", "-q", "-p", "no:cacheprovider",
                            f"--junitxml={xml}"], cwd=ws, capture_output=True, timeout=180,
                           env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        out = p.stdout.decode("utf-8", "replace")[-3000:]
    except subprocess.TimeoutExpired:
        return {"total": 0, "passed": 0, "rate": 0.0, "solved": False, "note": "测试超时"}
    total = passed = 0
    if xml.exists():
        root = ET.parse(xml).getroot()
        suites = [root] if root.tag == "testsuite" else list(root)
        for s in suites:
            t = int(s.get("tests", 0))
            bad = int(s.get("failures", 0)) + int(s.get("errors", 0)) + int(s.get("skipped", 0))
            total += t
            passed += t - bad
    return {"total": total, "passed": passed, "rate": passed / total if total else 0.0,
            "solved": total > 0 and passed == total, "pytest_tail": out}


async def run_one(gw: MagpieGateway, task: dict, arm: str, cfg: RunConfig, out_root: Path, rep: int) -> dict:
    case_dir = out_root / "runs" / arm / f"{task['id']}{f'.r{rep}' if rep else ''}"
    ws = case_dir / "ws"
    shutil.copytree(task["dir"] / "repo", ws)
    store = Store(case_dir / "studio.db")
    mgr = RunManager(store, gw, case_dir / "snap")
    store.touch_workspace(str(ws.resolve()))
    conv = store.create_conversation(task["id"], str(ws.resolve()))
    t0 = time.monotonic()
    run = mgr.start(conv["id"], task["task"], cfg)
    done: dict = {}
    tools = 0
    last_seq = 0
    try:
        while True:
            saw_await = False
            async for e in mgr.stream(run["id"], last_seq):
                if e is None:
                    continue
                last_seq = e["seq"]
                if e["type"] == "approval_request":          # 评估里不应出现；出现就拒绝
                    mgr.resolve_approval(run["id"], e["data"]["approval_id"], "deny")
                elif e["type"] == "question_request":
                    opts = e["data"].get("options") or []
                    mgr.answer_question(run["id"], e["data"]["question_id"], opts[0] if opts else "按最佳实践自行决定")
                elif e["type"] == "await_approval":
                    saw_await = True
                elif e["type"] == "tool_call" and e["data"].get("status") not in ("running", "awaiting_approval"):
                    tools += 1
                elif e["type"] == "done":
                    done = e["data"]
            if saw_await and not done:
                mgr.approve(run["id"], None)
                continue
            break
    except Exception as ex:  # noqa: BLE001
        done = {"status": "failed", "error": f"{type(ex).__name__}: {ex}"}
    seconds = round(time.monotonic() - t0, 1)
    s = await asyncio.to_thread(score, ws, task["dir"] / "hidden_tests")
    (case_dir / "final.md").write_text(done.get("final_output") or done.get("error") or "", encoding="utf-8")
    return {"task": task["id"], "arm": arm, "rep": rep, "status": done.get("status"), "error": done.get("error"),
            "cost": done.get("cost_usd") or 0.0, "cost_unknown": done.get("cost_unknown"), "tokens": done.get("tokens"),
            "seconds": seconds, "tool_calls": tools, "difficulty": task.get("difficulty"),
            "category": task.get("category"), **{k: v for k, v in s.items() if k != "pytest_tail"},
            "pytest_tail": s.get("pytest_tail", "")[-800:]}


def report(results: list[dict], arms: list[str], tasks: list[dict]) -> str:
    lines = ["# 编码评估\n", f"{datetime.now():%Y-%m-%d %H:%M}，{len(tasks)} 道题 × {len(arms)} 种组合。"
             "「解决」= 隐藏测试全部通过。\n", "## 汇总\n",
             "| 组合 | 解决 | 平均通过率 | 总成本 | 平均耗时 | 平均工具调用 | 失败/异常 |", "|---|---:|---:|---:|---:|---:|---:|"]
    for arm in arms:
        rs = [r for r in results if r["arm"] == arm]
        if not rs:
            continue
        solved = sum(r["solved"] for r in rs)
        lines.append(f"| {arm} | {solved}/{len(rs)} | {sum(r['rate'] for r in rs) / len(rs):.0%} | "
                     f"${sum(r['cost'] for r in rs):.3f} | {sum(r['seconds'] for r in rs) / len(rs):.0f}s | "
                     f"{sum(r['tool_calls'] for r in rs) / len(rs):.1f} | "
                     f"{sum(r['status'] != 'completed' for r in rs)} |")
    lines += ["\n## 逐题（通过数/总数 · 成本 · 耗时）\n", "| 题目 | 难度 | " + " | ".join(arms) + " |",
              "|---|---|" + "---|" * len(arms)]
    for t in tasks:
        cells = []
        for arm in arms:
            rs = [r for r in results if r["arm"] == arm and r["task"] == t["id"]]
            if not rs:
                cells.append("-")
                continue
            r = rs[0]
            mark = "✅" if r["solved"] else ("⚠️" if r["status"] != "completed" else "❌")
            cells.append(f"{mark} {r['passed']}/{r['total']} · ${r['cost']:.3f} · {r['seconds']:.0f}s")
        lines.append(f"| {t['id']} | {t.get('difficulty', '')} | " + " | ".join(cells) + " |")
    errs = [r for r in results if r["status"] != "completed"]
    if errs:
        lines.append("\n## 未正常完成的运行\n")
        lines += [f"- {r['arm']} / {r['task']}：{r['status']} {(r['error'] or '')[:300]}" for r in errs]
    return "\n".join(lines) + "\n"


async def main_async(a: argparse.Namespace) -> None:
    arms = [x for x in (a.arms.split(",") if a.arms else ARMS) if x in ARMS]
    if any(ARMS[x].engine == "codex" for x in arms) and not codex.available():
        sys.exit("本机没有 Codex CLI，去掉 codex 相关组合再跑。")
    tasks = load_tasks(set(a.tasks.split(",")) if a.tasks else None)
    out_root = HERE.parent / "results" / f"coding-{datetime.now():%Y%m%d-%H%M%S}"
    out_root.mkdir(parents=True)
    # 智能体的命令用 venv 的 Python（带 pytest），并禁止下载安装包
    os.environ["PATH"] = str(VENV_SCRIPTS) + os.pathsep + os.environ.get("PATH", "")
    os.environ.update(PIP_NO_INDEX="1", PIP_DISABLE_PIP_VERSION_CHECK="1", PYTHONDONTWRITEBYTECODE="1")
    gw = MagpieGateway(key=EVAL_KEY)
    sem = asyncio.Semaphore(a.concurrency)
    results: list[dict] = []

    async def one(task: dict, arm: str, rep: int) -> None:
        async with sem:
            r = await run_one(gw, task, arm, ARMS[arm], out_root, rep)
            results.append(r)
            print(f"{'✅' if r['solved'] else '❌'} {arm:14s} {task['id']:24s} {r['passed']}/{r['total']}  "
                  f"${r['cost']:.3f}  {r['seconds']:.0f}s  {r['status']}", flush=True)
            (out_root / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")

    jobs = [one(t, arm, rep) for rep in range(a.repeat) for t in tasks for arm in arms]
    await asyncio.gather(*jobs)
    await gw.aclose()
    (out_root / "report.md").write_text(report(results, arms, tasks), encoding="utf-8")
    print(f"\n报告：{out_root / 'report.md'}")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("--arms", help="逗号分隔：" + ",".join(ARMS))
    p.add_argument("--tasks", help="逗号分隔的题目 id，默认全部")
    p.add_argument("--concurrency", type=int, default=4)
    p.add_argument("--repeat", type=int, default=1)
    asyncio.run(main_async(p.parse_args()))


if __name__ == "__main__":
    main()
