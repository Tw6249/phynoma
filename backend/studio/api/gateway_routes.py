"""内置网关管理 API（/api/gateway/*）与本地 OpenAI 兼容代理（/v1/*）。"""
from __future__ import annotations

import json
import time
from typing import Any, Literal

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from ..core import codex
from ..core.builtin_gateway import StudioGateway
from ..core.gateway import GatewayError
from ..core.gateway_config import (
    BudgetConfig,
    BudgetPeriod,
    GatewayConfig,
    GatewayMode,
    KeyAccount,
    PROVIDER_PRESETS,
    ProviderConfig,
    RoutingGroup,
    WebSearchConfig,
    budget_window,
    is_masked_or_keep,
    redact_config,
    slugify_id,
)
from ..core.magpie_import import (
    BackupError,
    BackupPassphraseRequired,
    BackupWrongPassphrase,
    apply_import,
    build_export_payload,
    build_import_preview,
    load_local_magpie,
    magpie_config_dir,
    parse_import_bytes,
)
from ..core.plugin_host import PluginHostError, PluginHostManager

router = APIRouter()


def _gw(request: Request) -> StudioGateway:
    return request.app.state.gateway


def _ph(request: Request) -> PluginHostManager:
    ph = getattr(request.app.state, "plugin_host", None)
    if ph is None:
        raise HTTPException(503, "插件宿主未初始化")
    return ph


def _sync_plugin_providers(
    gw: StudioGateway,
    ph: PluginHostManager,
    plugin_providers: list[dict[str, Any]],
    *,
    prune_missing: bool = False,
    enable_signed_in: bool = False,
) -> list[str]:
    next_cfg, synced = ph.sync_providers_into_config(
        gw.get_config(),
        plugin_providers,
        prune_missing=prune_missing,
        enable_signed_in=enable_signed_in,
    )
    gw.save_config(next_cfg)
    _sync_catalog(gw)
    return synced


def _sync_catalog(gw: StudioGateway) -> None:
    try:
        codex.write_studio_catalog(gw._build_builtin_models())
    except Exception:
        pass


def _preserve_provider_secrets(incoming: ProviderConfig, existing: ProviderConfig | None, *, clear_key: bool = False) -> ProviderConfig:
    p = incoming.model_copy(deep=True)
    if clear_key:
        p.api_key = ""
    elif existing is not None and (not p.api_key or is_masked_or_keep(p.api_key)):
        p.api_key = existing.api_key

    if existing is not None and p.extra_keys:
        prev_by_name = {k.name: k.key for k in existing.extra_keys if k.name}
        fixed: list[KeyAccount] = []
        for idx, ek in enumerate(p.extra_keys):
            ek2 = ek.model_copy(deep=True)
            if not ek2.key or is_masked_or_keep(ek2.key):
                if ek2.name in prev_by_name:
                    ek2.key = prev_by_name[ek2.name]
                elif idx < len(existing.extra_keys):
                    ek2.key = existing.extra_keys[idx].key
            fixed.append(ek2)
        p.extra_keys = fixed
    return p


async def _state_payload(gw: StudioGateway) -> dict[str, Any]:
    cfg = gw.get_config()
    snap = gw._budget_snapshot(cfg)
    usage = gw.store.gateway_usage_breakdown(snap["since"], limit=40)
    local_found = (magpie_config_dir() / "providers.json").is_file()
    ext_hello = None
    if cfg.mode == "external":
        ext_hello = await gw.hello()
    return {
        "config": redact_config(cfg),
        "presets": PROVIDER_PRESETS,
        "budget_status": snap,
        "usage": usage,
        "local_endpoint": f"{gw.local_root}/v1",
        "local_magpie_found": local_found,
        "external_hello": ext_hello,
    }


# ---------- 状态与基础设置 ----------

@router.get("/api/gateway/state")
async def gateway_state(request: Request):
    return await _state_payload(_gw(request))


