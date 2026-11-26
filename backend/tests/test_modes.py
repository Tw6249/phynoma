"""可插拔模式协议（ModeSpec / ModeRegistry）、mode_records 与 CouncilMode 端到端测试。"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from studio.api import server
from studio.api.runs import RunManager
from studio.core.contracts import Lineup, RoleConfig, RunConfig
from studio.core.gateway import CallResult, Usage
from studio.modes import (
    ApprovalActionSpec,
    ArtifactEnvelope,
    BaseMode,
    ModeCapabilities,
    ModeOutcome,
    ModeRegistry,
    ModeRequest,
    ModeRuntime,
    ModeSpec,
    ResumeRequest,
    default_registry,
)
from studio.store.db import Store
from tests.fakes import FakeGateway

H = {"x-studio-client": "1"}


def test_default_registry_order_and_require():
    reg = default_registry()
    specs = reg.list_specs()
    ids = [s.id for s in specs]
    assert ids == ["research", "discuss", "collab", "plan", "direct", "council"]
    assert all(s.tier == "primary" for s in specs[:5])
    assert specs[-1].id == "council" and specs[-1].tier == "library"
    with pytest.raises(KeyError):
        reg.require("nonexistent_mode")


def test_lineup_extra_and_fallback():
    lineup = Lineup(extra={"pi": RoleConfig(model="custom/pi-pro", effort="high")})
    assert lineup.for_role("pi").model == "custom/pi-pro"
    assert lineup.for_role("unknown_role", fallback="executor").model == lineup.executor.model
    custom_default = RoleConfig(model="custom/default", effort="low")
    assert lineup.for_role("brand_new", default=custom_default).model == "custom/default"


@pytest.mark.asyncio
async def test_council_mode_parallel_blind_and_third_member(tmp_path):
    """验证 council 并行分支路由会话隔离、匿名盲审、三成员开关、只读权限与持久化记录。"""
    seen_sessions: list[str] = []
    chair_prompts: list[str] = []
    seen_tools: list[tuple[str, list[str]]] = []

    class CouncilGateway(FakeGateway):
        async def stream(self, model, messages, **kwargs):
            session = str(kwargs.get("session") or "")
            seen_sessions.append(session)
            tools = [t["function"]["name"] for t in (kwargs.get("tools") or [])]
            seen_tools.append((model, tools))
            sys_prompt = messages[0]["content"]
            user_prompt = messages[-1]["content"] if isinstance(messages[-1]["content"], str) else ""
            if "主审综合官" in sys_prompt:
                chair_prompts.append(user_prompt)
                text = "综合裁决：采用方案 X"
            else:
                # 模拟并发成员轻微耗时交错
                await asyncio.sleep(0.01)
                text = "独立分析结论：建议优先分桶索引。"
            yield "delta", text
            yield "result", CallResult(content=text, usage=Usage(12, 8))

    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "README.md").write_text("# demo\n", encoding="utf-8")

    store = Store(tmp_path / "s.db")
    gw = CouncilGateway()
    mgr = RunManager(store, gw, tmp_path / "snaps")
    conv = store.create_conversation("众议测试", workspace=str(proj))

    # 1) 默认 2 成员 + 匿名综合
    cfg = RunConfig(
        mode="council",
        permission="full",  # 即使用户选了 full，council 也必须强制降级为 read_only
        lineup=Lineup(
            explorer=RoleConfig(model="model-alpha"),
            critic=RoleConfig(model="model-beta"),
            executor=RoleConfig(model="model-gamma"),
            converger=RoleConfig(model="model-chair"),
        ),
        mode_params={"include_third": False, "blind_synthesis": True},
    )
    r1 = mgr.start(conv["id"], "比较两种索引策略", cfg)
    evs1 = [e async for e in mgr.stream(r1["id"], 0) if e is not None]
    run1 = store.get_run(r1["id"])
    assert run1["status"] == "completed"
    assert "综合裁决" in (run1["final_output"] or "")
    # 2 位成员 + 1 位主审，总共 3 个步骤，且两个成员路由会话互不相同
    member_sessions = [s for s in seen_sessions if ":council-" in s]
    assert len(member_sessions) == 2 and len(set(member_sessions)) == 2
    # 盲审模式下，主审提示词中不应出现具体模型名
    assert "观点 A" in chair_prompts[0] and "观点 B" in chair_prompts[0]
    assert "model-alpha" not in chair_prompts[0] and "model-beta" not in chair_prompts[0]
    # 只读权限强制生效：没有任何写文件或命令工具
    for _, tnames in seen_tools:
        assert not (set(tnames) & {"write_file", "edit_file", "delete_file", "run_command"})
    # 记录落入 mode_records 并触发 mode_record_saved 事件
    assert any(e["type"] == "mode_record_saved" for e in evs1)
    recs = store.list_mode_records("council.sessions", str(proj.resolve()))
    assert len(recs) == 1 and recs[0]["payload"]["blind"] is True
    assert len(recs[0]["payload"]["members"]) == 2
    # 费用与 token 均从并行分支正确汇总到主运行
    assert run1["tokens"] == 60
    assert run1["cost_usd"] > 0

    # 2) 开启第 3 位成员 + 实名综合
    seen_sessions.clear()
    chair_prompts.clear()
    seen_tools.clear()
    cfg2 = cfg.model_copy(update={"mode_params": {"include_third": True, "blind_synthesis": False}})
    r2 = mgr.start(conv["id"], "三方实名评估", cfg2)
    _ = [e async for e in mgr.stream(r2["id"], 0) if e is not None]
    assert store.get_run(r2["id"])["status"] == "completed"
    member_sessions2 = [s for s in seen_sessions if ":council-" in s]
    assert len(member_sessions2) == 3 and len(set(member_sessions2)) == 3
    assert "观点 C" in chair_prompts[0] and "model-gamma" in chair_prompts[0]
    # 即便第 3 位成员复用 executor 角色，依然受 forced_permission=read_only 保护
    for _, tnames in seen_tools:
        assert not (set(tnames) & {"write_file", "edit_file", "delete_file", "run_command"})


@pytest.mark.asyncio
async def test_custom_plugin_mode_with_approval_without_touching_run_manager(tmp_path):
    """验证零修改 RunManager 即可接入带自定义审批闸门与自定义产物的新模式。"""
    class DummyCustomMode(BaseMode):
        spec = ModeSpec(
            id="custom_audit",
            name="自定义审计",
            short_name="审计",
            tagline="测试插件模式",
            tier="library",
            capabilities=ModeCapabilities(
                forced_permission="read_only",
                tracks_file_changes=False,
                supports_approval=True,
            ),
            artifact_kinds=["audit_checklist"],
        )

        async def start(self, rt: ModeRuntime, req: ModeRequest) -> ModeOutcome:
            data = {"scope": req.task, "checks": ["check_a"]}
            await rt.save_spec(data)
            return ModeOutcome(
                status="awaiting_approval",
                artifact=ArtifactEnvelope(
                    kind="audit_checklist",
                    title="审计清单",
                    data=data,
                    actions=[ApprovalActionSpec(id="run_audit", label="执行审计", primary=True)],
                ),
                checkpoint={"stage": 1},
            )

        async def resume(self, rt: ModeRuntime, req: ResumeRequest) -> ModeOutcome:
            data = req.edited_artifact or req.stored_spec or {}
            return ModeOutcome(
                status="completed",
                output=f"action={req.action}; stage={req.checkpoint.get('stage')}; checks={data.get('checks')}",
            )

    reg = ModeRegistry()
    reg.register(DummyCustomMode())
    store = Store(tmp_path / "s.db")
    mgr = RunManager(store, FakeGateway(), tmp_path / "snaps", modes=reg)
    conv = store.create_conversation("自定义模式")

    run = mgr.start(conv["id"], "审计认证模块", RunConfig(mode="custom_audit"))
    evs1 = [e async for e in mgr.stream(run["id"], 0) if e is not None]
    assert store.get_run(run["id"])["status"] == "awaiting_approval"
    aw = next(e for e in evs1 if e["type"] == "await_approval")
    assert aw["data"]["artifact"]["kind"] == "audit_checklist"

    mgr.approve(run["id"], artifact={"scope": "auth", "checks": ["check_a", "check_b"]}, action="run_audit")
    _ = [e async for e in mgr.stream(run["id"], evs1[-1]["seq"]) if e is not None]
    final = store.get_run(run["id"])
    assert final["status"] == "completed"
    assert "action=run_audit" in final["final_output"]
    assert "stage=1" in final["final_output"]
    assert "check_b" in final["final_output"]


def test_modes_and_mode_records_rest_api(tmp_path, monkeypatch):
    """验证 /api/modes、未知模式 400 校验以及 /api/mode-records 全套 REST CRUD。"""
    proj = tmp_path / "proj"
    proj.mkdir()
    monkeypatch.setattr(server, "DATA_DIR", tmp_path / "data")
    with TestClient(server.app) as client:
        modes_res = client.get("/api/modes")
        assert modes_res.status_code == 200
        modes = modes_res.json()["modes"]
        by_id = {m["id"]: m for m in modes}
        assert {"research", "discuss", "collab", "plan", "direct", "council"}.issubset(by_id)
        assert by_id["council"]["tier"] == "library"
        assert by_id["council"]["capabilities"]["forced_permission"] == "read_only"
        assert any(o["key"] == "mode_params.blind_synthesis" for o in by_id["council"]["options"])

        ws = client.post("/api/workspaces", json={"path": str(proj)}, headers=H).json()
        conv = client.post("/api/conversations", json={"workspace": ws["id"]}, headers=H).json()

        bad = client.post(
            f"/api/conversations/{conv['id']}/runs",
            json={"message": "hi", "config": {"mode": "does_not_exist"}},
            headers=H,
        )
        assert bad.status_code == 400

        created = client.post(
            "/api/mode-records",
            json={
                "namespace": "probing.problems",
                "workspace": ws["id"],
                "conversation_id": conv["id"],
                "kind": "problem",
                "status": "open",
                "title": "分辨率下采样丢失细节",
                "payload": {"severity": "high", "attempts": 0},
            },
            headers=H,
        )
        assert created.status_code == 200
        rec_id = created.json()["record"]["id"]

        listed = client.get(f"/api/mode-records?namespace=probing.problems&workspace={ws['id']}").json()["records"]
        assert len(listed) == 1 and listed[0]["payload"]["severity"] == "high"

        patched = client.patch(
            f"/api/mode-records/{rec_id}",
            json={"status": "resolved", "payload": {"severity": "low", "attempts": 1}},
            headers=H,
        )
        assert patched.status_code == 200
        assert patched.json()["record"]["status"] == "resolved"
        assert patched.json()["record"]["payload"]["attempts"] == 1

        deleted = client.delete(f"/api/mode-records/{rec_id}", headers=H)
        assert deleted.status_code == 200
        assert client.get(f"/api/mode-records?namespace=probing.problems&workspace={ws['id']}").json()["records"] == []
