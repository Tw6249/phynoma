"""智能体工具循环：脚本化的假模型按顺序发出工具调用，验证权限、审批、改动快照与撤销。"""
import asyncio
import json
from pathlib import Path

from studio.api.runs import RunManager
from studio.core.contracts import RunConfig
from studio.core.gateway import CallResult, Usage
from studio.store.db import Store


def call(name, **args):
    return {"id": f"c-{name}-{len(json.dumps(args))}", "type": "function",
            "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}


class ScriptedGateway:
    """每次 stream 调用弹出脚本中的下一步：工具调用列表，或最终文本。"""
    root = "http://fake"
    key = "magpie-test"

    def __init__(self, script):
        self.script = list(script)
        self.requests: list[dict] = []

    async def route(self, session, after=None, wait=None):
        if wait:
            await asyncio.sleep(3600)
        return {"route": None, "seq": 0}

    async def cost(self, model_id, usage):
        return 0.001

    async def stream(self, model, messages, **kw):
        self.requests.append({"messages": messages, **kw})
        step = self.script.pop(0)
        if isinstance(step, str):
            yield "delta", step
            yield "result", CallResult(content=step, usage=Usage(10, 5), model=model)
        else:
            yield "result", CallResult(content="", usage=Usage(10, 5), model=model, tool_calls=step)


async def drive(mgr, rid, decisions=None):
    """消费事件流；遇到审批请求按 decisions 依次回答。"""
    decisions = list(decisions or [])
    events = []
    async for e in mgr.stream(rid, 0):
        if e is None:
            continue
        events.append(e)
        if e["type"] == "approval_request":
            mgr.resolve_approval(rid, e["data"]["approval_id"], decisions.pop(0))
    return events


def setup(tmp_path: Path, script):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "hello.py").write_text("def hi():\n    return 'hi'\n", encoding="utf-8")
    store = Store(tmp_path / "t.db")
    gw = ScriptedGateway(script)
    mgr = RunManager(store, gw, tmp_path / "snap")  # type: ignore[arg-type]
    store.touch_workspace(str(proj.resolve()))
    conv = store.create_conversation("t", str(proj.resolve()))
    return store, gw, mgr, conv, proj


async def test_agent_edits_runs_command_with_approval_and_reverts(tmp_path):
    script = [
        [call("read_file", path="hello.py")],
        [call("edit_file", path="hello.py", old_string="return 'hi'", new_string="return 'hello'"),
         call("write_file", path="add.py", content="def add(a, b):\n    return a + b\n")],
        [call("run_command", command="python -c \"print(1+1)\"")],
        "完成：改了 hello.py，新建 add.py，运行输出 2。",
    ]
    store, gw, mgr, conv, proj = setup(tmp_path, script)
    run = mgr.start(conv["id"], "改一下", RunConfig(mode="direct"))
    evs = await asyncio.wait_for(drive(mgr, run["id"], ["approve"]), 60)
    types = [e["type"] for e in evs]
    assert types[-1] == "done" and evs[-1]["data"]["status"] == "completed"
    assert "approval_request" in types and "approval_resolved" in types
    assert (proj / "hello.py").read_text(encoding="utf-8") == "def hi():\n    return 'hello'\n"
    outs = "".join(e["data"]["text"] for e in evs if e["type"] == "tool_output")
    assert "2" in outs
    done_cmd = [e["data"] for e in evs if e["type"] == "tool_call" and e["data"]["tool"] == "run_command"
                and e["data"]["status"] == "done"]
    assert done_cmd and done_cmd[0]["exit_code"] == 0
    changes = {c["path"]: c["status"] for c in evs[-1]["data"]["changes"]}
    assert changes == {"hello.py": "modified", "add.py": "added"}
    paths = {e["data"]["path"] for e in evs if e["type"] == "file_changed"}
    assert {"hello.py", "add.py"} <= paths
    # 智能体模式的系统提示里有工具说明；工具列表包含写入与命令
    tools = {t["function"]["name"] for t in gw.requests[0]["tools"]}
    assert {"read_file", "edit_file", "write_file", "run_command"} <= tools
    # 撤销
    assert set(mgr.revert(run["id"])) == {"hello.py", "add.py"}
    assert (proj / "hello.py").read_text(encoding="utf-8") == "def hi():\n    return 'hi'\n"
    assert not (proj / "add.py").exists()