class GatewaySettingsPatch(BaseModel):
    mode: GatewayMode | None = None
    external_url: str | None = None
    external_key: str | None = None
    clear_external_key: bool = False
    default_proxy: str | None = None
    web_search: WebSearchConfig | None = None
    clear_search_key: bool = False


@router.put("/api/gateway/settings")
async def update_gateway_settings(body: GatewaySettingsPatch, request: Request):
    gw = _gw(request)
    cfg = gw.get_config().model_copy(deep=True)
    if body.mode is not None:
        cfg.mode = body.mode
    if body.external_url is not None:
        cfg.external_url = body.external_url.strip()
    if body.clear_external_key:
        cfg.external_key = ""
    elif body.external_key is not None and body.external_key != "" and not is_masked_or_keep(body.external_key):
        cfg.external_key = body.external_key.strip()
    if body.default_proxy is not None:
        cfg.default_proxy = body.default_proxy.strip()
    if body.web_search is not None:
        ws = body.web_search.model_copy(deep=True)
        if body.clear_search_key:
            ws.api_key = ""
        elif not ws.api_key or is_masked_or_keep(ws.api_key):
            ws.api_key = cfg.web_search.api_key
        cfg.web_search = ws
    gw.save_config(cfg)
    _sync_catalog(gw)
    return await _state_payload(gw)


# ---------- 供应商 CRUD 与测试 ----------

class SaveProviderBody(BaseModel):
    provider: ProviderConfig
    clear_key: bool = False


@router.post("/api/gateway/providers")
async def create_provider(body: SaveProviderBody, request: Request):
    gw = _gw(request)
    cfg = gw.get_config().model_copy(deep=True)
    p = body.provider.model_copy(deep=True)
    p.id = slugify_id(p.id or p.name)
    existing = next((x for x in cfg.providers if x.id == p.id), None)
    p = _preserve_provider_secrets(p, existing, clear_key=body.clear_key)
    if existing is not None:
        cfg.providers = [p if x.id == p.id else x for x in cfg.providers]
    else:
        cfg.providers.append(p)
    gw.save_config(cfg)
    _sync_catalog(gw)
    return await _state_payload(gw)


@router.put("/api/gateway/providers/{pid}")
async def update_provider(pid: str, body: SaveProviderBody, request: Request):
    gw = _gw(request)
    cfg = gw.get_config().model_copy(deep=True)
    existing = next((x for x in cfg.providers if x.id == pid), None)
    p = body.provider.model_copy(deep=True)
    p.id = slugify_id(p.id or pid)
    p = _preserve_provider_secrets(p, existing, clear_key=body.clear_key)
    if existing is not None:
        cfg.providers = [p if x.id == pid else x for x in cfg.providers]
        # 若改了 provider id，同步更新路由组成员引用
        if p.id != pid:
            for g in cfg.groups:
                g.members = [f"{p.id}/{m.split('/', 1)[1]}" if m.startswith(f"{pid}/") else m for m in g.members]
    else:
        cfg.providers.append(p)
    gw.save_config(cfg)
    _sync_catalog(gw)
    return await _state_payload(gw)


@router.delete("/api/gateway/providers/{pid}")
async def delete_provider(pid: str, request: Request):
    gw = _gw(request)
    cfg = gw.get_config().model_copy(deep=True)
    cfg.providers = [x for x in cfg.providers if x.id != pid]
    gw.save_config(cfg)
    _sync_catalog(gw)
    return await _state_payload(gw)


class TestProviderBody(BaseModel):
    provider: ProviderConfig
    existing_id: str | None = None


@router.post("/api/gateway/providers/test")
async def test_provider_draft(body: TestProviderBody, request: Request):
    gw = _gw(request)
    cfg = gw.get_config()
    lookup_id = body.existing_id or body.provider.id
    existing = next((x for x in cfg.providers if x.id == lookup_id), None)
    p = _preserve_provider_secrets(body.provider, existing)
    return await gw.test_provider(p)


