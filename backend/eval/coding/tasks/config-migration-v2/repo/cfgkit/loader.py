from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any


def interpolate_env(value: Any, env: Mapping[str, str] | None = None) -> Any:
    return value


def load_config(path: str | Path, env: Mapping[str, str] | None = None) -> dict[str, Any]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return interpolate_env(raw, env=env)
