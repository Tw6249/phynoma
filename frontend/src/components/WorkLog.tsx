/**
 * 工作记录：把一次运行的中间过程（协作各角色、工具调用、中途的说明文字）收进一行「用时 X ›」，
 * 运行中自动展开并展示多智能体阶段进度条，完成后平滑折叠，消除布局跳跃。
 */
import { memo, useEffect, useMemo, useState } from "react";
import { Brain, Check, ChevronRight, Compass, Minimize2 } from "lucide-react";
import type { ChangeSummary, RunState, Step, ToolCall } from "../lib/runReducer";
import type { SteeringNote } from "../lib/runReducer";
import { finalStepIndex } from "../lib/runReducer";
import { roleMeta } from "../lib/roles";
import type { ModeSpec } from "../lib/types";
import { fmtCost, fmtDuration } from "../lib/format";
import { Markdown } from "./Markdown";
import { StepRow } from "./StepCard";
import { describeTool, EXPLORE_TOOLS, ExploreGroup, ToolRow } from "./ToolCallView";
import { cn, Collapse, Ring, useNow } from "./ui";

export type LogItem =
  | { kind: "text"; key: string; text: string }
  | { kind: "reasoning"; key: string; text: string; live: boolean }
  | { kind: "tool"; key: string; tool: ToolCall }
  | { kind: "explore"; key: string; tools: ToolCall[] }
  | { kind: "step"; key: string; step: Step; withSpec: boolean }
  | { kind: "steer"; key: string; steer: SteeringNote };

export interface BuiltLog {
  items: LogItem[];
  answer: string;
  answerStreaming: boolean;
  finalStep: Step | null;
}

export function buildLog(state: RunState, fallbackAnswer: string, mode?: string, modeSpec?: ModeSpec | null): BuiltLog {
  const fi = finalStepIndex(state, mode, modeSpec);
  let lastConverger = -1;
  state.steps.forEach((s, i) => s.role === "converger" && (lastConverger = i));
  const raw: LogItem[] = [];
  let answer = "";
  let answerStreaming = false;
  let finalStart = 0;
  const usedSteers = new Set<number>();
  const pushSteersMatching = (pred: (st: SteeringNote, idx: number) => boolean) => {
    state.steerings.forEach((st, idx) => {
      if (usedSteers.has(idx)) return;
      if (pred(st, idx)) {
        usedSteers.add(idx);
        raw.push({ kind: "steer", key: `steer-${idx}`, steer: st });
      }
    });
  };

  state.steps.forEach((st, i) => {
    pushSteersMatching((s) => !s.stepId && s.ts <= st.startedTs);
    if (i !== fi) {
      raw.push({ kind: "step", key: st.id, step: st, withSpec: i === lastConverger });
      pushSteersMatching((s) => s.stepId === st.id);
      return;
    }
    finalStart = raw.length;
    if (st.reasoning.trim()) {
      raw.push({ kind: "reasoning", key: `${st.id}-reasoning`, text: st.reasoning, live: st.status === "running" && !st.text.trim() });
    }
    const tools = [...st.tools].sort((a, b) => a.textOffset - b.textOffset || a.ts - b.ts);
    let pos = 0;
    for (const t of tools) {
      const off = Math.min(Math.max(t.textOffset, pos), st.text.length);
      const seg = st.text.slice(pos, off);
      if (seg.trim()) raw.push({ kind: "text", key: `${st.id}-t${pos}`, text: seg });
      raw.push({ kind: "tool", key: t.id, tool: t });
      pos = off;
    }
    answer = st.text.slice(pos);
    answerStreaming = st.status === "running";
  });

  // 最后一轮只调了工具、没有收尾文字：把最后一段说明当作回答
  if (!answer.trim() && state.status !== "running" && fi >= 0) {
    for (let j = raw.length - 1; j >= finalStart; j--) {
      const it = raw[j];
      if (it.kind === "text") {
        answer = it.text;
        raw.splice(j, 1);
        break;
      }
    }
  }
  if (!answer.trim() && fi < 0 && state.status === "completed") answer = state.finalOutput || fallbackAnswer;
  pushSteersMatching(() => true);

  // 连续的浏览类工具合并成一行
  const items: LogItem[] = [];
  for (const it of raw) {
    if (it.kind === "tool" && EXPLORE_TOOLS.has(it.tool.tool)) {
      const prev = items[items.length - 1];
      if (prev?.kind === "explore") {
        items[items.length - 1] = { ...prev, tools: [...prev.tools, it.tool] };
        continue;
      }
      if (prev?.kind === "tool" && EXPLORE_TOOLS.has(prev.tool.tool)) {
        items[items.length - 1] = { kind: "explore", key: prev.key, tools: [prev.tool, it.tool] };
        continue;
      }
    }
    items.push(it);
  }
  return { items, answer: answer.replace(/^\s+/, ""), answerStreaming, finalStep: fi >= 0 ? state.steps[fi] : null };
}