@router.post("/api/gateway/providers/{pid}/test")
async def test_provider_saved(pid: str, request: Request):
    gw = _gw(request)
    cfg = gw.get_config()
    p = next((x for x in cfg.providers if x.id == pid), None)
    if p is None:
        raise HTTPException(404, f"供应商 {pid} 不存在")
    return await gw.test_provider(p)


# ---------- 路由组 CRUD ----------

@router.post("/api/gateway/groups")
async def create_group(body: RoutingGroup, request: Request):
    gw = _gw(request)
    cfg = gw.get_config().model_copy(deep=True)
    g = body.model_copy(deep=True)
    g.id = slugify_id(g.id or g.name)
    if any(x.id == g.id for x in cfg.groups):
        cfg.groups = [g if x.id == g.id else x for x in cfg.groups]
    else:
        cfg.groups.append(g)
    gw.save_config(cfg)
    _sync_catalog(gw)
    return await _state_payload(gw)


@router.put("/api/gateway/groups/{gid}")
async def update_group(gid: str, body: RoutingGroup, request: Request):
    gw = _gw(request)
    cfg = gw.get_config().model_copy(deep=True)
    g = body.model_copy(deep=True)
    g.id = slugify_id(g.id or gid)
    if any(x.id == gid for x in cfg.groups):
        cfg.groups = [g if x.id == gid else x for x in cfg.groups]
    else:
        cfg.groups.append(g)
    gw.save_config(cfg)
    _sync_catalog(gw)
    return await _state_payload(gw)


@router.delete("/api/gateway/groups/{gid}")
async def delete_group(gid: str, request: Request):
    gw = _gw(request)
    cfg = gw.get_config().model_copy(deep=True)
    cfg.groups = [x for x in cfg.groups if x.id != gid]
    gw.save_config(cfg)
    _sync_catalog(gw)
    return await _state_payload(gw)


# ---------- 周期预算与用量 ----------

class BudgetPatch(BaseModel):
    enabled: bool = False
    period: BudgetPeriod = "week"
    cost_limit_usd: float | None = Field(default=None, ge=0)
    token_limit: int | None = Field(default=None, ge=0)


@router.get("/api/gateway/budget")
async def get_budget(request: Request):
    gw = _gw(request)
    return {"budget": gw.get_config().budget.model_dump(), "status": gw._budget_snapshot()}


@router.put("/api/gateway/budget")
async def update_budget(body: BudgetPatch, request: Request):
    gw = _gw(request)
    cfg = gw.get_config().model_copy(deep=True)
    cfg.budget = BudgetConfig(
        enabled=body.enabled,
        period=body.period,
        cost_limit_usd=body.cost_limit_usd,
        token_limit=body.token_limit,
        window_start=cfg.budget.window_start,
    )
    gw.save_config(cfg)
    return await _state_payload(gw)


@router.post("/api/gateway/budget/reset")
async def reset_budget_window(request: Request):
    gw = _gw(request)
    cfg = gw.get_config().model_copy(deep=True)
    cfg.budget.window_start = time.time()
    gw.save_config(cfg)
    return await _state_payload(gw)


@router.get("/api/gateway/usage")
async def get_usage(request: Request, period: Literal["window", "5h", "day", "week", "month", "total"] = "window"):
    gw = _gw(request)
    cfg = gw.get_config()
    if period == "window":
        since, reset_iso = budget_window(cfg.budget.period, manual_start=cfg.budget.window_start)
    else:
        since, reset_iso = budget_window(period)
    return {
        "period": cfg.budget.period if period == "window" else period,
        "since": since,
        "reset": reset_iso,
        "totals": gw.store.gateway_usage_totals(since),
        "breakdown": gw.store.gateway_usage_breakdown(since, limit=50),
    }


# ---------- Magpie 配置快速导入 / 导出 ----------

