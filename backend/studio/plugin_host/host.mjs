/**
 * Studio Universal Magpie / OpenCode Plugin Host (Node.js ESM)
 *
 * 兼容 OpenCode 1.x 与 Magpie 社区插件协议（@magpie-community/* 等）：
 * - 发现与加载 pkg.main / exports 导出的插件工厂（default.server 或命名导出函数）
 * - 提供 ctx.client.auth.set 与 ctx.magpie.{option, usage, account}
 * - 托管插件目录（plugins.json / plugin-auth.json / plugin-options.json / node_modules）
 * - 支持一键同步本机 ~/.config/magpie/plugins 与登录态，或直接通过 npm 安装/卸载插件
 * - 在 127.0.0.1 随机端口提供本地代理 /proxy/<provider_id>/*，将 StudioGateway 的
 *   Anthropic / Gemini / OpenAI 请求转交给插件的 loader().fetch 执行并流式回传 SSE
 */
import { spawn } from "node:child_process";
import { randomUUID, timingSafeEqual } from "node:crypto";
import fs from "node:fs";
import fsp from "node:fs/promises";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const PLUGIN_DIR = path.resolve(process.env.STUDIO_PLUGIN_DIR || path.join(os.tmpdir(), "studio-plugins"));
const MAGPIE_DIR = process.env.STUDIO_MAGPIE_DIR || path.join(os.homedir(), ".config", "magpie");
const HOST_TOKEN = process.env.STUDIO_PLUGIN_TOKEN || "";
const LISTEN_PORT = Number(process.env.STUDIO_PLUGIN_PORT || 0);

const PLUGINS_JSON = path.join(PLUGIN_DIR, "plugins.json");
const AUTH_JSON = path.join(PLUGIN_DIR, "plugin-auth.json");
const OPTIONS_JSON = path.join(PLUGIN_DIR, "plugin-options.json");
const MODELS_CACHE_JSON = path.join(PLUGIN_DIR, "plugin-models-cache.json");
const PKG_JSON = path.join(PLUGIN_DIR, "package.json");
const NODE_MODULES = path.join(PLUGIN_DIR, "node_modules");

const HOP_BY_HOP = new Set([
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailer",
  "transfer-encoding",
  "upgrade",
  "host",
  "content-length",
  "content-encoding",
]);

const SKIP_AGENT_PLUGINS = /(?:^|[\\/])studio\.agent\.(?:m?js|cjs)$/i;

/** @type {Map<string, any>} providerId -> LoadedProvider */
let providers = new Map();
/** @type {Array<any>} */
let pluginStatuses = [];
/** @type {Map<string, any>} loginId -> LoginSession */
const loginSessions = new Map();
/** @type {Map<string, { ts: number, data: any }>} */
const usageCache = new Map();
/** @type {Map<string, { ts: number, models: Record<string, any> }>} */
const liveModelsCache = new Map();
let reloadNonce = 0;

// ---------- 文件存储工具 ----------

async function ensurePluginDir() {
  await fsp.mkdir(PLUGIN_DIR, { recursive: true });
  if (!fs.existsSync(PKG_JSON)) {
    await writeJsonAtomic(PKG_JSON, {
      name: "studio-plugins",
      private: true,
      type: "module",
      dependencies: {},
    });
  }
  if (!fs.existsSync(PLUGINS_JSON)) {
    await writeJsonAtomic(PLUGINS_JSON, { plugins: [] });
  }
}

function readJsonSync(filePath, fallback) {
  try {
    const raw = fs.readFileSync(filePath, "utf8").replace(/^\uFEFF/, "");
    return JSON.parse(raw);
  } catch {
    return fallback;
  }
}

async function writeJsonAtomic(filePath, value) {
  await fsp.mkdir(path.dirname(filePath), { recursive: true });
  const tmp = `${filePath}.${process.pid}.${Date.now()}.tmp`;
  await fsp.writeFile(tmp, JSON.stringify(value, null, 2), "utf8");
  try {
    await fsp.rename(tmp, filePath);
  } catch {
    await fsp.copyFile(tmp, filePath);
    await fsp.unlink(tmp).catch(() => {});
  }
}

