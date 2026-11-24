"""智能体可用的工具。

- web_search / web_fetch：Magpie 内置的搜索 MCP（/mcp/magpie/web-search，Streamable HTTP JSON-RPC）
- 通用 MCP：工作区 `.studio/mcp.json` 配置的任意 HTTP / stdio MCP 服务
- 工作区（会话绑定了文件夹时）：
    只读  list_dir / read_file / search_files / glob_files
    写入  write_file / edit_file / delete_file / move_file   改动前自动快照，带并发 mtime 冲突保护
    命令  run_command                                        支持命令白名单/黑名单、敏感环境变量剥离
- 协作与交互：
    delegate    按需并行派生独立子上下文的子智能体
    ask_user    需求模糊时向用户发起结构化澄清提问

哪个角色拿到哪些工具见 ToolBox.names_for；权限在 call() 里再检查一次，不只靠「不提供」。
"""
from __future__ import annotations

import asyncio
import html
import json
from pathlib import Path
import re
import time
import urllib.parse
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

import httpx

from ..workspace.changes import ChangeTracker
from ..workspace.fs import ConflictError, PathError, Workspace
from ..workspace.proc import Process
from .gateway import MagpieGateway
from .hooks import HookRunner
from .mcp import HttpMcpClient, McpManager
from .policy import CommandPolicy, extract_prefix

Emit = Callable[[str, dict], Awaitable[None]]
Approver = Callable[[dict], Awaitable[str]]      # 返回 approve | deny | always | allow_prefix
Asker = Callable[[dict], Awaitable[str]]         # 向用户发起结构化澄清，返回用户回答文本
Delegator = Callable[[str, bool, str | None, str], Awaitable[str]]   # (task, read_only, model, call_id) -> output
PrefixSaver = Callable[[str], None]

MAX_TOOL_RESULT = 24000
MAX_CMD_INLINE = 12000
READ_TOOLS = {"list_dir", "read_file", "search_files", "glob_files"}
WRITE_TOOLS = {"write_file", "edit_file", "delete_file", "move_file"}
COMMAND_TOOLS = {"run_command"}
SEARCH_TOOLS = {"web_search", "web_fetch"}
TOOL_ROLES = {"explorer", "planner", "critic", "executor", "verifier", "direct", "subagent"}
ACTING_ROLES = {"executor", "direct"}
VERIFY_ROLES = {"verifier"}


class McpClient(HttpMcpClient):
    """向后兼容的 Magpie 内置 MCP 客户端封装。"""

    def __init__(self, gateway: MagpieGateway, path: str):
        super().__init__(gateway.http, f"{gateway.root}{path}")