@router.get("/api/gateway/import/local")
async def detect_local(request: Request):
    info = load_local_magpie()
    ph = getattr(request.app.state, "plugin_host", None)
    local_plugins = ph.local_magpie_plugins_info() if ph else {"found": False, "plugins": [], "has_auth": False}
    if not info.get("found"):
        return {
            "found": False,
            "config_dir": info["config_dir"],
            "gateway_url": info["gateway_url"],
            "gateway_running": False,
            "local_plugins": local_plugins,
        }
    gw_running = False
    try:
        async with httpx.AsyncClient(timeout=1.5) as client:
            r = await client.get(f"{info['gateway_url']}/api/hello")
            gw_running = r.status_code == 200 and r.json().get("name") == "magpie"
    except Exception:
        gw_running = False
    return {
        "found": True,
        "config_dir": info["config_dir"],
        "gateway_url": info["gateway_url"],
        "gateway_running": gw_running,
        "preview": info["preview"],
        "local_plugins": local_plugins,
    }


class ImportOptionsBody(BaseModel):
    provider_ids: list[str] | None = None
    include_keys: bool = True
    import_groups: bool = True
    import_budget: bool = True
    import_search: bool = True
    strategy: Literal["merge", "replace"] = "merge"
    bridge_oauth: bool = False
    bridge_url: str = ""
    bridge_key: str = ""
    sync_plugins: bool = True


@router.post("/api/gateway/import/local")
async def import_from_local(body: ImportOptionsBody, request: Request):
    info = load_local_magpie()
    if not info.get("found"):
        raise HTTPException(404, f"本机未检测到 Magpie 配置目录（{info['config_dir']}）")
    gw = _gw(request)
    new_cfg, summary = apply_import(
        gw.get_config(),
        info["parsed"],
        provider_ids=body.provider_ids,
        include_keys=body.include_keys,
        import_groups=body.import_groups,
        import_budget=body.import_budget,
        import_search=body.import_search,
        strategy=body.strategy,
        bridge_oauth=body.bridge_oauth,
        bridge_url=body.bridge_url or info["gateway_url"],
        bridge_key=body.bridge_key or "magpie-multiagent-studio",
    )
    gw.save_config(new_cfg)
    if body.sync_plugins and not body.bridge_oauth:
        ph = getattr(request.app.state, "plugin_host", None)
        if ph and ph.node_binary and ph.local_magpie_plugins_info().get("found"):
            try:
                pdata = await ph.sync_magpie(copy_auth=True)
                synced = _sync_plugin_providers(gw, ph, pdata.get("providers") or [])
                summary["synced_plugins"] = pdata.get("synced") or []
                summary["synced_plugin_providers"] = synced
                summary["synced_plugin_auth"] = pdata.get("auth_copied") or []
            except Exception as exc:
                summary["plugin_sync_error"] = str(exc)
    _sync_catalog(gw)
    return {"summary": summary, "state": await _state_payload(gw)}


# ---------- 通用插件宿主管理（/api/gateway/plugins/*） ----------

def _raise_ph(err: PluginHostError):
    raise HTTPException(err.status if 400 <= err.status < 600 else 500, str(err))


@router.get("/api/gateway/plugins")
async def list_plugins(request: Request):
    ph = _ph(request)
    try:
        return await ph.list_state(auto_start=False)
    except PluginHostError as e:
        _raise_ph(e)


class PluginInstallBody(BaseModel):
    spec: str = Field(min_length=1)


@router.post("/api/gateway/plugins/install")
async def install_plugin(body: PluginInstallBody, request: Request):
    gw, ph = _gw(request), _ph(request)
    try:
        data = await ph.install(body.spec)
    except PluginHostError as e:
        _raise_ph(e)
    _sync_plugin_providers(gw, ph, data.get("providers") or [])
    return {"plugins_state": data, "gateway_state": await _state_payload(gw)}


