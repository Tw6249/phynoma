"""服务端：安全中间件、工作区与文件接口、预览沙箱。不调用模型。"""
import importlib

import pytest
from fastapi.testclient import TestClient

H = {"X-Studio-Client": "1"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDIO_DATA", str(tmp_path / "data"))
    import studio.api.server as server
    server = importlib.reload(server)
    proj = tmp_path / "proj"
    (proj / "sub").mkdir(parents=True)
    (proj / "index.html").write_text("<script src='app.js'></script>", encoding="utf-8")
    (proj / "app.js").write_text("console.log(1)", encoding="utf-8")
    (proj / "sub" / "notes.md").write_text("# hi\n", encoding="utf-8")
    with TestClient(server.app) as c:
        c.proj = proj
        yield c


def add_ws(client):
    r = client.post("/api/workspaces", json={"path": str(client.proj)}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_mutations_require_client_header(client):
    assert client.post("/api/workspaces", json={"path": str(client.proj)}).status_code == 403
    assert client.post("/api/conversations", json={}).status_code == 403
    assert client.get("/api/workspaces").status_code == 200


def test_health_reports_api_version_and_staleness(client):
    h = client.get("/api/health").json()
    assert h["api_version"] == 2 and h["stale"] is False and h["pid"]


def test_no_workspace_prompt_tells_user_to_pick_folder():
    from studio.core.roles import direct_messages
    system = direct_messages("创建 PID控制器.md", [])[0]["content"]
    assert "左上角" in system and "文件夹" in system
    agent = direct_messages("x", [], tool_hint="- run_command …")[0]["content"]
    assert "编码智能体" in agent


def test_foreign_host_is_rejected(client):
    assert client.get("/api/health", headers={"host": "evil.example"}).status_code == 403


def test_no_cors_for_other_local_origins(client):
    """其他本地端口上的页面不能跨域调用（预检拿不到 Access-Control-Allow-Origin）。"""
    r = client.options("/api/terminal", headers={"Origin": "http://localhost:5173",
                                                  "Access-Control-Request-Method": "POST",
                                                  "Access-Control-Request-Headers": "x-studio-client,content-type"})
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers}


def test_workspace_file_roundtrip_and_conflict(client):
    ws = add_ws(client)
    assert [e["name"] for e in client.get(f"/api/fs/tree?ws={ws}").json()["entries"]][0] == "sub"
    f = client.get(f"/api/fs/file?ws={ws}&path=sub/notes.md").json()
    assert f["kind"] == "text" and f["language"] == "markdown"
    r = client.put("/api/fs/file", json={"ws": ws, "path": "sub/notes.md", "content": "# new\n",
                                         "base_mtime": f["mtime"]}, headers=H)
    assert r.status_code == 200
    stale = client.put("/api/fs/file", json={"ws": ws, "path": "sub/notes.md", "content": "x",
                                             "base_mtime": f["mtime"] - 100}, headers=H)
    assert stale.status_code == 409 and "mtime" in stale.json()
    assert client.get(f"/api/fs/file?ws={ws}&path=../secret").status_code == 400
    assert client.get(f"/api/fs/search?ws={ws}&q=note").json()["files"] == ["sub/notes.md"]


def test_unregistered_workspace_is_not_served(client):
    assert client.get("/api/fs/tree?ws=deadbeef00").status_code == 404


def test_preview_is_sandboxed_with_correct_mime(client):
    ws = add_ws(client)
    r = client.get(f"/preview/{ws}/index.html")
    assert r.status_code == 200 and "sandbox" in r.headers["content-security-policy"]
    assert r.headers["content-type"].startswith("text/html")
    assert client.get(f"/preview/{ws}/app.js").headers["content-type"].startswith("text/javascript")


def test_conversation_binds_workspace(client):
    ws = add_ws(client)
    conv = client.post("/api/conversations", json={"workspace": ws}, headers=H).json()
    assert conv["workspace"]["id"] == ws
    client.patch(f"/api/conversations/{conv['id']}", json={"workspace": ""}, headers=H)
    assert client.get(f"/api/conversations/{conv['id']}").json()["conversation"]["workspace"] is None
    r = client.post(f"/api/conversations/{conv['id']}/runs",
                    json={"message": "x", "attachments": ["sub/notes.md"]}, headers=H)
    assert r.status_code == 400, "未绑定工作区时不能引用文件"


def test_terminal_runs_command(client):
    ws = add_ws(client)
    tid = client.post("/api/terminal", json={"ws": ws, "command": "python -c \"print(6*7)\""}, headers=H).json()["id"]
    with client.stream("GET", f"/api/terminal/{tid}/events") as r:
        body = "".join(r.iter_text())
    assert "42" in body and "event: exit" in body


def test_conversation_include_events_and_run_compaction(client):
    store = client.app.state.store
    conv = client.post("/api/conversations", json={}, headers=H).json()
    run = store.create_run(conv["id"], "测试", {"mode": "direct"})
    store.append_event(run["id"], "step_start", {"step_id": 1, "role": "direct"})
    store.append_event(run["id"], "token", {"step_id": 1, "role": "direct", "delta": "第一段"})
    store.append_event(run["id"], "token", {"step_id": 1, "role": "direct", "delta": "续写"})
    store.append_event(run["id"], "tool_call", {"step_id": 1, "id": "call-1", "tool": "read_file"})
    store.append_event(run["id"], "token", {"step_id": 1, "role": "direct", "delta": "结论"})
    store.append_event(run["id"], "done", {"status": "completed"})

    base = client.get(f"/api/conversations/{conv['id']}").json()
    assert "events_by_run" not in base

    full = client.get(f"/api/conversations/{conv['id']}?include_events=1").json()
    evs = full["events_by_run"][run["id"]]
    assert [e["type"] for e in evs] == ["step_start", "token", "tool_call", "token", "done"]
    assert evs[1]["data"]["delta"] == "第一段续写" and evs[1]["seq"] == 3

    compacted_run = client.get(f"/api/runs/{run['id']}?events=true").json()["events"]
    raw_run = client.get(f"/api/runs/{run['id']}?events=true&compact=false").json()["events"]
    assert len(compacted_run) == 5 and len(raw_run) == 6