/** 运行中：现在正在做什么 */
function currentActivity(state: RunState, built: BuiltLog, modeSpec?: ModeSpec | null): string {
  const tools = state.steps.flatMap((s) => s.tools);
  if (tools.some((t) => t.status === "awaiting_approval")) return "等待你批准命令";
  const runningTool = [...tools].reverse().find((t) => t.status === "running");
  if (runningTool) return describeTool(runningTool);
  const runningSteps = state.steps.filter((s) => s.status === "running");
  const labelForRole = (role: string) =>
    modeSpec?.stages.find((stage) => stage.role === role)?.label
    ?? modeSpec?.roles.find((slot) => slot.id === role)?.label
    ?? roleMeta(role).name;
  if (runningSteps.length > 1) {
    const names = Array.from(new Set(runningSteps.map((s) => labelForRole(s.role))));
    return `${names.join(" · ")} 并行思考中`;
  }
  const st = runningSteps[runningSteps.length - 1];
  if (!st) return state.steps.length ? "正在整理" : "正在准备";
  if (st === built.finalStep) {
    if (st.role === "converger") {
      if (modeSpec && modeSpec.id !== "discuss") {
        const roleName = labelForRole(st.role);
        return built.answer.trim() ? `${roleName}正在输出结论` : `${roleName}正在整理结果`;
      }
      return built.answer.trim() ? "正在汇总讨论共识" : "总结者正在整理共识";
    }
    if (st.role === "executor") return built.answer.trim() ? "执行者正在输出" : "执行者正在工作";
    return built.answer.trim() ? "正在回复" : "正在思考";
  }
  const roleName = labelForRole(st.role);
  const doing: Record<string, string> = {
    explorer: "发表观点与方案", planner: "只读调研规划", critic: "评议核查", converger: "汇总收敛",
    verifier: "实测验收", executor: "执行", subagent: "执行子任务",
  };
  return `${roleName}${st.round ? `（第 ${st.round} 轮）` : ""}正在${doing[st.role] ?? "工作"}`;
}

/** 独立 1Hz 秒表组件，避免计时刷新触发整个 WorkLog 与 StepCard 子树重渲染 */
function LiveElapsed({ firstTs }: { firstTs: number | null }) {
  const now = useNow(true);
  if (!firstTs) return null;
  return <span className="shrink-0 tabular-nums text-subtle/80">{fmtDuration(now - firstTs * 1000)}</span>;
}

