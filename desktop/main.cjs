const { app, BrowserWindow, Menu, dialog, ipcMain, nativeTheme, shell } = require("electron");
const { spawn, spawnSync } = require("child_process");
const crypto = require("crypto");
const fs = require("fs");
const http = require("http");
const os = require("os");
const path = require("path");
const { createUpdater } = require("./updater.cjs");

const IS_WIN = process.platform === "win32";
const IS_MAC = process.platform === "darwin";
const IS_LINUX = process.platform === "linux";

app.setName("Phynoma");

const ROOT = path.resolve(__dirname, "..");
const BACKEND_DIR = process.env.STUDIO_BACKEND_DIR || (
  app.isPackaged ? path.join(process.resourcesPath, "backend") : path.join(ROOT, "backend")
);
const FRONTEND_DIST = process.env.STUDIO_FRONTEND_DIST || (
  app.isPackaged ? path.join(process.resourcesPath, "frontend-dist") : path.join(ROOT, "frontend", "dist")
);
const DATA_DIR = process.env.STUDIO_DATA || (
  app.isPackaged ? path.join(app.getPath("userData"), "data") : path.join(ROOT, "data")
);
const ICON_PATH = path.join(__dirname, "icon.png");

const args = process.argv.slice(2);
const isDev = args.includes("--dev") || process.env.STUDIO_DEV === "1";
const portArgIdx = args.indexOf("--port");
const PORT = Number(
  (portArgIdx >= 0 && args[portArgIdx + 1]) || process.env.STUDIO_PORT || 8765
);
const BACKEND_URL = `http://127.0.0.1:${PORT}`;
const FRONTEND_URL = isDev ? (process.env.STUDIO_DEV_URL || "http://127.0.0.1:5173") : BACKEND_URL;

let mainWindow = null;
let backendProc = null;
let ownedBackend = false;
let isQuitting = false;
let lastBackendError = "";
let loadingInFlight = null;
let updater = null;

function ensureUpdater() {
  if (updater) return updater;
  updater = createUpdater({
    currentVersion: app.getVersion(),
    updatesDir: path.join(DATA_DIR, "updates"),
    onStateChange: (next) => {
      if (mainWindow && !mainWindow.isDestroyed()) {
        mainWindow.webContents.send("studio:update-state", next);
      }
    },
    stopBackend: () => {
      stopOwnedBackend();
    },
    quitApp: () => {
      isQuitting = true;
      app.quit();
    },
    openPath: (p) => shell.openPath(p),
    showItemInFolder: (p) => shell.showItemInFolder(p),
  });
  return updater;
}

function augmentedEnv() {
  const env = {
    ...process.env,
    PYTHONUTF8: "1",
    PYTHONNOUSERSITE: "1",
    STUDIO_DATA: DATA_DIR,
    STUDIO_FRONTEND_DIST: FRONTEND_DIST,
    STUDIO_ELECTRON_NODE: process.execPath,
  };
  if (!IS_WIN) {
    const home = os.homedir();
    const extra = [
      "/opt/homebrew/bin",
      "/opt/homebrew/sbin",
      "/usr/local/bin",
      "/usr/bin",
      "/bin",
      path.join(home, ".local", "bin"),
      path.join(home, ".volta", "bin"),
      path.join(home, ".asdf", "shims"),
      path.join(home, ".npm-global", "bin"),
    ];
    const current = (env.PATH || "").split(path.delimiter).filter(Boolean);
    const merged = [...current];
    for (const dir of extra) {
      if (!merged.includes(dir) && fs.existsSync(dir)) merged.push(dir);
    }
    env.PATH = merged.join(path.delimiter);
  }
  return env;
}

function bundledPythonPath() {
  const exeRel = IS_WIN ? "python.exe" : path.join("bin", "python3");
  const candidates = [];
  if (app.isPackaged) {
    candidates.push(path.join(process.resourcesPath, "python", exeRel));
  }
  const osKey = IS_WIN ? "win" : IS_MAC ? "mac" : "linux";
  const archKey = process.arch === "arm64" ? "arm64" : "x64";
  candidates.push(path.join(__dirname, "runtime", `${osKey}-${archKey}`, exeRel));
  return candidates.find((p) => fs.existsSync(p)) || null;
}

