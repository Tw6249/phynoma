import pytest


@pytest.fixture
def run(tmp_path, capsys):
    db = str(tmp_path / "todo.json")

    def _run(*args):
        from todo.cli import main
        try:
            code = main(["--db", db, *args])
        except SystemExit as e:          # argparse 报错时会 SystemExit
            code = e.code
        out = capsys.readouterr()
        return code, out.out, out.err

    return _run


def test_add_and_list_unchanged(run):
    assert run("add", "买牛奶") == (0, "已添加 #1: 买牛奶\n", "")
    code, out, _ = run("list")
    assert code == 0 and out == "#1 [ ] 买牛奶\n"


def test_empty_list_unchanged(run):
    code, out, _ = run("list")
    assert code == 0 and out.strip() == "（空）"


def test_done_marks_item(run):
    run("add", "买牛奶")
    code, out, _ = run("done", "1")
    assert code == 0 and out.strip() == "已完成 #1: 买牛奶"


def test_list_shows_done_mark_and_persists(run):
    run("add", "买牛奶")
    run("add", "写周报")
    run("done", "2")
    code, out, _ = run("list")
    assert out.splitlines() == ["#1 [ ] 买牛奶", "#2 [x] 写周报"]


def test_done_twice(run):
    run("add", "买牛奶")
    run("done", "1")
    code, out, _ = run("done", "1")
    assert code == 0 and out.strip() == "#1 已经完成"


def test_done_unknown_id(run):
    run("add", "买牛奶")
    code, out, err = run("done", "9")
    assert code == 1 and "找不到 #9" in err
    _, listed, _ = run("list")
    assert listed == "#1 [ ] 买牛奶\n"
