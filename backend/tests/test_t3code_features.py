"""吸收 T3 Code 核心能力的综合后端测试：多引擎、Git 工作流、项目动作、生命周期/侧聊、消息队列、/goal 与远程配对。"""
from __future__ import annotations

import asyncio
import importlib
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from studio.api.runs import RunManager
from studio.core.contracts import RunConfig
from studio.core.engines import acp as acp_engine
from studio.core.engines import claude as claude_engine
from studio.core.engines.base import build_portable_handoff
from studio.core.engines.registry import AcpAgentConfig, EngineSettings, save_engine_settings
from studio.store.db import Store
from studio.workspace import git_ops
from studio.workspace.project_config import load_project_config
from tests.test_agent import ScriptedGateway, drive

H = {"X-Studio-Client": "1"}


def _init_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@phynoma.dev"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Phynoma Test"], cwd=str(repo), check=True, capture_output=True)
    (repo / "README.md").write_text("# Demo\nhello\n", encoding="utf-8")
    (repo / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), check=True, capture_output=True)


@pytest.fixture
def server_client(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDIO_DATA", str(tmp_path / "data"))
    import studio.api.server as server
    server = importlib.reload(server)
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    with TestClient(server.app) as c:
        c.repo = repo
        yield c


def _add_ws(client: TestClient, path: Path) -> str:
    r = client.post("/api/workspaces", json={"path": str(path)}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()["id"]


# ---------- 1. 多引擎代理层（Claude Code CLI / ACP / 便携上下文交接） ----------

class FakeClaudeProcess:
    instances: list["FakeClaudeProcess"] = []

    def __init__(self, workspace, prompt, *, model=None, permission="workspace", resume_session=None, **_kw):
        self.workspace = Path(workspace)
        self.prompt = prompt
        self.model = model
        self.permission = permission
        self.resume_session = resume_session
        FakeClaudeProcess.instances.append(self)

    async def events(self, cancel=None):
        sid = self.resume_session or "claude-sess-42"
        yield {"type": "system", "subtype": "init", "session_id": sid}
        yield {
            "type": "stream_event",
            "event": {"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "检查代码…"}},
        }
        yield {
            "type": "assistant",
            "message": {
                "content": [
                    {
                        "type": "tool_use",
                        "id": "tu-1",
                        "name": "Edit",
                        "input": {"file_path": str(self.workspace / "app.py")},
                    }
                ]
            },
        }
        (self.workspace / "app.py").write_text("def add(a, b):\n    return a + b + 0\n", encoding="utf-8")
        yield {
            "type": "user",
            "message": {
                "content": [{"type": "tool_result", "tool_use_id": "tu-1", "content": "updated", "is_error": False}]
            },
        }
        yield {
            "type": "stream_event",
            "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "已完成 Claude 修改。"}},
        }
        yield {
            "type": "result",
            "session_id": sid,
            "is_error": False,
            "result": "已完成 Claude 修改。",
            "total_cost_usd": 0.012,
            "usage": {"input_tokens": 120, "output_tokens": 35, "cache_read_input_tokens": 10},
        }

    def kill(self) -> None:
        return None


async def test_claude_adapter_and_resume_and_handoff(tmp_path, monkeypatch):
    FakeClaudeProcess.instances.clear()
    monkeypatch.setattr(claude_engine, "ClaudeProcess", FakeClaudeProcess)
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")

    store = Store(tmp_path / "studio.db")
    gw = ScriptedGateway(["内置引擎已完成初步分析。"])
    mgr = RunManager(store, gw, tmp_path / "snap")  # type: ignore[arg-type]
    conv = store.create_conversation("multi-engine", str(proj.resolve()))

    # 第 1 轮：使用 builtin
    r1 = mgr.start(conv["id"], "先分析 app.py", RunConfig(mode="direct", engine="builtin"))
    await asyncio.wait_for(drive(mgr, r1["id"]), 20)

    # 第 2 轮：中途切换至 Claude Code CLI → 触发跨引擎便携上下文交接
    r2 = mgr.start(conv["id"], "现在用 Claude 优化它", RunConfig(mode="direct", engine="claude"))
    evs2 = await asyncio.wait_for(drive(mgr, r2["id"]), 20)
    assert any(e["type"] == "engine_handoff" and e["data"]["to_engine"] == "claude" for e in evs2)
    assert "跨引擎上下文交接" in FakeClaudeProcess.instances[0].prompt
    assert store.get_run(r2["id"])["engine_state"] == {"claude_session": "claude-sess-42"}
    assert any(e["type"] == "tool_call" and e["data"]["tool"] == "edit_file" for e in evs2)

    # 第 3 轮：继续使用 Claude → 原生 --resume 续接，不再重复注入交接块
    r3 = mgr.start(conv["id"], "再加个注释", RunConfig(mode="direct", engine="claude"))
    await asyncio.wait_for(drive(mgr, r3["id"]), 20)
    assert FakeClaudeProcess.instances[1].resume_session == "claude-sess-42"
    assert FakeClaudeProcess.instances[1].prompt == "再加个注释"


async def test_acp_stdio_adapter_roundtrip(tmp_path):
    """用真实的 Python 子进程实现极简 ACP stdio JSON-RPC 2.0 代理，验证完整握手、流式更新与权限请求。"""
    proj = tmp_path / "proj"
    proj.mkdir()
    mock_acp = tmp_path / "mock_acp.py"
    mock_acp.write_text(
        """import json, sys
for raw in sys.stdin:
    line = raw.strip()
    if not line:
        continue
    msg = json.loads(line)
    m = msg.get("method")
    rid = msg.get("id")
    if m == "initialize":
        print(json.dumps({"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": 1}}), flush=True)
    elif m == "session/new":
        print(json.dumps({"jsonrpc": "2.0", "id": rid, "result": {"sessionId": "acp-s-99"}}), flush=True)
    elif m == "session/prompt":
        print(json.dumps({
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {"update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "ACP 收到任务。"}}}
        }), flush=True)
        # 发送一次权限请求并等待客户端回答
        print(json.dumps({
            "jsonrpc": "2.0",
            "id": "perm-1",
            "method": "session/request_permission",
            "params": {
                "toolCall": {"toolCallId": "tc1", "kind": "edit", "title": "edit file"},
                "options": [{"optionId": "allow-1", "kind": "allow_once"}]
            }
        }), flush=True)
        resp_line = sys.stdin.readline()
        resp = json.loads(resp_line)
        chosen = resp["result"]["outcome"]["optionId"]
        print(json.dumps({
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {"update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": f" 授权={chosen}"}}}
        }), flush=True)
        print(json.dumps({"jsonrpc": "2.0", "id": rid, "result": {"stopReason": "end_turn", "usage": {"inputTokens": 40, "outputTokens": 15}}}), flush=True)
        break
""",
        encoding="utf-8",
    )

    store = Store(tmp_path / "studio.db")
    save_engine_settings(
        store,
        EngineSettings(
            acp_agents=[
                AcpAgentConfig(
                    id="demo-acp",
                    name="Demo ACP",
                    command=sys.executable,
                    args=[str(mock_acp)],
                    enabled=True,
                )
            ]
        ),
    )
    gw = ScriptedGateway([])
    mgr = RunManager(store, gw, tmp_path / "snap")  # type: ignore[arg-type]
    conv = store.create_conversation("acp-test", str(proj.resolve()))
    run = mgr.start(conv["id"], "测试 ACP", RunConfig(mode="direct", engine="acp", engine_id="demo-acp", permission="workspace"))
    evs = await asyncio.wait_for(drive(mgr, run["id"]), 20)
    done_ev = next(e for e in evs if e["type"] == "done")
    assert done_ev["data"]["status"] == "completed"
    assert "ACP 收到任务。" in done_ev["data"]["final_output"]
    assert "授权=allow-1" in done_ev["data"]["final_output"]
    assert store.get_run(run["id"])["engine_state"] == {"acp_session": "acp-s-99"}


def test_portable_handoff_respects_budget():
    big_history = [
        {"user": f"任务 {i} " + ("x" * 1500), "assistant": f"回答 {i} " + ("y" * 2000), "summary": f"改动 file_{i}.py"}
        for i in range(12)
    ]
    out = build_portable_handoff(big_history, source_engine="codex", target_engine="claude", token_budget=2500)
    assert "跨引擎上下文交接" in out
    assert "第 1 轮" in out
    assert "第 12 轮" in out
    assert "已省略中间" in out


# ---------- 2. 内置 Git 交付、多源 Diff 与共享工作树保护 ----------

def test_git_workflow_multi_source_diff_and_checkout_guard(server_client):
    ws = _add_ws(server_client, server_client.repo)
    st = server_client.get(f"/api/git/status?ws={ws}").json()
    assert st["is_git"] is True and st["branch"] == "main" and st["is_dirty"] is False

    # 切新分支并修改文件
    co = server_client.post("/api/git/checkout", json={"ws": ws, "branch": "feat/demo", "create": True}, headers=H)
    assert co.status_code == 200 and co.json()["branch"] == "feat/demo"

    (server_client.repo / "app.py").write_text("def add(a, b):\n    return a + b + 1\n", encoding="utf-8")
    (server_client.repo / "extra.txt").write_text("hello\n", encoding="utf-8")

    # 未提交改动
    unc = server_client.get(f"/api/git/diff/uncommitted?ws={ws}").json()["changes"]
    paths = {c["path"]: c for c in unc}
    assert "app.py" in paths and paths["app.py"]["status"] == "modified"
    assert "extra.txt" in paths and paths["extra.txt"]["status"] == "added"

    # 提交改动
    cm = server_client.post("/api/git/commit", json={"ws": ws, "message": "feat: update add"}, headers=H)
    assert cm.status_code == 200 and cm.json()["ok"] is True

    # 分支对比 main
    bd = server_client.get(f"/api/git/diff/branch?ws={ws}&base=main").json()
    assert bd["base_ref"] == "main"
    assert {c["path"] for c in bd["changes"]} == {"app.py", "extra.txt"}

    # 提交历史与单次提交 Diff
    commits = server_client.get(f"/api/git/commits?ws={ws}").json()["commits"]
    assert len(commits) >= 2 and commits[0]["subject"] == "feat: update add"
    cd = server_client.get(f"/api/git/commits/{commits[0]['sha']}?ws={ws}").json()
    assert {c["path"] for c in cd["changes"]} == {"app.py", "extra.txt"}

    # Shared Checkout Guard：有运行活跃时禁止切换分支
    runs_mgr = server_client.app.state.runs
    orig_has = runs_mgr.has_active_run_in_workspace
    runs_mgr.has_active_run_in_workspace = lambda _p: True
    try:
        blocked = server_client.post("/api/git/checkout", json={"ws": ws, "branch": "main"}, headers=H)
        assert blocked.status_code == 409
    finally:
        runs_mgr.has_active_run_in_workspace = orig_has


# ---------- 3. 项目配置（phynoma.json / t3.json）与生命周期动作 ----------

def test_project_config_t3_compat_and_worktree_settle_hooks(server_client):
    # 写入 t3.json 兼容配置
    (server_client.repo / "t3.json").write_text(
        json.dumps({
            "defaultThreadEnvMode": "worktree",
            "scripts": [
                {
                    "name": "Setup",
                    "command": f"{sys.executable} -c \"open('setup_ran.txt','w').write('ok')\"",
                    "icon": "configure",
                    "runOnWorktreeCreate": True,
                    "async": False,
                },
                {
                    "name": "Clean",
                    "command": f"{sys.executable} -c \"open('settled_clean.txt','w').write('ok')\"",
                    "icon": "build",
                    "runOnSettle": True,
                },
                {
                    "name": "Dev",
                    "command": f"{sys.executable} -c \"print('dev ready')\"",
                    "icon": "play",
                    "previewUrl": "http://localhost:3000",
                    "autoOpenPreview": True,
                    "stopOnSettle": True,
                },
            ],
        }),
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "t3.json"], cwd=str(server_client.repo), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "add t3.json"], cwd=str(server_client.repo), check=True, capture_output=True)

    ws = _add_ws(server_client, server_client.repo)
    cfg = server_client.get(f"/api/workspaces/{ws}/config").json()
    assert cfg["source_file"] == "t3.json"
    assert cfg["defaultThreadEnvMode"] == "worktree"
    assert [s["name"] for s in cfg["scripts"]] == ["Setup", "Clean", "Dev"]

    # 手动触发动作脚本
    dev_id = next(s["id"] for s in cfg["scripts"] if s["name"] == "Dev")
    run_sc = server_client.post(f"/api/workspaces/{ws}/scripts/{dev_id}/run", json={}, headers=H)
    assert run_sc.status_code == 200
    assert run_sc.json()["auto_open_preview"] is True
    assert run_sc.json()["preview_url"] == "http://localhost:3000"

    # 创建 Worktree 自动执行 runOnWorktreeCreate (async: false)
    wt_res = server_client.post(f"/api/workspaces/{ws}/worktrees", json={"name": "hooktest"}, headers=H)
    assert wt_res.status_code == 200, wt_res.text
    wt_data = wt_res.json()
    wt_path = Path(wt_data["workspace"]["path"])
    assert (wt_path / "setup_ran.txt").is_file()

    # 将该 Worktree 会话标记为 settled，触发 runOnSettle 清理脚本
    cid = wt_data["conversation"]["id"]
    settle_res = server_client.patch(f"/api/conversations/{cid}", json={"lifecycle_state": "settled"}, headers=H)
    assert settle_res.status_code == 200
    assert len(settle_res.json()["settle_scripts"]) == 1
    # 等待短脚本写盘
    deadline = time.time() + 5
    while time.time() < deadline and not (wt_path / "settled_clean.txt").is_file():
        time.sleep(0.05)
    assert (wt_path / "settled_clean.txt").is_file()


# ---------- 4. 线程生命周期、全文搜索、侧边提问与服务端消息队列 ----------

def test_lifecycle_search_side_chats_and_queue(server_client):
    ws = _add_ws(server_client, server_client.repo)
    c1 = server_client.post("/api/conversations", json={"title": "重构支付网关", "workspace": ws}, headers=H).json()
    cid = c1["id"]

    # 置顶 + 延后（已过期时间戳自动唤醒）
    assert server_client.patch(f"/api/conversations/{cid}", json={"pinned": True}, headers=H).json()["conversation"]["pinned"] is True
    server_client.patch(f"/api/conversations/{cid}", json={"lifecycle_state": "snoozed", "snooze_until": time.time() - 10}, headers=H)
    listed = server_client.get("/api/conversations").json()["conversations"]
    assert next(c for c in listed if c["id"] == cid)["lifecycle_state"] == "active"

    # 归档禁止发送消息与入队
    server_client.patch(f"/api/conversations/{cid}", json={"lifecycle_state": "archived"}, headers=H)
    assert server_client.post(f"/api/conversations/{cid}/runs", json={"message": "hi"}, headers=H).status_code == 409
    assert server_client.post(f"/api/conversations/{cid}/queue", json={"message": "queued"}, headers=H).status_code == 409

    # 恢复活跃 + 写入消息队列（增/改/删）
    server_client.patch(f"/api/conversations/{cid}", json={"lifecycle_state": "active"}, headers=H)
    q1 = server_client.post(f"/api/conversations/{cid}/queue", json={"message": "第一步"}, headers=H).json()["item"]
    q2 = server_client.post(f"/api/conversations/{cid}/queue", json={"message": "第二步"}, headers=H).json()["item"]
    assert len(server_client.get(f"/api/conversations/{cid}/queue").json()["queue"]) == 2
    upd = server_client.patch(f"/api/conversations/{cid}/queue/{q1['id']}", json={"message": "第一步（已修改）"}, headers=H).json()
    assert upd["item"]["message"] == "第一步（已修改）"
    server_client.delete(f"/api/conversations/{cid}/queue/{q2['id']}", headers=H)
    assert len(server_client.get(f"/api/conversations/{cid}/queue").json()["queue"]) == 1

    # 侧边提问（隐藏于主侧栏，归属主线程 side-chats）
    sc = server_client.post(f"/api/conversations/{cid}/side-chats", json={"title": "确认超时策略"}, headers=H).json()["side_chat"]
    assert sc["side_parent_id"] == cid
    main_ids = {c["id"] for c in server_client.get("/api/conversations").json()["conversations"]}
    assert sc["id"] not in main_ids
    side_ids = {c["id"] for c in server_client.get(f"/api/conversations/{cid}/side-chats").json()["side_chats"]}
    assert sc["id"] in side_ids

    # 全文搜索（按标题及运行消息内容匹配）
    store = server_client.app.state.store
    r_row = store.create_run(cid, "请核查 Stripe webhook 签名验证逻辑", RunConfig().model_dump())
    store.update_run(r_row["id"], status="completed", final_output="已定位签名校验问题。")
    hits = server_client.get("/api/conversations/search?q=Stripe").json()["conversations"]
    assert any(c["id"] == cid for c in hits)


# ---------- 5. /goal 持续目标循环与消息队列自动出队 ----------

async def test_goal_loop_and_queue_auto_drain(tmp_path):
    from studio.core.gateway import CallResult, Usage
    store = Store(tmp_path / "studio.db")
    # 第 1 轮输出未满足，结构化核验返回 met=False；第 2 轮满足，核验返回 met=True；随后自动出队执行队列消息
    gw = ScriptedGateway([
        "初步实现完成，但还有一个测试失败。",
        "已修复剩余单测，所有测试通过。",
        "已处理排队消息。",
    ])
    verdicts = iter([
        '{"met": false, "reason": "单测未全绿", "next_instruction": "修复剩余单测"}',
        '{"met": true, "reason": "全部测试通过", "next_instruction": ""}',
    ])

    async def _structured(model, messages, schema, **_kw):
        raw = next(verdicts)
        return schema.model_validate_json(raw), CallResult(content=raw, usage=Usage(10, 10))
    gw.structured = _structured

    mgr = RunManager(store, gw, tmp_path / "snap")  # type: ignore[arg-type]
    conv = store.create_conversation("goal-test")
    store.set_conversation_goal(conv["id"], "所有单测必须通过", "active")
    store.enqueue_message(conv["id"], "顺便更新一下文档", RunConfig(mode="direct").model_dump())

    r1 = mgr.start(conv["id"], "实现新接口", RunConfig(mode="direct"))
    evs = await asyncio.wait_for(drive(mgr, r1["id"]), 20)
    goal_evs = [e for e in evs if e["type"] == "goal_progress"]
    assert any(e["data"]["status"] == "continuing" for e in goal_evs)
    assert any(e["data"]["status"] == "met" for e in goal_evs)
    assert store.get_conversation(conv["id"])["goal_status"] == "completed"

    # 等待自动出队的第二条运行结束
    deadline = time.time() + 10
    while time.time() < deadline:
        runs = store.runs_of(conv["id"])
        if len(runs) >= 2 and runs[1]["status"] == "completed":
            break
        await asyncio.sleep(0.05)
    runs = store.runs_of(conv["id"])
    assert len(runs) == 2
    assert runs[1]["message"] == "顺便更新一下文档"
    assert runs[1]["status"] == "completed"
    assert store.list_queue(conv["id"]) == []


# ---------- 6. 可选局域网 / Tailscale 远程托管与一次性配对安全边界 ----------

def test_remote_access_pairing_and_security_boundaries(server_client):
    foreign = {"host": "100.64.0.12:8765"}

    # 默认严格关闭：远程访问直接 403
    assert server_client.get("/api/health", headers=foreign).status_code == 403

    # 本机开启远程模式
    r_on = server_client.put(
        "/api/remote/settings",
        json={"enabled": True, "allow_lan": True, "allow_tailscale": True, "session_ttl_days": 7},
        headers=H,
    )
    assert r_on.status_code == 200 and r_on.json()["enabled"] is True

    # 远程未配对请求 API → 401
    unauth = server_client.get("/api/conversations", headers=foreign)
    assert unauth.status_code == 401 and unauth.json()["code"] == "remote_auth_required"

    # 本机生成一次性配对令牌
    pair = server_client.post("/api/remote/pair", json={"label": "My iPhone"}, headers=H).json()
    token = pair["token"]
    assert len(token) >= 20 and len(pair["urls"]) >= 1

    # 远程设备兑换配对令牌 → 下发会话 Cookie
    redeem = server_client.post(
        "/api/remote/redeem",
        json={"token": token, "label": "My iPhone"},
        headers={**foreign, **H},
    )
    assert redeem.status_code == 200
    sess_token = redeem.json()["session_token"]
    sess_id = redeem.json()["session"]["id"]

    # 同一配对令牌第二次使用必须被拒（单次有效）
    reuse = server_client.post("/api/remote/redeem", json={"token": token}, headers={**foreign, **H})
    assert reuse.status_code == 401

    # 携带已签发 Bearer / Cookie 的远程设备可正常读取会话
    authed = server_client.get(
        "/api/conversations",
        headers={**foreign, "Authorization": f"Bearer {sess_token}"},
    )
    assert authed.status_code == 200

    # 但远程设备绝不能修改远程安全设置或签发新配对码（403）
    forbid_pair = server_client.post(
        "/api/remote/pair",
        json={"label": "Evil"},
        headers={**foreign, **H, "Authorization": f"Bearer {sess_token}"},
    )
    assert forbid_pair.status_code == 403

    # 本机撤销该远程会话后，远程设备立刻失效
    rev = server_client.delete(f"/api/remote/sessions/{sess_id}", headers=H)
    assert rev.status_code == 200
    after_rev = server_client.get(
        "/api/conversations",
        headers={**foreign, "Authorization": f"Bearer {sess_token}"},
    )
    assert after_rev.status_code == 401
