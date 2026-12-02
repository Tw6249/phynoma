"""Phase 1 + Phase 2 端到端测试：Obsidian 式可扩展插件体系 + Vault 多端双向同步。"""
from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from studio.api.runs import RunManager
from studio.core.contracts import RunConfig
from studio.core.extensions import ExtensionManager
from studio.core.gateway import CallResult, Usage
from studio.core.sync import SyncConfig, SyncManager
from studio.modes import default_registry
from studio.store.db import Store
from tests.fakes import FakeGateway

H = {"X-Studio-Client": "1"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDIO_DATA", str(tmp_path / "data"))
    import studio.api.server as server
    server = importlib.reload(server)
    with TestClient(server.app) as c:
        yield c


def test_official_extensions_defaults_and_mode_filtering(client):
    res = client.get("/api/extensions")
    assert res.status_code == 200
    body = res.json()
    by_id = {e["id"]: e for e in body["extensions"]}

    # 官方核心插件齐备，且协作/科研默认关闭以保持极致纯净底座
    assert {"multi-model-collab", "research-workbench", "side-chat", "autonomous-goal", "remote-sync"}.issubset(by_id)
    assert by_id["multi-model-collab"]["enabled"] is False
    assert by_id["research-workbench"]["enabled"] is False
    assert by_id["side-chat"]["enabled"] is True
    assert by_id["autonomous-goal"]["enabled"] is True
    assert by_id["remote-sync"]["enabled"] is True

    # 启用过滤模式列表时，仅返回核心底座模式（direct / plan）
    enabled_modes = {m["id"] for m in client.get("/api/modes?enabled_only=true").json()["modes"]}
    assert enabled_modes == {"direct", "plan"}

    # 开启多模型协作插件后，协作/讨论/圆桌模式立即生效
    t = client.put("/api/extensions/multi-model-collab", json={"enabled": True}, headers=H)
    assert t.status_code == 200 and t.json()["extension"]["enabled"] is True
    enabled_modes2 = {m["id"] for m in client.get("/api/modes?enabled_only=true").json()["modes"]}
    assert {"direct", "plan", "collab", "discuss", "council"}.issubset(enabled_modes2)
    assert "research" not in enabled_modes2

    # 官方插件不可卸载（但可自由关闭）
    del_official = client.delete("/api/extensions/multi-model-collab", headers=H)
    assert del_official.status_code == 400


def test_install_custom_sample_and_local_folder_and_uninstall(client, tmp_path):
    # 1) 一键安装官方示例扩展 code-auditor
    inst = client.post("/api/extensions/install", json={"sample_id": "code-auditor"}, headers=H)
    assert inst.status_code == 200
    assert inst.json()["extension"]["id"] == "code-auditor"
    enabled_modes = {m["id"] for m in client.get("/api/modes?enabled_only=true").json()["modes"]}
    assert "code_auditor" in enabled_modes

    # 2) 从本地目录导入自定义扩展
    custom_dir = tmp_path / "my-ext"
    custom_dir.mkdir()
    (custom_dir / "manifest.json").write_text(
        json.dumps(
            {
                "id": "my-perf-profiler",
                "name": "性能分析官",
                "version": "1.0.0",
                "tagline": "聚焦火焰图与热路径分析",
                "custom_modes": [
                    {
                        "id": "perf_profiler",
                        "name": "性能分析",
                        "short_name": "性能",
                        "read_only": True,
                        "system_prompt": "重点分析算法复杂度与热路径瓶颈。",
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    inst2 = client.post("/api/extensions/install", json={"path": str(custom_dir)}, headers=H)
    assert inst2.status_code == 200
    assert "perf_profiler" in {m["id"] for m in client.get("/api/modes?enabled_only=true").json()["modes"]}

    # 3) 卸载后模式彻底移除
    rm = client.delete("/api/extensions/code-auditor", headers=H)
    assert rm.status_code == 200
    all_mode_ids = {m["id"] for m in client.get("/api/modes").json()["modes"]}
    assert "code_auditor" not in all_mode_ids


@pytest.mark.asyncio
async def test_custom_extension_mode_executes_with_system_prompt(tmp_path):
    """验证自定义扩展注册的模式能真实走完 RunManager 管道并注入扩展提示词与只读权限。"""
    seen_prompts: list[str] = []

    class CaptureGateway(FakeGateway):
        async def stream(self, model, messages, **kwargs):
            seen_prompts.append(str(messages[-1].get("content", "")))
            yield "delta", "审计完成：发现 0 个高危问题。"
            yield "result", CallResult(content="审计完成：发现 0 个高危问题。", usage=Usage(10, 5))

    reg = default_registry()
    ext_mgr = ExtensionManager(tmp_path / "data")
    ext_mgr.install_sample("code-auditor", registry=reg)

    store = Store(tmp_path / "s.db")
    mgr = RunManager(store, CaptureGateway(), tmp_path / "snaps", modes=reg)
    conv = store.create_conversation("扩展模式执行测试")
    run = mgr.start(conv["id"], "审计认证中间件", RunConfig(mode="code_auditor", permission="full"))
    _ = [e async for e in mgr.stream(run["id"], 0) if e is not None]
    final = store.get_run(run["id"])
    assert final["status"] == "completed"
    assert "审计完成" in (final["final_output"] or "")
    assert any("扩展模式指令" in p and "安全" in p for p in seen_prompts)


def test_vault_bidirectional_sync_across_two_devices_and_snapshot(tmp_path):
    """模拟两台设备共用同一个 Obsidian 式 Vault 目录，验证无锁双向合并 + 扩展清单同步 + 单文件快照。"""
    vault_dir = tmp_path / "shared_vault"

    # 设备 A
    store_a = Store(tmp_path / "dev_a" / "studio.db")
    reg_a = default_registry()
    ext_a = ExtensionManager(tmp_path / "dev_a")
    ext_a.set_enabled("multi-model-collab", True, registry=reg_a)
    ext_a.install_sample("code-auditor", registry=reg_a)
    conv_a = store_a.create_conversation("来自设备 A 的架构讨论")
    run_a = store_a.create_run(conv_a["id"], "帮我设计 Vault 同步", {"mode": "direct"})
    store_a.update_run(run_a["id"], status="completed", final_output="采用按会话 JSON 的 LWW 无锁合并。")
    sync_a = SyncManager(store_a, ext_a, reg_a)
    sync_a.save_config(SyncConfig(vault_path=str(vault_dir), enabled=True))
    res_a = sync_a.sync_now()
    assert res_a["pushed_conversations"] == 1
    assert (vault_dir / "conversations" / f"{conv_a['id']}.json").is_file()
    assert (vault_dir / "extensions.json").is_file()

    # 设备 B（独立库）从 Vault 拉取，并新增自己的会话再推回
    store_b = Store(tmp_path / "dev_b" / "studio.db")
    reg_b = default_registry()
    ext_b = ExtensionManager(tmp_path / "dev_b")
    conv_b = store_b.create_conversation("来自设备 B 的移动端排查")
    run_b = store_b.create_run(conv_b["id"], "修复窄屏抽屉", {"mode": "direct"})
    store_b.update_run(run_b["id"], status="completed", final_output="已修复移动端抽屉。")
    sync_b = SyncManager(store_b, ext_b, reg_b)
    sync_b.save_config(SyncConfig(vault_path=str(vault_dir), enabled=True))
    res_b = sync_b.sync_now()
    assert res_b["pulled_conversations"] == 1
    assert res_b["pushed_conversations"] == 1
    assert store_b.get_conversation(conv_a["id"]) is not None
    # 设备 B 自动同步了设备 A 安装的自定义扩展与启用状态
    assert "code-auditor" in {e["id"] for e in ext_b.list_extensions()}
    assert "multi-model-collab" in ext_b.enabled_ids()

    # 设备 A 再次同步，无损拿到设备 B 的会话
    res_a2 = sync_a.sync_now()
    assert res_a2["pulled_conversations"] == 1
    assert store_a.get_conversation(conv_b["id"]) is not None

    # 便携单文件快照导出 -> 设备 C 导入
    snap = sync_a.export_snapshot()
    assert snap["format"] == "phynoma-vault-snapshot"
    store_c = Store(tmp_path / "dev_c" / "studio.db")
    reg_c = default_registry()
    ext_c = ExtensionManager(tmp_path / "dev_c")
    sync_c = SyncManager(store_c, ext_c, reg_c)
    imp = sync_c.import_snapshot(snap)
    assert imp["inserted_conversations"] == 2
    assert store_c.get_conversation(conv_a["id"]) is not None
    assert store_c.get_conversation(conv_b["id"]) is not None
