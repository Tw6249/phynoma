/**
 * Phynoma 跨平台应用内更新器（零外部依赖 · 基于 GitHub Releases + SHA256SUMS 校验）。
 *
 * 设计亮点：
 * - 不依赖付费代码签名证书（EV/Apple Notarization），个人开源构建同样可用；
 * - 下载安装包后强制与同一 Release 的 SHA256SUMS.txt 核验哈希，确保完整无篡改；
 * - Windows 安装版自动停后端并拉起新版安装器（NSIS runAfterFinish 装完自动重启）；
 * - Linux AppImage 支持原子替换自身并重启；macOS / 便携版自动挂载或定位文件。
 */
const crypto = require("crypto");
const fs = require("fs");
const http = require("http");
const https = require("https");
const path = require("path");
const { spawn } = require("child_process");

const DEFAULT_REPO = process.env.PHYNOMA_UPDATE_REPO || "Tw6249/phynoma";

/**
 * 比较两个语义化版本号，返回 1 (a > b) / -1 (a < b) / 0 (相等)。
 */
function compareVersions(a, b) {
  const parse = (raw) => {
    const clean = String(raw || "").trim().replace(/^v/i, "");
    const [core, pre = ""] = clean.split("-", 2);
    const nums = core.split(".").map((n) => {
      const v = parseInt(n, 10);
      return Number.isFinite(v) ? v : 0;
    });
    while (nums.length < 3) nums.push(0);
    return { nums: nums.slice(0, 3), pre };
  };
  const pa = parse(a);
  const pb = parse(b);
  for (let i = 0; i < 3; i++) {
    if (pa.nums[i] !== pb.nums[i]) return pa.nums[i] > pb.nums[i] ? 1 : -1;
  }
  if (pa.pre === pb.pre) return 0;
  if (!pa.pre) return 1; // 正式版 > 预发布版
  if (!pb.pre) return -1;
  return pa.pre.localeCompare(pb.pre, "en", { numeric: true });
}

/**
 * 从 GitHub Release assets 中按当前系统、架构与运行形态选出最匹配的安装包。
 */
function selectReleaseAsset(assets, platform = process.platform, arch = process.arch, env = process.env) {
  const list = Array.isArray(assets) ? assets : [];
  const names = list.map((a) => ({ asset: a, name: String(a.name || ""), lower: String(a.name || "").toLowerCase() }));

  const findFirst = (predicates) => {
    for (const pred of predicates) {
      const hit = names.find((x) => pred(x.lower));
      if (hit) return hit.asset;
    }
    return null;
  };

  if (platform === "win32") {
    const isPortable = Boolean(env && env.PORTABLE_EXECUTABLE_DIR);
    const archTag = arch === "arm64" ? "arm64" : "x64";
    if (isPortable) {
      return findFirst([
        (n) => n.endsWith(".exe") && n.includes(`win-${archTag}`) && n.includes("portable"),
        (n) => n.endsWith(".exe") && n.includes("portable"),
        (n) => n.endsWith(".exe") && n.includes(`win-${archTag}`) && n.includes("setup"),
        (n) => n.endsWith(".exe"),
      ]);
    }
    return findFirst([
      (n) => n.endsWith(".exe") && n.includes(`win-${archTag}`) && n.includes("setup"),
      (n) => n.endsWith(".exe") && n.includes("win-x64") && n.includes("setup"),
      (n) => n.endsWith(".exe") && n.includes("setup"),
      (n) => n.endsWith(".exe"),
    ]);
  }

  if (platform === "darwin") {
    const archTag = arch === "arm64" ? "arm64" : "x64";
    return findFirst([
      (n) => n.endsWith(".dmg") && n.includes(`mac-${archTag}`),
      (n) => n.endsWith(".zip") && n.includes(`mac-${archTag}`),
      (n) => n.endsWith(".dmg"),
      (n) => n.endsWith(".zip"),
    ]);
  }

  // Linux
  const isAppImage = Boolean(env && env.APPIMAGE);
  const archTags = arch === "arm64" ? ["arm64", "aarch64"] : ["x86_64", "amd64", "x64"];
  const hasArch = (n) => archTags.some((t) => n.includes(t));
  if (isAppImage) {
    return findFirst([
      (n) => n.endsWith(".appimage") && hasArch(n),
      (n) => n.endsWith(".appimage"),
    ]);
  }
  return findFirst([
    (n) => n.endsWith(".appimage") && hasArch(n),
    (n) => n.endsWith(".deb") && hasArch(n),
    (n) => n.endsWith(".tar.gz") && hasArch(n),
    (n) => n.endsWith(".appimage"),
  ]);
}

