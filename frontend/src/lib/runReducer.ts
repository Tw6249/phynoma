/**
 * 把后端事件流（实时 SSE 或历史回放）折叠成一个运行的界面状态。
 * 实时与回放共用同一个 reducer，所以历史会话看到的和当时看到的一样。
 */
import type {
  ArtifactEnvelope,
  CriterionCheck,
  ExecutionSpec,
  ExperimentPlan,
  HypothesisItem,
  Issue,
  ModeSpec,
  ResearchVerdict,
  Role,
  RunEvent,
  RunStatus,
} from "./types";

export type ToolStatus = "running" | "awaiting_approval" | "done" | "denied" | "error";

export interface ToolApproval {
  id: string;
  command: string;
  cwd: string;
  prefix?: string;
  dangerous?: boolean;
  decision: "approve" | "deny" | "always" | "allow_prefix" | null;
}

export interface QuestionPrompt {
  id: string;
  stepId: string;
  toolCallId: string;
  question: string;
  options: string[];
  answer: string | null;
}

export interface CompactionInfo {
  kind: string;
  beforeTokens: number;
  afterTokens: number;
  collapsedMessages: number;
  ts: number;
}

export interface SteeringNote {
  message: string;
  ts: number;
  stepId?: string;
  kind?: string;
}

export interface ToolCall {
  id: string;
  tool: string;
  args: Record<string, unknown>;
  status: ToolStatus;
  preview?: string;
  path?: string;
  exitCode?: number | null;
  output: string; // run_command 的流式输出
  textOffset: number; // 出现时所在步骤正文的长度，用于把工具调用穿插进正文
  ts: number;
  approval?: ToolApproval;
}

export interface ChangeSummary {
  path: string;
  status: "added" | "modified" | "deleted";
  additions: number;
  deletions: number;
}

export interface VerdictInfo {
  round: number;
  score: number;
  passed: boolean;
  issues: Issue[];
  strengths: string[];
}

export interface VerificationInfo {
  attempt: number;
  passed: boolean;
  checks: CriterionCheck[];
}

export interface Step {
  id: string;
  role: Role;
  round: number | null;
  label: string;
  model: string; // 请求的模型（可能是路由组）
  effort: string | null;
  picked: string | null; // route_resolved 报告的实际命中模型
  tries: { model: string; status?: number; ms?: number }[];
  text: string;
  reasoning: string;
  status: "running" | "done";
  usage?: { prompt: number; completion: number; cached: number };
  cost?: number | null;
  ms?: number;
  fallbacks?: number;
  actualModel?: string;
  structured?: unknown;
  tools: ToolCall[];
  verdict?: VerdictInfo;
  verification?: VerificationInfo;
  researchVerdict?: ResearchVerdict;
  interrupted?: boolean;
  startedTs: number;
}

export interface RunTotals {
  cost_usd: number;
  tokens: number;
  active_ms: number;
  cost_unknown: boolean;
}

export interface EngineHandoffInfo {
  fromEngine: string;
  toEngine: string;
  turns: number;
  ts: number;
}

export interface GoalProgressInfo {
  iteration: number;
  maxIterations: number;
  goal: string;
  status: string;
  reason?: string;
  ts: number;
}

export interface RunState {
  lastSeq: number;
  firstTs: number | null;
  lastTs: number | null;
  steps: Step[];
  spec: ExecutionSpec | null;
  specForced: boolean;
  specEdited: boolean;
  experimentPlan: ExperimentPlan | null;
  experimentPlanForced: boolean;
  experimentPlanEdited: boolean;
  researchVerdict: { planTitle: string; verdict: ResearchVerdict } | null;
  savedHypothesis: HypothesisItem | null;
  rounds: number;
  awaiting: { spec?: ExecutionSpec; experimentPlan?: ExperimentPlan; artifact?: ArtifactEnvelope; forced: boolean } | null;
  status: RunStatus;
  finalOutput: string | null;
  error: string | null;
  budget: { spent: number; limit: number } | null;
  totals: RunTotals | null;
  files: string[];
  runCost: number; // 实时累计（来自 step_end.run_cost_usd）
  changes: ChangeSummary[] | null; // done.changes
  touched: string[]; // file_changed 涉及的文件（运行中实时累计）
  reverted: boolean; // 本次运行的改动已被撤销
  questions: QuestionPrompt[];
  compactions: CompactionInfo[];
  steerings: SteeringNote[];
  engineHandoff: EngineHandoffInfo | null;
  goalProgress: GoalProgressInfo[];
}

