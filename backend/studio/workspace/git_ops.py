"""内置 Git 工作流引擎：状态查询、分支切换、多源 Diff（未提交/分支/提交历史）、提交推送与 PR 交付。"""
from __future__ import annotations

import difflib
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .fs import _decode

_GIT = shutil.which("git")
_GH = shutil.which("gh")
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
_EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
_MAX_DIFF_BYTES = 1024 * 1024


class GitOpError(RuntimeError):
    """Git / Source Control 操作异常。"""


def _git(root: Path, *args: str, timeout: int = 30, text: bool = True) -> subprocess.CompletedProcess:
    if not _GIT:
        raise GitOpError("系统未安装 git，无法执行 Git 操作。")
    cmd = [_GIT, "-c", "core.quotepath=false", *args]
    if text:
        return subprocess.run(
            cmd,
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=_NO_WINDOW,
        )
    return subprocess.run(
        cmd,
        cwd=str(root),
        capture_output=True,
        timeout=timeout,
        creationflags=_NO_WINDOW,
    )


def _is_git_repo(root: Path) -> bool:
    return bool(_GIT and ((root / ".git").is_dir() or (root / ".git").is_file()))


def _has_head(root: Path) -> bool:
    r = _git(root, "rev-parse", "--verify", "HEAD")
    return r.returncode == 0


def _git_show_bytes(root: Path, spec: str) -> bytes | None:
    try:
        r = _git(root, "show", spec, timeout=15, text=False)
        if r.returncode != 0:
            return None
        if len(r.stdout) > _MAX_DIFF_BYTES:
            return None
        return r.stdout
    except (OSError, subprocess.SubprocessError):
        return None


def _disk_bytes(root: Path, rel: str) -> bytes | None:
    p = (root / rel).resolve()
    try:
        p.relative_to(root.resolve())
    except ValueError:
        return None
    if not p.is_file():
        return None
    try:
        if p.stat().st_size > _MAX_DIFF_BYTES:
            return None
        return p.read_bytes()
    except OSError:
        return None


def _build_change_item(
    rel: str,
    before_raw: bytes | None,
    after_raw: bytes | None,
    *,
    status_hint: str | None = None,
    staged: bool | None = None,
    with_content: bool = True,
) -> dict[str, Any]:
    if status_hint in ("added", "modified", "deleted"):
        status = status_hint
    else:
        status = "added" if before_raw is None else ("deleted" if after_raw is None else "modified")
    b_dec = _decode(before_raw) if before_raw is not None else None
    a_dec = _decode(after_raw) if after_raw is not None else None
    before = b_dec.replace("\r\n", "\n") if b_dec is not None else None
    after = a_dec.replace("\r\n", "\n") if a_dec is not None else None
    adds = dels = 0
    if before is not None or after is not None:
        for line in difflib.unified_diff((before or "").splitlines(), (after or "").splitlines(), lineterm="", n=0):
            if line.startswith("+") and not line.startswith("+++"):
                adds += 1
            elif line.startswith("-") and not line.startswith("---"):
                dels += 1
    item: dict[str, Any] = {
        "path": rel,
        "status": status,
        "additions": adds,
        "deletions": dels,
    }
    if staged is not None:
        item["staged"] = staged
    if with_content:
        item["before"] = before
        item["after"] = after
    return item