_TAG_RE = re.compile(r"<[^>]+>")
_STRIP_BLOCK_RE = re.compile(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_WS_RE = re.compile(r"[ \t\r\f\v]+")
_NL_RE = re.compile(r"\n{3,}")
_DDG_LINK_RE = re.compile(r'<a[^>]*class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.IGNORECASE | re.DOTALL)
_DDG_SNIP_RE = re.compile(r'class="result__snippet"[^>]*>(.*?)</(?:a|div|span)>', re.IGNORECASE | re.DOTALL)


def _html_to_text(raw: str) -> str:
    cleaned = _STRIP_BLOCK_RE.sub(" ", raw)
    cleaned = re.sub(r"</?(?:p|div|br|li|h[1-6]|tr|section|article)[^>]*>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = _TAG_RE.sub("", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = _WS_RE.sub(" ", cleaned)
    cleaned = "\n".join(line.strip() for line in cleaned.splitlines())
    return _NL_RE.sub("\n\n", cleaned).strip()


class BuiltinSearchClient:
    """脱离外部 Magpie 时使用的内置联网搜索与网页抓取工具（支持 DuckDuckGo / Tavily / Brave / Serper / Exa）。"""

    def __init__(self, gateway: Any):
        self.gateway = gateway

    async def tools(self) -> list[dict]:
        return [
            {
                "name": "web_search",
                "description": "在互联网上检索最新信息并返回标题、链接与摘要。",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "搜索关键词"},
                        "max_results": {"type": "integer", "description": "返回条数（默认 5，最多 10）"},
                    },
                    "required": ["query"],
                },
            },
            {
                "name": "web_fetch",
                "description": "抓取指定网页并提取纯文本正文。",
                "inputSchema": {
                    "type": "object",
                    "properties": {"url": {"type": "string", "description": "完整 http(s) URL"}},
                    "required": ["url"],
                },
            },
        ]

    async def call(self, name: str, args: dict[str, Any]) -> str:
        if name == "web_fetch":
            return await self._fetch(str(args.get("url") or "").strip())
        if name == "web_search":
            return await self._search(str(args.get("query") or "").strip(), int(args.get("max_results") or 5))
        return f"未知联网工具：{name}"

    async def _fetch(self, url: str) -> str:
        if not url.startswith(("http://", "https://")):
            return "无效 URL：必须以 http:// 或 https:// 开头。"
        r = await self.gateway.http.get(
            url, timeout=20, follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (compatible; MultiAgentStudio/1.0)"},
        )
        r.raise_for_status()
        ctype = (r.headers.get("content-type") or "").lower()
        body = r.text
        text = _html_to_text(body) if "html" in ctype or "<html" in body[:500].lower() else body.strip()
        return f"URL: {r.url}\n\n{text[:20000]}"

    async def _search(self, query: str, max_results: int) -> str:
        if not query:
            return "query 不能为空。"
        n = max(1, min(max_results, 10))
        ws_cfg = self.gateway.get_config().web_search if hasattr(self.gateway, "get_config") else None
        prov = ws_cfg.provider if ws_cfg else "duckduckgo"
        key = ws_cfg.api_key if ws_cfg else ""

        if prov == "tavily" and key:
            r = await self.gateway.http.post(
                "https://api.tavily.com/search",
                json={"api_key": key, "query": query, "max_results": n},
                timeout=20,
            )
            r.raise_for_status()
            items = r.json().get("results") or []
            return "\n\n".join(f"- **{it.get('title','')}**\n  {it.get('url','')}\n  {it.get('content','')}" for it in items[:n]) or "未找到结果。"

        if prov == "brave" and key:
            r = await self.gateway.http.get(
                "https://api.search.brave.com/res/v1/web/search",
                params={"q": query, "count": n},
                headers={"X-Subscription-Token": key, "Accept": "application/json"},
                timeout=20,
            )
            r.raise_for_status()
            items = ((r.json().get("web") or {}).get("results")) or []
            return "\n\n".join(f"- **{it.get('title','')}**\n  {it.get('url','')}\n  {it.get('description','')}" for it in items[:n]) or "未找到结果。"

        if prov == "serper" and key:
            r = await self.gateway.http.post(
                "https://google.serper.dev/search",
                json={"q": query, "num": n},
                headers={"X-API-KEY": key},
                timeout=20,
            )
            r.raise_for_status()
            items = r.json().get("organic") or []
            return "\n\n".join(f"- **{it.get('title','')}**\n  {it.get('link','')}\n  {it.get('snippet','')}" for it in items[:n]) or "未找到结果。"

        if prov == "exa" and key:
            r = await self.gateway.http.post(
                "https://api.exa.ai/search",
                json={"query": query, "numResults": n, "contents": {"text": {"maxCharacters": 500}}},
                headers={"x-api-key": key},
                timeout=20,
            )
            r.raise_for_status()
            items = r.json().get("results") or []
            return "\n\n".join(f"- **{it.get('title','')}**\n  {it.get('url','')}\n  {it.get('text','')[:400]}" for it in items[:n]) or "未找到结果。"

        r = await self.gateway.http.get(
            "https://html.duckduckgo.com/html/",
            params={"q": query},
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
            timeout=20,
            follow_redirects=True,
        )
        r.raise_for_status()
        links = _DDG_LINK_RE.findall(r.text)
        snips = _DDG_SNIP_RE.findall(r.text)
        rows = []
        for idx, (href, raw_title) in enumerate(links[:n]):
            title = _html_to_text(raw_title)
            url = href
            if "uddg=" in href:
                qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
                if qs.get("uddg"):
                    url = qs["uddg"][0]
            snip = _html_to_text(snips[idx]) if idx < len(snips) else ""
            rows.append(f"- **{title}**\n  {url}\n  {snip}")
        return "\n\n".join(rows) or "未找到相关搜索结果。"


