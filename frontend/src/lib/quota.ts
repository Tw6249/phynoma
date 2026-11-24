import type { PluginUsageWindow, Quota } from "./types";

function clampPct(val: number): number {
  return Math.max(0, Math.min(100, val));
}

/** 统一解析插件/网关额度窗口的已用百分比（恒定 0..100，不做 <=1 误缩放）。 */
export function parseWindowPercent(win: PluginUsageWindow | null | undefined): number | null {
  if (!win) return null;
  if (typeof win.used_percent === "number" && Number.isFinite(win.used_percent)) {
    return clampPct(win.used_percent);
  }
  if (typeof win.used === "number" && Number.isFinite(win.used)) {
    return clampPct(win.used);
  }
  if (typeof win.percent === "number" && Number.isFinite(win.percent)) {
    return clampPct(win.percent);
  }
  if (typeof win.remaining === "number" && Number.isFinite(win.remaining)) {
    const rem = win.remaining >= 0 && win.remaining <= 1 ? win.remaining * 100 : win.remaining;
    return clampPct(100 - rem);
  }
  if (
    typeof win.amount === "number" &&
    Number.isFinite(win.amount) &&
    typeof win.limit === "number" &&
    Number.isFinite(win.limit) &&
    win.limit > 0
  ) {
    return clampPct((win.amount / win.limit) * 100);
  }
  return null;
}

/** 格式化 0..100 百分比：0 显示 0%，子 0.1% 显示 <0.1%，其余最多 1 位小数。 */
export function formatPct(pct: number): string {
  const safe = clampPct(pct);
  if (safe === 0) return "0%";
  if (safe < 0.05) return "<0.1%";
  if (safe >= 99.95) return "100%";
  return `${Number(safe.toFixed(1))}%`;
}

export function pctBarClass(pct: number): string {
  if (pct >= 90) return "bg-red-500";
  if (pct >= 70) return "bg-amber-500";
  return "bg-emerald-500";
}

export function pctTextClass(pct: number): string {
  if (pct >= 90) return "text-red-500";
  if (pct >= 70) return "text-amber-600 dark:text-amber-400";
  return "text-fg";
}

export function parseResetDate(raw?: string | number | null): Date | null {
  if (typeof raw === "number" && Number.isFinite(raw) && raw > 0) {
    const ms = raw > 1e12 ? raw : raw * 1000;
    const date = new Date(ms);
    return Number.isNaN(date.getTime()) ? null : date;
  }
  if (typeof raw === "string" && raw.trim()) {
    const trimmed = raw.trim();
    const num = Number(trimmed);
    if (Number.isFinite(num) && /^\d+(\.\d+)?$/.test(trimmed) && num > 1e8) {
      const ms = num > 1e12 ? num : num * 1000;
      const date = new Date(ms);
      return Number.isNaN(date.getTime()) ? null : date;
    }
    const date = new Date(trimmed);
    return Number.isNaN(date.getTime()) ? null : date;
  }
  return null;
}

export function extractWindowReset(win: PluginUsageWindow): {
  raw: string | number | null;
  isExpiry: boolean;
} {
  const reset = win.resetsAt ?? win.resets_at ?? win.resets ?? null;
  if (reset !== null && reset !== undefined && String(reset).trim() !== "") {
    return { raw: reset, isExpiry: false };
  }
  const expiry = win.runsOutAt ?? win.runs_out_at ?? null;
  if (expiry !== null && expiry !== undefined && String(expiry).trim() !== "") {
    return { raw: expiry, isExpiry: true };
  }
  return { raw: null, isExpiry: false };
}

export function formatResetInfo(
  raw?: string | number | null,
  isExpiry = false,
): { short: string; full: string } | null {
  if (raw === null || raw === undefined || String(raw).trim() === "") return null;
  const suffix = isExpiry ? "到期" : "重置";
  const date = parseResetDate(raw);
  if (!date) {
    const text = String(raw).trim();
    return { short: `${text}后${suffix}`, full: `${suffix}：${text}` };
  }
  const full = `${suffix}于 ${date.toLocaleString("zh-CN", { hour12: false })}`;
  const diffMs = date.getTime() - Date.now();
  if (diffMs <= 0) {
    return { short: isExpiry ? "已到期" : "即将重置", full };
  }
  const totalMins = Math.ceil(diffMs / 60_000);
  if (totalMins < 60) {
    return { short: `${totalMins} 分钟后${suffix}`, full };
  }
  const hours = Math.floor(diffMs / 3_600_000);
  const mins = Math.floor((diffMs % 3_600_000) / 60_000);
  if (hours < 24) {
    const timeStr = mins > 0 ? `${hours} 小时 ${mins} 分` : `${hours} 小时`;
    return { short: `${timeStr}后${suffix}`, full };
  }
  const month = date.getMonth() + 1;
  const day = date.getDate();
  const hh = String(date.getHours()).padStart(2, "0");
  const mm = String(date.getMinutes()).padStart(2, "0");
  return { short: `${month}/${day} ${hh}:${mm} ${suffix}`, full };
}

