# API v2：工作区、文件、终端、工具审批

在 v1（会话 / 运行 / SSE 事件 / 预设 / 模型 / 额度）的基础上新增。后端地址 `http://127.0.0.1:8765`。

## 安全约定

- 所有**非 GET** 请求必须带请求头 `X-Studio-Client: 1`，否则 403。这样浏览器跨站请求就必须先过 CORS 预检，其他网页无法借浏览器调用本地接口。
- 只接受 `Host` 为 `127.0.0.1:*` 或 `localhost:*` 的请求，防 DNS rebinding。
- 文件路径一律是**相对工作区根目录**的路径，用正斜杠；越界会返回 400。

## 工作区

工作区是一个本机文件夹，用 `id`（路径哈希的前 10 位）引用。

```text
GET    /api/workspaces                 → {"workspaces": [{"id","path","name"}]}   最近使用在前
POST   /api/workspaces {"path"}        → {"id","path","name"}     登记一个已存在的文件夹（重复登记会移到最前）
DELETE /api/workspaces/{id}            → {"ok": true}             只从列表移除，不动磁盘
GET    /api/fs/browse?path=            → {"path": str|null, "parent": str|null, "entries": [{"name","path"}]}
                                         文件夹选择器：只列子文件夹；path 为空时列出盘符（Windows）和用户主目录
```

会话绑定工作区：

```text
POST  /api/conversations {"title"?, "workspace"?: id}
PATCH /api/conversations/{cid} {"title"?, "workspace"?: id | ""}     "" 表示解除绑定
GET   /api/conversations、/api/conversations/{cid}
      每个 conversation 多一个字段 "workspace": {"id","path","name"} | null
```

## 文件

```text
GET /api/fs/tree?ws={id}&path={rel}    → {"entries": [{"name","path","type":"file"|"dir","size","mtime"}]}
      一层；文件夹在前；隐藏 .git node_modules .venv venv __pycache__ .pytest_cache .mypy_cache .DS_Store
GET /api/fs/file?ws={id}&path={rel}    → {"path","kind":"text"|"image"|"binary","content"?: str,"size","mtime","language"}
      文本上限 2MB；超过或二进制则 kind=binary 不带 content；language 是按扩展名推断的语言名（python、typescript、markdown、html…）
PUT /api/fs/file {"ws","path","content","base_mtime"?}  → {"mtime"}
      base_mtime 与磁盘上的不一致时返回 409 {"detail","mtime"}（文件被智能体或别处改过）
GET /api/fs/search?ws={id}&q={str}&limit=50  → {"files": [rel]}
      @ 联想用：对文件路径做模糊匹配（子序列匹配，文件名命中优先），q 为空时返回最近修改的文件
GET /preview/{ws_id}/{rel}             → 原始文件（正确的 Content-Type）
      给 HTML 预览 iframe 与图片用；HTML 里的相对路径资源（css/js/图片）会正常加载。
      前端必须用 <iframe sandbox="allow-scripts allow-forms allow-popups allow-modals"> 加载，**不要**加 allow-same-origin。
```

## 终端（给用户直接执行命令）

不是交互式 PTY：每条命令一个进程（Windows 上是 PowerShell，cwd 为工作区根目录），流式返回输出。

```text
POST /api/terminal {"ws","command"}    → {"id"}
GET  /api/terminal/{id}/events         SSE：event: output  data: {"text"}
                                            event: exit    data: {"code", "ms"}   （最后一条；收到后 close）
POST /api/terminal/{id}/kill           → {"ok": true}
```

## 运行：新增字段

`POST /api/conversations/{cid}/runs`：

```json
{"message": "...", "config": {...RunConfig}, "attachments": ["src/app.py", "README.md"]}
```

