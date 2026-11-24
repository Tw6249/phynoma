# Phynoma 使用与配置参考

本文档收录 Phynoma 的全部工作模式、工作区权限、执行引擎、内置/外部网关配置、本地数据目录、安全边界、CLI 用法与常见问题。

## 工作模式

Phynoma 在输入框底栏提供 5 种工作模式，也支持在输入框内用斜杠命令快速切换：

| 模式 | 斜杠命令 | 行为与适用场景 |
| --- | --- | --- |
| **智能体** | `/direct` | 单个模型直接读写文件、执行命令；成本最低、速度最快，适合目标明确的编码与排查任务。 |
| **规划执行** | `/plan` | 单智能体先只读调研并给出可执行计划，经你批准后再动手改代码。 |
| **多轮讨论** | `/discuss` | 发散 ⇄ 评议多轮深度讨论并汇总共识，不执行写操作（绑定工作区时仅只读参考代码）。 |
| **协作执行** | `/collab` | 发散 → 评审 ↔ 修订 → 收敛为规格书 →（可选审批）→ 执行 →（可选验收），适合开放式方案与高复杂度任务。 |
| **科研探索** | `/research` | 围绕假说台账（右侧 **账本** 面板）进行多轮证伪、实验设计与对照验证。 |

## 界面与快捷键

- **左侧栏**：按项目工作区分组列出会话（未绑定项目的会话归入「聊天」），底部展示当前模型网关连接状态与周期预算；点击可管理供应商、查看额度、切换浅色 / 深色 / 跟随系统主题。
- **对话区**：每轮运行的中间过程（发散、评审、收敛、验收、连续文件读取与命令输出）折叠为一行「用时 X ›」，运行中自动展开并实时汇报进度，完成后仅保留最终回答、改动卡片与成本；需审批的命令直接在记录中弹出确认卡。
- **输入框底栏**：`+`（引用文件、切换工作区、联网搜索）· 工作模式 · 权限 · 选项（预设、轮次、审批、验收、执行引擎、单次预算）· 右侧为模型（智能体）或角色阵容（讨论 / 协作）。
- **富文本渲染**：数学公式（`$...$`、`\( ... \)`、`\[ ... \]`）通过 KaTeX 渲染，代码块与 Diff 自动跟随主题高亮。

| 快捷键 | 作用 |
| --- | --- |
| `Ctrl K` / `Cmd K` | 搜索会话与命令 |
| `Ctrl Shift O` / `Cmd Shift O` | 新建会话 |
| `Ctrl B` / `Cmd B` | 收起 / 展开侧栏 |
| `Ctrl \` / `Cmd \` | 打开 / 关闭右侧工作台面板 |
| `` Ctrl ` `` | 切换到终端标签 |
| `/` | 聚焦输入框 |
| `Esc` | 停止当前运行（输入框聚焦时） |
| `Ctrl Alt P` / `Cmd Alt P` | （VS Code 插件）打开全屏编辑器标签页 |
| `Ctrl Alt L` / `Cmd Alt L` | （VS Code 插件）发送选中代码到对话 |

## 工作区（项目文件夹）与权限

每个会话都可以绑定一个本机项目文件夹（欢迎页中间或顶栏左侧选择器）。绑定后自动解锁：

- **右侧工作台**：文件树与多标签查看器（Markdown 渲染、HTML 沙箱实时预览、代码高亮与编辑保存、图片查看），以及 **改动**（差异对比与一键撤销）、**账本**（科研假说）、**浏览器** 与 **终端** 标签。
- **文件上下文**：在输入框中输入 `@` 联想工作区文件，选中后文件内容会随消息发送给模型；支持直接粘贴截图。
- **项目约定**：若项目根目录存在 `AGENTS.md`（无则尝试 `CLAUDE.md`），会自动注入给各角色作为项目约束。
- **内置工具集**：`list_dir`、`read_file`、`search_files`、`write_file`、`edit_file`、`run_command`（工作目录为项目根目录）。协作模式下发散者仅拥有只读工具，执行者拥有全部工具。
- **多轮记忆**：每一轮的工具操作摘要（读/改文件、执行命令）会自动带入同会话的下一轮。

### 权限级别

