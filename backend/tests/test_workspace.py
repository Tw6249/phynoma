import asyncio
import time

import pytest

from studio.workspace.changes import ChangeTracker
from studio.workspace.fs import ConflictError, PathError, Workspace, browse
from studio.workspace.proc import Process


@pytest.fixture
def ws(tmp_path):
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "node_modules" / "x").mkdir(parents=True)
    (root / "src" / "app.py").write_text("print('hi')\n", encoding="utf-8")
    (root / "README.md").write_text("# 标题\n", encoding="utf-8")
    (root / "crlf.txt").write_bytes(b"a\r\nb\r\n")
    (root / "gbk.txt").write_bytes("中文内容".encode("gb18030"))
    (root / "bin.dat").write_bytes(b"\x00\x01\x02")
    return Workspace(root)


def test_paths_cannot_escape(ws):
    with pytest.raises(PathError):
        ws.resolve("../outside.txt")
    with pytest.raises(PathError):
        ws.resolve("C:/Windows/system.ini")
    with pytest.raises(PathError):
        ws.resolve("/etc/passwd")
    assert ws.resolve("src/../README.md").name == "README.md"


def test_tree_hides_ignored_and_sorts_dirs_first(ws):
    names = [e["name"] for e in ws.tree("")]
    assert "node_modules" not in names
    assert names[0] == "src"


def test_crlf_is_preserved_on_write(ws):
    tf = ws.read_text("crlf.txt")
    assert tf.text == "a\nb\n" and tf.eol == "\r\n"
    ws.write_text("crlf.txt", tf.text + "c\n")
    assert ws.resolve("crlf.txt").read_bytes() == b"a\r\nb\r\nc\r\n"
    ws.write_text("new.txt", "x\ny\n")
    assert ws.resolve("new.txt").read_bytes() == b"x\ny\n"


def test_encodings_and_binary(ws):
    assert ws.read_text("gbk.txt").text == "中文内容"
    assert ws.read_for_view("bin.dat")["kind"] == "binary"
    assert ws.read_for_view("README.md")["language"] == "markdown"


def test_write_conflict_detection(ws):
    mtime = ws.read_text("README.md").mtime
    time.sleep(0.05)
    ws.write_text("README.md", "changed\n")
    with pytest.raises(ConflictError):
        ws.write_text("README.md", "mine\n", base_mtime=mtime)


def test_fuzzy_search_and_grep(ws):
    assert ws.search("app")[0] == "src/app.py"
    assert ws.search("srcap")[0] == "src/app.py"
    assert all("node_modules" not in f for f in ws.search(""))
    assert ws.grep("print")[0].startswith("src/app.py:1:")


def test_browse_lists_folders(ws):
    r = browse(str(ws.root))
    assert [e["name"] for e in r["entries"]] == ["src"]   # node_modules 被隐藏，文件不列出
    assert browse(None)["entries"]


def test_change_tracker_diff_and_revert(ws, tmp_path):
    tr = ChangeTracker(tmp_path / "snap", "run-1", ws)
    tr.before_change("src/app.py")
    ws.write_text("src/app.py", "print('hi')\nprint('bye')\n")
    tr.before_change("src/new.py")
    ws.write_text("src/new.py", "x = 1\n")
    tr.before_change("src/app.py")                       # 第二次不覆盖原件
    ws.write_text("src/app.py", "print('changed')\n")
    ch = {c["path"]: c for c in ChangeTracker(tmp_path / "snap", "run-1").changes()}   # 从磁盘重新加载
    assert ch["src/app.py"]["status"] == "modified" and ch["src/app.py"]["before"] == "print('hi')\n"
    assert ch["src/new.py"]["status"] == "added" and ch["src/new.py"]["additions"] == 1
    reverted = ChangeTracker(tmp_path / "snap", "run-1").revert()
    assert set(reverted) == {"src/app.py", "src/new.py"}
    assert ws.resolve("src/app.py").read_text(encoding="utf-8") == "print('hi')\n"
    assert not ws.resolve("src/new.py").exists()


async def test_process_streams_output_and_exit_code(tmp_path):
    chunks = []

    async def on_output(t):
        chunks.append(t)

    res = await Process("Write-Output '你好'; exit 3" if __import__("os").name == "nt" else "echo 你好; exit 3",
                        tmp_path, on_output).run(timeout=30)
    assert res.exit_code == 3 and "你好" in res.output and "".join(chunks).strip().endswith("你好")


async def test_process_timeout_kills(tmp_path):
    cmd = "Start-Sleep -Seconds 30" if __import__("os").name == "nt" else "sleep 30"
    t0 = time.monotonic()
    res = await Process(cmd, tmp_path).run(timeout=1.5)
    assert res.timed_out and time.monotonic() - t0 < 15


async def test_process_cancel(tmp_path):
    cmd = "Start-Sleep -Seconds 30" if __import__("os").name == "nt" else "sleep 30"
    cancel = asyncio.Event()
    asyncio.get_running_loop().call_later(1.0, cancel.set)
    t0 = time.monotonic()
    res = await Process(cmd, tmp_path).run(timeout=60, cancel=cancel)
    assert res.killed and time.monotonic() - t0 < 15