function venvPythonIn(baseDir) {
  const candidates = IS_WIN
    ? [path.join(baseDir, ".venv", "Scripts", "python.exe")]
    : [path.join(baseDir, ".venv", "bin", "python3"), path.join(baseDir, ".venv", "bin", "python")];
  return candidates.find((p) => fs.existsSync(p)) || null;
}

function findSystemPython(env) {
  const candidates = IS_WIN
    ? [
        { cmd: "py", prefixArgs: ["-3.13"] },
        { cmd: "py", prefixArgs: ["-3.12"] },
        { cmd: "py", prefixArgs: ["-3.11"] },
        { cmd: "py", prefixArgs: ["-3"] },
        { cmd: "python", prefixArgs: [] },
        { cmd: "python3", prefixArgs: [] },
      ]
    : [
        { cmd: "python3.13", prefixArgs: [] },
        { cmd: "python3.12", prefixArgs: [] },
        { cmd: "python3.11", prefixArgs: [] },
        { cmd: "python3", prefixArgs: [] },
        { cmd: "python", prefixArgs: [] },
      ];
  if (IS_WIN) {
    const roots = [
      process.env.LOCALAPPDATA ? path.join(process.env.LOCALAPPDATA, "Programs", "Python") : null,
      process.env.ProgramFiles || null,
      "C:\\",
    ].filter(Boolean);
    for (const root of roots) {
      for (const ver of ["Python313", "Python312", "Python311", "Python310"]) {
        const exe = path.join(root, ver, "python.exe");
        if (fs.existsSync(exe)) candidates.push({ cmd: exe, prefixArgs: [] });
      }
    }
  }
  for (const minMinor of [11, 10]) {
    const check = `import sys; raise SystemExit(0 if sys.version_info >= (3, ${minMinor}) else 1)`;
    for (const cand of candidates) {
      const res = spawnSync(cand.cmd, [...cand.prefixArgs, "-c", check], {
        env,
        stdio: "ignore",
        windowsHide: true,
      });
      if (res.status === 0) return cand;
    }
  }
  return null;
}

function requirementsHash(reqFile) {
  return crypto.createHash("sha256").update(fs.readFileSync(reqFile)).digest("hex");
}

function runAsync(cmd, cmdArgs, opts) {
  return new Promise((resolve) => {
    const child = spawn(cmd, cmdArgs, {
      env: opts.env,
      cwd: opts.cwd,
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"],
    });
    let tail = "";
    const append = (buf) => {
      const chunk = buf.toString("utf8");
      tail = (tail + chunk).slice(-4000);
      if (opts.logStream) {
        try {
          opts.logStream.write(chunk);
        } catch {
          /* ignore */
        }
      }
    };
    child.stdout.on("data", append);
    child.stderr.on("data", append);
    child.on("error", (err) => resolve({ code: 1, output: String(err.message || err) }));
    child.on("close", (code) => resolve({ code: code ?? 1, output: tail }));
  });
}

