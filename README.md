# Phynoma

本地优先的多模型协作工作台，所有模型调用经由本机的 [Magpie](https://github.com/yetone/magpie) 网关。界面是桌面编码助手风格的 Web 应用，可用 Edge 应用模式作为独立窗口运行。

两种模式：

- **智能体**：单个模型直接在你的项目文件夹里干活，读写文件、执行命令。
- **协作**：发散 → 评审 ↔ 修订 → 收敛为规格书 →（审批）→ 执行者动手 →（验收）。

## 界面

参照 Codex 桌面端和 Magpie 的交互：

- **侧栏**按项目分组列出会话（没有项目的归入「聊天」），底部是 Magpie 连接状态和本周预算；点开可看供应商余额、切换浅色 / 深色 / 跟随系统、查看快捷键。
- **对话**：每轮的中间过程收进一行「用时 X ›」——协作的发散 / 评审 / 收敛 / 验收、读了哪些文件（连续浏览合并成一行）、跑了哪些命令（点开看输出）、中途的说明文字。运行中自动展开并实时显示「正在做什么」，完成后折叠，只留最终回答、改动卡片和成本。需要批准的命令直接在记录里弹出确认卡。
- **输入框底栏**：`+`（引用文件、换项目、联网搜索）· 工作方式（协作 / 智能体）· 权限 · 选项（预设、辩论轮次、审批、验收、联网、执行引擎、预算）· 右侧是模型（智能体）或阵容（协作）。
- 回答里的公式（`$…$`、`\(…\)`、`\[…\]`）用 KaTeX 渲染，代码块随主题高亮。

| 快捷键 | 作用 |
| --- | --- |
| `Ctrl K` | 搜索会话与命令 |
| `Ctrl Shift O` | 新聊天 |
| `Ctrl B` | 收起 / 展开侧栏 |
| `Ctrl \` | 右侧面板 |
| `` Ctrl ` `` | 终端 |
| `/` | 聚焦输入框 |
| `Esc` | 停止运行（输入框内） |

## 工作区（项目文件夹）

每个会话可以绑定一个本机文件夹（欢迎页中间或顶栏左侧的项目选择器）。绑定后：

- **右侧面板**：文件树和多标签查看器（Markdown 渲染、HTML 实时预览、代码高亮且可编辑保存、图片），另有「改动」（智能体改动的差异与撤销）、「浏览器」和「终端」三个标签。
- **输入框里输入 `@`** 可联想工作区文件，选中的文件内容会随消息一起发给模型。
- **智能体工具**：`list_dir`、`read_file`、`search_files`、`write_file`、`edit_file`、`run_command`（PowerShell，工作目录是项目根目录）。协作模式下发散者只有只读工具，执行者有全部工具。

| 权限 | 读文件 | 改文件 | 执行命令 |
| --- | --- | --- | --- |
| 只读 | ✅ | ❌ | ❌ |
| 工作区（默认） | ✅ | ✅ 自动，可撤销 | 每条都要你批准（可选「本次运行都批准」） |
| 完全访问 | ✅ | ✅ | ✅ 自动 |

- 智能体每次修改文件前都会保存原件（`data/snapshots/<run_id>/`）；第一次执行命令前还会给整个项目拍一次快照，结束时对比。所以一次运行里**项目文件夹内**的全部改动（包括命令造成的）都能在「改动」里看到并一键撤销。**项目文件夹以外的副作用（例如往系统里安装包）无法撤销**，这正是命令默认需要批准的原因。
- 项目根目录有 `AGENTS.md`（没有则 `CLAUDE.md`）时，会作为「项目约定」交给所有角色。
- 多轮对话时，每一轮的操作记录（读/改了哪些文件、跑了哪些命令）会带进下一轮，智能体记得自己做过什么。

### 执行引擎：内置 或 Codex

选了工作区、且本机装了 Codex CLI 时，输入框底栏的「选项」（滑杆图标）里会出现「执行引擎」切换：

- **内置**：本应用自己的工具循环，命令逐条经你批准。
- **Codex**：把「动手」交给 OpenAI Codex CLI（`codex exec`），模型仍然经由 Magpie。命令在 Codex 的系统级沙箱里运行（工作区权限下只能写项目文件夹、默认断网），不逐条询问。同一会话里的后续消息会续接同一个 Codex 会话。
  - 使用独立的配置目录 `data/codex-home`：不读你的 `~/.codex` 配置，不加载你装的插件和 MCP 服务器，会话记录也不会混进你自己的 Codex 历史。
  - 引用 Magpie 为 Codex 生成的模型目录（`~/.codex/magpie-models.json`，只读）。缺少它时 Codex 会用降级元数据，实测补丁工具连续失败，速度慢一倍以上。
- 文件路径都限定在工作区内，越界即拒绝。
- 写文件时保留原有换行风格（CRLF / LF）；能读 UTF-8 和 GB18030，写回统一为 UTF-8。

### 本地安全

后端能读写文件、执行命令，所以只接受本机页面的请求：

- `Host` 必须是 `127.0.0.1` 或 `localhost`，防 DNS rebinding。
- 所有非 GET 请求必须带 `X-Studio-Client: 1` 请求头，迫使其他网页的跨站请求先过 CORS 预检，从而被拦下。
- HTML 预览走 `/preview/...`，响应头带 `Content-Security-Policy: sandbox`。即使页面被顶层打开，里面的脚本也是不透明源，调不了本地接口。

接口契约见 [docs/api-v2.md](docs/api-v2.md)。

设计依据见 [规划方案.md](规划方案.md)，背景讨论见 [原始对话.md](原始对话.md)。

## 快速开始

### 方式一：直接从 Releases 下载安装（推荐）

前提：本机已安装 **Python 3.10+**（推荐 3.11+；Linux 需包含 `python3-venv`）。首次启动会自动在独立用户数据目录中初始化虚拟环境并安装依赖；内置模型网关开箱即用，也兼容外部 Magpie。

- **Windows**：在 [Releases](https://github.com/Tw6249/phynoma/releases) 下载 `Phynoma-*-win-x64-setup.exe`（安装版）、`Phynoma-*-win-x64-portable.exe`（便携版）或 `*-win-arm64-setup.exe`。
- **macOS**：下载 `Phynoma-*-mac-arm64.dmg`（Apple Silicon）或 `Phynoma-*-mac-x64.dmg`（Intel）；若首次打开提示未签名，在终端执行 `xattr -cr /Applications/Phynoma.app`。
- **Linux**：下载 `.AppImage`、`sudo apt install ./Phynoma-*.deb` 或 `sudo dnf install ./Phynoma-*.rpm`。
- **VS Code 插件**：下载 `phynoma-*.vsix`（已内置前后端，无需克隆仓库），运行：
  ```bash
  code --install-extension phynoma-*.vsix --force
  ```

### 方式二：从源码运行与构建

前提：Python 3.11+，Node 18+。

#### Windows

### Windows

```powershell
# 一键启动（首次会建虚拟环境、构建前端），打开独立窗口
powershell -ExecutionPolicy Bypass -File scripts\launch.ps1
# 停止后台服务
powershell -ExecutionPolicy Bypass -File scripts\stop.ps1
# 桌面快捷方式（可选）
powershell -ExecutionPolicy Bypass -File scripts\install_shortcut.ps1
# 开发模式（后端自动重载 + Vite 热更新，访问 http://localhost:5173）
powershell -ExecutionPolicy Bypass -File scripts\dev.ps1
```

### macOS 与 Linux

```bash
# 一键启动独立桌面窗口（首次自动建 .venv、构建前端并安装 Electron；传 --browser 可回退浏览器）
./scripts/launch.sh
# Linux 若使用平铺窗口管理器（Hyprland / i3 / Sway），可加 --native-frame 使用系统边框
./scripts/launch.sh --native-frame
# 停止后台服务
./scripts/stop.sh
# 开发模式（加 --electron 可同时拉起桌面端）
./scripts/dev.sh --electron

# macOS 安装原生 ~/Applications/Phynoma.app（支持 Spotlight / Launchpad / Dock）与 phynoma 命令
./scripts/install_macos_app.sh
# Linux 安装 .desktop 桌面入口、hicolor 图标与 phynoma 命令
./scripts/install_linux_desktop.sh
```

打包各平台独立安装包（`desktop/`，基于 `electron-builder`）：

```bash
cd desktop && npm install
npm run build:mac     # macOS: .dmg + .zip (arm64 / x64)
npm run build:linux   # Linux: .AppImage + .deb + .rpm (x64 / arm64)
npm run build:win     # Windows: NSIS 安装包 + Portable
```

### VS Code 插件

插件源码位于 `vscode-extension/`，提供左侧 Activity Bar 侧边栏视图与全屏编辑器标签页两种形态，自动绑定当前 VS Code 工作区、跟随主题、支持右键发送选中代码与跳转原生编辑器打开文件。

```bash
cd vscode-extension
npm install
npm run package        # 构建并打包生成 phynoma-0.2.0.vsix
npm run install-local  # 打包并直接安装到本机 VS Code
```

开发调试：在 VS Code 中打开 `vscode-extension/` 目录按 `F5` 启动 Extension Development Host。

只用命令行：

```powershell
cd backend
.venv\Scripts\python -m studio.cli "你的任务" [--rounds 2] [--verify] [--tools web_search] [--approve] [--budget 1.0]
.venv\Scripts\python -m studio.cli "简单问题" --mode direct
# 在项目文件夹里干活（命令执行前会在终端里问你）
.venv\Scripts\python -m studio.cli "给 calc.py 加 add 函数并验证" --mode direct --workspace D:\code\proj [--permission read_only|workspace|full]
```

## 结构

```text
backend/
  studio/core/      编排内核（纯 Python，无框架）
    gateway.py        Magpie 客户端：发现、目录、流式/结构化调用、路由追踪、额度、预算
    contracts.py      Pydantic 契约：Verdict / ExecutionSpec / Verification / RunConfig
    roles.py          各角色的消息构造（上下文隔离在这里落实）
    pipeline.py       deliberate() 与 execute() 两段式状态机，以事件形式发出一切
    tools.py          智能体工具：Magpie 搜索 MCP + 工作区文件读写 + 命令执行（按角色、权限裁剪）
  studio/workspace/ 工作区：文件访问（fs.py）、改动快照与撤销（changes.py）、命令执行（proc.py）
  studio/store/     SQLite：会话、运行、事件日志、预设
  studio/api/       FastAPI：REST + 可续读的 SSE、工具审批、终端；托管 frontend/dist
  studio/cli.py     命令行入口
  prompts/          五个角色的提示词（改提示词不用改代码）
  eval/             价值评估：协作 vs 直答，盲评文件
  tests/            单元测试（假网关，不联网）
frontend/           React + Vite + TS + Tailwind
desktop/            Electron 跨平台桌面壳（Windows Mica / macOS Vibrancy & 交通灯 / Linux 原生图标与打包配置）
vscode-extension/   VS Code 插件（侧边栏 + 编辑器标签页 + 零 CORS 宿主代理）
magpie-plugin/      Magpie Agent 插件
scripts/            Windows (.ps1) 与 Linux/macOS (.sh) 启动、停止、开发、安装脚本与图标生成
```

## 管线

| 角色 | 默认模型（路由组） | 输入 | 输出 |
| --- | --- | --- | --- |
| 发散 | `group/explorer`：GPT-6.2 Sol → KDY Sol → DeepSeek Pro | 任务、会话上下文、（上一稿 + 评审意见） | Markdown 方案，流式 |
| 评审 | `group/critic`：DeepSeek V4 Pro → GPT-6.2 Astra | 任务、当前稿 | `Verdict`（分数 + 分级问题） |
| 收敛 | `group/critic`（推理强度 low） | 终稿 + 最后一次评审 + 执行者有哪些工具 | `ExecutionSpec` |
| 执行 | `group/executor`：DeepSeek Flash → GPT-6.2 Sol | **只有规格书** | 交付物，流式，可用工具 |
| 验收（可选） | 同收敛 | 验收标准 + 交付物 | 逐条核对；不过关返工一次 |

- 是否放行由代码决定：`score ≥ 阈值（默认 7）且没有 blocking 问题`。
- 达到最大轮次仍未通过时「强制收敛」：收敛者负责消化未解决的问题，修不掉的写进 `unresolved_risks`（代码保证非空），界面标黄。
- 会话上下文只包含之前各轮的「提问 + 最终交付」，从不包含辩论记录。
- 直答模式：单模型流式回答，等同普通聊天。
- 所有角色的系统提示都注入当天日期。

## 在 Magpie 里做过的改动（及撤销方法）

| 改动 | 撤销 |
| --- | --- |
| 放出 DeepSeek 未暴露的 `deepseek-v4-pro` | 在 Magpie 的 Providers → DeepSeek 里取消勾选该模型 |
| 新建路由组 `explorer`、`critic`、`executor` | `magpie group rm explorer critic executor` |
| 安装 Agent 插件 `magpie-plugin/studio.agent.js`，并在 Agents 页连接（默认模型 `group/critic`） | `magpie multiagent-studio default`，再 `magpie plugin rm <插件路径>` |
| 网关 Key `multiagent-studio`：每周 $5 上限，允许查看额度；Key 本体存在 `~/.multiagent-studio/gateway_key` | `magpie gateway-key remove 667e793aac55d82170b9247e`，删除该文件 |

后端找网关与 Key 的顺序：`MAGPIE_URL` / `STUDIO_GATEWAY_KEY` 环境变量 → 网关 Key 文件 → 插件写入的 `~/.multiagent-studio/magpie.json` → Magpie `settings.json` 的端口 → `127.0.0.1:3425` + `magpie-multiagent-studio`。

## 成本护栏（三道）

1. 最大轮次（默认 2，界面可调 1–5）。
2. 单次运行预算（默认 $1，按 Magpie 目录价格和实际命中的模型计费）；超出时在下一步开始前停止。
3. 网关 Key 每周 $5 上限，由 Magpie 强制执行，与应用无关。

## 测试

```powershell
cd backend
.venv\Scripts\python -m pytest -q
```

## 价值评估（M1 闸门）

```powershell
cd backend
.venv\Scripts\python -m eval.run_eval --judge my-gpt/gpt-6.2-astra
```

8 个日常任务（[eval/tasks.yaml](backend/eval/tasks.yaml)），每题分别跑「评审模型 DeepSeek Pro 单独直答」和「完整协作管线」。GPT-6.2 Astra 作第三方初评，交换 A/B 顺序各评一次，两次不一致记为平。

| 轮次 | 收敛者提示词 | 协作胜 / 直答胜 / 平 | 每题成本（协作 / 直答） | 平均耗时（协作 / 直答） |
| --- | --- | --- | --- | --- |
| v1 | 初版 | 7 / 0 / 1 | $0.095 / $0.011 | 262s / 55s |
| v2 | + 日期、工具感知、验收覆盖、**规格书只写做法** | 4 / 1 / 3 | $0.109 / $0.012 | 304s / 60s |
| v3 | 撤回「只写做法」，其余保留（当前版本） | 7 / 1 / 0 | $0.122 / $0.010 | 342s / 51s |

结论：

- **协作质量明显更好**：边界条件、口径一致性、可验证的检验标准更完整。代价是约 12 倍成本和 6–7 倍耗时，所以简单问题用直答模式。
- **质量主要来自收敛者写出的具体内容**。把内容生成交给廉价执行者（v2）会明显掉分。「廉价执行」的价值在于照规格书落地、调用工具和返工，而不在于替强模型写正文。
- 初评有局限：评审模型本身是 GPT，单次运行，样本只有 8 题。**是否继续投入以你在 `eval/results/<时间>/blind.md` 里的盲评为准**，盲评前不要打开 `key.json`。

## 编码评估

```powershell
cd backend
.venv\Scripts\python -m eval.coding.run_coding_eval [--arms agent-deepseek,codex-sol] [--tasks median-bug] [--repeat 1]
```

10 道带隐藏测试的小项目题（[eval/coding/tasks](backend/eval/coding/tasks)），覆盖修 bug（含跨文件、有可见失败测试）、新功能、多文件 CLI、重构、遵守 AGENTS.md 约定和一道较难的表达式求值。每道题都经过 `validate_tasks.py` 自检：初始代码过不了隐藏测试，参考答案全部通过。走的是和界面完全相同的生产路径，跑完后用隐藏测试打分。

2026-11-21 结果（每组各跑一次）：

| 组合 | 解决 | 每题成本 | 平均耗时 |
| --- | --- | --- | --- |
| 内置智能体 + DeepSeek V4 Pro | **10/10** | **$0.006** | **19s** |
| 内置智能体 + GPT-6.2 Sol | 10/10 | $0.08 | 73s |
| Codex + GPT-6.2 Sol | 10/10 | $0.12 | 89s |
| 协作（默认阵容，执行者 DeepSeek Flash） | 9/10 | $0.09 | 234s |
| 协作 + Codex 执行 | 9/10 | $0.19 | 240s |

注：失败的运行里有 3 次是基础设施问题（中转站临时转发失败、Codex 重连提示被误判为致命错误），已加上自动重试并修复了误判；表里数字已更新为重跑后的结果，只有「协作 + Codex」的 cli-subcommand 还没有重跑。

结论：

- **写代码默认用「智能体」模式 + DeepSeek Pro**：在这批题上和最贵的组合一样全部做对，成本低 20 倍，速度快 4–5 倍。
- **协作模式对这类明确的编码任务没有帮助**，只是更慢更贵。它适合开放式的方案、文案、规划类任务（前面的文字任务评估里胜 7 平 0 负 1）。
- **Codex 引擎的价值在安全和稳健，不在正确率**：命令在系统级沙箱里运行，不需要逐条批准。代价是同模型下 token 用量约为内置的 1.5 倍，系统提示很重。
- **局限**：这批题对现在的模型偏简单，几乎都能做对，所以还区分不出框架在难题上的差距。下一步需要加入更大、更模糊的任务，并每组重复多次来降低随机性。
- AGENTS.md 那道题所有组合都做对了。内置智能体现在会读取 AGENTS.md，但加入这个功能前的成绩没有测，所以这里不声称提升了多少。

## 已知局限与下一步

- 评审者没有工具（发散者在绑定工作区时有只读文件工具，开启搜索时也能联网）：遇到事实类任务，评审会在核实不了的事情上打回（曾把真实存在的 PEP 810 判为可疑）。下一步可以给评审只读工具。
- 终端不是交互式 PTY：每条命令一个进程，不能运行需要键盘输入的程序；开发服务器之类不会自行结束的命令，请在终端标签里运行并手动终止。
- 内置浏览器是 iframe：适合预览本地开发服务器和工作区里的 HTML；很多外部网站禁止被嵌入，需要在外部浏览器打开。
- 协作一次要 3–10 分钟，大部分是推理 token。可以把发散者的推理强度降到 low，或在首轮评审达到 9 分以上时跳过收敛直接执行。
- 「已容灾切换」徽章、补充意见重辩，只在单元测试和界面层面验证过，没有真实场景跑过。
- 前端 JS 包约 580KB，没有做代码分割。

## M0 模型探测结果（2026-11-21）

`scripts/probe_models.py` 的结论：

| 模型 | 严格 JSON Schema | 服从自定义系统提示 | 固定开销（输入 token） |
| --- | --- | --- | --- |
| deepseek/deepseek-v4-pro | ✅ | ✅ | 7 |
| deepseek/deepseek-flash | ✅ | ✅ | 33 |
| my-gpt/gpt-6.2-sol | ✅ | ❌ 自称 Codex | 13 |
| my-gpt/gpt-6.2-astra | ✅ | ⚠️ 时好时坏 | 13 |
| kdy-gpt-l/gpt-6.2-sol | ✅ | ❌ 自称 Codex | **5423** |

两个 GPT 中转站背后都是 Codex 订阅，会注入 Codex 的系统提示，所以需要严格服从角色和契约的评审交给 DeepSeek Pro；发散是自由文本，受影响较小，交给 GPT。所有模型都接受 `temperature`。