class PluginNameBody(BaseModel):
    name: str = Field(min_length=1)


@router.post("/api/gateway/plugins/uninstall")
async def uninstall_plugin(body: PluginNameBody, request: Request):
    gw, ph = _gw(request), _ph(request)
    try:
        data = await ph.uninstall(body.name)
    except PluginHostError as e:
        _raise_ph(e)
    _sync_plugin_providers(gw, ph, data.get("providers") or [], prune_missing=True)
    return {"plugins_state": data, "gateway_state": await _state_payload(gw)}


class PluginToggleBody(BaseModel):
    name: str = Field(min_length=1)
    enabled: bool = True


@router.post("/api/gateway/plugins/toggle")
async def toggle_plugin(body: PluginToggleBody, request: Request):
    gw, ph = _gw(request), _ph(request)
    try:
        data = await ph.toggle(body.name, body.enabled)
    except PluginHostError as e:
        _raise_ph(e)
    _sync_plugin_providers(gw, ph, data.get("providers") or [], prune_missing=True)
    return {"plugins_state": data, "gateway_state": await _state_payload(gw)}


class PluginReloadBody(BaseModel):
    refresh_models: bool = False


@router.post("/api/gateway/plugins/reload")
async def reload_plugins(body: PluginReloadBody, request: Request):
    gw, ph = _gw(request), _ph(request)
    try:
        data = await ph.reload(refresh_models=body.refresh_models)
    except PluginHostError as e:
        _raise_ph(e)
    _sync_plugin_providers(gw, ph, data.get("providers") or [], prune_missing=True)
    return {"plugins_state": data, "gateway_state": await _state_payload(gw)}


class PluginSyncMagpieBody(BaseModel):
    copy_auth: bool = True


@router.post("/api/gateway/plugins/sync-magpie")
async def sync_magpie_plugins(body: PluginSyncMagpieBody, request: Request):
    gw, ph = _gw(request), _ph(request)
    try:
        data = await ph.sync_magpie(copy_auth=body.copy_auth)
    except PluginHostError as e:
        _raise_ph(e)
    synced_ids = _sync_plugin_providers(gw, ph, data.get("providers") or [])
    return {
        "synced_providers": synced_ids,
        "plugins_state": data,
        "gateway_state": await _state_payload(gw),
    }


@router.post("/api/gateway/plugins/providers/{pid}/models/refresh")
async def refresh_plugin_models(pid: str, request: Request):
    gw, ph = _gw(request), _ph(request)
    try:
        res = await ph.refresh_models(pid)
    except PluginHostError as e:
        _raise_ph(e)
    prov = res.get("provider")
    if prov:
        _sync_plugin_providers(gw, ph, [prov])
    return {"provider": prov, "gateway_state": await _state_payload(gw)}


class PluginAuthStartBody(BaseModel):
    method_index: int = 0
    inputs: dict[str, Any] = Field(default_factory=dict)


@router.post("/api/gateway/plugins/providers/{pid}/auth/start")
async def start_plugin_auth(pid: str, body: PluginAuthStartBody, request: Request):
    gw, ph = _gw(request), _ph(request)
    try:
        res = await ph.auth_start(pid, method_index=body.method_index, inputs=body.inputs)
    except PluginHostError as e:
        _raise_ph(e)
    if res.get("status") == "completed" and res.get("provider"):
        _sync_plugin_providers(gw, ph, [res["provider"]], enable_signed_in=True)
        res["gateway_state"] = await _state_payload(gw)
    return res


@router.get("/api/gateway/plugins/auth/{login_id}")
async def poll_plugin_auth(login_id: str, request: Request):
    gw, ph = _gw(request), _ph(request)
    try:
        res = await ph.auth_poll(login_id)
    except PluginHostError as e:
        _raise_ph(e)
    if res.get("status") == "completed" and res.get("provider"):
        _sync_plugin_providers(gw, ph, [res["provider"]], enable_signed_in=True)
        res["gateway_state"] = await _state_payload(gw)
    return res