async function ensurePythonExecutable(env, onStatus) {
  if (process.env.STUDIO_PYTHON && fs.existsSync(process.env.STUDIO_PYTHON)) {
    return process.env.STUDIO_PYTHON;
  }
  // 1. 打包桌面端优先使用内置自包含 Python 3.12 运行时（零外部依赖、秒开）
  const bundled = bundledPythonPath();
  if (app.isPackaged && bundled) {
    return bundled;
  }
  const repoVenv = venvPythonIn(BACKEND_DIR);
  if (repoVenv) return repoVenv;
  if (bundled) return bundled;

  const reqFile = path.join(BACKEND_DIR, "requirements.txt");
  const venvDir = path.join(DATA_DIR, ".venv");
  const stampFile = path.join(venvDir, ".deps-hash");
  const expectedHash = fs.existsSync(reqFile) ? requirementsHash(reqFile) : "";
  const existingUserVenv = venvPythonIn(DATA_DIR);
  const storedHash = fs.existsSync(stampFile) ? fs.readFileSync(stampFile, "utf8").trim() : "";

  if (existingUserVenv && (!expectedHash || storedHash === expectedHash)) {
    return existingUserVenv;
  }

  if (app.isPackaged || expectedHash) {
    fs.mkdirSync(DATA_DIR, { recursive: true });
    const logStream = fs.createWriteStream(path.join(DATA_DIR, "server.log"), { flags: "a" });
    try {
      let py = existingUserVenv;
      if (!py) {
        onStatus("正在检测 Python 3.11+ 环境...");
        const sysPy = findSystemPython(env);
        if (!sysPy) {
          throw new Error(
            "未检测到 Python 3.10+（推荐 Python 3.11+）。请先从 python.org 安装 Python 后点击重试。"
          );
        }
        onStatus("首次启动：正在创建独立 Python 虚拟环境...");
        logStream.write(`\n[bootstrap] Creating venv with ${sysPy.cmd} ${sysPy.prefixArgs.join(" ")}\n`);
        const created = await runAsync(sysPy.cmd, [...sysPy.prefixArgs, "-m", "venv", venvDir], {
          env,
          cwd: DATA_DIR,
          logStream,
        });
        py = venvPythonIn(DATA_DIR);
        if (created.code !== 0 || !py) {
          try {
            fs.rmSync(venvDir, { recursive: true, force: true });
          } catch {
            /* ignore */
          }
          throw new Error(`创建 Python 虚拟环境失败（退出码 ${created.code}）。请查看日志排查（Linux 需确保已安装 python3-venv）。`);
        }
      }

      if (expectedHash && storedHash !== expectedHash) {
        onStatus("首次启动：正在安装后端依赖（约 20–60 秒）...");
        logStream.write(`\n[bootstrap] Installing dependencies from ${reqFile}\n`);
        const installed = await runAsync(
          py,
          ["-m", "pip", "install", "--disable-pip-version-check", "-r", reqFile],
          { env, cwd: BACKEND_DIR, logStream }
        );
        if (installed.code !== 0) {
          throw new Error(`安装 Python 依赖失败（退出码 ${installed.code}）。请确认网络可用并查看日志排查。`);
        }
        fs.writeFileSync(stampFile, expectedHash, "utf8");
      }
      return py;
    } finally {
      logStream.end();
    }
  }

  const sysPy = findSystemPython(env);
  if (!sysPy) {
    throw new Error("未检测到 Python 3.10+（推荐 Python 3.11+）。请安装 Python 后重试。");
  }
  return sysPy.cmd;
}

