"""FastAPI 服务：python -m studio.api.server [--port 8765]

只监听 127.0.0.1。存在 frontend/dist 时同时托管前端页面。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import mimetypes
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ..core import codex
from ..core.builtin_gateway import StudioGateway
from ..core.contracts import ExecutionSpec, ExperimentPlan, Lineup, RoleConfig, RunConfig
from ..core.engines import claude as claude_engine
from ..core.engines.registry import (
    EngineSettings,
    list_engines,
    load_engine_settings,
    save_engine_settings,
)
from ..core.extensions import ExtensionManager
from ..core.magpie_import import magpie_config_dir
from ..core.plugin_host import PluginHostManager
from ..core.policy import CommandPolicy, DEFAULT_ALLOW_PREFIXES
from ..core.sync import SyncManager
from ..store.db import Store
from ..workspace.fs import ConflictError, PathError, Workspace, browse, workspace_id
from ..workspace.project_config import load_project_config
from ..workspace.worktree import create_worktree, list_worktrees, remove_worktree, worktree_info
from .extensions_routes import router as extensions_router
from .gateway_routes import router as gateway_router
from .git_routes import router as git_router
from .remote import RemoteAccessManager, is_local_host, router as remote_router
from .runs import RunManager
from .terminal import TerminalManager

ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = Path(os.getenv("STUDIO_DATA", ROOT / "data"))
DIST = Path(os.getenv("STUDIO_FRONTEND_DIST", ROOT / "frontend" / "dist"))

# Windows 注册表里的 MIME 映射经常是错的（.js → text/plain），预览 HTML 时会导致脚本不执行
for _ext, _type in {".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css",
                    ".svg": "image/svg+xml", ".json": "application/json", ".wasm": "application/wasm",
                    ".md": "text/markdown; charset=utf-8", ".webp": "image/webp"}.items():
    mimetypes.add_type(_type, _ext)
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "testserver"}
API_VERSION = 2          # 前端据此判断后端是不是旧进程
BACKEND_DIR = Path(__file__).resolve().parents[2]
STARTED_AT = time.time()


def code_mtime() -> float:
    """后端代码与提示词的最新修改时间。比进程启动时间新 → 运行中的是旧代码，需要重启。"""
    newest = 0.0
    for pattern in ("studio/**/*.py", "prompts/*.md"):
        for f in BACKEND_DIR.glob(pattern):
            try:
                newest = max(newest, f.stat().st_mtime)
            except OSError:
                pass
    return newest
# 预览页一律放进沙箱（不透明源），即使被顶层打开或嵌进没加 sandbox 的 iframe，也调不了本地接口
PREVIEW_CSP = "sandbox allow-scripts allow-forms allow-popups allow-modals allow-downloads"

BUILTIN_PRESETS: dict[str, RunConfig] = {
    "科研探索": RunConfig(mode="research", max_rounds=3, pass_score=8, require_approval=True),
    "多轮讨论": RunConfig(mode="discuss", max_rounds=3, pass_score=9),
    "标准协作": RunConfig(),
    "深度辩论": RunConfig(max_rounds=3, pass_score=8, verify=True, lineup=Lineup(
        explorer=RoleConfig(model="group/explorer", effort="high", temperature=0.9),
        critic=RoleConfig(model="group/critic", effort="high"),
        converger=RoleConfig(model="group/critic", effort="medium"))),
    "审批后执行": RunConfig(require_approval=True),
    "极速直答": RunConfig(mode="direct"),
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    store = Store(DATA_DIR / "studio.db")
    for name, cfg in BUILTIN_PRESETS.items():
        store.put_preset(name, cfg.model_dump(), builtin=True)
    port = int(os.getenv("STUDIO_PORT", 8765))
    listening_host = os.getenv("STUDIO_HOST", "127.0.0.1")
    plugin_host = PluginHostManager(DATA_DIR)
    gateway = StudioGateway(store, local_root=f"http://127.0.0.1:{port}", plugin_host=plugin_host)
    reconciled_cfg, disabled_unauth = plugin_host.reconcile_config_auth(gateway.get_config())
    if disabled_unauth:
        gateway.save_config(reconciled_cfg)
    try:
        codex.write_studio_catalog(gateway._build_builtin_models())
    except Exception:
        pass
    manager = RunManager(store, gateway, DATA_DIR / "snapshots")  # type: ignore[arg-type]
    manager.recover()
    extensions = ExtensionManager(DATA_DIR)
    extensions.sync_registry(manager.modes)
    sync_mgr = SyncManager(store, extensions, manager.modes)
    app.state.store, app.state.gateway, app.state.runs, app.state.plugin_host = store, gateway, manager, plugin_host
    app.state.extensions = extensions
    app.state.sync = sync_mgr
    app.state.terminals = TerminalManager()
    app.state.remote = RemoteAccessManager(store, listening_host=listening_host, port=port)

    warm_task: asyncio.Task | None = None
    if plugin_host.has_installed_plugins() and plugin_host.node_binary:
        async def _warm_plugins():
            try:
                data = await plugin_host.list_state(auto_start=True)
                provs = data.get("providers") or []
                if provs:
                    next_cfg, changed = plugin_host.sync_providers_into_config(gateway.get_config(), provs)
                    if changed:
                        gateway.save_config(next_cfg)
                        codex.write_studio_catalog(gateway._build_builtin_models())
            except Exception as exc:
                logging.getLogger(__name__).warning("插件宿主预热失败：%s", exc)

        warm_task = asyncio.create_task(_warm_plugins())

    yield
    if warm_task and not warm_task.done():
        warm_task.cancel()
    await manager.shutdown()
    await gateway.aclose()
    await plugin_host.aclose()


app = FastAPI(title="Phynoma", lifespan=lifespan)
app.include_router(gateway_router)
app.include_router(git_router)
app.include_router(remote_router)
app.include_router(extensions_router)
# 刻意不开 CORS：开发时前端经 Vite 代理访问（浏览器看来是同源），生产时由本服务托管。
# 一旦允许某个源跨域携带 X-Studio-Client，那个源上的任何页面（例如你自己在 5173 端口跑的项目）都能让本服务执行命令。


@app.middleware("http")
async def local_only(request: Request, call_next):
    """安全边界中间件：
    - 默认仅接受本机 Host（127.0.0.1 / localhost），防 DNS rebinding；
    - 仅当用户显式开启「局域网 / Tailscale 远程访问模式」时，允许远程 Host 访问前端页面与配对兑换，
      其他 API / 预览请求必须携带已签发的 HttpOnly 远程会话 Cookie 或 Bearer Token；
    - 所有非 GET 请求一律强制校验 X-Studio-Client（或本地 /v1/ Bearer）防跨站。"""
    local = is_local_host(request.headers.get("host"))
    path = request.url.path
    if not local:
        remote_mgr: RemoteAccessManager | None = getattr(request.app.state, "remote", None)
        if not remote_mgr or not remote_mgr.settings().enabled:
            return JSONResponse({"detail": "只接受本机请求"}, status_code=403)
        # 远程模式下：允许 SPA 静态页与配对兑换接口，其余 /api/* 与 /preview/* 严格鉴权
        is_public_remote = (
            path == "/api/remote/redeem"
            or (request.method in ("GET", "HEAD") and not path.startswith(("/api/", "/v1/", "/preview/")))
        )
        if not is_public_remote:
            sess = remote_mgr.authenticate(request)
            if sess is None:
                return JSONResponse(
                    {"detail": "需要远程配对授权，请在主机生成配对链接访问", "code": "remote_auth_required"},
                    status_code=401,
                )
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        is_v1 = path.startswith("/v1/")
        gw_obj = getattr(request.app.state, "gateway", None)
        auth = request.headers.get("authorization") or ""
        valid_local_bearer = bool(local and is_v1 and gw_obj and auth == f"Bearer {gw_obj.local_token}")
        if request.headers.get("x-studio-client") != "1" and not valid_local_bearer:
            return JSONResponse({"detail": "缺少 X-Studio-Client 请求头"}, status_code=403)
    return await call_next(request)


def S(request: Request) -> Store:
    return request.app.state.store


def G(request: Request) -> StudioGateway:
    return request.app.state.gateway


def R(request: Request) -> RunManager:
    return request.app.state.runs


def T(request: Request) -> TerminalManager:
    return request.app.state.terminals


def _run_public(run: dict) -> dict:
    return {k: v for k, v in run.items() if k not in ("draft", "verdict")}


def _ws_obj(path: str | None) -> dict | None:
    if not path:
        return None
    p = Path(path)
    wt = worktree_info(p) if p.is_dir() else {"is_git": False, "is_worktree": False, "branch": None}
    return {"id": workspace_id(path), "path": path, "name": p.name or path, **wt}


def _conv_public(conv: dict) -> dict:
    return {**conv, "workspace": _ws_obj(conv.get("workspace"))}


def WS(request: Request, ws_id: str) -> Workspace:
    """按 id 找已登记的工作区；未登记的路径一律不开放。"""
    for path in S(request).workspaces():
        if workspace_id(path) == ws_id:
            try:
                return Workspace(path)
            except PathError:
                raise HTTPException(410, f"工作区文件夹已不存在：{path}")
    raise HTTPException(404, "工作区未登记")


# ---------- Magpie ----------

@app.get("/api/health")
async def health(request: Request):
    gw = G(request)
    hello = await gw.hello()
    limit = await gw.limit() if hello else None
    key_limit = None
    if limit and limit.get("limited"):
        lim = (limit.get("limits") or [limit.get("limit")])[0] or {}
        key_limit = {"period": lim.get("period"), "cost": lim.get("cost"), "cost_limit": lim.get("costLimit"),
                     "reset": lim.get("reset"), "spent": lim.get("spent")}
    cfg = gw.get_config()
    enabled_providers = sum(1 for p in cfg.providers if p.enabled)
    ph = getattr(request.app.state, "plugin_host", None)
    eng_settings = load_engine_settings(S(request))
    engines_info = list_engines(eng_settings)
    remote_mgr: RemoteAccessManager | None = getattr(request.app.state, "remote", None)
    ext_mgr: ExtensionManager | None = getattr(request.app.state, "extensions", None)
    return {"ok": True, "magpie": hello, "gateway": gw.root, "gateway_mode": gw.mode,
            "providers_count": enabled_providers, "groups_count": len(cfg.groups),
            "local_magpie_detected": (magpie_config_dir() / "providers.json").is_file(),
            "local_magpie_plugins_detected": bool(ph and ph.local_magpie_plugins_info().get("found")),
            "plugin": gw.plugin_connected, "key_source": gw.key_source, "key_limit": key_limit,
            "api_version": API_VERSION, "started_at": STARTED_AT, "stale": code_mtime() > STARTED_AT + 1,
            "pid": os.getpid(), "codex": codex.available(),
            "claude": claude_engine.available(eng_settings.claude_binary or None),
            "engines": engines_info,
            "extensions_enabled": sorted(ext_mgr.enabled_ids()) if ext_mgr else [],
            "remote_enabled": bool(remote_mgr and remote_mgr.settings().enabled),
            "listening_host": remote_mgr.listening_host if remote_mgr else "127.0.0.1"}


@app.get("/api/engines")
async def get_engines(request: Request):
    cfg = load_engine_settings(S(request))
    return {"engines": list_engines(cfg), "settings": cfg.model_dump()}


@app.get("/api/settings/engines")
async def get_engine_settings(request: Request):
    cfg = load_engine_settings(S(request))
    return {"settings": cfg.model_dump(), "engines": list_engines(cfg)}


@app.put("/api/settings/engines")
async def put_engine_settings(body: EngineSettings, request: Request):
    saved = save_engine_settings(S(request), body)
    return {"settings": saved, "engines": list_engines(body)}


@app.get("/api/models")
async def models(request: Request, refresh: bool = False):
    try:
        data = await G(request).models(refresh=refresh)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"无法读取模型目录：{e}")
    out = []
    for m in data:
        mid = m["id"]
        mods = (m.get("modalities") or {}).get("input") or []
        out.append({
            "id": mid, "name": m.get("display_name") or mid, "provider": m.get("owned_by"),
            "is_group": mid.startswith(("group/", "auto/")),
            "context": m.get("context_window"), "output": m.get("max_output_tokens"),
            "efforts": m.get("reasoning_levels") or [], "images": "image" in mods,
            "pricing": m.get("pricing"),
        })
    return {"models": out}


@app.get("/api/quotas")
async def quotas(request: Request):
    try:
        return await G(request).quotas()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"无法读取额度：{e}")


# ---------- 预设 ----------

@app.get("/api/defaults")
async def defaults(request: Request):
    gw = G(request)
    cfg_gw = gw.get_config()
    enabled_providers = sum(1 for p in cfg_gw.providers if p.enabled)
    eng_settings = load_engine_settings(S(request))
    default_engine: Literal["builtin", "codex", "claude", "acp"] = "builtin"
    if enabled_providers == 0:
        if claude_engine.available(eng_settings.claude_binary or None):
            default_engine = "claude"
        elif codex.available():
            default_engine = "codex"
    return RunConfig(mode="direct", engine=default_engine).model_dump()


@app.get("/api/modes")
async def list_modes(request: Request, enabled_only: bool = False):
    ext_mgr: ExtensionManager | None = getattr(request.app.state, "extensions", None)
    ownership = ext_mgr.mode_ownership() if ext_mgr else {}
    out = []
    for spec in R(request).modes.list_specs():
        d = spec.model_dump()
        if spec.id in ownership:
            ext_id, is_on = ownership[spec.id]
            d["extension_id"] = ext_id
            d["enabled"] = is_on
        else:
            d["extension_id"] = None
            d["enabled"] = True
        if enabled_only and not d["enabled"]:
            continue
        out.append(d)
    return {"modes": out}


@app.get("/api/presets")
async def presets(request: Request):
    return {"presets": S(request).list_presets()}


class PresetBody(BaseModel):
    config: RunConfig


@app.put("/api/presets/{name}")
async def put_preset(name: str, body: PresetBody, request: Request):
    if name in BUILTIN_PRESETS:
        raise HTTPException(400, "内置预设不能覆盖，请换个名字")
    S(request).put_preset(name, body.config.model_dump())
    return {"ok": True}


@app.delete("/api/presets/{name}")
async def delete_preset(name: str, request: Request):
    S(request).delete_preset(name)
    return {"ok": True}


# ---------- 会话 ----------

@app.get("/api/conversations")
async def conversations(request: Request, include_archived: bool = True):
    rows = S(request).list_conversations()
    if not include_archived:
        rows = [c for c in rows if (c.get("lifecycle_state") or "active") != "archived"]
    return {"conversations": [_conv_public(c) for c in rows]}


@app.get("/api/conversations/search")
async def search_conversations(request: Request, q: str = "", include_archived: bool = False, limit: int = 30):
    rows = S(request).search_conversations(q, include_archived=include_archived, limit=max(1, min(limit, 100)))
    return {"conversations": [_conv_public(c) for c in rows]}


class NewConversation(BaseModel):
    title: str = "新会话"
    workspace: str | None = None     # 工作区 id


@app.post("/api/conversations")
async def create_conversation(body: NewConversation, request: Request):
    path = str(WS(request, body.workspace).root) if body.workspace else None
    if path:
        S(request).touch_workspace(path)
    return _conv_public(S(request).create_conversation(body.title, path))


@app.get("/api/conversations/{cid}")
async def get_conversation(cid: str, request: Request, include_events: bool = False):
    conv = S(request).get_conversation(cid)
    if not conv:
        raise HTTPException(404, "会话不存在")
    runs = S(request).runs_of(cid)
    out: dict = {
        "conversation": _conv_public(conv),
        "runs": [_run_public(r) for r in runs],
        "queue": S(request).list_queue(cid),
        "side_chats": [_conv_public(sc) for sc in S(request).list_side_chats(cid)],
    }
    if include_events and runs:
        out["events_by_run"] = S(request).events_for_runs([r["id"] for r in runs], compact=True)
    elif include_events:
        out["events_by_run"] = {}
    return out


class PatchConversation(BaseModel):
    title: str | None = Field(default=None, min_length=1)
    workspace: str | None = None     # 工作区 id；"" 表示解除绑定
    pinned: bool | None = None
    lifecycle_state: Literal["active", "settled", "snoozed", "archived"] | None = None
    snooze_until: float | None = None
    goal_text: str | None = None
    goal_status: Literal["active", "paused", "completed", ""] | None = None


@app.patch("/api/conversations/{cid}")
async def patch_conversation(cid: str, body: PatchConversation, request: Request):
    store = S(request)
    conv = store.get_conversation(cid)
    if not conv:
        raise HTTPException(404, "会话不存在")
    if body.title is not None:
        store.rename_conversation(cid, body.title)
    if body.workspace is not None:
        path = str(WS(request, body.workspace).root) if body.workspace else None
        store.set_conversation_workspace(cid, path)
        if path:
            store.touch_workspace(path)
    if body.pinned is not None:
        store.set_conversation_pinned(cid, body.pinned)
    settle_stopped: list[str] = []
    settle_scripts: list[str] = []
    if body.lifecycle_state is not None:
        store.set_conversation_lifecycle(cid, body.lifecycle_state, snooze_until=body.snooze_until)
        if body.lifecycle_state == "settled":
            ws_path = conv.get("workspace")
            ws_id_str = workspace_id(ws_path) if ws_path else None
            settle_stopped = T(request).stop_for_settle(workspace_id=ws_id_str, conversation_id=cid)
            # 若该会话绑定了独立 Worktree，触发 phynoma.json / t3.json 中声明的 runOnSettle 清理脚本
            if ws_path:
                try:
                    w = Workspace(ws_path)
                    if worktree_info(w.root).get("is_worktree"):
                        pcfg = load_project_config(w.root)
                        for sc in pcfg.scripts:
                            if sc.runOnSettle:
                                tid = T(request).start(
                                    w, sc.command,
                                    workspace_id=ws_id_str or "",
                                    conversation_id=cid,
                                    script_id=sc.id,
                                    script_name=sc.name,
                                )
                                settle_scripts.append(tid)
                except (PathError, OSError):
                    pass
    if body.goal_text is not None or body.goal_status is not None:
        next_text = body.goal_text if body.goal_text is not None else conv.get("goal_text")
        if body.goal_status == "":
            store.set_conversation_goal(cid, None, None)
        else:
            next_status = body.goal_status if body.goal_status is not None else (conv.get("goal_status") or ("active" if next_text else None))
            store.set_conversation_goal(cid, next_text or None, next_status if next_text else None)
    updated = store.get_conversation(cid)
    return {
        "ok": True,
        "conversation": _conv_public(updated) if updated else None,
        "stopped_terminals": settle_stopped,
        "settle_scripts": settle_scripts,
    }


@app.post("/api/conversations/{cid}/generate-title")
async def generate_conversation_title(cid: str, request: Request):
    """用模型为会话生成精炼标题（4-18 字）。"""
    store = S(request)
    conv = store.get_conversation(cid)
    if not conv:
        raise HTTPException(404, "会话不存在")
    runs = store.runs_of(cid)
    if not runs:
        return {"title": conv["title"]}
    snippet_lines = []
    for r in runs[:3]:
        snippet_lines.append(f"用户：{str(r.get('message') or '')[:400]}")
        if r.get("final_output"):
            snippet_lines.append(f"回复：{str(r.get('final_output') or '')[:400]}")
    gw = G(request)
    model = ""
    try:
        ms = await gw.models()
        if ms:
            model = ms[0]["id"]
    except Exception:
        model = ""
    if not model:
        model = "group/executor"
    try:
        res = await gw.complete(
            model,
            [
                {
                    "role": "system",
                    "content": "为下面的编程/研究对话生成一个极简精准的标题（中文不超过 18 字，英文不超过 6 个词；不要引号、标点或前缀）。只输出标题本身。",
                },
                {"role": "user", "content": "\n".join(snippet_lines)},
            ],
            max_tokens=40,
        )
        raw_title = (res.content or "").strip().splitlines()[0].strip(" \"'《》「」`")
        title = raw_title[:40] if raw_title else conv["title"]
    except Exception:
        title = str(runs[0].get("message") or conv["title"]).strip().splitlines()[0][:36]
    store.rename_conversation(cid, title)
    return {"title": title}


class CreateSideChatBody(BaseModel):
    title: str | None = None
    question: str | None = None
    config: RunConfig | None = None


@app.get("/api/conversations/{cid}/side-chats")
async def list_side_chats(cid: str, request: Request):
    if not S(request).get_conversation(cid):
        raise HTTPException(404, "会话不存在")
    return {"side_chats": [_conv_public(c) for c in S(request).list_side_chats(cid)]}


@app.post("/api/conversations/{cid}/side-chats")
async def create_side_chat(cid: str, body: CreateSideChatBody, request: Request):
    """在当前会话下开启一个侧边提问（Side Chat），继承工作区并以只读快照共享主线程上下文。"""
    store = S(request)
    parent = store.get_conversation(cid)
    if not parent:
        raise HTTPException(404, "主会话不存在")
    title = (body.title or (body.question.strip().splitlines()[0][:36] if body.question else "侧边提问")).strip() or "侧边提问"
    sc = store.create_conversation(title, parent.get("workspace"), side_parent_id=cid)
    run_id = None
    if body.question and body.question.strip():
        cfg = body.config or RunConfig(mode="direct")
        run = R(request).start(sc["id"], body.question.strip(), cfg)
        run_id = run["id"]
    return {"side_chat": _conv_public(sc), "run_id": run_id}


# ---------- 消息队列（Prompt Queue） ----------

class EnqueueBody(BaseModel):
    message: str = Field(min_length=1)
    config: RunConfig = RunConfig()
    attachments: list[str] = []
    images: list[dict] = []


@app.get("/api/conversations/{cid}/queue")
async def list_queue(cid: str, request: Request):
    if not S(request).get_conversation(cid):
        raise HTTPException(404, "会话不存在")
    return {"queue": S(request).list_queue(cid)}


@app.post("/api/conversations/{cid}/queue")
async def enqueue_message(cid: str, body: EnqueueBody, request: Request):
    store = S(request)
    conv = store.get_conversation(cid)
    if not conv:
        raise HTTPException(404, "会话不存在")
    if (conv.get("lifecycle_state") or "active") == "archived":
        raise HTTPException(409, "该会话已归档，请先取消归档后再加入队列")
    attachments: list[str] = []
    if body.attachments:
        if not conv.get("workspace"):
            raise HTTPException(400, "会话没有绑定工作区，不能引用文件")
        ws = Workspace(conv["workspace"])
        try:
            attachments = list(dict.fromkeys(ws.rel(ws.resolve(p)) for p in body.attachments))[:20]
        except PathError as e:
            raise HTTPException(400, str(e))
    images = [img for img in body.images[:6] if isinstance(img, dict) and (img.get("data_url") or img.get("url"))]
    item = store.enqueue_message(cid, body.message, body.config.model_dump(), attachments, images)
    return {"item": item, "queue": store.list_queue(cid)}


class UpdateQueueBody(BaseModel):
    message: str = Field(min_length=1)


@app.patch("/api/conversations/{cid}/queue/{qid}")
async def update_queue_item(cid: str, qid: str, body: UpdateQueueBody, request: Request):
    store = S(request)
    item = store.get_queued_message(qid)
    if not item or item["conversation_id"] != cid:
        raise HTTPException(404, "队列消息不存在")
    updated = store.update_queued_message(qid, message=body.message)
    return {"item": updated, "queue": store.list_queue(cid)}


@app.delete("/api/conversations/{cid}/queue/{qid}")
async def delete_queue_item(cid: str, qid: str, request: Request):
    store = S(request)
    item = store.get_queued_message(qid)
    if not item or item["conversation_id"] != cid:
        raise HTTPException(404, "队列消息不存在")
    store.delete_queued_message(qid)
    return {"ok": True, "queue": store.list_queue(cid)}


@app.post("/api/conversations/{cid}/queue/{qid}/steer")
async def steer_queued_item(cid: str, qid: str, request: Request):
    """立即插话发送某条排队消息：运行中则作为 Steer 注入，空闲则直接启动运行。"""
    store = S(request)
    item = store.get_queued_message(qid)
    if not item or item["conversation_id"] != cid:
        raise HTTPException(404, "队列消息不存在")
    mgr = R(request)
    active_rid = mgr.active_run_of(cid)
    store.delete_queued_message(qid)
    if active_rid:
        mgr.steer(active_rid, item["message"])
        return {"action": "steered", "run_id": active_rid, "queue": store.list_queue(cid)}
    cfg = RunConfig.model_validate(item["config"])
    run = mgr.start(cid, item["message"], cfg, item.get("attachments") or [], images=item.get("images") or [])
    return {"action": "started", "run_id": run["id"], "queue": store.list_queue(cid)}


@app.post("/api/conversations/{cid}/queue/resume")
async def resume_queue(cid: str, request: Request):
    if not S(request).get_conversation(cid):
        raise HTTPException(404, "会话不存在")
    run = R(request).drain_next_queued(cid)
    return {"started": bool(run), "run_id": run["id"] if run else None, "queue": S(request).list_queue(cid)}


@app.delete("/api/conversations/{cid}")
async def delete_conversation(cid: str, request: Request):
    for run in S(request).runs_of(cid):
        if R(request).active(run["id"]):
            await R(request).cancel(run["id"])
    S(request).delete_conversation(cid)
    return {"ok": True}


class RewindBody(BaseModel):
    run_id: str = Field(min_length=1)


@app.post("/api/conversations/{cid}/rewind")
async def rewind_conversation(cid: str, body: RewindBody, request: Request):
    if not S(request).get_conversation(cid):
        raise HTTPException(404, "会话不存在")
    try:
        return R(request).rewind(cid, body.run_id)
    except KeyError:
        raise HTTPException(404, "找不到指定的运行轮次")
    except ValueError as e:
        raise HTTPException(409, str(e))


class ForkBody(BaseModel):
    run_id: str = Field(min_length=1)
    include_run: bool = True
    create_worktree: bool = False
    worktree_name: str | None = None


@app.post("/api/conversations/{cid}/fork")
async def fork_conversation(cid: str, body: ForkBody, request: Request):
    store = S(request)
    src = store.get_conversation(cid)
    if not src:
        raise HTTPException(404, "会话不存在")
    target_ws: str | None = None
    branch: str | None = None
    if body.create_worktree:
        if not src.get("workspace"):
            raise HTTPException(400, "当前会话未绑定 Git 工作区，无法创建隔离 Worktree 分支")
        try:
            ws = Workspace(src["workspace"])
            wt = create_worktree(ws.root, DATA_DIR / "worktrees", name=body.worktree_name)
        except PathError as e:
            raise HTTPException(400, str(e))
        except RuntimeError as e:
            raise HTTPException(500, str(e))
        target_ws = wt["path"]
        branch = wt["branch"]
        store.touch_workspace(target_ws)
    try:
        res = R(request).fork(
            cid,
            body.run_id,
            include_run=body.include_run,
            workspace=target_ws,
            title=f"{src['title']} ({branch})" if branch else None,
        )
    except KeyError:
        raise HTTPException(404, "找不到指定的运行轮次")
    return {
        "conversation": _conv_public(res["conversation"]),
        "copied_runs": res["copied_runs"],
        "seed_message": res["seed_message"],
        "branch": branch,
    }


# ---------- 运行 ----------

class StartRun(BaseModel):
    message: str = Field(min_length=1)
    config: RunConfig = RunConfig()
    attachments: list[str] = []
    images: list[dict] = []


@app.post("/api/conversations/{cid}/runs")
async def start_run(cid: str, body: StartRun, request: Request):
    store = S(request)
    conv = store.get_conversation(cid)
    if not conv:
        raise HTTPException(404, "会话不存在")
    attachments: list[str] = []
    if body.attachments:
        if not conv.get("workspace"):
            raise HTTPException(400, "会话没有绑定工作区，不能引用文件")
        ws = Workspace(conv["workspace"])
        try:
            attachments = list(dict.fromkeys(ws.rel(ws.resolve(p)) for p in body.attachments))[:20]
        except PathError as e:
            raise HTTPException(400, str(e))
    images = [img for img in body.images[:6] if isinstance(img, dict) and (img.get("data_url") or img.get("url"))]
    if not store.runs_of(cid) and conv["title"] == "新会话":
        store.rename_conversation(cid, body.message.strip().splitlines()[0][:40])
    try:
        run = R(request).start(cid, body.message, body.config, attachments, images=images)
    except KeyError as e:
        raise HTTPException(400, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"run_id": run["id"]}


@app.get("/api/runs/{rid}")
async def get_run(rid: str, request: Request, events: bool = True, compact: bool = True):
    run = S(request).get_run(rid)
    if not run:
        raise HTTPException(404, "运行不存在")
    out = {"run": _run_public(run), "active": R(request).active(rid)}
    if events:
        out["events"] = S(request).events(rid, compact=compact)
    return out


@app.get("/api/runs/{rid}/events")
async def run_events(rid: str, request: Request, after: int = 0):
    if not S(request).get_run(rid):
        raise HTTPException(404, "运行不存在")
    last_id = request.headers.get("last-event-id")
    if last_id and last_id.isdigit():
        after = max(after, int(last_id))

    async def gen():
        yield "retry: 2000\n\n"
        async for e in R(request).stream(rid, after):
            if await request.is_disconnected():
                return
            if e is None:
                yield ": keepalive\n\n"
                continue
            payload = json.dumps({"seq": e["seq"], "data": e["data"], "ts": e["ts"]}, ensure_ascii=False)
            yield f"id: {e['seq']}\nevent: {e['type']}\ndata: {payload}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class Approve(BaseModel):
    spec: ExecutionSpec | None = None
    experiment_plan: ExperimentPlan | None = None
    record_only: bool = False
    artifact: dict[str, Any] | None = None
    action: str | None = None


@app.post("/api/runs/{rid}/approve")
async def approve(rid: str, body: Approve, request: Request):
    try:
        R(request).approve(
            rid,
            body.spec,
            experiment_plan=body.experiment_plan,
            record_only=body.record_only,
            artifact=body.artifact,
            action=body.action,
        )
    except KeyError:
        raise HTTPException(404, "运行不存在")
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}


class Revise(BaseModel):
    comment: str = Field(min_length=1)


@app.post("/api/runs/{rid}/revise")
async def revise(rid: str, body: Revise, request: Request):
    try:
        R(request).revise(rid, body.comment)
    except KeyError:
        raise HTTPException(404, "运行不存在")
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}


@app.post("/api/runs/{rid}/cancel")
async def cancel(rid: str, request: Request):
    try:
        await R(request).cancel(rid)
    except KeyError:
        raise HTTPException(404, "运行不存在")
    return {"ok": True}


class Decision(BaseModel):
    decision: str


@app.post("/api/runs/{rid}/approvals/{aid}")
async def decide_approval(rid: str, aid: str, body: Decision, request: Request):
    try:
        R(request).resolve_approval(rid, aid, body.decision)
    except KeyError:
        raise HTTPException(404, "审批不存在或已处理")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


class SteerBody(BaseModel):
    message: str = Field(min_length=1)


@app.post("/api/runs/{rid}/steer")
async def steer_run(rid: str, body: SteerBody, request: Request):
    if not S(request).get_run(rid):
        raise HTTPException(404, "运行不存在")
    try:
        R(request).steer(rid, body.message)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}


# ---------- 科研假设账本（Hypothesis Ledger） ----------

HypothesisStatus = Literal["proposed", "supported", "falsified", "inconclusive"]


def _hypothesis_scope(request: Request, workspace: str | None, conversation_id: str | None) -> str:
    if workspace:
        return str(WS(request, workspace).root)
    if conversation_id:
        conv = S(request).get_conversation(conversation_id)
        if conv and conv.get("workspace"):
            try:
                return str(Path(conv["workspace"]).resolve())
            except OSError:
                return str(conv["workspace"])
        return conversation_id
    raise HTTPException(400, "请提供 workspace 或 conversation_id")


@app.get("/api/hypotheses")
async def list_hypotheses(
    request: Request,
    workspace: str | None = None,
    conversation_id: str | None = None,
    limit: int = 50,
):
    scope = _hypothesis_scope(request, workspace, conversation_id)
    items = S(request).list_hypotheses(scope, limit=max(1, min(limit, 200)))
    return {"hypotheses": items, "scope_key": scope}


class CreateHypothesisBody(BaseModel):
    workspace: str | None = None
    conversation_id: str = ""
    title: str = Field(min_length=1, max_length=120)
    claim: str = Field(min_length=1)
    prediction: str = ""
    baseline: str = ""
    falsification_criteria: list[str] = []
    status: HypothesisStatus = "proposed"
    confidence: int = Field(default=0, ge=0, le=10)
    evidence: list[str] = []
    counterexamples: list[str] = []
    confounds: list[str] = []
    lesson_learned: str = ""
    next_hypotheses: list[str] = []


@app.post("/api/hypotheses")
async def create_hypothesis(body: CreateHypothesisBody, request: Request):
    scope = _hypothesis_scope(request, body.workspace, body.conversation_id or None)
    hyp = S(request).create_hypothesis(
        scope,
        body.conversation_id or scope,
        title=body.title.strip(),
        claim=body.claim.strip(),
        prediction=body.prediction.strip(),
        baseline=body.baseline.strip(),
        falsification_criteria=[x.strip() for x in body.falsification_criteria if x.strip()],
        status=body.status,
        confidence=body.confidence,
        evidence=[x.strip() for x in body.evidence if x.strip()],
        counterexamples=[x.strip() for x in body.counterexamples if x.strip()],
        confounds=[x.strip() for x in body.confounds if x.strip()],
        lesson_learned=body.lesson_learned.strip(),
        next_hypotheses=[x.strip() for x in body.next_hypotheses if x.strip()],
    )
    return {"hypothesis": hyp}


class UpdateHypothesisBody(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    claim: str | None = Field(default=None, min_length=1)
    prediction: str | None = None
    baseline: str | None = None
    falsification_criteria: list[str] | None = None
    status: HypothesisStatus | None = None
    confidence: int | None = Field(default=None, ge=0, le=10)
    evidence: list[str] | None = None
    counterexamples: list[str] | None = None
    confounds: list[str] | None = None
    lesson_learned: str | None = None
    next_hypotheses: list[str] | None = None


@app.patch("/api/hypotheses/{hid}")
async def update_hypothesis(hid: str, body: UpdateHypothesisBody, request: Request):
    store = S(request)
    if not store.get_hypothesis(hid):
        raise HTTPException(404, "假设记录不存在")
    fields = body.model_dump(exclude_none=True)
    hyp = store.update_hypothesis(hid, **fields)
    return {"hypothesis": hyp}


@app.delete("/api/hypotheses/{hid}")
async def delete_hypothesis(hid: str, request: Request):
    store = S(request)
    if not store.get_hypothesis(hid):
        raise HTTPException(404, "假设记录不存在")
    store.delete_hypothesis(hid)
    return {"ok": True}


# ---------- 通用模式记录（供扩展模式读写持久化结构化状态） ----------

@app.get("/api/mode-records")
async def list_mode_records(
    request: Request,
    namespace: str,
    workspace: str | None = None,
    conversation_id: str | None = None,
    kind: str | None = None,
    limit: int = 50,
):
    scope = _hypothesis_scope(request, workspace, conversation_id)
    items = S(request).list_mode_records(namespace, scope, kind=kind, limit=max(1, min(limit, 200)))
    return {"records": items, "namespace": namespace, "scope_key": scope}


class CreateModeRecordBody(BaseModel):
    namespace: str = Field(min_length=1)
    workspace: str | None = None
    conversation_id: str | None = None
    run_id: str | None = None
    kind: str = "record"
    status: str = ""
    title: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)


@app.post("/api/mode-records")
async def create_mode_record(body: CreateModeRecordBody, request: Request):
    scope = _hypothesis_scope(request, body.workspace, body.conversation_id)
    rec = S(request).create_mode_record(
        body.namespace.strip(),
        scope,
        conversation_id=body.conversation_id,
        run_id=body.run_id,
        kind=body.kind,
        status=body.status,
        title=body.title,
        payload=body.payload,
    )
    return {"record": rec}


class UpdateModeRecordBody(BaseModel):
    kind: str | None = None
    status: str | None = None
    title: str | None = None
    payload: dict[str, Any] | None = None


@app.patch("/api/mode-records/{rec_id}")
async def update_mode_record(rec_id: str, body: UpdateModeRecordBody, request: Request):
    store = S(request)
    if not store.get_mode_record(rec_id):
        raise HTTPException(404, "模式记录不存在")
    rec = store.update_mode_record(rec_id, **body.model_dump(exclude_none=True))
    return {"record": rec}


@app.delete("/api/mode-records/{rec_id}")
async def delete_mode_record(rec_id: str, request: Request):
    store = S(request)
    if not store.get_mode_record(rec_id):
        raise HTTPException(404, "模式记录不存在")
    store.delete_mode_record(rec_id)
    return {"ok": True}


class AnswerBody(BaseModel):
    answer: str


@app.post("/api/runs/{rid}/questions/{qid}")
async def answer_question(rid: str, qid: str, body: AnswerBody, request: Request):
    try:
        R(request).answer_question(rid, qid, body.answer)
    except KeyError:
        raise HTTPException(404, "提问不存在或已回答")
    return {"ok": True}


@app.get("/api/runs/{rid}/changes")
async def run_changes(rid: str, request: Request):
    if not S(request).get_run(rid):
        raise HTTPException(404, "运行不存在")
    return {"changes": R(request).changes(rid)}


@app.post("/api/runs/{rid}/revert")
async def run_revert(rid: str, request: Request):
    if not S(request).get_run(rid):
        raise HTTPException(404, "运行不存在")
    try:
        reverted = R(request).revert(rid)
    except ValueError as e:
        raise HTTPException(409, str(e))
    if reverted:
        await R(request).emit(rid, "reverted", {"paths": reverted})
    return {"reverted": reverted}


class RevertFileBody(BaseModel):
    path: str = Field(min_length=1)


@app.post("/api/runs/{rid}/revert-file")
async def run_revert_file(rid: str, body: RevertFileBody, request: Request):
    if not S(request).get_run(rid):
        raise HTTPException(404, "运行不存在")
    try:
        reverted = R(request).revert_file(rid, body.path)
    except KeyError:
        raise HTTPException(404, "该文件不在本次运行改动清单中")
    except ValueError as e:
        raise HTTPException(409, str(e))
    if reverted:
        await R(request).emit(rid, "file_reverted", {"path": body.path})
    return {"reverted": reverted, "path": body.path}


class CommandRulesBody(BaseModel):
    allow: list[str] = []
    deny: list[str] = []


@app.get("/api/settings/command-rules")
def get_command_rules(request: Request):
    policy = R(request).command_policy()
    return {**policy.to_dict(), "recommended_allow": DEFAULT_ALLOW_PREFIXES}


@app.put("/api/settings/command-rules")
def put_command_rules(body: CommandRulesBody, request: Request):
    policy = CommandPolicy.from_dict(body.model_dump())
    return R(request).save_command_policy(policy)


# ---------- 工作区 ----------

@app.get("/api/workspaces")
async def list_workspaces(request: Request):
    return {"workspaces": [_ws_obj(p) for p in S(request).workspaces()]}


class AddWorkspace(BaseModel):
    path: str = Field(min_length=1)


@app.post("/api/workspaces")
async def add_workspace(body: AddWorkspace, request: Request):
    try:
        ws = Workspace(Path(body.path.strip().strip('"')).expanduser())
    except PathError as e:
        raise HTTPException(400, str(e))
    S(request).touch_workspace(str(ws.root))
    return _ws_obj(str(ws.root))


@app.delete("/api/workspaces/{ws_id}")
async def remove_workspace(ws_id: str, request: Request):
    for path in S(request).workspaces():
        if workspace_id(path) == ws_id:
            S(request).forget_workspace(path)
    return {"ok": True}


class CreateWorktreeBody(BaseModel):
    name: str | None = None
    base_ref: str = "HEAD"
    create_conversation: bool = True


@app.get("/api/workspaces/{ws_id}/worktrees")
async def get_worktrees(ws_id: str, request: Request):
    ws = WS(request, ws_id)
    info = worktree_info(ws.root)
    return {"is_git": info["is_git"], "worktrees": list_worktrees(ws.root)}


@app.post("/api/workspaces/{ws_id}/worktrees")
async def new_worktree(ws_id: str, body: CreateWorktreeBody, request: Request):
    ws = WS(request, ws_id)
    wt_root = DATA_DIR / "worktrees"
    try:
        wt = create_worktree(ws.root, wt_root, name=body.name, base_ref=body.base_ref)
    except PathError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(500, str(e))
    store = S(request)
    store.touch_workspace(wt["path"])
    conv = None
    if body.create_conversation:
        title = f"Worktree · {wt['branch']}"
        conv = _conv_public(store.create_conversation(title, wt["path"]))
    # 执行 phynoma.json / t3.json 中声明的 runOnWorktreeCreate 初始化脚本
    setup_terminals: list[dict] = []
    try:
        wt_ws = Workspace(wt["path"])
        pcfg = load_project_config(wt_ws.root)
        wt_ws_id = workspace_id(wt["path"])
        for sc in pcfg.scripts:
            if not sc.runOnWorktreeCreate:
                continue
            tid = T(request).start(
                wt_ws,
                sc.command,
                workspace_id=wt_ws_id,
                conversation_id=conv["id"] if conv else None,
                script_id=sc.id,
                script_name=sc.name,
                stop_on_settle=sc.stopOnSettle,
            )
            if not sc.async_run:
                await T(request).wait(tid, timeout=180.0)
            setup_terminals.append({"id": tid, "script_id": sc.id, "name": sc.name, "async": sc.async_run})
    except (PathError, OSError):
        pass
    return {
        "workspace": _ws_obj(wt["path"]),
        "branch": wt["branch"],
        "conversation": conv,
        "setup_terminals": setup_terminals,
    }


@app.get("/api/workspaces/{ws_id}/config")
async def get_workspace_config(ws_id: str, request: Request):
    """读取项目根目录的 phynoma.json（优先）或 t3.json 配置及运行中的脚本终端。"""
    ws = WS(request, ws_id)
    pcfg = load_project_config(ws.root)
    return {
        **pcfg.to_public(),
        "running_terminals": T(request).list_running(ws_id),
    }


class RunScriptBody(BaseModel):
    conversation_id: str | None = None


@app.post("/api/workspaces/{ws_id}/scripts/{script_id}/run")
async def run_workspace_script(ws_id: str, script_id: str, body: RunScriptBody, request: Request):
    ws = WS(request, ws_id)
    pcfg = load_project_config(ws.root)
    sc = next((s for s in pcfg.scripts if s.id == script_id), None)
    if sc is None:
        raise HTTPException(404, f"未找到项目动作脚本：{script_id}")
    tid = T(request).start(
        ws,
        sc.command,
        workspace_id=ws_id,
        conversation_id=body.conversation_id,
        script_id=sc.id,
        script_name=sc.name,
        stop_on_settle=sc.stopOnSettle,
    )
    return {
        "terminal_id": tid,
        "script": sc.to_public(),
        "preview_url": sc.previewUrl,
        "auto_open_preview": bool(sc.autoOpenPreview and sc.previewUrl),
    }


class DeleteWorktreeBody(BaseModel):
    path: str = Field(min_length=1)
    force: bool = False


@app.delete("/api/workspaces/{ws_id}/worktrees")
async def delete_worktree(ws_id: str, body: DeleteWorktreeBody, request: Request):
    ws = WS(request, ws_id)
    target = Path(body.path).resolve()
    try:
        remove_worktree(ws.root, target, force=body.force)
    except PathError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    S(request).forget_workspace(str(target))
    return {"ok": True}


@app.get("/api/fs/browse")
async def fs_browse(path: str = ""):
    try:
        return browse(path or None)
    except (PathError, OSError) as e:
        raise HTTPException(400, str(e))


@app.get("/api/fs/tree")
async def fs_tree(ws: str, request: Request, path: str = ""):
    try:
        return {"entries": WS(request, ws).tree(path)}
    except (PathError, OSError) as e:
        raise HTTPException(400, str(e))


@app.get("/api/fs/file")
async def fs_file(ws: str, path: str, request: Request):
    try:
        return WS(request, ws).read_for_view(path)
    except FileNotFoundError:
        raise HTTPException(404, f"文件不存在：{path}")
    except (PathError, OSError) as e:
        raise HTTPException(400, str(e))


class SaveFile(BaseModel):
    ws: str
    path: str = Field(min_length=1)
    content: str
    base_mtime: float | None = None


@app.put("/api/fs/file")
async def fs_save(body: SaveFile, request: Request):
    try:
        return {"mtime": WS(request, body.ws).write_text(body.path, body.content, body.base_mtime)}
    except ConflictError as e:
        return JSONResponse({"detail": "文件已被修改（可能是智能体或其他程序改的）", "mtime": e.mtime}, status_code=409)
    except (PathError, OSError) as e:
        raise HTTPException(400, str(e))


@app.get("/api/fs/search")
async def fs_search(ws: str, request: Request, q: str = "", limit: int = 50):
    return {"files": WS(request, ws).search(q, max(1, min(limit, 200)))}


@app.get("/preview/{ws_id}/{path:path}", include_in_schema=False)
async def preview(ws_id: str, path: str, request: Request):
    ws = WS(request, ws_id)
    try:
        p = ws.resolve(path)
    except PathError as e:
        raise HTTPException(400, str(e))
    if p.is_dir():
        p = p / "index.html"
    if not p.is_file():
        raise HTTPException(404, f"文件不存在：{path}")
    media = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
    if media.startswith("text/") and "charset" not in media:
        media += "; charset=utf-8"
    return FileResponse(p, media_type=media, headers={"Content-Security-Policy": PREVIEW_CSP,
                                                      "Cache-Control": "no-store"})


# ---------- 终端 ----------

class RunCommand(BaseModel):
    ws: str
    command: str = Field(min_length=1)


@app.post("/api/terminal")
async def terminal_start(body: RunCommand, request: Request):
    ws = WS(request, body.ws)
    return {"id": T(request).start(ws, body.command, workspace_id=body.ws)}


@app.get("/api/terminal/{tid}/events")
async def terminal_events(tid: str, request: Request):
    if tid not in T(request).terms:
        raise HTTPException(404, "命令不存在")

    async def gen():
        async for item in T(request).stream(tid):
            if await request.is_disconnected():
                return
            if item is None:
                yield ": keepalive\n\n"
                continue
            t, d = item
            yield f"event: {t}\ndata: {json.dumps(d, ensure_ascii=False)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/terminal/{tid}/kill")
async def terminal_kill(tid: str, request: Request):
    try:
        T(request).kill(tid)
    except KeyError:
        raise HTTPException(404, "命令不存在")
    return {"ok": True}


# ---------- 前端（M4：构建产物由后端托管） ----------

if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        if path.startswith(("api/", "v1/")):
            raise HTTPException(404, "接口不存在")
        f = DIST / path
        if path and f.is_file() and DIST in f.resolve().parents:
            return FileResponse(f)
        return FileResponse(DIST / "index.html")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=int(os.getenv("STUDIO_PORT", 8765)))
    p.add_argument("--host", type=str, default=os.getenv("STUDIO_HOST", ""))
    p.add_argument("--remote", action="store_true", help="绑定 0.0.0.0 以启用局域网/Tailscale 远程配对访问")
    p.add_argument("--reload", action="store_true")
    a = p.parse_args()
    host = a.host.strip()
    if a.remote:
        host = "0.0.0.0"
    elif not host:
        # 若用户在设置中开启了远程托管模式，下次启动自动绑定 0.0.0.0；否则默认纯本机 127.0.0.1
        try:
            st = Store(DATA_DIR / "studio.db")
            rcfg = st.get_setting("remote_access") or {}
            host = "0.0.0.0" if isinstance(rcfg, dict) and rcfg.get("enabled") else "127.0.0.1"
        except Exception:
            host = "127.0.0.1"
    os.environ["STUDIO_PORT"] = str(a.port)
    os.environ["STUDIO_HOST"] = host
    logging.basicConfig(level=logging.INFO)
    uvicorn.run("studio.api.server:app", host=host, port=a.port, reload=a.reload)


if __name__ == "__main__":
    main()
