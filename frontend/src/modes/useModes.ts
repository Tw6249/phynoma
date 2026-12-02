import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../lib/api";
import { storageGet, storageSet } from "../lib/config";
import type { ModeOptionSpec, ModeSpec, RunConfig } from "../lib/types";

const PINNED_KEY = "studio.modes.pinned.v1";

/** 首屏兜底目录（与后端默认注册表保持一致，接口返回后自动替换为最新列表）。 */
export const FALLBACK_MODES: ModeSpec[] = [
  {
    id: "research",
    name: "科研探索",
    short_name: "科研探索",
    tagline: "假说 ⇄ 红队证伪 → 最小对照实验 → 代码审计实证裁决，沉淀跨轮次假设账本",
    category: "research",
    tier: "primary",
    order: 10,
    icon: "flask",
    accent_light: "13 148 136",
    accent_dark: "45 212 191",
    lineup_summary: "科研阵容：假说探索 ⇄ 红队证伪 → 实验设计 → 对照执行",
    roles: [
      { id: "explorer", label: "假说", lineup_key: "explorer", fallback_key: null, default: null, tool_access: "read_only", uses_engine: false, description: "" },
      { id: "critic", label: "证伪", lineup_key: "critic", fallback_key: null, default: null, tool_access: "read_only", uses_engine: false, description: "" },
      { id: "converger", label: "设计", lineup_key: "converger", fallback_key: "critic", default: null, tool_access: "none", uses_engine: false, description: "" },
      { id: "executor", label: "实验", lineup_key: "executor", fallback_key: null, default: null, tool_access: "workspace", uses_engine: true, description: "" },
    ],
    stages: [
      { role: "explorer", label: "假说探索" },
      { role: "critic", label: "红队证伪" },
      { role: "converger", label: "实验设计" },
      { role: "executor", label: "对照执行" },
      { role: "verifier", label: "实证裁决" },
    ],
    options: [
      { key: "max_rounds", label: "最多证伪轮次", kind: "int", default: 3, min: 1, max: 5, choices: [], help: "假说探索 ⇄ 红队证伪的轮次上限" },
      { key: "require_approval", label: "实验前确认", kind: "bool", default: true, min: null, max: null, choices: [], help: "实验方案收敛后先停下，支持修改、质疑或仅存入账本" },
    ],
    capabilities: {
      requires_workspace: "optional", forced_permission: null, tracks_file_changes: true,
      supports_approval: true, supports_steering: true, supports_codex_engine: true,
      supports_worktree_isolation: false, allow_delegate: true, allow_ask_user: true, load_instructions: true, long_running: false,
    },
    artifact_kinds: ["experiment_plan"],
    panels: [{ id: "hypotheses", label: "假设账本", record_namespace: null }],
    final_step_roles: [],
    default_overrides: { max_rounds: 3, require_approval: true },
    examples: [],
    source: "builtin",
  },
  {
    id: "discuss",
    name: "多轮讨论",
    short_name: "多轮讨论",
    tagline: "发散 ⇄ 评议多轮充分探讨 → 汇总共识，不执行写操作且精简执行提示词",
    category: "deliberation",
    tier: "primary",
    order: 20,
    icon: "message",
    accent_light: "14 165 233",
    accent_dark: "56 189 248",
    lineup_summary: "讨论阵容：发散 ⇄ 评议 → 总结（不执行）",
    roles: [
      { id: "explorer", label: "发散", lineup_key: "explorer", fallback_key: null, default: null, tool_access: "read_only", uses_engine: false, description: "" },
      { id: "critic", label: "评议", lineup_key: "critic", fallback_key: null, default: null, tool_access: "read_only", uses_engine: false, description: "" },
      { id: "converger", label: "总结", lineup_key: "converger", fallback_key: "critic", default: null, tool_access: "none", uses_engine: false, description: "" },
    ],
    stages: [
      { role: "explorer", label: "发散提案" },
      { role: "critic", label: "评议质询" },
      { role: "converger", label: "汇总共识" },
    ],
    options: [
      { key: "max_rounds", label: "最多讨论轮次", kind: "int", default: 3, min: 1, max: 5, choices: [], help: "发散 ⇄ 评议的轮次上限" },
    ],
    capabilities: {
      requires_workspace: "optional", forced_permission: "read_only", tracks_file_changes: false,
      supports_approval: false, supports_steering: true, supports_codex_engine: false,
      supports_worktree_isolation: false, allow_delegate: false, allow_ask_user: false, load_instructions: false, long_running: false,
    },
    artifact_kinds: [],
    panels: [],
    final_step_roles: ["converger"],
    default_overrides: { max_rounds: 3 },
    examples: [],
    source: "builtin",
  },
  {
    id: "collab",
    name: "协作执行",
    short_name: "协作执行",
    tagline: "发散 → 评审 → 收敛 → 执行，适合需要直接产出交付物或落地的任务",
    category: "coding",
    tier: "primary",
    order: 30,
    icon: "users",
    accent_light: "139 92 246",
    accent_dark: "167 139 250",
    lineup_summary: "协作阵容：发散 → 评审 → 收敛 → 执行",
    roles: [
      { id: "explorer", label: "发散", lineup_key: "explorer", fallback_key: null, default: null, tool_access: "read_only", uses_engine: false, description: "" },
      { id: "critic", label: "评审", lineup_key: "critic", fallback_key: null, default: null, tool_access: "read_only", uses_engine: false, description: "" },
      { id: "converger", label: "收敛", lineup_key: "converger", fallback_key: "critic", default: null, tool_access: "none", uses_engine: false, description: "" },
      { id: "executor", label: "执行", lineup_key: "executor", fallback_key: null, default: null, tool_access: "workspace", uses_engine: true, description: "" },
    ],
    stages: [
      { role: "explorer", label: "发散" },
      { role: "critic", label: "评审" },
      { role: "converger", label: "收敛" },
      { role: "executor", label: "执行" },
      { role: "verifier", label: "验收" },
    ],
    options: [
      { key: "max_rounds", label: "最多辩论轮次", kind: "int", default: 2, min: 1, max: 5, choices: [], help: "发散 ⇄ 评议的轮次上限" },
      { key: "require_approval", label: "执行前审批", kind: "bool", default: false, min: null, max: null, choices: [], help: "规格书收敛后先停下，等你确认或修改" },
      { key: "verify", label: "执行后验收", kind: "bool", default: false, min: null, max: null, choices: [], help: "逐条核对验收标准，不过关返工一次" },
    ],
    capabilities: {
      requires_workspace: "optional", forced_permission: null, tracks_file_changes: true,
      supports_approval: true, supports_steering: true, supports_codex_engine: true,
      supports_worktree_isolation: false, allow_delegate: true, allow_ask_user: true, load_instructions: true, long_running: false,
    },
    artifact_kinds: ["execution_spec"],
    panels: [],
    final_step_roles: ["executor", "direct"],
    default_overrides: {},
    examples: [],
    source: "builtin",
  },
  {
    id: "plan",
    name: "规划执行",
    short_name: "规划执行",
    tagline: "单智能体只读调研产出计划，等你批准后再动手修改代码",
    category: "coding",
    tier: "primary",
    order: 40,
    icon: "compass",
    accent_light: "99 102 241",
    accent_dark: "129 140 248",
    lineup_summary: "单模型规划 → 审批 → 执行",
    roles: [
      { id: "direct", label: "规划 / 执行", lineup_key: "direct", fallback_key: "critic", default: null, tool_access: "workspace", uses_engine: true, description: "" },
    ],
    stages: [
      { role: "planner", label: "只读规划" },
      { role: "executor", label: "执行落地" },
      { role: "verifier", label: "验收" },
    ],
    options: [],
    capabilities: {
      requires_workspace: "optional", forced_permission: null, tracks_file_changes: true,
      supports_approval: true, supports_steering: true, supports_codex_engine: true,
      supports_worktree_isolation: false, allow_delegate: true, allow_ask_user: true, load_instructions: true, long_running: false,
    },
    artifact_kinds: ["execution_spec"],
    panels: [],
    final_step_roles: ["executor", "direct"],
    default_overrides: {},
    examples: [],
    source: "builtin",
  },
  {
    id: "direct",
    name: "智能体",
    short_name: "智能体",
    tagline: "单个模型直接动手：读代码、改文件、跑命令，适合明确的编码任务",
    category: "coding",
    tier: "primary",
    order: 50,
    icon: "bot",
    accent_light: null,
    accent_dark: null,
    lineup_summary: "单模型直达（默认同评审）",
    roles: [
      { id: "direct", label: "智能体", lineup_key: "direct", fallback_key: "critic", default: null, tool_access: "workspace", uses_engine: true, description: "" },
    ],
    stages: [],
    options: [],
    capabilities: {
      requires_workspace: "optional", forced_permission: null, tracks_file_changes: true,
      supports_approval: false, supports_steering: true, supports_codex_engine: true,
      supports_worktree_isolation: false, allow_delegate: true, allow_ask_user: true, load_instructions: true, long_running: false,
    },
    artifact_kinds: [],
    panels: [],
    final_step_roles: ["direct", "executor"],
    default_overrides: {},
    examples: [],
    source: "builtin",
  },
  {
    id: "council",
    name: "多模型众议",
    short_name: "众议",
    tagline: "多位模型彼此隔离并行独立作答（防锚定从众），再由主审交叉比对与综合裁决",
    category: "deliberation",
    tier: "library",
    order: 60,
    icon: "scale",
    accent_light: "217 119 6",
    accent_dark: "251 191 36",
    lineup_summary: "众议阵容：成员 A ∥ 成员 B（∥ 成员 C）→ 主审综合（只读）",
    roles: [
      { id: "explorer", label: "成员 A", lineup_key: "explorer", fallback_key: null, default: null, tool_access: "read_only", uses_engine: false, description: "" },
      { id: "critic", label: "成员 B", lineup_key: "critic", fallback_key: null, default: null, tool_access: "read_only", uses_engine: false, description: "" },
      { id: "executor", label: "成员 C", lineup_key: "executor", fallback_key: null, default: null, tool_access: "read_only", uses_engine: false, optional: true, description: "开启「加入第 3 位成员」时生效" },
      { id: "converger", label: "主审综合", lineup_key: "converger", fallback_key: "critic", default: null, tool_access: "none", uses_engine: false, description: "" },
    ],
    stages: [
      { role: "explorer", label: "成员 A" },
      { role: "critic", label: "成员 B" },
      { role: "converger", label: "主审综合" },
    ],
    options: [
      { key: "mode_params.include_third", label: "加入第 3 位成员", kind: "bool", default: false, min: null, max: null, choices: [], help: "额外让成员 C 独立作答，形成三方并行视角" },
      { key: "mode_params.blind_synthesis", label: "匿名综合裁决", kind: "bool", default: true, min: null, max: null, choices: [], help: "向主审隐藏成员模型名，仅标为观点 A/B/C，减少偏见" },
    ],
    capabilities: {
      requires_workspace: "optional", forced_permission: "read_only", tracks_file_changes: false,
      supports_approval: false, supports_steering: true, supports_codex_engine: false,
      supports_worktree_isolation: false, allow_delegate: false, allow_ask_user: false, load_instructions: true, long_running: false,
    },
    artifact_kinds: [],
    panels: [],
    final_step_roles: ["converger"],
    default_overrides: {},
    examples: [],
    source: "builtin",
  },
];

