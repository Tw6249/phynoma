"""多引擎执行代理层：统一封装内置工具循环、Codex CLI、Claude Code CLI 与通用 ACP 协议代理。"""
from .base import (
    EngineCapabilities,
    EngineError,
    EngineResult,
    build_portable_handoff,
    kill_process_tree,
)
from .registry import (
    AcpAgentConfig,
    EngineSettings,
    list_engines,
    load_engine_settings,
    save_engine_settings,
)

__all__ = [
    "AcpAgentConfig",
    "EngineCapabilities",
    "EngineError",
    "EngineResult",
    "EngineSettings",
    "build_portable_handoff",
    "kill_process_tree",
    "list_engines",
    "load_engine_settings",
    "save_engine_settings",
]
