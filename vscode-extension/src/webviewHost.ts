import * as vscode from "vscode";
import * as crypto from "crypto";
import * as fs from "fs";
import * as path from "path";
import { BackendManager } from "./backendManager";
import { buildWebviewHtml } from "./htmlBuilder";
import { createBridgeScript } from "./webviewBridgeScript";

const STORAGE_STATE_KEY = "phynoma.webviewStorage.v1";

// @phynoma-splash-svg:start
const SPLASH_LOGO_SVG = "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 100 100\" fill=\"none\"><defs><linearGradient id=\"bg\" x1=\"10\" y1=\"90\" x2=\"90\" y2=\"10\" gradientUnits=\"userSpaceOnUse\"><stop offset=\"0%\" stop-color=\"#EDF1FF\"/><stop offset=\"50%\" stop-color=\"#F4FDFA\"/><stop offset=\"100%\" stop-color=\"#DFFAF0\"/></linearGradient><radialGradient id=\"hl\" cx=\"30\" cy=\"20\" r=\"65\" gradientUnits=\"userSpaceOnUse\"><stop offset=\"0%\" stop-color=\"#FFFFFF\" stop-opacity=\"0.5\"/><stop offset=\"100%\" stop-color=\"#FFFFFF\" stop-opacity=\"0\"/></radialGradient><linearGradient id=\"g\" x1=\"14\" y1=\"86\" x2=\"86\" y2=\"14\" gradientUnits=\"userSpaceOnUse\"><stop offset=\"0%\" stop-color=\"#4F46E5\"/><stop offset=\"52%\" stop-color=\"#0D9488\"/><stop offset=\"100%\" stop-color=\"#059669\"/></linearGradient></defs><rect x=\"3\" y=\"3\" width=\"94\" height=\"94\" rx=\"21.62\" fill=\"url(#bg)\" stroke=\"#0F766E\" stroke-opacity=\"0.16\" stroke-width=\"1\"/><rect x=\"3\" y=\"3\" width=\"94\" height=\"94\" rx=\"21.62\" fill=\"url(#hl)\"/><g transform=\"translate(10.00,10.00) scale(0.8)\"><circle cx=\"43.50\" cy=\"48.50\" r=\"6.2\" fill=\"url(#g)\"/><path d=\"M 22.50 85.50 L 22.50 48.50 A 21 21 0 1 1 43.50 69.50\" stroke=\"url(#g)\" stroke-width=\"5.6\" stroke-linecap=\"round\" stroke-linejoin=\"round\"/><path d=\"M 22.57 21.71 A 34 34 0 0 1 67.12 72.96\" stroke=\"url(#g)\" stroke-width=\"5.6\" stroke-linecap=\"round\"/><path d=\"M 58.40 79.06 A 34 34 0 0 1 45.87 82.42\" stroke=\"url(#g)\" stroke-width=\"5.6\" stroke-linecap=\"round\"/></g></svg>";
// @phynoma-splash-svg:end

export type HostEvent =
  | { type: "theme"; isDark: boolean }
  | { type: "workspace"; path: string | null }
  | { type: "seedComposer"; text: string; append?: boolean; focus?: boolean }
  | { type: "command"; command: "newChat" | "openSettings" | "focusComposer" | "toggleSidebar" | "togglePanel" };

interface WebviewBinding {
  id: string;
  viewMode: "sidebar" | "panel";
  webview: vscode.Webview;
  streams: Map<string, () => void>;
  disposables: vscode.Disposable[];
  ready: boolean;
}

