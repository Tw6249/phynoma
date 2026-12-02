"""项目配置与动作脚本加载器：原生支持 `phynoma.json`，并无缝兼容 T3 Code 的 `t3.json`。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

CONFIG_FILENAMES = ("phynoma.json", "t3.json")
ScriptIcon = Literal["play", "test", "lint", "configure", "build", "debug"]
VALID_ICONS = {"play", "test", "lint", "configure", "build", "debug"}


class ProjectScript(BaseModel):
    id: str = ""
    name: str = Field(min_length=1, max_length=80)
    command: str = Field(min_length=1, max_length=2000)
    icon: ScriptIcon = "play"
    runOnWorktreeCreate: bool = False
    async_run: bool = Field(default=True, alias="async")
    stopOnSettle: bool = False
    runOnSettle: bool = False
    previewUrl: str | None = None
    autoOpenPreview: bool = False

    model_config = {"populate_by_name": True}

    def to_public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "command": self.command,
            "icon": self.icon,
            "runOnWorktreeCreate": self.runOnWorktreeCreate,
            "async": self.async_run,
            "stopOnSettle": self.stopOnSettle,
            "runOnSettle": self.runOnSettle,
            "previewUrl": self.previewUrl,
            "autoOpenPreview": self.autoOpenPreview,
        }


class ProjectConfig(BaseModel):
    source_file: str | None = None
    iconPath: str | None = None
    defaultThreadEnvMode: Literal["local", "worktree"] = "local"
    scripts: list[ProjectScript] = Field(default_factory=list)

    def to_public(self) -> dict[str, Any]:
        return {
            "source_file": self.source_file,
            "iconPath": self.iconPath,
            "defaultThreadEnvMode": self.defaultThreadEnvMode,
            "scripts": [s.to_public() for s in self.scripts],
        }


def _slug_id(name: str, index: int, used: set[str]) -> str:
    base = re.sub(r"[^a-zA-Z0-9_-]+", "-", (name or "").strip().lower()).strip("-") or f"script-{index + 1}"
    cand = base[:40]
    n = 2
    while cand in used:
        cand = f"{base[:34]}-{n}"
        n += 1
    used.add(cand)
    return cand


def load_project_config(root: Path | None) -> ProjectConfig:
    """从项目根目录加载 `phynoma.json`（优先）或 `t3.json`；不存在或解析失败时安全返回空配置。"""
    if root is None:
        return ProjectConfig()
    for fname in CONFIG_FILENAMES:
        p = root / fname
        if not p.is_file():
            continue
        try:
            raw = json.loads(p.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return ProjectConfig(source_file=fname)
        if not isinstance(raw, dict):
            return ProjectConfig(source_file=fname)
        env_mode = raw.get("defaultThreadEnvMode")
        if env_mode not in ("local", "worktree"):
            env_mode = "local"
        icon_path = raw.get("iconPath")
        if not isinstance(icon_path, str) or not icon_path.strip():
            icon_path = None
        scripts_raw = raw.get("scripts")
        scripts: list[ProjectScript] = []
        used_ids: set[str] = set()
        if isinstance(scripts_raw, list):
            for idx, item in enumerate(scripts_raw[:50]):
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "").strip()
                cmd = str(item.get("command") or "").strip()
                if not name or not cmd:
                    continue
                icon = str(item.get("icon") or "play").strip().lower()
                if icon not in VALID_ICONS:
                    icon = "play"
                raw_id = str(item.get("id") or "").strip()
                sid = _slug_id(raw_id or name, idx, used_ids)
                preview_url = item.get("previewUrl")
                if not isinstance(preview_url, str) or not preview_url.strip():
                    preview_url = None
                scripts.append(ProjectScript(
                    id=sid,
                    name=name[:80],
                    command=cmd[:2000],
                    icon=icon,  # type: ignore[arg-type]
                    runOnWorktreeCreate=bool(item.get("runOnWorktreeCreate", False)),
                    async_run=bool(item.get("async", True)),
                    stopOnSettle=bool(item.get("stopOnSettle", False)),
                    runOnSettle=bool(item.get("runOnSettle", False)),
                    previewUrl=preview_url.strip() if preview_url else None,
                    autoOpenPreview=bool(item.get("autoOpenPreview", False)),
                ))
        return ProjectConfig(
            source_file=fname,
            iconPath=icon_path,
            defaultThreadEnvMode=env_mode,
            scripts=scripts,
        )
    return ProjectConfig()
