import asyncio

import pytest

from studio.core import pipeline
from studio.core.contracts import Issue, RunConfig, Verdict, verdict_passed
from tests.fakes import FakeGateway


def make_ctx(gw, **cfg):
    events: list[tuple[str, dict]] = []

    async def emit(t, d):
        events.append((t, d))

    ctx = pipeline.RunContext(run_id="t", gateway=gw, config=RunConfig(**cfg), emit=emit)  # type: ignore[arg-type]
    return ctx, events


def test_verdict_passed_is_decided_by_code():
    ok = Verdict(score=8, issues=[Issue(severity="major", problem="p", fix_hint="f")], strengths=[])
    assert verdict_passed(ok, 7)
    assert not verdict_passed(ok, 9)
    blocked = Verdict(score=9, issues=[Issue(severity="blocking", problem="p", fix_hint="f")], strengths=[])
    assert not verdict_passed(blocked, 7)


async def test_passes_first_round_then_converges():
    gw = FakeGateway(scores=[8])
    ctx, events = make_ctx(gw, max_rounds=3)
    d = await pipeline.deliberate(ctx, "写诗", [])
    assert d.passed and d.rounds == 1
    assert gw.roles_called() == ["explorer", "critic", "converger"]
    types = [t for t, _ in events]
    assert types.count("step_start") == types.count("step_end") == 3
    assert ("spec_ready" in types) and not [d for t, d in events if t == "spec_ready"][0]["forced"]


async def test_revision_round_sees_previous_draft_and_issues():
    gw = FakeGateway(scores=[5, 8])
    ctx, _ = make_ctx(gw, max_rounds=3)
    await pipeline.deliberate(ctx, "写诗", [])
    explorer_calls = [m for r, m in gw.calls if r == "explorer"]
    assert len(explorer_calls) == 2
    assert "你的上一稿" in explorer_calls[1][1]["content"] and "评审意见" in explorer_calls[1][1]["content"]


async def test_forced_convergence_always_has_risks():
    gw = FakeGateway(scores=[9], blocking=True)       # 有 blocking 问题，永远不通过
    ctx, events = make_ctx(gw, max_rounds=2)
    d = await pipeline.deliberate(ctx, "写诗", [])
    assert not d.passed and d.rounds == 2
    assert d.spec.unresolved_risks, "强制收敛时风险清单不能为空"
    spec_ev = [d for t, d in events if t == "spec_ready"][0]
    assert spec_ev["forced"] is True
    converger_msg = [m for r, m in gw.calls if r == "converger"][0][1]["content"]
    assert "未通过评审" in converger_msg


async def test_executor_is_context_isolated():
    gw = FakeGateway()
    ctx, _ = make_ctx(gw)
    d = await pipeline.deliberate(ctx, "一个只有发散者和评审者知道的秘密任务描述XYZ", [])
    await pipeline.execute(ctx, d.spec)
    exec_msgs = [m for r, m in gw.calls if r == "executor"][0]
    blob = "".join(m["content"] for m in exec_msgs)
    assert "XYZ" not in blob and "方案草稿" not in blob
    assert "执行规格书" in blob


async def test_verify_triggers_one_rework():
    gw = FakeGateway(verify_fail_first=True)
    ctx, events = make_ctx(gw, verify=True)
    out = await pipeline.execute(ctx, gw.spec)
    assert gw.roles_called() == ["executor", "verifier", "executor", "verifier"]
    rework = [m for r, m in gw.calls if r == "executor"][1][1]["content"]
    assert "验收未通过" in rework and "只有三行" in rework
    assert out
    assert [d["passed"] for t, d in events if t == "verification"] == [False, True]


async def test_budget_stops_the_run():
    gw = FakeGateway(scores=[5], cost_per_call=0.4)
    ctx, _ = make_ctx(gw, budget_usd=0.5, max_rounds=3)
    with pytest.raises(pipeline.BudgetExceeded):
        await pipeline.deliberate(ctx, "写诗", [])
    assert len(gw.calls) == 2          # 发散 + 评审 花掉 0.8 后，下一步开始前即被拦下


async def test_cancel_mid_stream():
    gw = FakeGateway(delay=0.2)
    ctx, _ = make_ctx(gw)

    async def cancel_soon():
        await asyncio.sleep(0.1)
        ctx.cancel.set()

    asyncio.create_task(cancel_soon())
    with pytest.raises(pipeline.Cancelled):
        await pipeline.deliberate(ctx, "写诗", [])


async def test_tokens_are_coalesced_and_complete():
    gw = FakeGateway()
    ctx, events = make_ctx(gw, mode="direct")
    out = await pipeline.direct(ctx, "你好", [])
    streamed = "".join(d["delta"] for t, d in events if t == "token")
    assert streamed == out
