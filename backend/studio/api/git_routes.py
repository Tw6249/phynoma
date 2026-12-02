"""内置 Git 交付与多源 Diff REST API（/api/git/*）。"""
from __future__ import annotations

import asyncio
import json
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..workspace import git_ops
from ..workspace.fs import PathError, Workspace, workspace_id

router = APIRouter()


def _ws(request: Request, ws_id: str) -> Workspace:
    for path in request.app.state.store.workspaces():
        if workspace_id(path) == ws_id:
            try:
                return Workspace(path)
            except PathError:
                raise HTTPException(410, f"工作区文件夹已不存在：{path}")
    raise HTTPException(404, "工作区未登记")


@router.get("/api/git/status")
async def get_git_status(ws: str, request: Request):
    w = _ws(request, ws)
    st = await asyncio.to_thread(git_ops.git_status, w.root)
    st["active_run"] = request.app.state.runs.has_active_run_in_workspace(w.root)
    return st


@router.get("/api/git/branches")
async def get_git_branches(ws: str, request: Request):
    w = _ws(request, ws)
    return await asyncio.to_thread(git_ops.list_branches, w.root)


class SwitchBranchBody(BaseModel):
    ws: str
    branch: str = Field(min_length=1)
    create: bool = False
    base_ref: str | None = None


@router.post("/api/git/checkout")
async def git_checkout(body: SwitchBranchBody, request: Request):
    w = _ws(request, body.ws)
    if request.app.state.runs.has_active_run_in_workspace(w.root):
        raise HTTPException(409, "当前工作区有智能体正在运行，为防止工作树冲突已禁止切换分支；请等待运行结束或新建独立 Worktree。")
    try:
        st = await asyncio.to_thread(
            git_ops.switch_branch, w.root, body.branch, create=body.create, base_ref=body.base_ref,
        )
        w.invalidate()
        return st
    except git_ops.GitOpError as e:
        raise HTTPException(400, str(e))


@router.get("/api/git/diff/uncommitted")
async def git_diff_uncommitted(ws: str, request: Request):
    w = _ws(request, ws)
    changes = await asyncio.to_thread(git_ops.uncommitted_changes, w.root)
    return {"changes": changes}


@router.get("/api/git/diff/branch")
async def git_diff_branch(ws: str, request: Request, base: str | None = None):
    w = _ws(request, ws)
    return await asyncio.to_thread(git_ops.branch_diff, w.root, base)


@router.get("/api/git/commits")
async def git_commits(ws: str, request: Request, limit: int = 50):
    w = _ws(request, ws)
    commits = await asyncio.to_thread(git_ops.list_commits, w.root, limit=limit)
    return {"commits": commits}


@router.get("/api/git/commits/{sha}")
async def git_commit_detail(sha: str, ws: str, request: Request):
    w = _ws(request, ws)
    try:
        return await asyncio.to_thread(git_ops.commit_diff, w.root, sha)
    except git_ops.GitOpError as e:
        raise HTTPException(400, str(e))


class CommitBody(BaseModel):
    ws: str
    message: str = Field(min_length=1)
    paths: list[str] | None = None
    stage_all: bool = True


@router.post("/api/git/commit")
async def git_commit(body: CommitBody, request: Request):
    w = _ws(request, body.ws)
    try:
        return await asyncio.to_thread(
            git_ops.stage_and_commit, w.root, body.message, paths=body.paths, stage_all=body.stage_all,
        )
    except git_ops.GitOpError as e:
        raise HTTPException(400, str(e))


class PushBody(BaseModel):
    ws: str
    set_upstream: bool = True


@router.post("/api/git/push")
async def git_push(body: PushBody, request: Request):
    w = _ws(request, body.ws)
    try:
        return await asyncio.to_thread(git_ops.push_branch, w.root, set_upstream=body.set_upstream)
    except git_ops.GitOpError as e:
        raise HTTPException(400, str(e))


class CreatePrBody(BaseModel):
    ws: str
    title: str = Field(min_length=1)
    body: str = ""
    base: str | None = None
    draft: bool = False
    auto_push: bool = True


@router.post("/api/git/pr")
async def git_create_pr(body: CreatePrBody, request: Request):
    w = _ws(request, body.ws)
    try:
        return await asyncio.to_thread(
            git_ops.create_pull_request,
            w.root,
            body.title,
            body.body,
            base=body.base,
            draft=body.draft,
            auto_push=body.auto_push,
        )
    except git_ops.GitOpError as e:
        raise HTTPException(400, str(e))


class GenerateGitTextBody(BaseModel):
    ws: str
    kind: Literal["commit", "pr"] = "commit"
    model: str | None = None
    base: str | None = None


@router.post("/api/git/generate-message")
async def git_generate_message(body: GenerateGitTextBody, request: Request):
    """使用内置/已配置的模型网关为当前改动自动生成提交信息或 PR 标题与正文。"""
    w = _ws(request, body.ws)
    scope = "branch" if body.kind == "pr" else "uncommitted"
    summary = await asyncio.to_thread(git_ops.diff_summary_for_ai, w.root, scope=scope, base_ref=body.base)
    if not summary.strip() or summary.strip() in ("## Status\n\n\n## Diff", "## Commits\n\n\n## Stat\n\n\n## Diff"):
        raise HTTPException(400, "当前没有可用于生成的 Git 改动")

    gw = request.app.state.gateway
    model = (body.model or "").strip()
    if not model:
        try:
            ms = await gw.models()
            if ms:
                model = ms[0]["id"]
        except Exception:
            model = ""
    if not model:
        model = "group/executor"

    if body.kind == "commit":
        msgs = [
            {
                "role": "system",
                "content": (
                    "你是一位资深工程师。请根据 Git Diff 生成一条清晰、简洁的提交信息（Conventional Commits 风格，首行不超过 72 字符，可按需附 1-3 行简明要点）。"
                    "只输出提交信息原文，不要加 Markdown 代码块或任何解释。"
                ),
            },
            {"role": "user", "content": summary},
        ]
        try:
            res = await gw.complete(model, msgs, max_tokens=220)
            text = (res.content or "").strip().strip("`").strip()
            return {"message": text}
        except Exception as e:
            raise HTTPException(502, f"AI 生成提交信息失败：{e}")

    msgs = [
        {
            "role": "system",
            "content": (
                "你是一位资深工程师。请根据分支提交与 Diff 生成 Pull Request 标题与说明。"
                '请严格输出 JSON：{"title": "...", "body": "## 改动背景\\n...\\n\\n## 主要变更\\n- ...\\n\\n## 验证方式\\n- ..."}，不要输出多余文字。'
            ),
        },
        {"role": "user", "content": summary},
    ]
    try:
        res = await gw.complete(model, msgs, max_tokens=600)
        raw = (res.content or "").strip()
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        parsed = json.loads(raw)
        return {"title": str(parsed.get("title") or "").strip(), "body": str(parsed.get("body") or "").strip()}
    except Exception:
        lines = [ln.strip() for ln in (res.content or "").splitlines() if ln.strip()] if "res" in locals() else []
        title = lines[0][:80] if lines else "Update changes"
        pr_body = "\n".join(lines[1:]).strip() if len(lines) > 1 else ""
        return {"title": title, "body": pr_body}
