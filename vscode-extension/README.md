# Phynoma — VS Code 插件

将 **Phynoma（Multi-Agent Studio）** 原生集成到 VS Code 中，支持侧边栏视图与独立编辑器标签页两种使用形态，完整保留智能体、规划、多模型协作、多轮讨论、科研探索、内置模型网关与插件宿主等全部能力。

## 核心特性

- **双视图形态**：既可停靠在左侧 Activity Bar 侧边栏（类似 Codex / Claude Code），也可一键打开全屏编辑器标签页（`Ctrl+Alt+P` / `Cmd+Alt+P`）。
- **零 CORS 降级安全代理**：所有 API 与 SSE 事件流均由扩展宿主在 Node 侧直连本机 `127.0.0.1`，不向任何浏览器源开放 CORS，同时兼容 VS Code Remote（SSH / WSL / Dev Containers）。
- **自动绑定工作区**：自动识别当前打开的 VS Code 项目文件夹并绑定为 Phynoma 工作区。
- **编辑器联动**：
  - 选中代码右键「Phynoma: 发送选中代码到对话」（或 `Ctrl+Alt+L` / `Cmd+Alt+L`）。
  - 在编辑器或资源管理器右键「Phynoma: 引用当前文件到对话」。
  - 在 Phynoma 右侧文件查看器点击 **VS Code** 按钮，直接跳回 VS Code 原生编辑器打开文件。
- **主题与状态栏同步**：自动跟随 VS Code 浅色/深色主题，底部状态栏实时显示运行中/等待确认状态。
- **跨平台**：支持 Windows、macOS、Linux。

## 构建与安装

### 方式一：直接从 GitHub Releases 安装（推荐，无需克隆仓库）

前提：本机已安装 Python 3.10+（推荐 3.11+）。插件已内置完整前端与后端，首次打开侧边栏时会自动创建独立虚拟环境并安装依赖。

```bash
# 从 Releases 下载 phynoma-0.2.0.vsix 后执行：
code --install-extension phynoma-0.2.0.vsix --force
```

也可以在 VS Code 扩展视图右上角 `···` → **从 VSIX 安装…** 选择下载的 `.vsix` 文件。

### 方式二：从源码本地构建

```bash
cd vscode-extension
npm install
npm run build          # 同步前端与后端产物并编译插件 TypeScript
npm run package        # 打包生成独立可分发的 phynoma-0.2.0.vsix
npm run install-local  # 打包并直接安装到本机 VS Code
```

## 调试运行

在 VS Code 中打开 `vscode-extension/` 目录，按 `F5` 即可启动 Extension Development Host 窗口调试。

## 配置项

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `phynoma.backendPort` | `8765` | 本地后端监听端口 |
| `phynoma.projectRoot` | 自动探测 | Phynoma 仓库根目录（包含 `backend/`） |
| `phynoma.pythonPath` | 自动探测 | 自定义 Python 3.11+ 解释器路径 |
| `phynoma.autoStartBackend` | `true` | 打开视图时自动启动本地后端 |
| `phynoma.autoBindWorkspace` | `true` | 自动绑定当前 VS Code 工作区 |
| `phynoma.syncTheme` | `true` | 跟随 VS Code 浅色 / 深色主题 |
