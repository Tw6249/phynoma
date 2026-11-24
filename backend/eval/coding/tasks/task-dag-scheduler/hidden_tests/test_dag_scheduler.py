import pytest
from dagrun import CycleError, DagRunner, DuplicateTaskError, HashCache, MissingTaskError, TaskGraph, TaskNode


def test_execution_waves_diamond_and_sorting():
    g = TaskGraph()
    g.add_task(TaskNode("c", lambda i, d: d["a"] + d["b"], deps=["a", "b"]))
    g.add_task(TaskNode("b", lambda i, d: d["root"] * 2, deps=["root"]))
    g.add_task(TaskNode("a", lambda i, d: d["root"] + 1, deps=["root"]))
    g.add_task(TaskNode("root", lambda i, d: 10))
    g.add_task(TaskNode("extra", lambda i, d: 99))

    assert g.execution_waves() == [["extra", "root"], ["a", "b"], ["c"]]
    summary = DagRunner().run(g)
    assert summary.results["c"].output == 31
    assert summary.results["extra"].output == 99


def test_cycle_detection_and_path():
    g = TaskGraph()
    g.add_task(TaskNode("a", lambda i, d: 1, deps=["b"]))
    g.add_task(TaskNode("b", lambda i, d: 1, deps=["c"]))
    g.add_task(TaskNode("c", lambda i, d: 1, deps=["a"]))
    g.add_task(TaskNode("ok", lambda i, d: 1))

    with pytest.raises(CycleError) as ei:
        g.validate()
    cyc = ei.value.cycle
    assert len(cyc) >= 4
    assert cyc[0] == cyc[-1]
    assert set(cyc) == {"a", "b", "c"}


def test_missing_and_duplicate_errors():
    g = TaskGraph()
    g.add_task(TaskNode("a", lambda i, d: 1, deps=["ghost"]))
    with pytest.raises(DuplicateTaskError):
        g.add_task(TaskNode("a", lambda i, d: 2))
    with pytest.raises(MissingTaskError):
        g.validate()


def test_content_hash_caching_and_invalidation():
    calls = {"a": 0, "b": 0}
    cache = HashCache()
    assert cache.compute_key("t", {"x": 1, "y": 2}, {"d": 3}) == cache.compute_key("t", {"y": 2, "x": 1}, {"d": 3})

    def make_graph(val):
        g = TaskGraph()
        g.add_task(TaskNode("a", lambda i, d: (calls.__setitem__("a", calls["a"] + 1) or {"n": i["v"]}), inputs={"v": val}))
        g.add_task(TaskNode("b", lambda i, d: (calls.__setitem__("b", calls["b"] + 1) or d["a"]["n"] * 10), deps=["a"]))
        return g

    runner = DagRunner(cache=cache)
    s1 = runner.run(make_graph(5))
    assert s1.results["b"].output == 50
    assert s1.results["a"].cached is False and s1.results["b"].cached is False
    # Mutating returned dict must not corrupt cache
    s1.results["a"].output["n"] = -999

    s2 = runner.run(make_graph(5))
    assert s2.results["b"].output == 50
    assert s2.results["a"].cached is True and s2.results["b"].cached is True
    assert calls == {"a": 1, "b": 1}

    # Upstream input change invalidates both a and b
    s3 = runner.run(make_graph(6))
    assert s3.results["b"].output == 60
    assert s3.results["a"].cached is False and s3.results["b"].cached is False
    assert calls == {"a": 2, "b": 2}


def test_failure_propagation_keeps_independent_branch_running():
    executed = []

    def boom(i, d):
        executed.append("bad")
        raise RuntimeError("disk full")

    g = TaskGraph()
    g.add_task(TaskNode("bad", boom))
    g.add_task(TaskNode("down1", lambda i, d: executed.append("down1"), deps=["bad"]))
    g.add_task(TaskNode("down2", lambda i, d: executed.append("down2"), deps=["down1"]))
    g.add_task(TaskNode("indep1", lambda i, d: (executed.append("indep1") or 7)))
    g.add_task(TaskNode("indep2", lambda i, d: (executed.append("indep2") or d["indep1"] + 3), deps=["indep1"]))

    cache = HashCache()
    s = DagRunner(cache=cache).run(g)
    assert s.results["bad"].status == "failed"
    assert "disk full" in (s.results["bad"].error or "")
    assert s.results["down1"].status == "skipped"
    assert s.results["down2"].status == "skipped"
    assert s.results["indep1"].status == "ok"
    assert s.results["indep2"].status == "ok" and s.results["indep2"].output == 10
    assert "down1" not in executed and "down2" not in executed
