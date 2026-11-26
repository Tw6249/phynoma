import { Bot, CheckCheck, Combine, Compass, Cpu, Scale, Sparkles, Zap, type LucideIcon } from "lucide-react";
import type { Role } from "./types";

export interface RoleMeta {
  name: string;
  icon: LucideIcon;
  /** 文字色 */
  text: string;
  /** 浅底色 */
  soft: string;
  /** 圆点 / 边框色 */
  dot: string;
  ring: string;
}

export const ROLE_META: Record<Role, RoleMeta> = {
  explorer: {
    name: "发散", icon: Sparkles, text: "text-violet-600 dark:text-violet-300",
    soft: "bg-violet-500/10", dot: "bg-violet-500", ring: "border-violet-500/40",
  },
  planner: {
    name: "规划", icon: Compass, text: "text-violet-600 dark:text-violet-300",
    soft: "bg-violet-500/10", dot: "bg-violet-500", ring: "border-violet-500/40",
  },
  critic: {
    name: "评审", icon: Scale, text: "text-sky-600 dark:text-sky-300",
    soft: "bg-sky-500/10", dot: "bg-sky-500", ring: "border-sky-500/40",
  },
  converger: {
    name: "收敛", icon: Combine, text: "text-indigo-600 dark:text-indigo-300",
    soft: "bg-indigo-500/10", dot: "bg-indigo-500", ring: "border-indigo-500/40",
  },
  executor: {
    name: "执行", icon: Zap, text: "text-emerald-600 dark:text-emerald-300",
    soft: "bg-emerald-500/10", dot: "bg-emerald-500", ring: "border-emerald-500/40",
  },
  verifier: {
    name: "验收", icon: CheckCheck, text: "text-amber-600 dark:text-amber-300",
    soft: "bg-amber-500/10", dot: "bg-amber-500", ring: "border-amber-500/40",
  },
  direct: {
    name: "智能体", icon: Bot, text: "text-emerald-600 dark:text-emerald-300",
    soft: "bg-emerald-500/10", dot: "bg-emerald-500", ring: "border-emerald-500/40",
  },
  subagent: {
    name: "子智能体", icon: Cpu, text: "text-cyan-600 dark:text-cyan-300",
    soft: "bg-cyan-500/10", dot: "bg-cyan-500", ring: "border-cyan-500/40",
  },
};

export function roleMeta(role: string): RoleMeta {
  const hit = (ROLE_META as Record<string, RoleMeta | undefined>)[role];
  if (hit) return hit;
  return {
    name: role,
    icon: Sparkles,
    text: "text-muted",
    soft: "bg-soft",
    dot: "bg-mode",
    ring: "border-mode/40",
  };
}