export function initialRunState(status: RunStatus = "running"): RunState {
  return {
    lastSeq: 0, firstTs: null, lastTs: null, steps: [], spec: null, specForced: false, specEdited: false, rounds: 0,
    experimentPlan: null, experimentPlanForced: false, experimentPlanEdited: false,
    researchVerdict: null, savedHypothesis: null,
    awaiting: null, status, finalOutput: null, error: null, budget: null, totals: null, files: [], runCost: 0,
    changes: null, touched: [], reverted: false, questions: [], compactions: [], steerings: [],
    engineHandoff: null, goalProgress: [],
  };
}

function patchTool(steps: Step[], stepId: string | undefined, toolId: string, fn: (t: ToolCall) => ToolCall): Step[] {
  const match = (st: Step) => st.tools.some((t) => t.id === toolId);
  const i = stepId ? steps.findIndex((s) => s.id === stepId && match(s)) : -1;
  const idx = i >= 0 ? i : steps.findIndex(match);
  if (idx < 0) return steps;
  const next = steps.slice();
  next[idx] = { ...steps[idx], tools: steps[idx].tools.map((t) => (t.id === toolId ? fn(t) : t)) };
  return next;
}

function newTool(d: Record<string, any>, offset: number, ts: number): ToolCall { // eslint-disable-line @typescript-eslint/no-explicit-any
  return {
    id: d.id ?? d.tool_call_id, tool: d.tool ?? "run_command", args: d.args ?? {}, status: d.status ?? "running",
    preview: d.preview, path: d.path, exitCode: d.exit_code, output: "", textOffset: offset, ts,
  };
}

function patchStep(steps: Step[], id: string, fn: (s: Step) => Step): Step[] {
  const i = steps.findIndex((s) => s.id === id);
  if (i < 0) return steps;
  const next = steps.slice();
  next[i] = fn(steps[i]);
  return next;
}

function lastIndexOf(steps: Step[], role: Role): number {
  for (let i = steps.length - 1; i >= 0; i--) if (steps[i].role === role) return i;
  return -1;
}

export type RunAction =
  | { kind: "event"; event: RunEvent }
  | { kind: "events"; events: RunEvent[] }
  | { kind: "reset"; status: RunStatus }
  | { kind: "status"; status: RunStatus };

export function runReducer(state: RunState, action: RunAction): RunState {
  switch (action.kind) {
    case "reset":
      return initialRunState(action.status);
    case "status":
      return { ...state, status: action.status };
    case "events":
      return action.events.reduce(applyEvent, state);
    case "event":
      return applyEvent(state, action.event);
  }
}