/** 多智能体阶段管线胶囊：直观展示当前处于协作链路的哪一环 */
function LivePipelineStepper({
  state,
  discuss,
  research,
  modeSpec,
}: {
  state: RunState;
  discuss: boolean;
  research: boolean;
  modeSpec?: ModeSpec | null;
}) {
  const baseStages: { role: string; label: string }[] = modeSpec && modeSpec.stages.length > 0
    ? modeSpec.stages.map((stage) => ({ role: stage.role, label: stage.label }))
    : research
    ? [
        { role: "explorer", label: "假说探索" },
        { role: "critic", label: "红队证伪" },
        { role: "converger", label: "实验设计" },
        { role: "executor", label: "对照执行" },
        { role: "verifier", label: "实证裁决" },
      ]
    : discuss
      ? [
          { role: "explorer", label: "发散提案" },
          { role: "critic", label: "评议质询" },
          { role: "converger", label: "汇总共识" },
        ]
      : [
          { role: "explorer", label: "发散" },
          { role: "critic", label: "评审" },
          { role: "converger", label: "收敛" },
          { role: "executor", label: "执行" },
          { role: "verifier", label: "验收" },
        ];
  const stages = [...baseStages];
  if (modeSpec) {
    for (const slot of modeSpec.roles) {
      if (!slot.optional) continue;
      if (stages.some((stage) => stage.role === slot.id)) continue;
      if (state.steps.some((step) => step.role === slot.id)) {
        const insertAt = Math.max(0, stages.length - 1);
        stages.splice(insertAt, 0, { role: slot.id, label: slot.label });
      }
    }
  }

  const runningSteps = state.steps.filter((s) => s.status === "running");
  const runningByRole = new Map<string, Step>(runningSteps.map((s) => [s.role, s]));
  const doneRoles = new Set<string>(state.steps.filter((s) => s.status === "done").map((s) => s.role));
  const activeIndices = stages.reduce<number[]>((acc, st, idx) => {
    if (runningByRole.has(st.role)) acc.push(idx);
    return acc;
  }, []);
  const maxActiveIdx = activeIndices.length > 0 ? Math.max(...activeIndices) : -1;

  return (
    <div className="mb-2.5 flex flex-wrap items-center gap-1 rounded-xl border border-hairline bg-panel/65 px-2.5 py-1.5 text-[11.5px] shadow-pill">
      {stages.map((st, idx) => {
        const activeStep = runningByRole.get(st.role);
        const isActive = !!activeStep;
        const isDone = !isActive && (doneRoles.has(st.role) || (maxActiveIdx > idx && state.steps.length > 0));
        const meta = roleMeta(st.role);
        return (
          <div key={st.role} className="flex items-center gap-1">
            <span
              className={cn(
                "inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 transition-colors duration-200",
                isActive
                  ? "bg-mode/15 font-medium text-fg ring-1 ring-inset ring-mode/25"
                  : isDone
                    ? "text-muted"
                    : "text-subtle/70",
              )}
            >
              {isActive ? (
                <span className="relative flex h-2 w-2 items-center justify-center">
                  <span className={cn("absolute inset-0 rounded-full opacity-60 animate-pulseRing", meta.dot)} />
                  <span className={cn("relative h-1.5 w-1.5 rounded-full", meta.dot)} />
                </span>
              ) : isDone ? (
                <Check size={11} strokeWidth={2.4} className="text-emerald-500" />
              ) : (
                <span className="h-1.5 w-1.5 rounded-full bg-line" />
              )}
              <span>{st.label}</span>
              {isActive && activeStep?.round ? (
                <span className="font-mono text-[10.5px] tabular-nums text-subtle">R{activeStep.round}</span>
              ) : null}
            </span>
            {idx < stages.length - 1 && <span className="text-[10px] text-line">›</span>}
          </div>
        );
      })}
      {state.runCost > 0 && (
        <span className="ml-auto pl-2 font-mono text-[11px] tabular-nums text-subtle">
          {fmtCost(state.runCost)}
        </span>
      )}
    </div>
  );
}

