"""AGENTS.md、多轮连续性、命令副作用快照、Codex 执行器（用假进程模拟 codex exec --json）。"""
import asyncio
from pathlib import Path

import pytest

from studio.api.runs import RunManager
from studio.core import codex
from studio.core.contracts import RunConfig
from studio.store.db import Store
from tests.fakes import FakeGateway
from tests.test_agent import ScriptedGateway, call, drive


def make(tmp_path: Path, gw, agents_md: str | None = None):
    proj = tmp_path / "proj"
    proj.mkdir(parents=True)
    (proj / "hello.py").write_text("def hi():\n    return 'hi'\n", encoding="utf-8")
    if agents_md:
        (proj / "AGENTS.md").write_text(agents_md, encoding="utf-8")
    store = Store(tmp_path / "t.db")
    mgr = RunManager(store, gw, tmp_path / "snap")  # type: ignore[arg-type]
    conv = store.create_conversation("t", str(proj.resolve()))
    return store, mgr, conv, proj


# ---------- AGENTS.md ----------

async def test_agents_md_reaches_agent_and_collab_roles(tmp_path):
    gw = ScriptedGateway(["ok"])
    store, mgr, conv, proj = make(tmp_path, gw, "所有错误都抛 AppError。")
    run = mgr.start(conv["id"], "x", RunConfig(mode="direct"))
    await asyncio.wait_for(drive(mgr, run["id"]), 30)
    assert "所有错误都抛 AppError" in gw.requests[0]["messages"][0]["content"]

    fg = FakeGateway()
    store2, mgr2, conv2, _ = make(tmp_path / "b", fg, "函数名必须用 snake_case。")
    run2 = mgr2.start(conv2["id"], "x", RunConfig())
    await asyncio.wait_for(drive(mgr2, run2["id"]), 30)
    for role in ("explorer", "critic", "converger"):
        blob = "".join(m["content"] for r, ms in fg.calls if r == role for m in ms)
        assert "snake_case" in blob, role
    exec_system = [ms for r, ms in fg.calls if r == "executor"][0][0]["content"]
    assert "snake_case" in exec_system


# ---------- 多轮连续性 ----------

async def test_next_turn_knows_what_the_agent_did(tmp_path):
    gw = ScriptedGateway([
        [call("read_file", path="hello.py")],
        [call("edit_file", path="hello.py", old_string="'hi'", new_string="'hello'")],
        "改好了。",
        "记得。",
    ])
    store, mgr, conv, proj = make(tmp_path, gw)
    r1 = mgr.start(conv["id"], "改 hello", RunConfig(mode="direct"))
    await asyncio.wait_for(drive(mgr, r1["id"]), 30)
    assert "改动：hello.py" in (store.get_run(r1["id"])["summary"] or "")
    r2 = mgr.start(conv["id"], "你刚才改了什么？", RunConfig(mode="direct"))
    await asyncio.wait_for(drive(mgr, r2["id"]), 30)
    prev = [m for m in gw.requests[-1]["messages"] if m["role"] == "assistant"][0]["content"]
    assert "读取：hello.py" in prev and "改动：hello.py（修改 +1 -1）" in prev


# ---------- 命令的副作用也能看到、能撤销 ----------

async def test_command_side_effects_are_tracked_and_revertable(tmp_path):
    gw = ScriptedGateway([[call("run_command", command="python -c \"open('made.txt','w').write('x')\"")], "ok"])
    store, mgr, conv, proj = make(tmp_path, gw)
    run = mgr.start(conv["id"], "x", RunConfig(mode="direct", permission="full"))
    evs = await asyncio.wait_for(drive(mgr, run["id"]), 60)
    assert (proj / "made.txt").exists()
    assert {c["path"]: c["status"] for c in evs[-1]["data"]["changes"]} == {"made.txt": "added"}
    assert mgr.revert(run["id"]) == ["made.txt"] and not (proj / "made.txt").exists()


# ---------- Codex 执行器 ----------

class FakeCodex:
    """模拟 codex exec --json：发出事件，并真的改一个文件（像 Codex 那样不经过我们的工具）。"""
    instances: list = []

    def __init__(self, workspace, prompt, *, model, effort, permission, session, key, gateway_root,
                 resume_thread=None):
        self.workspace, self.prompt, self.model, self.permission = Path(workspace), prompt, model, permission
        self.resume_thread, self.killed = resume_thread, False
        FakeCodex.instances.append(self)

    async def events(self, cancel=None):
        yield {"type": "thread.started", "thread_id": self.resume_thread or "thread-1"}
        yield {"type": "turn.started"}
        yield {"type": "item.completed", "item": {"id": "i0", "type": "agent_message", "text": "我先看看文件。"}}
        cmd = '"C:\\\\Windows\\\\System32\\\\WindowsPowerShell\\\\v1.0\\\\powershell.exe" -Command \'python -V\''
        yield {"type": "item.started", "item": {"id": "i1", "type": "command_execution", "command": cmd,
                                                 "status": "in_progress"}}
        yield {"type": "item.completed", "item": {"id": "i1", "type": "command_execution", "command": cmd,
                                                   "aggregated_output": "Python 3.14\r\n", "exit_code": 0,
                                                   "status": "completed"}}
        target = self.workspace / "hello.py"
        yield {"type": "item.started", "item": {"id": "i2", "type": "file_change", "status": "in_progress",
                                                 "changes": [{"path": str(target), "kind": "update"}]}}
        target.write_text("def hi():\n    return 'codex'\n", encoding="utf-8")
        yield {"type": "item.completed", "item": {"id": "i2", "type": "file_change", "status": "completed",
                                                   "changes": [{"path": str(target), "kind": "update"}]}}
        yield {"type": "item.completed", "item": {"id": "i3", "type": "agent_message", "text": "已修改 hello.py。"}}
        yield {"type": "turn.completed", "usage": {"input_tokens": 1000, "cached_input_tokens": 400,
                                                   "output_tokens": 50}}

    def kill(self):
        self.killed = True