def _fn(name: str, desc: str, props: dict, required: list[str]) -> dict:
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "properties": props, "required": required}}}


WORKSPACE_SPECS = {
    "list_dir": _fn("list_dir", "列出工作区内某个文件夹的直接子项（文件夹以 / 结尾）。", {
        "path": {"type": "string", "description": "相对工作区根目录的路径，根目录用 ."}}, ["path"]),
    "read_file": _fn("read_file", "读取工作区内的文本文件（返回带行号的内容，行号前缀仅作定位参考，edit_file 时不要包含行号）。"
                                  "也支持读取落盘的超长工具输出（@output/...）。大文件请用 start_line/end_line 分段读取。", {
        "path": {"type": "string", "description": "相对工作区根目录的文件路径或 @output/... 路径"},
        "start_line": {"type": "integer", "description": "起始行（从 1 开始，可选）"},
        "end_line": {"type": "integer", "description": "结束行（包含，可选）"}}, ["path"]),
    "search_files": _fn("search_files", "在工作区文件内容中按正则（不区分大小写）搜索（自动尊重 .gitignore），返回「路径:行号: 内容」。", {
        "pattern": {"type": "string", "description": "正则表达式或普通文本"},
        "glob": {"type": "string", "description": "只搜匹配的文件，例如 *.py（可选）"},
        "path": {"type": "string", "description": "只搜这个子文件夹（可选）"}}, ["pattern"]),
    "glob_files": _fn("glob_files", "按通配符查找工作区内的文件路径（自动尊重 .gitignore），例如 **/*.py 或 src/*.tsx。", {
        "pattern": {"type": "string", "description": "glob 通配符模式"},
        "path": {"type": "string", "description": "只在此子文件夹内查找（可选）"}}, ["pattern"]),
    "write_file": _fn("write_file", "创建新文件或整体覆盖已有文件（会自动创建父文件夹）。修改已有文件的局部请用 edit_file。", {
        "path": {"type": "string", "description": "相对工作区根目录的文件路径"},
        "content": {"type": "string", "description": "完整的文件内容"}}, ["path", "content"]),
    "edit_file": _fn("edit_file", "把文件中的 old_string 精确替换为 new_string。old_string 必须与文件原文逐字一致（不含 read_file 行号前缀，含缩进），"
                                  "且在文件中唯一，否则请带上更多上下文或设置 replace_all。", {
        "path": {"type": "string", "description": "相对工作区根目录的文件路径"},
        "old_string": {"type": "string", "description": "要被替换的原文"},
        "new_string": {"type": "string", "description": "替换后的新文本"},
        "replace_all": {"type": "boolean", "description": "替换所有出现（默认 false）"}},
        ["path", "old_string", "new_string"]),
    "delete_file": _fn("delete_file", "删除工作区内的单个文件（改动会被快照记录，可撤销）。", {
        "path": {"type": "string", "description": "相对工作区根目录的文件路径"}}, ["path"]),
    "move_file": _fn("move_file", "移动或重命名工作区内的单个文件（改动会被快照记录，可撤销）。", {
        "src": {"type": "string", "description": "原文件相对路径"},
        "dst": {"type": "string", "description": "目标相对路径"}}, ["src", "dst"]),
    "run_command": _fn("run_command", "在工作区根目录执行一条 shell 命令（Windows 上是 PowerShell），返回退出码和输出。"
                                      "不要运行需要交互输入或不会自行结束的命令（如开发服务器）。", {
        "command": {"type": "string", "description": "要执行的命令"},
        "timeout": {"type": "integer", "description": "超时秒数，默认 120，最大 600"}}, ["command"]),
}