class PluginAuthCodeBody(BaseModel):
    code: str = Field(min_length=1)


@router.post("/api/gateway/plugins/auth/{login_id}/submit")
async def submit_plugin_auth_code(login_id: str, body: PluginAuthCodeBody, request: Request):
    gw, ph = _gw(request), _ph(request)
    try:
        res = await ph.auth_submit(login_id, body.code)
    except PluginHostError as e:
        _raise_ph(e)
    if res.get("status") == "completed" and res.get("provider"):
        _sync_plugin_providers(gw, ph, [res["provider"]], enable_signed_in=True)
        res["gateway_state"] = await _state_payload(gw)
    return res


class PluginAuthImportBody(BaseModel):
    text: str = Field(min_length=1)


@router.post("/api/gateway/plugins/providers/{pid}/auth/import")
async def import_plugin_auth(pid: str, body: PluginAuthImportBody, request: Request):
    gw, ph = _gw(request), _ph(request)
    try:
        res = await ph.auth_import(pid, body.text)
    except PluginHostError as e:
        _raise_ph(e)
    if res.get("provider"):
        _sync_plugin_providers(gw, ph, [res["provider"]], enable_signed_in=True)
    return {**res, "gateway_state": await _state_payload(gw)}


@router.delete("/api/gateway/plugins/providers/{pid}/auth")
async def logout_plugin_auth(pid: str, request: Request):
    gw, ph = _gw(request), _ph(request)
    try:
        res = await ph.auth_logout(pid)
    except PluginHostError as e:
        _raise_ph(e)
    if res.get("provider"):
        _sync_plugin_providers(gw, ph, [res["provider"]])
    return {**res, "gateway_state": await _state_payload(gw)}


@router.post("/api/gateway/plugins/providers/{pid}/cli/install")
async def install_plugin_cli(pid: str, request: Request):
    gw, ph = _gw(request), _ph(request)
    try:
        res = await ph.cli_install(pid)
    except PluginHostError as e:
        _raise_ph(e)
    if res.get("provider"):
        _sync_plugin_providers(gw, ph, [res["provider"]])
    return {**res, "gateway_state": await _state_payload(gw)}


class PluginOptionsBody(BaseModel):
    options: dict[str, Any] = Field(default_factory=dict)


@router.put("/api/gateway/plugins/providers/{pid}/options")
async def update_plugin_options(pid: str, body: PluginOptionsBody, request: Request):
    ph = _ph(request)
    try:
        return await ph.set_options(pid, body.options)
    except PluginHostError as e:
        _raise_ph(e)


@router.get("/api/gateway/plugins/providers/{pid}/usage")
async def get_plugin_usage(pid: str, request: Request, force: bool = False):
    ph = _ph(request)
    try:
        return await ph.usage(pid, force=force)
    except PluginHostError as e:
        _raise_ph(e)


class ImportPreviewBody(BaseModel):
    content: str = Field(min_length=1)
    passphrase: str = ""


@router.post("/api/gateway/import/preview")
async def import_preview(body: ImportPreviewBody):
    try:
        parsed = parse_import_bytes(body.content.encode("utf-8"), passphrase=body.passphrase, source_label="file-import")
    except BackupPassphraseRequired as e:
        return JSONResponse({"detail": str(e), "need_passphrase": True}, status_code=401)
    except BackupWrongPassphrase as e:
        return JSONResponse({"detail": str(e), "need_passphrase": True, "wrong_passphrase": True}, status_code=400)
    except BackupError as e:
        raise HTTPException(400, str(e))
    return {"preview": build_import_preview(parsed)}


class ImportApplyBody(ImportOptionsBody):
    content: str = Field(min_length=1)
    passphrase: str = ""