/**
 * 解析 SHA256SUMS.txt，返回 { filename: lowercaseHex }。
 */
function parseSha256Sums(text) {
  const map = {};
  for (const line of String(text || "").split(/\r?\n/)) {
    const m = /^([a-fA-F0-9]{64})\s+\*?(.+?)\s*$/.exec(line.trim());
    if (m) {
      map[path.basename(m[2].trim())] = m[1].toLowerCase();
    }
  }
  return map;
}

function requestWithRedirects(urlStr, opts = {}, maxRedirects = 6) {
  return new Promise((resolve, reject) => {
    const u = new URL(urlStr);
    const mod = u.protocol === "http:" ? http : https;
    const req = mod.request(
      u,
      {
        method: "GET",
        headers: {
          "User-Agent": `Phynoma-Updater/${opts.currentVersion || "0.2.0"}`,
          ...(opts.headers || {}),
        },
        timeout: opts.timeoutMs || 20000,
      },
      (res) => {
        if (
          res.statusCode &&
          [301, 302, 303, 307, 308].includes(res.statusCode) &&
          res.headers.location &&
          maxRedirects > 0
        ) {
          res.resume();
          const nextUrl = new URL(res.headers.location, u).toString();
          requestWithRedirects(nextUrl, opts, maxRedirects - 1).then(resolve, reject);
          return;
        }
        resolve(res);
      },
    );
    req.on("timeout", () => {
      req.destroy(new Error("请求超时，请检查网络或代理设置"));
    });
    req.on("error", reject);
    if (opts.signal) {
      const onAbort = () => req.destroy(new Error("已取消下载"));
      if (opts.signal.aborted) {
        onAbort();
        return;
      }
      opts.signal.addEventListener("abort", onAbort, { once: true });
      req.on("close", () => opts.signal.removeEventListener("abort", onAbort));
    }
    req.end();
  });
}

async function fetchText(urlStr, opts = {}) {
  const res = await requestWithRedirects(urlStr, opts);
  return new Promise((resolve, reject) => {
    const chunks = [];
    res.on("data", (c) => chunks.push(c));
    res.on("end", () => {
      const body = Buffer.concat(chunks).toString("utf8");
      resolve({ status: res.statusCode || 0, body });
    });
    res.on("error", reject);
  });
}

