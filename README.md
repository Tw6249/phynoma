<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="logo/out/phynoma-lockup-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="logo/out/phynoma-lockup-light.svg" />
    <img alt="Phynoma — Natural Intelligence" src="logo/out/phynoma-lockup-light.svg" width="340" />
  </picture>

  <p><strong>本地优先的多模型协作与智能体编码工作台</strong><br />在一个界面内自由切换单模型直达编码、多角色评审协作与科研假说证伪，内置多协议网关、自动快照与一键撤销。</p>

  <p>
    <a href="https://github.com/Tw6249/phynoma/releases/tag/v0.2.0"><img alt="Release v0.2.0" src="https://img.shields.io/badge/release-v0.2.0-0D9488?style=flat-square" /></a>
    <a href="#快速上手"><img alt="Platforms" src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-4F46E5?style=flat-square" /></a>
    <a href="./vscode-extension/README.md"><img alt="VS Code Extension" src="https://img.shields.io/badge/VS%20Code-Extension-007ACC?style=flat-square" /></a>
    <a href="./docs/reference.md"><img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-475569?style=flat-square" /></a>
  </p>

  <p>
    <strong>简体中文</strong> · <a href="./README.en.md">English</a>
    &nbsp;&nbsp;|&nbsp;&nbsp;
    <a href="#快速上手">下载与上手</a> · <a href="#适合你吗">适合谁用</a> · <a href="#文档导航">完整文档</a>
  </p>
</div>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/hero-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/hero-light.png" />
    <img alt="Phynoma 工作台界面：多角色协作、公式渲染与右侧实时 Diff 撤销面板" src="docs/assets/hero-light.png" width="100%" />
  </picture>
</p>

<p align="center"><sub>按项目组织会话、协作执行与 KaTeX 渲染、右侧实时文件差异对比与一键还原（自动适配浅色 / 深色主题）。</sub></p>

## 选择你的入口

