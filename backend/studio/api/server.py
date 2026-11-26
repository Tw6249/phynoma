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
from ..core.magpie_import import magpie_config_dir
from ..core.plugin_host import PluginHostManager
from ..core.policy import CommandPolicy, DEFAULT_ALLOW_PREFIXES
from ..store.db import Store
from ..workspace.fs import ConflictError, PathError, Workspace, browse, workspace_id
from ..workspace.worktree import create_worktree, list_worktrees, remove_worktree, worktree_info
from .gateway_routes import router as gateway_router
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
    plugin_host = PluginHostManager(DATA_DIR)
    gateway = StudioGateway(store, local_root=f"http://127.0.0.1:{port}", plugin_host=plugin_host)
    try:
        codex.write_studio_catalog(gateway._build_builtin_models())
    except Exception:
        pass
    manager = RunManager(store, gateway, DATA_DIR / "snapshots")  # type: ignore[arg-type]
    manager.recover()
    app.state.store, app.state.gateway, app.state.runs, app.state.plugin_host = store, gateway, manager, plugin_host
    app.state.terminals = TerminalManager()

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
# 刻意不开 CORS：开发时前端经 Vite 代理访问（浏览器看来是同源），生产时由本服务托管。
# 一旦允许某个源跨域携带 X-Studio-Client，那个源上的任何页面（例如你自己在 5173 端口跑的项目）都能让本服务执行命令。


@app.middleware("http")
async def local_only(request: Request, call_next):
    """本服务能读写文件、执行命令，只接受本机页面的请求：
    Host 必须是本机（防 DNS rebinding）；非 GET 请求必须带 X-Studio-Client（迫使跨站请求走 CORS 预检）。"""
    host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]")
    if host not in ALLOWED_HOSTS:
        return JSONResponse({"detail": "只接受本机请求"}, status_code=403)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        is_v1 = request.url.path.startswith("/v1/")
        gw_obj = getattr(request.app.state, "gateway", None)
        auth = request.headers.get("authorization") or ""
        valid_local_bearer = bool(is_v1 and gw_obj and auth == f"Bearer {gw_obj.local_token}")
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
    return {"ok": True, "magpie": hello, "gateway": gw.root, "gateway_mode": gw.mode,
            "providers_count": enabled_providers, "groups_count": len(cfg.groups),
            "local_magpie_detected": (magpie_config_dir() / "providers.json").is_file(),
            "local_magpie_plugins_detected": bool(ph and ph.local_magpie_plugins_info().get("found")),
            "plugin": gw.plugin_connected, "key_source": gw.key_source, "key_limit": key_limit,
            "api_version": API_VERSION, "started_at": STARTED_AT, "stale": code_mtime() > STARTED_AT + 1,
            "pid": os.getpid(), "codex": codex.available()}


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
async def defaults():
    return RunConfig().model_dump()


@app.get("/api/modes")
async def list_modes(request: Request):
    return {"modes": [spec.model_dump() for spec in R(request).modes.list_specs()]}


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
async def conversations(request: Request):
    return {"conversations": [_conv_public(c) for c in S(request).list_conversations()]}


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
    out: dict = {"conversation": _conv_public(conv), "runs": [_run_public(r) for r in runs]}
    if include_events and runs:
        out["events_by_run"] = S(request).events_for_runs([r["id"] for r in runs], compact=True)
    elif include_events:
        out["events_by_run"] = {}
    return out


class PatchConversation(BaseModel):
    title: str | None = Field(default=None, min_length=1)
    workspace: str | None = None     # 工作区 id；"" 表示解除绑定


@app.patch("/api/conversations/{cid}")
async def patch_conversation(cid: str, body: PatchConversation, request: Request):
    store = S(request)
    if not store.get_conversation(cid):
        raise HTTPException(404, "会话不存在")
    if body.title is not None:
        store.rename_conversation(cid, body.title)
    if body.workspace is not None:
        path = str(WS(request, body.workspace).root) if body.workspace else None
        store.set_conversation_workspace(cid, path)
        if path:
            store.touch_workspace(path)
    return {"ok": True}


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
    return {"workspace": _ws_obj(wt["path"]), "branch": wt["branch"], "conversation": conv}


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
    return {"id": T(request).start(WS(request, body.ws), body.command)}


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
    p.add_argument("--reload", action="store_true")
    a = p.parse_args()
    os.environ["STUDIO_PORT"] = str(a.port)
    logging.basicConfig(level=logging.INFO)
    uvicorn.run("studio.api.server:app", host="127.0.0.1", port=a.port, reload=a.reload)


if __name__ == "__main__":
    main()