function fetchJson(url, timeoutMs = 1500) {
  return new Promise((resolve) => {
    const req = http.get(url, { timeout: timeoutMs }, (res) => {
      let raw = "";
      res.setEncoding("utf8");
      res.on("data", (c) => (raw += c));
      res.on("end", () => {
        try {
          resolve({ ok: res.statusCode === 200, data: JSON.parse(raw) });
        } catch {
          resolve({ ok: false, data: null });
        }
      });
    });
    req.on("error", () => resolve({ ok: false, data: null }));
    req.on("timeout", () => {
      req.destroy();
      resolve({ ok: false, data: null });
    });
  });
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

function killStalePid(pid) {
  if (!pid || typeof pid !== "number") return;
  try {
    process.kill(pid, "SIGTERM");
  } catch {
    /* ignore */
  }
}

async function ensureBackend(onStatus = () => {}) {
  lastBackendError = "";
  const health = await fetchJson(`${BACKEND_URL}/api/health`);
  if (health.ok && health.data && health.data.api_version >= 2 && !health.data.stale) {
    return true;
  }
  if (health.ok && health.data && health.data.pid) {
    onStatus("正在重启旧版本地服务...");
    killStalePid(health.data.pid);
    for (let i = 0; i < 16; i++) {
      await sleep(200);
      const chk = await fetchJson(`${BACKEND_URL}/api/health`, 600);
      if (!chk.ok) break;
    }
  }

  fs.mkdirSync(DATA_DIR, { recursive: true });
  const env = augmentedEnv();
  let py;
  try {
    py = await ensurePythonExecutable(env, onStatus);
  } catch (err) {
    lastBackendError = err instanceof Error ? err.message : String(err);
    return false;
  }

  onStatus("正在启动 Phynoma 本地服务...");
  const outLog = fs.openSync(path.join(DATA_DIR, "server.out.log"), "a");
  const errLog = fs.openSync(path.join(DATA_DIR, "server.log"), "a");
  backendProc = spawn(py, ["-m", "studio.api.server", "--port", String(PORT)], {
    cwd: BACKEND_DIR,
    windowsHide: true,
    stdio: ["ignore", outLog, errLog],
    env,
  });
  ownedBackend = true;

  if (backendProc.pid) {
    try {
      fs.writeFileSync(path.join(DATA_DIR, "server.pid"), String(backendProc.pid), "ascii");
    } catch {
      /* ignore */
    }
  }

  for (let i = 0; i < 60; i++) {
    if (backendProc.exitCode !== null) {
      lastBackendError = `本地后端进程异常退出（退出码 ${backendProc.exitCode}）。`;
      return false;
    }
    await sleep(250);
    const chk = await fetchJson(`${BACKEND_URL}/api/health`, 800);
    if (chk.ok) return true;
  }
  lastBackendError = `等待本地后端响应超时（${BACKEND_URL}/api/health）。`;
  return false;
}

function stopOwnedBackend() {
  if (!ownedBackend || !backendProc) return;
  ownedBackend = false;
  const proc = backendProc;
  backendProc = null;
  try {
    proc.kill("SIGTERM");
  } catch {
    /* ignore */
  }
  if (!IS_WIN && proc.pid) {
    setTimeout(() => {
      try {
        process.kill(proc.pid, "SIGKILL");
      } catch {
        /* already exited */
      }
    }, 1500).unref();
  }
}

function supportsWin11Mica() {
  if (!IS_WIN || process.env.STUDIO_NO_MICA === "1") return false;
  const parts = os.release().split(".");
  const build = Number(parts[2] || 0);
  return Number.isFinite(build) && build >= 22000;
}

const USE_MICA = supportsWin11Mica();
const USE_VIBRANCY = IS_MAC && process.env.STUDIO_NO_VIBRANCY !== "1";
const USE_NATIVE_FRAME = IS_LINUX && (args.includes("--native-frame") || process.env.STUDIO_NATIVE_FRAME === "1");

function themeBgColor() {
  if (USE_MICA || USE_VIBRANCY) return "#00000000";
  return nativeTheme.shouldUseDarkColors ? "#0f1013" : "#fcfcfd";
}

function setupApplicationMenu() {
  if (!IS_MAC) {
    Menu.setApplicationMenu(null);
    return;
  }
  const template = [
    {
      label: app.name,
      submenu: [
        { role: "about", label: "关于 Phynoma" },
        { type: "separator" },
        { role: "services", label: "服务" },
        { type: "separator" },
        { role: "hide", label: "隐藏 Phynoma" },
        { role: "hideOthers", label: "隐藏其他" },
        { role: "unhide", label: "全部显示" },
        { type: "separator" },
        { role: "quit", label: "退出 Phynoma" },
      ],
    },
    {
      label: "编辑",
      submenu: [
        { role: "undo", label: "撤销" },
        { role: "redo", label: "重做" },
        { type: "separator" },
        { role: "cut", label: "剪切" },
        { role: "copy", label: "拷贝" },
        { role: "paste", label: "粘贴" },
        { role: "pasteAndMatchStyle", label: "粘贴并匹配样式" },
        { role: "delete", label: "删除" },
        { role: "selectAll", label: "全选" },
      ],
    },
    {
      label: "视图",
      submenu: [
        { role: "reload", label: "重新加载" },
        { role: "forceReload", label: "强制重新加载" },
        { role: "toggleDevTools", label: "开发者工具" },
        { type: "separator" },
        { role: "resetZoom", label: "实际大小" },
        { role: "zoomIn", label: "放大" },
        { role: "zoomOut", label: "缩小" },
        { type: "separator" },
        { role: "togglefullscreen", label: "切换全屏" },
      ],
    },
    {
      label: "窗口",
      submenu: [
        { role: "minimize", label: "最小化" },
        { role: "zoom", label: "缩放" },
        { type: "separator" },
        { role: "front", label: "前置全部窗口" },
        { role: "close", label: "关闭窗口" },
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

function createWindow() {
  const windowOpts = {
    width: 1360,
    height: 880,
    minWidth: 960,
    minHeight: 620,
    title: "Phynoma",
    icon: fs.existsSync(ICON_PATH) ? ICON_PATH : undefined,
    backgroundColor: themeBgColor(),
    show: false,
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      spellcheck: false,
    },
  };

  if (IS_MAC) {
    windowOpts.titleBarStyle = "hiddenInset";
    windowOpts.trafficLightPosition = { x: 14, y: 14 };
    if (USE_VIBRANCY) {
      windowOpts.vibrancy = "under-window";
      windowOpts.visualEffectState = "followWindow";
    }
  } else if (IS_WIN) {
    windowOpts.frame = false;
    if (USE_MICA) windowOpts.backgroundMaterial = "mica";
  } else {
    windowOpts.frame = USE_NATIVE_FRAME;
  }

  const win = new BrowserWindow(windowOpts);

  win.once("ready-to-show", () => {
    win.show();
    win.focus();
  });

  win.on("maximize", () => win.webContents.send("studio:maximized", true));
  win.on("unmaximize", () => win.webContents.send("studio:maximized", false));
  win.on("enter-full-screen", () => win.webContents.send("studio:maximized", true));
  win.on("leave-full-screen", () => win.webContents.send("studio:maximized", win.isMaximized()));
  win.on("focus", () => win.webContents.send("studio:focus", true));
  win.on("blur", () => win.webContents.send("studio:focus", false));
  win.on("closed", () => {
    if (mainWindow === win) mainWindow = null;
  });

  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) {
      shell.openExternal(url);
    }
    return { action: "deny" };
  });

  win.webContents.on("before-input-event", (event, input) => {
    if (input.type !== "keyDown") return;
    const mod = input.control || input.meta;
    if ((mod && input.shift && input.key.toLowerCase() === "i") || input.key === "F12") {
      win.webContents.toggleDevTools();
      event.preventDefault();
    } else if (mod && input.key.toLowerCase() === "r") {
      win.webContents.reload();
      event.preventDefault();
    }
  });

  mainWindow = win;
  return win;
}

function registerIpc() {
  ipcMain.handle("studio:window-action", (_event, action) => {
    if (!mainWindow) return false;
    if (action === "minimize") mainWindow.minimize();
    else if (action === "toggleMaximize") {
      if (mainWindow.isMaximized()) mainWindow.unmaximize();
      else mainWindow.maximize();
    } else if (action === "close") mainWindow.close();
    else if (action === "isMaximized") return mainWindow.isMaximized();
    return mainWindow.isMaximized();
  });

  ipcMain.handle("studio:pick-folder", async (_event, defaultPath) => {
    const res = await dialog.showOpenDialog(mainWindow || undefined, {
      title: "选择项目文件夹",
      defaultPath: defaultPath && fs.existsSync(defaultPath) ? defaultPath : undefined,
      properties: ["openDirectory", "createDirectory"],
    });
    if (res.canceled || !res.filePaths.length) return null;
    return res.filePaths[0];
  });

  ipcMain.handle("studio:set-theme", (_event, pref) => {
    if (pref === "light" || pref === "dark" || pref === "system") {
      nativeTheme.themeSource = pref;
      if (mainWindow && !USE_MICA && !USE_VIBRANCY) mainWindow.setBackgroundColor(themeBgColor());
    }
  });

  ipcMain.handle("studio:capabilities", () => ({
    hostKind: "electron",
    platform: process.platform,
    mica: USE_MICA,
    vibrancy: USE_VIBRANCY,
    trafficLights: IS_MAC,
    nativeFrame: USE_NATIVE_FRAME,
  }));

  ipcMain.handle("studio:is-focused", () => (mainWindow ? mainWindow.isFocused() : true));

  ipcMain.handle("studio:taskbar-state", (_event, state) => {
    if (!mainWindow) return;
    if (state === "running") {
      mainWindow.setProgressBar(2, { mode: "indeterminate" });
      if (IS_MAC && app.dock) app.dock.setBadge("");
    } else if (state === "attention") {
      mainWindow.setProgressBar(1, { mode: "paused" });
      if (IS_MAC && app.dock) {
        app.dock.setBadge("!");
        if (!mainWindow.isFocused()) app.dock.bounce("informational");
      } else if (!mainWindow.isFocused()) {
        mainWindow.flashFrame(true);
      }
    } else {
      mainWindow.setProgressBar(-1);
      if (IS_MAC && app.dock) app.dock.setBadge("");
      else mainWindow.flashFrame(false);
    }
  });

  ipcMain.handle("studio:reveal-path", (_event, targetPath) => {
    if (typeof targetPath === "string" && targetPath) {
      shell.showItemInFolder(targetPath);
    }
  });

  ipcMain.handle("studio:open-external", (_event, url) => {
    if (typeof url === "string" && /^https?:\/\//i.test(url)) {
      shell.openExternal(url);
    }
  });

  ipcMain.handle("studio:retry-backend", async () => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      await loadIntoWindow(mainWindow);
    }
  });

  ipcMain.handle("studio:update-state", () => ensureUpdater().getState());
  ipcMain.handle("studio:update-check", () => ensureUpdater().checkForUpdates({ silent: false }));
  ipcMain.handle("studio:update-download", () => ensureUpdater().downloadUpdate());
  ipcMain.handle("studio:update-cancel", () => ensureUpdater().cancelDownload());
  ipcMain.handle("studio:update-install", () => ensureUpdater().installUpdate());
}