- `attachments`：`@` 选中的文件（相对路径）。后端把它们的内容（每个最多 20k 字符，总计 60k）附在任务后面发给模型。
- `RunConfig` 新增：
  - `permission`: `"read_only"` | `"workspace"`（默认）| `"full"`
    - read_only：只给读文件工具
    - workspace：改文件自动执行（有快照可撤销）；`run_command` 每次都要用户批准
    - full：全部自动执行
  - `max_tool_rounds`: 默认 25（单步内模型最多调用工具的轮数）
  - `engine`: `"builtin"`（默认）| `"codex"`：动手的角色（智能体模式的智能体、协作模式的执行者）由谁执行。
    `codex` 交给本机的 Codex CLI（`codex exec --json`），命令在 Codex 的系统级沙箱里运行，不逐条审批；
    权限映射：只读 → `read-only`，工作区 → `workspace-write`，完全访问 → `danger-full-access`。需要会话绑定工作区。
  - `tools` 里的 `"workspace"` 已废弃（被忽略）：会话绑定了工作区就自动提供文件工具；`"web_search"` 仍是开关。
- 运行对象多三个字段：`attachments`；`summary`（这次运行的操作记录：读/改了哪些文件、跑了哪些命令，下一轮会带上）；
  `engine_state`（例如 `{"codex_thread": "..."}`，同一会话下一次用 Codex 时续接）。
- 工作区根目录有 `AGENTS.md`（没有则 `CLAUDE.md`）时，内容作为「项目约定」注入发散、评审、收敛、执行和智能体；Codex 自己会读。
- `GET /api/health` 还返回 `api_version`（当前 2）、`started_at`、`stale`（后端代码比进程新，需要重启）、`pid`、`codex`（本机是否装了 Codex CLI）。

哪些角色有哪些工具（会话绑定了工作区时）：

| 角色 | 工具 |
| --- | --- |
| 直答（现在是单智能体编码模式） | 全部：list_dir、read_file、search_files、write_file、edit_file、run_command（按 permission 裁剪）+ web_search/web_fetch（开关） |
| 发散 | 只读：list_dir、read_file、search_files（+ 搜索开关） |
| 执行 | 同直答 |
| 评审、收敛、验收 | 无（结构化输出） |

## 运行：新增 / 变化的事件

```text
tool_call          {"step_id","id","tool","args","status","preview"?,"path"?,"exit_code"?}
                   status: running | awaiting_approval | done | denied | error
                   path：文件类工具涉及的相对路径（前端可点击打开）
                   run_command 的 args 是 {"command","timeout"?}
tool_output        {"step_id","id","text"}          run_command 的输出流（已合并成块）
approval_request   {"step_id","approval_id","tool_call_id","kind":"command","command","cwd"}
approval_resolved  {"approval_id","decision":"approve"|"deny"|"always"}
file_changed       {"path","change":"added"|"modified"|"deleted"}   智能体改了文件；前端刷新文件树和已打开的标签
                   path 为 "" 表示「可能改了任何文件」（命令执行后、整库快照对比后），刷新整棵树
step_end           Codex 执行的步骤多 "engine":"codex" 和 "thread_id"
tool_call          Codex 执行时 tool 还可能是 delete_file、plan、web_search、<server>.<tool>（MCP）、codex（Codex 的提示）
done               多一个字段 "changes": [{"path","status","additions","deletions"}]
```

审批等待期间运行状态仍是 `running`，SSE 流不会结束。

```text
POST /api/runs/{rid}/approvals/{approval_id} {"decision": "approve" | "deny" | "always"}
     always = 批准这一条，并且本次运行后续的命令都自动批准
GET  /api/runs/{rid}/changes   → {"changes": [{"path","status":"added"|"modified"|"deleted","before": str|null,"after": str|null,"additions","deletions"}]}
     before 是智能体第一次改动前的内容，after 是当前磁盘内容（二进制文件两者为 null）
POST /api/runs/{rid}/revert    → {"reverted": [rel]}   把本次运行改过的文件全部还原（新增的删除）
```
