from __future__ import annotations

from typing import Any

from .errors import ConfigError


def validate_v1(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ConfigError("VALIDATION_ERROR", "config must be an object")
    version = data.get("schema_version", 1)
    if version != 1:
        raise ConfigError("UNSUPPORTED_VERSION", f"expected v1, got {version}")
    for key in ("service_name", "db_url"):
        val = data.get(key)
        if not isinstance(val, str) or not val.strip():
            raise ConfigError("VALIDATION_ERROR", f"missing or invalid {key}")
    return data


def validate_v2(data: dict[str, Any]) -> dict[str, Any]:
    raise NotImplementedError("validate_v2 is not implemented")


def validate_config(data: dict[str, Any]) -> dict[str, Any]:
    version = data.get("schema_version", 1) if isinstance(data, dict) else None
    if version == 1:
        return validate_v1(data)
    raise ConfigError("UNSUPPORTED_VERSION", f"unsupported schema_version: {version}")
