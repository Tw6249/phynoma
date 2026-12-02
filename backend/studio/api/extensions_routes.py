"""Obsidian 式可扩展插件 API（/api/extensions/*）与 Vault 多端同步 API（/api/sync/*）。"""
from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from ..core.extensions import ExtensionError, ExtensionManager
from ..core.sync import SyncConfig, SyncError, SyncManager

router = APIRouter()


def _ext(request: Request) -> ExtensionManager:
    return request.app.state.extensions


def _sync(request: Request) -> SyncManager:
    return request.app.state.sync


def _modes(request: Request):
    return request.app.state.runs.modes


# ==================== 扩展插件管理 ====================


@router.get("/api/extensions")
async def list_extensions(request: Request):
    mgr = _ext(request)
    return {
        "extensions": mgr.list_extensions(),
        "samples": mgr.list_samples(),
        "ext_dir": str(mgr.ext_dir),
    }


class ToggleExtensionBody(BaseModel):
    enabled: bool


@router.put("/api/extensions/{ext_id}")
async def toggle_extension(ext_id: str, body: ToggleExtensionBody, request: Request):
    mgr = _ext(request)
    try:
        item = mgr.set_enabled(ext_id, body.enabled, registry=_modes(request))
    except ExtensionError as e:
        raise HTTPException(400, str(e))
    return {
        "extension": item,
        "extensions": mgr.list_extensions(),
    }


class InstallExtensionBody(BaseModel):
    path: str | None = None
    manifest: dict[str, Any] | None = None
    sample_id: str | None = None


@router.post("/api/extensions/install")
async def install_extension(body: InstallExtensionBody, request: Request):
    mgr = _ext(request)
    try:
        if body.sample_id:
            item = mgr.install_sample(body.sample_id, registry=_modes(request))
        elif body.path:
            item = mgr.install_from_path(body.path, registry=_modes(request))
        elif body.manifest:
            item = mgr.install_manifest(body.manifest, registry=_modes(request))
        else:
            raise ExtensionError("请提供本地扩展路径（path）、示例 ID（sample_id）或 manifest JSON。")
    except ExtensionError as e:
        raise HTTPException(400, str(e))
    return {
        "extension": item,
        "extensions": mgr.list_extensions(),
        "samples": mgr.list_samples(),
    }


@router.delete("/api/extensions/{ext_id}")
async def uninstall_extension(ext_id: str, request: Request):
    mgr = _ext(request)
    try:
        mgr.uninstall(ext_id, registry=_modes(request))
    except ExtensionError as e:
        raise HTTPException(400, str(e))
    return {
        "ok": True,
        "extensions": mgr.list_extensions(),
        "samples": mgr.list_samples(),
    }


# ==================== Obsidian 式 Vault 多端同步 ====================


@router.get("/api/sync/status")
async def get_sync_status(request: Request):
    return await asyncio.to_thread(_sync(request).status)


@router.put("/api/sync/config")
async def put_sync_config(body: SyncConfig, request: Request):
    mgr = _sync(request)
    mgr.save_config(body)
    return await asyncio.to_thread(mgr.status)


@router.post("/api/sync/now")
async def post_sync_now(request: Request):
    mgr = _sync(request)
    try:
        res = await asyncio.to_thread(mgr.sync_now)
        return {**res, "status": await asyncio.to_thread(mgr.status)}
    except SyncError as e:
        raise HTTPException(400, str(e))


@router.get("/api/sync/export")
async def export_sync_snapshot(request: Request):
    return await asyncio.to_thread(_sync(request).export_snapshot)


class ImportSnapshotBody(BaseModel):
    snapshot: dict[str, Any]


@router.post("/api/sync/import")
async def import_sync_snapshot(body: ImportSnapshotBody, request: Request):
    mgr = _sync(request)
    try:
        res = await asyncio.to_thread(mgr.import_snapshot, body.snapshot)
        return {**res, "status": await asyncio.to_thread(mgr.status)}
    except SyncError as e:
        raise HTTPException(400, str(e))
