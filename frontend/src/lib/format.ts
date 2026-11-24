import type { ModelInfo } from "./types";

export function fmtCost(v: number | null | undefined): string {
  if (v == null) return "—";
  if (v === 0) return "$0";
  if (v < 0.01) return `$${v.toFixed(4)}`;
  if (v < 1) return `$${v.toFixed(3)}`;
  return `$${v.toFixed(2)}`;
}

export function fmtTokens(n: number | null | undefined): string {
  if (n == null) return "—";
  if (n < 1000) return `${n}`;
  if (n < 1_000_000) return `${(n / 1000).toFixed(n < 10_000 ? 1 : 0)}k`;
  return `${(n / 1_000_000).toFixed(1)}M`;
}

export function fmtMs(ms: number | null | undefined): string {
  if (ms == null) return "—";
  const s = ms / 1000;
  if (s < 60) return `${s.toFixed(s < 10 ? 1 : 0)}s`;
  const m = Math.floor(s / 60);
  return `${m}m${Math.round(s % 60)}s`;
}

/** 中文时长：8 秒 / 3 分 44 秒 / 1 小时 2 分 */
export function fmtDuration(ms: number | null | undefined): string {
  if (ms == null || !Number.isFinite(ms)) return "";
  const s = Math.max(0, Math.round(ms / 1000));
  if (s < 60) return `${s} 秒`;
  const m = Math.floor(s / 60);
  if (m < 60) return s % 60 ? `${m} 分 ${s % 60} 秒` : `${m} 分钟`;
  const h = Math.floor(m / 60);
  return m % 60 ? `${h} 小时 ${m % 60} 分` : `${h} 小时`;
}

/** 对话里的时间分隔：今天 14:05 / 昨天 2:24 / 11月20日 14:05 */
export function fmtStamp(tsSec: number): string {
  const d = new Date(tsSec * 1000);
  const now = new Date();
  const hm = `${d.getHours()}:${String(d.getMinutes()).padStart(2, "0")}`;
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  if (d.getTime() >= start) return `今天 ${hm}`;
  if (d.getTime() >= start - 86_400_000) return `昨天 ${hm}`;
  const md = `${d.getMonth() + 1}月${d.getDate()}日`;
  return d.getFullYear() === now.getFullYear() ? `${md} ${hm}` : `${d.getFullYear()}年${md} ${hm}`;
}

export function fmtCtx(n: number | null | undefined): string | null {
  if (!n) return null;
  if (n >= 1_000_000) return `${Math.round(n / 1_048_576) || 1}M`;
  if (n >= 1000) return `${Math.round(n / 1000)}K`;
  return `${n}`;
}

/** 每百万 token 的美元价格 */
export function fmtPrice(m: ModelInfo): string | null {
  const p = m.pricing;
  if (!p || (!p.prompt && !p.completion)) return null;
  const per = (x?: string) => {
    const v = parseFloat(x ?? "0") * 1e6;
    return v >= 10 ? v.toFixed(0) : v >= 1 ? v.toFixed(1) : v.toFixed(2);
  };
  return `$${per(p.prompt)} / $${per(p.completion)}`;
}

export function shortModel(id: string | null | undefined): string {
  if (!id) return "";
  return id;
}

/** 相对时间：刚刚 / 5 分钟 / 3 小时 / 2 天 / 11-03 */
export function relTime(tsSec: number): string {
  const diff = Date.now() / 1000 - tsSec;
  if (diff < 60) return "刚刚";
  if (diff < 3600) return `${Math.floor(diff / 60)} 分钟`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} 小时`;
  if (diff < 86400 * 7) return `${Math.floor(diff / 86400)} 天`;
  const d = new Date(tsSec * 1000);
  return `${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export function dayBucket(tsSec: number): "今天" | "昨天" | "最近 7 天" | "更早" {
  const d = new Date(tsSec * 1000);
  const now = new Date();
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const t = d.getTime();
  if (t >= start) return "今天";
  if (t >= start - 86_400_000) return "昨天";
  if (t >= start - 6 * 86_400_000) return "最近 7 天";
  return "更早";
}