function isVsCodeDarkTheme(theme: vscode.ColorTheme): boolean {
  return theme.kind === vscode.ColorThemeKind.Dark || theme.kind === vscode.ColorThemeKind.HighContrast;
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export class PhynomaWebviewController implements vscode.WebviewViewProvider, vscode.Disposable {
  public static readonly sidebarViewId = "phynoma.sidebarView";

  private readonly bindings = new Map<string, WebviewBinding>();
  private sidebarView: vscode.WebviewView | null = null;
  private panel: vscode.WebviewPanel | null = null;
  private pendingEvents: HostEvent[] = [];

  constructor(
    private readonly context: vscode.ExtensionContext,
    private readonly backend: BackendManager,
    private readonly onTaskbarState: (state: string) => void,
  ) {}

  resolveWebviewView(webviewView: vscode.WebviewView): void {
    this.sidebarView = webviewView;
    webviewView.onDidDispose(() => {
      if (this.sidebarView === webviewView) this.sidebarView = null;
    });
    void this.mountWebview("sidebar", "sidebar", webviewView.webview, webviewView.onDidDispose.bind(webviewView));
  }

  async openPanel(): Promise<void> {
    if (this.panel) {
      this.panel.reveal(vscode.ViewColumn.Active);
      return;
    }
    const panel = vscode.window.createWebviewPanel(
      "phynoma.panel",
      "Phynoma",
      vscode.ViewColumn.One,
      {
        enableScripts: true,
        retainContextWhenHidden: true,
        localResourceRoots: this.localResourceRoots(),
      },
    );
    const iconPath = path.join(this.context.extensionPath, "media", "icon.png");
    if (fs.existsSync(iconPath)) {
      panel.iconPath = vscode.Uri.file(iconPath);
    }
    this.panel = panel;
    panel.onDidDispose(() => {
      if (this.panel === panel) this.panel = null;
    });
    await this.mountWebview("panel", "panel", panel.webview, panel.onDidDispose.bind(panel));
  }

  async focusSidebar(): Promise<void> {
    await vscode.commands.executeCommand("workbench.view.extension.phynoma");
    this.sidebarView?.show?.(true);
  }

  async dispatchToActiveView(ev: HostEvent, ensureVisible = false): Promise<void> {
    if (ensureVisible && !this.panel && !this.sidebarView) {
      await this.focusSidebar();
    }
    const target = this.pickTargetBinding();
    if (!target || !target.ready) {
      this.pendingEvents.push(ev);
      return;
    }
    void target.webview.postMessage({ type: "host:event", event: ev });
  }

  broadcastEvent(ev: HostEvent): void {
    for (const binding of this.bindings.values()) {
      if (binding.ready) {
        void binding.webview.postMessage({ type: "host:event", event: ev });
      }
    }
  }

  async reloadAll(): Promise<void> {
    if (this.sidebarView) {
      await this.renderIntoWebview("sidebar", this.sidebarView.webview);
    }
    if (this.panel) {
      await this.renderIntoWebview("panel", this.panel.webview);
    }
  }

  private pickTargetBinding(): WebviewBinding | null {
    if (this.panel && this.panel.active) {
      const panelBinding = this.bindings.get("panel");
      if (panelBinding) return panelBinding;
    }
    if (this.sidebarView && this.sidebarView.visible) {
      const sideBinding = this.bindings.get("sidebar");
      if (sideBinding) return sideBinding;
    }
    return this.bindings.get("panel") ?? this.bindings.get("sidebar") ?? null;
  }

  private localResourceRoots(): vscode.Uri[] {
    const roots: vscode.Uri[] = [vscode.Uri.file(path.join(this.context.extensionPath, "media"))];
    const webDist = this.backend.resolveWebDistDir();
    if (webDist) roots.push(vscode.Uri.file(webDist));
    return roots;
  }

  private activeWorkspacePath(): string | null {
    const autoBind = vscode.workspace.getConfiguration("phynoma").get<boolean>("autoBindWorkspace", true);
    if (!autoBind) return null;
    const activeUri = vscode.window.activeTextEditor?.document.uri;
    if (activeUri) {
      const folder = vscode.workspace.getWorkspaceFolder(activeUri);
      if (folder) return folder.uri.fsPath;
    }
    return vscode.workspace.workspaceFolders?.[0]?.uri.fsPath ?? null;
  }

  private async mountWebview(
    id: string,
    viewMode: "sidebar" | "panel",
    webview: vscode.Webview,
    onDispose: (listener: () => void) => vscode.Disposable,
  ): Promise<void> {
    this.cleanupBinding(id);

    webview.options = {
      enableScripts: true,
      localResourceRoots: this.localResourceRoots(),
    };

    const binding: WebviewBinding = {
      id,
      viewMode,
      webview,
      streams: new Map(),
      disposables: [],
      ready: false,
    };
    this.bindings.set(id, binding);

    const msgSub = webview.onDidReceiveMessage((msg) => {
      void this.handleMessage(binding, msg);
    });
    binding.disposables.push(msgSub);

    onDispose(() => {
      this.cleanupBinding(id);
    });

    await this.renderIntoWebview(id, webview);
  }

  private cleanupBinding(id: string): void {
    const existing = this.bindings.get(id);
    if (!existing) return;
    for (const stop of existing.streams.values()) {
      try {
        stop();
      } catch {
        /* ignore */
      }
    }
    existing.streams.clear();
    for (const d of existing.disposables) {
      try {
        d.dispose();
      } catch {
        /* ignore */
      }
    }
    this.bindings.delete(id);
  }

  private async renderIntoWebview(id: string, webview: vscode.Webview): Promise<void> {
    const binding = this.bindings.get(id);
    if (!binding) return;
    binding.ready = false;

    const webDist = this.backend.resolveWebDistDir();
    if (!webDist) {
      webview.html = this.buildErrorHtml(
        "未找到前端构建产物",
        "请先在仓库 frontend/ 目录执行 npm run build，或在 vscode-extension/ 目录执行 npm run build。",
      );
      return;
    }

    const quickHealth = await this.backend.fetchHealth(500);
    if (!quickHealth || (quickHealth.api_version ?? 0) < 2 || quickHealth.stale) {
      webview.html = this.buildLoadingHtml();
    }

    const backendOk = await this.backend.ensureRunning();
    if (!backendOk) {
      const root = this.backend.resolveProjectRoot();
      const detail =
        this.backend.lastError ||
        (root
          ? `后端未能在 ${this.backend.baseUrl} 启动，请查看输出面板「Phynoma」或 data/server.log。`
          : "未能自动定位 Phynoma 后端目录（backend/）。请重新安装完整 .vsix，或在设置中配置 phynoma.projectRoot。");
      webview.html = this.buildErrorHtml("Phynoma 本地后端未就绪", detail);
      return;
    }

    const indexPath = path.join(webDist, "index.html");
    const indexHtml = fs.readFileSync(indexPath, "utf8");
    const nonce = crypto.randomBytes(16).toString("base64");

    let previewOrigin = this.backend.baseUrl;
    try {
      const external = await vscode.env.asExternalUri(vscode.Uri.parse(this.backend.baseUrl));
      previewOrigin = external.toString(true).replace(/\/+$/, "");
    } catch {
      /* 本地直连兜底 */
    }

    const storage = this.context.globalState.get<Record<string, string>>(STORAGE_STATE_KEY, {});
    const syncTheme = vscode.workspace.getConfiguration("phynoma").get<boolean>("syncTheme", true);
    const bootstrapScript = createBridgeScript({
      platform: process.platform,
      viewMode: binding.viewMode,
      backendOrigin: previewOrigin,
      initialWorkspace: this.activeWorkspacePath(),
      isDark: syncTheme ? isVsCodeDarkTheme(vscode.window.activeColorTheme) : true,
      storage,
    });

    webview.html = buildWebviewHtml({
      indexHtml,
      cspSource: webview.cspSource,
      nonce,
      previewOrigin,
      resolveAssetUri: (relPath) => webview.asWebviewUri(vscode.Uri.file(path.join(webDist, relPath))).toString(),
      bootstrapScript,
    });
  }

  private buildLoadingHtml(): string {
    return `<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline';" />
  <style>
    body {
      margin: 0;
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      background: var(--vscode-editor-background, #111318);
      color: var(--vscode-editor-foreground, #e5e7eb);
      font-family: var(--vscode-font-family, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif);
      padding: 20px;
      box-sizing: border-box;
      text-align: center;
    }
    .box { max-width: 340px; }
    .brand { width: 52px; height: 52px; margin: 0 auto 14px; }
    .brand svg { width: 100%; height: 100%; display: block; }
    .spinner {
      width: 24px;
      height: 24px;
      margin: 0 auto 14px;
      border: 2.5px solid var(--vscode-panel-border, rgba(128,128,128,0.28));
      border-top-color: var(--vscode-progressBar-background, #14b8a6);
      border-radius: 50%;
      animation: spin 0.8s linear infinite;
    }
    @keyframes spin { to { transform: rotate(360deg); } }
    h3 { margin: 0 0 6px; font-size: 14px; font-weight: 600; }
    p { margin: 0; font-size: 12.5px; line-height: 1.55; opacity: 0.78; }
  </style>
</head>
<body>
  <div class="box">
    <div class="brand">${SPLASH_LOGO_SVG}</div>
    <div class="spinner"></div>
    <h3>正在启动 Phynoma</h3>
    <p>首次运行会自动创建独立 Python 环境并安装依赖，请稍候（进度见右下角通知或输出面板「Phynoma」）。</p>
  </div>
</body>
</html>`;
  }

  private buildErrorHtml(title: string, detail: string): string {
    const nonce = crypto.randomBytes(16).toString("base64");
    return `<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-${nonce}';" />
  <style>
    body {
      margin: 0;
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      background: var(--vscode-editor-background, #111318);
      color: var(--vscode-editor-foreground, #e5e7eb);
      font-family: var(--vscode-font-family, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif);
      padding: 20px;
      box-sizing: border-box;
    }
    .card {
      max-width: 420px;
      border: 1px solid var(--vscode-panel-border, rgba(128,128,128,0.28));
      border-radius: 12px;
      padding: 20px;
      background: var(--vscode-sideBar-background, rgba(255,255,255,0.03));
    }
    .brand { width: 44px; height: 44px; margin-bottom: 12px; }
    .brand svg { width: 100%; height: 100%; display: block; }
    h3 { margin: 0 0 8px; font-size: 15px; }
    p { margin: 0 0 16px; font-size: 13px; line-height: 1.55; opacity: 0.85; }
    .actions { display: flex; flex-wrap: wrap; gap: 8px; }
    button {
      border: 1px solid var(--vscode-button-border, transparent);
      border-radius: 6px;
      padding: 6px 12px;
      font-size: 12.5px;
      cursor: pointer;
      background: var(--vscode-button-background, #2563eb);
      color: var(--vscode-button-foreground, #ffffff);
    }
    button.secondary {
      background: var(--vscode-button-secondaryBackground, rgba(128,128,128,0.2));
      color: var(--vscode-button-secondaryForeground, inherit);
    }
  </style>
</head>
<body>
  <div class="card">
    <div class="brand">${SPLASH_LOGO_SVG}</div>
    <h3>${escapeHtml(title)}</h3>
    <p>${escapeHtml(detail)}</p>
    <div class="actions">
      <button id="retry">重试连接</button>
      <button id="pick" class="secondary">选择 Phynoma 目录</button>
      <button id="logs" class="secondary">查看日志</button>
    </div>
  </div>
  <script nonce="${nonce}">
    const vscode = acquireVsCodeApi();
    document.getElementById("retry").addEventListener("click", () => vscode.postMessage({ type: "error:retry" }));
    document.getElementById("pick").addEventListener("click", () => vscode.postMessage({ type: "error:pickRoot" }));
    document.getElementById("logs").addEventListener("click", () => vscode.postMessage({ type: "error:logs" }));
  </script>
</body>
</html>`;
  }

  private async handleMessage(binding: WebviewBinding, msg: Record<string, unknown>): Promise<void> {
    if (!msg || typeof msg !== "object") return;
    const type = String(msg.type || "");

    if (type === "webview:ready") {
      binding.ready = true;
      if (this.pendingEvents.length > 0) {
        const queued = this.pendingEvents.splice(0, this.pendingEvents.length);
        for (const ev of queued) {
          void binding.webview.postMessage({ type: "host:event", event: ev });
        }
      }
      return;
    }

    if (type === "error:retry") {
      await this.reloadAll();
      return;
    }
    if (type === "error:logs") {
      this.backend.output.show(true);
      return;
    }
    if (type === "error:pickRoot") {
      const picked = await vscode.window.showOpenDialog({
        canSelectFiles: false,
        canSelectFolders: true,
        canSelectMany: false,
        openLabel: "选择 Phynoma 根目录",
      });
      if (picked && picked[0]) {
        await vscode.workspace
          .getConfiguration("phynoma")
          .update("projectRoot", picked[0].fsPath, vscode.ConfigurationTarget.Global);
        await this.reloadAll();
      }
      return;
    }

    if (type === "storage:set") {
      const key = typeof msg.key === "string" ? msg.key : "";
      if (!key) return;
      const current = { ...this.context.globalState.get<Record<string, string>>(STORAGE_STATE_KEY, {}) };
      if (msg.value == null) delete current[key];
      else current[key] = String(msg.value);
      await this.context.globalState.update(STORAGE_STATE_KEY, current);
      return;
    }

    if (type === "sse:open") {
      const id = String(msg.id || "");
      const url = String(msg.url || "");
      if (!id || !url) return;
      binding.streams.get(id)?.();
      const stop = this.backend.openEventStream(url, {
        onEvent: (event, data) => {
          void binding.webview.postMessage({ type: "sse:event", id, event, data });
        },
        onError: () => {
          binding.streams.delete(id);
          void binding.webview.postMessage({ type: "sse:error", id });
        },
        onEnd: () => {
          binding.streams.delete(id);
          void binding.webview.postMessage({ type: "sse:end", id });
        },
      });
      binding.streams.set(id, stop);
      return;
    }

    if (type === "sse:close") {
      const id = String(msg.id || "");
      const stop = binding.streams.get(id);
      if (stop) {
        binding.streams.delete(id);
        stop();
      }
      return;
    }

    const rpcId = typeof msg.id === "string" ? msg.id : "";
    if (!rpcId) return;

    try {
      let result: unknown = null;
      if (type === "api:request") {
        const reqPath = String(msg.path || "");
        const opts = (msg.opts as { method?: string; headers?: Record<string, string>; body?: string }) || {};
        result = await this.backend.request(reqPath, opts);
      } else if (type === "host:pickFolder") {
        const defaultPath = typeof msg.defaultPath === "string" && fs.existsSync(msg.defaultPath)
          ? vscode.Uri.file(msg.defaultPath)
          : undefined;
        const picked = await vscode.window.showOpenDialog({
          title: "选择项目文件夹",
          defaultUri: defaultPath,
          canSelectFiles: false,
          canSelectFolders: true,
          canSelectMany: false,
        });
        result = picked && picked[0] ? picked[0].fsPath : null;
      } else if (type === "host:openInEditor") {
        const filePath = String(msg.filePath || "");
        const line = typeof msg.line === "number" && msg.line > 0 ? msg.line - 1 : 0;
        if (filePath && fs.existsSync(filePath)) {
          const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(filePath));
          const editor = await vscode.window.showTextDocument(doc, { preview: false });
          if (line > 0) {
            const pos = new vscode.Position(Math.min(line, Math.max(0, doc.lineCount - 1)), 0);
            editor.selection = new vscode.Selection(pos, pos);
            editor.revealRange(new vscode.Range(pos, pos), vscode.TextEditorRevealType.InCenter);
          }
        }
      } else if (type === "host:revealPath") {
        const targetPath = String(msg.targetPath || "");
        if (targetPath && fs.existsSync(targetPath)) {
          await vscode.commands.executeCommand("revealFileInOS", vscode.Uri.file(targetPath));
        }
      } else if (type === "host:openExternal") {
        const url = String(msg.url || "");
        if (/^https?:\/\//i.test(url)) {
          await vscode.env.openExternal(vscode.Uri.parse(url));
        }
      } else if (type === "host:taskbarState") {
        this.onTaskbarState(String(msg.state || "idle"));
      } else if (type === "host:setTheme") {
        result = true;
      } else if (type === "host:restartBackend") {
        await this.backend.restart();
        await this.reloadAll();
      }
      void binding.webview.postMessage({ type: "rpc:result", id: rpcId, result });
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      void binding.webview.postMessage({ type: "rpc:result", id: rpcId, error: message });
    }
  }

  dispose(): void {
    for (const id of [...this.bindings.keys()]) {
      this.cleanupBinding(id);
    }
    this.panel?.dispose();
    this.panel = null;
  }
}
