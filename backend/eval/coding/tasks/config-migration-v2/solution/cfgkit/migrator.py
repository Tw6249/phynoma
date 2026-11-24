from __future__ import annotations

import copy
from typing import Any

from .errors import ConfigError
from .schema import validate_v1, validate_v2


def migrate_v1_to_v2(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ConfigError("VALIDATION_ERROR", "config must be an object")
    version = data.get("schema_version", 1)
    if version == 2:
        cloned = copy.deepcopy(data)
        return validate_v2(cloned)
    if version != 1:
        raise ConfigError("UNSUPPORTED_VERSION", f"cannot migrate from version {version}")

    validate_v1(data)
    max_size = data.get("db_pool_size", 10)
    min_size = min(2, max_size)
    features = data.get("features", {})
    if not isinstance(features, dict):
        raise ConfigError("VALIDATION_ERROR", "features must be a dict")
    env_raw = data.get("environment", "dev")
    if not isinstance(env_raw, str) or not env_raw.strip():
        raise ConfigError("VALIDATION_ERROR", "environment must be non-empty string")

    migrated = {
        "schema_version": 2,
        "service": {
            "name": data["service_name"].strip().lower(),
            "env": env_raw.strip().lower(),
        },
        "database": {
            "url": data["db_url"],
            "pool": {
                "min_size": min_size,
                "max_size": max_size,
            },
        },
        "http": {
            "timeout_ms": data.get("timeout_ms", 5000),
            "retry_count": data.get("retry_count", 2),
        },
        "features": copy.deepcopy(features),
    }
    return validate_v2(migrated)