export function applyEvent(state: RunState, ev: RunEvent): RunState {
  if (ev.seq <= state.lastSeq) return state; // 按 seq 去重
  const d = ev.data ?? {};
  const s: RunState = {
    ...state,
    lastSeq: ev.seq,
    firstTs: state.firstTs ?? ev.ts,
    lastTs: ev.ts,
  };

  switch (ev.type) {
    case "step_start": {
      const step: Step = {
        id: d.step_id, role: d.role, round: d.round ?? null, label: d.label ?? "", model: d.model,
        effort: d.effort ?? null, picked: null, tries: [], text: "", reasoning: "", status: "running", tools: [], startedTs: ev.ts,
      };
      return {
        ...s, steps: [...s.steps, step], status: "running", awaiting: null, error: null,
        rounds: Math.max(s.rounds, d.round ?? 0),
      };
    }
    case "route_resolved":
      return {
        ...s,
        steps: patchStep(s.steps, d.step_id, (st) => ({ ...st, picked: d.picked, tries: d.tries ?? st.tries })),
      };
    case "token":
      return { ...s, steps: patchStep(s.steps, d.step_id, (st) => ({ ...st, text: st.text + (d.delta ?? "") })) };
    case "reasoning":
      return { ...s, steps: patchStep(s.steps, d.step_id, (st) => ({ ...st, reasoning: st.reasoning + (d.delta ?? "") })) };
    case "step_end":
      return {
        ...s,
        runCost: typeof d.run_cost_usd === "number" ? d.run_cost_usd : s.runCost,
        steps: patchStep(s.steps, d.step_id, (st) => ({
          ...st,
          status: "done",
          usage: d.usage,
          cost: d.cost_usd,
          ms: d.ms,
          fallbacks: d.fallbacks,
          actualModel: d.model,
          picked: st.picked ?? d.model,
          structured: d.structured,
          interrupted: !!d.interrupted,
          reasoning: typeof d.reasoning === "string" && d.reasoning.length > st.reasoning.length ? d.reasoning : st.reasoning,
          // 有工具调用时保留流式正文，保证工具块在正文中的插入位置不错位
          text:
            st.tools.length === 0 && typeof d.content === "string" && d.content.length >= st.text.trim().length
              ? d.content
              : st.text,
          tools: st.tools.map((t) => (t.status === "running" ? { ...t, status: "done" } : t)),
        })),
      };
    case "verdict":
      return {
        ...s,
        steps: patchStep(s.steps, d.step_id, (st) => ({
          ...st,
          verdict: { round: d.round, score: d.score, passed: d.passed, issues: d.issues ?? [], strengths: d.strengths ?? [] },
        })),
      };
    case "spec_ready":
      return { ...s, spec: d.spec, specForced: !!d.forced, specEdited: false, rounds: d.rounds ?? s.rounds };
    case "experiment_plan":
      return {
        ...s,
        experimentPlan: d.plan,
        experimentPlanForced: !!d.forced,
        experimentPlanEdited: false,
        rounds: d.rounds ?? s.rounds,
      };
    case "spec_approved":
      // 审批通过（可能带人工修改）；回放历史时也能看到执行者实际拿到的规格书
      return {
        ...s,
        status: "running",
        awaiting: null,
        spec: d.spec ?? s.spec,
        specEdited: d.spec ? !!d.edited : s.specEdited,
        experimentPlan: d.experiment_plan ?? s.experimentPlan,
        experimentPlanEdited: d.experiment_plan ? !!d.edited : s.experimentPlanEdited,
      };
    case "await_approval":
      return {
        ...s,
        status: "awaiting_approval",
        awaiting: { spec: d.spec, experimentPlan: d.experiment_plan, artifact: d.artifact, forced: !!d.forced },
        spec: s.spec ?? d.spec ?? null,
        experimentPlan: s.experimentPlan ?? d.experiment_plan ?? null,
        totals: { cost_usd: d.cost_usd ?? s.runCost, tokens: d.tokens ?? 0, active_ms: d.active_ms ?? 0, cost_unknown: !!d.cost_unknown },
      };
    case "research_verdict": {
      const rv = d.verdict as ResearchVerdict | undefined;
      if (!rv) return s;
      const sid = d.step_id as string | undefined;
      const idx = sid ? s.steps.findIndex((st) => st.id === sid) : lastIndexOf(s.steps, "verifier");
      const steps = idx >= 0
        ? s.steps.map((st, j) => (j === idx ? { ...st, researchVerdict: rv } : st))
        : s.steps;
      return {
        ...s,
        steps,
        researchVerdict: {
          planTitle: d.plan_title ?? s.experimentPlan?.title ?? "",
          verdict: rv,
        },
      };
    }
    case "hypothesis_saved":
      return { ...s, savedHypothesis: d.hypothesis ?? s.savedHypothesis };
    case "tool_call":
      return {
        ...s,
        steps: patchStep(s.steps, d.step_id, (st) => {
          const i = st.tools.findIndex((t) => t.id === d.id);
          if (i < 0) return { ...st, tools: [...st.tools, newTool(d, st.text.length, ev.ts)] };
          const tools = st.tools.map((t, j) =>
            j === i
              ? {
                  ...t,
                  tool: d.tool ?? t.tool,
                  args: d.args ?? t.args,
                  status: d.status ?? t.status,
                  preview: d.preview ?? t.preview,
                  path: d.path ?? t.path,
                  exitCode: d.exit_code ?? t.exitCode,
                }
              : t,
          );
          return { ...st, tools };
        }),
      };
    case "tool_output":
      return { ...s, steps: patchTool(s.steps, d.step_id, d.id, (t) => ({ ...t, output: t.output + (d.text ?? "") })) };
    case "approval_request": {
      const approval: ToolApproval = {
        id: d.approval_id, command: d.command ?? "", cwd: d.cwd ?? "",
        prefix: d.prefix || undefined, dangerous: !!d.dangerous, decision: null,
      };
      const exists = s.steps.some((st) => st.tools.some((t) => t.id === d.tool_call_id));
      if (exists) {
        return {
          ...s,
          steps: patchTool(s.steps, d.step_id, d.tool_call_id, (t) => ({ ...t, status: "awaiting_approval", approval })),
        };
      }
      // 没收到对应的 tool_call（不应发生）：补一个占位
      return {
        ...s,
        steps: patchStep(s.steps, d.step_id, (st) => ({
          ...st,
          tools: [
            ...st.tools,
            {
              ...newTool({ id: d.tool_call_id, tool: "run_command", args: { command: d.command }, status: "awaiting_approval" }, st.text.length, ev.ts),
              approval,
            },
          ],
        })),
      };
    }
    case "approval_resolved": {
      const steps = s.steps.map((st): Step => {
        if (!st.tools.some((t) => t.approval?.id === d.approval_id)) return st;
        return {
          ...st,
          tools: st.tools.map((t): ToolCall => {
            if (!t.approval || t.approval.id !== d.approval_id) return t;
            const status: ToolStatus =
              d.decision === "deny" ? "denied" : t.status === "awaiting_approval" ? "running" : t.status;
            return { ...t, approval: { ...t.approval, decision: d.decision ?? "approve" }, status };
          }),
        };
      });
      return { ...s, steps };
    }
    case "file_changed":
      if (!d.path) return s; // 空路径 = 命令可能改了任意文件，只用于触发刷新
      return { ...s, touched: s.touched.includes(d.path) ? s.touched : [...s.touched, d.path] };
    case "reverted":
      return { ...s, reverted: true };
    case "file_reverted":
      return {
        ...s,
        changes: s.changes ? s.changes.filter((c) => c.path !== d.path) : s.changes,
      };
    case "question_request":
      return {
        ...s,
        questions: [
          ...s.questions.filter((q) => q.id !== d.question_id),
          {
            id: d.question_id, stepId: d.step_id ?? "", toolCallId: d.tool_call_id ?? "",
            question: d.question ?? "", options: Array.isArray(d.options) ? d.options : [], answer: null,
          },
        ],
      };
    case "question_resolved":
      return {
        ...s,
        questions: s.questions.map((q) => (q.id === d.question_id ? { ...q, answer: d.answer ?? "" } : q)),
      };
    case "compaction":
      return {
        ...s,
        compactions: [
          ...s.compactions,
          {
            kind: d.kind ?? "micro", beforeTokens: d.before_tokens ?? 0, afterTokens: d.after_tokens ?? 0,
            collapsedMessages: d.collapsed_messages ?? 0, ts: ev.ts,
          },
        ],
      };
    case "steering":
      return {
        ...s,
        steerings: [...s.steerings, { message: d.message ?? "", ts: ev.ts, stepId: d.step_id || undefined, kind: d.kind || undefined }],
      };
    case "engine_handoff":
      return {
        ...s,
        engineHandoff: {
          fromEngine: String(d.from_engine ?? ""),
          toEngine: String(d.to_engine ?? ""),
          turns: Number(d.turns ?? 0),
          ts: ev.ts,
        },
      };
    case "goal_progress":
      return {
        ...s,
        goalProgress: [
          ...s.goalProgress,
          {
            iteration: Number(d.iteration ?? 1),
            maxIterations: Number(d.max_iterations ?? 5),
            goal: String(d.goal ?? ""),
            status: String(d.status ?? "running"),
            reason: d.reason ? String(d.reason) : undefined,
            ts: ev.ts,
          },
        ],
      };
    case "verification": {
      const i = lastIndexOf(s.steps, "verifier");
      if (i < 0) return s;
      const steps = s.steps.slice();
      steps[i] = { ...steps[i], verification: { attempt: d.attempt, passed: d.passed, checks: d.checks ?? [] } };
      return { ...s, steps };
    }
    case "error":
      return { ...s, error: d.message ?? "未知错误" };
    case "budget_exceeded":
      return { ...s, budget: { spent: d.spent_usd, limit: d.limit_usd } };
    case "done":
      return {
        ...s,
        status: d.status ?? "completed",
        awaiting: null,
        finalOutput: typeof d.final_output === "string" ? d.final_output : s.finalOutput,
        error: d.error ?? s.error,
        files: d.files ?? s.files,
        changes: Array.isArray(d.changes) ? d.changes : s.changes,
        totals: {
          cost_usd: d.cost_usd ?? s.runCost, tokens: d.tokens ?? 0, active_ms: d.active_ms ?? 0,
          cost_unknown: !!d.cost_unknown,
        },
        steps: s.steps.map((st) => ({
          ...st,
          status: "done" as const,
          tools: st.tools.map((t) =>
            t.status === "running" || t.status === "awaiting_approval" ? { ...t, status: d.status === "completed" ? "done" as const : "error" as const } : t,
          ),
        })),
      };
    default:
      return s;
  }
}

/** 最终交付所在的步骤：最后一个执行者 / 直答步骤。其余步骤进入协作抽屉。 */
export function finalStepIndex(state: RunState, mode?: string, modeSpec?: ModeSpec | null): number {
  if (modeSpec) {
    if (modeSpec.final_step_roles.length === 0) return -1;
    const allowed = new Set(modeSpec.final_step_roles);
    for (let i = state.steps.length - 1; i >= 0; i--) {
      const st = state.steps[i];
      if (allowed.has(st.role) && !st.interrupted && !st.structured) return i;
    }
    return -1;
  }
  if (mode === "research") return -1;
  for (let i = state.steps.length - 1; i >= 0; i--) {
    const r = state.steps[i].role;
    if (r === "executor" || r === "direct") return i;
  }
  if (mode === "discuss" || mode === "council") {
    for (let i = state.steps.length - 1; i >= 0; i--) {
      const st = state.steps[i];
      if (st.role === "converger" && !st.interrupted && !st.structured) return i;
    }
  }
  return -1;
}

export function isLive(status: RunStatus): boolean {
  return status === "running";
}
