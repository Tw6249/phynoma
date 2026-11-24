import * as vscode from "vscode";
import * as path from "path";
import { BackendManager } from "./backendManager";
import { PhynomaWebviewController } from "./webviewHost";

function formatRelativePath(uri: vscode.Uri): string {
  const folder = vscode.workspace.getWorkspaceFolder(uri);
  if (!folder) return uri.fsPath;
  return path.relative(folder.uri.fsPath, uri.fsPath).replace(/\\/g, "/");
}

export function activate(context: vscode.ExtensionContext): void {
  const backend = new BackendManager(context);

  const statusBar = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 95);
  statusBar.command = "phynoma.openPanel";
  statusBar.text = "$(sparkle) Phynoma";
  statusBar.tooltip = "打开 Phynoma 多智能体工作台";
  statusBar.show();

  const updateStatusBar = (state: string) => {
    if (state === "running") {
      statusBar.text = "$(sync~spin) Phynoma 运行中";
      statusBar.tooltip = "Phynoma 正在执行任务（点击切换工作台）";
    } else if (state === "attention") {
      statusBar.text = "$(bell-dot) Phynoma 等待确认";
      statusBar.tooltip = "Phynoma 等待你批准操作或回答问题";
    } else {
      statusBar.text = "$(sparkle) Phynoma";
      statusBar.tooltip = "打开 Phynoma 多智能体工作台";
    }
  };

  const controller = new PhynomaWebviewController(context, backend, updateStatusBar);

  context.subscriptions.push(
    backend,
    controller,
    statusBar,
    vscode.window.registerWebviewViewProvider(PhynomaWebviewController.sidebarViewId, controller, {
      webviewOptions: { retainContextWhenHidden: true },
    }),
    vscode.commands.registerCommand("phynoma.openPanel", () => controller.openPanel()),
    vscode.commands.registerCommand("phynoma.focusSidebar", () => controller.focusSidebar()),
    vscode.commands.registerCommand("phynoma.newChat", () =>
      controller.dispatchToActiveView({ type: "command", command: "newChat" }, true),
    ),
    vscode.commands.registerCommand("phynoma.openSettings", () =>
      controller.dispatchToActiveView({ type: "command", command: "openSettings" }, true),
    ),
    vscode.commands.registerCommand("phynoma.restartBackend", async () => {
      await vscode.window.withProgress(
        { location: vscode.ProgressLocation.Notification, title: "正在重启 Phynoma 本地后端…" },
        async () => {
          const ok = await backend.restart();
          await controller.reloadAll();
          if (ok) {
            void vscode.window.showInformationMessage("Phynoma 本地后端已重启。");
          } else {
            void vscode.window.showErrorMessage("Phynoma 后端重启失败，请查看输出面板「Phynoma」。");
          }
        },
      );
    }),
    vscode.commands.registerCommand("phynoma.showLogs", () => {
      backend.output.show(true);
    }),
    vscode.commands.registerCommand("phynoma.sendSelection", async () => {
      const editor = vscode.window.activeTextEditor;
      if (!editor) return;
      const sel = editor.selection;
      const selectedText = editor.document.getText(sel);
      if (!selectedText.trim()) {
        void vscode.window.showInformationMessage("请先在编辑器中选中一段代码。");
        return;
      }
      const rel = formatRelativePath(editor.document.uri);
      const startLine = sel.start.line + 1;
      const endLine = sel.end.line + 1;
      const lang = editor.document.languageId || "";
      const snippet = `文件 \`${rel}\`（第 ${startLine}-${endLine} 行）：\n\`\`\`${lang}\n${selectedText}\n\`\`\``;
      await controller.dispatchToActiveView(
        { type: "seedComposer", text: snippet, append: true, focus: true },
        true,
      );
    }),
    vscode.commands.registerCommand("phynoma.addActiveFile", async (resource?: vscode.Uri) => {
      const targetUri = resource ?? vscode.window.activeTextEditor?.document.uri;
      if (!targetUri || targetUri.scheme !== "file") return;
      const rel = formatRelativePath(targetUri);
      await controller.dispatchToActiveView(
        { type: "seedComposer", text: `@${rel} `, append: true, focus: true },
        true,
      );
    }),
    vscode.window.onDidChangeActiveColorTheme((theme) => {
      const syncTheme = vscode.workspace.getConfiguration("phynoma").get<boolean>("syncTheme", true);
      if (!syncTheme) return;
      const isDark = theme.kind === vscode.ColorThemeKind.Dark || theme.kind === vscode.ColorThemeKind.HighContrast;
      controller.broadcastEvent({ type: "theme", isDark });
    }),
    vscode.workspace.onDidChangeWorkspaceFolders(() => {
      const autoBind = vscode.workspace.getConfiguration("phynoma").get<boolean>("autoBindWorkspace", true);
      if (!autoBind) return;
      const first = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath ?? null;
      controller.broadcastEvent({ type: "workspace", path: first });
    }),
  );
}

export function deactivate(): void {
  // 所有资源由 context.subscriptions 自动释放
}
