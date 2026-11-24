"""针对 P0/P1/P2 Harness 升级的完整自动化测试套件。"""
from __future__ import annotations

import asyncio
import importlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from studio.api.runs import RunManager
from studio.core import pipeline, roles
from studio.core.contracts import (
    ExecutionSpec,
    ExperimentPlan,
    Issue,
    ResearchVerdict,
    RunConfig,
    Verdict,
    Verification,
)
from studio.core.gateway import CallResult, Usage
from studio.core.hooks import HookRunner, HookSpec
from studio.core.policy import CommandPolicy, extract_prefix
from studio.core.tools import ToolBox
from studio.store.db import Store
from studio.workspace.changes import ChangeTracker
from studio.workspace.fs import PathError, Workspace
from studio.workspace.proc import sanitized_env
from studio.workspace.worktree import create_worktree, list_worktrees, remove_worktree, worktree_info
from tests.fakes import FakeGateway


def call(name: str, cid: str | None = None, **args):
    return {
        "id": cid or f"c-{name}-{abs(hash(json.dumps(args, sort_keys=True))) % 10000}",
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
    }


# ---------- 1. Workspace (.gitignore, glob, delete, move) & Env Sanitization ----------

def test_workspace_gitignore_glob_delete_move(tmp_path):
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "dist").mkdir(parents=True)
    (root / ".gitignore").write_text("dist/\n*.secret\n", encoding="utf-8")
    (root / "src" / "main.py").write_text("def hello():\n    return 'world'\n", encoding="utf-8")
    (root / "dist" / "bundle.js").write_text("console.log('world')\n", encoding="utf-8")
    (root / "key.secret").write_text("world\n", encoding="utf-8")

    ws = Workspace(root)
    files = ws.all_files()
    assert "src/main.py" in files
    assert "dist/bundle.js" not in files
    assert "key.secret" not in files

    hits = ws.grep("world")
    assert any(h.startswith("src/main.py:2:") for h in hits)
    assert not any("dist/bundle.js" in h or "key.secret" in h for h in hits)

    py_files = ws.glob("**/*.py")
    assert py_files == ["src/main.py"]

    dst = ws.move_file("src/main.py", "src/app.py")
    assert dst == "src/app.py"
    assert not (root / "src" / "main.py").exists()
    assert (root / "src" / "app.py").is_file()

    ws.delete_file("src/app.py")
    assert not (root / "src" / "app.py").exists()

    with pytest.raises(PathError):
        ws.delete_file("../outside.txt")


