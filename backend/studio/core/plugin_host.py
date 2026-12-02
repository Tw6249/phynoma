"""Studio 通用 Magpie / OpenCode 插件宿主生命周期管理器。

负责：
- 托管本地 Node.js ESM 子进程（backend/studio/plugin_host/host.mjs），监听 127.0.0.1 随机端口
- 仅在存在已安装插件或用户操作插件时按需启动；关闭时优雅清理进程树，不留孤儿进程
- 为 StudioGateway 提供免代理环回推理通道（/proxy/<provider_id>/*）与聚合订阅额度
- 将插件发现的模型目录与元数据自动同步进 GatewayConfig，平滑升级旧的 magpie-bridge 供应商
"""
from __future__ import annotations

import asyncio
import json
import os
import secrets
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from .gateway_config import GatewayConfig, ModelMeta, ProtocolName, ProviderConfig
from .magpie_import import magpie_config_dir


def _is_num(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _normalize_reset_time(raw: Any) -> str | None:
    if _is_num(raw) and float(raw) > 0:
        ts = float(raw)
        if ts > 1e12:
            ts /= 1000.0
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    return None


def _extract_window_percent(window: dict[str, Any]) -> float | None:
    for key in ("used_percent", "used", "percent"):
        val = window.get(key)
        if _is_num(val):
            return round(max(0.0, min(100.0, float(val))), 1)
    remaining = window.get("remaining")
    if _is_num(remaining):
        rem = float(remaining)
        pct = (1.0 - rem) * 100.0 if 0.0 <= rem <= 1.0 else 100.0 - rem
        return round(max(0.0, min(100.0, pct)), 1)
    amount = window.get("amount")
    limit = window.get("limit")
    if _is_num(amount) and _is_num(limit) and float(limit) > 0:
        return round(max(0.0, min(100.0, (float(amount) / float(limit)) * 100.0)), 1)
    return None


def _compact_span_label(raw_name: str, span: Any) -> str:
    low = raw_name.strip().lower()
    span_val = int(span) if _is_num(span) else 0
    if span_val == 18000 or low in ("5 hours", "5h"):
        return "5h"
    if span_val == 86400 or low in ("1 day", "24 hours", "24h", "1d"):
        return "24h"
    if span_val == 604800 or low in ("7 days", "7d", "1 week"):
        return "7d"
    if span_val == 2592000 or low in ("30 days", "30d", "1 month"):
        return "30d"
    return raw_name.strip() or "配额"


def summarize_plugin_usage(provider_id: str, payload: dict[str, Any], *, fallback_name: str = "") -> dict[str, Any] | None:
    """将任意 Magpie / OpenCode 插件的 auth.usage() 返回标准化为 /api/quotas 摘要。"""
    if not payload or payload.get("error") or payload.get("supported") is False:
        return None

    raw_windows = [item for item in (payload.get("windows") or []) if isinstance(item, dict)]
    pool_summaries = [item for item in raw_windows if item.get("pool") and not item.get("model")]
    if pool_summaries:
        selected = sorted(
            pool_summaries,
            key=lambda item: (
                str(item.get("pool") or ""),
                int(item["span"]) if _is_num(item.get("span")) else 10**9,
                str(item.get("name") or ""),
            ),
        )
    else:
        selected = raw_windows

    windows: list[dict[str, Any]] = []
    for item in selected:
        pct = _extract_window_percent(item)
        display = str(item.get("display") or "").strip()
        if pct is None and not display:
            continue
        resets = _normalize_reset_time(
            item.get("resetsAt")
            or item.get("resets_at")
            or item.get("resets")
            or item.get("runsOutAt")
            or item.get("runs_out_at")
        )
        pool = str(item.get("pool") or "").strip()
        raw_name = str(item.get("label") or item.get("name") or "配额").strip()
        if pool and pool.lower() not in raw_name.lower():
            label = f"{pool} · {_compact_span_label(raw_name, item.get('span'))}"
        else:
            label = raw_name
        entry: dict[str, Any] = {
            "name": label,
            "window_name": raw_name,
            "resetsAt": resets,
            "resets_at": resets,
        }
        if pool:
            entry["pool"] = pool
        if _is_num(item.get("span")):
            entry["span"] = int(item["span"])
        if pct is not None:
            entry["used"] = pct
            entry["used_percent"] = pct
        if display:
            entry["display"] = display
        if item.get("unit"):
            entry["unit"] = str(item["unit"])
        windows.append(entry)

    if not windows:
        top_pct = _extract_window_percent(payload)
        if top_pct is not None:
            resets = _normalize_reset_time(payload.get("resetsAt") or payload.get("resets_at") or payload.get("resets"))
            windows.append({
                "name": str(payload.get("plan") or "订阅配额"),
                "used": top_pct,
                "used_percent": top_pct,
                "resetsAt": resets,
                "resets_at": resets,
            })

    balance = str(payload.get("balance") or "").strip()
    if not windows and not balance:
        return None

    result: dict[str, Any] = {
        "provider": provider_id,
        "name": str(payload.get("provider_name") or fallback_name or provider_id),
        "kind": "plugin",
        "plan": str(payload.get("plan") or ""),
        "windows": windows,
    }
    if balance:
        result["balance"] = balance
    return result

HOST_SCRIPT = Path(__file__).resolve().parent.parent / "plugin_host" / "host.mjs"

# 常见社区 Magpie / OpenCode 插件快捷推荐列表
RECOMMENDED_PLUGINS: list[dict[str, str]] = [
    {
        "id": "agy-cli",
        "name": "Antigravity (local agy CLI)",
        "spec": "@magpie-community/opencode-agy-cli-auth@latest",
        "description": "通过本机 agy CLI (ACP) 直连 Antigravity 订阅模型（Gemini / Claude 等）",
    },
    {
        "id": "antigravity",
        "name": "Antigravity (OAuth)",
        "spec": "@magpie-community/opencode-antigravity-auth@latest",
        "description": "通过 Google OAuth 直接调用 Antigravity 模型与 Google 搜索",
    },
    {
        "id": "kiro",
        "name": "Kiro",
        "spec": "@magpie-community/opencode-kiro-auth@latest",
        "description": "通过 Kiro 订阅 / Builder ID / API Key 调用 Claude 系列模型",
    },
    {
        "id": "devin",
        "name": "Devin",
        "spec": "@magpie-community/opencode-devin-auth@latest",
        "description": "通过 Devin 浏览器登录 / CLI / API Key 调用多家族模型",
    },
]

_SKIP_AGENT_SUFFIX = ("studio.agent.js", "studio.agent.mjs", "studio.agent.cjs")


class PluginHostError(RuntimeError):
    def __init__(self, message: str, status: int = 500):
        super().__init__(message)
        self.status = status


def find_node_runtime() -> tuple[str | None, dict[str, str]]:
    """返回 (可执行路径, 额外环境变量)。优先使用系统 node，缺失时自动复用 Electron 内置 Node 运行时。"""
    env_bin = os.getenv("STUDIO_NODE_BIN", "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin, {}
    found = shutil.which("node")
    if found:
        return found, {}
    if sys.platform == "win32":
        for cand in (
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "nodejs" / "node.exe",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "nodejs" / "node.exe",
        ):
            if cand.is_file():
                return str(cand), {}
    else:
        home = Path.home()
        for cand in (
            Path("/opt/homebrew/bin/node"),
            Path("/usr/local/bin/node"),
            Path("/usr/bin/node"),
            home / ".volta" / "bin" / "node",
            home / ".asdf" / "shims" / "node",
            home / ".fnm" / "current" / "bin" / "node",
        ):
            if cand.is_file():
                return str(cand), {}
    electron_node = os.getenv("STUDIO_ELECTRON_NODE", "").strip()
    if electron_node and Path(electron_node).is_file():
        return electron_node, {"ELECTRON_RUN_AS_NODE": "1"}
    return None, {}


def find_node_binary() -> str | None:
    exe, _extra = find_node_runtime()
    return exe


def _parse_pkg_name(spec: str) -> str:
    s = spec.strip()
    if not s:
        return ""
    if s.startswith("@"):
        slash = s.find("/")
        if slash < 0:
            return s
        at = s.find("@", slash + 1)
        return s[:at] if at > 0 else s
    at = s.find("@")
    return s[:at] if at > 0 else s


def _auth_record_has_secret(rec: Any) -> bool:
    """与 host.mjs summarizeAccount() 对齐：仅当凭证包含有效密钥/令牌/元数据时视作已登录。"""
    if not isinstance(rec, dict):
        return False
    return bool(
        rec.get("key")
        or rec.get("access")
        or rec.get("refresh")
        or rec.get("token")
        or rec.get("metadata")
    )


def _signed_in_ids_from_auth_file(path: Path) -> list[str]:
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return []
    if not isinstance(raw, dict):
        return []
    return [str(pid) for pid, rec in raw.items() if str(pid).strip() and _auth_record_has_secret(rec)]


class PluginHostManager:
    def __init__(self, data_dir: Path, magpie_dir: Path | None = None):
        self.data_dir = Path(data_dir)
        self.plugin_dir = self.data_dir / "plugins"
        self.magpie_dir = Path(magpie_dir) if magpie_dir else magpie_config_dir()
        self._token = secrets.token_hex(24)
        self._proc: asyncio.subprocess.Process | None = None
        self._port: int | None = None
        self._stderr_task: asyncio.Task | None = None
        self._stderr_tail: list[str] = []
        self._lock = asyncio.Lock()
        self._client: httpx.AsyncClient | None = None
        self._proxy_client: httpx.AsyncClient | None = None
        self._last_providers: dict[str, dict[str, Any]] = {}

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.returncode is None and self._port is not None

    @property
    def port(self) -> int | None:
        return self._port

    @property
    def node_binary(self) -> str | None:
        return find_node_binary()

    def has_installed_plugins(self) -> bool:
        reg = self.plugin_dir / "plugins.json"
        if not reg.is_file():
            return False
        try:
            data = json.loads(reg.read_text(encoding="utf-8-sig"))
            items = data.get("plugins") if isinstance(data, dict) else []
            return any(isinstance(x, dict) and x.get("enabled", True) and x.get("spec") for x in (items or []))
        except Exception:
            return False

    def local_magpie_plugins_info(self) -> dict[str, Any]:
        """无需启动 Node 即可快速探测本机 ~/.config/magpie 下是否装有社区插件与登录态。"""
        specs: list[dict[str, str]] = []
        seen: set[str] = set()
        pjson = self.magpie_dir / "plugins.json"
        if pjson.is_file():
            try:
                raw = json.loads(pjson.read_text(encoding="utf-8-sig"))
                for item in (raw.get("plugins") if isinstance(raw, dict) else []) or []:
                    spec = item.strip() if isinstance(item, str) else str((item or {}).get("spec") or "").strip()
                    if not spec or spec.lower().endswith(_SKIP_AGENT_SUFFIX):
                        continue
                    pkg = _parse_pkg_name(spec)
                    if pkg and pkg not in seen:
                        seen.add(pkg)
                        specs.append({"spec": spec, "pkgName": pkg})
            except Exception:
                pass
        pkg_file = self.magpie_dir / "plugins" / "package.json"
        if pkg_file.is_file():
            try:
                raw_pkg = json.loads(pkg_file.read_text(encoding="utf-8-sig"))
                for dep in (raw_pkg.get("dependencies") or {}).keys():
                    if dep not in seen:
                        seen.add(dep)
                        specs.append({"spec": f"{dep}@latest", "pkgName": dep})
            except Exception:
                pass
        signed_in_ids = _signed_in_ids_from_auth_file(self.magpie_dir / "plugin-auth.json")
        return {
            "found": bool(specs),
            "magpie_dir": str(self.magpie_dir),
            "plugins": specs,
            "has_auth": bool(signed_in_ids),
            "signed_in_providers": signed_in_ids,
        }

    def signed_in_provider_ids(self) -> set[str]:
        """快速读取本机 plugin-auth.json（无需启动 Node），返回真正持有有效凭证的插件 ID 集合。"""
        return set(_signed_in_ids_from_auth_file(self.plugin_dir / "plugin-auth.json"))

    def reconcile_config_auth(self, cfg: GatewayConfig) -> tuple[GatewayConfig, list[str]]:
        """启动时快速对齐：将 GatewayConfig 中尚未登录的 plugin 供应商自动置为停用，
        避免未授权的社区插件模型（如 Devin 95 个模型）污染活跃模型列表与侧边栏配额。"""
        signed_in = self.signed_in_provider_ids()
        next_cfg = cfg.model_copy(deep=True)
        disabled: list[str] = []
        for idx, p in enumerate(next_cfg.providers):
            if not p.is_plugin() or not p.enabled:
                continue
            pid = p.plugin_id or p.id
            if pid not in signed_in:
                note = p.note or f"内置插件 {pid}"
                if "未登录" not in note:
                    note = f"{note}（未登录）"
                next_cfg.providers[idx] = p.model_copy(update={"enabled": False, "note": note})
                disabled.append(p.id)
        return next_cfg, disabled

    def auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"}

    def proxy_base_url(self, provider_id: str) -> str:
        if not self._port:
            raise PluginHostError("插件宿主尚未启动", status=503)
        return f"http://127.0.0.1:{self._port}/proxy/{provider_id}"

    def proxy_client(self) -> httpx.AsyncClient:
        if self._proxy_client is None:
            self._proxy_client = httpx.AsyncClient(
                timeout=httpx.Timeout(connect=10.0, read=600.0, write=60.0, pool=10.0),
                trust_env=False,
            )
        return self._proxy_client

    def _api_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(connect=10.0, read=180.0, write=30.0, pool=10.0),
                trust_env=False,
            )
        return self._client

    async def _drain_stderr(self, stream: asyncio.StreamReader) -> None:
        try:
            while True:
                line = await stream.readline()
                if not line:
                    break
                text = line.decode("utf-8", "replace").rstrip()
                if text:
                    self._stderr_tail.append(text)
                    if len(self._stderr_tail) > 40:
                        self._stderr_tail = self._stderr_tail[-40:]
        except Exception:
            pass

    async def ensure_started(self) -> int:
        if self.running and self._port is not None:
            return self._port
        async with self._lock:
            if self.running and self._port is not None:
                return self._port
            node, extra_env = find_node_runtime()
            if not node:
                raise PluginHostError("未找到 Node.js 运行时（需 Node 18+），请安装 Node.js 或设置 STUDIO_NODE_BIN。", status=503)
            if not HOST_SCRIPT.is_file():
                raise PluginHostError(f"找不到插件宿主脚本：{HOST_SCRIPT}", status=500)

            self.plugin_dir.mkdir(parents=True, exist_ok=True)
            env = os.environ.copy()
            env.update(extra_env)
            env["STUDIO_PLUGIN_DIR"] = str(self.plugin_dir)
            env["STUDIO_MAGPIE_DIR"] = str(self.magpie_dir)
            env["STUDIO_PLUGIN_TOKEN"] = self._token
            env["STUDIO_PLUGIN_PORT"] = "0"

            kwargs: dict[str, Any] = {
                "stdin": asyncio.subprocess.PIPE,
                "stdout": asyncio.subprocess.PIPE,
                "stderr": asyncio.subprocess.PIPE,
                "cwd": str(self.plugin_dir),
                "env": env,
            }
            if sys.platform == "win32":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

            self._stderr_tail.clear()
            proc = await asyncio.create_subprocess_exec(node, str(HOST_SCRIPT), **kwargs)
            self._proc = proc
            assert proc.stdout is not None and proc.stderr is not None
            self._stderr_task = asyncio.create_task(self._drain_stderr(proc.stderr))

            try:
                port = await self._wait_ready(proc.stdout, timeout=30.0)
            except Exception as err:
                await self._terminate_proc()
                tail = "\n".join(self._stderr_tail[-10:])
                detail = f"：{tail}" if tail else f"：{err}"
                raise PluginHostError(f"插件宿主启动失败{detail}", status=503) from err

            self._port = port
            return port

    async def _wait_ready(self, stdout: asyncio.StreamReader, timeout: float) -> int:
        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise TimeoutError("等待插件宿主 READY 信号超时")
            raw = await asyncio.wait_for(stdout.readline(), timeout=remaining)
            if not raw:
                raise RuntimeError("插件宿主进程意外退出")
            line = raw.decode("utf-8", "replace").strip()
            if line.startswith("READY "):
                payload = json.loads(line[6:])
                return int(payload["port"])

    async def _terminate_proc(self) -> None:
        proc = self._proc
        self._proc = None
        self._port = None
        if self._stderr_task:
            self._stderr_task.cancel()
            self._stderr_task = None
        if proc is None:
            return
        try:
            if proc.stdin and not proc.stdin.is_closing():
                proc.stdin.close()
        except Exception:
            pass
        if proc.returncode is None:
            try:
                await asyncio.wait_for(proc.wait(), timeout=1.5)
            except Exception:
                try:
                    proc.terminate()
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
                except Exception:
                    if sys.platform == "win32":
                        subprocess.run(
                            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
                        )
                    else:
                        proc.kill()

    async def aclose(self) -> None:
        for c in (self._client, self._proxy_client):
            if c is not None:
                try:
                    await c.aclose()
                except Exception:
                    pass
        self._client = None
        self._proxy_client = None
        await self._terminate_proc()

    async def _req(self, method: str, path: str, *, json_body: dict | None = None, timeout: float | None = None) -> dict[str, Any]:
        port = await self.ensure_started()
        url = f"http://127.0.0.1:{port}{path}"
        client = self._api_client()
        r = await client.request(
            method,
            url,
            headers=self.auth_headers(),
            json=json_body,
            timeout=timeout,
        )
        try:
            data = r.json()
        except Exception:
            data = {"error": r.text[:500]}
        if r.status_code >= 400:
            msg = data.get("error") if isinstance(data, dict) else str(data)
            if isinstance(msg, dict):
                msg = msg.get("message") or str(msg)
            raise PluginHostError(str(msg or f"HTTP {r.status_code}"), status=r.status_code)
        if isinstance(data, dict) and isinstance(data.get("providers"), list):
            self._last_providers = {str(p["id"]): p for p in data["providers"] if isinstance(p, dict) and p.get("id")}
        elif isinstance(data, dict) and isinstance(data.get("provider"), dict) and data["provider"].get("id"):
            self._last_providers[str(data["provider"]["id"])] = data["provider"]
        return data

    # ---------- 业务接口 ----------

    async def list_state(self, *, auto_start: bool = False) -> dict[str, Any]:
        node = find_node_binary()
        local_info = self.local_magpie_plugins_info()
        if not node:
            return {
                "ok": False,
                "node_available": False,
                "running": False,
                "plugin_dir": str(self.plugin_dir),
                "plugins": [],
                "providers": [],
                "local_magpie": local_info,
                "recommended": RECOMMENDED_PLUGINS,
                "error": "未检测到 Node.js 运行时（需 Node 18+）",
            }
        if not auto_start and not self.running and not self.has_installed_plugins():
            return {
                "ok": True,
                "node_available": True,
                "running": False,
                "plugin_dir": str(self.plugin_dir),
                "plugins": [],
                "providers": [],
                "local_magpie": local_info,
                "recommended": RECOMMENDED_PLUGINS,
            }
        data = await self._req("GET", "/plugins")
        return {
            "node_available": True,
            "running": True,
            "recommended": RECOMMENDED_PLUGINS,
            **data,
        }

    async def install(self, spec: str) -> dict[str, Any]:
        data = await self._req("POST", "/plugins/install", json_body={"spec": spec}, timeout=240.0)
        return {"node_available": True, "running": True, "recommended": RECOMMENDED_PLUGINS, **data}

    async def uninstall(self, name: str) -> dict[str, Any]:
        data = await self._req("POST", "/plugins/uninstall", json_body={"name": name}, timeout=120.0)
        return {"node_available": True, "running": True, "recommended": RECOMMENDED_PLUGINS, **data}

    async def toggle(self, name: str, enabled: bool) -> dict[str, Any]:
        data = await self._req("POST", "/plugins/toggle", json_body={"name": name, "enabled": enabled})
        return {"node_available": True, "running": True, "recommended": RECOMMENDED_PLUGINS, **data}

    async def reload(self, refresh_models: bool = False) -> dict[str, Any]:
        data = await self._req("POST", "/plugins/reload", json_body={"refresh_models": refresh_models})
        return {"node_available": True, "running": True, "recommended": RECOMMENDED_PLUGINS, **data}

    async def sync_magpie(self, copy_auth: bool = True) -> dict[str, Any]:
        data = await self._req("POST", "/plugins/sync-magpie", json_body={"copy_auth": copy_auth}, timeout=240.0)
        return {"node_available": True, "running": True, "recommended": RECOMMENDED_PLUGINS, **data}

    async def refresh_models(self, provider_id: str) -> dict[str, Any]:
        return await self._req("POST", f"/plugins/providers/{provider_id}/models/refresh", timeout=30.0)

    async def auth_start(self, provider_id: str, method_index: int = 0, inputs: dict[str, Any] | None = None) -> dict[str, Any]:
        return await self._req(
            "POST",
            f"/plugins/providers/{provider_id}/auth/start",
            json_body={"method_index": method_index, "inputs": inputs or {}},
            timeout=45.0,
        )

    async def auth_poll(self, login_id: str) -> dict[str, Any]:
        return await self._req("GET", f"/plugins/auth/{login_id}", timeout=20.0)

    async def auth_submit(self, login_id: str, code: str) -> dict[str, Any]:
        return await self._req("POST", f"/plugins/auth/{login_id}/submit", json_body={"code": code}, timeout=30.0)

    async def auth_import(self, provider_id: str, text: str) -> dict[str, Any]:
        return await self._req("POST", f"/plugins/providers/{provider_id}/auth/import", json_body={"text": text}, timeout=30.0)

    async def auth_logout(self, provider_id: str) -> dict[str, Any]:
        return await self._req("DELETE", f"/plugins/providers/{provider_id}/auth")

    async def cli_install(self, provider_id: str) -> dict[str, Any]:
        return await self._req("POST", f"/plugins/providers/{provider_id}/cli/install", timeout=240.0)

    async def set_options(self, provider_id: str, options: dict[str, Any]) -> dict[str, Any]:
        return await self._req("PUT", f"/plugins/providers/{provider_id}/options", json_body={"options": options})

    async def usage(self, provider_id: str, force: bool = False) -> dict[str, Any]:
        suffix = "?force=1" if force else ""
        return await self._req("GET", f"/plugins/providers/{provider_id}/usage{suffix}", timeout=25.0)

    async def all_usages(self) -> list[dict[str, Any]]:
        """并发采集已登录插件供应商的订阅额度，供 StudioGateway.quotas() 聚合展示。"""
        if not self.running or not self._last_providers:
            return []
        targets = [
            (pid, str(p.get("name") or pid))
            for pid, p in self._last_providers.items()
            if p.get("has_usage") and (p.get("account") or {}).get("signed_in")
        ]
        if not targets:
            return []

        async def _one(pid: str, fallback_name: str) -> dict[str, Any] | None:
            try:
                payload = await self.usage(pid, force=False)
                return summarize_plugin_usage(pid, payload, fallback_name=fallback_name)
            except Exception:
                return None

        results = await asyncio.gather(*(_one(pid, name) for pid, name in targets), return_exceptions=True)
        return [r for r in results if isinstance(r, dict)]

    # ---------- 将插件供应商同步进 GatewayConfig ----------

    @staticmethod
    def sync_providers_into_config(
        cfg: GatewayConfig,
        plugin_providers: list[dict[str, Any]],
        *,
        prune_missing: bool = False,
        enable_signed_in: bool = False,
    ) -> tuple[GatewayConfig, list[str]]:
        """将已加载插件供应商写入 GatewayConfig：
        - 仅当插件已登录（account.signed_in=True）时启用为活跃模型源；未登录插件一律 enabled=False，
          避免未授权插件的大量模型（如 Devin 95 个模型）污染模型选择器与侧边栏。
        - 若同名供应商原本是 magpie-bridge 或空壳 OAuth 占位，自动无损升级为原生插件供应商
        - 保留用户已配置的路由组、预算及非插件直连供应商
        """
        next_cfg = cfg.model_copy(deep=True)
        by_id = {p.id: idx for idx, p in enumerate(next_cfg.providers)}
        active_ids: set[str] = set()
        synced_ids: list[str] = []

        for raw in plugin_providers:
            pid = str(raw.get("id") or "").strip()
            if not pid:
                continue
            active_ids.add(pid)
            proto_raw = str(raw.get("protocol") or "chat").lower()
            proto: ProtocolName = proto_raw if proto_raw in ("chat", "responses", "anthropic", "gemini") else "chat"  # type: ignore[assignment]
            models = [str(m) for m in (raw.get("models") or []) if str(m).strip()]
            raw_meta = raw.get("model_meta") or {}
            model_meta: dict[str, ModelMeta] = {}
            if isinstance(raw_meta, dict):
                for mid, md in raw_meta.items():
                    if isinstance(md, dict):
                        try:
                            model_meta[str(mid)] = ModelMeta.model_validate(md)
                        except Exception:
                            pass
            account = raw.get("account") or {}
            signed_in = bool(account.get("signed_in"))
            acct_label = str(account.get("label") or "")
            pkg_label = str(raw.get("pkg_name") or pid)
            if signed_in:
                note = f"内置插件 {pkg_label}" + (f" ({acct_label})" if acct_label else "")
            else:
                note = f"内置插件 {pkg_label}（未登录）"

            if pid in by_id:
                existing = next_cfg.providers[by_id[pid]]
                # 仅覆盖插件供应商、旧 magpie-bridge 或无 URL/Key 的 OAuth 占位，不破坏用户手动配的直连供应商
                can_upgrade = (
                    existing.source in ("plugin", "magpie-bridge")
                    or bool(existing.plugin_id)
                    or (not existing.api_key and not existing.available_protocols())
                )
                if can_upgrade:
                    merged_models = models or existing.models
                    merged_meta = {**existing.model_meta, **model_meta}
                    if not signed_in:
                        next_enabled = False
                    else:
                        was_unauth = (
                            "未登录" in (existing.note or "")
                            or existing.source == "magpie-bridge"
                            or not existing.models
                        )
                        next_enabled = True if (enable_signed_in or existing.enabled or was_unauth) else False
                    next_cfg.providers[by_id[pid]] = ProviderConfig(
                        id=pid,
                        name=str(raw.get("name") or existing.name or pid),
                        preset=existing.preset,
                        enabled=next_enabled,
                        api_key="",
                        extra_keys=[],
                        base_api=proto,
                        chat_url="",
                        responses_url="",
                        anthropic_url="",
                        gemini_url="",
                        models=merged_models,
                        model_meta=merged_meta,
                        headers=existing.headers,
                        proxy="",
                        fallback=existing.fallback,
                        upstream_prefix="",
                        plugin_id=pid,
                        source="plugin",
                        note=note,
                    )
                    synced_ids.append(pid)
            else:
                next_cfg.providers.append(
                    ProviderConfig(
                        id=pid,
                        name=str(raw.get("name") or pid),
                        enabled=signed_in,
                        base_api=proto,
                        models=models,
                        model_meta=model_meta,
                        plugin_id=pid,
                        source="plugin",
                        note=note,
                    )
                )
                by_id[pid] = len(next_cfg.providers) - 1
                synced_ids.append(pid)

        if prune_missing:
            next_cfg.providers = [
                p for p in next_cfg.providers if not (p.source == "plugin" and p.id not in active_ids)
            ]

        return next_cfg, synced_ids
