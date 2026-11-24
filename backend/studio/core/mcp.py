"""通用 MCP 客户端与多服务管理器：支持 Streamable HTTP 与 stdio JSON-RPC。

配置来源（可选）：工作区 `.studio/mcp.json`，格式兼容主流 MCP 配置：
{
  "mcpServers": {
    "playwright": {"command": "npx", "args": ["@playwright/mcp@latest"]},
    "magpie-memory": {"url": "http://127.0.0.1:3425/mcp/magpie/memory"}
  }
}
"""
from __future__ import annotations

import asyncio
import itertools
import json
import logging
import os
import subprocess
from pathlib import Path
from typing import Any

import httpx

from ..workspace.proc import sanitized_env
from .gateway import MagpieGateway

log = logging.getLogger("studio.mcp")


class HttpMcpClient:
    def __init__(self, http: httpx.AsyncClient, url: str, headers: dict[str, str] | None = None):
        self.http = http
        self.url = url
        self.extra_headers = headers or {}
        self._ids = itertools.count(1)
        self._tools: list[dict] | None = None

    async def _rpc(self, method: str, params: dict | None = None) -> dict:
        body = {"jsonrpc": "2.0", "id": next(self._ids), "method": method, "params": params or {}}
        headers = {"Accept": "application/json, text/event-stream", **self.extra_headers}
        r = await self.http.post(self.url, json=body, timeout=120, headers=headers)
        r.raise_for_status()
        if "text/event-stream" in r.headers.get("content-type", ""):
            data = None
            for line in r.text.splitlines():
                if line.startswith("data:"):
                    data = json.loads(line[5:].strip())
            if data is None:
                raise RuntimeError("MCP 返回了空的事件流")
        else:
            data = r.json()
        if "error" in data:
            raise RuntimeError(f"MCP 错误：{data['error']}")
        return data.get("result") or {}

    async def tools(self) -> list[dict]:
        if self._tools is None:
            self._tools = (await self._rpc("tools/list")).get("tools", [])
        return self._tools

    async def call(self, name: str, arguments: dict) -> str:
        result = await self._rpc("tools/call", {"name": name, "arguments": arguments})
        return _format_mcp_result(result)

    async def aclose(self) -> None:
        return None


