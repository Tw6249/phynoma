import asyncio
from pathlib import Path

from studio.api.runs import RunManager
from studio.core.contracts import RunConfig
from studio.store.db import Store, compact_events
from tests.fakes import SPEC, FakeGateway


async def drain(mgr: RunManager, rid: str, after: int = 0) -> list[dict]:
    out = []
    async for e in mgr.stream(rid, after):
        if e is not None:
            out.append(e)
    return out


def setup(tmp_path: Path, gw: FakeGateway):
    store = Store(tmp_path / "t.db")
    mgr = RunManager(store, gw, tmp_path / "ws")  # type: ignore[arg-type]
    conv = store.create_conversation("测试")
    return store, mgr, conv


async def test_collab_run_completes_and_stream_ends(tmp_path):
    gw = FakeGateway()
    store, mgr, conv = setup(tmp_path, gw)
    run = mgr.start(conv["id"], "写诗", RunConfig())
    evs = await asyncio.wait_for(drain(mgr, run["id"]), 5)
    assert evs[-1]["type"] == "done" and evs[-1]["data"]["status"] == "completed"
    assert [e["seq"] for e in evs] == list(range(1, len(evs) + 1))
    r = store.get_run(run["id"])
    assert r["status"] == "completed" and "床前明月光" in r["final_output"] and r["cost_usd"] > 0


async def test_approval_pause_edit_and_resume(tmp_path):
    gw = FakeGateway()
    store, mgr, conv = setup(tmp_path, gw)
    run = mgr.start(conv["id"], "写诗", RunConfig(require_approval=True))
    evs = await asyncio.wait_for(drain(mgr, run["id"]), 5)
    assert evs[-1]["type"] == "await_approval"
    assert store.get_run(run["id"])["status"] == "awaiting_approval"
    assert "executor" not in gw.roles_called()

    # 模拟服务重启：新的管理器只靠数据库里的规格书继续
    mgr2 = RunManager(store, gw, tmp_path / "ws")  # type: ignore[arg-type]
    mgr2.recover()
    assert store.get_run(run["id"])["status"] == "awaiting_approval", "等待审批的运行不应被当作孤儿"
    edited = SPEC.model_copy(update={"steps": ["改过的步骤ABC"]})
    mgr2.approve(run["id"], edited)
    more = await asyncio.wait_for(drain(mgr2, run["id"], evs[-1]["seq"]), 5)
    assert more[-1]["type"] == "done" and more[-1]["data"]["status"] == "completed"
    assert more[0]["type"] == "spec_approved" and more[0]["data"]["edited"] is True
    assert more[0]["data"]["spec"]["steps"] == ["改过的步骤ABC"]
    exec_blob = "".join(m["content"] for r, ms in gw.calls if r == "executor" for m in ms)
    assert "改过的步骤ABC" in exec_blob
    step_ids = [e["data"]["step_id"] for e in evs + more if e["type"] == "step_start"]
    assert len(step_ids) == len(set(step_ids)), "续跑后 step_id 不能重复"


async def test_revise_reruns_deliberation_with_comment(tmp_path):
    gw = FakeGateway()
    store, mgr, conv = setup(tmp_path, gw)
    run = mgr.start(conv["id"], "写诗", RunConfig(require_approval=True, max_rounds=1))
    evs = await asyncio.wait_for(drain(mgr, run["id"]), 5)
    mgr.revise(run["id"], "要写成七言")
    more = await asyncio.wait_for(drain(mgr, run["id"], evs[-1]["seq"]), 5)
    assert more[-1]["type"] == "await_approval"
    explorer_msgs = [ms for r, ms in gw.calls if r == "explorer"]
    assert "要写成七言" in explorer_msgs[-1][1]["content"] and "你的上一稿" in explorer_msgs[-1][1]["content"]


async def test_cancel_marks_cancelled(tmp_path):
    gw = FakeGateway(delay=0.3)
    store, mgr, conv = setup(tmp_path, gw)
    run = mgr.start(conv["id"], "写诗", RunConfig())
    await asyncio.sleep(0.2)
    await mgr.cancel(run["id"])
    evs = await asyncio.wait_for(drain(mgr, run["id"]), 5)
    assert evs[-1]["data"]["status"] == "cancelled"
    assert store.get_run(run["id"])["status"] == "cancelled"


