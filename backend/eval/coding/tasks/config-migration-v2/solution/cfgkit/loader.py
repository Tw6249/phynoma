from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .errors import ConfigError

_VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-(.*?))?\}")


def _replace_str(text: str, env_map: Mapping[str, str]) -> str:
    def repl(match: re.Match[str]) -> str:
        name = match.group(1)
        default = match.group(2)
        val = env_map.get(name)
        if val is not None and val != "":
            return val
        if default is not None:
            return default
        raise ConfigError("UNKNOWN_ENV_VAR", f"missing environment variable: {name}")

    return _VAR_RE.sub(repl, text)


def interpolate_env(value: Any, env: Mapping[str, str] | None = None) -> Any:
    env_map = os.environ if env is None else env
    if isinstance(value, str):
        return _replace_str(value, env_map)
    if isinstance(value, list):
        return [interpolate_env(item, env_map) for item in value]
    if isinstance(value, dict):
        return {k: interpolate_env(v, env_map) for k, v in value.items()}
    return value


def load_config(path: str | Path, env: Mapping[str, str] | None = None) -> dict[str, Any]:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError("VALIDATION_ERROR", f"failed to read config: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError("VALIDATION_ERROR", "root config must be a JSON object")
    return interpolate_env(raw, env=env)
