"""工作区文件访问：所有路径都相对工作区根目录，越界即拒绝。

换行：读出时统一成 \\n（给模型和编辑器），写回时保持文件原有的换行风格（CRLF 文件仍是 CRLF）。
编码：优先 UTF-8，其次 GB18030（中文 Windows 常见）；写回一律 UTF-8。
"""
from __future__ import annotations

import fnmatch
import hashlib
import os
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import time

IGNORED = {".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache",
           ".ruff_cache", ".DS_Store", ".idea", ".next", ".turbo", ".cache"}
TEXT_LIMIT = 2 * 1024 * 1024
GREP_FILE_LIMIT = 1024 * 1024
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".svg"}
_RG = shutil.which("rg")
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
LANG = {
    ".py": "python", ".pyw": "python", ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".jsx": "jsx", ".ts": "typescript", ".tsx": "tsx", ".json": "json", ".jsonc": "json", ".css": "css",
    ".scss": "scss", ".less": "less", ".html": "html", ".htm": "html", ".vue": "vue", ".svelte": "svelte",
    ".md": "markdown", ".markdown": "markdown", ".mdx": "markdown", ".yaml": "yaml", ".yml": "yaml",
    ".toml": "toml", ".ini": "ini", ".cfg": "ini", ".sql": "sql", ".rs": "rust", ".go": "go",
    ".java": "java", ".kt": "kotlin", ".swift": "swift", ".c": "c", ".h": "c", ".cpp": "cpp", ".cc": "cpp",
    ".hpp": "cpp", ".cs": "csharp", ".rb": "ruby", ".php": "php", ".lua": "lua", ".r": "r",
    ".sh": "shell", ".bash": "shell", ".zsh": "shell", ".ps1": "powershell", ".psm1": "powershell",
    ".bat": "bat", ".cmd": "bat", ".xml": "xml", ".svg": "xml", ".csv": "csv", ".txt": "text",
    ".dockerfile": "dockerfile", ".gitignore": "text", ".env": "text",
}


class PathError(ValueError):
    pass


class ConflictError(RuntimeError):
    def __init__(self, mtime: float):
        super().__init__("文件已被修改")
        self.mtime = mtime


def workspace_id(path: str | Path) -> str:
    return hashlib.sha1(os.path.normcase(str(Path(path).resolve())).encode("utf-8")).hexdigest()[:10]


def language_of(path: str) -> str:
    p = Path(path)
    if p.name.lower() == "dockerfile":
        return "dockerfile"
    if p.name.lower() == "makefile":
        return "makefile"
    return LANG.get(p.suffix.lower(), "text")


def _decode(raw: bytes) -> str | None:
    if b"\x00" in raw[:8192]:
        return None
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return None


@dataclass
class TextFile:
    text: str          # 统一为 \n
    eol: str           # 原文件的换行风格
    mtime: float