export function localizeWindowName(name?: string, span?: number): string {
  const raw = (name || "").trim();
  const low = raw.toLowerCase();
  if (span === 18000 || low === "5 hours" || low === "5h") return "5 小时";
  if (span === 86400 || low === "1 day" || low === "24 hours" || low === "24h" || low === "1d") return "24 小时";
  if (span === 604800 || low === "7 days" || low === "7d" || low === "1 week") return "7 天";
  if (span === 2592000 || low === "30 days" || low === "30d" || low === "1 month") return "30 天";
  if (low === "free trial") return "免费试用";
  if (low === "bonus credits") return "赠送额度";
  if (low === "credits") return "月度额度";
  if (low === "overage") return "超额额度";
  return raw || "配额";
}

export interface UsagePoolGroup {
  pool: string;
  windows: PluginUsageWindow[];
  modelCount: number;
}

export interface GroupedUsageWindows {
  pools: UsagePoolGroup[];
  standalone: PluginUsageWindow[];
  models: PluginUsageWindow[];
}

export function groupUsageWindows(windows: PluginUsageWindow[] | undefined): GroupedUsageWindows {
  const list = Array.isArray(windows) ? windows : [];
  const poolMap = new Map<string, { windows: PluginUsageWindow[]; modelIds: Set<string> }>();
  const standalone: PluginUsageWindow[] = [];
  const models: PluginUsageWindow[] = [];

  for (const win of list) {
    if (win.model) {
      models.push(win);
      if (win.pool) {
        const bucket = poolMap.get(win.pool) ?? { windows: [], modelIds: new Set<string>() };
        bucket.modelIds.add(win.model);
        poolMap.set(win.pool, bucket);
      }
      continue;
    }
    if (win.pool) {
      const bucket = poolMap.get(win.pool) ?? { windows: [], modelIds: new Set<string>() };
      bucket.windows.push(win);
      for (const mid of win.models ?? []) bucket.modelIds.add(mid);
      poolMap.set(win.pool, bucket);
    } else {
      standalone.push(win);
    }
  }

  const pools: UsagePoolGroup[] = [];
  for (const [pool, bucket] of poolMap.entries()) {
    if (bucket.windows.length === 0) continue;
    bucket.windows.sort((left, right) => {
      const spanLeft = typeof left.span === "number" ? left.span : Number.MAX_SAFE_INTEGER;
      const spanRight = typeof right.span === "number" ? right.span : Number.MAX_SAFE_INTEGER;
      if (spanLeft !== spanRight) return spanLeft - spanRight;
      return String(left.name || "").localeCompare(String(right.name || ""));
    });
    pools.push({
      pool,
      windows: bucket.windows,
      modelCount: bucket.modelIds.size,
    });
  }
  pools.sort((left, right) => left.pool.localeCompare(right.pool));

  models.sort((left, right) => {
    const poolLeft = left.pool || left.family || "";
    const poolRight = right.pool || right.family || "";
    if (poolLeft !== poolRight) return poolLeft.localeCompare(poolRight);
    return String(left.name || left.model || "").localeCompare(String(right.name || right.model || ""));
  });

  if (pools.length === 0 && standalone.length === 0 && models.length > 0) {
    return { pools: [], standalone: models, models: [] };
  }

  return { pools, standalone, models };
}

/** 侧栏摘要单行文案：优先展示最高已用比例窗口，同时压缩大额余额显示。 */
export function formatQuotaBrief(quota: Quota): { text: string; tooltip?: string } {
  const wins = quota.windows ?? [];
  const parsed = wins
    .map((win) => ({
      win,
      pct: parseWindowPercent(win),
      label: win.label || win.name || "配额",
    }))
    .filter((item) => item.pct !== null || Boolean(item.win.display));

  if (parsed.length > 0) {
    const numeric = parsed.filter((item) => item.pct !== null) as {
      win: PluginUsageWindow;
      pct: number;
      label: string;
    }[];
    const tooltip = parsed
      .map((item) => {
        const val = item.pct !== null ? `已用 ${formatPct(item.pct)}` : item.win.display || "";
        return `${item.label}：${val}`;
      })
      .join("\n");
    if (numeric.length > 0) {
      const tightest = numeric.reduce((best, cur) => (cur.pct > best.pct ? cur : best), numeric[0]);
      return { text: `已用 ${formatPct(tightest.pct)}`, tooltip };
    }
    return { text: parsed[0].win.display || quota.kind, tooltip };
  }

  if (quota.balance) {
    const match = /^([^\d-]*)([\d.,-]+)$/.exec(quota.balance);
    if (match) {
      const num = parseFloat(match[2].replace(/,/g, ""));
      if (num >= 1e6) return { text: `${match[1]}${(num / 1e6).toFixed(1)}M` };
      if (num >= 1e4) return { text: `${match[1]}${(num / 1e3).toFixed(1)}K` };
    }
    return { text: quota.balance };
  }

  return { text: quota.kind };
}
