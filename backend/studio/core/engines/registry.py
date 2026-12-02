"""引擎注册表与配置持久化：汇总内置循环、Codex CLI、Claude Code CLI 与本地 ACP 代理。"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from .. import codex
from ...store.db import Store
from . import acp, claude
from .base import DEFAULT_HANDOFF_TOKEN_BUDGET, EngineCapabilities

SETTINGS_KEY = "engines"

BUILTIN_CAPABILITIES = EngineCapabilities(
    supports_resume=True,
    supports_sandbox=False,
    supports_streaming=True,
    supports_permissions=True,
    supports_mcp=True,
)

CODEX_CAPABILITIES = EngineCapabilities(
    supports_resume=True,
    supports_sandbox=True,
    supports_streaming=True,
    supports_permissions=True,
    supports_mcp=True,
)


class AcpAgentConfig(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=80)
    command: str = Field(min_length=1)
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    enabled: bool = True
    description: str = ""


class EngineSettings(BaseModel):
    claude_binary: str = ""
    claude_config_dir: str = ""
    claude_env: dict[str, str] = Field(default_factory=dict)
    claude_extra_args: list[str] = Field(default_factory=list)
    acp_agents: list[AcpAgentConfig] = Field(default_factory=list)
    handoff_token_budget: int = Field(default=DEFAULT_HANDOFF_TOKEN_BUDGET, ge=1024, le=64000)


def load_engine_settings(store: Store | None) -> EngineSettings:
    if store is None:
        return EngineSettings()
    raw = store.get_setting(SETTINGS_KEY)
    if not isinstance(raw, dict):
        return EngineSettings()
    try:
        return EngineSettings.model_validate(raw)
    except Exception:
        return EngineSettings()


def save_engine_settings(store: Store, settings: EngineSettings) -> dict[str, Any]:
    data = settings.model_dump()
    store.set_setting(SETTINGS_KEY, data)
    return data


def find_acp_agent(settings: EngineSettings, engine_id: str | None) -> AcpAgentConfig | None:
    if not settings.acp_agents:
        return None
    enabled = [a for a in settings.acp_agents if a.enabled]
    if not engine_id:
        return enabled[0] if enabled else None
    needle = engine_id.removeprefix("acp:")
    for a in enabled:
        if a.id == needle:
            return a
    return None


def list_engines(settings: EngineSettings | None = None) -> list[dict[str, Any]]:
    """被动探测本机各执行引擎的可用性与声明能力（绝不启动会话或登录流程）。"""
    cfg = settings or EngineSettings()
    items: list[dict[str, Any]] = [
        {
            "id": "builtin",
            "kind": "builtin",
            "name": "Phynoma 内置引擎",
            "available": True,
            "description": "多协议网关驱动的自研工具循环，支持逐条审批、Hooks、MCP 与快照撤销",
            "capabilities": BUILTIN_CAPABILITIES.as_dict(),
        },
        {
            "id": "codex",
            "kind": "codex",
            "name": "OpenAI Codex CLI",
            "available": codex.available(),
            "description": "系统级沙箱执行引擎（codex exec --json），隔离 CODEX_HOME，支持多轮续接",
            "capabilities": CODEX_CAPABILITIES.as_dict(),
        },
        {
            "id": "claude",
            "kind": "claude",
            "name": "Claude Code CLI",
            "available": claude.available(cfg.claude_binary or None),
            "description": "驱动本机已登录的 Claude Code（BYOS / 自定义 CLAUDE_CONFIG_DIR），支持多轮续接",
            "capabilities": claude.CLAUDE_CAPABILITIES.as_dict(),
            "config_dir": cfg.claude_config_dir or None,
        },
    ]
    for ag in cfg.acp_agents:
        if not ag.enabled:
            continue
        items.append({
            "id": f"acp:{ag.id}",
            "kind": "acp",
            "agent_id": ag.id,
            "name": ag.name,
            "available": acp.acp_command_available(ag.command),
            "description": ag.description or f"本地 ACP 代理（{ag.command}）",
            "command": ag.command,
            "capabilities": acp.ACP_CAPABILITIES.as_dict(),
        })
    return items
