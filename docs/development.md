# 从源码运行、构建与测试

面向希望本地调试、二次开发或自行打包桌面端 / VS Code 插件的开发者。若只想直接安装使用，请直接前往 [GitHub Releases](https://github.com/Tw6249/phynoma/releases)。

## 环境要求

- **Python 3.11+**（最低 3.10；Linux 需安装 `python3-venv`）
- **Node.js 18+** 与 `npm`

## 一键启动与开发模式

### Windows (PowerShell)

```powershell
# 一键启动（首次自动建 .venv、构建前端）并打开桌面窗口
powershell -ExecutionPolicy Bypass -File scripts\launch.ps1

# 开发模式（后端自动重载 + Vite 热更新，访问 http://localhost:5173）
powershell -ExecutionPolicy Bypass -File scripts\dev.ps1

# 停止后台服务
powershell -ExecutionPolicy Bypass -File scripts\stop.ps1

# 安装桌面快捷方式（可选）
powershell -ExecutionPolicy Bypass -File scripts\install_shortcut.ps1
```

### macOS 与 Linux

```bash
# 一键启动独立桌面窗口（首次自动建 .venv、构建前端并安装 Electron；传 --browser 回退浏览器）
./scripts/launch.sh

# Linux 平铺窗口管理器（Hyprland / i3 / Sway）可启用系统窗口边框
./scripts/launch.sh --native-frame

# 开发模式（加 --electron 可同时拉起桌面端）
./scripts/dev.sh --electron

# 停止后台服务
./scripts/stop.sh

# macOS 安装原生 ~/Applications/Phynoma.app（支持 Spotlight / Dock）与 phynoma 命令
./scripts/install_macos_app.sh

# Linux 安装 .desktop 桌面入口、图标与 phynoma 命令
./scripts/install_linux_desktop.sh
```

## 打包跨平台桌面端安装包（Electron）

打包配置位于 `desktop/`（基于 `electron-builder`）：

```bash
cd desktop
npm install
npm run build:win     # Windows: NSIS 安装包 (x64/arm64) + Portable
npm run build:mac     # macOS: .dmg + .zip (arm64 / x64)
npm run build:linux   # Linux: .AppImage + .deb + .tar.gz (x64 / arm64)
```

## 构建与调试 VS Code 插件

插件源码位于 `vscode-extension/`，完整说明见 [`vscode-extension/README.md`](../vscode-extension/README.md)：

```bash
cd vscode-extension
npm install
npm run build          # 同步前后端并编译 TypeScript
npm run package        # 打包生成独立可分发的 phynoma-*.vsix
npm run install-local  # 打包并直接安装到本机 VS Code
```

断点调试：在 VS Code 中打开 `vscode-extension/` 目录，按 `F5` 启动 Extension Development Host。

## 测试与评估

### 单元测试（离线，不联网）

```bash
cd backend
# Windows: .venv\Scripts\python  |  macOS/Linux: .venv/bin/python
.venv/bin/python -m pytest -q
```

### 价值评估（M1 协作 vs 直答）与编码评估

```bash
cd backend
# 8 题开放任务盲评
.venv/bin/python -m eval.run_eval --judge my-gpt/gpt-6.2-astra

# 10 题带隐藏测试的编码基准
.venv/bin/python -m eval.coding.run_coding_eval --arms agent-deepseek,codex-sol
```

## 品牌与 Logo 参数化定制

Phynoma 的正式视觉标识（Golden Phi / Unfold）以 [`logo/brand.config.json`](../logo/brand.config.json) 为单一数据源（当前定稿：`strokeWidth = 5`、`unfoldSweep = 174°`、`coreRadius = 6`、玉白冰青桌面图标）。

- 在浏览器直接打开 [`logo/studio.html`](../logo/studio.html) 可交互调试线条粗细、展开角、中心奇点与渐变色板。
- 修改 [`logo/brand.config.json`](../logo/brand.config.json) 后运行：
  ```bash
  python scripts/generate_logo.py
  ```
  即可一键重新生成并同步桌面端（`.svg/.png/.ico/.icns` 与启动页）、前端（`Logo.tsx`、Favicon、主题色变量）、VS Code 扩展图标以及 `logo/out/` 全部资产。详见 [`logo/README.md`](../logo/README.md)。
