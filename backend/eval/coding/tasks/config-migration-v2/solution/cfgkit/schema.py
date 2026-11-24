from __future__ import annotations

from typing import Any

from .errors import ConfigError


def _is_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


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
    if "db_pool_size" in data and (not _is_int(data["db_pool_size"]) or data["db_pool_size"] < 1):
        raise ConfigError("VALIDATION_ERROR", "db_pool_size must be a positive integer")
    if "timeout_ms" in data and (not _is_int(data["timeout_ms"]) or data["timeout_ms"] <= 0):
        raise ConfigError("VALIDATION_ERROR", "timeout_ms must be > 0")
    if "retry_count" in data and (not _is_int(data["retry_count"]) or data["retry_count"] < 0):
        raise ConfigError("VALIDATION_ERROR", "retry_count must be >= 0")
    return data


def validate_v2(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ConfigError("VALIDATION_ERROR", "config must be an object")
    version = data.get("schema_version")
    if version != 2:
        raise ConfigError("UNSUPPORTED_VERSION", f"expected v2, got {version}")

    service = data.get("service")
    if not isinstance(service, dict):
        raise ConfigError("VALIDATION_ERROR", "missing service section")
    name = service.get("name")
    env = service.get("env")
    if not isinstance(name, str) or not name.strip() or name != name.strip().lower():
        raise ConfigError("VALIDATION_ERROR", "service.name must be non-empty lowercase trimmed string")
    if not isinstance(env, str) or not env.strip():
        raise ConfigError("VALIDATION_ERROR", "service.env must be non-empty string")

    db = data.get("database")
    if not isinstance(db, dict):
        raise ConfigError("VALIDATION_ERROR", "missing database section")
    url = db.get("url")
    if not isinstance(url, str) or not url.strip():
        raise ConfigError("VALIDATION_ERROR", "database.url must be non-empty string")
    pool = db.get("pool")
    if not isinstance(pool, dict):
        raise ConfigError("VALIDATION_ERROR", "missing database.pool section")
    min_size = pool.get("min_size")
    max_size = pool.get("max_size")
    if not _is_int(min_size) or not _is_int(max_size) or min_size < 1 or max_size < min_size:
        raise ConfigError("VALIDATION_ERROR", "invalid database.pool sizes")

    http = data.get("http")
    if not isinstance(http, dict):
        raise ConfigError("VALIDATION_ERROR", "missing http section")
    timeout_ms = http.get("timeout_ms")
    retry_count = http.get("retry_count")
    if not _is_int(timeout_ms) or timeout_ms <= 0:
        raise ConfigError("VALIDATION_ERROR", "http.timeout_ms must be > 0")
    if not _is_int(retry_count) or retry_count < 0:
        raise ConfigError("VALIDATION_ERROR", "http.retry_count must be >= 0")

    features = data.get("features")
    if not isinstance(features, dict):
        raise ConfigError("VALIDATION_ERROR", "features must be a dict")
    return data


def validate_config(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ConfigError("VALIDATION_ERROR", "config must be an object")
    version = data.get("schema_version", 1)
    if version == 1:
        return validate_v1(data)
    if version == 2:
        return validate_v2(data)
    raise ConfigError("UNSUPPORTED_VERSION", f"unsupported schema_version: {version}")
