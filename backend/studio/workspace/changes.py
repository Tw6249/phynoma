"""每次运行的改动快照：智能体第一次改某个文件前保存原件，之后可以算差异、一键还原。

data/snapshots/<run_id>/manifest.json:
  {"root": "<工作区绝对路径>", "files": {"<rel>": {"existed": true, "blob": "0001.bin"}}}
"""
from __future__ import annotations

import difflib
import json
import os
import shutil
import subprocess
from pathlib import Path

from .fs import IGNORED, Workspace, _decode

SNAPSHOT_FILE_LIMIT = 2 * 1024 * 1024       # 单个文件超过 2MB 不进整库快照
SNAPSHOT_TOTAL_LIMIT = 200 * 1024 * 1024    # 整库快照最多 200MB
SNAPSHOT_COUNT_LIMIT = 20000
_GIT = shutil.which("git")
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


class ChangeTracker:
    def __init__(self, snapshots_dir: Path, run_id: str, workspace: Workspace | None = None):
        self.dir = snapshots_dir / run_id
        self.manifest_path = self.dir / "manifest.json"
        self.workspace = workspace
        self.manifest = {"root": str(workspace.root) if workspace else None, "files": {}}
        if self.manifest_path.exists():
            self.manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            if workspace is None and self.manifest.get("root"):
                try:
                    self.workspace = Workspace(self.manifest["root"])
                except ValueError:
                    self.workspace = None

    @property
    def files(self) -> dict:
        return self.manifest["files"]

    def _save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path.write_text(json.dumps(self.manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    def before_change(self, rel: str) -> None:
        """在改动之前调用；同一文件只记录第一次的原件。"""
        assert self.workspace
        if rel in self.files:
            return
        p = self.workspace.resolve(rel)
        entry: dict = {"existed": p.is_file(), "blob": None}
        if p.is_file():
            self.dir.mkdir(parents=True, exist_ok=True)
            blob = f"{len(self.files) + 1:04d}.bin"
            (self.dir / blob).write_bytes(p.read_bytes())
            entry["blob"] = blob
        self.files[rel] = entry
        self._save()

    # ---------- 整库快照：给「改动路径事先未知」的情况用（Codex 执行器、命令的副作用） ----------

    @property
    def snapshot_active(self) -> bool:
        return (self.dir / "pre" / "index.json").exists() or (self.dir / "pre" / "git.json").exists()

    def _is_git_repo(self) -> bool:
        return bool(_GIT and self.workspace and (self.workspace.root / ".git").exists())

    def _git_write_tree(self, index_file: Path) -> str | None:
        if not _GIT or not self.workspace:
            return None
        env = os.environ.copy()
        env["GIT_INDEX_FILE"] = str(index_file)
        try:
            r1 = subprocess.run([_GIT, "add", "-A"], cwd=str(self.workspace.root), env=env,
                                capture_output=True, text=True, timeout=30, creationflags=_NO_WINDOW)
            if r1.returncode != 0:
                return None
            r2 = subprocess.run([_GIT, "write-tree"], cwd=str(self.workspace.root), env=env,
                                capture_output=True, text=True, timeout=15, creationflags=_NO_WINDOW)
            if r2.returncode != 0:
                return None
            return r2.stdout.strip() or None
        except (OSError, subprocess.SubprocessError):
            return None

    def _git_show_blob(self, tree_sha: str, rel: str) -> bytes | None:
        if not _GIT or not self.workspace:
            return None
        try:
            r = subprocess.run([_GIT, "show", f"{tree_sha}:{rel}"], cwd=str(self.workspace.root),
                               capture_output=True, timeout=15, creationflags=_NO_WINDOW)
            return r.stdout if r.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            return None

    def begin_snapshot(self) -> dict:
        """记录执行命令前的基准：Git 仓库走毫秒级 git write-tree，非 Git 目录回退物理快照。"""
        assert self.workspace
        pre = self.dir / "pre"
        if (pre / "git.json").exists():
            return json.loads((pre / "git.json").read_text(encoding="utf-8"))["stats"]
        if (pre / "index.json").exists():
            return json.loads((pre / "index.json").read_text(encoding="utf-8"))["stats"]
        pre.mkdir(parents=True, exist_ok=True)
        if self._is_git_repo():
            tree_sha = self._git_write_tree(pre / "git_before.index")
            if tree_sha:
                stats = {"files": 0, "bytes": 0, "complete": True, "mode": "git"}
                (pre / "git.json").write_text(json.dumps({"tree": tree_sha, "stats": stats}, ensure_ascii=False),
                                              encoding="utf-8")
                return stats
        index: dict[str, str] = {}
        total, complete = 0, True
        for dirpath, dirnames, filenames in os.walk(self.workspace.root):
            dirnames[:] = [d for d in dirnames if d not in IGNORED]
            for name in filenames:
                full = Path(dirpath) / name
                try:
                    size = full.stat().st_size
                except OSError:
                    continue
                if size > SNAPSHOT_FILE_LIMIT or len(index) >= SNAPSHOT_COUNT_LIMIT or total + size > SNAPSHOT_TOTAL_LIMIT:
                    complete = False
                    continue
                rel = full.relative_to(self.workspace.root).as_posix()
                blob = f"{len(index):05d}.bin"
                try:
                    shutil.copyfile(full, pre / blob)
                except OSError:
                    complete = False
                    continue
                index[rel] = blob
                total += size
        stats = {"files": len(index), "bytes": total, "complete": complete}
        (pre / "index.json").write_text(json.dumps({"files": index, "stats": stats}, ensure_ascii=False),
                                        encoding="utf-8")
        return stats

    def end_snapshot(self) -> list[str]:
        """和快照对比，把有变化的文件并入改动清单（已记录过的文件保留最早的原件）。返回新并入的路径。"""
        pre = self.dir / "pre"
        git_meta = pre / "git.json"
        if git_meta.exists() and self.workspace:
            return self._end_git_snapshot(pre, git_meta)
        idx_path = pre / "index.json"
        if not idx_path.exists() or not self.workspace:
            return []
        index: dict[str, str] = json.loads(idx_path.read_text(encoding="utf-8"))["files"]
        adopted = []
        now: set[str] = set()
        for dirpath, dirnames, filenames in os.walk(self.workspace.root):
            dirnames[:] = [d for d in dirnames if d not in IGNORED]
            for name in filenames:
                full = Path(dirpath) / name
                rel = full.relative_to(self.workspace.root).as_posix()
                now.add(rel)
                if rel in self.files:
                    continue
                if rel in index:
                    try:
                        same = full.stat().st_size == (pre / index[rel]).stat().st_size and \
                            full.read_bytes() == (pre / index[rel]).read_bytes()
                    except OSError:
                        continue
                    if same:
                        continue
                    self._adopt(rel, pre / index[rel])
                else:
                    try:
                        if full.stat().st_size > SNAPSHOT_FILE_LIMIT:
                            continue
                    except OSError:
                        continue
                    self._adopt(rel, None)          # 新增的文件
                adopted.append(rel)
        for rel, blob in index.items():             # 被删除的文件
            if rel not in now and rel not in self.files:
                self._adopt(rel, pre / blob)
                adopted.append(rel)
        shutil.rmtree(pre, ignore_errors=True)
        if adopted:
            self._save()
        self.workspace.invalidate()
        return adopted

    def _end_git_snapshot(self, pre: Path, git_meta: Path) -> list[str]:
        assert self.workspace is not None and _GIT is not None
        before_tree = json.loads(git_meta.read_text(encoding="utf-8"))["tree"]
        after_tree = self._git_write_tree(pre / "git_after.index")
        adopted: list[str] = []
        if after_tree and after_tree != before_tree:
            try:
                r = subprocess.run(
                    [_GIT, "diff-tree", "-r", "--name-status", "--no-commit-id", "-z", before_tree, after_tree],
                    cwd=str(self.workspace.root), capture_output=True, timeout=20, creationflags=_NO_WINDOW,
                )
                if r.returncode == 0:
                    tokens = [t.decode("utf-8", "replace") for t in r.stdout.split(b"\x00") if t]
                    i = 0
                    while i + 1 < len(tokens):
                        status, rel = tokens[i], tokens[i + 1].replace("\\", "/")
                        i += 2
                        if rel in self.files:
                            continue
                        if status.startswith("A"):
                            self._adopt(rel, None)
                            adopted.append(rel)
                        elif status.startswith(("M", "D", "T")):
                            raw = self._git_show_blob(before_tree, rel)
                            if raw is not None and len(raw) <= SNAPSHOT_FILE_LIMIT:
                                self._adopt_bytes(rel, raw)
                                adopted.append(rel)
            except (OSError, subprocess.SubprocessError):
                pass
        shutil.rmtree(pre, ignore_errors=True)
        if adopted:
            self._save()
        self.workspace.invalidate()
        return adopted

    def _adopt(self, rel: str, original: Path | None) -> None:
        entry: dict = {"existed": original is not None, "blob": None}
        if original is not None:
            self.dir.mkdir(parents=True, exist_ok=True)
            blob = f"{len(self.files) + 1:04d}.bin"
            shutil.copyfile(original, self.dir / blob)
            entry["blob"] = blob
        self.files[rel] = entry

    def _adopt_bytes(self, rel: str, raw: bytes) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        blob = f"{len(self.files) + 1:04d}.bin"
        (self.dir / blob).write_bytes(raw)
        self.files[rel] = {"existed": True, "blob": blob}

    def _before_bytes(self, entry: dict) -> bytes | None:
        return (self.dir / entry["blob"]).read_bytes() if entry.get("blob") else None

    def changes(self, with_content: bool = True) -> list[dict]:
        out = []
        if not self.workspace:
            return out
        for rel, entry in self.files.items():
            before_raw = self._before_bytes(entry)
            p = self.workspace.resolve(rel)
            after_raw = p.read_bytes() if p.is_file() else None
            if before_raw == after_raw:
                continue
            status = "added" if before_raw is None else ("deleted" if after_raw is None else "modified")
            before = _decode(before_raw).replace("\r\n", "\n") if before_raw is not None and _decode(before_raw) is not None else None
            after = _decode(after_raw).replace("\r\n", "\n") if after_raw is not None and _decode(after_raw) is not None else None
            adds = dels = 0
            for line in difflib.unified_diff((before or "").splitlines(), (after or "").splitlines(), lineterm="", n=0):
                if line.startswith("+") and not line.startswith("+++"):
                    adds += 1
                elif line.startswith("-") and not line.startswith("---"):
                    dels += 1
            item = {"path": rel, "status": status, "additions": adds, "deletions": dels}
            if with_content:
                item.update(before=before, after=after)
            out.append(item)
        return out

    def revert(self) -> list[str]:
        reverted = []
        if not self.workspace:
            return reverted
        for rel, entry in self.files.items():
            if self._revert_one(rel, entry):
                reverted.append(rel)
        self.workspace.invalidate()
        return reverted

    def revert_file(self, rel: str) -> bool:
        if not self.workspace:
            return False
        norm = rel.strip().replace("\\", "/")
        entry = self.files.get(norm)
        if entry is None:
            raise KeyError(norm)
        changed = self._revert_one(norm, entry)
        self.workspace.invalidate()
        return changed

    def _revert_one(self, rel: str, entry: dict) -> bool:
        assert self.workspace is not None
        p = self.workspace.resolve(rel)
        before = self._before_bytes(entry)
        if before is None:
            if p.is_file():
                p.unlink()
                return True
            return False
        if not p.is_file() or p.read_bytes() != before:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(before)
            return True
        return False

    @staticmethod
    def gc(snapshots_dir: Path, keep: int = 50) -> int:
        """清理超出保留上限的最旧快照目录，防止磁盘无限膨胀。"""
        if not snapshots_dir.is_dir():
            return 0
        dirs = [p for p in snapshots_dir.iterdir() if p.is_dir()]
        if len(dirs) <= keep:
            return 0
        dirs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        removed = 0
        for stale in dirs[keep:]:
            shutil.rmtree(stale, ignore_errors=True)
            removed += 1
        return removed
