"""Git Worktree 隔离管理：允许在同一 Git 仓库下为不同会话创建独立工作树，实现无冲突并发。"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

from .fs import PathError, workspace_id

_GIT = shutil.which("git")
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def _read_head_branch(git_dir: Path) -> str | None:
    head = git_dir / "HEAD"
    if not head.is_file():
        return None
    try:
        raw = head.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return None
    if raw.startswith("ref: refs/heads/"):
        return raw[len("ref: refs/heads/"):]
    if raw.startswith("ref: "):
        return raw[5:]
    return raw[:10] if raw else None


def worktree_info(path: Path) -> dict:
    """零子进程开销的 Git / Worktree 状态探测，供工作区列表快速展示。"""
    dot_git = path / ".git"
    if dot_git.is_dir():
        return {"is_git": True, "is_worktree": False, "branch": _read_head_branch(dot_git)}
    if dot_git.is_file():
        branch = None
        try:
            line = dot_git.read_text(encoding="utf-8", errors="ignore").strip()
            if line.startswith("gitdir:"):
                raw_dir = line.split(":", 1)[1].strip()
                gdir = Path(raw_dir)
                if not gdir.is_absolute():
                    gdir = (path / gdir).resolve()
                branch = _read_head_branch(gdir)
        except OSError:
            pass
        return {"is_git": True, "is_worktree": True, "branch": branch}
    return {"is_git": False, "is_worktree": False, "branch": None}


def _run_git(repo_root: Path, *args: str, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    if not _GIT:
        raise RuntimeError("系统未安装 git，无法使用 Worktree 隔离。")
    return subprocess.run(
        [_GIT, *args],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=_NO_WINDOW,
    )


def list_worktrees(repo_root: Path) -> list[dict]:
    info = worktree_info(repo_root)
    if not info["is_git"]:
        return []
    res = _run_git(repo_root, "worktree", "list", "--porcelain")
    if res.returncode != 0:
        return []
    items: list[dict] = []
    cur: dict = {}
    for line in res.stdout.splitlines() + [""]:
        if not line.strip():
            if cur.get("path"):
                p = Path(cur["path"]).resolve()
                items.append({
                    "id": workspace_id(p),
                    "path": str(p),
                    "name": p.name or str(p),
                    "head": cur.get("head", ""),
                    "branch": cur.get("branch"),
                    "is_main": len(items) == 0,
                })
            cur = {}
            continue
        if line.startswith("worktree "):
            cur["path"] = line[9:].strip()
        elif line.startswith("HEAD "):
            cur["head"] = line[5:].strip()[:10]
        elif line.startswith("branch "):
            ref = line[7:].strip()
            cur["branch"] = ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ref
    return items


def _slugify(name: str | None) -> str:
    raw = re.sub(r"[^a-zA-Z0-9_-]+", "-", (name or "").strip()).strip("-").lower()
    suffix = uuid.uuid4().hex[:6]
    return f"{raw[:24]}-{suffix}" if raw else f"wt-{suffix}"


def create_worktree(repo_root: Path, worktrees_root: Path, name: str | None = None,
                    base_ref: str = "HEAD") -> dict:
    """为指定 Git 仓库创建独立的隔离 Worktree 及专属分支。"""
    repo_root = repo_root.resolve()
    if not worktree_info(repo_root)["is_git"]:
        raise PathError("当前工作区不是 Git 仓库，无法创建 Worktree。")
    head_chk = _run_git(repo_root, "rev-parse", "--verify", base_ref)
    if head_chk.returncode != 0:
        raise PathError(f"找不到基准提交 {base_ref}（请确保仓库至少有一次提交）。")
    slug = _slugify(name)
    branch = f"studio/{slug}"
    repo_bucket = worktrees_root / workspace_id(repo_root)
    repo_bucket.mkdir(parents=True, exist_ok=True)
    target = (repo_bucket / slug).resolve()
    res = _run_git(repo_root, "worktree", "add", "-b", branch, str(target), base_ref)
    if res.returncode != 0:
        raise RuntimeError(f"创建 Git Worktree 失败：{(res.stderr or res.stdout).strip()}")
    return {
        "id": workspace_id(target),
        "path": str(target),
        "name": f"{repo_root.name} ({slug})",
        "branch": branch,
        "is_git": True,
        "is_worktree": True,
        "repo_root": str(repo_root),
    }


def remove_worktree(repo_root: Path, wt_path: Path, force: bool = False) -> bool:
    """移除指定的隔离 Worktree 并清理 Git 引用。"""
    repo_root = repo_root.resolve()
    wt_path = wt_path.resolve()
    if wt_path == repo_root:
        raise PathError("不能移除主仓库本身。")
    args = ["worktree", "remove"]
    if force:
        args.append("--force")
    args.append(str(wt_path))
    res = _run_git(repo_root, *args)
    if res.returncode != 0:
        raise RuntimeError(f"移除 Worktree 失败：{(res.stderr or res.stdout).strip()}")
    _run_git(repo_root, "worktree", "prune")
    return True