async def test_denied_command_is_not_executed(tmp_path):
    script = [[call("run_command", command="New-Item -ItemType File boom.txt; touch boom.txt")], "好的，没有执行。"]
    store, gw, mgr, conv, proj = setup(tmp_path, script)
    run = mgr.start(conv["id"], "x", RunConfig(mode="direct"))
    evs = await asyncio.wait_for(drive(mgr, run["id"], ["deny"]), 30)
    assert not (proj / "boom.txt").exists()
    denied = [e for e in evs if e["type"] == "tool_call" and e["data"]["status"] == "denied"]
    assert denied
    tool_msg = [m for m in gw.requests[-1]["messages"] if m["role"] == "tool"][0]["content"]
    assert "拒绝" in tool_msg


async def test_read_only_permission_offers_no_write_tools_and_blocks_calls(tmp_path):
    script = [[call("write_file", path="x.txt", content="no")], "只读模式下不能写。"]
    store, gw, mgr, conv, proj = setup(tmp_path, script)
    run = mgr.start(conv["id"], "x", RunConfig(mode="direct", permission="read_only"))
    await asyncio.wait_for(drive(mgr, run["id"]), 30)
    tools = {t["function"]["name"] for t in gw.requests[0]["tools"]}
    assert {"list_dir", "read_file", "search_files", "glob_files"} <= tools
    assert not (tools & {"write_file", "edit_file", "delete_file", "move_file", "run_command"})
    assert not (proj / "x.txt").exists(), "即使模型硬要调用，未提供的工具也必须被拒绝"


async def test_full_permission_runs_commands_without_approval(tmp_path):
    script = [[call("run_command", command="python -c \"print(42)\"")], "ok"]
    store, gw, mgr, conv, proj = setup(tmp_path, script)
    run = mgr.start(conv["id"], "x", RunConfig(mode="direct", permission="full"))
    evs = await asyncio.wait_for(drive(mgr, run["id"]), 30)
    assert "approval_request" not in [e["type"] for e in evs]
    assert "42" in "".join(e["data"]["text"] for e in evs if e["type"] == "tool_output")


async def test_cancel_while_waiting_for_approval(tmp_path):
    script = [[call("run_command", command="echo hi")], "never"]
    store, gw, mgr, conv, proj = setup(tmp_path, script)
    run = mgr.start(conv["id"], "x", RunConfig(mode="direct"))

    async def consume():
        out = []
        async for e in mgr.stream(run["id"], 0):
            if e is None:
                continue
            out.append(e)
            if e["type"] == "approval_request":
                await mgr.cancel(run["id"])
        return out

    evs = await asyncio.wait_for(consume(), 30)
    assert evs[-1]["data"]["status"] == "cancelled"
    assert [e["data"]["decision"] for e in evs if e["type"] == "approval_resolved"] == ["deny"]


async def test_attachments_are_included_in_task(tmp_path):
    script = ["看到了 hello.py"]
    store, gw, mgr, conv, proj = setup(tmp_path, script)
    run = mgr.start(conv["id"], "解释 @hello.py", RunConfig(mode="direct"), ["hello.py"])
    await asyncio.wait_for(drive(mgr, run["id"]), 30)
    user_msg = gw.requests[0]["messages"][-1]["content"]
    assert "用户引用的文件" in user_msg and "return 'hi'" in user_msg


async def test_explorer_gets_read_only_tools_in_collab(tmp_path):
    from tests.fakes import FakeGateway   # 复用结构化输出的假实现

    class Mixed(FakeGateway):
        def __init__(self):
            super().__init__()
            self.tool_lists = []

        async def stream(self, model, messages, **kw):
            self.tool_lists.append({t["function"]["name"] for t in (kw.get("tools") or [])})
            async for x in super().stream(model, messages, **kw):
                yield x

    proj = tmp_path / "proj"
    proj.mkdir()
    store = Store(tmp_path / "t.db")
    gw = Mixed()
    mgr = RunManager(store, gw, tmp_path / "snap")  # type: ignore[arg-type]
    conv = store.create_conversation("t", str(proj.resolve()))
    run = mgr.start(conv["id"], "x", RunConfig())
    await asyncio.wait_for(drive(mgr, run["id"]), 30)
    explorer_tools, executor_tools = gw.tool_lists[0], gw.tool_lists[-1]
    assert explorer_tools == {"list_dir", "read_file", "search_files", "glob_files"}
    assert {"edit_file", "delete_file", "move_file", "run_command", "delegate"} <= executor_tools
    converger_msg = [m for r, m in gw.calls if r == "converger"][0][1]["content"]
    assert "修改工作区文件" in converger_msg and "执行命令" in converger_msg
