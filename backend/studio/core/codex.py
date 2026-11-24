"""Codex 执行器：把「动手」交给 OpenAI Codex CLI（codex exec --json），模型仍经由 Magpie 网关。

- 独立的 CODEX_HOME（data/codex-home）：不读你的 ~/.codex 配置，不加载你装的插件和 MCP 服务器，会话记录也不混进你的 Codex 历史。
- 引用 Magpie 为 Codex 生成的模型目录（~/.codex/magpie-models.json，只读）：缺少它时 Codex 用降级元数据，补丁工具会失效。
- 网关 Key 通过环境变量传入（env_key），不写进磁盘；每次运行带 X-Magpie-Session，路由追踪和计费照常工作。
- 安全靠 Codex 自己的系统级沙箱：只读 → read-only；工作区 → workspace-write；完全访问 → danger-full-access。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import signal
import subprocess
import threading
from pathlib import Path
from typing import AsyncIterator

ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_DATA_DIR = Path(os.getenv("STUDIO_DATA", ROOT / "data"))
CODEX_HOME = Path(os.getenv("STUDIO_CODEX_HOME", _DEFAULT_DATA_DIR / "codex-home"))
MAGPIE_CATALOG = Path.home() / ".codex" / "magpie-models.json"
STUDIO_CATALOG = CODEX_HOME / "studio-models.json"
SANDBOX = {"read_only": "read-only", "workspace": "workspace-write", "full": "danger-full-access"}
_PS_WRAPPER = re.compile(r'^"?[^"]*?powershell(?:\.exe)?"?\s+-Command\s+', re.IGNORECASE)
_POSIX_WRAPPER = re.compile(r'^"?(?:/usr)?(?:/local)?/bin/(?:bash|zsh|sh)"?\s+-[a-z]*c\s+', re.IGNORECASE)


class CodexError(RuntimeError):
    pass


def codex_command() -> list[str]:
    """优先用官方启动脚本（node codex.js）；STUDIO_CODEX_CMD 可覆盖（空格分隔）。"""
    if cmd := os.getenv("STUDIO_CODEX_CMD"):
        return cmd.split()
    extra_bins = []
    if os.name != "nt":
        home = Path.home()
        extra_bins = [
            "/opt/homebrew/bin",
            "/usr/local/bin",
            str(home / ".local" / "bin"),
            str(home / ".npm-global" / "bin"),
            str(home / ".volta" / "bin"),
        ]
    search_path = os.pathsep.join([os.environ.get("PATH", ""), *extra_bins]) if extra_bins else None
    shim = shutil.which("codex", path=search_path)
    node = shutil.which("node", path=search_path)
    if shim and node:
        js = Path(shim).parent / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
        if js.exists():
            return [node, str(js)]
    if shim and not shim.lower().endswith((".cmd", ".ps1", ".bat")):
        return [shim]
    raise CodexError("没有找到 Codex CLI。安装：npm install -g @openai/codex")


def available() -> bool:
    try:
        codex_command()
        return True
    except CodexError:
        return False


def _default_codex_instructions() -> str:
    if MAGPIE_CATALOG.exists():
        try:
            data = json.loads(MAGPIE_CATALOG.read_text(encoding="utf-8"))
            models = data.get("models") or []
            if models and models[0].get("base_instructions"):
                return str(models[0]["base_instructions"])
        except Exception:
            pass
    return (
        "You are a precise coding agent running in Codex CLI. "
        "Inspect files before editing, use apply_patch for targeted code edits, "
        "verify your changes with tests when appropriate, and keep responses concise."
    )


def write_studio_catalog(models: list[dict]) -> Path | None:
    """为内置网关生成 Codex CLI 模型目录，确保脱离 Magpie 时补丁工具与推理档位完整可用。"""
    if not models:
        return None
    CODEX_HOME.mkdir(parents=True, exist_ok=True)
    base_inst = _default_codex_instructions()
    entries = []
    for idx, m in enumerate(models, start=1):
        mid = str(m.get("id") or "").strip()
        if not mid:
            continue
        efforts = m.get("reasoning_levels") or ["low", "medium", "high"]
        mods = (m.get("modalities") or {}).get("input") or ["text"]
        ctx = int(m.get("context_window") or 128_000)
        entries.append({
            "slug": mid,
            "display_name": str(m.get("display_name") or mid),
            "description": f"{m.get('display_name') or mid} · studio gateway",
            "base_instructions": base_inst,
            "default_reasoning_level": "high" if "high" in efforts else efforts[-1],
            "supported_reasoning_levels": [{"effort": e, "description": ""} for e in efforts],
            "shell_type": "unified_exec",
            "visibility": "list",
            "supported_in_api": True,
            "priority": idx,
            "support_verbosity": False,
            "default_verbosity": None,
            "apply_patch_tool_type": "freeform",
            "truncation_policy": {"mode": "tokens", "limit": 10000},
            "experimental_supported_tools": [],
            "input_modalities": mods,
            "context_window": ctx,
            "effective_context_window_percent": 95,
            "auto_compact_token_limit": min(ctx - 8000, 272_000) if ctx > 16000 else ctx,
            "service_tiers": [],
            "supports_search_tool": True,
            "supports_parallel_tool_calls": True,
            "supports_reasoning_summaries": True,
            "multi_agent_version": "v2",
        })
    STUDIO_CATALOG.write_text(json.dumps({"models": entries}, ensure_ascii=False, indent=2), encoding="utf-8")
    return STUDIO_CATALOG


def ensure_home(gateway_root: str) -> Path:
    """生成（覆盖）本应用专用的 Codex 配置。"""
    CODEX_HOME.mkdir(parents=True, exist_ok=True)
    lines = [
        "# 由 Multi-Agent Studio 自动生成，每次运行前覆盖；与 ~/.codex 隔离",
        'model_provider = "studio"',
        'approval_policy = "never"',
    ]
    catalog = STUDIO_CATALOG if STUDIO_CATALOG.exists() else (MAGPIE_CATALOG if MAGPIE_CATALOG.exists() else None)
    if catalog is not None:
        lines.append(f"model_catalog_json = {json.dumps(str(catalog))}")
    lines += [
        "",
        "[model_providers.studio]",
        'name = "studio"',
        f"base_url = {json.dumps(gateway_root.rstrip('/') + '/v1')}",
        'wire_api = "responses"',
        'env_key = "STUDIO_CODEX_KEY"',
        "",
        "[windows]",
        'sandbox = "unelevated"',
        "",
    ]
    (CODEX_HOME / "config.toml").write_text("\n".join(lines), encoding="utf-8")
    return CODEX_HOME


def display_command(cmd: str) -> str:
    """去掉 Codex 包在外面的 shell 外壳（PowerShell 或 POSIX bash/zsh/sh），只显示真正的命令。"""
    s = _PS_WRAPPER.sub("", cmd.strip())
    s = _POSIX_WRAPPER.sub("", s)
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"":
        s = s[1:-1]
    return s.replace("''", "'")


class CodexProcess:
    """一次 codex exec（或 exec resume）调用：提示从 stdin 传入，逐行产出 JSON 事件。"""

    def __init__(self, workspace: Path, prompt: str, *, model: str, effort: str | None, permission: str,
                 session: str, key: str, gateway_root: str, resume_thread: str | None = None):
        self.workspace = workspace
        self.prompt = prompt
        self.proc: subprocess.Popen | None = None
        home = ensure_home(gateway_root)
        args = [*codex_command(), "exec", "--json", "--skip-git-repo-check", "-C", str(workspace),
                "-s", SANDBOX.get(permission, "workspace-write"), "-m", model,
                "-c", f'model_providers.studio.http_headers={{"X-Magpie-Session"={json.dumps(session)}}}']
        if effort:
            args += ["-c", f"model_reasoning_effort={json.dumps(effort)}"]
        args += ["resume", resume_thread, "-"] if resume_thread else ["-"]
        self.args = args
        self.env = {**os.environ, "CODEX_HOME": str(home), "STUDIO_CODEX_KEY": key,
                    "PYTHONIOENCODING": "utf-8", "NO_COLOR": "1"}

    async def events(self, cancel: asyncio.Event | None = None) -> AsyncIterator[dict]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[str | None] = asyncio.Queue()
        popen_kwargs: dict = {
            "cwd": str(self.workspace),
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "env": self.env,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        else:
            popen_kwargs["start_new_session"] = True
        self.proc = subprocess.Popen(self.args, **popen_kwargs)
        assert self.proc.stdin and self.proc.stdout and self.proc.stderr
        self.proc.stdin.write(self.prompt.encode("utf-8"))
        self.proc.stdin.close()
        stderr_tail: list[str] = []

        def read_stdout() -> None:
            for raw in self.proc.stdout:  # type: ignore[union-attr]
                loop.call_soon_threadsafe(queue.put_nowait, raw.decode("utf-8", "replace"))
            loop.call_soon_threadsafe(queue.put_nowait, None)

        def read_stderr() -> None:
            for raw in self.proc.stderr:  # type: ignore[union-attr]
                stderr_tail.append(raw.decode("utf-8", "replace"))
                del stderr_tail[:-40]

        threading.Thread(target=read_stdout, daemon=True).start()
        threading.Thread(target=read_stderr, daemon=True).start()
        try:
            while True:
                getter = asyncio.ensure_future(queue.get())
                waits = {getter}
                if cancel is not None:
                    waits.add(asyncio.ensure_future(cancel.wait()))
                done, pending = await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
                for p in pending:
                    p.cancel()
                if getter not in done:
                    self.kill()
                    return
                line = getter.result()
                if line is None:
                    break
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    yield json.loads(line)
                except ValueError:
                    continue
        finally:
            if self.proc.poll() is None:
                self.kill()
        code = await asyncio.to_thread(self.proc.wait)
        if code != 0:
            raise CodexError(f"codex 退出码 {code}：{''.join(stderr_tail)[-800:].strip() or '无输出'}")

    def kill(self) -> None:
        if self.proc and self.proc.poll() is None:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(self.proc.pid), "/T", "/F"],
                    capture_output=True,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            else:
                try:
                    os.killpg(self.proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    return
                except OSError:
                    self.proc.kill()


def rel_path(path: str, root: Path) -> str:
    try:
        return Path(path).resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path