class Workspace:
    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        if not self.root.is_dir():
            raise PathError(f"不是文件夹：{root}")
        self.id = workspace_id(self.root)
        self._files: list[str] = []
        self._files_at = 0.0

    # ---------- 路径 ----------

    def resolve(self, rel: str | None) -> Path:
        rel = (rel or "").strip().replace("\\", "/")
        if os.name != "nt" and len(rel) >= 2 and rel[0].isalpha() and rel[1] == ":":
            raise PathError(f"路径不在工作区内：{rel}")
        p = (self.root / rel).resolve() if rel else self.root
        if p != self.root and self.root not in p.parents:
            raise PathError(f"路径不在工作区内：{rel}")
        return p

    def rel(self, p: Path) -> str:
        return p.resolve().relative_to(self.root).as_posix() if p.resolve() != self.root else ""

    # ---------- 浏览 ----------

    def tree(self, rel: str = "") -> list[dict]:
        d = self.resolve(rel)
        if not d.is_dir():
            raise PathError(f"不是文件夹：{rel}")
        out = []
        for entry in os.scandir(d):
            if entry.name in IGNORED:
                continue
            try:
                st = entry.stat()
            except OSError:
                continue
            is_dir = entry.is_dir()
            out.append({"name": entry.name, "path": self.rel(Path(entry.path)), "type": "dir" if is_dir else "file",
                        "size": 0 if is_dir else st.st_size, "mtime": st.st_mtime})
        out.sort(key=lambda e: (e["type"] != "dir", e["name"].lower()))
        return out

    def all_files(self, limit: int = 20000) -> list[str]:
        """工作区里的所有文件（相对路径），尊重 .gitignore 并跳过忽略目录；缓存 5 秒。"""
        if time.time() - self._files_at < 5 and self._files:
            return self._files
        paths = self._rg_files(limit)
        if paths is None:
            paths = self._walk_files(limit)
        files: list[tuple[float, str]] = []
        for rel in paths:
            full = self.root / rel
            try:
                mtime = os.path.getmtime(full)
            except OSError:
                continue
            files.append((mtime, rel))
        files.sort(key=lambda x: -x[0])          # 最近修改在前
        self._files = [f for _, f in files]
        self._files_at = time.time()
        return self._files

    def _rg_ignore_args(self) -> list[str]:
        args: list[str] = []
        for name in sorted(IGNORED):
            args.extend(["--glob", f"!{name}", "--glob", f"!{name}/**"])
        return args

    def _rg_files(self, limit: int) -> list[str] | None:
        if not _RG:
            return None
        cmd = [_RG, "--files", "--hidden", "--no-require-git", "--path-separator", "/",
               *self._rg_ignore_args()]
        try:
            res = subprocess.run(cmd, cwd=str(self.root), capture_output=True, text=True,
                                 encoding="utf-8", errors="replace", timeout=15, creationflags=_NO_WINDOW)
        except (OSError, subprocess.SubprocessError):
            return None
        if res.returncode not in (0, 1):
            return None
        out: list[str] = []
        for line in res.stdout.splitlines():
            rel = line.strip().replace("\\", "/").lstrip("./")
            if not rel:
                continue
            out.append(rel)
            if len(out) >= limit:
                break
        return out

    def _gitignore_patterns(self) -> list[str]:
        gi = self.root / ".gitignore"
        if not gi.is_file():
            return []
        pats: list[str] = []
        try:
            for raw in gi.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or line.startswith("!"):
                    continue
                pats.append(line.rstrip("/"))
        except OSError:
            return []
        return pats

    def _walk_files(self, limit: int) -> list[str]:
        gi_pats = self._gitignore_patterns()

        def ignored(rel: str, name: str) -> bool:
            if name in IGNORED:
                return True
            for pat in gi_pats:
                if fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(rel, f"*/{pat}"):
                    return True
            return False

        out: list[str] = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            rel_dir = Path(dirpath).relative_to(self.root).as_posix()
            prefix = "" if rel_dir == "." else rel_dir + "/"
            dirnames[:] = sorted(d for d in dirnames if not ignored(prefix + d, d))
            for f in filenames:
                rel = prefix + f
                if ignored(rel, f):
                    continue
                out.append(rel)
                if len(out) >= limit:
                    break
            if len(out) >= limit:
                break
        return out

    def invalidate(self) -> None:
        self._files_at = 0.0

    def glob(self, pattern: str, sub: str = "", limit: int = 200) -> list[str]:
        """按通配符匹配工作区文件（遵循 .gitignore）。"""
        pat = (pattern or "*").strip().replace("\\", "/")
        base = self.resolve(sub)
        prefix = self.rel(base)
        hits: list[str] = []
        alt_pat = pat[3:] if pat.startswith("**/") else None
        for f in self.all_files():
            if prefix and not (f == prefix or f.startswith(prefix + "/")):
                continue
            rel = f[len(prefix) + 1:] if prefix and f.startswith(prefix + "/") else f
            p = PurePosixPath(rel)
            matched = (
                p.match(pat)
                or fnmatch.fnmatch(rel, pat)
                or (alt_pat is not None and (p.match(alt_pat) or fnmatch.fnmatch(rel, alt_pat)))
                or ("/" not in pat and fnmatch.fnmatch(p.name, pat))
            )
            if matched:
                hits.append(f)
                if len(hits) >= limit:
                    break
        return hits

    def search(self, q: str, limit: int = 50) -> list[str]:
        """@ 联想：路径子序列模糊匹配，文件名命中、连续命中、路径短的优先。"""
        files = self.all_files()
        q = q.strip().lower().replace("\\", "/")
        if not q:
            return files[:limit]
        scored = []
        for f in files:
            s = _fuzzy_score(q, f.lower())
            if s is not None:
                scored.append((s, f))
        scored.sort(key=lambda x: (-x[0], len(x[1])))
        return [f for _, f in scored[:limit]]

    # ---------- 读写 ----------

    def read_text(self, rel: str) -> TextFile:
        p = self.resolve(rel)
        if not p.is_file():
            raise FileNotFoundError(rel)
        raw = p.read_bytes()
        text = _decode(raw)
        if text is None:
            raise UnicodeError(f"{rel} 是二进制文件或编码无法识别")
        eol = "\r\n" if "\r\n" in text else "\n"
        return TextFile(text=text.replace("\r\n", "\n"), eol=eol, mtime=p.stat().st_mtime)

    def read_for_view(self, rel: str) -> dict:
        p = self.resolve(rel)
        if not p.is_file():
            raise FileNotFoundError(rel)
        st = p.stat()
        base = {"path": self.rel(p), "size": st.st_size, "mtime": st.st_mtime, "language": language_of(p.name)}
        if p.suffix.lower() in IMAGE_EXT:
            return {**base, "kind": "image", "language": "image"}
        if st.st_size > TEXT_LIMIT:
            return {**base, "kind": "binary"}
        text = _decode(p.read_bytes())
        if text is None:
            return {**base, "kind": "binary"}
        return {**base, "kind": "text", "content": text.replace("\r\n", "\n")}

    def write_text(self, rel: str, text: str, base_mtime: float | None = None) -> float:
        p = self.resolve(rel)
        if p.is_dir():
            raise PathError(f"{rel} 是文件夹")
        eol = "\n"
        if p.exists():
            cur = p.stat().st_mtime
            if base_mtime is not None and abs(cur - base_mtime) > 1e-3:
                raise ConflictError(cur)
            old = _decode(p.read_bytes())
            if old is not None and "\r\n" in old:
                eol = "\r\n"
        p.parent.mkdir(parents=True, exist_ok=True)
        data = text.replace("\r\n", "\n")
        if eol == "\r\n":
            data = data.replace("\n", "\r\n")
        with open(p, "w", encoding="utf-8", newline="") as fh:
            fh.write(data)
        self.invalidate()
        return p.stat().st_mtime

    def delete_file(self, rel: str) -> None:
        p = self.resolve(rel)
        if p == self.root:
            raise PathError("不能删除工作区根目录")
        if p.is_dir():
            raise PathError(f"{rel} 是文件夹，不能用 delete_file 删除")
        if not p.exists():
            raise FileNotFoundError(rel)
        p.unlink()
        self.invalidate()

    def move_file(self, src: str, dst: str) -> str:
        sp = self.resolve(src)
        dp = self.resolve(dst)
        if sp == self.root or dp == self.root:
            raise PathError("不能移动工作区根目录")
        if not sp.is_file():
            raise FileNotFoundError(src)
        if dp.is_dir():
            raise PathError(f"目标 {dst} 是文件夹")
        dp.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(sp), str(dp))
        self.invalidate()
        return self.rel(dp)

    # ---------- 内容搜索（给智能体的 search_files） ----------

    def grep(self, pattern: str, glob: str | None = None, sub: str = "", limit: int = 100) -> list[str]:
        base = self.resolve(sub)
        rg_hits = self._rg_grep(pattern, glob, base, limit)
        if rg_hits is not None:
            return rg_hits
        return self._py_grep(pattern, glob, base, limit)

    def _rg_grep(self, pattern: str, glob: str | None, base: Path, limit: int) -> list[str] | None:
        if not _RG:
            return None
        rel_base = self.rel(base)
        base_args = [
            _RG, "--no-heading", "--line-number", "--color", "never", "--ignore-case",
            "--no-require-git", "--hidden", "--path-separator", "/",
            "--max-filesize", "1M",
            *self._rg_ignore_args(),
        ]
        if glob:
            base_args.extend(["--glob", glob])
        target = rel_base or "."

        def run_rg(fixed: bool) -> subprocess.CompletedProcess[str] | None:
            cmd = [*base_args, *(["-F"] if fixed else []), "--", pattern, target]
            try:
                return subprocess.run(cmd, cwd=str(self.root), capture_output=True, text=True,
                                      encoding="utf-8", errors="replace", timeout=20, creationflags=_NO_WINDOW)
            except (OSError, subprocess.SubprocessError):
                return None

        res = run_rg(fixed=False)
        if res is None:
            return None
        if res.returncode == 2:
            res = run_rg(fixed=True)
            if res is None or res.returncode not in (0, 1):
                return None
        elif res.returncode not in (0, 1):
            return None
        hits: list[str] = []
        for raw in res.stdout.splitlines():
            parts = raw.split(":", 2)
            if len(parts) < 3:
                continue
            fpath = parts[0].replace("\\", "/").lstrip("./")
            lineno, text = parts[1], parts[2]
            hits.append(f"{fpath}:{lineno}: {text.strip()[:200]}")
            if len(hits) >= limit:
                break
        return hits

    def _py_grep(self, pattern: str, glob: str | None, base: Path, limit: int) -> list[str]:
        try:
            rx = re.compile(pattern, re.IGNORECASE)
        except re.error:
            rx = re.compile(re.escape(pattern), re.IGNORECASE)
        prefix = self.rel(base)
        hits: list[str] = []
        for f in self.all_files():
            if prefix and not (f == prefix or f.startswith(prefix + "/")):
                continue
            if glob and not (fnmatch.fnmatch(f, glob) or fnmatch.fnmatch(Path(f).name, glob)):
                continue
            p = self.root / f
            try:
                if p.stat().st_size > GREP_FILE_LIMIT:
                    continue
                text = _decode(p.read_bytes())
            except OSError:
                continue
            if text is None:
                continue
            for i, line in enumerate(text.splitlines(), 1):
                if rx.search(line):
                    hits.append(f"{f}:{i}: {line.strip()[:200]}")
                    if len(hits) >= limit:
                        return hits
        return hits