function loadPinned(): string[] {
  try {
    const raw = storageGet(PINNED_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.filter((x): x is string => typeof x === "string") : [];
  } catch {
    return [];
  }
}

export function getOptionValue(config: RunConfig, opt: ModeOptionSpec): unknown {
  if (opt.key.startsWith("mode_params.")) {
    const sub = opt.key.slice("mode_params.".length);
    const val = config.mode_params?.[sub];
    return val !== undefined ? val : opt.default;
  }
  const val = (config as unknown as Record<string, unknown>)[opt.key];
  return val !== undefined ? val : opt.default;
}

export function optionPatch(config: RunConfig, opt: ModeOptionSpec, value: unknown): Partial<RunConfig> {
  if (opt.key.startsWith("mode_params.")) {
    const sub = opt.key.slice("mode_params.".length);
    return { mode_params: { ...(config.mode_params ?? {}), [sub]: value } };
  }
  return { [opt.key]: value } as Partial<RunConfig>;
}

export function switchModePatch(config: RunConfig, spec: ModeSpec): Partial<RunConfig> {
  const patch: Partial<RunConfig> = { mode: spec.id };
  const ov = spec.default_overrides ?? {};
  if (typeof ov.max_rounds === "number") {
    patch.max_rounds = Math.max(config.max_rounds, ov.max_rounds);
  }
  if (typeof ov.require_approval === "boolean") {
    patch.require_approval = ov.require_approval;
  }
  if (typeof ov.verify === "boolean") {
    patch.verify = ov.verify;
  }
  const nextParams = { ...(config.mode_params ?? {}) };
  for (const opt of spec.options) {
    if (opt.key.startsWith("mode_params.")) {
      const sub = opt.key.slice("mode_params.".length);
      if (nextParams[sub] === undefined) nextParams[sub] = opt.default;
    }
  }
  patch.mode_params = nextParams;
  return patch;
}

export function useModes() {
  const [allModes, setAllModes] = useState<ModeSpec[]>(FALLBACK_MODES);
  const [pinnedIds, setPinnedIds] = useState<string[]>(loadPinned);

  const reload = useCallback(async () => {
    try {
      const res = await api.modes();
      if (Array.isArray(res.modes) && res.modes.length > 0) {
        setAllModes(res.modes);
      }
    } catch {
      /* 后端未就绪时保持本地兜底目录 */
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  // 仅向选择器暴露“核心模式（direct/plan）+ 已启用扩展贡献的模式”，并把 direct / plan 排在最前
  const modes = useMemo(() => {
    const enabled = allModes.filter((m) => m.enabled !== false);
    const rank = (id: string) => (id === "direct" ? 0 : id === "plan" ? 1 : 2);
    return [...enabled].sort((a, b) => rank(a.id) - rank(b.id) || a.order - b.order);
  }, [allModes]);

  // byId 保留全部已注册模式，便于历史对话即便关闭了扩展也能正确显示当年的模式名与图标
  const byId = useMemo(() => new Map(allModes.map((m) => [m.id, m])), [allModes]);

  const togglePin = useCallback((id: string) => {
    setPinnedIds((prev) => {
      const next = prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id];
      storageSet(PINNED_KEY, JSON.stringify(next));
      return next;
    });
  }, []);

  return { modes, allModes, byId, pinnedIds, togglePin, reload };
}
