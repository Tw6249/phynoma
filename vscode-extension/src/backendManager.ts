import * as vscode from "vscode";
import { ChildProcess, spawn, spawnSync } from "child_process";
import * as crypto from "crypto";
import * as fs from "fs";
import * as http from "http";
import * as os from "os";
import * as path from "path";
import { sanitizeBackendPath } from "./htmlBuilder";
import { SseParser } from "./sseParser";

export interface BackendHttpResponse {
  status: number;
  statusText: string;
  bodyText: string;
}

interface HealthPayload {
  ok?: boolean;
  api_version?: number;
  stale?: boolean;
  pid?: number;
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export class BackendManager implements vscode.Disposable {
  private proc: ChildProcess | null = null;
  private owned = false;
  private startPromise: Promise<boolean> | null = null;
  lastError: string | null = null;
  readonly output: vscode.OutputChannel;

  constructor(private readonly context: vscode.ExtensionContext) {
    this.output = vscode.window.createOutputChannel("Phynoma");
  }

  get port(): number {
    const raw = vscode.workspace.getConfiguration("phynoma").get<number>("backendPort", 8765);
    return Number.isFinite(raw) && raw > 0 && raw < 65536 ? Math.floor(raw) : 8765;
  }

  get baseUrl(): string {
    return `http://127.0.0.1:${this.port}`;
  }

  get autoStart(): boolean {
    return vscode.workspace.getConfiguration("phynoma").get<boolean>("autoStartBackend", true);
  }

  /** 探测 Phynoma 仓库根目录（包含 backend/studio/api/server.py）。 */
  resolveProjectRoot(): string | null {
    const cfgRoot = (vscode.workspace.getConfiguration("phynoma").get<string>("projectRoot", "") || "").trim();
    const envRoot = (process.env.PHYNOMA_ROOT || "").trim();
    const candidates: string[] = [];

    if (cfgRoot) candidates.push(path.resolve(cfgRoot));
    if (envRoot) candidates.push(path.resolve(envRoot));
    candidates.push(path.resolve(this.context.extensionPath, ".."));
    candidates.push(path.join(this.context.extensionPath, "resources"));

    for (const folder of vscode.workspace.workspaceFolders ?? []) {
      candidates.push(folder.uri.fsPath);
    }

    for (const dir of candidates) {
      if (fs.existsSync(path.join(dir, "backend", "studio", "api", "server.py"))) {
        return dir;
      }
    }
    return null;
  }

  private isBundledRoot(projectRoot: string): boolean {
    return path.resolve(projectRoot) === path.resolve(path.join(this.context.extensionPath, "resources"));
  }

  resolveDataDir(projectRoot: string): string {
    if (process.env.STUDIO_DATA) return path.resolve(process.env.STUDIO_DATA);
    if (this.isBundledRoot(projectRoot)) {
      return path.join(this.context.globalStorageUri.fsPath, "data");
    }
    return path.join(projectRoot, "data");
  }

  /** 定位已构建的前端静态目录（优先插件内置 media/web，其次仓库 frontend/dist）。 */
  resolveWebDistDir(): string | null {
    const bundled = path.join(this.context.extensionPath, "media", "web");
    if (fs.existsSync(path.join(bundled, "index.html"))) return bundled;

    const root = this.resolveProjectRoot();
    if (root) {
      const repoDist = path.join(root, "frontend", "dist");
      if (fs.existsSync(path.join(repoDist, "index.html"))) return repoDist;
    }
    return null;
  }

  private augmentedEnv(dataDir: string): NodeJS.ProcessEnv {
    const env: NodeJS.ProcessEnv = {
      ...process.env,
      PYTHONUTF8: "1",
      STUDIO_DATA: dataDir,
    };
    const webDist = this.resolveWebDistDir();
    if (webDist) env.STUDIO_FRONTEND_DIST = webDist;

    if (process.platform !== "win32") {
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
      for (const dir of extra) {
        if (!current.includes(dir) && fs.existsSync(dir)) current.push(dir);
      }
      env.PATH = current.join(path.delimiter);
    }
    return env;
  }

  private venvPythonIn(baseDir: string): string | null {
    const isWin = process.platform === "win32";
    const venvCandidates = isWin
      ? [path.join(baseDir, ".venv", "Scripts", "python.exe")]
      : [path.join(baseDir, ".venv", "bin", "python3"), path.join(baseDir, ".venv", "bin", "python")];
    for (const cand of venvCandidates) {
      if (fs.existsSync(cand)) return cand;
    }
    return null;
  }

  private findSystemPython(env: NodeJS.ProcessEnv): { cmd: string; prefixArgs: string[] } | null {
    const isWin = process.platform === "win32";
    const candidates = isWin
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
    for (const minMinor of [11, 10]) {
      const check = `import sys; raise SystemExit(0 if sys.version_info >= (3, ${minMinor}) else 1)`;
      for (const cand of candidates) {
        const probe = spawnSync(cand.cmd, [...cand.prefixArgs, "-c", check], {
          env,
          stdio: "ignore",
          windowsHide: true,
        });
        if (probe.status === 0) return cand;
      }
    }
    return null;
  }

  private runCommand(cmd: string, args: string[], cwd: string, env: NodeJS.ProcessEnv): Promise<number> {
    return new Promise((resolve) => {
      const child = spawn(cmd, args, {
        cwd,
        env,
        windowsHide: true,
        stdio: ["ignore", "pipe", "pipe"],
      });
      child.stdout?.on("data", (buf: Buffer) => this.output.append(buf.toString("utf8")));
      child.stderr?.on("data", (buf: Buffer) => this.output.append(buf.toString("utf8")));
      child.on("error", (err) => {
        this.output.appendLine(`[bootstrap] Spawn error: ${err.message}`);
        resolve(1);
      });
      child.on("close", (code) => resolve(code ?? 1));
    });
  }

  private async ensurePython(
    backendDir: string,
    dataDir: string,
    env: NodeJS.ProcessEnv,
  ): Promise<string | null> {
    const cfgPy = (vscode.workspace.getConfiguration("phynoma").get<string>("pythonPath", "") || "").trim();
    if (cfgPy && fs.existsSync(cfgPy)) return cfgPy;

    const repoVenv = this.venvPythonIn(backendDir);
    if (repoVenv) return repoVenv;

    const reqFile = path.join(backendDir, "requirements.txt");
    const venvDir = path.join(dataDir, ".venv");
    const stampFile = path.join(venvDir, ".deps-hash");
    const expectedHash = fs.existsSync(reqFile)
      ? crypto.createHash("sha256").update(fs.readFileSync(reqFile)).digest("hex")
      : "";
    const existingUserVenv = this.venvPythonIn(dataDir);
    const storedHash = fs.existsSync(stampFile) ? fs.readFileSync(stampFile, "utf8").trim() : "";

    if (existingUserVenv && (!expectedHash || storedHash === expectedHash)) {
      return existingUserVenv;
    }

    return vscode.window.withProgress(
      {
        location: vscode.ProgressLocation.Notification,
        title: "Phynoma：首次初始化 Python 运行环境",
        cancellable: false,
      },
      async (progress) => {
        let py = existingUserVenv;
        if (!py) {
          progress.report({ message: "正在检测 Python 3.11+..." });
          const sysPy = this.findSystemPython(env);
          if (!sysPy) {
            this.lastError =
              "未检测到 Python 3.10+（推荐 3.11+）。请先安装 Python，或在设置中配置 phynoma.pythonPath 后点击重试。";
            this.output.appendLine(`[bootstrap] ${this.lastError}`);
            return null;
          }
          progress.report({ message: "正在创建独立虚拟环境..." });
          this.output.appendLine(
            `[bootstrap] Creating venv in ${venvDir} using ${sysPy.cmd} ${sysPy.prefixArgs.join(" ")}`,
          );
          const code = await this.runCommand(sysPy.cmd, [...sysPy.prefixArgs, "-m", "venv", venvDir], dataDir, env);
          py = this.venvPythonIn(dataDir);
          if (code !== 0 || !py) {
            try {
              fs.rmSync(venvDir, { recursive: true, force: true });
            } catch {
              /* ignore */
            }
            this.lastError = `创建 Python 虚拟环境失败（退出码 ${code}）。Linux 请确认已安装 python3-venv，详情见输出面板「Phynoma」。`;
            this.output.appendLine(`[bootstrap] ${this.lastError}`);
            return null;
          }
        }

        if (expectedHash && storedHash !== expectedHash) {
          progress.report({ message: "正在安装后端依赖（约 20–60 秒）..." });
          this.output.appendLine(`[bootstrap] Installing dependencies from ${reqFile}...`);
          const code = await this.runCommand(
            py,
            ["-m", "pip", "install", "--disable-pip-version-check", "-r", reqFile],
            backendDir,
            env,
          );
          if (code !== 0) {
            this.lastError = `安装 Python 依赖失败（退出码 ${code}）。请检查网络或查看输出面板「Phynoma」。`;
            this.output.appendLine(`[bootstrap] ${this.lastError}`);
            return null;
          }
          fs.writeFileSync(stampFile, expectedHash, "utf8");
        }
        return py;
      },
    );
  }

  async fetchHealth(timeoutMs = 1500): Promise<HealthPayload | null> {
    return new Promise((resolve) => {
      const req = http.get(
        {
          hostname: "127.0.0.1",
          port: this.port,
          path: "/api/health",
          timeout: timeoutMs,
        },
        (res) => {
          let raw = "";
          res.setEncoding("utf8");
          res.on("data", (chunk) => {
            raw += chunk;
          });
          res.on("end", () => {
            if (res.statusCode !== 200) {
              resolve(null);
              return;
            }
            try {
              resolve(JSON.parse(raw) as HealthPayload);
            } catch {
              resolve(null);
            }
          });
        },
      );
      req.on("error", () => resolve(null));
      req.on("timeout", () => {
        req.destroy();
        resolve(null);
      });
    });
  }

  async ensureRunning(forceStart = false): Promise<boolean> {
    if (this.startPromise) return this.startPromise;
    this.startPromise = this.ensureRunningInternal(forceStart).finally(() => {
      this.startPromise = null;
    });
    return this.startPromise;
  }

  private async ensureRunningInternal(forceStart: boolean): Promise<boolean> {
    this.lastError = null;
    const health = await this.fetchHealth();
    if (health && (health.api_version ?? 0) >= 2 && !health.stale) {
      return true;
    }

    if (!this.autoStart && !forceStart) {
      return Boolean(health);
    }

    if (health && health.pid) {
      this.output.appendLine(`[backend] Stopping stale backend (PID ${health.pid})...`);
      try {
        process.kill(health.pid, "SIGTERM");
      } catch {
        /* ignore */
      }
      for (let i = 0; i < 16; i++) {
        await sleep(200);
        if (!(await this.fetchHealth(600))) break;
      }
    }

    const projectRoot = this.resolveProjectRoot();
    if (!projectRoot) {
      this.lastError =
        "未找到 Phynoma 后端目录（backend/studio/api/server.py）。请重新安装完整 .vsix，或在设置中配置 phynoma.projectRoot。";
      this.output.appendLine(
        `[backend] ${this.lastError}`,
      );
      return false;
    }

    const backendDir = path.join(projectRoot, "backend");
    const dataDir = this.resolveDataDir(projectRoot);
    fs.mkdirSync(dataDir, { recursive: true });

    const env = this.augmentedEnv(dataDir);
    const py = await this.ensurePython(backendDir, dataDir, env);
    if (!py) {
      return false;
    }
    this.output.appendLine(`[backend] Starting: ${py} -m studio.api.server --port ${this.port} (cwd=${backendDir})`);

    const child = spawn(py, ["-m", "studio.api.server", "--port", String(this.port)], {
      cwd: backendDir,
      env,
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"],
    });

    this.proc = child;
    this.owned = true;

    if (child.pid) {
      try {
        fs.writeFileSync(path.join(dataDir, "server.pid"), String(child.pid), "ascii");
      } catch {
        /* ignore */
      }
    }

    child.stdout?.on("data", (buf) => this.output.append(String(buf)));
    child.stderr?.on("data", (buf) => this.output.append(String(buf)));
    child.on("exit", (code, signal) => {
      this.output.appendLine(`[backend] Exited (code=${code ?? "null"}, signal=${signal ?? "null"})`);
      if (this.proc === child) {
        this.proc = null;
        this.owned = false;
      }
    });

    for (let i = 0; i < 80; i++) {
      if (child.exitCode !== null) {
        this.lastError = `后端进程启动后异常退出（退出码 ${child.exitCode}）。请查看输出面板「Phynoma」。`;
        return false;
      }
      await sleep(250);
      const ready = await this.fetchHealth(800);
      if (ready) {
        this.output.appendLine(`[backend] Ready at ${this.baseUrl}`);
        return true;
      }
    }
    this.lastError = `等待本地后端响应超时（${this.baseUrl}/api/health）。请查看输出面板「Phynoma」。`;
    this.output.appendLine("[backend] Timed out waiting for /api/health.");
    return false;
  }

  async restart(): Promise<boolean> {
    const existing = await this.fetchHealth(1000);
    this.stopOwned();
    if (existing?.pid) {
      try {
        process.kill(existing.pid, "SIGTERM");
      } catch {
        /* ignore */
      }
      for (let i = 0; i < 20; i++) {
        await sleep(200);
        if (!(await this.fetchHealth(500))) break;
      }
    }
    return this.ensureRunning(true);
  }

  stopOwned(): void {
    if (!this.owned || !this.proc) return;
    const child = this.proc;
    this.owned = false;
    this.proc = null;
    try {
      child.kill("SIGTERM");
    } catch {
      /* ignore */
    }
    if (process.platform !== "win32" && child.pid) {
      const pid = child.pid;
      setTimeout(() => {
        try {
          process.kill(pid, "SIGKILL");
        } catch {
          /* already stopped */
        }
      }, 1500).unref();
    }
  }

  /** 代理本地 API 请求（Node 侧直连 127.0.0.1，无需对浏览器或 Webview 开放 CORS）。 */
  request(
    rawPath: string,
    opts: { method?: string; headers?: Record<string, string>; body?: string },
  ): Promise<BackendHttpResponse> {
    const safePath = sanitizeBackendPath(rawPath);
    const method = (opts.method || "GET").toUpperCase();
    const headers: Record<string, string> = {
      ...(opts.headers ?? {}),
      Host: `127.0.0.1:${this.port}`,
    };
    if (method !== "GET" && method !== "HEAD") {
      headers["X-Studio-Client"] = "1";
    }
    const bodyBuf = opts.body !== undefined ? Buffer.from(opts.body, "utf8") : undefined;
    if (bodyBuf !== undefined && !headers["Content-Length"] && !headers["content-length"]) {
      headers["Content-Length"] = String(bodyBuf.byteLength);
    }

    return new Promise((resolve, reject) => {
      const req = http.request(
        {
          hostname: "127.0.0.1",
          port: this.port,
          path: safePath,
          method,
          headers,
        },
        (res) => {
          const chunks: Buffer[] = [];
          res.on("data", (chunk: Buffer) => chunks.push(chunk));
          res.on("end", () => {
            resolve({
              status: res.statusCode ?? 500,
              statusText: res.statusMessage ?? "",
              bodyText: Buffer.concat(chunks).toString("utf8"),
            });
          });
        },
      );
      req.on("error", (err) => reject(err));
      if (bodyBuf !== undefined) req.write(bodyBuf);
      req.end();
    });
  }

  /** 代理本地 SSE 事件流并在扩展宿主侧解析帧，转发至 Webview。 */
  openEventStream(
    rawPath: string,
    handlers: {
      onEvent: (event: string, data: string) => void;
      onError: () => void;
      onEnd: () => void;
    },
  ): () => void {
    let closed = false;
    let req: http.ClientRequest | null = null;

    try {
      const safePath = sanitizeBackendPath(rawPath);
      const parser = new SseParser((frame) => {
        if (!closed) handlers.onEvent(frame.event, frame.data);
      });

      req = http.get(
        {
          hostname: "127.0.0.1",
          port: this.port,
          path: safePath,
          headers: {
            Host: `127.0.0.1:${this.port}`,
            Accept: "text/event-stream",
            "Cache-Control": "no-cache",
          },
        },
        (res) => {
          if ((res.statusCode ?? 500) >= 400) {
            res.resume();
            if (!closed) handlers.onError();
            return;
          }
          res.setEncoding("utf8");
          res.on("data", (chunk: string) => {
            if (!closed) parser.feed(chunk);
          });
          res.on("end", () => {
            if (!closed) {
              parser.flush();
              handlers.onEnd();
            }
          });
          res.on("error", () => {
            if (!closed) handlers.onError();
          });
        },
      );

      req.on("error", () => {
        if (!closed) handlers.onError();
      });
    } catch {
      queueMicrotask(() => {
        if (!closed) handlers.onError();
      });
    }

    return () => {
      if (closed) return;
      closed = true;
      try {
        req?.destroy();
      } catch {
        /* ignore */
      }
    };
  }

  dispose(): void {
    this.stopOwned();
    this.output.dispose();
  }
}
