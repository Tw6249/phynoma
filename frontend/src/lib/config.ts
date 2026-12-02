import type { RunConfig } from "./types";
import { getHost } from "./desktop";

const KEY = "studio.config.v1";

export const FALLBACK_CONFIG: RunConfig = {
  mode: "direct",
  lineup: {
    explorer: { model: "group/explorer", effort: "medium", temperature: 0.9 },
    critic: { model: "group/critic", effort: "medium", temperature: null },
    converger: { model: "group/critic", effort: "low", temperature: null },
    executor: { model: "group/executor", effort: "low", temperature: 0.2 },
    direct: null,
  },
  max_rounds: 2,
  pass_score: 7,
  require_approval: false,
  verify: false,
  tools: [],
  budget_usd: 1,
  history_turns: 3,
  permission: "workspace",
  max_tool_rounds: 50,
  engine: "builtin",
  mode_params: {},
};

/** 补齐新字段、去掉已废弃的值（旧版本存下的配置也能用） */
export function normalizeConfig(c: Partial<RunConfig> | null | undefined, validModes?: string[]): RunConfig {
  const merged: RunConfig = {
    ...FALLBACK_CONFIG,
    ...(c ?? {}),
    lineup: {
      ...FALLBACK_CONFIG.lineup,
      ...(c?.lineup ?? {}),
      extra: { ...(c?.lineup?.extra ?? {}) },
    },
    mode_params: { ...(c?.mode_params ?? {}) },
  };
  merged.tools = (merged.tools ?? []).filter((t) => t === "web_search");
  if (!["read_only", "workspace", "full"].includes(merged.permission)) merged.permission = "workspace";
  if (!merged.mode || typeof merged.mode !== "string") merged.mode = "direct";
  else if (validModes && validModes.length > 0 && !validModes.includes(merged.mode)) merged.mode = "direct";
  if (!merged.max_tool_rounds) merged.max_tool_rounds = FALLBACK_CONFIG.max_tool_rounds;
  if (!["builtin", "codex", "claude", "acp"].includes(merged.engine)) merged.engine = "builtin";
  if (merged.engine !== "acp") merged.engine_id = null;
  return merged;
}

export function loadConfig(): RunConfig | null {
  try {
    const raw = storageGet(KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as RunConfig;
    if (!parsed?.lineup?.explorer?.model) return null;
    return normalizeConfig(parsed);
  } catch {
    return null;
  }
}

export function saveConfig(cfg: RunConfig): void {
  try {
    storageSet(KEY, JSON.stringify(cfg));
  } catch {
    /* 隐私模式等情况下忽略 */
  }
}

export function storageGet(key: string): string | null {
  const host = getHost();
  if (host?.storageGet) {
    try {
      return host.storageGet(key);
    } catch {
      return null;
    }
  }
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function storageSet(key: string, value: string | null): void {
  const host = getHost();
  if (host?.storageSet) {
    try {
      host.storageSet(key, value);
    } catch {
      /* ignore */
    }
    return;
  }
  try {
    if (value == null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch {
    /* ignore */
  }
}
