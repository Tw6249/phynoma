from dagrun import DagRunner, TaskGraph, TaskNode


def test_single_task():
    g = TaskGraph()
    g.add_task(TaskNode("hello", lambda inp, deps: inp["x"] + 1, inputs={"x": 2}))
    res = DagRunner().run(g)
    assert res.results["hello"].output == 3