function escapeHtml(text) {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// @phynoma-splash-svg:start
const SPLASH_LOGO_SVG = "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 100 100\" fill=\"none\"><defs><linearGradient id=\"bg\" x1=\"10\" y1=\"90\" x2=\"90\" y2=\"10\" gradientUnits=\"userSpaceOnUse\"><stop offset=\"0%\" stop-color=\"#EDF1FF\"/><stop offset=\"50%\" stop-color=\"#F4FDFA\"/><stop offset=\"100%\" stop-color=\"#DFFAF0\"/></linearGradient><radialGradient id=\"hl\" cx=\"30\" cy=\"20\" r=\"65\" gradientUnits=\"userSpaceOnUse\"><stop offset=\"0%\" stop-color=\"#FFFFFF\" stop-opacity=\"0.5\"/><stop offset=\"100%\" stop-color=\"#FFFFFF\" stop-opacity=\"0\"/></radialGradient><linearGradient id=\"g\" x1=\"14\" y1=\"86\" x2=\"86\" y2=\"14\" gradientUnits=\"userSpaceOnUse\"><stop offset=\"0%\" stop-color=\"#4F46E5\"/><stop offset=\"52%\" stop-color=\"#0D9488\"/><stop offset=\"100%\" stop-color=\"#059669\"/></linearGradient></defs><rect x=\"3\" y=\"3\" width=\"94\" height=\"94\" rx=\"21.62\" fill=\"url(#bg)\" stroke=\"#0F766E\" stroke-opacity=\"0.16\" stroke-width=\"1\"/><rect x=\"3\" y=\"3\" width=\"94\" height=\"94\" rx=\"21.62\" fill=\"url(#hl)\"/><g transform=\"translate(10.00,10.00) scale(0.8)\"><circle cx=\"43.50\" cy=\"48.50\" r=\"6.2\" fill=\"url(#g)\"/><path d=\"M 22.50 85.50 L 22.50 48.50 A 21 21 0 1 1 43.50 69.50\" stroke=\"url(#g)\" stroke-width=\"5.6\" stroke-linecap=\"round\" stroke-linejoin=\"round\"/><path d=\"M 22.57 21.71 A 34 34 0 0 1 67.12 72.96\" stroke=\"url(#g)\" stroke-width=\"5.6\" stroke-linecap=\"round\"/><path d=\"M 58.40 79.06 A 34 34 0 0 1 45.87 82.42\" stroke=\"url(#g)\" stroke-width=\"5.6\" stroke-linecap=\"round\"/></g></svg>";
// @phynoma-splash-svg:end

function statusPageUrl(mode, title, detail, logPath = "") {
  const dark = nativeTheme.shouldUseDarkColors;
  const bg = dark ? "#0f1013" : "#fcfcfd";
  const fg = dark ? "#e5e7eb" : "#111827";
  const muted = dark ? "#9ca3af" : "#4b5563";
  const border = dark ? "rgba(255,255,255,0.12)" : "rgba(17,24,39,0.12)";
  const cardBg = dark ? "rgba(255,255,255,0.03)" : "rgba(17,24,39,0.02)";
  const safeLogPathJson = JSON.stringify(logPath).replace(/</g, "\\u003c");
  const actions =
    mode === "error"
      ? `<div class="actions">
          <button id="retry">重试启动</button>
          <button id="open-log" class="secondary">打开日志位置</button>
        </div>
        <script>
          document.getElementById("retry").addEventListener("click", () => window.studioDesktop && window.studioDesktop.retryBackend && window.studioDesktop.retryBackend());
          document.getElementById("open-log").addEventListener("click", () => window.studioDesktop && window.studioDesktop.revealPath && window.studioDesktop.revealPath(${safeLogPathJson}));
        </script>`
      : `<div class="spinner"></div>`;
  const logBlock =
    mode === "error" && logPath
      ? `<p class="log">日志文件：<code>${escapeHtml(logPath)}</code></p>`
      : "";
  const html = `<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><style>
  body{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;background:${bg};color:${fg};font-family:-apple-system,BlinkMacSystemFont,Segoe UI,sans-serif;padding:24px;box-sizing:border-box;-webkit-app-region:drag}
  .card{max-width:460px;width:100%;border:1px solid ${border};border-radius:14px;padding:26px 28px;background:${cardBg};text-align:center;-webkit-app-region:no-drag}
  .brand{width:54px;height:54px;margin:0 auto 14px}
  .brand svg{width:100%;height:100%;display:block}
  h2{margin:0 0 10px;font-size:17px;font-weight:600}
  p{margin:0 0 14px;font-size:13.5px;line-height:1.6;color:${muted}}
  .log{font-size:12px;word-break:break-all}
  code{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:11.5px}
  .spinner{width:24px;height:24px;margin:14px auto 2px;border:2.5px solid ${border};border-top-color:#14b8a6;border-radius:50%;animation:spin .8s linear infinite}
  @keyframes spin{to{transform:rotate(360deg)}}
  .actions{display:flex;justify-content:center;gap:10px;margin-top:16px}
  button{border:none;border-radius:8px;padding:8px 16px;font-size:13px;cursor:pointer;background:#2563eb;color:#fff}
  button.secondary{background:${border};color:${fg}}
</style></head><body><div class="card">
  <div class="brand">${SPLASH_LOGO_SVG}</div>
  <h2>${escapeHtml(title)}</h2>
  <p id="status">${escapeHtml(detail)}</p>
  ${logBlock}
  ${actions}
</div></body></html>`;
  return `data:text/html;charset=utf-8,${encodeURIComponent(html)}`;
}

async function loadIntoWindow(win) {
  if (loadingInFlight) return loadingInFlight;
  loadingInFlight = (async () => {
    const quick = await fetchJson(`${BACKEND_URL}/api/health`, 700);
    if (quick.ok && quick.data && quick.data.api_version >= 2 && !quick.data.stale) {
      await win.loadURL(FRONTEND_URL);
      return;
    }

    await win.loadURL(statusPageUrl("loading", "正在启动 Phynoma", "正在检查本地运行环境..."));
    const updateStatus = (text) => {
      if (!win || win.isDestroyed()) return;
      win.webContents
        .executeJavaScript(`(() => { const el = document.getElementById("status"); if (el) el.textContent = ${JSON.stringify(text)}; })()`)
        .catch(() => {});
    };

    const ready = await ensureBackend(updateStatus);
    if (!ready) {
      const logPath = path.join(DATA_DIR, "server.log");
      const detail = lastBackendError || "本地后端未能正常启动，请查看日志排查原因。";
      await win.loadURL(statusPageUrl("error", "Phynoma 后端未能启动", detail, logPath));
      return;
    }
    await win.loadURL(FRONTEND_URL);
  })().finally(() => {
    loadingInFlight = null;
  });
  return loadingInFlight;
}

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (!mainWindow) return;
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.focus();
  });

  app.whenReady().then(async () => {
    setupApplicationMenu();
    if (IS_MAC && app.dock && fs.existsSync(ICON_PATH)) {
      app.dock.setIcon(ICON_PATH);
    }
    registerIpc();
    const win = createWindow();
    await loadIntoWindow(win);
    if (app.isPackaged || process.env.PHYNOMA_CHECK_UPDATES === "1") {
      setTimeout(() => {
        ensureUpdater().checkForUpdates({ silent: true }).catch(() => {});
      }, 6000);
    }
  });

  app.on("activate", async () => {
    if (mainWindow) {
      mainWindow.show();
      mainWindow.focus();
      return;
    }
    if (!isQuitting) {
      const win = createWindow();
      await loadIntoWindow(win);
    }
  });

  app.on("before-quit", () => {
    isQuitting = true;
    stopOwnedBackend();
  });
  app.on("window-all-closed", () => {
    if (!IS_MAC) {
      stopOwnedBackend();
      app.quit();
    }
  });
}