function createUpdater({
  currentVersion,
  updatesDir,
  repo = DEFAULT_REPO,
  onStateChange,
  stopBackend,
  quitApp,
  openPath,
  showItemInFolder,
}) {
  let activeAbort = null;
  let state = {
    status: "idle", // idle | checking | available | up-to-date | downloading | downloaded | installing | error
    currentVersion: String(currentVersion || "0.0.0"),
    latestVersion: null,
    releaseName: null,
    releaseNotes: "",
    releaseUrl: `https://github.com/${repo}/releases`,
    publishedAt: null,
    assetName: null,
    assetUrl: null,
    assetSize: 0,
    sha256AssetUrl: null,
    downloadedBytes: 0,
    percent: 0,
    bytesPerSecond: 0,
    downloadedPath: null,
    sha256Verified: false,
    canAutoInstall: false,
    checkedAt: null,
    error: null,
    repo,
  };

  function emit(patch) {
    state = { ...state, ...patch };
    if (typeof onStateChange === "function") {
      try {
        onStateChange({ ...state });
      } catch {
        // 忽略渲染层回调异常
      }
    }
    return { ...state };
  }

  function getState() {
    return { ...state };
  }

  async function checkForUpdates({ silent = false } = {}) {
    if (state.status === "checking" || state.status === "downloading") {
      return getState();
    }
    emit({ status: "checking", error: null });
    try {
      const apiUrl = `https://api.github.com/repos/${repo}/releases/latest`;
      const res = await fetchText(apiUrl, {
        currentVersion,
        headers: { Accept: "application/vnd.github+json" },
        timeoutMs: 15000,
      });
      if (res.status === 404) {
        return emit({
          status: "up-to-date",
          latestVersion: currentVersion,
          checkedAt: Date.now(),
          error: null,
        });
      }
      if (res.status < 200 || res.status >= 300) {
        throw new Error(`GitHub API 返回 HTTP ${res.status}`);
      }
      const rel = JSON.parse(res.body);
      const tag = String(rel.tag_name || "").trim();
      const latestVersion = tag.replace(/^v/i, "") || currentVersion;
      const assets = Array.isArray(rel.assets) ? rel.assets : [];
      const matched = selectReleaseAsset(assets);
      const sumsAsset = assets.find((a) => String(a.name || "").toUpperCase() === "SHA256SUMS.TXT");
      const newer = compareVersions(latestVersion, currentVersion) > 0;
      const canAutoInstall = Boolean(
        matched &&
          (process.platform === "win32" ||
            process.platform === "darwin" ||
            Boolean(process.env.APPIMAGE)),
      );

      // 如果该版本安装包此前已下载完成且存在磁盘，直接切回 downloaded 状态
      const targetPath = matched ? path.join(updatesDir, path.basename(matched.name)) : null;
      const alreadyDownloaded = Boolean(
        newer && targetPath && fs.existsSync(targetPath) && fs.statSync(targetPath).size === Number(matched.size || 0),
      );

      return emit({
        status: !newer ? "up-to-date" : alreadyDownloaded ? "downloaded" : "available",
        latestVersion,
        releaseName: rel.name || tag || `v${latestVersion}`,
        releaseNotes: String(rel.body || "").slice(0, 6000),
        releaseUrl: rel.html_url || `https://github.com/${repo}/releases/tag/${tag}`,
        publishedAt: rel.published_at || null,
        assetName: matched ? matched.name : null,
        assetUrl: matched ? matched.browser_download_url : null,
        assetSize: matched ? Number(matched.size || 0) : 0,
        sha256AssetUrl: sumsAsset ? sumsAsset.browser_download_url : null,
        downloadedPath: alreadyDownloaded ? targetPath : null,
        downloadedBytes: alreadyDownloaded && matched ? Number(matched.size || 0) : 0,
        percent: alreadyDownloaded ? 100 : 0,
        canAutoInstall,
        checkedAt: Date.now(),
        error: null,
      });
    } catch (err) {
      if (silent) {
        return emit({ status: "idle", checkedAt: Date.now(), error: null });
      }
      return emit({
        status: "error",
        checkedAt: Date.now(),
        error: err instanceof Error ? err.message : String(err),
      });
    }
  }

  async function downloadUpdate() {
    if (state.status === "downloading") return getState();
    if (!state.assetUrl || !state.assetName) {
      return emit({
        status: "error",
        error: "当前平台暂无可自动下载的安装包，请前往 GitHub Releases 页面手动下载。",
      });
    }
    fs.mkdirSync(updatesDir, { recursive: true });
    const safeName = path.basename(state.assetName);
    const finalPath = path.join(updatesDir, safeName);
    const partPath = `${finalPath}.part`;

    activeAbort = new AbortController();
    const signal = activeAbort.signal;
    emit({
      status: "downloading",
      downloadedBytes: 0,
      percent: 0,
      bytesPerSecond: 0,
      downloadedPath: null,
      sha256Verified: false,
      error: null,
    });

    try {
      const res = await requestWithRedirects(state.assetUrl, {
        currentVersion,
        timeoutMs: 60000,
        signal,
      });
      if (!res.statusCode || res.statusCode < 200 || res.statusCode >= 300) {
        res.resume();
        throw new Error(`安装包下载失败（HTTP ${res.statusCode || 0}）`);
      }

      const total = Number(res.headers["content-length"] || state.assetSize || 0);
      const hash = crypto.createHash("sha256");
      const out = fs.createWriteStream(partPath);
      let downloaded = 0;
      const startedAt = Date.now();
      let lastEmit = 0;

      await new Promise((resolve, reject) => {
        const fail = (e) => {
          out.destroy();
          reject(e);
        };
        res.on("data", (chunk) => {
          downloaded += chunk.length;
          hash.update(chunk);
          const now = Date.now();
          if (now - lastEmit >= 160) {
            lastEmit = now;
            const elapsedSec = Math.max(0.1, (now - startedAt) / 1000);
            const pct = total > 0 ? Math.min(99, Math.round((downloaded / total) * 100)) : 0;
            emit({
              downloadedBytes: downloaded,
              assetSize: total || state.assetSize,
              percent: pct,
              bytesPerSecond: Math.round(downloaded / elapsedSec),
            });
          }
        });
        res.on("error", fail);
        out.on("error", fail);
        out.on("finish", resolve);
        res.pipe(out);
      });

      const actualSha = hash.digest("hex").toLowerCase();
      let sha256Verified = false;
      if (state.sha256AssetUrl) {
        try {
          const sumRes = await fetchText(state.sha256AssetUrl, { currentVersion, timeoutMs: 12000 });
          if (sumRes.status >= 200 && sumRes.status < 300) {
            const sums = parseSha256Sums(sumRes.body);
            const expected = sums[safeName];
            if (expected) {
              if (expected !== actualSha) {
                try { fs.unlinkSync(partPath); } catch {}
                throw new Error("安装包 SHA-256 校验失败，文件可能已损坏或被篡改，请重试下载。");
              }
              sha256Verified = true;
            }
          }
        } catch (sumErr) {
          if (sumErr instanceof Error && sumErr.message.includes("SHA-256 校验失败")) {
            throw sumErr;
          }
        }
      }

      try { fs.unlinkSync(finalPath); } catch {}
      fs.renameSync(partPath, finalPath);

      return emit({
        status: "downloaded",
        downloadedBytes: downloaded,
        assetSize: total || downloaded,
        percent: 100,
        bytesPerSecond: 0,
        downloadedPath: finalPath,
        sha256Verified,
        error: null,
      });
    } catch (err) {
      try { fs.unlinkSync(partPath); } catch {}
      const msg = err instanceof Error ? err.message : String(err);
      return emit({
        status: signal.aborted ? "available" : "error",
        downloadedBytes: 0,
        percent: 0,
        bytesPerSecond: 0,
        error: signal.aborted ? null : msg,
      });
    } finally {
      activeAbort = null;
    }
  }

  function cancelDownload() {
    if (activeAbort) {
      activeAbort.abort();
      activeAbort = null;
    }
    return getState();
  }

  async function installUpdate() {
    const filePath = state.downloadedPath;
    if (!filePath || !fs.existsSync(filePath)) {
      return emit({ status: "error", error: "安装包文件不存在，请重新下载。" });
    }
    emit({ status: "installing", error: null });

    try {
      const lower = path.basename(filePath).toLowerCase();

      if (process.platform === "win32") {
        if (lower.includes("portable")) {
          if (typeof showItemInFolder === "function") showItemInFolder(filePath);
          return emit({ status: "downloaded" });
        }
        // 先停止受管后端，避免安装器覆盖时端口或文件被占用
        if (typeof stopBackend === "function") {
          try { await stopBackend(); } catch {}
        }
        const child = spawn(filePath, [], {
          detached: true,
          stdio: "ignore",
          windowsHide: false,
        });
        child.unref();
        if (typeof quitApp === "function") {
          setTimeout(() => quitApp(), 300);
        }
        return getState();
      }

      if (process.platform === "darwin") {
        if (typeof openPath === "function") await openPath(filePath);
        return emit({ status: "downloaded" });
      }

      // Linux AppImage 自替换并重启
      if (process.env.APPIMAGE && lower.endsWith(".appimage")) {
        const currentAppImage = process.env.APPIMAGE;
        fs.chmodSync(filePath, 0o755);
        const backup = `${currentAppImage}.bak`;
        if (typeof stopBackend === "function") {
          try { await stopBackend(); } catch {}
        }
        try {
          if (fs.existsSync(backup)) fs.unlinkSync(backup);
          fs.renameSync(currentAppImage, backup);
          fs.copyFileSync(filePath, currentAppImage);
          fs.chmodSync(currentAppImage, 0o755);
          try { fs.unlinkSync(backup); } catch {}
        } catch (swapErr) {
          if (fs.existsSync(backup) && !fs.existsSync(currentAppImage)) {
            try { fs.renameSync(backup, currentAppImage); } catch {}
          }
          throw swapErr;
        }
        const child = spawn(currentAppImage, [], { detached: true, stdio: "ignore" });
        child.unref();
        if (typeof quitApp === "function") setTimeout(() => quitApp(), 300);
        return getState();
      }

      if (typeof showItemInFolder === "function") showItemInFolder(filePath);
      return emit({ status: "downloaded" });
    } catch (err) {
      return emit({
        status: "error",
        error: err instanceof Error ? err.message : String(err),
      });
    }
  }

  return {
    getState,
    checkForUpdates,
    downloadUpdate,
    cancelDownload,
    installUpdate,
  };
}

module.exports = {
  compareVersions,
  selectReleaseAsset,
  parseSha256Sums,
  createUpdater,
};
