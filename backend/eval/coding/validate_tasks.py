"""校验编码评估题目本身是否合格。

    backend/.venv/Scripts/python.exe backend/eval/coding/validate_tasks.py [task_id ...]

对每道题：
  1. 原始 repo + 隐藏测试：必须至少有一个测试失败（题目没有被预先解决）
  2. repo + solution + 隐藏测试：必须全部通过
退出码非 0 表示有题不合格。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

TASKS = Path(__file__).resolve().parent / "tasks"
REQUIRED = ("task.md", "repo", "hidden_tests", "solution", "meta.yaml")


def run_hidden_tests(workdir: Path, hidden: Path) -> dict:
    """把隐藏测试复制到 workdir/_eval_tests 并运行；返回 {tests, passed, failed, errors, collect_error}。"""
    dest = workdir / "_eval_tests"
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(hidden, dest)
    xml = workdir / "_eval_report.xml"
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1"}
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "_eval_tests", "-q", "-p", "no:cacheprovider", f"--junitxml={xml}"],
        cwd=workdir, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=300)
    res = {"tests": 0, "passed": 0, "failed": 0, "errors": 0, "collect_error": False, "output": proc.stdout[-3000:]}
    if not xml.exists():
        res["collect_error"] = True
        return res
    root = ET.parse(xml).getroot()
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    for s in suites:
        res["tests"] += int(s.get("tests", 0))
        res["failed"] += int(s.get("failures", 0))
        res["errors"] += int(s.get("errors", 0))
        res["skipped"] = res.get("skipped", 0) + int(s.get("skipped", 0))
    res["passed"] = res["tests"] - res["failed"] - res["errors"] - res.get("skipped", 0)
    # 收集阶段出错时 junit 里的用例名是模块级的 error
    res["collect_error"] = any(tc.get("name", "") == "" or tc.find("error") is not None and tc.get("classname", "") == ""
                               for s in suites for tc in s.iter("testcase"))
    return res


def stage(task: Path, with_solution: bool) -> dict:
    with tempfile.TemporaryDirectory(prefix=f"eval-{task.name}-") as tmp:
        work = Path(tmp) / "ws"
        shutil.copytree(task / "repo", work)
        if with_solution:
            shutil.copytree(task / "solution", work, dirs_exist_ok=True)
        return run_hidden_tests(work, task / "hidden_tests")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    only = set(sys.argv[1:])
    tasks = sorted(p for p in TASKS.iterdir() if p.is_dir() and (not only or p.name in only))
    rows, bad = [], 0
    for t in tasks:
        missing = [r for r in REQUIRED if not (t / r).exists()]
        if missing:
            rows.append((t.name, "-", "-", "-", f"缺少 {', '.join(missing)}"))
            bad += 1
            continue
        before = stage(t, with_solution=False)
        after = stage(t, with_solution=True)
        problems = []
        if before["tests"] and before["passed"] == before["tests"]:
            problems.append("初始 repo 已全部通过")
        if after["tests"] < 4:
            problems.append(f"测试数 {after['tests']} < 4")
        if after["passed"] != after["tests"] or after["tests"] == 0:
            problems.append("参考答案未全部通过")
        ok = not problems
        bad += not ok
        rows.append((t.name, str(after["tests"]), f"{before['passed']}/{before['tests'] or '收集失败'}",
                     f"{after['passed']}/{after['tests']}", "合格" if ok else "；".join(problems)))
        if not ok:
            print(f"\n--- {t.name}：参考答案输出 ---\n{after['output']}")
    widths = [max(len(r[i]) for r in rows + [("题目", "测试数", "初始通过", "参考答案通过", "结论")]) for i in range(5)]
    header = ("题目", "测试数", "初始通过", "参考答案通过", "结论")
    print("\n" + " | ".join(h.ljust(w) for h, w in zip(header, widths)))
    print("-+-".join("-" * w for w in widths))
    for r in rows:
        print(" | ".join(c.ljust(w) for c, w in zip(r, widths)))
    print(f"\n{len(rows) - bad}/{len(rows)} 道题合格")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