| 形态 | 适用场景 | 获取方式 |
| --- | --- | --- |
| **桌面端（Windows / macOS / Linux）** | 独立原生窗口，内置文件树、Diff 撤销、假说账本、HTML 预览与终端 | 前往 [Releases](https://github.com/Tw6249/phynoma/releases/tag/v0.2.0) 下载安装包 |
| **VS Code 插件（`.vsix`）** | 停靠侧边栏或全屏标签，右键直发选中代码、原生跳回编辑器、支持 SSH / WSL | 下载 `phynoma-0.2.0.vsix` 或查看 [`vscode-extension/README.md`](./vscode-extension/README.md) |
| **CLI 与源码开发** | 批处理自动化、模型基准评估或二次开发 | 查看 [`docs/development.md`](./docs/development.md) |

## 适合你吗

**适合使用 Phynoma，如果你：**
- 同时使用多个厂商或中转模型（OpenAI / Anthropic / Gemini / DeepSeek / 本地兼容接口），希望在一个工作台里按角色自由搭配，而不反复切换工具。
- 想把钱花在刀刃上：明确编码用单模型低成本秒出，开放式架构设计、疑难排查或科研实验再启用「发散 → 评审 → 收敛 → 验收」的多视角把关。
- 在意本机安全与可逆性：要求每次改文件都有快照可一键撤销、命令默认逐条审批（或交由 Codex OS 沙箱执行）、所有会话与代码不出本机。

**你可能不需要它，如果：**
- 你只在终端使用单一厂商的官方订阅工具（直接用 `codex` 或 `claude` 更轻量）。
- 你需要云端托管的多人协作 SaaS（Phynoma 纯本机运行，不含云端同步）。

## 快速上手

> **前置依赖**：本机需安装 **Python 3.10+**（推荐 **3.11+**；Linux Debian/Ubuntu 需 `python3-venv`）。首次启动会自动在应用数据目录创建独立 `.venv` 并安装依赖（约 20–60 秒），之后秒开。

### 1. 下载安装（`v0.2.0`）

| 平台 | 推荐安装包 | 其他格式 / 架构 |
| --- | --- | --- |
| **Windows** | [x64 安装版 `.exe`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-win-x64-setup.exe) | [ARM64 安装版](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-win-arm64-setup.exe) · [x64 便携版](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-win-x64-portable.exe) |
| **macOS** | [Apple Silicon `.dmg`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-mac-arm64.dmg) | [Intel `.dmg`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-mac-x64.dmg) · [arm64 `.zip`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-mac-arm64.zip) · [x64 `.zip`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-mac-x64.zip) |
| **Linux** | [x86_64 `.AppImage`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-linux-x86_64.AppImage) · [amd64 `.deb`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-linux-amd64.deb) | [arm64 `.AppImage`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-linux-arm64.AppImage) · [arm64 `.deb`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-linux-arm64.deb) · [x64 `.tar.gz`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-linux-x64.tar.gz) · [arm64 `.tar.gz`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-linux-arm64.tar.gz) |
| **VS Code** | [`phynoma-0.2.0.vsix`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/phynoma-0.2.0.vsix) | 全部校验和：[`SHA256SUMS.txt`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/SHA256SUMS.txt) |

- **VS Code 一键安装**：
  ```bash
  code --install-extension phynoma-0.2.0.vsix --force
  ```
- **macOS 首次打开提示未公证**：拖入 `Applications` 后在终端执行一次 `xattr -cr /Applications/Phynoma.app`。
- **Linux AppImage**：执行 `chmod +x Phynoma-0.2.0-linux-x86_64.AppImage && ./Phynoma-0.2.0-linux-x86_64.AppImage`（Hyprland / i3 / Sway 等平铺窗口管理器可附加 `--native-frame`）。

### 2. 一分钟跑通第一条任务

1. 打开 **Phynoma**（或点击 VS Code 左侧活动栏图标），点击左下角**网关配置**，添加任一模型供应商 API Key——或一键导入本机已有的 [Magpie](https://github.com/yetone/magpie) 配置。
2. 在顶栏绑定一个本机项目文件夹，默认即为**工作区权限**（自动改文件 + 实时快照，执行命令前弹窗确认）。
3. 发出第一条指令：
   - 明确编码任务用 `/direct`（例如：`给 @src/rate_limiter.py 补全边界单测并运行 pytest`）
   - 开放式设计或疑难重构用 `/collab`，由多角色辩论、评审并收敛后再落地修改。

<details>
<summary>想从源码直接运行？（需 Python 3.11+ 与 Node.js 18+）</summary>

```powershell
# Windows (PowerShell)
powershell -ExecutionPolicy Bypass -File scripts\launch.ps1
```

```bash
# macOS / Linux
./scripts/launch.sh
```

完整开发模式、单元测试与打包说明见 [`docs/development.md`](./docs/development.md)。

</details>

## 核心能力

- **五种模式按复杂度切换**：内置 `智能体 /direct`、`规划执行 /plan`、`多轮讨论 /discuss`、`协作执行 /collab` 与 `科研探索 /research`。编码基准中单模型直达耗时与成本降低一个数量级，开放式规划任务中多角色协作显著提升边界完整度（数据见 [`docs/architecture.md`](./docs/architecture.md)）。
- **内置四协议网关与三道预算护栏**：原生支持 OpenAI Chat、OpenAI Responses、Anthropic、Gemini 与多 Key 轮换容灾，同时支持外部 Magpie 一键导入；通过最大轮次、单次运行预算（默认 `$1.00`）和全局周期上限防止失控消费。
- **自动快照与整轮一键撤销**：每次写文件前备份原件，首次执行命令前对工作区拍基线快照；右侧**改动**面板提供逐行 Diff 与一键还原，并自动读取项目根目录 `AGENTS.md` / `CLAUDE.md` 作为项目约定。
- **双执行引擎与一体化工作台**：内置工具循环按权限逐条审批命令；若本机装有 OpenAI Codex CLI，可切换至 Codex 系统级沙箱执行（隔离 `data/codex-home`，不污染 `~/.codex`）。右侧集成文件预览、HTML CSP 沙箱、科研假说账本与终端。
- **原生融入 VS Code 工作流**：侧边栏 + 全屏标签双形态，扩展宿主在 Node 侧直连本机回环代理（不放宽浏览器 CORS），支持选中代码直发对话、文件引用与原生编辑器跳转，兼容 Remote SSH / WSL / Dev Containers。

## 本地安全与干净卸载

- **纯本机与零遥测**：本地后端仅绑定 `127.0.0.1`，严格校验 `Host` 与 `X-Studio-Client` 请求头防跨站与 DNS rebinding，HTML 预览强制 `Content-Security-Policy: sandbox`。无自建云后端，无任何遥测上报，API 请求仅直达你配置的模型上游。
- **写入路径透明**：全部 SQLite 会话、文件快照、日志与自动创建的 `.venv` 均集中在单一应用数据目录，不修改系统环境变量或注册全局后台守护：

| 形态 | 数据与 `.venv` 目录 | 完整卸载方式 |
| --- | --- | --- |
| **Windows 桌面端** | `%APPDATA%\Phynoma\data\` | 在系统「已安装的应用」卸载（便携版直接删除），按需删除 `%APPDATA%\Phynoma\` |
| **macOS 桌面端** | `~/Library/Application Support/Phynoma/data/` | 将 `/Applications/Phynoma.app` 移入废纸篓，按需删除该目录 |
| **Linux 桌面端** | `~/.config/Phynoma/data/` | `sudo apt remove phynoma`（或直接删 AppImage / 目录），按需删除 `~/.config/Phynoma/` |
| **VS Code 插件** | `.../globalStorage/phynoma.phynoma/data/` | `code --uninstall-extension phynoma.phynoma`，按需删除该目录 |

> 仅当启用外部 Magpie 兼容模式或全局 `AGENTS.md` 时，才会读取 `~/.multiagent-studio/`。所有撤销步骤详见 [`docs/reference.md`](./docs/reference.md#本地安全数据目录与完整卸载)。

## 文档导航

| 文档 | 内容 |
| --- | --- |
| [`docs/reference.md`](./docs/reference.md) | 全部工作模式、快捷键、工作区权限矩阵、Codex 引擎、内置/外部网关配置、CLI 与 FAQ |
| [`docs/architecture.md`](./docs/architecture.md) | 协作管线与结构化契约、M1 盲评与 10 题编码基准结果、模型探测与已知局限 |
| [`docs/development.md`](./docs/development.md) | 从源码运行、离线单元测试、Electron 跨平台构建与 `.vsix` 打包 |
| [`docs/api-v2.md`](./docs/api-v2.md) | 本地 HTTP / SSE v2 接口契约 |
| [`vscode-extension/README.md`](./vscode-extension/README.md) | VS Code 插件配置项、快捷键与 `F5` 调试说明 |
| [`logo/README.md`](./logo/README.md) | Phynoma 品牌规范、交互预览器（`logo/studio.html`）与全平台 Logo 一键生成器 |

---

<sub>Phynoma · Natural Intelligence — 如果遇到问题或有功能建议，欢迎在 <a href="https://github.com/Tw6249/phynoma/issues">Issues</a> 中反馈，或通过 <a href="./docs/development.md">开发指南</a> 参与改进。</sub>