def detect_default_branch(root: Path) -> str | None:
    r = _git(root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if r.returncode == 0 and r.stdout.strip():
        return r.stdout.strip()
    for candidate in ("origin/main", "main", "origin/master", "master"):
        chk = _git(root, "rev-parse", "--verify", candidate)
        if chk.returncode == 0:
            return candidate
    return None


def git_status(root: Path) -> dict[str, Any]:
    if not _is_git_repo(root):
        return {
            "is_git": False,
            "branch": None,
            "detached": False,
            "head_sha": None,
            "upstream": None,
            "ahead": 0,
            "behind": 0,
            "staged": 0,
            "unstaged": 0,
            "untracked": 0,
            "dirty_count": 0,
            "is_dirty": False,
            "default_branch": None,
            "remote_url": None,
            "gh_available": bool(_GH),
        }

    r = _git(root, "status", "--porcelain=v2", "--branch", "-uall")
    branch: str | None = None
    detached = False
    head_sha: str | None = None
    upstream: str | None = None
    ahead = behind = 0
    staged = unstaged = untracked = 0

    for line in r.stdout.splitlines():
        if line.startswith("# branch.oid "):
            oid = line[len("# branch.oid "):].strip()
            head_sha = None if oid == "(initial)" else oid[:10]
        elif line.startswith("# branch.head "):
            h = line[len("# branch.head "):].strip()
            if h == "(detached)":
                detached = True
                branch = head_sha or "HEAD"
            else:
                branch = h
        elif line.startswith("# branch.upstream "):
            upstream = line[len("# branch.upstream "):].strip()
        elif line.startswith("# branch.ab "):
            parts = line[len("# branch.ab "):].strip().split()
            for part in parts:
                if part.startswith("+"):
                    try:
                        ahead = int(part[1:])
                    except ValueError:
                        pass
                elif part.startswith("-"):
                    try:
                        behind = int(part[1:])
                    except ValueError:
                        pass
        elif line.startswith("? "):
            untracked += 1
        elif line.startswith(("1 ", "2 ", "u ")):
            xy = line.split(" ", 2)[1] if len(line.split(" ", 2)) > 1 else ".."
            if len(xy) >= 2:
                if xy[0] != ".":
                    staged += 1
                if xy[1] != ".":
                    unstaged += 1

    remote_r = _git(root, "remote", "get-url", "origin")
    remote_url = remote_r.stdout.strip() if remote_r.returncode == 0 and remote_r.stdout.strip() else None
    dirty_count = staged + unstaged + untracked
    return {
        "is_git": True,
        "branch": branch,
        "detached": detached,
        "head_sha": head_sha,
        "upstream": upstream,
        "ahead": ahead,
        "behind": behind,
        "staged": staged,
        "unstaged": unstaged,
        "untracked": untracked,
        "dirty_count": dirty_count,
        "is_dirty": dirty_count > 0,
        "default_branch": detect_default_branch(root),
        "remote_url": remote_url,
        "gh_available": bool(_GH),
    }


def list_branches(root: Path) -> dict[str, Any]:
    if not _is_git_repo(root):
        return {"current": None, "branches": []}
    fmt = "%(HEAD)%00%(refname:short)%00%(upstream:short)%00%(objectname:short)"
    r = _git(root, "for-each-ref", f"--format={fmt}", "refs/heads", "--sort=-committerdate")
    branches: list[dict[str, Any]] = []
    current: str | None = None
    if r.returncode == 0:
        for line in r.stdout.splitlines():
            parts = line.split("\x00")
            if len(parts) < 4:
                continue
            head_mark, name, upstream, sha = parts[0], parts[1], parts[2], parts[3]
            is_cur = head_mark.strip() == "*"
            if is_cur:
                current = name
            branches.append({
                "name": name,
                "current": is_cur,
                "upstream": upstream or None,
                "sha": sha,
                "is_remote": False,
            })
    return {"current": current, "branches": branches}


def switch_branch(root: Path, branch: str, *, create: bool = False, base_ref: str | None = None) -> dict[str, Any]:
    if not _is_git_repo(root):
        raise GitOpError("当前工作区不是 Git 仓库。")
    name = (branch or "").strip()
    if not name:
        raise GitOpError("分支名不能为空。")
    chk = _git(root, "check-ref-format", "--branch", name)
    if chk.returncode != 0:
        raise GitOpError(f"无效的 Git 分支名：{name}")
    args = ["checkout", "-b", name] if create else ["checkout", name]
    if create and base_ref and base_ref.strip():
        args.append(base_ref.strip())
    res = _git(root, *args)
    if res.returncode != 0:
        raise GitOpError((res.stderr or res.stdout).strip() or "切换分支失败")
    return git_status(root)


def uncommitted_changes(root: Path, *, max_files: int = 150, with_content: bool = True) -> list[dict[str, Any]]:
    """返回当前工作区所有未提交改动（含已暂存、未暂存与未跟踪文件）。"""
    if not _is_git_repo(root):
        return []
    r = _git(root, "status", "--porcelain=v1", "-uall", "-z", text=False)
    if r.returncode != 0:
        return []
    has_head = _has_head(root)
    tokens = r.stdout.split(b"\x00")
    out: list[dict[str, Any]] = []
    i = 0
    while i < len(tokens) and len(out) < max_files:
        raw_entry = tokens[i]
        i += 1
        if not raw_entry:
            continue
        entry = raw_entry.decode("utf-8", "replace")
        if len(entry) < 4:
            continue
        x, y = entry[0], entry[1]
        rel = entry[3:].replace("\\", "/")
        # Rename / Copy entries carry the original path in the next NUL token
        orig_rel = rel
        if x in ("R", "C") or y in ("R", "C"):
            if i < len(tokens):
                orig_rel = tokens[i].decode("utf-8", "replace").replace("\\", "/")
                i += 1

        if x == "?" and y == "?":
            before_raw = None
            after_raw = _disk_bytes(root, rel)
            status_hint = "added"
            staged = False
        else:
            before_raw = _git_show_bytes(root, f"HEAD:{orig_rel}") if has_head else None
            after_raw = _disk_bytes(root, rel)
            if x == "D" or y == "D":
                status_hint = "deleted" if after_raw is None else "modified"
            elif before_raw is None:
                status_hint = "added"
            else:
                status_hint = "modified"
            staged = x not in (" ", "?")
        out.append(_build_change_item(rel, before_raw, after_raw, status_hint=status_hint, staged=staged, with_content=with_content))
    return out


def branch_diff(root: Path, base_ref: str | None = None, *, max_files: int = 150, with_content: bool = True) -> dict[str, Any]:
    """返回当前工作区相对于基准分支（merge-base）的全部改动。"""
    if not _is_git_repo(root) or not _has_head(root):
        return {"base_ref": base_ref, "merge_base": None, "changes": []}
    target_base = (base_ref or "").strip() or detect_default_branch(root) or "HEAD~1"
    mb = _git(root, "merge-base", target_base, "HEAD")
    if mb.returncode != 0 or not mb.stdout.strip():
        # 回退：尝试直接以目标 ref 对比
        chk = _git(root, "rev-parse", "--verify", target_base)
        if chk.returncode != 0:
            return {"base_ref": target_base, "merge_base": None, "changes": []}
        merge_base = chk.stdout.strip()
    else:
        merge_base = mb.stdout.strip()

    r = _git(root, "diff", "--name-status", "-z", merge_base, text=False)
    if r.returncode != 0:
        return {"base_ref": target_base, "merge_base": merge_base[:10], "changes": []}
    tokens = [t.decode("utf-8", "replace") for t in r.stdout.split(b"\x00") if t]
    changes: list[dict[str, Any]] = []
    i = 0
    while i + 1 < len(tokens) and len(changes) < max_files:
        st = tokens[i]
        if st.startswith(("R", "C")) and i + 2 < len(tokens):
            old_rel = tokens[i + 1].replace("\\", "/")
            new_rel = tokens[i + 2].replace("\\", "/")
            i += 3
            before_raw = _git_show_bytes(root, f"{merge_base}:{old_rel}")
            after_raw = _disk_bytes(root, new_rel)
            changes.append(_build_change_item(new_rel, before_raw, after_raw, status_hint="modified", with_content=with_content))
            continue
        rel = tokens[i + 1].replace("\\", "/")
        i += 2
        if st.startswith("A"):
            before_raw = None
            after_raw = _disk_bytes(root, rel)
            hint = "added"
        elif st.startswith("D"):
            before_raw = _git_show_bytes(root, f"{merge_base}:{rel}")
            after_raw = None
            hint = "deleted"
        else:
            before_raw = _git_show_bytes(root, f"{merge_base}:{rel}")
            after_raw = _disk_bytes(root, rel)
            hint = "modified"
        changes.append(_build_change_item(rel, before_raw, after_raw, status_hint=hint, with_content=with_content))

    # 合并未跟踪的新文件
    seen = {c["path"] for c in changes}
    untracked = _git(root, "ls-files", "--others", "--exclude-standard", "-z", text=False)
    if untracked.returncode == 0:
        for raw_path in untracked.stdout.split(b"\x00"):
            if not raw_path or len(changes) >= max_files:
                continue
            rel = raw_path.decode("utf-8", "replace").replace("\\", "/")
            if rel in seen:
                continue
            changes.append(_build_change_item(rel, None, _disk_bytes(root, rel), status_hint="added", with_content=with_content))
    return {"base_ref": target_base, "merge_base": merge_base[:10], "changes": changes}


def list_commits(root: Path, *, limit: int = 50) -> list[dict[str, Any]]:
    if not _is_git_repo(root) or not _has_head(root):
        return []
    n = max(1, min(int(limit), 100))
    fmt = "%H%x00%h%x00%s%x00%an%x00%ct"
    r = _git(root, "log", f"-n{n}", f"--format={fmt}")
    if r.returncode != 0:
        return []
    out: list[dict[str, Any]] = []
    for line in r.stdout.splitlines():
        parts = line.split("\x00")
        if len(parts) < 5:
            continue
        try:
            ts = int(parts[4])
        except ValueError:
            ts = 0
        out.append({
            "sha": parts[0],
            "short_sha": parts[1],
            "subject": parts[2],
            "author": parts[3],
            "ts": ts,
        })
    return out


def commit_diff(root: Path, sha: str, *, max_files: int = 120) -> dict[str, Any]:
    if not _is_git_repo(root):
        raise GitOpError("当前工作区不是 Git 仓库。")
    rev = _git(root, "rev-parse", "--verify", f"{sha}^{{commit}}")
    if rev.returncode != 0:
        raise GitOpError(f"找不到提交：{sha}")
    full_sha = rev.stdout.strip()

    meta_r = _git(root, "show", "-s", "--format=%H%x00%h%x00%s%x00%an%x00%ct%x00%P", full_sha)
    parts = meta_r.stdout.strip().split("\x00")
    parents = parts[5].split() if len(parts) > 5 and parts[5].strip() else []
    parent_ref = parents[0] if parents else _EMPTY_TREE

    diff_r = _git(root, "diff-tree", "-r", "--no-commit-id", "--name-status", "-z", parent_ref, full_sha, text=False)
    tokens = [t.decode("utf-8", "replace") for t in diff_r.stdout.split(b"\x00") if t]
    changes: list[dict[str, Any]] = []
    i = 0
    while i + 1 < len(tokens) and len(changes) < max_files:
        st = tokens[i]
        rel = tokens[i + 1].replace("\\", "/")
        i += 2
        if st.startswith("A"):
            before_raw = None
            after_raw = _git_show_bytes(root, f"{full_sha}:{rel}")
            hint = "added"
        elif st.startswith("D"):
            before_raw = _git_show_bytes(root, f"{parent_ref}:{rel}") if parents else None
            after_raw = None
            hint = "deleted"
        else:
            before_raw = _git_show_bytes(root, f"{parent_ref}:{rel}") if parents else None
            after_raw = _git_show_bytes(root, f"{full_sha}:{rel}")
            hint = "modified"
        changes.append(_build_change_item(rel, before_raw, after_raw, status_hint=hint, with_content=True))

    return {
        "sha": parts[0] if len(parts) > 0 else full_sha,
        "short_sha": parts[1] if len(parts) > 1 else full_sha[:10],
        "subject": parts[2] if len(parts) > 2 else "",
        "author": parts[3] if len(parts) > 3 else "",
        "ts": int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else 0,
        "changes": changes,
    }


def stage_and_commit(root: Path, message: str, *, paths: list[str] | None = None, stage_all: bool = True) -> dict[str, Any]:
    if not _is_git_repo(root):
        raise GitOpError("当前工作区不是 Git 仓库。")
    msg = (message or "").strip()
    if not msg:
        raise GitOpError("提交信息不能为空。")
    if paths:
        add_r = _git(root, "add", "--", *paths)
        if add_r.returncode != 0:
            raise GitOpError((add_r.stderr or add_r.stdout).strip() or "git add 失败")
    elif stage_all:
        add_r = _git(root, "add", "-A")
        if add_r.returncode != 0:
            raise GitOpError((add_r.stderr or add_r.stdout).strip() or "git add -A 失败")

    commit_r = _git(root, "commit", "-m", msg)
    if commit_r.returncode != 0:
        raise GitOpError((commit_r.stderr or commit_r.stdout).strip() or "git commit 失败")
    sha_r = _git(root, "rev-parse", "HEAD")
    sha = sha_r.stdout.strip() if sha_r.returncode == 0 else ""
    st = git_status(root)
    return {
        "ok": True,
        "sha": sha,
        "short_sha": sha[:10],
        "branch": st.get("branch"),
        "message": msg,
        "status": st,
    }


def push_branch(root: Path, *, set_upstream: bool = True) -> dict[str, Any]:
    if not _is_git_repo(root):
        raise GitOpError("当前工作区不是 Git 仓库。")
    st = git_status(root)
    branch = st.get("branch")
    if not branch or st.get("detached"):
        raise GitOpError("当前处于游离 HEAD 状态，请先切换到具名分支再推送。")
    if not st.get("upstream") and set_upstream:
        r = _git(root, "push", "-u", "origin", branch, timeout=60)
    else:
        r = _git(root, "push", timeout=60)
    if r.returncode != 0:
        raise GitOpError((r.stderr or r.stdout).strip() or "git push 失败")
    return {"ok": True, "branch": branch, "output": (r.stdout + "\n" + r.stderr).strip(), "status": git_status(root)}


def create_pull_request(
    root: Path,
    title: str,
    body: str = "",
    *,
    base: str | None = None,
    draft: bool = False,
    auto_push: bool = True,
) -> dict[str, Any]:
    if not _is_git_repo(root):
        raise GitOpError("当前工作区不是 Git 仓库。")
    if not _GH:
        raise GitOpError("未检测到 GitHub CLI (`gh`)。请先安装 `gh` 并执行 `gh auth login`，或先推送分支后在网页端创建 PR。")
    t = (title or "").strip()
    if not t:
        raise GitOpError("PR 标题不能为空。")
    if auto_push:
        st = git_status(root)
        if not st.get("upstream") or st.get("ahead", 0) > 0:
            push_branch(root, set_upstream=True)
    args = [_GH, "pr", "create", "--title", t, "--body", body or ""]
    if base and base.strip():
        b = base.strip()
        if b.startswith("origin/"):
            b = b[len("origin/"):]
        args += ["--base", b]
    if draft:
        args.append("--draft")
    r = subprocess.run(
        args,
        cwd=str(root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        creationflags=_NO_WINDOW,
    )
    if r.returncode != 0:
        raise GitOpError((r.stderr or r.stdout).strip() or "gh pr create 失败")
    out = (r.stdout or "").strip()
    url = next((line.strip() for line in reversed(out.splitlines()) if line.strip().startswith("http")), out)
    return {"ok": True, "url": url, "output": out}


def diff_summary_for_ai(root: Path, *, scope: str = "uncommitted", base_ref: str | None = None, max_chars: int = 12000) -> str:
    """提取紧凑的 diff 摘要供 LLM 生成高质量提交信息或 PR 描述。"""
    if not _is_git_repo(root):
        return ""
    if scope == "branch":
        target = (base_ref or "").strip() or detect_default_branch(root) or "HEAD~1"
        mb = _git(root, "merge-base", target, "HEAD")
        ref = mb.stdout.strip() if mb.returncode == 0 and mb.stdout.strip() else target
        stat = _git(root, "diff", "--stat", ref)
        patch = _git(root, "diff", "--unified=2", ref)
        logs = _git(root, "log", "--oneline", f"{ref}..HEAD")
        text = f"## Commits\n{logs.stdout.strip()}\n\n## Stat\n{stat.stdout.strip()}\n\n## Diff\n{patch.stdout.strip()}"
        return text[:max_chars]
    stat = _git(root, "status", "--short")
    diff_h = _git(root, "diff", "HEAD", "--unified=2") if _has_head(root) else _git(root, "diff", "--unified=2")
    text = f"## Status\n{stat.stdout.strip()}\n\n## Diff\n{diff_h.stdout.strip()}"
    return text[:max_chars]