class StdioMcpClient:
    """按需启动 stdio MCP 子进程，使用换行分隔 JSON-RPC 2.0 协议通信。"""

    def __init__(self, command: str, args: list[str] | None = None, env: dict[str, str] | None = None,
                 cwd: Path | None = None):
        self.command = command
        self.args = args or []
        self.extra_env = env or {}
        self.cwd = cwd
        self._proc: subprocess.Popen[str] | None = None
        self._lock = asyncio.Lock()
        self._ids = itertools.count(1)
        self._tools: list[dict] | None = None
        self._initialized = False

    def _ensure_proc(self) -> subprocess.Popen[str]:
        if self._proc and self._proc.poll() is None:
            return self._proc
        env = sanitized_env()
        env.update(self.extra_env)
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self._proc = subprocess.Popen(
            [self.command, *self.args],
            cwd=str(self.cwd) if self.cwd else None,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            creationflags=flags,
        )
        self._initialized = False
        return self._proc

    def _rpc_sync(self, method: str, params: dict | None = None) -> dict:
        proc = self._ensure_proc()
        assert proc.stdin and proc.stdout
        if not self._initialized and method != "initialize":
            self._initialized = True
            self._rpc_sync("initialize", {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "multiagent-studio", "version": "0.2"},
            })
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
            proc.stdin.flush()
        req_id = next(self._ids)
        payload = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
        proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        proc.stdin.flush()
        while True:
            line = proc.stdout.readline()
            if not line:
                raise RuntimeError("stdio MCP 进程已退出")
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get("id") != req_id:
                continue
            if "error" in msg:
                raise RuntimeError(f"MCP 错误：{msg['error']}")
            return msg.get("result") or {}

    async def _rpc(self, method: str, params: dict | None = None) -> dict:
        async with self._lock:
            return await asyncio.to_thread(self._rpc_sync, method, params)

    async def tools(self) -> list[dict]:
        if self._tools is None:
            self._tools = (await self._rpc("tools/list")).get("tools", [])
        return self._tools

    async def call(self, name: str, arguments: dict) -> str:
        result = await self._rpc("tools/call", {"name": name, "arguments": arguments})
        return _format_mcp_result(result)

    async def aclose(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                await asyncio.to_thread(self._proc.wait, 3)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        self._proc = None


def _format_mcp_result(result: dict) -> str:
    texts = [c.get("text", "") for c in result.get("content", []) if c.get("type") == "text"]
    out = "\n".join(texts) or json.dumps(result, ensure_ascii=False)
    return ("工具报错：" + out) if result.get("isError") else out


class McpManager:
    """管理多个第三方 MCP 服务，将工具暴露为 `mcp__<server>__<tool>` 避免重名。"""

    def __init__(self, clients: dict[str, HttpMcpClient | StdioMcpClient]):
        self.clients = clients
        self._tool_map: dict[str, tuple[str, str]] | None = None
        self._specs: list[dict] | None = None

    @classmethod
    def load(cls, gateway: MagpieGateway, workspace_root: Path | None,
             extra_servers: dict[str, dict] | None = None) -> "McpManager | None":
        servers: dict[str, dict] = {}
        if workspace_root:
            cfg_file = workspace_root / ".studio" / "mcp.json"
            if cfg_file.is_file():
                try:
                    raw = json.loads(cfg_file.read_text(encoding="utf-8"))
                    if isinstance(raw, dict) and isinstance(raw.get("mcpServers"), dict):
                        servers.update(raw["mcpServers"])
                except (OSError, ValueError):
                    pass
        if extra_servers:
            servers.update(extra_servers)
        clients: dict[str, HttpMcpClient | StdioMcpClient] = {}
        for name, spec in servers.items():
            if not isinstance(spec, dict) or spec.get("disabled"):
                continue
            if url := spec.get("url"):
                full_url = f"{gateway.root}{url}" if str(url).startswith("/") else str(url)
                clients[name] = HttpMcpClient(gateway.http, full_url, spec.get("headers"))
            elif cmd := spec.get("command"):
                clients[name] = StdioMcpClient(str(cmd), [str(a) for a in (spec.get("args") or [])],
                                               spec.get("env"), cwd=workspace_root)
        return cls(clients) if clients else None

    async def discover(self) -> tuple[list[dict], dict[str, tuple[str, str]]]:
        if self._specs is not None and self._tool_map is not None:
            return self._specs, self._tool_map
        specs: list[dict] = []
        mapping: dict[str, tuple[str, str]] = {}
        for srv, client in self.clients.items():
            try:
                tools = await client.tools()
            except Exception as e:
                log.warning("MCP 服务 %s 加载失败：%s", srv, e)
                continue
            for t in tools:
                orig = t.get("name")
                if not orig:
                    continue
                exposed = f"mcp__{srv}__{orig}"
                mapping[exposed] = (srv, orig)
                schema = t.get("inputSchema") or {}
                specs.append({
                    "type": "function",
                    "function": {
                        "name": exposed,
                        "description": f"[MCP:{srv}] {t.get('description', '')}",
                        "parameters": {
                            "type": "object",
                            "properties": schema.get("properties", {}),
                            "required": schema.get("required", []),
                        },
                    },
                })
        self._specs, self._tool_map = specs, mapping
        return specs, mapping

    def owns(self, name: str) -> bool:
        return bool(self._tool_map and name in self._tool_map)

    async def call(self, exposed_name: str, args: dict[str, Any]) -> str:
        _, mapping = await self.discover()
        srv, orig = mapping[exposed_name]
        return await self.clients[srv].call(orig, args)

    async def aclose(self) -> None:
        for client in self.clients.values():
            await client.aclose()