| 权限 | 读文件 | 改文件 | 执行命令 |
| --- | --- | --- | --- |
| **只读** | ✅ | ❌ | ❌ |
| **工作区（默认）** | ✅ | ✅ 自动，可撤销 | 每条命令需批准（可选「本次运行都批准」或前缀放行） |
| **完全访问** | ✅ | ✅ | ✅ 自动执行 |

### 自动快照与撤销边界

- 智能体每次修改文件前都会备份原件（`data/snapshots/<run_id>/`）；首次执行命令前还会对整个项目拍快照并在运行结束后比对。
- 一次运行中**项目文件夹内**的全部改动（含命令产生的改动）都可在右侧 **改动** 面板逐文件查看差异并单文件或整轮一键撤销。
- **项目文件夹以外的副作用**（例如全局安装系统包、写入外部路径）无法通过快照撤销，这也是「工作区」权限下命令默认需要逐条确认的原因。

## 执行引擎：内置 vs Codex CLI

当会话绑定了工作区且本机安装了 OpenAI Codex CLI 时，输入框底栏的「选项」里会出现「执行引擎」开关：

- **内置（默认）**：使用 Phynoma 自研工具循环，命令按权限级别逐条批准。
- **Codex**：将实际执行交给 `codex exec`，模型流量依然通过 Phynoma 网关转发。命令运行在 Codex 的系统级沙箱中（工作区权限下仅允许写项目目录且默认断网），无需逐条确认；同会话后续轮次自动续接同一 Codex 会话。
  - 使用隔离配置目录 `data/codex-home`，不读取或污染你个人的 `~/.codex` 配置与历史。
  - 仅在只读模式下引用 `~/.codex/magpie-models.json`（若存在）。

## 模型网关：内置多协议网关与 Magpie 兼容

### 1. 内置网关（默认，开箱即用）

Phynoma 默认启用内置多协议网关（`gateway_mode = builtin`），无需额外部署外部代理即可在左下角「网关配置」中直接添加供应商与路由组：

- **原生 4 协议支持**：OpenAI Chat Completions、OpenAI Responses API、Anthropic Messages、Google Gemini。
- **路由与容灾**：支持命名路由组（`group/<id>`）、同名自动聚合（`auto/<model>`）、多 Key 轮换、失败自动冷却容灾与会话粘性。
- **周期预算与用量落库**：支持按 `5h / day / week / month / total` 设置花费与 Token 上限，并内置面向 Codex CLI 的本地 `/v1/responses` 与 `/v1/chat/completions` 兼容代理。
- **联网搜索**：支持配置 DuckDuckGo（免 Key）、Tavily、Brave、Serper、Exa 或外部 Magpie 搜索。

### 2. 兼容外部 Magpie 网关

