"""M1 价值评估：协作管线 vs 单模型直答。

    python -m eval.run_eval [--tasks eval/tasks.yaml] [--only id1,id2] [--concurrency 3] [--judge MODEL]

输出到 eval/results/<时间戳>/：
  blind.md   打乱 A/B 顺序的对照，供你盲评（在每题末尾写下 A / B / 平）
  key.json   A/B 对应关系（盲评完再看）
  stats.md   每题两种方式的成本、耗时、token；可选的模型初评结果
  raw/       每题的原始输出
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
import time
from datetime import datetime
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from studio.core import pipeline
from studio.core.contracts import RunConfig
from studio.core.gateway import MagpieGateway

HERE = Path(__file__).resolve().parent


class Judgement(BaseModel):
    winner: str = Field(description="A、B 或 tie")
    reason: str = Field(description="一两句话的理由")


JUDGE_SYSTEM = """你是严格公正的评审。比较两份针对同一任务的回答，判断哪一份对提出任务的人更有用。
考虑：是否完整满足任务要求、内容是否正确可靠、是否具体可执行、表达是否清晰。不要因为篇幅更长就偏好某一份。
winner 只能是 "A"、"B" 或 "tie"。"""


async def run_arm(gw: MagpieGateway, task: str, mode: str, tag: str) -> dict:
    async def emit(t, d):
        pass

    ctx = pipeline.RunContext(run_id=f"eval-{tag}-{mode}-{int(time.time())}", gateway=gw,
                              config=RunConfig(mode=mode, budget_usd=1.5), emit=emit)
    t0 = time.monotonic()
    try:
        if mode == "direct":
            out = await pipeline.direct(ctx, task, [])
        else:
            d = await pipeline.deliberate(ctx, task, [])
            out = await pipeline.execute(ctx, d.spec)
        err = None
    except Exception as e:  # noqa: BLE001
        out, err = "", f"{type(e).__name__}: {e}"
    return {"output": out, "error": err, "cost": ctx.spent_usd, "tokens": ctx.tokens,
            "seconds": round(time.monotonic() - t0, 1), "cost_unknown": ctx.cost_unknown}


async def judge(gw: MagpieGateway, model: str, task: str, a: str, b: str) -> Judgement:
    msgs = [{"role": "system", "content": JUDGE_SYSTEM},
            {"role": "user", "content": f"## 任务\n{task}\n\n## 回答 A\n{a}\n\n## 回答 B\n{b}"}]
    j, _ = await gw.structured(model, msgs, Judgement, session=f"eval-judge-{int(time.time())}", effort="medium")
    return j  # type: ignore[return-value]


async def main_async(a: argparse.Namespace) -> None:
    tasks = yaml.safe_load(Path(a.tasks).read_text(encoding="utf-8"))
    if a.only:
        keep = set(a.only.split(","))
        tasks = [t for t in tasks if t["id"] in keep]
    out_dir = HERE / "results" / datetime.now().strftime("%Y%m%d-%H%M%S")
    (out_dir / "raw").mkdir(parents=True)
    gw = MagpieGateway()
    sem = asyncio.Semaphore(a.concurrency)
    rng = random.Random(a.seed)

    async def one(t: dict) -> dict:
        async with sem:
            print(f"▶ {t['id']}", flush=True)
            direct, collab = await asyncio.gather(run_arm(gw, t["task"], "direct", t["id"]),
                                                  run_arm(gw, t["task"], "collab", t["id"]))
            for name, r in (("direct", direct), ("collab", collab)):
                (out_dir / "raw" / f"{t['id']}.{name}.md").write_text(r["output"] or f"（失败）{r['error']}",
                                                                      encoding="utf-8")
            res = {"id": t["id"], "task": t["task"], "direct": direct, "collab": collab}
            if a.judge and direct["output"] and collab["output"]:
                try:
                    j1 = await judge(gw, a.judge, t["task"], collab["output"], direct["output"])  # A=协作
                    j2 = await judge(gw, a.judge, t["task"], direct["output"], collab["output"])  # A=直答
                    v1 = {"A": "collab", "B": "direct"}.get(j1.winner, "tie")
                    v2 = {"A": "direct", "B": "collab"}.get(j2.winner, "tie")
                    res["judge"] = {"verdict": v1 if v1 == v2 else "tie", "orders": [v1, v2],
                                    "reasons": [j1.reason, j2.reason]}
                except Exception as e:  # noqa: BLE001
                    res["judge"] = {"verdict": "error", "reasons": [str(e)]}
            print(f"✓ {t['id']}  direct ${direct['cost']:.4f} {direct['seconds']}s | "
                  f"collab ${collab['cost']:.4f} {collab['seconds']}s"
                  + (f" | 初评 {res['judge']['verdict']}" if "judge" in res else ""), flush=True)
            return res

    results = await asyncio.gather(*(one(t) for t in tasks))
    await gw.aclose()

    key, blind = {}, ["# 盲评：协作管线 vs 单模型直答\n",
                      "每题读完两份回答后，在「你的选择」后写 A、B 或 平。全部写完再打开 key.json 对答案。\n"]
    for i, r in enumerate(results, 1):
        flip = rng.random() < 0.5
        a_arm, b_arm = ("collab", "direct") if flip else ("direct", "collab")
        key[r["id"]] = {"A": a_arm, "B": b_arm}
        blind += [f"\n---\n\n## {i}. {r['id']}\n\n**任务：** {r['task']}\n",
                  f"\n### 回答 A\n\n{r[a_arm]['output'] or '（失败）'}\n",
                  f"\n### 回答 B\n\n{r[b_arm]['output'] or '（失败）'}\n",
                  "\n**你的选择：** \n"]
    (out_dir / "blind.md").write_text("".join(blind), encoding="utf-8")
    (out_dir / "key.json").write_text(json.dumps(key, ensure_ascii=False, indent=2), encoding="utf-8")

    rows = ["| 任务 | 直答 $ | 直答 s | 协作 $ | 协作 s | 协作/直答 成本 | 模型初评 |", "|---|---:|---:|---:|---:|---:|---|"]
    tot = {"d$": 0.0, "c$": 0.0, "ds": 0.0, "cs": 0.0}
    wins = {"collab": 0, "direct": 0, "tie": 0, "error": 0}
    for r in results:
        d, c = r["direct"], r["collab"]
        tot["d$"] += d["cost"]; tot["c$"] += c["cost"]; tot["ds"] += d["seconds"]; tot["cs"] += c["seconds"]
        ratio = f"{c['cost'] / d['cost']:.1f}×" if d["cost"] else "-"
        jv = r.get("judge", {}).get("verdict", "-")
        if jv in wins:
            wins[jv] += 1
        err = " ⚠" if (d["error"] or c["error"]) else ""
        rows.append(f"| {r['id']}{err} | {d['cost']:.4f} | {d['seconds']} | {c['cost']:.4f} | {c['seconds']} | "
                    f"{ratio} | {jv} |")
    n = len(results) or 1
    stats = ["# 评估统计\n", "\n".join(rows),
             f"\n\n**合计**：直答 ${tot['d$']:.4f} / 平均 {tot['ds'] / n:.0f}s；协作 ${tot['c$']:.4f} / 平均 {tot['cs'] / n:.0f}s\n"]
    if a.judge:
        stats.append(f"\n**模型初评（{a.judge}，交换顺序各评一次，不一致记为平）**：协作胜 {wins['collab']}，"
                     f"直答胜 {wins['direct']}，平 {wins['tie']}" + (f"，出错 {wins['error']}" if wins['error'] else "")
                     + "\n\n> 初评只是参考信号；是否进入下一阶段以你在 blind.md 里的盲评为准。\n")
        for r in results:
            if "judge" in r:
                stats.append(f"\n- **{r['id']}**：{r['judge']['verdict']} — " + " / ".join(r["judge"]["reasons"]))
    errors = [f"- {r['id']} {arm}: {r[arm]['error']}" for r in results for arm in ("direct", "collab") if r[arm]["error"]]
    if errors:
        stats.append("\n\n## 失败\n" + "\n".join(errors))
    (out_dir / "stats.md").write_text("".join(stats), encoding="utf-8")
    (out_dir / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n结果在 {out_dir}")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("--tasks", default=str(HERE / "tasks.yaml"))
    p.add_argument("--only")
    p.add_argument("--concurrency", type=int, default=3)
    p.add_argument("--judge", help="可选：用于初评的第三方模型，例如 my-gpt/gpt-6.2-astra")
    p.add_argument("--seed", type=int, default=7)
    asyncio.run(main_async(p.parse_args()))


if __name__ == "__main__":
    main()