@pytest.fixture
def fake_codex(monkeypatch):
    FakeCodex.instances = []
    monkeypatch.setattr(codex, "CodexProcess", FakeCodex)
    return FakeCodex


async def test_codex_engine_translates_events_and_tracks_changes(tmp_path, fake_codex):
    gw = ScriptedGateway([])
    store, mgr, conv, proj = make(tmp_path, gw)
    run = mgr.start(conv["id"], "改 hello", RunConfig(mode="direct", engine="codex"))
    evs = await asyncio.wait_for(drive(mgr, run["id"]), 30)
    done = evs[-1]["data"]
    assert done["status"] == "completed" and "已修改 hello.py" in done["final_output"]
    cmd = [e["data"] for e in evs if e["type"] == "tool_call" and e["data"]["tool"] == "run_command"]
    assert cmd[0]["args"]["command"] == "python -V" and cmd[-1]["status"] == "done" and cmd[-1]["exit_code"] == 0
    assert "Python 3.14" in "".join(e["data"]["text"] for e in evs if e["type"] == "tool_output")
    edits = [e["data"] for e in evs if e["type"] == "tool_call" and e["data"]["tool"] == "edit_file"]
    assert edits[-1]["path"] == "hello.py" and edits[-1]["status"] == "done"
    assert {"path": "hello.py", "change": "modified"} in [e["data"] for e in evs if e["type"] == "file_changed"]
    step_end = [e["data"] for e in evs if e["type"] == "step_end"][0]
    assert step_end["engine"] == "codex" and step_end["usage"] == {"prompt": 1000, "completion": 50, "cached": 400}
    assert {c["path"]: c["status"] for c in done["changes"]} == {"hello.py": "modified"}, "整库快照应捕获 Codex 的改动"
    assert mgr.revert(run["id"]) == ["hello.py"]
    assert "return 'hi'" in (proj / "hello.py").read_text(encoding="utf-8")
    assert gw.requests == [], "Codex 模式下不应调用内置的模型循环"


async def test_codex_second_turn_resumes_thread(tmp_path, fake_codex):
    store, mgr, conv, proj = make(tmp_path, ScriptedGateway([]))
    r1 = mgr.start(conv["id"], "第一轮", RunConfig(mode="direct", engine="codex"))
    await asyncio.wait_for(drive(mgr, r1["id"]), 30)
    assert store.get_run(r1["id"])["engine_state"] == {"codex_thread": "thread-1"}
    r2 = mgr.start(conv["id"], "第二轮", RunConfig(mode="direct", engine="codex"))
    await asyncio.wait_for(drive(mgr, r2["id"]), 30)
    assert fake_codex.instances[0].resume_thread is None
    assert fake_codex.instances[1].resume_thread == "thread-1"
    assert fake_codex.instances[1].prompt == "第二轮", "续接时不需要再塞历史"


async def test_codex_collab_executor_gets_spec_and_permission(tmp_path, fake_codex):
    fg = FakeGateway()
    store, mgr, conv, proj = make(tmp_path, fg)
    run = mgr.start(conv["id"], "x", RunConfig(engine="codex", permission="read_only"))
    await asyncio.wait_for(drive(mgr, run["id"]), 30)
    inst = fake_codex.instances[0]
    assert "执行规格书" in inst.prompt and inst.permission == "read_only"
    assert "executor" not in fg.roles_called(), "执行交给了 Codex"


async def test_codex_without_workspace_fails_clearly(tmp_path, fake_codex):
    store = Store(tmp_path / "t.db")
    mgr = RunManager(store, ScriptedGateway([]), tmp_path / "snap")  # type: ignore[arg-type]
    conv = store.create_conversation("t")
    run = mgr.start(conv["id"], "x", RunConfig(mode="direct", engine="codex"))
    evs = await asyncio.wait_for(drive(mgr, run["id"]), 30)
    assert evs[-1]["data"]["status"] == "failed" and "工作区" in evs[-1]["data"]["error"]


async def test_codex_reconnect_notice_is_not_fatal(tmp_path, monkeypatch):
    class Reconnecting(FakeCodex):
        async def events(self, cancel=None):
            yield {"type": "thread.started", "thread_id": "t-r"}
            yield {"type": "error", "message": "Reconnecting... 1/5 (stream disconnected before completion)"}
            yield {"type": "item.completed", "item": {"id": "i9", "type": "agent_message", "text": "恢复后完成了。"}}
            yield {"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 2}}

    monkeypatch.setattr(codex, "CodexProcess", Reconnecting)
    store, mgr, conv, proj = make(tmp_path, ScriptedGateway([]))
    run = mgr.start(conv["id"], "x", RunConfig(mode="direct", engine="codex"))
    evs = await asyncio.wait_for(drive(mgr, run["id"]), 30)
    assert evs[-1]["data"]["status"] == "completed" and "恢复后完成了" in evs[-1]["data"]["final_output"]
    notice = [e["data"] for e in evs if e["type"] == "tool_call" and e["data"]["tool"] == "codex"]
    assert notice and "Reconnecting" in notice[0]["preview"]


def test_display_command_strips_powershell_wrapper():
    raw = '"C:\\\\Windows\\\\System32\\\\WindowsPowerShell\\\\v1.0\\\\powershell.exe" -Command \'python -c "print(1)"\''
    assert codex.display_command(raw) == 'python -c "print(1)"'
