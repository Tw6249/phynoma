"""Obsidian 式本地优先 Vault 多端同步引擎。

设计原则：
1. 无锁、文件级增量合并：每条会话存为 vault/conversations/<id>.json，基于 updated_at 做 LWW 双向无损合并，
   绝不直接同步 SQLite 二进制文件（避免 iCloud / OneDrive / Dropbox / Syncthing 同步冲突损坏库）。
2. 默认零密钥泄露：不同步 API Keys、OAuth Tokens 与远程会话密钥，只同步会话记录、扩展插件清单、引擎偏好与预设。
3. 可选 Git 自动拉推：若 Vault 目录是 Git 仓库，支持一键 pull --rebase → 合并 → commit → push。
4. 便携单文件快照：不配置目录也可一键导出 / 导入 .phynoma-sync.json 实现跨设备秒迁。
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from ..modes.registry import ModeRegistry
from ..store.db import Store
from .engines.registry import EngineSettings, load_engine_settings, save_engine_settings
from .extensions import ExtensionManager

_GIT = shutil.which("git")
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
_SETTINGS_KEY = "vault_sync_config_v1"
_DEVICE_KEY = "vault_sync_device_v1"


class SyncConfig(BaseModel):
    vault_path: str = ""
    enabled: bool = False
    sync_conversations: bool = True
    sync_extensions: bool = True
    sync_engines: bool = True
    sync_presets: bool = True
    git_auto_sync: bool = False
    last_sync_at: float | None = None
    last_summary: str = ""


class SyncError(RuntimeError):
    """Vault 同步失败异常。"""


def _run_git(root: Path, *args: str, timeout: int = 30) -> tuple[int, str, str]:
    if not _GIT:
        return 127, "", "系统未安装 git"
    p = subprocess.run(
        [_GIT, *args],
        cwd=str(root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=_NO_WINDOW,
    )
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def _is_git_dir(path: Path) -> bool:
    return bool(_GIT and ((path / ".git").is_dir() or (path / ".git").is_file()))


class SyncManager:
    def __init__(self, store: Store, extensions: ExtensionManager, modes: ModeRegistry) -> None:
        self.store = store
        self.extensions = extensions
        self.modes = modes

    def device_info(self) -> dict[str, str]:
        raw = self.store.get_setting(_DEVICE_KEY)
        if isinstance(raw, dict) and raw.get("id"):
            return {"id": str(raw["id"]), "name": str(raw.get("name") or platform.node() or "Phynoma")}
        info = {"id": f"dev-{uuid.uuid4().hex[:10]}", "name": platform.node() or "Phynoma"}
        self.store.set_setting(_DEVICE_KEY, info)
        return info

    def get_config(self) -> SyncConfig:
        raw = self.store.get_setting(_SETTINGS_KEY)
        if isinstance(raw, dict):
            try:
                return SyncConfig.model_validate(raw)
            except Exception:  # noqa: BLE001
                pass
        return SyncConfig()

    def save_config(self, cfg: SyncConfig) -> SyncConfig:
        # 保留上次同步记录（前端更新选项时不覆盖）
        prev = self.get_config()
        merged = cfg.model_copy(
            update={
                "vault_path": cfg.vault_path.strip(),
                "last_sync_at": cfg.last_sync_at if cfg.last_sync_at is not None else prev.last_sync_at,
                "last_summary": cfg.last_summary or prev.last_summary,
            }
        )
        self.store.set_setting(_SETTINGS_KEY, merged.model_dump())
        return merged

    def status(self) -> dict[str, Any]:
        cfg = self.get_config()
        dev = self.device_info()
        local_convs = len(self.store.list_conversations(limit=5000, include_side_chats=True))
        vault_convs = 0
        vault_exists = False
        is_git = False
        if cfg.vault_path:
            vp = Path(cfg.vault_path).expanduser()
            vault_exists = vp.is_dir()
            if vault_exists:
                is_git = _is_git_dir(vp)
                cdir = vp / "conversations"
                if cdir.is_dir():
                    vault_convs = sum(1 for f in cdir.glob("*.json"))
        return {
            "config": cfg.model_dump(),
            "device": dev,
            "vault_exists": vault_exists,
            "is_git": is_git,
            "local_conversations": local_convs,
            "vault_conversations": vault_convs,
            "git_available": bool(_GIT),
        }

    def export_snapshot(self) -> dict[str, Any]:
        """导出便携单文件快照（不含 API Keys 与敏感凭证）。"""
        dev = self.device_info()
        convs = self.store.list_conversations(limit=5000, include_side_chats=True)
        bundles = []
        for c in convs:
            b = self.store.export_conversation_bundle(c["id"])
            if b:
                bundles.append(b)
        presets = [p for p in self.store.list_presets() if not p.get("builtin")]
        return {
            "format": "phynoma-vault-snapshot",
            "version": 1,
            "exported_at": time.time(),
            "device": dev,
            "extensions": self.extensions.get_state_snapshot(),
            "engines": load_engine_settings(self.store).model_dump(),
            "presets": presets,
            "conversations": bundles,
        }

    def import_snapshot(self, snap: dict[str, Any]) -> dict[str, Any]:
        """导入便携单文件快照（无损合并）。"""
        if not isinstance(snap, dict) or snap.get("format") != "phynoma-vault-snapshot":
            raise SyncError("快照文件格式不正确（需要 phynoma-vault-snapshot）。")
        inserted = 0
        updated = 0
        skipped = 0
        for b in snap.get("conversations") or []:
            res = self.store.import_conversation_bundle(b)
            if res == "inserted":
                inserted += 1
            elif res == "updated":
                updated += 1
            else:
                skipped += 1
        ext_changes = 0
        if isinstance(snap.get("extensions"), dict):
            ext_changes = self.extensions.merge_state_snapshot(snap["extensions"], registry=self.modes)
        eng_updated = False
        if isinstance(snap.get("engines"), dict):
            try:
                save_engine_settings(self.store, EngineSettings.model_validate(snap["engines"]))
                eng_updated = True
            except Exception:  # noqa: BLE001
                pass
        presets_imported = 0
        for p in snap.get("presets") or []:
            if isinstance(p, dict) and p.get("name") and isinstance(p.get("config"), dict):
                self.store.put_preset(str(p["name"]), p["config"])
                presets_imported += 1
        return {
            "ok": True,
            "inserted_conversations": inserted,
            "updated_conversations": updated,
            "skipped_conversations": skipped,
            "extensions_merged": ext_changes,
            "engines_updated": eng_updated,
            "presets_imported": presets_imported,
        }

    def sync_now(self) -> dict[str, Any]:
        """执行与本地 Vault 目录的双向增量无损合并（可选 Git pull/push）。"""
        cfg = self.get_config()
        if not cfg.vault_path:
            raise SyncError("请先配置 Vault 同步目录（例如 iCloud / OneDrive / Syncthing / Git 文件夹）。")
        root = Path(cfg.vault_path).expanduser().resolve()
        try:
            root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise SyncError(f"无法创建或访问 Vault 目录：{exc}") from exc

        git_note = ""
        is_git = _is_git_dir(root)
        if cfg.git_auto_sync and is_git:
            rc, _out, err = _run_git(root, "pull", "--rebase", "--autostash")
            if rc != 0:
                git_note = f"git pull 提示：{err or '无远端分支'}"

        pulled = 0
        pushed = 0
        ext_merged = 0
        presets_merged = 0
        dev = self.device_info()

        # 1. 会话双向增量 LWW 合并（每条会话独立 JSON，避免冲突）
        if cfg.sync_conversations:
            cdir = root / "conversations"
            cdir.mkdir(parents=True, exist_ok=True)
            # 1a. 从 Vault 拉取更新/新增的会话
            for f in sorted(cdir.glob("*.json")):
                try:
                    bundle = json.loads(f.read_text(encoding="utf-8"))
                    res = self.store.import_conversation_bundle(bundle)
                    if res in ("inserted", "updated"):
                        pulled += 1
                except Exception:  # noqa: BLE001
                    continue
            # 1b. 将本地较新/新增的会话写入 Vault
            for conv in self.store.list_conversations(limit=5000, include_side_chats=True):
                cid = conv["id"]
                target = cdir / f"{cid}.json"
                local_upd = float(conv.get("updated_at") or 0)
                remote_upd = 0.0
                if target.is_file():
                    try:
                        prev = json.loads(target.read_text(encoding="utf-8"))
                        remote_upd = float((prev.get("conversation") or {}).get("updated_at") or 0)
                    except Exception:  # noqa: BLE001
                        remote_upd = 0.0
                if not target.is_file() or local_upd > remote_upd + 1e-6:
                    bundle = self.store.export_conversation_bundle(cid)
                    if bundle:
                        tmp = target.with_suffix(".tmp")
                        tmp.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
                        tmp.replace(target)
                        pushed += 1

        # 2. 扩展清单与启停状态双向合并
        if cfg.sync_extensions:
            ext_file = root / "extensions.json"
            if ext_file.is_file():
                try:
                    remote_ext = json.loads(ext_file.read_text(encoding="utf-8"))
                    ext_merged = self.extensions.merge_state_snapshot(remote_ext, registry=self.modes)
                except Exception:  # noqa: BLE001
                    pass
            local_ext = self.extensions.get_state_snapshot()
            local_ext["updated_at"] = time.time()
            local_ext["device"] = dev
            tmp = ext_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(local_ext, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(ext_file)

        # 3. 引擎设置同步（不包含 API Key，仅 CLI 路径 / ACP 代理配置 / 交接预算）
        if cfg.sync_engines:
            eng_file = root / "engines.json"
            local_eng = load_engine_settings(self.store)
            if eng_file.is_file():
                try:
                    remote_raw = json.loads(eng_file.read_text(encoding="utf-8"))
                    remote_eng = EngineSettings.model_validate(remote_raw.get("settings") or {})
                    # 合并 ACP 代理列表（按 id 去重）
                    by_id = {a.id: a for a in remote_eng.acp_agents}
                    for a in local_eng.acp_agents:
                        by_id[a.id] = a
                    merged_eng = local_eng.model_copy(update={"acp_agents": list(by_id.values())})
                    save_engine_settings(self.store, merged_eng)
                    local_eng = merged_eng
                except Exception:  # noqa: BLE001
                    pass
            tmp = eng_file.with_suffix(".tmp")
            tmp.write_text(
                json.dumps({"updated_at": time.time(), "device": dev, "settings": local_eng.model_dump()}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            tmp.replace(eng_file)

        # 4. 预设同步
        if cfg.sync_presets:
            pre_file = root / "presets.json"
            if pre_file.is_file():
                try:
                    remote_presets = json.loads(pre_file.read_text(encoding="utf-8")).get("presets") or []
                    existing_names = {p["name"] for p in self.store.list_presets()}
                    for p in remote_presets:
                        if isinstance(p, dict) and p.get("name") and p["name"] not in existing_names and isinstance(p.get("config"), dict):
                            self.store.put_preset(str(p["name"]), p["config"])
                            presets_merged += 1
                except Exception:  # noqa: BLE001
                    pass
            local_presets = [p for p in self.store.list_presets() if not p.get("builtin")]
            tmp = pre_file.with_suffix(".tmp")
            tmp.write_text(
                json.dumps({"updated_at": time.time(), "presets": local_presets}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            tmp.replace(pre_file)

        # 写入 Vault 元数据
        meta_file = root / "vault.json"
        meta_file.write_text(
            json.dumps(
                {"format": "phynoma-vault", "version": 1, "last_sync_at": time.time(), "last_device": dev},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        # 5. 可选 Git 自动提交推送
        git_pushed = False
        if cfg.git_auto_sync and is_git:
            _run_git(root, "add", "-A")
            rc_diff, _o, _e = _run_git(root, "diff", "--cached", "--quiet")
            if rc_diff != 0:
                _run_git(root, "commit", "-m", f"phynoma vault sync ({dev['name']})")
            rc_push, _po, perr = _run_git(root, "push")
            git_pushed = rc_push == 0
            if not git_pushed and perr:
                git_note = (git_note + "；" if git_note else "") + f"git push 提示：{perr}"

        now = time.time()
        summary = f"拉取 {pulled} / 推送 {pushed} 条会话，合并 {ext_merged} 项扩展"
        self.save_config(cfg.model_copy(update={"last_sync_at": now, "last_summary": summary}))
        return {
            "ok": True,
            "pulled_conversations": pulled,
            "pushed_conversations": pushed,
            "extensions_merged": ext_merged,
            "presets_merged": presets_merged,
            "git_pushed": git_pushed,
            "git_note": git_note,
            "synced_at": now,
            "summary": summary,
        }