function WorkLogImpl({
  runId, state, built, collab, discuss = false, research = false, modeSpec, statsByPath,
}: {
  runId: string;
  state: RunState;
  built: BuiltLog;
  collab: boolean;
  discuss?: boolean;
  research?: boolean;
  modeSpec?: ModeSpec | null;
  statsByPath: Map<string, ChangeSummary>;
}) {
  const live = state.status === "running";
  const awaiting = state.status === "awaiting_approval";
  const auto = live || awaiting;
  const [override, setOverride] = useState<boolean | null>(null);
  useEffect(() => setOverride(null), [auto]);
  const open = override ?? auto;
  const elapsed = state.totals?.active_ms ?? null;
  const current = useMemo(() => (live ? currentActivity(state, built, modeSpec) : ""), [live, state, built, modeSpec]);

  if (built.items.length === 0 && !live) return null;

  const passed = state.steps.some((s) => s.verdict?.passed);
  let label: string;
  if (awaiting) {
    const awaitingTitle = research
      ? "实验方案已设计，等待你审阅"
      : state.awaiting?.artifact?.title && modeSpec && modeSpec.id !== "collab" && modeSpec.id !== "plan"
        ? `${state.awaiting.artifact.title}，等待你确认`
        : "已收敛，等待你确认";
    label = `${awaitingTitle} · 用时 ${fmtDuration(elapsed)}`;
  }
  else if (state.status === "failed") label = `出错 · 用时 ${fmtDuration(elapsed)}`;
  else if (state.status === "cancelled") label = `已停止 · 用时 ${fmtDuration(elapsed)}`;
  else if (research) {
    const steerCount = state.steerings.filter((x) => x.kind !== "converge").length;
    const rvLabel = state.researchVerdict
      ? ({ supported: "获得实验支持", falsified: "已被实验证伪", inconclusive: "证据不足" }[state.researchVerdict.verdict.outcome] ?? "")
      : state.savedHypothesis
        ? "已登记账本"
        : "";
    const parts = [
      state.rounds ? `科研探索 ${state.rounds} 轮` : "科研探索",
      rvLabel,
      steerCount > 0 ? `插话 ${steerCount} 次` : "",
    ];
    label = `${parts.filter(Boolean).join(" · ")} · 用时 ${fmtDuration(elapsed)}`;
  }
  else if (discuss) {
    const steerCount = state.steerings.filter((x) => x.kind !== "converge").length;
    const parts = [
      state.rounds ? `多轮讨论 ${state.rounds} 轮` : "多轮讨论",
      steerCount > 0 ? `主导者插话 ${steerCount} 次` : "",
      "未执行写操作",
    ];
    label = `${parts.filter(Boolean).join(" · ")} · 用时 ${fmtDuration(elapsed)}`;
  }
  else if (modeSpec && modeSpec.stages.length > 1 && modeSpec.id !== "collab") {
    const steerCount = state.steerings.filter((x) => x.kind !== "converge").length;
    const parts = [
      modeSpec.name,
      state.steps.length > 1 ? `${state.steps.length} 步` : "",
      steerCount > 0 ? `插话 ${steerCount} 次` : "",
      modeSpec.capabilities.forced_permission === "read_only" ? "只读" : "",
    ];
    label = `${parts.filter(Boolean).join(" · ")} · 用时 ${fmtDuration(elapsed)}`;
  }
  else if (collab) {
    const steerCount = state.steerings.filter((x) => x.kind !== "converge").length;
    const parts = [
      state.rounds ? `协作 ${state.rounds} 轮` : "协作",
      passed ? "评审通过" : state.specForced ? "强制收敛" : "",
      steerCount > 0 ? `插话 ${steerCount} 次` : "",
    ];
    label = `${parts.filter(Boolean).join(" · ")} · 用时 ${fmtDuration(elapsed)}`;
  } else label = `用时 ${fmtDuration(elapsed)}`;

  const multiStage = modeSpec ? modeSpec.stages.length > 1 : (collab || discuss || research);
  const showStepper = (live || awaiting) && multiStage && state.steps.some((s) => s.role !== "direct" && s.role !== "planner");
  const stepIndices = built.items.reduce<number[]>((acc, it, idx) => {
    if (it.kind === "step") acc.push(idx);
    return acc;
  }, []);
  const lastStepItemIdx = stepIndices.length > 0 ? stepIndices[stepIndices.length - 1] : -1;

  return (
    <div className="min-w-0">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOverride(!open)}
        className={cn(
          "group flex w-full items-center gap-1.5 pb-2 text-left text-[13px] transition-colors",
          !open && "border-b border-hairline",
          live ? "text-subtle" : "text-subtle hover:text-fg",
        )}
      >
        {live ? (
          <>
            <Ring size={12} className="text-mode" />
            <span className="shimmer min-w-0 truncate">{current}</span>
            <LiveElapsed firstTs={state.firstTs} />
            {built.items.length > 0 && (
              <ChevronRight size={14} className={cn("shrink-0 text-subtle opacity-0 transition-all duration-200 group-hover:opacity-100", open && "rotate-90")} />
            )}
          </>
        ) : (
          <>
            <span className="min-w-0 truncate tabular-nums">{label}</span>
            <ChevronRight size={14} className={cn("shrink-0 transition-transform duration-200 ease-spring", open && "rotate-90")} />
          </>
        )}
      </button>

      <Collapse open={open && (built.items.length > 0 || showStepper)}>
        <div className="mb-3 pt-1">
          {showStepper && <LivePipelineStepper state={state} discuss={discuss} research={research} modeSpec={modeSpec} />}
          <div className="space-y-px">
            {state.compactions.map((c, i) => (
              <div key={`cmp-${i}`} className="my-1 inline-flex items-center gap-1.5 rounded-md border border-hairline bg-soft/75 px-2 py-0.5 text-[11.5px] tabular-nums text-subtle">
                <Minimize2 size={11} />
                <span>
                  上下文已{c.kind === "summary" ? "摘要压缩" : "微压缩"}（{c.beforeTokens.toLocaleString()} → {c.afterTokens.toLocaleString()} tok，折叠 {c.collapsedMessages} 条）
                </span>
              </div>
            ))}
            {built.items.map((it, idx) => {
              switch (it.kind) {
                case "steer":
                  return (
                    <div
                      key={it.key}
                      className="my-1.5 flex items-start gap-2 rounded-xl border border-sky-500/25 bg-sky-500/[0.08] px-3 py-2 text-[12.5px] leading-5 text-sky-800 dark:text-sky-200"
                    >
                      <Compass size={14} className="mt-[3px] shrink-0 text-sky-600 dark:text-sky-400" />
                      <div className="min-w-0">
                        <span className="mr-1.5 font-semibold">
                          {it.steer.kind === "converge" ? "主导者指令" : "主导者插话 · 已纠偏"}
                        </span>
                        <span className="break-words">{it.steer.message}</span>
                      </div>
                    </div>
                  );
                case "reasoning":
                  return <ReasoningBlock key={it.key} text={it.text} live={it.live} />;
                case "text":
                  return (
                    <div key={it.key} className="py-1.5 text-fg/85">
                      <Markdown text={it.text} compact />
                    </div>
                  );
                case "tool":
                  return <ToolRow key={it.key} t={it.tool} runId={runId} stats={statsByPath.get(String(it.tool.path ?? it.tool.args.path ?? ""))} />;
                case "explore":
                  return <ExploreGroup key={it.key} tools={it.tools} runId={runId} />;
                case "step":
                  return (
                    <StepRow
                      key={it.key}
                      step={it.step}
                      runId={runId}
                      spec={it.withSpec ? state.spec : undefined}
                      specForced={state.specForced}
                      specEdited={state.specEdited}
                      experimentPlan={it.withSpec ? state.experimentPlan : undefined}
                      experimentPlanForced={state.experimentPlanForced}
                      experimentPlanEdited={state.experimentPlanEdited}
                      showDigest={multiStage}
                      hasNextStep={stepIndices.length > 1 && idx < lastStepItemIdx}
                    />
                  );
              }
            })}
          </div>
        </div>
      </Collapse>
    </div>
  );
}

export const WorkLog = memo(WorkLogImpl);

function ReasoningBlock({ text, live }: { text: string; live: boolean }) {
  const [expanded, setExpanded] = useState(false);
  const open = expanded || live;
  return (
    <div className="my-1.5 overflow-hidden rounded-xl border border-hairline bg-soft/40">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setExpanded((v) => !v)}
        className="flex w-full items-center gap-1.5 px-2.5 py-1.5 text-left text-[12px] text-subtle transition-colors hover:text-fg"
      >
        <Brain size={13} className="shrink-0" />
        <span className={cn("tabular-nums", live && "shimmer")}>{live ? "正在思考…" : `思考过程（${text.length} 字）`}</span>
        <ChevronRight size={12} className={cn("ml-auto transition-transform duration-200 ease-spring", open && "rotate-90")} />
      </button>
      <Collapse open={open}>
        <div className="max-h-60 overflow-auto whitespace-pre-wrap border-t border-hairline px-3 py-2 font-mono text-[11.5px] leading-[1.6] text-muted">
          {text}
        </div>
      </Collapse>
    </div>
  );
}