@router.post("/api/gateway/import/apply")
async def import_apply(body: ImportApplyBody, request: Request):
    try:
        parsed = parse_import_bytes(body.content.encode("utf-8"), passphrase=body.passphrase, source_label="file-import")
    except BackupPassphraseRequired as e:
        return JSONResponse({"detail": str(e), "need_passphrase": True}, status_code=401)
    except BackupWrongPassphrase as e:
        return JSONResponse({"detail": str(e), "need_passphrase": True, "wrong_passphrase": True}, status_code=400)
    except BackupError as e:
        raise HTTPException(400, str(e))
    gw = _gw(request)
    new_cfg, summary = apply_import(
        gw.get_config(),
        parsed,
        provider_ids=body.provider_ids,
        include_keys=body.include_keys,
        import_groups=body.import_groups,
        import_budget=body.import_budget,
        import_search=body.import_search,
        strategy=body.strategy,
        bridge_oauth=body.bridge_oauth,
        bridge_url=body.bridge_url or "http://127.0.0.1:3425",
        bridge_key=body.bridge_key or "magpie-multiagent-studio",
    )
    gw.save_config(new_cfg)
    _sync_catalog(gw)
    return {"summary": summary, "state": await _state_payload(gw)}


class ExportBody(BaseModel):
    include_keys: bool = False
    format: Literal["studio-json", "magpie-backup"] = "studio-json"
    passphrase: str = ""


@router.post("/api/gateway/export")
async def export_config(body: ExportBody, request: Request):
    gw = _gw(request)
    try:
        raw, filename, _ = build_export_payload(
            gw.get_config(),
            include_keys=body.include_keys,
            fmt=body.format,
            passphrase=body.passphrase,
        )
    except BackupError as e:
        raise HTTPException(400, str(e))
    return {"filename": filename, "content": raw.decode("utf-8")}


# ---------- 本地 OpenAI / Magpie 兼容端点（供 Codex CLI 及本机工具调用） ----------

@router.get("/v1/models")
async def v1_models(request: Request):
    data = await _gw(request).models()
    return {"object": "list", "data": data}


@router.post("/v1/chat/completions")
async def v1_chat_completions(request: Request):
    gw = _gw(request)
    body = await request.json()
    session = request.headers.get("x-magpie-session") or request.headers.get("x-studio-session")
    if body.get("stream"):
        async def gen():
            try:
                async for chunk in gw.proxy_chat_sse(body, session):
                    yield chunk
            except GatewayError as e:
                yield f"data: {json.dumps({'error': {'message': str(e), 'status': e.status}}, ensure_ascii=False)}\n\n"
        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
    try:
        return await gw.proxy_chat_json(body, session)
    except GatewayError as e:
        raise HTTPException(e.status or 502, str(e))


@router.post("/v1/responses")
async def v1_responses(request: Request):
    gw = _gw(request)
    body = await request.json()
    session = request.headers.get("x-magpie-session") or request.headers.get("x-studio-session")
    if body.get("stream"):
        async def gen():
            try:
                async for chunk in gw.proxy_responses_sse(body, session):
                    yield chunk
            except GatewayError as e:
                yield f"event: error\ndata: {json.dumps({'type': 'error', 'error': {'message': str(e), 'status': e.status}}, ensure_ascii=False)}\n\n"
        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
    try:
        return await gw.proxy_responses_json(body, session)
    except GatewayError as e:
        raise HTTPException(e.status or 502, str(e))


@router.get("/v1/magpie/route")
async def v1_route(request: Request, session: str, after: int | None = None, wait: float | None = None):
    res = await _gw(request).route(session, after=after, wait=wait)
    return res or {"seq": 0, "route": None}


@router.get("/v1/magpie/limit")
async def v1_limit(request: Request):
    return (await _gw(request).limit()) or {"limited": False, "limits": []}


@router.get("/v1/magpie/quotas")
async def v1_quotas(request: Request):
    return await _gw(request).quotas()