function writeJsonAtomicSync(filePath, value) {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  const tmp = `${filePath}.${process.pid}.${Date.now()}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify(value, null, 2), "utf8");
  try {
    fs.renameSync(tmp, filePath);
  } catch {
    fs.copyFileSync(tmp, filePath);
    try { fs.unlinkSync(tmp); } catch {}
  }
}

function loadPluginsRegistry() {
  const data = readJsonSync(PLUGINS_JSON, { plugins: [] });
  const list = Array.isArray(data?.plugins) ? data.plugins : [];
  return list
    .filter((item) => item && typeof item === "object" && typeof item.spec === "string" && item.spec.trim())
    .map((item) => ({
      spec: item.spec.trim(),
      pkgName: typeof item.pkgName === "string" ? item.pkgName.trim() : parsePackageName(item.spec.trim()),
      enabled: item.enabled !== false,
      source: typeof item.source === "string" ? item.source : "npm",
      installedAt: Number(item.installedAt || 0),
    }));
}

async function savePluginsRegistry(entries) {
  await writeJsonAtomic(PLUGINS_JSON, { plugins: entries });
}

function loadAuthStore() {
  const raw = readJsonSync(AUTH_JSON, {});
  return raw && typeof raw === "object" && !Array.isArray(raw) ? raw : {};
}

function getAuthRecord(providerId) {
  const store = loadAuthStore();
  const entry = store[providerId];
  if (!entry || typeof entry !== "object") return undefined;
  return entry;
}

function saveAuthRecord(providerId, record) {
  const store = loadAuthStore();
  if (!record) {
    delete store[providerId];
  } else {
    store[providerId] = record;
  }
  writeJsonAtomicSync(AUTH_JSON, store);
  usageCache.delete(providerId);
  liveModelsCache.delete(providerId);
}

function loadOptionsStore() {
  const raw = readJsonSync(OPTIONS_JSON, {});
  return raw && typeof raw === "object" && !Array.isArray(raw) ? raw : {};
}

function getProviderOptions(providerId) {
  const store = loadOptionsStore();
  const entry = store[providerId];
  return entry && typeof entry === "object" && !Array.isArray(entry) ? entry : {};
}

function getOptionValue(providerId, key) {
  return getProviderOptions(providerId)[key];
}

async function saveProviderOptions(providerId, patch) {
  const store = loadOptionsStore();
  const prev = getProviderOptions(providerId);
  store[providerId] = { ...prev, ...patch };
  await writeJsonAtomic(OPTIONS_JSON, store);
  return store[providerId];
}

function summarizeAccount(auth) {
  if (!auth || typeof auth !== "object") return { signed_in: false, label: "", type: "" };
  const email =
    auth.metadata?.email ||
    auth.email ||
    auth.metadata?.account ||
    auth.metadata?.orgName ||
    auth.metadata?.org ||
    auth.metadata?.name ||
    auth.accountId ||
    "";
  const kind = String(auth.type || (auth.refresh ? "oauth" : auth.key ? "api" : "oauth"));
  const hasSecret = Boolean(auth.key || auth.access || auth.refresh || auth.token || auth.metadata);
  if (!hasSecret) return { signed_in: false, label: "", type: "" };
  return {
    signed_in: true,
    type: kind,
    label: String(email || (kind === "api" ? "API Key" : "已授权账号")),
    expires: typeof auth.expires === "number" ? auth.expires : null,
  };
}

// ---------- 包名解析与插件加载 ----------

function isLocalSpec(spec) {
  if (!spec) return false;
  if (spec.startsWith("file://")) return true;
  if (spec.startsWith("./") || spec.startsWith("../") || spec.startsWith("/") || /^[A-Za-z]:[\\/]/.test(spec)) {
    return true;
  }
  return fs.existsSync(spec);
}

function parsePackageName(spec) {
  const trimmed = String(spec || "").trim();
  if (!trimmed) return "";
  if (isLocalSpec(trimmed)) {
    return path.basename(trimmed).replace(/\.(tgz|tar\.gz|mjs|js|cjs)$/i, "");
  }
  if (trimmed.startsWith("@")) {
    const slash = trimmed.indexOf("/");
    if (slash < 0) return trimmed;
    const at = trimmed.indexOf("@", slash + 1);
    return at > 0 ? trimmed.slice(0, at) : trimmed;
  }
  const at = trimmed.indexOf("@");
  return at > 0 ? trimmed.slice(0, at) : trimmed;
}

function pluginsOf(mod) {
  const def = mod?.default;
  if (def && typeof def === "object" && ("server" in def || "id" in def || "tui" in def)) {
    return typeof def.server === "function" ? [def.server] : [];
  }
  const out = [];
  for (const val of Object.values(mod ?? {})) {
    const fn =
      typeof val === "function"
        ? val
        : val && typeof val === "object" && typeof val.server === "function"
          ? val.server
          : null;
    if (fn && !out.includes(fn)) out.push(fn);
  }
  return out;
}

function mapNpmToProtocol(npmPkg) {
  const s = String(npmPkg || "").toLowerCase();
  if (s.includes("anthropic")) return "anthropic";
  if (s.includes("google") || s.includes("gemini")) return "gemini";
  if (s === "@ai-sdk/openai") return "responses";
  return "chat";
}

function normalizeModelEntry(modelId, raw) {
  if (!raw || typeof raw !== "object") {
    return {
      id: modelId,
      display_name: modelId,
      context_window: null,
      max_output_tokens: null,
      reasoning_levels: [],
      images: false,
      pricing: null,
    };
  }
  const limit = raw.limit && typeof raw.limit === "object" ? raw.limit : {};
  const caps = raw.capabilities && typeof raw.capabilities === "object" ? raw.capabilities : {};
  const variants = raw.variants && typeof raw.variants === "object" ? Object.keys(raw.variants) : [];
  const hasReasoning = Boolean(raw.reasoning || caps.reasoning || variants.length > 0);
  const reasoningLevels = variants.length > 0 ? variants : hasReasoning ? ["low", "medium", "high"] : [];
  const images = Boolean(
    raw.attachment ||
      raw.image ||
      raw.images ||
      caps.attachment ||
      caps.input?.image ||
      (Array.isArray(raw.modalities?.input) && raw.modalities.input.includes("image")),
  );
  let pricing = null;
  const cost = raw.cost && typeof raw.cost === "object" ? raw.cost : null;
  if (cost && (Number(cost.input) > 0 || Number(cost.output) > 0)) {
    const inp = Number(cost.input || 0);
    const outp = Number(cost.output || 0);
    const div = inp >= 0.001 || outp >= 0.001 ? 1_000_000 : 1;
    pricing = {
      prompt: String(inp / div),
      completion: String(outp / div),
    };
    const cacheRead = Number(cost.cache?.read || 0);
    if (cacheRead > 0) pricing.input_cache_read = String(cacheRead / div);
  }
  return {
    id: modelId,
    display_name: String(raw.name || modelId),
    context_window: Number(limit.context || raw.context || 0) || null,
    max_output_tokens: Number(limit.output || raw.output || 0) || null,
    reasoning_levels: reasoningLevels,
    images,
    pricing,
  };
}

function resolvePluginEntry(entry) {
  const spec = entry.spec;
  if (isLocalSpec(spec)) {
    const abs = spec.startsWith("file://") ? fileURLToPath(spec) : path.resolve(spec);
    if (fs.existsSync(abs) && fs.statSync(abs).isFile()) {
      return { entryFile: abs, pkgDir: path.dirname(abs), pkgJson: readJsonSync(path.join(path.dirname(abs), "package.json"), {}) };
    }
    if (fs.existsSync(abs) && fs.statSync(abs).isDirectory()) {
      return resolvePackageDir(abs);
    }
  }
  const pkgName = entry.pkgName || parsePackageName(spec);
  if (!pkgName) throw new Error(`无法解析包名: ${spec}`);
  const pkgDir = path.join(NODE_MODULES, ...pkgName.split("/"));
  if (!fs.existsSync(pkgDir)) {
    throw new Error(`插件包未安装：${pkgName}`);
  }
  return resolvePackageDir(pkgDir);
}

function resolvePackageDir(pkgDir) {
  const pkgJson = readJsonSync(path.join(pkgDir, "package.json"), {});
  const candidates = [];
  if (typeof pkgJson.main === "string" && pkgJson.main.trim()) {
    candidates.push(pkgJson.main.trim());
  }
  if (typeof pkgJson.exports === "string") {
    candidates.push(pkgJson.exports);
  } else if (pkgJson.exports && typeof pkgJson.exports === "object") {
    const dot = pkgJson.exports["."];
    if (typeof dot === "string") candidates.push(dot);
    else if (dot && typeof dot === "object") {
      if (typeof dot.import === "string") candidates.push(dot.import);
      if (typeof dot.default === "string") candidates.push(dot.default);
    }
  }
  candidates.push("./opencode.mjs", "./index.mjs", "./index.js");

  for (const rel of candidates) {
    const abs = path.resolve(pkgDir, rel);
    if (fs.existsSync(abs) && fs.statSync(abs).isFile()) {
      return { entryFile: abs, pkgDir, pkgJson };
    }
  }
  throw new Error(`在 ${pkgDir} 中找不到可用入口文件`);
}

function pickLocalized(enVal, mapVal) {
  if (mapVal && typeof mapVal === "object") {
    if (typeof mapVal.zh === "string" && mapVal.zh.trim()) return mapVal.zh.trim();
    if (typeof mapVal["zh-CN"] === "string" && mapVal["zh-CN"].trim()) return mapVal["zh-CN"].trim();
  }
  return String(enVal || "");
}

async function fetchLiveModelsForProvider(lp, timeoutMs = 8000) {
  const auth = getAuthRecord(lp.id);
  if (!auth || typeof lp.hooks.provider?.models !== "function") return null;
  const cached = liveModelsCache.get(lp.id);
  if (cached && Date.now() - cached.ts < 5 * 60 * 1000) return cached.models;
  const providerStub = {
    id: lp.id,
    name: lp.name,
    models: lp.staticModelsRaw,
  };
  try {
    const result = await Promise.race([
      lp.hooks.provider.models(providerStub, { auth }),
      new Promise((_, reject) => setTimeout(() => reject(new Error("刷新模型列表超时")), timeoutMs)),
    ]);
    if (result && typeof result === "object" && Object.keys(result).length > 0) {
      liveModelsCache.set(lp.id, { ts: Date.now(), models: result });
      savePersistedModelsCache(lp.id, result);
      return result;
    }
  } catch {
    return null;
  }
  return null;
}

function loadPersistedModelsCache() {
  const raw = readJsonSync(MODELS_CACHE_JSON, {});
  return raw && typeof raw === "object" && !Array.isArray(raw) ? raw : {};
}

function savePersistedModelsCache(providerId, rawModelsMap) {
  try {
    const all = loadPersistedModelsCache();
    all[providerId] = rawModelsMap;
    writeJsonAtomicSync(MODELS_CACHE_JSON, all);
  } catch {}
}

function buildProviderModelsPayload(lp, rawModelsMap) {
  const models = [];
  const modelMeta = {};
  for (const [mid, raw] of Object.entries(rawModelsMap || {})) {
    if (!mid) continue;
    models.push(mid);
    const norm = normalizeModelEntry(mid, raw);
    modelMeta[mid] = {
      display_name: norm.display_name,
      context_window: norm.context_window,
      max_output_tokens: norm.max_output_tokens,
      reasoning_levels: norm.reasoning_levels,
      images: norm.images,
      pricing: norm.pricing,
    };
  }
  return { models, model_meta: modelMeta };
}

async function serializeProvider(lp, { refreshModels = false } = {}) {
  const auth = getAuthRecord(lp.id);
  const account = summarizeAccount(auth);
  let modelsRaw = lp.staticModelsRaw;
  if (account.signed_in) {
    if (refreshModels) liveModelsCache.delete(lp.id);
    const live = await fetchLiveModelsForProvider(lp, refreshModels ? 20000 : 8000);
    if (live && Object.keys(live).length > 0) {
      modelsRaw = live;
    }
  }
  if (!modelsRaw || Object.keys(modelsRaw).length === 0) {
    const persisted = loadPersistedModelsCache()[lp.id];
    if (persisted && typeof persisted === "object" && Object.keys(persisted).length > 0) {
      modelsRaw = persisted;
    }
  }
  const { models, model_meta } = buildProviderModelsPayload(lp, modelsRaw);

  let cliInfo = null;
  if (lp.hooks.auth?.cli && typeof lp.hooks.auth.cli === "object") {
    let installed = false;
    try {
      installed = Boolean(await lp.hooks.auth.cli.installed?.());
    } catch {
      installed = false;
    }
    cliInfo = {
      name: String(lp.hooks.auth.cli.name || lp.id),
      installed,
      can_install: typeof lp.hooks.auth.cli.install === "function",
      manual: typeof lp.hooks.auth.cli.manual === "string" ? lp.hooks.auth.cli.manual : "",
    };
  }

  const methods = Array.isArray(lp.hooks.auth?.methods)
    ? lp.hooks.auth.methods.map((m, index) => ({
        index,
        type: String(m.type || "oauth"),
        label: pickLocalized(m.label, m.labels),
        placeholder: typeof m.placeholder === "string" ? m.placeholder : "",
        prompts: Array.isArray(m.prompts)
          ? m.prompts.map((pr) => ({
              key: String(pr.key || ""),
              type: String(pr.type || "text"),
              message: pickLocalized(pr.message, pr.messages),
              placeholder: typeof pr.placeholder === "string" ? pr.placeholder : "",
            }))
          : [],
      }))
    : [];

  const savedOpts = getProviderOptions(lp.id);
  const options = Array.isArray(lp.hooks.auth?.options)
    ? lp.hooks.auth.options.map((opt) => ({
        key: String(opt.key || ""),
        label: pickLocalized(opt.label, opt.labels),
        description: pickLocalized(opt.description, opt.descriptions),
        value: savedOpts[opt.key] === true,
      }))
    : [];

  return {
    id: lp.id,
    name: lp.name,
    plugin_spec: lp.spec,
    pkg_name: lp.pkgName,
    version: lp.version,
    npm: lp.npm,
    protocol: lp.protocol,
    base_url: lp.baseURL,
    models,
    model_meta,
    account,
    cli: cliInfo,
    methods,
    options,
    can_import: typeof lp.hooks.auth?.import === "function",
    import_hint: pickLocalized(lp.hooks.auth?.importFrom, lp.hooks.auth?.importFroms),
    has_usage: typeof lp.hooks.auth?.usage === "function",
  };
}

async function loadAllPlugins({ refreshModels = false } = {}) {
  await ensurePluginDir();
  reloadNonce += 1;
  const entries = loadPluginsRegistry();
  const nextProviders = new Map();
  const nextStatuses = [];

  for (const entry of entries) {
    const status = {
      spec: entry.spec,
      pkg_name: entry.pkgName,
      enabled: entry.enabled,
      source: entry.source,
      version: "",
      description: "",
      providers: [],
      error: null,
    };
    if (!entry.enabled) {
      nextStatuses.push(status);
      continue;
    }
    try {
      const { entryFile, pkgJson } = resolvePluginEntry(entry);
      status.version = String(pkgJson.version || "");
      status.description = String(pkgJson.description || "");
      const modUrl = `${pathToFileURL(entryFile).href}?v=${reloadNonce}`;
      const mod = await import(modUrl);
      const factories = pluginsOf(mod);
      if (factories.length === 0) {
        throw new Error("未在入口模块中找到 OpenCode/Magpie 插件工厂导出");
      }

      for (const factory of factories) {
        let resolvedProviderId = "";
        const ctx = {
          client: {
            auth: {
              set: async ({ path: p, body } = {}) => {
                const pid = String(p?.id || resolvedProviderId || "").trim();
                if (pid && body) saveAuthRecord(pid, body);
              },
            },
          },
          magpie: {
            option: (pid, key) => getOptionValue(pid || resolvedProviderId, key),
            usage: () => {},
            account: (pid) => summarizeAccount(getAuthRecord(pid || resolvedProviderId)).label,
          },
          directory: PLUGIN_DIR,
          worktree: PLUGIN_DIR,
        };

        const hooks = (await factory(ctx)) || {};
        const cfg = { provider: {} };
        if (typeof hooks.config === "function") {
          await hooks.config(cfg);
        }
        const cfgProviderIds = Object.keys(cfg.provider || {});
        const pid = String(hooks.auth?.provider || hooks.provider?.id || cfgProviderIds[0] || "").trim();
        if (!pid) continue;
        resolvedProviderId = pid;

        const pCfg = cfg.provider?.[pid] || {};
        const npmPkg = String(pCfg.npm || hooks.provider?.npm || "@ai-sdk/openai-compatible");
        const protocol = mapNpmToProtocol(npmPkg);
        const lp = {
          id: pid,
          name: String(pCfg.name || pid),
          spec: entry.spec,
          pkgName: entry.pkgName || String(pkgJson.name || pid),
          version: String(pkgJson.version || ""),
          npm: npmPkg,
          protocol,
          baseURL: String(pCfg.api || pCfg.baseURL || ""),
          staticModelsRaw: pCfg.models && typeof pCfg.models === "object" ? pCfg.models : {},
          hooks,
        };
        nextProviders.set(pid, lp);
        status.providers.push(pid);
      }
    } catch (err) {
      status.error = err instanceof Error ? err.message : String(err);
    }
    nextStatuses.push(status);
  }

  providers = nextProviders;
  pluginStatuses = nextStatuses;

  const serializedProviders = await Promise.all(
    Array.from(providers.values()).map((lp) => serializeProvider(lp, { refreshModels })),
  );
  return { plugins: pluginStatuses, providers: serializedProviders };
}

// ---------- npm 安装 / 卸载 / 本机 Magpie 插件一键同步 ----------

function runNpm(args, cwd) {
  return new Promise((resolve, reject) => {
    const isWin = process.platform === "win32";
    const child = spawn(isWin ? "npm.cmd" : "npm", args, {
      cwd,
      shell: isWin,
      windowsHide: true,
      env: { ...process.env, npm_config_loglevel: "warn" },
    });
    let stdout = "";
    let stderr = "";
    child.stdout?.on("data", (d) => { stdout += String(d); });
    child.stderr?.on("data", (d) => { stderr += String(d); });
    child.on("error", reject);
    child.on("close", (code) => {
      if (code === 0) resolve({ stdout, stderr });
      else reject(new Error((stderr || stdout || `npm exited with code ${code}`).trim().slice(0, 1200)));
    });
  });
}

async function installPlugin(spec) {
  await ensurePluginDir();
  const cleanSpec = String(spec || "").trim();
  if (!cleanSpec) throw new Error("请提供插件包名或本地路径");
  let pkgName = parsePackageName(cleanSpec);
  let source = "npm";

  if (isLocalSpec(cleanSpec)) {
    const abs = path.resolve(cleanSpec);
    if (!fs.existsSync(abs)) throw new Error(`找不到本地路径：${abs}`);
    if (fs.statSync(abs).isFile() && /\.(tgz|tar\.gz)$/i.test(abs)) {
      await runNpm(["install", "--no-audit", "--no-fund", "--save", abs], PLUGIN_DIR);
      const pkg = readJsonSync(PKG_JSON, { dependencies: {} });
      const matched = Object.entries(pkg.dependencies || {}).find(([, v]) => String(v).includes(path.basename(abs)));
      if (matched) pkgName = matched[0];
      source = "local-tgz";
    } else {
      source = "local";
      const localPkg = fs.statSync(abs).isDirectory() ? readJsonSync(path.join(abs, "package.json"), {}) : {};
      if (localPkg.name) pkgName = String(localPkg.name);
    }
  } else {
    await runNpm(["install", "--no-audit", "--no-fund", "--save", cleanSpec], PLUGIN_DIR);
  }

  const entries = loadPluginsRegistry();
  const idx = entries.findIndex((e) => e.pkgName === pkgName || e.spec === cleanSpec);
  const record = { spec: cleanSpec, pkgName, enabled: true, source, installedAt: Date.now() };
  if (idx >= 0) entries[idx] = record;
  else entries.push(record);
  await savePluginsRegistry(entries);
  return await loadAllPlugins({ refreshModels: true });
}

async function uninstallPlugin(nameOrSpec) {
  await ensurePluginDir();
  const target = String(nameOrSpec || "").trim();
  const entries = loadPluginsRegistry();
  const found = entries.find((e) => e.pkgName === target || e.spec === target);
  const remaining = entries.filter((e) => e.pkgName !== target && e.spec !== target);
  await savePluginsRegistry(remaining);

  const pkgName = found?.pkgName || parsePackageName(target);
  if (pkgName && found?.source !== "local") {
    await runNpm(["uninstall", "--no-audit", "--no-fund", pkgName], PLUGIN_DIR).catch(() => {});
  }
  return await loadAllPlugins();
}

async function togglePlugin(nameOrSpec, enabled) {
  await ensurePluginDir();
  const target = String(nameOrSpec || "").trim();
  const entries = loadPluginsRegistry();
  let changed = false;
  for (const e of entries) {
    if (e.pkgName === target || e.spec === target) {
      e.enabled = Boolean(enabled);
      changed = true;
    }
  }
  if (!changed) throw new Error(`未找到插件：${target}`);
  await savePluginsRegistry(entries);
  return await loadAllPlugins();
}

async function copyDirRecursive(src, dst) {
  await fsp.mkdir(path.dirname(dst), { recursive: true });
  await fsp.cp(src, dst, { recursive: true, force: true, dereference: true });
}

function inspectLocalMagpiePlugins() {
  const pluginsCfg = readJsonSync(path.join(MAGPIE_DIR, "plugins.json"), { plugins: [] });
  const mpPkg = readJsonSync(path.join(MAGPIE_DIR, "plugins", "package.json"), { dependencies: {} });
  const rawList = Array.isArray(pluginsCfg?.plugins) ? pluginsCfg.plugins : [];
  const specs = [];
  const seen = new Set();

  for (const item of rawList) {
    const spec = typeof item === "string" ? item.trim() : String(item?.spec || "").trim();
    if (!spec || SKIP_AGENT_PLUGINS.test(spec)) continue;
    const pkgName = parsePackageName(spec);
    if (!pkgName || seen.has(pkgName)) continue;
    seen.add(pkgName);
    specs.push({ spec, pkgName });
  }
  for (const depName of Object.keys(mpPkg?.dependencies || {})) {
    if (seen.has(depName)) continue;
    seen.add(depName);
    specs.push({ spec: `${depName}@latest`, pkgName: depName });
  }
  const mpAuth = readJsonSync(path.join(MAGPIE_DIR, "plugin-auth.json"), {});
  const signedInProviders =
    mpAuth && typeof mpAuth === "object" && !Array.isArray(mpAuth)
      ? Object.entries(mpAuth)
          .filter(([, rec]) => summarizeAccount(rec).signed_in)
          .map(([pid]) => pid)
      : [];
  return {
    found: specs.length > 0,
    magpie_dir: MAGPIE_DIR,
    plugins: specs,
    has_auth: signedInProviders.length > 0,
    signed_in_providers: signedInProviders,
  };
}

async function syncFromLocalMagpie({ copyAuth = true } = {}) {
  await ensurePluginDir();
  const info = inspectLocalMagpiePlugins();
  if (!info.found) {
    return { synced: [], auth_copied: [], ...(await loadAllPlugins()) };
  }
  const mpNodeModules = path.join(MAGPIE_DIR, "plugins", "node_modules");
  const mpDist = path.join(MAGPIE_DIR, "plugins", "dist");
  if (fs.existsSync(mpNodeModules)) {
    await copyDirRecursive(mpNodeModules, NODE_MODULES);
  }
  if (fs.existsSync(mpDist)) {
    await copyDirRecursive(mpDist, path.join(PLUGIN_DIR, "dist"));
  }

  const entries = loadPluginsRegistry();
  const synced = [];
  for (const item of info.plugins) {
    const installedDir = path.join(NODE_MODULES, ...item.pkgName.split("/"));
    if (!fs.existsSync(installedDir) && !isLocalSpec(item.spec)) {
      try {
        await runNpm(["install", "--no-audit", "--no-fund", "--save", item.spec], PLUGIN_DIR);
      } catch {
        continue;
      }
    }
    const idx = entries.findIndex((e) => e.pkgName === item.pkgName);
    const rec = {
      spec: item.spec,
      pkgName: item.pkgName,
      enabled: true,
      source: "magpie-sync",
      installedAt: Date.now(),
    };
    if (idx >= 0) entries[idx] = rec;
    else entries.push(rec);
    synced.push(item.pkgName);
  }
  await savePluginsRegistry(entries);

  const authCopied = [];
  if (copyAuth && fs.existsSync(path.join(MAGPIE_DIR, "plugin-auth.json"))) {
    const mpAuth = readJsonSync(path.join(MAGPIE_DIR, "plugin-auth.json"), {});
    if (mpAuth && typeof mpAuth === "object") {
      const cur = loadAuthStore();
      for (const [pid, rec] of Object.entries(mpAuth)) {
        if (rec && typeof rec === "object" && summarizeAccount(rec).signed_in) {
          cur[pid] = rec;
          authCopied.push(pid);
        }
      }
      if (authCopied.length > 0) {
        await writeJsonAtomic(AUTH_JSON, cur);
      }
    }
  }

  // 从本机 Magpie 的 plugin-providers.json 预填模型缓存（加速首次展示与离线回退）
  const mpProvFile = path.join(MAGPIE_DIR, "plugin-providers.json");
  if (fs.existsSync(mpProvFile)) {
    const rawProv = readJsonSync(mpProvFile, null);
    const items = Array.isArray(rawProv)
      ? rawProv
      : rawProv && typeof rawProv === "object"
        ? Object.values(rawProv)
        : [];
    const cache = loadPersistedModelsCache();
    let touched = false;
    for (const item of items) {
      if (!item || typeof item !== "object" || !item.id || !Array.isArray(item.models)) continue;
      const bucket = {};
      for (const m of item.models) {
        if (m && typeof m === "object" && m.id) bucket[String(m.id)] = m;
      }
      if (Object.keys(bucket).length > 0) {
        cache[String(item.id)] = bucket;
        touched = true;
      }
    }
    if (touched) await writeJsonAtomic(MODELS_CACHE_JSON, cache);
  }

  const loaded = await loadAllPlugins({ refreshModels: false });
  return { synced, auth_copied: authCopied, ...loaded };
}

// ---------- 登录流程管理 ----------

function extractAuthPayload(res) {
  if (!res || typeof res !== "object") return null;
  if (res.type === "failed") return null;
  const { type: _resType, ...rest } = res;
  if (rest.key && !rest.refresh && !rest.access) {
    return { type: "api", ...rest };
  }
  if (rest.refresh || rest.access) {
    return { type: "oauth", ...rest };
  }
  return { type: "oauth", ...rest };
}

async function startProviderAuth(providerId, methodIndex = 0, inputs = {}) {
  const lp = providers.get(providerId);
  if (!lp) throw new Error(`未找到已加载插件供应商：${providerId}`);
  const methods = Array.isArray(lp.hooks.auth?.methods) ? lp.hooks.auth.methods : [];
  const method = methods[methodIndex];
  if (!method) throw new Error(`无效的登录方式索引：${methodIndex}`);

  if (method.type === "api") {
    const key = String(inputs?.key || "").trim();
    if (!key) throw new Error("请输入 API Key");
    saveAuthRecord(providerId, { type: "api", key });
    const serialized = await serializeProvider(lp, { refreshModels: true });
    return { status: "completed", provider: serialized };
  }

  if (typeof method.authorize !== "function") {
    throw new Error("该登录方式未实现 authorize()");
  }

  const authFlow = await method.authorize(inputs && Object.keys(inputs).length > 0 ? inputs : undefined);
  if (!authFlow || authFlow.type === "failed") {
    return {
      status: "failed",
      error: String(authFlow?.error || "登录初始化失败"),
    };
  }

  if (authFlow.type === "success") {
    const payload = extractAuthPayload(authFlow);
    if (payload) saveAuthRecord(providerId, payload);
    const serialized = await serializeProvider(lp, { refreshModels: true });
    return { status: "completed", provider: serialized };
  }

  const loginId = randomUUID();
  const session = {
    id: loginId,
    providerId,
    method: String(authFlow.method || "auto"),
    url: String(authFlow.url || ""),
    instructions: String(authFlow.instructions || ""),
    callback: authFlow.callback,
    status: "pending",
    error: null,
    createdAt: Date.now(),
  };
  loginSessions.set(loginId, session);

  for (const [k, v] of loginSessions) {
    if (Date.now() - v.createdAt > 15 * 60 * 1000) loginSessions.delete(k);
  }

  if (session.method === "auto" && typeof session.callback === "function") {
    const pendingPromise = Promise.resolve()
      .then(() => session.callback())
      .then((res) => {
        if (!res || res.type === "failed") {
          session.status = "failed";
          session.error = String(res?.error || "授权未完成");
        } else {
          const payload = extractAuthPayload(res);
          if (payload) saveAuthRecord(providerId, payload);
          session.status = "completed";
        }
      })
      .catch((err) => {
        session.status = "failed";
        session.error = err instanceof Error ? err.message : String(err);
      });

    await Promise.race([pendingPromise, new Promise((r) => setTimeout(r, 350))]);
    if (session.status === "completed") {
      const serialized = await serializeProvider(lp, { refreshModels: true });
      return {
        login_id: loginId,
        status: "completed",
        method: session.method,
        url: session.url,
        instructions: session.instructions,
        provider: serialized,
      };
    }
    if (session.status === "failed") {
      return {
        login_id: loginId,
        status: "failed",
        error: session.error || "授权失败",
      };
    }
  }

  return {
    login_id: loginId,
    status: session.status,
    method: session.method,
    url: session.url,
    instructions: session.instructions,
  };
}

async function pollProviderAuth(loginId) {
  const session = loginSessions.get(loginId);
  if (!session) throw new Error("登录会话不存在或已过期");
  const out = {
    login_id: loginId,
    provider_id: session.providerId,
    status: session.status,
    method: session.method,
    url: session.url,
    instructions: session.instructions,
    error: session.error,
  };
  if (session.status === "completed") {
    const lp = providers.get(session.providerId);
    if (lp) out.provider = await serializeProvider(lp, { refreshModels: true });
  }
  return out;
}

async function submitProviderAuthCode(loginId, code) {
  const session = loginSessions.get(loginId);
  if (!session) throw new Error("登录会话不存在或已过期");
  if (typeof session.callback !== "function") throw new Error("该登录会话不支持提交授权码");
  try {
    const res = await session.callback(String(code || "").trim());
    if (!res || res.type === "failed") {
      session.status = "failed";
      session.error = String(res?.error || "授权码校验失败");
      return { login_id: loginId, status: "failed", error: session.error };
    }
    const payload = extractAuthPayload(res);
    if (payload) saveAuthRecord(session.providerId, payload);
    session.status = "completed";
    const lp = providers.get(session.providerId);
    const provider = lp ? await serializeProvider(lp, { refreshModels: true }) : null;
    return { login_id: loginId, status: "completed", provider };
  } catch (err) {
    session.status = "failed";
    session.error = err instanceof Error ? err.message : String(err);
    return { login_id: loginId, status: "failed", error: session.error };
  }
}

async function importProviderAccount(providerId, text) {
  const lp = providers.get(providerId);
  if (!lp) throw new Error(`未找到已加载插件供应商：${providerId}`);
  if (typeof lp.hooks.auth?.import !== "function") throw new Error("该插件不支持导入账号文件");
  const res = await lp.hooks.auth.import([String(text || "")]);
  const list = Array.isArray(res) ? res : res?.accounts || (res ? [res] : []);
  const firstOk = list.find((item) => item && item.type !== "failed");
  if (!firstOk) {
    const firstErr = list.find((item) => item?.error)?.error || "未能从内容中解析出有效账号";
    throw new Error(String(firstErr));
  }
  const payload = extractAuthPayload(firstOk);
  if (payload) saveAuthRecord(providerId, payload);
  return { imported: list.length, provider: await serializeProvider(lp, { refreshModels: true }) };
}

async function getProviderUsage(providerId, force = false) {
  const lp = providers.get(providerId);
  if (!lp) throw new Error(`未找到已加载插件供应商：${providerId}`);
  if (typeof lp.hooks.auth?.usage !== "function") return { supported: false };
  const cached = usageCache.get(providerId);
  if (!force && cached && Date.now() - cached.ts < 60_000) {
    return cached.data;
  }
  const getAuth = async () => getAuthRecord(providerId);
  const data = await Promise.race([
    lp.hooks.auth.usage(getAuth),
    new Promise((_, reject) => setTimeout(() => reject(new Error("读取额度超时")), 20_000)),
  ]);
  const out = { supported: true, provider_id: providerId, provider_name: lp.name, ...(data || {}) };
  if (!out.error) {
    usageCache.set(providerId, { ts: Date.now(), data: out });
  }
  return out;
}

// ---------- 模型推理代理 (/proxy/:providerId/*) ----------

async function handleProxy(req, res, providerId, restPathWithQuery) {
  const lp = providers.get(providerId);
  if (!lp) {
    return sendJson(res, 404, { error: { message: `插件供应商「${providerId}」未加载` } });
  }
  if (typeof lp.hooks.auth?.loader !== "function") {
    return sendJson(res, 501, { error: { message: `插件「${providerId}」未提供 auth.loader()` } });
  }

  const rawBody = await readBodyBuffer(req);
  const getAuth = async () => getAuthRecord(providerId);
  const providerStub = { id: lp.id, name: lp.name, models: lp.staticModelsRaw };

  let loaded;
  try {
    loaded = await lp.hooks.auth.loader(getAuth, providerStub);
  } catch (err) {
    return sendJson(res, 401, { error: { message: `插件认证加载失败：${err instanceof Error ? err.message : String(err)}` } });
  }

  if (!loaded || (!loaded.fetch && !loaded.baseURL && !loaded.apiKey)) {
    return sendJson(res, 401, {
      error: { message: `插件供应商「${lp.name}」尚未登录，请在「网关与模型 → 插件」中完成授权登录。` },
    });
  }

  const base = String(loaded.baseURL || lp.baseURL || "https://plugin.local/v1").replace(/\/+$/, "");
  let sub = String(restPathWithQuery || "").replace(/^\/+/, "");
  if (base.endsWith("/v1") && sub.startsWith("v1/")) {
    sub = sub.slice(3);
  }
  const targetUrl = sub ? `${base}/${sub}` : base;

  const outHeaders = {};
  for (const [k, v] of Object.entries(req.headers)) {
    const lk = k.toLowerCase();
    if (HOP_BY_HOP.has(lk) || lk === "authorization" || lk === "x-api-key" || lk === "x-goog-api-key") {
      continue;
    }
    if (v !== undefined) {
      outHeaders[lk] = Array.isArray(v) ? v.join(", ") : String(v);
    }
  }
  if (loaded.headers && typeof loaded.headers === "object") {
    for (const [k, v] of Object.entries(loaded.headers)) {
      if (v !== undefined && v !== null) outHeaders[k.toLowerCase()] = String(v);
    }
  }
  if (loaded.apiKey) {
    if (lp.protocol === "anthropic") {
      outHeaders["x-api-key"] = String(loaded.apiKey);
    } else if (lp.protocol === "gemini") {
      outHeaders["x-goog-api-key"] = String(loaded.apiKey);
    } else {
      outHeaders["authorization"] = `Bearer ${loaded.apiKey}`;
    }
  }

  let modelId = "";
  try {
    const parsed = rawBody.length ? JSON.parse(rawBody.toString("utf8")) : null;
    if (parsed && typeof parsed.model === "string") modelId = parsed.model;
  } catch {}
  const sessionID = String(outHeaders["x-magpie-session"] || outHeaders["x-studio-session"] || "").trim();
  if (sessionID && !outHeaders["x-magpie-session"]) {
    outHeaders["x-magpie-session"] = sessionID;
  }
  if (typeof lp.hooks["chat.headers"] === "function") {
    try {
      await lp.hooks["chat.headers"](
        { sessionID, model: { providerID: lp.id, id: modelId }, provider: { info: { id: lp.id } } },
        { headers: outHeaders },
      );
    } catch {}
  }

  const ac = new AbortController();
  const onAbort = () => {
    if (!res.writableEnded) ac.abort();
  };
  req.on("aborted", onAbort);
  res.on("close", onAbort);

  try {
    const fetcher = typeof loaded.fetch === "function" ? loaded.fetch : globalThis.fetch;
    const init = {
      method: req.method || "POST",
      headers: outHeaders,
      signal: ac.signal,
    };
    if (rawBody.length > 0 && req.method !== "GET" && req.method !== "HEAD") {
      init.body = rawBody.toString("utf8");
    }

    const upstream = await fetcher(targetUrl, init);
    const respHeaders = {};
    upstream.headers?.forEach?.((val, key) => {
      if (!HOP_BY_HOP.has(key.toLowerCase())) {
        respHeaders[key] = val;
      }
    });
    if (respHeaders["content-type"]?.includes("text/event-stream")) {
      respHeaders["cache-control"] = "no-cache";
      respHeaders["x-accel-buffering"] = "no";
    }
    res.writeHead(upstream.status || 200, respHeaders);

    if (!upstream.body) {
      const txt = await upstream.text().catch(() => "");
      res.end(txt);
      return;
    }

    const reader = upstream.body.getReader();
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        if (value && value.length > 0 && !res.destroyed) {
          res.write(Buffer.from(value));
        }
      }
    } finally {
      reader.releaseLock?.();
    }
    if (!res.writableEnded) res.end();
  } catch (err) {
    if (ac.signal.aborted || err?.name === "AbortError") {
      if (!res.writableEnded) res.end();
      return;
    }
    const msg = err instanceof Error ? err.message : String(err);
    if (!res.headersSent) {
      sendJson(res, 502, { error: { message: `插件调用失败：${msg}` } });
    } else if (!res.writableEnded) {
      res.end();
    }
  } finally {
    req.off("aborted", onAbort);
    res.off("close", onAbort);
  }
}

// ---------- HTTP 工具与路由 ----------

function checkAuthToken(req) {
  if (!HOST_TOKEN) return true;
  const auth = String(req.headers.authorization || "");
  if (!auth.startsWith("Bearer ")) return false;
  const got = Buffer.from(auth.slice(7));
  const want = Buffer.from(HOST_TOKEN);
  return got.length === want.length && timingSafeEqual(got, want);
}

function sendJson(res, status, data) {
  if (res.headersSent) return;
  const body = JSON.stringify(data);
  res.writeHead(status, {
    "Content-Type": "application/json; charset=utf-8",
    "Content-Length": Buffer.byteLength(body),
  });
  res.end(body);
}

function readBodyBuffer(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", () => resolve(Buffer.concat(chunks)));
    req.on("error", reject);
  });
}

async function readJsonBody(req) {
  const buf = await readBodyBuffer(req);
  if (!buf.length) return {};
  return JSON.parse(buf.toString("utf8"));
}

const server = http.createServer(async (req, res) => {
  const urlObj = new URL(req.url || "/", "http://127.0.0.1");
  const pathname = urlObj.pathname;

  if (req.method === "GET" && pathname === "/health") {
    return sendJson(res, 200, { ok: true, pid: process.pid, providers: providers.size });
  }
  if (!checkAuthToken(req)) {
    return sendJson(res, 401, { error: "unauthorized" });
  }

  try {
    if (pathname.startsWith("/proxy/")) {
      const after = pathname.slice("/proxy/".length);
      const slash = after.indexOf("/");
      const pid = decodeURIComponent(slash >= 0 ? after.slice(0, slash) : after);
      const rest = (slash >= 0 ? after.slice(slash + 1) : "") + (urlObj.search || "");
      return await handleProxy(req, res, pid, rest);
    }

    if (req.method === "GET" && pathname === "/plugins") {
      const list = await Promise.all(Array.from(providers.values()).map((lp) => serializeProvider(lp)));
      return sendJson(res, 200, {
        ok: true,
        plugin_dir: PLUGIN_DIR,
        plugins: pluginStatuses,
        providers: list,
        local_magpie: inspectLocalMagpiePlugins(),
      });
    }

    if (req.method === "POST" && pathname === "/plugins/reload") {
      const body = await readJsonBody(req);
      const data = await loadAllPlugins({ refreshModels: Boolean(body.refresh_models) });
      return sendJson(res, 200, { ok: true, ...data, local_magpie: inspectLocalMagpiePlugins() });
    }

    if (req.method === "POST" && pathname === "/plugins/install") {
      const body = await readJsonBody(req);
      const data = await installPlugin(body.spec);
      return sendJson(res, 200, { ok: true, ...data, local_magpie: inspectLocalMagpiePlugins() });
    }

    if (req.method === "POST" && pathname === "/plugins/uninstall") {
      const body = await readJsonBody(req);
      const data = await uninstallPlugin(body.name || body.spec);
      return sendJson(res, 200, { ok: true, ...data, local_magpie: inspectLocalMagpiePlugins() });
    }

    if (req.method === "POST" && pathname === "/plugins/toggle") {
      const body = await readJsonBody(req);
      const data = await togglePlugin(body.name || body.spec, body.enabled);
      return sendJson(res, 200, { ok: true, ...data, local_magpie: inspectLocalMagpiePlugins() });
    }

    if (req.method === "POST" && pathname === "/plugins/sync-magpie") {
      const body = await readJsonBody(req);
      const data = await syncFromLocalMagpie({ copyAuth: body.copy_auth !== false });
      return sendJson(res, 200, { ok: true, ...data, local_magpie: inspectLocalMagpiePlugins() });
    }

    const pollMatch = /^\/plugins\/auth\/([^/]+)$/.exec(pathname);
    if (req.method === "GET" && pollMatch) {
      return sendJson(res, 200, await pollProviderAuth(decodeURIComponent(pollMatch[1])));
    }
    const submitMatch = /^\/plugins\/auth\/([^/]+)\/submit$/.exec(pathname);
    if (req.method === "POST" && submitMatch) {
      const body = await readJsonBody(req);
      return sendJson(res, 200, await submitProviderAuthCode(decodeURIComponent(submitMatch[1]), body.code));
    }

    const provMatch = /^\/plugins\/providers\/([^/]+)\/(.+)$/.exec(pathname);
    if (provMatch) {
      const pid = decodeURIComponent(provMatch[1]);
      const action = provMatch[2];
      if (req.method === "POST" && action === "models/refresh") {
        const lp = providers.get(pid);
        if (!lp) return sendJson(res, 404, { error: `未找到插件供应商：${pid}` });
        const provider = await serializeProvider(lp, { refreshModels: true });
        return sendJson(res, 200, { ok: true, provider });
      }
      if (req.method === "POST" && action === "auth/start") {
        const body = await readJsonBody(req);
        return sendJson(res, 200, await startProviderAuth(pid, Number(body.method_index || 0), body.inputs || {}));
      }
      if (req.method === "POST" && action === "auth/import") {
        const body = await readJsonBody(req);
        return sendJson(res, 200, { ok: true, ...(await importProviderAccount(pid, body.text)) });
      }
      if (req.method === "DELETE" && action === "auth") {
        saveAuthRecord(pid, null);
        const lp = providers.get(pid);
        return sendJson(res, 200, { ok: true, provider: lp ? await serializeProvider(lp) : null });
      }
      if (req.method === "POST" && action === "cli/install") {
        const lp = providers.get(pid);
        if (!lp?.hooks.auth?.cli?.install) return sendJson(res, 400, { error: "该插件不支持自动安装 CLI" });
        await lp.hooks.auth.cli.install({});
        return sendJson(res, 200, { ok: true, provider: await serializeProvider(lp) });
      }
      if (req.method === "PUT" && action === "options") {
        const body = await readJsonBody(req);
        await saveProviderOptions(pid, body.options || {});
        const lp = providers.get(pid);
        return sendJson(res, 200, { ok: true, provider: lp ? await serializeProvider(lp) : null });
      }
      if (req.method === "GET" && action === "usage") {
        const force = urlObj.searchParams.get("force") === "1";
        return sendJson(res, 200, await getProviderUsage(pid, force));
      }
    }

    return sendJson(res, 404, { error: `not found: ${req.method} ${pathname}` });
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    return sendJson(res, 400, { error: msg });
  }
});

// ---------- 启动与优雅退出 ----------

let shuttingDown = false;
function shutdown() {
  if (shuttingDown) return;
  shuttingDown = true;
  server.close(() => process.exit(0));
  setTimeout(() => process.exit(0), 1500).unref();
}

process.on("SIGTERM", shutdown);
process.on("SIGINT", shutdown);
process.stdin.resume();
process.stdin.on("end", shutdown);
process.stdin.on("close", shutdown);

(async () => {
  await loadAllPlugins({ refreshModels: false });
  server.listen(LISTEN_PORT, "127.0.0.1", () => {
    const addr = server.address();
    const port = typeof addr === "object" && addr ? addr.port : LISTEN_PORT;
    process.stdout.write(`READY ${JSON.stringify({ port, pid: process.pid, providers: providers.size })}\n`);
  });
})();