如果你本机已在使用 [Magpie](https://github.com/yetone/magpie)，可以在网关设置中**一键导入**供应商、路由组与插件，或直接切换为 `external` 模式复用 Magpie 网关。

外部网关与 Key 的自动发现优先级：

1. 环境变量 `MAGPIE_URL` / `STUDIO_GATEWAY_KEY`
2. 网关 Key 文件 `~/.multiagent-studio/gateway_key`
3. 插件写入的 `~/.multiagent-studio/magpie.json`
4. Magpie `settings.json` 中记录的本机端口
5. 回退默认值 `127.0.0.1:3425` + `magpie-multiagent-studio`

若你在本机 Magpie 中做过手动集成，对应的撤销方式如下：

| Magpie 侧配置 | 撤销方法 |
| --- | --- |
| 暴露 `deepseek-v4-pro` 等隐藏模型 | 在 Magpie 的 Providers → 对应供应商中取消勾选 |
| 新建路由组 `explorer`、`critic`、`executor` | `magpie group rm explorer critic executor` |
| 安装 Agent 插件 `magpie-plugin/studio.agent.js` | `magpie multiagent-studio default`，随后 `magpie plugin rm <插件路径>` |
| 专用网关 Key（存放在 `~/.multiagent-studio/gateway_key`） | `magpie gateway-key remove <gateway-key-id>` 并删除该文件 |

## 成本护栏（三道）

1. **最大轮次**：协作/讨论/科研模式默认限制轮次（界面可调 1–5）。
2. **单次运行预算**：默认 `$1.00`，按实际命中模型价格累计，超限前自动停止下一步。
3. **全局周期预算**：内置网关（或外部 Magpie 网关 Key）强制执行周/日/月预算上限，与应用单次设置独立。

## 本地安全、数据目录与完整卸载

### 本地安全边界

- 后端仅监听回环地址（`127.0.0.1`），校验 `Host` 为 `127.0.0.1` 或 `localhost`，防止 DNS rebinding。
- 所有非 GET 请求必须携带 `X-Studio-Client: 1` 请求头，触发浏览器 CORS 预检以阻断跨站请求。
- HTML 工作区预览经由 `/preview/...` 提供并附带 `Content-Security-Policy: sandbox`，预览页脚本无法访问本地接口。
- VS Code 插件通过 Node 侧宿主直接代理本机 `127.0.0.1` 请求与 SSE 流，不放宽任何浏览器 CORS 策略。
- **零遥测**：Phynoma 不包含自建云后端或遥测上报，所有会话、快照、配置与用量均仅存于本机。

### 本地写入路径

| 安装形态 | 数据、SQLite、快照与自动创建的 `.venv` 目录 |
| --- | --- |
| Windows 桌面端 | `%APPDATA%\Phynoma\data\` |
| macOS 桌面端 | `~/Library/Application Support/Phynoma/data/` |
| Linux 桌面端 | `~/.config/Phynoma/data/` |
| VS Code 插件（`.vsix`） | VS Code 全局扩展存储 `.../globalStorage/phynoma.phynoma/data/` |
| 源码直接运行 | 仓库内 `data/` 与 `backend/.venv/` |
| 可选兼容配置（外部 Magpie / 全局约定） | `~/.multiagent-studio/`（仅在使用外部 Magpie 或全局 `AGENTS.md` 时使用） |

### 干净卸载与还原

- **Windows 桌面端**：在系统「已安装的应用」中卸载 Phynoma（便携版直接删除 `.exe`），如需清除全部本地数据则删除 `%APPDATA%\Phynoma\`。
- **macOS 桌面端**：将 `/Applications/Phynoma.app` 移入废纸篓，如需清除本地数据则执行 `rm -rf "~/Library/Application Support/Phynoma"`。
- **Linux 桌面端**：`.deb` 版执行 `sudo apt remove phynoma`（AppImage / tar.gz 直接删除），如需清除本地数据则执行 `rm -rf ~/.config/Phynoma`。
- **VS Code 插件**：运行 `code --uninstall-extension phynoma.phynoma`，如需清除本地数据则删除对应的 `globalStorage/phynoma.phynoma` 目录。

## 命令行（CLI）用法

在源码或已初始化的 Python 环境中，可直接通过 CLI 运行任务：

```bash
cd backend
# Windows: .venv\Scripts\python  |  macOS/Linux: .venv/bin/python
.venv/bin/python -m studio.cli "你的任务" [--rounds 2] [--verify] [--tools web_search] [--approve] [--budget 1.0]
.venv/bin/python -m studio.cli "简单问题" --mode direct

# 绑定工作区项目目录执行编码任务（默认在终端逐条确认命令）
.venv/bin/python -m studio.cli "给 calc.py 加 add 函数并验证" --mode direct --workspace /path/to/project --permission workspace
```

## 常见问题（FAQ）

- **macOS 首次打开提示「已损坏」或「无法验证开发者」**：由于未购买 Apple Developer 公证签名，拖入 `Applications` 后执行一次 `xattr -cr /Applications/Phynoma.app` 即可。
- **Linux 首次启动创建 `.venv` 失败**：Debian / Ubuntu 需先安装 `sudo apt install python3-venv`；确保本机具备 Python 3.10+（推荐 3.11+）。
- **Linux 平铺窗口管理器（Hyprland / i3 / Sway）无边框异常**：启动时附加 `--native-frame` 或设置环境变量 `STUDIO_NATIVE_FRAME=1`。
- **启动缓慢（首次运行约 20–60 秒）**：桌面端与 `.vsix` 插件首次启动会在独立用户数据目录下自动创建 `.venv` 并安装后端依赖，之后秒开。

## 相关文档

- HTTP / SSE 接口契约：[docs/api-v2.md](./api-v2.md)
- 系统架构、管线与基准评估：[docs/architecture.md](./architecture.md)
- 从源码运行、构建与测试：[docs/development.md](./development.md)
- VS Code 插件详细说明：[vscode-extension/README.md](../vscode-extension/README.md)