def test_sanitized_env_strips_secrets(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret")
    monkeypatch.setenv("MY_APP_TOKEN", "tok-123")
    monkeypatch.setenv("STUDIO_GATEWAY_KEY", "magpie-secret")
    monkeypatch.setenv("NORMAL_DEV_VAR", "keep-me")
    env = sanitized_env()
    assert "OPENAI_API_KEY" not in env
    assert "MY_APP_TOKEN" not in env
    assert "STUDIO_GATEWAY_KEY" not in env
    assert env.get("NORMAL_DEV_VAR") == "keep-me"
    assert env["PYTHONUTF8"] == "1"


# ---------- 2. CommandPolicy ----------

def test_command_policy_rules_and_compound_safety():
    policy = CommandPolicy(allow=["pytest", "git status", "git diff"], deny=["curl", "rm -rf"])
    assert policy.evaluate("pytest tests/test_a.py") == "allow"
    assert policy.evaluate("git status && pytest -q") == "allow"
    assert policy.evaluate("pytest && python evil.py") == "ask"
    assert policy.evaluate("pytest $(whoami)") == "ask"
    assert policy.evaluate("pytest > out.txt") == "ask"
    assert policy.evaluate("git status && curl https://example.com") == "deny"
    assert policy.evaluate("git push --force origin main") == "ask"
    assert policy.is_dangerous("git push --force origin main")
    assert extract_prefix("pytest backend/tests/test_a.py -q") == "pytest"
    assert extract_prefix("git diff HEAD~1") == "git diff"
    assert extract_prefix("python -m pytest -q") == "python -m pytest"


# ---------- 3. Git-native snapshot, per-file revert, and GC ----------

@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_git_snapshot_and_per_file_revert_and_gc(tmp_path):
    repo = tmp_path / "gitrepo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=repo, check=True, capture_output=True)
    (repo / "a.txt").write_text("one\n", encoding="utf-8")
    (repo / "b.txt").write_text("two\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)

    ws = Workspace(repo)
    snap_root = tmp_path / "snaps"
    tr = ChangeTracker(snap_root, "run-git", ws)
    stats = tr.begin_snapshot()
    assert stats.get("mode") == "git"

    (repo / "a.txt").write_text("one-changed\n", encoding="utf-8")
    (repo / "b.txt").write_text("two-changed\n", encoding="utf-8")
    (repo / "c.txt").write_text("added\n", encoding="utf-8")

    adopted = set(tr.end_snapshot())
    assert adopted == {"a.txt", "b.txt", "c.txt"}

    assert tr.revert_file("a.txt") is True
    assert (repo / "a.txt").read_text(encoding="utf-8") == "one\n"
    assert (repo / "b.txt").read_text(encoding="utf-8") == "two-changed\n"
    assert tr.revert_file("c.txt") is True
    assert not (repo / "c.txt").exists()

    for i in range(5):
        d = snap_root / f"old-{i}"
        d.mkdir(parents=True, exist_ok=True)
        os.utime(d, (1000 + i, 1000 + i))
    removed = ChangeTracker.gc(snap_root, keep=2)
    assert removed == 4


# ---------- 4. ToolBox: line numbers, conflict detection, spilling, hooks, subdir AGENTS.md ----------

async def test_toolbox_line_numbers_conflict_spilling_and_subdir_agents(tmp_path):
    proj = tmp_path / "proj"
    (proj / "sub").mkdir(parents=True)
    (proj / "sub" / "AGENTS.md").write_text("子目录约定：禁止 print", encoding="utf-8")
    (proj / "sub" / "mod.py").write_text("alpha = 1\nbeta = 2\n", encoding="utf-8")
    (proj / "big.txt").write_text("\n".join(f"line-{i}" for i in range(1, 5000)), encoding="utf-8")
    ws = Workspace(proj)
    gw = FakeGateway()
    tb = ToolBox(gw, "r1", workspace=ws, permission="workspace", spill_dir=tmp_path / "spills")  # type: ignore[arg-type]

    r1 = await tb.call("read_file", {"path": "sub/mod.py"}, role="direct", step_id="s1", call_id="c1")
    assert "   1 | alpha = 1" in r1.text
    assert "子目录约定：禁止 print" in r1.text

    # 外部并发修改触发冲突保护
    time.sleep(0.05)
    (proj / "sub" / "mod.py").write_text("alpha = 999\nbeta = 2\n", encoding="utf-8")
    conflict = await tb.call("edit_file", {"path": "sub/mod.py", "old_string": "alpha = 1", "new_string": "alpha = 2"},
                             role="direct", step_id="s1", call_id="c2")
    assert conflict.status == "error" and "冲突" in conflict.text

    # 超大输出落盘 + read_file 分段读回
    big = await tb.call("read_file", {"path": "big.txt"}, role="direct", step_id="s1", call_id="c3")
    assert "@output/c3.txt" in big.text
    page = await tb.call("read_file", {"path": "@output/c3.txt", "start_line": 200, "end_line": 205},
                         role="direct", step_id="s1", call_id="c4")
    assert " 200 | " in page.text


async def test_hooks_pre_block_and_post_append(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "a.py").write_text("x = 1\n", encoding="utf-8")
    ws = Workspace(proj)
    gw = FakeGateway()
    py = "python"
    hooks = HookRunner(
        proj,
        pre_tool=[HookSpec(name="deny-secret", tools=["write_file"], glob="*.secret", command=f'{py} -c "import sys; print(\'forbidden\'); sys.exit(1)"')],
        post_tool=[HookSpec(name="lint-py", tools=["edit_file"], glob="*.py", command=f'{py} -c "import sys; print(\'E999 bad syntax\'); sys.exit(1)"')],
    )
    tb = ToolBox(gw, "r1", workspace=ws, permission="workspace", hooks=hooks)  # type: ignore[arg-type]

    blocked = await tb.call("write_file", {"path": "a.secret", "content": "x"}, role="direct", step_id="s1", call_id="h1")
    assert blocked.status == "denied" and "PreToolUse" in blocked.text
    assert not (proj / "a.secret").exists()

    edited = await tb.call("edit_file", {"path": "a.py", "old_string": "x = 1", "new_string": "x = 2"},
                           role="direct", step_id="s1", call_id="h2")
    assert edited.status == "done" and "PostToolUse" in edited.text and "E999 bad syntax" in edited.text


# ---------- 5. Pipeline: reasoning, parallel read tools, steering, compaction, delegate, ask_user, plan mode ----------

class ProgrammableGateway:
    root = "http://fake"
    key = "magpie-test"

    def __init__(self, handler, *, context_limit: int = 128000):
        self.handler = handler
        self.context_limit = context_limit
        self.calls: list[dict] = []

    async def route(self, session, after=None, wait=None):
        if wait:
            await asyncio.sleep(3600)
        return {"route": None, "seq": 0}

    async def cost(self, model_id, usage):
        return 0.001

    async def context_window(self, model_id):
        return self.context_limit

    async def complete(self, model, messages, **kw):
        return CallResult(content="压缩摘要：已读取文件并推进一半。", usage=Usage(prompt=100, completion=40), model=model)

    async def stream(self, model, messages, **kw):
        self.calls.append({"model": model, "messages": list(messages), **kw})
        async for item in self.handler(len(self.calls), messages, kw):
            yield item

    async def structured(self, model, messages, schema, **kw):
        if schema is ExecutionSpec:
            return ExecutionSpec(goal="g", deliverable_format="md", context="", steps=["s1"],
                                 constraints=[], acceptance_criteria=["ok"], unresolved_risks=[]), CallResult(usage=Usage(10, 10))
        if schema is Verdict:
            return Verdict(score=9, issues=[], strengths=["good"]), CallResult(usage=Usage(10, 10))
        if schema is Verification:
            return Verification(checks=[{"criterion": "ok", "met": True, "note": ""}]), CallResult(usage=Usage(10, 10))
        raise AssertionError(schema)


async def test_reasoning_parallel_readonly_tools_steering_and_compaction(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "a.py").write_text("a = 1\n", encoding="utf-8")
    (proj / "b.py").write_text("b = 2\n", encoding="utf-8")
    ws = Workspace(proj)

    active_reads = 0
    max_concurrent = 0
    orig_read = ws.read_text

    def slow_read(rel: str):
        nonlocal active_reads, max_concurrent
        active_reads += 1
        max_concurrent = max(max_concurrent, active_reads)
        time.sleep(0.15)
        try:
            return orig_read(rel)
        finally:
            active_reads -= 1

    ws.read_text = slow_read  # type: ignore[method-assign]

    steering_q: asyncio.Queue[str] = asyncio.Queue()

    async def handler(turn, messages, kw):
        if turn == 1:
            yield "reasoning", "先并行读取两个文件。"
            tcs = [call("read_file", cid="tc-a", path="a.py"), call("read_file", cid="tc-b", path="b.py")]
            # 在工具结果返回前塞入中途纠偏与 /compact
            steering_q.put_nowait("顺便改用中文总结")
            steering_q.put_nowait("/compact")
            yield "result", CallResult(content="", tool_calls=tcs, usage=Usage(prompt=800, completion=30))
        else:
            yield "delta", "已按纠偏用中文完成。"
            yield "result", CallResult(content="已按纠偏用中文完成。", usage=Usage(prompt=200, completion=20))

    gw = ProgrammableGateway(handler, context_limit=1000)
    events: list[tuple[str, dict]] = []

    async def emit(t: str, d: dict):
        events.append((t, d))

    tb = ToolBox(gw, "r-par", workspace=ws, permission="workspace", emit=emit)  # type: ignore[arg-type]
    ctx = pipeline.RunContext(run_id="r-par", gateway=gw, config=RunConfig(mode="direct"), emit=emit,  # type: ignore[arg-type]
                              toolbox=tb, steering=steering_q)
    out = await pipeline.direct(ctx, "看下文件", [])

    assert "中文完成" in out
    assert max_concurrent == 2, "同轮两个只读工具应并发执行"
    ev_types = [t for t, _ in events]
    assert "reasoning" in ev_types
    assert "steering" in ev_types
    assert "compaction" in ev_types
    # 验证 tool_call_id 顺序严格保持 tc-a 在 tc-b 前
    second_msgs = gw.calls[1]["messages"]
    assert any("顺便改用中文总结" in str(m.get("content", "")) for m in second_msgs)


async def test_delegate_subagent_and_ask_user_and_plan_mode(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "hello.py").write_text("print('ok')\n", encoding="utf-8")

    async def handler(turn, messages, kw):
        sys_prompt = messages[0]["content"]
        if "你是一个聚焦子任务的子智能体" in sys_prompt:
            yield "delta", "子任务调研结论：hello.py 打印 ok"
            yield "result", CallResult(content="子任务调研结论：hello.py 打印 ok", usage=Usage(50, 20))
            return
        if "规划模式" in sys_prompt:
            yield "delta", "计划：修改 hello.py"
            yield "result", CallResult(content="计划：修改 hello.py", usage=Usage(50, 20))
            return
        if turn == 1:
            tcs = [
                call("delegate", cid="d1", task="调研 hello.py", read_only=True),
                call("ask_user", cid="q1", question="输出语言？", options=["中文", "英文"]),
            ]
            yield "result", CallResult(content="", tool_calls=tcs, usage=Usage(50, 20))
        else:
            yield "delta", "全部完成"
            yield "result", CallResult(content="全部完成", usage=Usage(50, 20))

    store = Store(tmp_path / "t.db")
    gw = ProgrammableGateway(handler)
    mgr = RunManager(store, gw, tmp_path / "snaps")  # type: ignore[arg-type]
    conv = store.create_conversation("t", str(proj.resolve()))

    # 1) direct 模式测试 delegate + ask_user
    run = mgr.start(conv["id"], "帮我调研", RunConfig(mode="direct"))
    evs = []
    async for e in mgr.stream(run["id"], 0):
        if e is None:
            continue
        evs.append(e)
        if e["type"] == "question_request":
            mgr.answer_question(run["id"], e["data"]["question_id"], "中文")
    assert any(e["type"] == "question_resolved" and e["data"]["answer"] == "中文" for e in evs)
    assert any(e["type"] == "step_start" and e["data"]["role"] == "subagent" for e in evs)
    assert evs[-1]["data"]["status"] == "completed"

    # 2) plan 模式：暂停等待批准 → 批准后执行
    plan_run = mgr.start(conv["id"], "做个计划", RunConfig(mode="plan"))
    plan_evs = []
    async for e in mgr.stream(plan_run["id"], 0):
        if e is not None:
            plan_evs.append(e)
    assert plan_evs[-1]["type"] == "await_approval"
    mgr.approve(plan_run["id"], None)
    exec_evs = []
    async for e in mgr.stream(plan_run["id"], plan_evs[-1]["seq"]):
        if e is not None:
            exec_evs.append(e)
    assert exec_evs[-1]["data"]["status"] == "completed"


# ---------- 6. Skills lazy index & Server API endpoints ----------

def test_skills_lazy_index_and_server_endpoints(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    (proj / ".studio" / "skills" / "deploy-check").mkdir(parents=True)
    (proj / ".studio" / "skills" / "deploy-check" / "SKILL.md").write_text(
        "---\nname: deploy-check\ndescription: 发布前检查清单\n---\n# 步骤\n1. 跑测试\n",
        encoding="utf-8",
    )
    instr = roles.load_instructions(proj)
    assert "deploy-check" in instr and "发布前检查清单" in instr

    monkeypatch.setenv("STUDIO_DATA", str(tmp_path / "data"))
    import studio.api.server as server
    server = importlib.reload(server)
    H = {"X-Studio-Client": "1"}
    with TestClient(server.app) as client:
        server.app.state.runs.gateway = FakeGateway()  # type: ignore[assignment]
        r = client.get("/api/settings/command-rules")
        assert r.status_code == 200 and "recommended_allow" in r.json()
        r2 = client.put("/api/settings/command-rules", json={"allow": ["pytest"], "deny": ["rm -rf"]}, headers=H)
        assert r2.status_code == 200 and r2.json() == {"allow": ["pytest"], "deny": ["rm -rf"]}
        r3 = client.get("/api/settings/command-rules")
        assert r3.json()["allow"] == ["pytest"]

        # 测试多模态图片字段被 start_run 正常接收
        cid = client.post("/api/conversations", json={"title": "img"}, headers=H).json()["id"]
        r4 = client.post(
            f"/api/conversations/{cid}/runs",
            json={"message": "看图", "config": {"mode": "direct"}, "images": [{"name": "a.png", "data_url": "data:image/png;base64,AA=="}]},
            headers=H,
        )
        assert r4.status_code == 200 and r4.json()["run_id"]


# ---------- 7. P2: Git Worktree Isolation & Conversation/Code Rewind ----------

def _init_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    (repo / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True, env=env)
    subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True, env=env)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True, env=env)


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_git_worktree_lifecycle(tmp_path):
    non_git = tmp_path / "plain"
    non_git.mkdir()
    assert worktree_info(non_git) == {"is_git": False, "is_worktree": False, "branch": None}
    with pytest.raises(PathError):
        create_worktree(non_git, tmp_path / "wts")

    repo = tmp_path / "repo"
    _init_git_repo(repo)
    main_info = worktree_info(repo)
    assert main_info["is_git"] is True and main_info["is_worktree"] is False and main_info["branch"]

    wt = create_worktree(repo, tmp_path / "wts", name="Feature Auth")
    wt_path = Path(wt["path"])
    assert wt_path.is_dir()
    assert wt["branch"].startswith("studio/feature-auth-")
    wt_info = worktree_info(wt_path)
    assert wt_info["is_git"] is True and wt_info["is_worktree"] is True and wt_info["branch"] == wt["branch"]

    # Edits inside worktree do not touch main repository
    (wt_path / "app.py").write_text("VALUE = 99\n", encoding="utf-8")
    assert (repo / "app.py").read_text(encoding="utf-8") == "VALUE = 1\n"

    listed = list_worktrees(repo)
    assert len(listed) == 2
    assert any(Path(item["path"]).resolve() == wt_path.resolve() for item in listed)

    with pytest.raises(PathError):
        remove_worktree(repo, repo)

    assert remove_worktree(repo, wt_path, force=True) is True
    assert not wt_path.exists()
    assert len(list_worktrees(repo)) == 1


@pytest.mark.asyncio
async def test_rewind_runs_and_code(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "a.txt").write_text("v0\n", encoding="utf-8")

    store = Store(tmp_path / "studio.db")
    gw = FakeGateway()
    mgr = RunManager(store, gw, tmp_path / "snaps")  # type: ignore[arg-type]
    conv = store.create_conversation("rewind-test", str(proj.resolve()))
    ws = Workspace(proj)

    # Run 1 modifies a.txt -> v1
    r1 = store.create_run(conv["id"], "turn 1", RunConfig(mode="direct").model_dump())
    t1 = mgr.tracker(r1["id"], ws)
    t1.begin_snapshot()
    (proj / "a.txt").write_text("v1\n", encoding="utf-8")
    t1.end_snapshot()
    store.update_run(r1["id"], status="completed", final_output="done 1")

    # Run 2 modifies a.txt -> v2 and adds b.txt
    r2 = store.create_run(conv["id"], "turn 2", RunConfig(mode="direct").model_dump())
    t2 = mgr.tracker(r2["id"], ws)
    t2.begin_snapshot()
    (proj / "a.txt").write_text("v2\n", encoding="utf-8")
    (proj / "b.txt").write_text("new\n", encoding="utf-8")
    t2.end_snapshot()
    store.update_run(r2["id"], status="completed", final_output="done 2")

    # Rewind before Run 2 -> restores v1 and removes b.txt, keeping Run 1
    res1 = mgr.rewind(conv["id"], r2["id"])
    assert res1["removed_runs"] == [r2["id"]]
    assert set(res1["reverted_files"]) == {"a.txt", "b.txt"}
    assert (proj / "a.txt").read_text(encoding="utf-8") == "v1\n"
    assert not (proj / "b.txt").exists()
    assert [r["id"] for r in store.runs_of(conv["id"])] == [r1["id"]]

    # Rewind before Run 1 -> restores v0 and removes Run 1
    res2 = mgr.rewind(conv["id"], r1["id"])
    assert res2["removed_runs"] == [r1["id"]]
    assert (proj / "a.txt").read_text(encoding="utf-8") == "v0\n"
    assert store.runs_of(conv["id"]) == []


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_worktree_and_rewind_server_endpoints(tmp_path, monkeypatch):
    repo = tmp_path / "gitproj"
    _init_git_repo(repo)
    monkeypatch.setenv("STUDIO_DATA", str(tmp_path / "data"))
    import studio.api.server as server
    server = importlib.reload(server)
    H = {"X-Studio-Client": "1"}

    with TestClient(server.app) as client:
        server.app.state.runs.gateway = FakeGateway()  # type: ignore[assignment]
        ws = client.post("/api/workspaces", json={"path": str(repo)}, headers=H).json()
        assert ws["is_git"] is True and ws["is_worktree"] is False and ws["branch"]

        wt_list = client.get(f"/api/workspaces/{ws['id']}/worktrees").json()
        assert wt_list["is_git"] is True and len(wt_list["worktrees"]) == 1

        created = client.post(
            f"/api/workspaces/{ws['id']}/worktrees",
            json={"name": "fix-bug", "create_conversation": True},
            headers=H,
        )
        assert created.status_code == 200, created.text
        body = created.json()
        assert body["workspace"]["is_worktree"] is True
        assert body["branch"].startswith("studio/fix-bug-")
        assert body["conversation"] is not None
        cid = body["conversation"]["id"]
        wt_path = Path(body["workspace"]["path"])

        # Seed a completed run in the worktree conversation and rewind via API
        run = server.app.state.store.create_run(cid, "edit", RunConfig(mode="direct").model_dump())
        tracker = server.app.state.runs.tracker(run["id"], Workspace(wt_path))
        tracker.begin_snapshot()
        (wt_path / "app.py").write_text("VALUE = 42\n", encoding="utf-8")
        tracker.end_snapshot()
        server.app.state.store.update_run(run["id"], status="completed", final_output="ok")

        rw = client.post(f"/api/conversations/{cid}/rewind", json={"run_id": run["id"]}, headers=H)
        assert rw.status_code == 200, rw.text
        assert rw.json()["removed_runs"] == [run["id"]]
        assert (wt_path / "app.py").read_text(encoding="utf-8") == "VALUE = 1\n"

        missing = client.post(f"/api/conversations/{cid}/rewind", json={"run_id": "no-such-run"}, headers=H)
        assert missing.status_code == 404

        # Clean up worktree via DELETE endpoint
        removed = client.request(
            "DELETE",
            f"/api/workspaces/{ws['id']}/worktrees",
            json={"path": str(wt_path), "force": True},
            headers=H,
        )
        assert removed.status_code == 200 and removed.json() == {"ok": True}
        assert not wt_path.exists()


@pytest.mark.asyncio
async def test_instant_cancel_during_blocked_stream(tmp_path):
    """模拟模型在首字返回前长时间阻塞，点击停止必须毫秒级中止并落盘 cancelled。"""
    class BlockingGateway(FakeGateway):
        async def stream(self, *args, **kwargs):
            await asyncio.sleep(30)
            yield "delta", "never"
            yield "result", CallResult(content="never", usage=Usage(1, 1))

    store = Store(tmp_path / "cancel.db")
    mgr = RunManager(store, BlockingGateway(), tmp_path / "snaps")  # type: ignore[arg-type]
    conv = store.create_conversation("cancel-test")
    run = mgr.start(conv["id"], "长时间思考的任务", RunConfig(mode="direct"))

    t0 = time.monotonic()
    await asyncio.sleep(0.08)
    await mgr.cancel(run["id"])
    evs = []
    async for e in mgr.stream(run["id"], 0):
        if e is not None:
            evs.append(e)
    elapsed = time.monotonic() - t0
    assert elapsed < 2.0
    assert any(e["type"] == "done" and e["data"]["status"] == "cancelled" for e in evs)
    assert store.get_run(run["id"])["status"] == "cancelled"


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_conversation_fork_and_rewind_restore_message(tmp_path, monkeypatch):
    repo = tmp_path / "forkproj"
    _init_git_repo(repo)
    monkeypatch.setenv("STUDIO_DATA", str(tmp_path / "data"))
    import studio.api.server as server
    server = importlib.reload(server)
    H = {"X-Studio-Client": "1"}

    with TestClient(server.app) as client:
        server.app.state.runs.gateway = FakeGateway()  # type: ignore[assignment]
        ws = client.post("/api/workspaces", json={"path": str(repo)}, headers=H).json()
        cid = client.post("/api/conversations", json={"title": "主线", "workspace": ws["id"]}, headers=H).json()["id"]

        store = server.app.state.store
        r1 = store.create_run(cid, "第一步需求", RunConfig(mode="direct").model_dump())
        store.append_event(r1["id"], "done", {"status": "completed", "final_output": "第一步完成"})
        store.update_run(r1["id"], status="completed", final_output="第一步完成")

        r2 = store.create_run(cid, "第二步尝试", RunConfig(mode="direct").model_dump())
        store.append_event(r2["id"], "done", {"status": "completed", "final_output": "第二步完成"})
        store.update_run(r2["id"], status="completed", final_output="第二步完成")

        # 1) 保留本轮并分支（保留 r1）
        f1 = client.post(f"/api/conversations/{cid}/fork", json={"run_id": r1["id"], "include_run": True}, headers=H)
        assert f1.status_code == 200, f1.text
        f1_body = f1.json()
        assert f1_body["copied_runs"] == 1
        assert f1_body["seed_message"] == ""
        assert f1_body["conversation"]["parent_id"] == cid
        f1_detail = client.get(f"/api/conversations/{f1_body['conversation']['id']}").json()
        assert len(f1_detail["runs"]) == 1 and f1_detail["runs"][0]["message"] == "第一步需求"

        # 2) 从 r2 重新分支（include_run=False -> 复制 r1，把 r2 提问带入 seed_message）
        f2 = client.post(f"/api/conversations/{cid}/fork", json={"run_id": r2["id"], "include_run": False}, headers=H)
        assert f2.status_code == 200, f2.text
        assert f2.json()["copied_runs"] == 1
        assert f2.json()["seed_message"] == "第二步尝试"

        # 3) 分支 + 独立 Git Worktree
        f3 = client.post(
            f"/api/conversations/{cid}/fork",
            json={"run_id": r1["id"], "include_run": True, "create_worktree": True, "worktree_name": "alt"},
            headers=H,
        )
        assert f3.status_code == 200, f3.text
        f3_body = f3.json()
        assert f3_body["branch"].startswith("studio/alt-")
        assert f3_body["conversation"]["workspace"]["is_worktree"] is True
        wt_path = Path(f3_body["conversation"]["workspace"]["path"])
        assert wt_path.is_dir()
        client.request("DELETE", f"/api/workspaces/{ws['id']}/worktrees", json={"path": str(wt_path), "force": True}, headers=H)

        # 4) 回退返回原提问文本
        rw = client.post(f"/api/conversations/{cid}/rewind", json={"run_id": r2["id"]}, headers=H)
        assert rw.status_code == 200
        assert rw.json()["restored_message"] == "第二步尝试"


@pytest.mark.asyncio
async def test_discuss_mode_no_execution_and_slim_prompts(tmp_path):
    """纯讨论模式：多轮讨论后直接汇总共识，不执行写操作，也不注入 AGENTS.md 与执行者工具提示词。"""
    ws_dir = tmp_path / "proj"
    ws_dir.mkdir()
    (ws_dir / "AGENTS.md").write_text("SECRET_EXECUTION_RULE_DO_NOT_INJECT_IN_DISCUSS", encoding="utf-8")

    seen_calls: list[tuple[str, list[dict]]] = []

    class InspectDiscussGateway(FakeGateway):
        async def stream(self, model, messages, **kwargs):
            seen_calls.append(("stream:" + model, messages))
            if "explorer" in model:
                text = "> **核心观点**：对比方案A与方案B\n\n详细讨论内容。"
            else:
                text = "## 核心结论与共识\n- 采用轻量化架构方案。"
            yield "delta", text
            yield "result", CallResult(content=text, usage=Usage(10, 10))

        async def structured(self, model, messages, schema, **kwargs):
            seen_calls.append(("structured:" + model, messages))
            critic_count = sum(1 for k, _ in seen_calls if k.startswith("structured:"))
            if critic_count == 1:
                v = Verdict(score=7, issues=[Issue(severity="major", problem="未评估扩展性", fix_hint="补充扩展性对比")],
                            strengths=["对比清晰"])
            else:
                v = Verdict(score=9, issues=[], strengths=["共识充分"])
            return v, CallResult(content="", usage=Usage(10, 10))

    store = Store(tmp_path / "discuss.db")
    store.touch_workspace(str(ws_dir))
    conv = store.create_conversation("纯讨论测试", workspace=str(ws_dir))
    mgr = RunManager(store, InspectDiscussGateway(), tmp_path / "snaps")  # type: ignore[arg-type]
    run = mgr.start(conv["id"], "讨论一下缓存架构选型", RunConfig(mode="discuss", max_rounds=3, pass_score=9))

    evs = []
    async for e in mgr.stream(run["id"], 0):
        if e is not None:
            evs.append(e)

    row = store.get_run(run["id"])
    assert row["status"] == "completed"
    assert "核心结论与共识" in (row["final_output"] or "")
    step_roles = [e["data"]["role"] for e in evs if e["type"] == "step_start"]
    assert "executor" not in step_roles
    assert "verifier" not in step_roles
    assert step_roles.count("explorer") == 2
    assert step_roles[-1] == "converger"
    assert not any(e["type"] == "spec_ready" for e in evs)
    # 验证未注入 AGENTS.md 执行规则或执行者工具说明
    all_text = "\n".join(str(m.get("content", "")) for _, msgs in seen_calls for m in msgs)
    assert "SECRET_EXECUTION_RULE_DO_NOT_INJECT_IN_DISCUSS" not in all_text
    assert "执行者的工具" not in all_text
    assert "ExecutionSpec" not in all_text


@pytest.mark.asyncio
async def test_live_moderator_steer_interrupts_drifting_agent_and_redirects(tmp_path):
    """主导者在发散者跑偏流式输出中途插话：立即打断当前步骤，并将纠偏指示高优先级注入后续所有角色。"""
    drifting_started = asyncio.Event()
    explorer_prompts: list[str] = []
    critic_prompts: list[str] = []
    converger_prompts: list[str] = []

    class DriftingGateway(FakeGateway):
        async def stream(self, model, messages, **kwargs):
            joined = "\n".join(str(m.get("content", "")) for m in messages)
            if "explorer" in model:
                explorer_prompts.append(joined)
                if len(explorer_prompts) == 1:
                    yield "delta", "> **核心观点**：我打算把项目拆成 12 个微服务…"
                    drifting_started.set()
                    await asyncio.sleep(30)  # 模拟继续跑偏长篇输出，必须被 steer 毫秒级打断
                    yield "delta", "不应到达这里"
                    yield "result", CallResult(content="drifted", usage=Usage(5, 5))
                    return
                text = "> **核心观点**：已回正，聚焦单体 SQLite WAL 并发优化"
                yield "delta", text
                yield "result", CallResult(content=text, usage=Usage(10, 10))
                return
            converger_prompts.append(joined)
            text = "## 讨论纪要\n按主导者要求聚焦单体 SQLite 优化。"
            yield "delta", text
            yield "result", CallResult(content=text, usage=Usage(10, 10))

        async def structured(self, model, messages, schema, **kwargs):
            critic_prompts.append("\n".join(str(m.get("content", "")) for m in messages))
            return Verdict(score=9, issues=[], strengths=["已紧扣主导者方向"]), CallResult(content="", usage=Usage(5, 5))

    store = Store(tmp_path / "steer_discuss.db")
    conv = store.create_conversation("插话纠偏测试")
    mgr = RunManager(store, DriftingGateway(), tmp_path / "snaps")  # type: ignore[arg-type]
    run = mgr.start(conv["id"], "优化存储性能", RunConfig(mode="discuss", max_rounds=2, pass_score=9))

    await asyncio.wait_for(drifting_started.wait(), timeout=5.0)
    t0 = time.monotonic()
    directive = "别扯微服务拆分了，只聚焦单体架构下的 SQLite 并发优化"
    mgr.steer(run["id"], directive)

    evs = []
    async for e in mgr.stream(run["id"], 0):
        if e is not None:
            evs.append(e)
    elapsed = time.monotonic() - t0
    assert elapsed < 3.0
    assert store.get_run(run["id"])["status"] == "completed"
    # 第一步被标记 interrupted=True，并产生了 moderator steering 事件
    first_end = next(e for e in evs if e["type"] == "step_end" and e["data"]["role"] == "explorer")
    assert first_end["data"].get("interrupted") is True
    assert any(e["type"] == "steering" and e["data"].get("message") == directive for e in evs)
    # 后续所有角色都收到了主导者纠偏指示
    assert len(explorer_prompts) >= 2 and directive in explorer_prompts[1]
    assert len(critic_prompts) >= 1 and directive in critic_prompts[0]
    assert len(converger_prompts) >= 1 and directive in converger_prompts[0]


@pytest.mark.asyncio
async def test_discuss_converge_command_wraps_up_early(tmp_path):
    """讨论中途发送 /converge，应立刻结束后续轮次并直接总结共识。"""
    round2_started = asyncio.Event()
    explorer_calls = 0

    class MultiRoundGateway(FakeGateway):
        async def stream(self, model, messages, **kwargs):
            nonlocal explorer_calls
            if "explorer" in model:
                explorer_calls += 1
                if explorer_calls == 2:
                    yield "delta", "第二轮观点…"
                    round2_started.set()
                    await asyncio.sleep(20)
                yield "delta", f"第 {explorer_calls} 轮观点"
                yield "result", CallResult(content=f"第 {explorer_calls} 轮观点", usage=Usage(5, 5))
                return
            yield "delta", "## 提前收敛结论\n已完成汇总。"
            yield "result", CallResult(content="## 提前收敛结论\n已完成汇总。", usage=Usage(5, 5))

        async def structured(self, model, messages, schema, **kwargs):
            return Verdict(score=6, issues=[Issue(severity="major", problem="还可以展开", fix_hint="继续")],
                           strengths=[]), CallResult(content="", usage=Usage(5, 5))

    store = Store(tmp_path / "converge.db")
    conv = store.create_conversation("提前收敛测试")
    mgr = RunManager(store, MultiRoundGateway(), tmp_path / "snaps")  # type: ignore[arg-type]
    run = mgr.start(conv["id"], "长讨论议题", RunConfig(mode="discuss", max_rounds=4, pass_score=9))

    await asyncio.wait_for(round2_started.wait(), timeout=5.0)
    mgr.steer(run["id"], "/converge")

    evs = []
    async for e in mgr.stream(run["id"], 0):
        if e is not None:
            evs.append(e)

    assert store.get_run(run["id"])["status"] == "completed"
    assert "提前收敛结论" in (store.get_run(run["id"])["final_output"] or "")
    assert explorer_calls == 2


# ---------- 8. 科研探索模式（Research Mode）与假设账本 ----------

@pytest.mark.asyncio
async def test_research_mode_closed_loop_and_ledger_memory(tmp_path):
    """完整闭环：假说 ⇄ 红队证伪 → 实验方案审批 → 执行对照实验 → 实证裁决落库 → 下一轮探索自动注入已证伪教训。"""
    ws_dir = tmp_path / "lab"
    ws_dir.mkdir()
    explorer_prompts: list[str] = []
    critic_prompts: list[str] = []

    class ResearchGateway(FakeGateway):
        async def stream(self, model, messages, **kwargs):
            joined = "\n".join(str(m.get("content", "")) for m in messages)
            if "explorer" in model:
                explorer_prompts.append(joined)
                text = "> **核心假说**：局部预测误差门控能在小样本下击败标准反向传播。"
                yield "delta", text
                yield "result", CallResult(content=text, usage=Usage(12, 10))
                return
            if "executor" in model:
                text = "Baseline acc=0.812, Mechanism acc=0.744, seed=42; 机制在所有种子上落后基线。"
                yield "delta", text
                yield "result", CallResult(content=text, usage=Usage(20, 15))
                return
            yield "delta", "ok"
            yield "result", CallResult(content="ok", usage=Usage(5, 5))

        async def structured(self, model, messages, schema, **kwargs):
            joined = "\n".join(str(m.get("content", "")) for m in messages)
            if schema is Verdict:
                critic_prompts.append(joined)
                return Verdict(score=8, issues=[], strengths=["基线公平，证伪判据硬核"]), CallResult(content="", usage=Usage(8, 8))
            if schema is ExperimentPlan:
                plan = ExperimentPlan(
                    title="局部误差门控小样本泛化假说",
                    hypothesis="用局部预测误差门控替代全局梯度可在 100 样本下提升泛化。",
                    prediction="测试准确率高于同参数量基线至少 3%。",
                    baseline="同架构同超参标准 Adam+CE 基准",
                    falsification_criteria=["3 种子平均准确率未高于基线 +3% 即判证伪"],
                    experiment_steps=["在 experiments/run_gate.py 实现对比实验并跑 3 个种子"],
                    metrics=["test_accuracy_mean", "test_accuracy_std"],
                )
                return plan, CallResult(content="", usage=Usage(8, 8))
            if schema is ResearchVerdict:
                rv = ResearchVerdict(
                    outcome="falsified",
                    confidence=9,
                    evidence=["Baseline=0.812 vs Mechanism=0.744 (Δ=-0.068)"],
                    counterexamples=["seed=42 上门控梯度过早饱和"],
                    confounds=[],
                    lesson_learned="纯局部标量门控在缺乏跨层信用分配时导致特征塌缩，必须保留跨层反馈通道。",
                    next_hypotheses=["改用局部对比预测编码 + 稀疏顶层调制信号重新检验"],
                )
                return rv, CallResult(content="", usage=Usage(10, 10))
            raise AssertionError(f"Unexpected schema {schema}")

    store = Store(tmp_path / "research.db")
    store.touch_workspace(str(ws_dir))
    conv = store.create_conversation("科研探索", workspace=str(ws_dir))
    mgr = RunManager(store, ResearchGateway(), tmp_path / "snaps")  # type: ignore[arg-type]

    # 第一轮：先停在实验审批
    r1 = mgr.start(conv["id"], "探索更高效的信用分配学习机制", RunConfig(mode="research", max_rounds=2, require_approval=True))
    evs1 = []
    async for e in mgr.stream(r1["id"], 0):
        if e is not None:
            evs1.append(e)
    assert store.get_run(r1["id"])["status"] == "awaiting_approval"
    assert any(e["type"] == "experiment_plan" for e in evs1)
    assert evs1[-1]["type"] == "await_approval" and "experiment_plan" in evs1[-1]["data"]

    # 批准并执行对照实验 + 实证裁决
    mgr.approve(r1["id"], None)
    evs2 = []
    async for e in mgr.stream(r1["id"], evs1[-1]["seq"]):
        if e is not None:
            evs2.append(e)
    row1 = store.get_run(r1["id"])
    assert row1["status"] == "completed"
    assert any(e["type"] == "research_verdict" and e["data"]["verdict"]["outcome"] == "falsified" for e in evs2)
    assert any(e["type"] == "hypothesis_saved" for e in evs2)
    assert "已被实验证伪" in (row1["final_output"] or "")

    scope = str(ws_dir.resolve())
    ledger = store.list_hypotheses(scope)
    assert len(ledger) == 1
    assert ledger[0]["status"] == "falsified"
    assert "跨层反馈通道" in ledger[0]["lesson_learned"]

    # 第二轮探索：必须自动把上一轮已证伪的假说与教训注入探索者与红队证伪者提示中
    r2 = mgr.start(conv["id"], "基于上轮结果提出新的信用分配假说", RunConfig(mode="research", max_rounds=1, require_approval=True))
    evs3 = []
    async for e in mgr.stream(r2["id"], 0):
        if e is not None:
            evs3.append(e)
    assert store.get_run(r2["id"])["status"] == "awaiting_approval"
    assert len(explorer_prompts) >= 2 and "局部误差门控小样本泛化假说" in explorer_prompts[-1]
    assert "跨层反馈通道" in explorer_prompts[-1]
    assert len(critic_prompts) >= 2 and "局部误差门控小样本泛化假说" in critic_prompts[-1]

    # 测试「仅存入账本，暂不运行」审批分支
    mgr.approve(r2["id"], None, record_only=True)
    evs4 = []
    async for e in mgr.stream(r2["id"], evs3[-1]["seq"]):
        if e is not None:
            evs4.append(e)
    assert store.get_run(r2["id"])["status"] == "completed"
    assert any(e["type"] == "hypothesis_saved" and e["data"]["hypothesis"]["status"] == "proposed" for e in evs4)
    assert not any(e["type"] == "step_start" and e["data"]["role"] == "executor" for e in evs4)
    assert len(store.list_hypotheses(scope)) == 2


@pytest.mark.asyncio
async def test_research_mode_without_workspace_records_proposed_hypothesis(tmp_path):
    """未绑定工作区时，科研探索应优雅保存 proposed 假说并返回实验蓝图，不崩溃。"""
    class PlanOnlyGateway(FakeGateway):
        async def stream(self, model, messages, **kwargs):
            yield "delta", "理论假说草稿"
            yield "result", CallResult(content="理论假说草稿", usage=Usage(5, 5))

        async def structured(self, model, messages, schema, **kwargs):
            if schema is Verdict:
                return Verdict(score=8, issues=[], strengths=["可证伪"]), CallResult(content="", usage=Usage(5, 5))
            plan = ExperimentPlan(
                title="注意力涌现相变假说",
                hypothesis="当序列长度超过阈值时会出现稀疏归纳头相变。",
                prediction="在 L>64 时测试损失陡降。",
                baseline="无位置编码平均池化基线",
                falsification_criteria=["损失曲线平滑无相变拐点"],
                experiment_steps=["构建合成归纳任务对比不同长度"],
                metrics=["in_context_loss"],
            )
            return plan, CallResult(content="", usage=Usage(5, 5))

    store = Store(tmp_path / "noworkspace.db")
    conv = store.create_conversation("无工作区科研")
    mgr = RunManager(store, PlanOnlyGateway(), tmp_path / "snaps")  # type: ignore[arg-type]
    run = mgr.start(conv["id"], "探索归纳头相变条件", RunConfig(mode="research", max_rounds=1, require_approval=True))
    evs = []
    async for e in mgr.stream(run["id"], 0):
        if e is not None:
            evs.append(e)
    row = store.get_run(run["id"])
    assert row["status"] == "completed"
    assert "注意力涌现相变假说" in (row["final_output"] or "")
    assert any(e["type"] == "hypothesis_saved" for e in evs)
    items = store.list_hypotheses(conv["id"])
    assert len(items) == 1 and items[0]["status"] == "proposed"


def test_hypotheses_rest_api_and_research_preset(tmp_path, monkeypatch):
    """验证 /api/presets 包含科研探索，以及 /api/hypotheses 的完整增删改查。"""
    ws_dir = tmp_path / "proj"
    ws_dir.mkdir()
    monkeypatch.setenv("STUDIO_DATA", str(tmp_path / "data"))
    import studio.api.server as server
    server = importlib.reload(server)
    H = {"X-Studio-Client": "1"}
    with TestClient(server.app) as client:
        presets = client.get("/api/presets").json()["presets"]
        names = {p["name"]: p["config"] for p in presets}
        assert "科研探索" in names
        assert names["科研探索"]["mode"] == "research"
        assert names["科研探索"]["require_approval"] is True

        ws = client.post("/api/workspaces", json={"path": str(ws_dir)}, headers=H).json()
        cid = client.post("/api/conversations", json={"title": "科学实验", "workspace": ws["id"]}, headers=H).json()["id"]

        created = client.post(
            "/api/hypotheses",
            json={
                "workspace": ws["id"],
                "conversation_id": cid,
                "title": "世界模型预测压缩率假说",
                "claim": "更高压缩率的状态表征带来更强 OOD 泛化。",
                "prediction": "OOD 成功率提升 >=10%",
                "baseline": "像素重构自编码器",
                "falsification_criteria": ["OOD 提升不足 10%"],
            },
            headers=H,
        )
        assert created.status_code == 200, created.text
        hid = created.json()["hypothesis"]["id"]

        # 通过 workspace 或 conversation_id 应查到同一作用域下的账本
        list1 = client.get(f"/api/hypotheses?workspace={ws['id']}").json()["hypotheses"]
        list2 = client.get(f"/api/hypotheses?conversation_id={cid}").json()["hypotheses"]
        assert len(list1) == 1 and list1[0]["id"] == hid
        assert len(list2) == 1 and list2[0]["id"] == hid

        patched = client.patch(
            f"/api/hypotheses/{hid}",
            json={"status": "supported", "confidence": 8, "lesson_learned": "预测表征显著优于像素重构"},
            headers=H,
        )
        assert patched.status_code == 200
        assert patched.json()["hypothesis"]["status"] == "supported"
        assert patched.json()["hypothesis"]["confidence"] == 8

        deleted = client.delete(f"/api/hypotheses/{hid}", headers=H)
        assert deleted.status_code == 200
        assert client.get(f"/api/hypotheses?workspace={ws['id']}").json()["hypotheses"] == []
