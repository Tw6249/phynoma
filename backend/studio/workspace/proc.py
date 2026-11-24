"""执行 shell 命令并流式读取输出。

用线程读管道而不是 asyncio 子进程：uvicorn 在 Windows 上开 --reload 时用的是 SelectorEventLoop，
它不支持 asyncio 子进程；线程方案在任何事件循环下都能工作。
Windows 用 PowerShell（输出强制 UTF-8），其他系统用 bash。
"""
from __future__ import annotations

import asyncio
import codecs
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable

OUTPUT_TAIL = 12000

_SAFE_ENV_KEYS = {
    "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP",
    "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA",
    "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "COMMONPROGRAMFILES",
    "VIRTUAL_ENV", "CONDA_PREFIX", "CONDA_DEFAULT_ENV", "PYTHONPATH", "NODE_PATH",
    "CARGO_HOME", "RUSTUP_HOME", "GOPATH", "GOROOT", "JAVA_HOME",
    "LANG", "LC_ALL", "LC_CTYPE", "TZ", "OS", "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE", "USERNAME", "USER", "SHELL", "TERM",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY",
}
_SENSITIVE_ENV_RE = re.compile(
    r"(API_?KEY|SECRET|TOKEN|PASSW(OR)?D|CREDENTIAL|PRIVATE_?KEY|ACCESS_?KEY|"
    r"AUTH_?HEADER|COOKIE|DATABASE_URL|MAGPIE_|STUDIO_GATEWAY_KEY|"
    r"OPENAI_|ANTHROPIC_|GEMINI_|DEEPSEEK_|AWS_|AZURE_|GCP_|GOOGLE_API|"
    r"GITHUB_TOKEN|GH_TOKEN|NPM_TOKEN|PYPI_TOKEN|DOCKER_PASS)",
    re.IGNORECASE,
)


def sanitized_env() -> dict[str, str]:
    """构建子进程环境：剥离敏感密钥变量，保留运行工具链所需的基础环境变量。"""
    env: dict[str, str] = {}
    for k, v in os.environ.items():
        ku = k.upper()
        if ku not in _SAFE_ENV_KEYS and _SENSITIVE_ENV_RE.search(k):
            continue
        env[k] = v
    env.update(PYTHONIOENCODING="utf-8", PYTHONUTF8="1", NO_COLOR="1", TERM="dumb", FORCE_COLOR="0")
    return env


@dataclass
class ProcResult:
    exit_code: int | None
    output: str
    timed_out: bool = False
    killed: bool = False
    ms: int = 0


def shell_argv(command: str) -> list[str]:
    if os.name == "nt":
        prefix = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; $OutputEncoding=[Text.Encoding]::UTF8; "
                  "$ProgressPreference='SilentlyContinue'; ")
        return ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                "-Command", prefix + command]
    for candidate in ("bash", "zsh"):
        found = shutil.which(candidate)
        if found:
            return [found, "-lc", command]
    posix_sh = shutil.which("sh") or "/bin/sh"
    return [posix_sh, "-c", command]


def _kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            return
        except OSError:
            proc.kill()


class Process:
    """一个正在运行的命令。on_output 在事件循环里被调用，收到的是已解码的文本块。"""

    def __init__(self, command: str, cwd: Path, on_output: Callable[[str], Awaitable[None]] | None = None):
        self.command = command
        self.cwd = cwd
        self.on_output = on_output
        self.proc: subprocess.Popen | None = None
        self.chunks: list[str] = []
        self.killed = False

    async def run(self, timeout: float = 120, cancel: asyncio.Event | None = None) -> ProcResult:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[str | None] = asyncio.Queue()
        env = sanitized_env()
        popen_kwargs: dict = {
            "cwd": str(self.cwd),
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "stdin": subprocess.DEVNULL,
            "env": env,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        else:
            popen_kwargs["start_new_session"] = True
        t0 = time.monotonic()
        self.proc = subprocess.Popen(shell_argv(self.command), **popen_kwargs)

        def reader() -> None:
            dec = codecs.getincrementaldecoder("utf-8")("replace")
            assert self.proc and self.proc.stdout
            while True:
                b = self.proc.stdout.read1(4096) if hasattr(self.proc.stdout, "read1") else self.proc.stdout.read(4096)
                if not b:
                    break
                text = dec.decode(b)
                if text:
                    loop.call_soon_threadsafe(queue.put_nowait, text)
            tail = dec.decode(b"", final=True)
            if tail:
                loop.call_soon_threadsafe(queue.put_nowait, tail)
            loop.call_soon_threadsafe(queue.put_nowait, None)

        threading.Thread(target=reader, daemon=True).start()
        deadline = t0 + timeout
        timed_out = False
        try:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    timed_out = True
                    self.kill()
                    remaining = 5
                getter = asyncio.ensure_future(queue.get())
                waits = {getter}
                canceller = None
                if cancel is not None:
                    canceller = asyncio.ensure_future(cancel.wait())
                    waits.add(canceller)
                done, _ = await asyncio.wait(waits, timeout=remaining, return_when=asyncio.FIRST_COMPLETED)
                if canceller is not None and not canceller.done():
                    canceller.cancel()
                if getter not in done:
                    getter.cancel()
                    if canceller is not None and canceller in done:
                        self.kill()
                        cancel = None          # 已经终止，之后只等管道关闭
                    continue
                text = getter.result()
                if text is None:
                    break
                self.chunks.append(text)
                if self.on_output:
                    await self.on_output(text)
        except BaseException:
            self.kill()
            raise
        code = await asyncio.to_thread(self.proc.wait)
        out = "".join(self.chunks).replace("\r\n", "\n")
        return ProcResult(exit_code=code, output=out, timed_out=timed_out, killed=self.killed,
                          ms=int((time.monotonic() - t0) * 1000))

    def kill(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.killed = True
            _kill_tree(self.proc)


def tail(text: str, limit: int = OUTPUT_TAIL) -> str:
    return text if len(text) <= limit else f"…（前 {len(text) - limit} 个字符已省略）\n" + text[-limit:]