def _fuzzy_score(q: str, path: str) -> float | None:
    name = path.rsplit("/", 1)[-1]
    if q in name:
        return 100 + (20 if name.startswith(q) else 0) - len(name) * 0.01
    if q in path:
        return 60 - len(path) * 0.01
    # 子序列匹配
    i, score, streak = 0, 0.0, 0
    for ch in path:
        if i < len(q) and ch == q[i]:
            i += 1
            streak += 1
            score += 1 + streak
        else:
            streak = 0
    if i < len(q):
        return None
    return score / max(len(path), 1) * 10


def browse(path: str | None) -> dict:
    """文件夹选择器：只列子文件夹。path 为空时列盘符（Windows）与主目录。"""
    if not path:
        entries = []
        if os.name == "nt":
            import string
            entries = [{"name": f"{d}:\\", "path": f"{d}:\\"} for d in string.ascii_uppercase
                       if os.path.exists(f"{d}:\\")]
        else:
            entries = [{"name": "/", "path": "/"}]
            if os.path.isdir("/Volumes"):
                entries.append({"name": "外接卷（/Volumes）", "path": "/Volumes"})
        home = str(Path.home())
        entries.insert(0, {"name": f"主目录（{home}）", "path": home})
        return {"path": None, "parent": None, "entries": entries}
    p = Path(path).expanduser().resolve()
    if not p.is_dir():
        raise PathError(f"不是文件夹：{path}")
    dirs = []
    try:
        for e in os.scandir(p):
            if e.is_dir() and not e.name.startswith(("$", ".")) and e.name not in IGNORED:
                dirs.append({"name": e.name, "path": str(Path(e.path))})
    except PermissionError:
        pass
    dirs.sort(key=lambda d: d["name"].lower())
    parent = str(p.parent) if p.parent != p else None
    return {"path": str(p), "parent": parent, "entries": dirs}