async def test_history_contains_only_final_outputs(tmp_path):
    gw = FakeGateway()
    store, mgr, conv = setup(tmp_path, gw)
    r1 = mgr.start(conv["id"], "第一问", RunConfig(mode="direct"))
    await asyncio.wait_for(drain(mgr, r1["id"]), 5)
    r2 = mgr.start(conv["id"], "第二问", RunConfig())
    await asyncio.wait_for(drain(mgr, r2["id"]), 5)
    explorer_msg = [ms for r, ms in gw.calls if r == "explorer"][0][1]["content"]
    assert "第一问" in explorer_msg and "之前的对话" in explorer_msg


async def test_orphaned_running_runs_are_failed_on_recover(tmp_path):
    gw = FakeGateway()
    store, mgr, conv = setup(tmp_path, gw)
    run = store.create_run(conv["id"], "x", RunConfig().model_dump())   # 没有任务驱动
    mgr.recover()
    assert store.get_run(run["id"])["status"] == "failed"
    evs = await asyncio.wait_for(drain(mgr, run["id"]), 2)
    assert evs[-1]["type"] == "done"


def test_compact_events_merges_adjacent_and_preserves_tool_boundaries():
    raw = [
        {"seq": 1, "type": "step_start", "data": {"step_id": 1, "role": "direct"}, "ts": 10.0},
        {"seq": 2, "type": "reasoning", "data": {"step_id": 1, "role": "direct", "delta": "先想"}, "ts": 10.1},
        {"seq": 3, "type": "reasoning", "data": {"step_id": 1, "role": "direct", "delta": "一步"}, "ts": 10.2},
        {"seq": 4, "type": "token", "data": {"step_id": 1, "role": "direct", "delta": "你好"}, "ts": 10.3},
        {"seq": 5, "type": "token", "data": {"step_id": 1, "role": "direct", "delta": "，世界"}, "ts": 10.4},
        {"seq": 6, "type": "tool_call", "data": {"step_id": 1, "id": "t1", "tool": "read_file"}, "ts": 10.5},
        {"seq": 7, "type": "token", "data": {"step_id": 1, "role": "direct", "delta": "读取"}, "ts": 10.6},
        {"seq": 8, "type": "token", "data": {"step_id": 1, "role": "direct", "delta": "完成"}, "ts": 10.7},
        {"seq": 9, "type": "token", "data": {"step_id": 2, "role": "critic", "delta": "另一段"}, "ts": 10.8},
    ]
    out = compact_events(raw)
    assert [e["type"] for e in out] == ["step_start", "reasoning", "token", "tool_call", "token", "token"]
    assert out[1]["seq"] == 3 and out[1]["data"]["delta"] == "先想一步"
    assert out[2]["seq"] == 5 and out[2]["data"]["delta"] == "你好，世界"
    assert out[3]["seq"] == 6 and out[3]["data"]["id"] == "t1"
    assert out[4]["seq"] == 8 and out[4]["data"]["delta"] == "读取完成"
    assert out[5]["seq"] == 9 and out[5]["data"]["step_id"] == 2


def test_events_for_runs_returns_compacted_batches(tmp_path):
    store = Store(tmp_path / "batch.db")
    conv = store.create_conversation("批量查询")
    r1 = store.create_run(conv["id"], "第一轮", RunConfig().model_dump())
    r2 = store.create_run(conv["id"], "第二轮", RunConfig().model_dump())
    store.append_event(r1["id"], "token", {"step_id": 1, "role": "direct", "delta": "A"})
    store.append_event(r1["id"], "token", {"step_id": 1, "role": "direct", "delta": "B"})
    store.append_event(r2["id"], "token", {"step_id": 1, "role": "direct", "delta": "C"})
    store.append_event(r2["id"], "done", {"status": "completed"})

    batched = store.events_for_runs([r1["id"], r2["id"]], compact=True)
    assert len(batched[r1["id"]]) == 1
    assert batched[r1["id"]][0]["data"]["delta"] == "AB"
    assert batched[r1["id"]][0]["seq"] == 2
    assert [e["type"] for e in batched[r2["id"]]] == ["token", "done"]
    assert len(store.events(r1["id"], compact=False)) == 2