EXTRA_SPECS = {
    "delegate": _fn("delegate", "派生一个独立上下文的子智能体去执行聚焦子任务（如并行调研多个模块或审查代码），返回精炼结论，避免污染主上下文。"
                                "同一轮中多次调用 read_only=true 的 delegate 会自动并发执行。", {
        "task": {"type": "string", "description": "给子智能体的明确任务说明"},
        "read_only": {"type": "boolean", "description": "是否限制子智能体只读（默认 true，推荐调研/审查时保持 true）"},
        "model": {"type": "string", "description": "可选：指定子智能体使用的模型 id"}}, ["task"]),
    "ask_user": _fn("ask_user", "当任务存在关键歧义、缺少必要决策或需要用户在多个方案间选择时，向用户发起结构化提问并等待回答。", {
        "question": {"type": "string", "description": "清晰、简洁的问题"},
        "options": {"type": "array", "items": {"type": "string"}, "description": "可选：2-4 个互斥候选项"}}, ["question"]),
}


@dataclass
class ToolResult:
    text: str
    status: str = "done"            # done | denied | error
    path: str | None = None
    exit_code: int | None = None


class ToolBox:
    def __init__(self, gateway: MagpieGateway, run_id: str, *, web_search: bool = False,
                 workspace: Workspace | None = None, permission: str = "workspace",
                 tracker: ChangeTracker | None = None, emit: Emit | None = None,
                 approve: Approver | None = None, cancel: asyncio.Event | None = None,
                 policy: CommandPolicy | None = None, on_allow_prefix: PrefixSaver | None = None,
                 hooks: HookRunner | None = None, mcp: McpManager | None = None,
                 spill_dir: Path | None = None, ask: Asker | None = None,
                 delegate: Delegator | None = None, allow_subagent_write: bool = False):
        self.run_id = run_id
        if web_search:
            use_builtin = getattr(gateway, "mode", "external") == "builtin" and (
                not hasattr(gateway, "get_config") or gateway.get_config().web_search.provider != "magpie"
            )
            self.search = BuiltinSearchClient(gateway) if use_builtin else McpClient(gateway, "/mcp/magpie/web-search")
        else:
            self.search = None
        self.workspace = workspace
        self.permission = permission
        self.tracker = tracker
        self.emit = emit
        self.approve = approve
        self.cancel = cancel
        self.auto_approve = permission == "full"
        self.policy = policy or CommandPolicy()
        self.on_allow_prefix = on_allow_prefix
        self.hooks = hooks if hooks is not None else (HookRunner.load(workspace.root) if workspace else None)
        self.mcp = mcp if mcp is not None else (McpManager.load(gateway, workspace.root) if workspace else None)
        self.spill_dir = spill_dir
        self.ask = ask
        self.delegate_fn = delegate
        self.allow_subagent_write = allow_subagent_write
        self._read_mtimes: dict[str, float] = {}
        self._spilled: dict[str, Path] = {}
        self._seen_dir_agents: set[str] = set()

    @property
    def active(self) -> bool:
        return bool(self.search or self.workspace or self.mcp)

    def names_for(self, role: str) -> set[str]:
        if role not in TOOL_ROLES:
            return set()
        names: set[str] = set(SEARCH_TOOLS) if self.search else set()
        if self.workspace:
            names |= READ_TOOLS
            if role in ACTING_ROLES and self.permission != "read_only":
                names |= WRITE_TOOLS | COMMAND_TOOLS
            elif role in VERIFY_ROLES and self.permission != "read_only":
                names |= COMMAND_TOOLS
            elif role == "subagent" and self.allow_subagent_write and self.permission != "read_only":
                names |= WRITE_TOOLS | COMMAND_TOOLS
        if role in ACTING_ROLES and self.delegate_fn is not None:
            names.add("delegate")
        if role in (ACTING_ROLES | {"planner"}) and self.ask is not None:
            names.add("ask_user")
        if self.mcp and self.mcp._tool_map:
            names |= set(self.mcp._tool_map.keys())
        return names

    def is_read_only(self, name: str, args: dict[str, Any] | None = None) -> bool:
        if name in READ_TOOLS or name in SEARCH_TOOLS:
            return True
        if name == "delegate":
            return bool((args or {}).get("read_only", True))
        return False

    async def specs(self, role: str) -> list[dict]:
        mcp_specs: list[dict] = []
        if self.mcp and role in TOOL_ROLES:
            mcp_specs, _ = await self.mcp.discover()
        names = self.names_for(role)
        out: list[dict] = []
        if self.search and names & SEARCH_TOOLS:
            for t in await self.search.tools():
                out.append(_fn(t["name"], t.get("description", ""),
                               (t.get("inputSchema") or {}).get("properties", {}),
                               (t.get("inputSchema") or {}).get("required", [])))
        out += [WORKSPACE_SPECS[n] for n in WORKSPACE_SPECS if n in names]
        out += [EXTRA_SPECS[n] for n in EXTRA_SPECS if n in names]
        if mcp_specs:
            out += [s for s in mcp_specs if s["function"]["name"] in names]
        return out

    def hint(self, role: str) -> str:
        names = self.names_for(role)
        lines = []
        if names & SEARCH_TOOLS:
            lines.append("- web_search / web_fetch：需要最新或不确定的事实时先搜索核实，交付中引用你用到的 URL。")
        if names & READ_TOOLS:
            lines.append(f"- 工作区（{self.workspace.root if self.workspace else ''}）：list_dir / read_file / search_files / glob_files "
                         "查看文件。同一轮可以并行发起多个只读工具调用。")
        if names & WRITE_TOOLS:
            lines.append("- write_file / edit_file / delete_file / move_file 修改文件：改已有文件优先用 edit_file（old_string 不要带行号前缀）；改动会被快照记录，支持按文件或整次撤销。")
        if names & COMMAND_TOOLS:
            approval = "会自动执行" if self.auto_approve else "命中白名单前缀的命令自动执行，其余需要用户批准"
            lines.append(f"- run_command：在工作区根目录执行命令（Windows PowerShell），{approval}。改完代码后运行测试或程序验证。")
        if "delegate" in names:
            lines.append("- delegate：遇到跨多模块调研或独立审查时，可一次派生多个 read_only=true 子智能体并行执行，避免把大量原始代码塞进主上下文。")
        if "ask_user" in names:
            lines.append("- ask_user：仅在存在真正影响实现方向的关键歧义时向用户提问，不要为琐事频繁打断。")
        if self.mcp and self.mcp.clients:
            lines.append(f"- 扩展 MCP 服务已挂载：{', '.join(sorted(self.mcp.clients))}（工具名以 mcp__ 开头）。")
        return "\n".join(lines)

    def _spill_or_clip(self, text: str, call_id: str, limit: int = MAX_TOOL_RESULT) -> str:
        if len(text) <= limit:
            return text
        if not self.spill_dir:
            return _clip(text, limit)
        try:
            self.spill_dir.mkdir(parents=True, exist_ok=True)
            safe_id = "".join(c if c.isalnum() or c in "-_" else "_" for c in call_id)[:48] or "out"
            out_path = self.spill_dir / f"{safe_id}.txt"
            out_path.write_text(text, encoding="utf-8")
            virtual = f"@output/{safe_id}.txt"
            self._spilled[virtual] = out_path
            total_lines = text.count("\n") + 1
            head_len = min(4000, limit // 2)
            tail_len = min(4000, limit // 2)
            return (
                f"{text[:head_len]}\n\n"
                f"…（中间省略 {len(text) - head_len - tail_len} 字符；完整输出共 {total_lines} 行 / {len(text)} 字符，"
                f"已保存到 {virtual}，可用 read_file(path=\"{virtual}\", start_line=..., end_line=...) 分段查看）…\n\n"
                f"{text[-tail_len:]}"
            )
        except OSError:
            return _clip(text, limit)

    def _discover_subdir_agents(self, rel: str) -> str:
        """按路径懒加载子目录 AGENTS.md（每个子目录本次运行只提示一次）。"""
        if not self.workspace or "/" not in rel:
            return ""
        parent = Path(rel).parent
        notes: list[str] = []
        cur = parent
        while str(cur) not in ("", "."):
            key = cur.as_posix()
            if key not in self._seen_dir_agents:
                for fname in ("AGENTS.md", "CLAUDE.md"):
                    p = self.workspace.root / cur / fname
                    if p.is_file():
                        try:
                            body = p.read_text(encoding="utf-8", errors="replace").strip()
                        except OSError:
                            body = ""
                        if body:
                            self._seen_dir_agents.add(key)
                            notes.append(f"\n\n[子目录约定 {key}/{fname}]\n{body[:3000]}")
                        break
            cur = cur.parent
        return "".join(notes)

    # ---------- 调用 ----------

    async def call(self, name: str, args: dict[str, Any], *, role: str, step_id: str, call_id: str) -> ToolResult:
        if self.mcp and self.mcp._tool_map is None:
            await self.mcp.discover()
        if name not in self.names_for(role):
            return ToolResult(f"当前角色或权限下不能使用工具 {name}。", status="error")
        target_path = args.get("path") if isinstance(args.get("path"), str) else (
            args.get("dst") if isinstance(args.get("dst"), str) else None
        )
        if self.hooks:
            allowed, msg = await self.hooks.run_pre(name, args, target_path)
            if not allowed:
                return ToolResult(msg, status="denied", path=target_path)
        try:
            res = await self._dispatch(name, args, role=role, step_id=step_id, call_id=call_id)
        except ConflictError:
            return ToolResult("写入冲突：该文件自上次读取后已被外部修改。请先重新 read_file 确认最新内容再编辑。",
                              status="error", path=target_path)
        except (PathError, FileNotFoundError) as e:
            return ToolResult(f"路径错误：{e}", status="error")
        except UnicodeError as e:
            return ToolResult(f"无法作为文本处理：{e}", status="error")
        except (OSError, KeyError, ValueError, RuntimeError, httpx.HTTPError) as e:
            return ToolResult(f"工具调用失败：{type(e).__name__}: {e}", status="error")
        if self.hooks and res.status == "done":
            hook_note = await self.hooks.run_post(name, args, res.path or target_path)
            if hook_note:
                res.text = f"{res.text}\n\n{hook_note}"
        return res

    async def _dispatch(self, name: str, args: dict[str, Any], *, role: str, step_id: str, call_id: str) -> ToolResult:
        if name in SEARCH_TOOLS:
            return ToolResult(self._spill_or_clip(await self.search.call(name, args), call_id))  # type: ignore[union-attr]
        if self.mcp and self.mcp.owns(name):
            return ToolResult(self._spill_or_clip(await self.mcp.call(name, args), call_id))
        if name == "delegate":
            assert self.delegate_fn is not None
            task = str(args.get("task") or "").strip()
            if not task:
                return ToolResult("task 不能为空。", status="error")
            read_only = bool(args.get("read_only", True))
            model = str(args["model"]).strip() if args.get("model") else None
            out = await self.delegate_fn(task, read_only, model, call_id)
            return ToolResult(self._spill_or_clip(out, call_id))
        if name == "ask_user":
            assert self.ask is not None
            question = str(args.get("question") or "").strip()
            if not question:
                return ToolResult("question 不能为空。", status="error")
            options = [str(o) for o in (args.get("options") or []) if str(o).strip()][:6]
            await self._emit("tool_call", {"step_id": step_id, "id": call_id, "tool": "ask_user", "args": args,
                                           "status": "awaiting_approval"})
            answer = await self.ask({"step_id": step_id, "tool_call_id": call_id, "question": question, "options": options})
            await self._emit("tool_call", {"step_id": step_id, "id": call_id, "tool": "ask_user", "args": args,
                                           "status": "running"})
            return ToolResult(f"用户回答：{answer}")
        ws = self.workspace
        assert ws is not None
        if name == "list_dir":
            rel = args.get("path") or "."
            rel = "" if rel in (".", "./", "/") else rel
            entries = await asyncio.to_thread(ws.tree, rel)
            text = "\n".join(e["path"] + ("/" if e["type"] == "dir" else "") for e in entries[:300]) or "（空文件夹）"
            return ToolResult(text, path=rel)
        if name == "read_file":
            raw_path = str(args["path"])
            if raw_path in self._spilled:
                spilled_text = await asyncio.to_thread(self._spilled[raw_path].read_text, "utf-8", "replace")
                lines = spilled_text.split("\n")
                a = max(int(args.get("start_line") or 1), 1)
                b = min(int(args.get("end_line") or min(a + 299, len(lines))), len(lines))
                numbered = "\n".join(f"{i:4d} | {lines[i - 1]}" for i in range(a, b + 1))
                head = f"{raw_path}（第 {a}-{b} 行，共 {len(lines)} 行）\n"
                return ToolResult(_clip(head + numbered), path=raw_path)
            tf = await asyncio.to_thread(ws.read_text, raw_path)
            norm_rel = ws.rel(ws.resolve(raw_path))
            self._read_mtimes[norm_rel] = tf.mtime
            lines = tf.text.split("\n")
            a = max(int(args.get("start_line") or 1), 1)
            b = min(int(args.get("end_line") or len(lines)), len(lines))
            body = "\n".join(f"{i:4d} | {lines[i - 1]}" for i in range(a, b + 1))
            head = f"{norm_rel}（第 {a}-{b} 行，共 {len(lines)} 行）\n"
            extra_rules = self._discover_subdir_agents(norm_rel)
            return ToolResult(self._spill_or_clip(head + body, call_id) + extra_rules, path=norm_rel)
        if name == "search_files":
            hits = await asyncio.to_thread(ws.grep, args["pattern"], args.get("glob"), args.get("path") or "")
            return ToolResult(self._spill_or_clip("\n".join(hits), call_id) if hits else "没有匹配。")
        if name == "glob_files":
            hits = await asyncio.to_thread(ws.glob, args["pattern"], args.get("path") or "")
            return ToolResult("\n".join(hits) if hits else "没有匹配的文件。")
        if name == "write_file":
            rel = ws.rel(ws.resolve(args["path"]))
            existed = ws.resolve(rel).is_file()
            if self.tracker:
                await asyncio.to_thread(self.tracker.before_change, rel)
            base_mtime = self._read_mtimes.get(rel) if existed else None
            new_mtime = await asyncio.to_thread(ws.write_text, rel, args.get("content", ""), base_mtime)
            self._read_mtimes[rel] = new_mtime
            await self._emit("file_changed", {"path": rel, "change": "modified" if existed else "added"})
            n = args.get("content", "").count("\n") + 1
            return ToolResult(f"已{'覆盖' if existed else '创建'} {rel}（{n} 行）", path=rel)
        if name == "edit_file":
            rel = ws.rel(ws.resolve(args["path"]))
            tf = await asyncio.to_thread(ws.read_text, rel)
            prev_mtime = self._read_mtimes.get(rel)
            if prev_mtime is not None and abs(tf.mtime - prev_mtime) > 1e-3:
                raise ConflictError(tf.mtime)
            old, new = args.get("old_string", ""), args.get("new_string", "")
            if not old:
                return ToolResult("old_string 不能为空；新建文件请用 write_file。", status="error", path=rel)
            count = tf.text.count(old)
            if count == 0:
                return ToolResult("old_string 在文件中找不到。请先 read_file 确认原文，缩进和换行必须完全一致。",
                                  status="error", path=rel)
            if count > 1 and not args.get("replace_all"):
                return ToolResult(f"old_string 在文件中出现了 {count} 次。请带上更多上下文让它唯一，或设置 replace_all。",
                                  status="error", path=rel)
            if self.tracker:
                await asyncio.to_thread(self.tracker.before_change, rel)
            updated = tf.text.replace(old, new) if args.get("replace_all") else tf.text.replace(old, new, 1)
            new_mtime = await asyncio.to_thread(ws.write_text, rel, updated, tf.mtime)
            self._read_mtimes[rel] = new_mtime
            await self._emit("file_changed", {"path": rel, "change": "modified"})
            return ToolResult(f"已修改 {rel}（替换 {count if args.get('replace_all') else 1} 处）", path=rel)
        if name == "delete_file":
            rel = ws.rel(ws.resolve(args["path"]))
            if self.tracker:
                await asyncio.to_thread(self.tracker.before_change, rel)
            await asyncio.to_thread(ws.delete_file, rel)
            self._read_mtimes.pop(rel, None)
            await self._emit("file_changed", {"path": rel, "change": "deleted"})
            return ToolResult(f"已删除 {rel}", path=rel)
        if name == "move_file":
            src = ws.rel(ws.resolve(args["src"]))
            dst = ws.rel(ws.resolve(args["dst"]))
            if self.tracker:
                await asyncio.to_thread(self.tracker.before_change, src)
                await asyncio.to_thread(self.tracker.before_change, dst)
            final_dst = await asyncio.to_thread(ws.move_file, src, dst)
            self._read_mtimes.pop(src, None)
            await self._emit("file_changed", {"path": src, "change": "deleted"})
            await self._emit("file_changed", {"path": final_dst, "change": "added"})
            return ToolResult(f"已移动 {src} -> {final_dst}", path=final_dst)
        if name == "run_command":
            return await self._run_command(args, step_id, call_id)
        return ToolResult(f"未知工具：{name}", status="error")

    async def _run_command(self, args: dict, step_id: str, call_id: str) -> ToolResult:
        ws = self.workspace
        assert ws is not None
        command = (args.get("command") or "").strip()
        if not command:
            return ToolResult("command 不能为空。", status="error")
        timeout = min(max(int(args.get("timeout") or 120), 1), 600)
        verdict = self.policy.evaluate(command)
        if verdict == "deny":
            return ToolResult("该命令命中了拒绝规则，已被策略拦截。请换一种安全方式完成。", status="denied")
        needs_approval = (verdict != "allow" and not self.auto_approve) or self.policy.is_dangerous(command)
        if needs_approval:
            if not self.approve:
                return ToolResult("当前没有可以批准命令的用户，命令未执行。", status="denied")
            await self._emit("tool_call", {"step_id": step_id, "id": call_id, "tool": "run_command", "args": args,
                                           "status": "awaiting_approval"})
            prefix = extract_prefix(command)
            decision = await self.approve({"step_id": step_id, "tool_call_id": call_id, "kind": "command",
                                           "command": command, "cwd": str(ws.root), "prefix": prefix,
                                           "dangerous": self.policy.is_dangerous(command)})
            if decision == "always":
                self.auto_approve = True
            elif decision == "allow_prefix":
                if prefix:
                    self.policy.add_allow(prefix)
                    if self.on_allow_prefix:
                        self.on_allow_prefix(prefix)
            elif decision != "approve":
                return ToolResult("用户拒绝执行这条命令。请换一种方式完成，或在最终回复里说明需要用户手动执行什么。",
                                  status="denied")
            await self._emit("tool_call", {"step_id": step_id, "id": call_id, "tool": "run_command", "args": args,
                                           "status": "running"})

        if self.tracker and not self.tracker.snapshot_active:
            # 命令会改哪些文件事先不知道：第一次执行命令前拍整库快照，运行结束时对比，命令造成的改动也能撤销
            await asyncio.to_thread(self.tracker.begin_snapshot)

        buf: list[str] = []
        last = time.monotonic()

        async def flush() -> None:
            nonlocal last
            if buf:
                await self._emit("tool_output", {"step_id": step_id, "id": call_id, "text": "".join(buf)})
                buf.clear()
            last = time.monotonic()

        async def on_output(text: str) -> None:
            buf.append(text.replace("\r\n", "\n"))
            if sum(map(len, buf)) > 2000 or time.monotonic() - last > 0.15:
                await flush()

        res = await Process(command, ws.root, on_output).run(timeout=timeout, cancel=self.cancel)
        await flush()
        ws.invalidate()
        await self._emit("file_changed", {"path": "", "change": "modified"})   # 命令可能改了任何文件：刷新整棵树
        note = "（超时，已终止）" if res.timed_out else ("（已被终止）" if res.killed else "")
        out_text = self._spill_or_clip(res.output, call_id, limit=MAX_CMD_INLINE) if res.output else "（无输出）"
        text = f"退出码 {res.exit_code}{note}，耗时 {res.ms / 1000:.1f}s\n{out_text}"
        return ToolResult(text, status="done" if res.exit_code == 0 else "error", exit_code=res.exit_code)

    async def _emit(self, t: str, d: dict) -> None:
        if self.emit:
            await self.emit(t, d)

    async def aclose(self) -> None:
        if self.mcp:
            await self.mcp.aclose()


def _clip(text: str, limit: int = MAX_TOOL_RESULT) -> str:
    return text if len(text) <= limit else text[:limit] + "\n…（已截断，请分段读取）"
