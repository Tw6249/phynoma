import { useState } from "react";
import { AlertTriangle, ChevronRight, CircleCheck } from "lucide-react";
import type { Step, VerdictInfo, VerificationInfo } from "../lib/runReducer";
import type { ExecutionSpec, ExperimentPlan } from "../lib/types";
import { ROLE_META } from "../lib/roles";
import { fmtCost, fmtDuration, fmtTokens } from "../lib/format";
import { Markdown } from "./Markdown";
import { ExperimentPlanView, HYPOTHESIS_STATUS_META, ResearchVerdictCard } from "./ResearchCards";
import { SpecView } from "./SpecView";
import { ToolRow } from "./ToolCallView";
import { cn, Collapse } from "./ui";

const DOING: Record<string, string> = {
  explorer: "正在构思方案",
  critic: "正在评审",
  converger: "正在收敛成执行规格书",
  executor: "正在执行",
  verifier: "正在按验收标准核对",
  direct: "正在思考",
  planner: "正在只读调研规划",
  subagent: "正在执行子任务",
};

function ScorePill({ v }: { v: VerdictInfo }) {
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center gap-1 rounded-md px-1.5 py-[2px] text-[11.5px] font-medium tabular-nums",
        v.passed ? "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300" : "bg-red-500/10 text-red-600 dark:text-red-400",
      )}
    >
      {v.score}/10 · {v.passed ? "通过" : "打回"}
    </span>
  );
}

function summary(step: Step, spec?: ExecutionSpec | null, experimentPlan?: ExperimentPlan | null): React.ReactNode {
  switch (step.role) {
    case "critic":
      if (!step.verdict) return null;
      return (
        <>
          <ScorePill v={step.verdict} />
          {step.verdict.issues.length > 0 && (
            <span className="truncate tabular-nums text-subtle">{step.verdict.issues.length} 个问题</span>
          )}
        </>
      );
    case "converger":
      if (experimentPlan) {
        return (
          <span className="truncate text-muted">
            最小实验方案 · {experimentPlan.title}（{experimentPlan.falsification_criteria.length} 条证伪判据）
          </span>
        );
      }
      return <span className="truncate text-muted">{spec ? `执行规格书 · ${spec.steps.length} 步 · ${spec.acceptance_criteria.length} 条验收标准` : "执行规格书"}</span>;
    case "verifier": {
      if (step.researchVerdict) {
        const meta = HYPOTHESIS_STATUS_META[step.researchVerdict.outcome] ?? HYPOTHESIS_STATUS_META.inconclusive;
        return (
          <span className={cn("inline-flex shrink-0 items-center gap-1 rounded-md px-1.5 py-[2px] text-[11.5px] font-medium tabular-nums", meta.badgeCls)}>
            {meta.label} · 置信度 {step.researchVerdict.confidence}/10
          </span>
        );
      }
      const v = step.verification;
      if (!v) return null;
      const met = v.checks.filter((c) => c.met).length;
      return (
        <span className={cn("truncate tabular-nums", v.passed ? "text-emerald-700 dark:text-emerald-300" : "text-amber-700 dark:text-amber-300")}>
          {v.passed ? "通过" : "未通过"} · {met}/{v.checks.length}
        </span>
      );
    }
    default: {
      const first = step.text.replace(/[#>*_`\-]+/g, " ").replace(/\s+/g, " ").trim();
      return first ? <span className="min-w-0 truncate text-subtle">{first}</span> : null;
    }
  }
}

function cleanLine(s: string): string {
  return s
    .replace(/^>\s*/, "")
    .replace(/^#{1,6}\s*/, "")
    .replace(/^[-*+]\s+/, "")
    .replace(/\*\*(.+?)\*\*/g, "$1")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/\s+/g, " ")
    .trim();
}

/** 提取 Agent 发言的核心要点（优先提取首部「核心观点」提要或标题/关键列表项），方便主导者无需展开即可判断是否偏离 */
function extractCoreLines(step: Step): string[] {
  const raw = step.text.trim();
  if (!raw) return [];
  const lines = raw.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  const quotes = lines.filter((l) => l.startsWith(">") || /^(\*\*)?(核心观点|关键论点|核心结论|核心假说|证伪判据|量化预测)/.test(l));
  if (quotes.length > 0) {
    return quotes.slice(0, 3).map(cleanLine).filter(Boolean);
  }
  const picked: string[] = [];
  for (const l of lines) {
    if (/^```/.test(l) || /^---+$/.test(l)) continue;
    const c = cleanLine(l);
    if (!c || c.length < 4) continue;
    picked.push(c);
    if (picked.length >= 3) break;
  }
  if (step.status === "running" && lines.length > 4) {
    const tail = cleanLine(lines[lines.length - 1]);
    if (tail && tail.length >= 4 && !picked.includes(tail)) {
      picked[picked.length >= 3 ? 2 : picked.length] = `… ${tail}`;
    }
  }
  return picked.slice(0, 3);
}

function CoreDigest({
  step,
  spec,
  experimentPlan,
  onExpand,
}: {
  step: Step;
  spec?: ExecutionSpec | null;
  experimentPlan?: ExperimentPlan | null;
  onExpand: () => void;
}) {
  const running = step.status === "running";
  if (step.role === "critic" && step.verdict) {
    const topIssues = step.verdict.issues.slice(0, 3);
    const topStrength = step.verdict.strengths[0];
    if (topIssues.length === 0 && !topStrength) return null;
    return (
      <div
        onClick={onExpand}
        className="mb-1.5 ml-[18px] mt-1 cursor-pointer space-y-1 rounded-xl border border-hairline border-l-2 border-l-sky-500/50 bg-panel/60 px-3 py-2 text-[12.5px] leading-[1.55] transition-colors hover:bg-soft/75"
      >
        {topIssues.map((it, idx) => {
          const sev = SEVERITY[it.severity] ?? SEVERITY.minor;
          return (
            <div key={idx} className="flex items-start gap-1.5 text-fg/85">
              <span className={cn("mt-[2px] shrink-0 rounded px-1 text-[10.5px] font-medium leading-4", sev.cls)}>{sev.label}</span>
              <span className="line-clamp-2">{it.problem}</span>
            </div>
          );
        })}
        {step.verdict.issues.length > 3 && (
          <div className="text-[11.5px] text-subtle">还有 {step.verdict.issues.length - 3} 条意见，点击展开详情</div>
        )}
        {topStrength && topIssues.length < 3 && (
          <div className="truncate text-[12px] text-emerald-700 dark:text-emerald-400">共识/亮点：{topStrength}</div>
        )}
      </div>
    );
  }

  if (step.role === "converger" && experimentPlan) {
    return (
      <div
        onClick={onExpand}
        className="mb-1.5 ml-[18px] mt-1 cursor-pointer rounded-xl border border-hairline border-l-2 border-l-teal-500/50 bg-panel/60 px-3 py-2 text-[12.5px] leading-[1.55] text-fg/85 transition-colors hover:bg-soft/75"
      >
        <div className="line-clamp-2"><span className="font-medium text-subtle">假说：</span>{experimentPlan.hypothesis}</div>
        {experimentPlan.falsification_criteria[0] && (
          <div className="mt-0.5 truncate text-[12px] text-rose-600 dark:text-rose-400">
            证伪死刑线：{experimentPlan.falsification_criteria[0]}
          </div>
        )}
      </div>
    );
  }

  if (step.role === "verifier" && step.researchVerdict) {
    const rv = step.researchVerdict;
    const meta = HYPOTHESIS_STATUS_META[rv.outcome] ?? HYPOTHESIS_STATUS_META.inconclusive;
    return (
      <div
        onClick={onExpand}
        className={cn(
          "mb-1.5 ml-[18px] mt-1 cursor-pointer rounded-xl border border-hairline border-l-2 px-3 py-2 text-[12.5px] leading-[1.55] text-fg/85 transition-colors hover:bg-soft/75",
          meta.borderCls,
          meta.bgCls,
        )}
      >
        <div className="line-clamp-2"><span className="font-medium text-subtle">科学教训：</span>{rv.lesson_learned}</div>
      </div>
    );
  }

  if (step.role === "converger" && spec) {
    return (
      <div
        onClick={onExpand}
        className="mb-1.5 ml-[18px] mt-1 cursor-pointer rounded-xl border border-hairline border-l-2 border-l-indigo-500/50 bg-panel/60 px-3 py-2 text-[12.5px] leading-[1.55] text-fg/85 transition-colors hover:bg-soft/75"
      >
        <div className="line-clamp-2"><span className="font-medium text-subtle">目标：</span>{spec.goal}</div>
        {spec.unresolved_risks.length > 0 && (
          <div className="mt-0.5 truncate text-[12px] text-amber-700 dark:text-amber-300">
            待留意风险：{spec.unresolved_risks[0]}
          </div>
        )}
      </div>
    );
  }

  const coreLines = extractCoreLines(step);
  const activeTool = running ? [...step.tools].reverse().find((t) => t.status === "running") : undefined;
  const reasoningTail = running && coreLines.length === 0 && step.reasoning.trim()
    ? cleanLine(step.reasoning.trim().split(/\r?\n/).filter(Boolean).slice(-1)[0] ?? "")
    : "";

  if (coreLines.length === 0 && !activeTool && !reasoningTail) return null;

  return (
    <div
      onClick={onExpand}
      className={cn(
        "mb-1.5 ml-[18px] mt-1 cursor-pointer space-y-1 rounded-xl border border-hairline border-l-2 px-3 py-2 text-[12.5px] leading-[1.55] transition-colors hover:bg-soft/75",
        step.interrupted
          ? "border-l-amber-500/60 bg-amber-500/[0.05] text-muted"
          : running
            ? "border-l-mode/70 bg-mode/[0.04] text-fg/90"
            : "border-l-line bg-panel/55 text-fg/80",
      )}
    >
      {coreLines.map((line, i) => (
        <div key={i} className={cn("line-clamp-2", i === 0 ? "font-medium text-fg/90" : "text-muted")}>
          {line}
        </div>
      ))}
      {reasoningTail && (
        <div className="truncate text-[12px] italic text-subtle">思考中：{reasoningTail}</div>
      )}
      {activeTool && (
        <div className="truncate font-mono text-[11.5px] text-subtle">
          正在调用 {activeTool.tool}{activeTool.path ? ` · ${activeTool.path}` : ""}…
        </div>
      )}
    </div>
  );
}

/** 协作过程中的一个角色步骤：纵向时间轴节点 + 可平滑展开 */
export function StepRow({
  step, runId, spec, specForced, specEdited, experimentPlan, experimentPlanForced, experimentPlanEdited, showDigest = false, hasNextStep = false,
}: {
  step: Step;
  runId?: string;
  spec?: ExecutionSpec | null;
  specForced?: boolean;
  specEdited?: boolean;
  experimentPlan?: ExperimentPlan | null;
  experimentPlanForced?: boolean;
  experimentPlanEdited?: boolean;
  showDigest?: boolean;
  hasNextStep?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const meta = ROLE_META[step.role];
  const running = step.status === "running";
  const picked = step.picked ?? step.actualModel ?? step.model;
  // 后端的 label 常带角色名（「发散提案」「收敛为规格书」），只保留额外信息（如「返工」）
  const extra = step.label && !/^第/.test(step.label) && !step.label.includes(meta.name) ? ` · ${step.label}` : "";
  const title = `${meta.name}${step.round ? ` · 第 ${step.round} 轮` : ""}${extra}`;
  const hasBody = !running || step.text || step.tools.length > 0;
  return (
    <div className="relative min-w-0">
      {/* 纵向时间轴贯穿细线 */}
      {hasNextStep && (
        <span
          aria-hidden
          className="pointer-events-none absolute bottom-[-4px] left-[6.5px] top-[20px] w-px bg-[var(--hairline-strong)]"
        />
      )}
      <button
        type="button"
        aria-expanded={hasBody ? open : undefined}
        onClick={() => hasBody && setOpen(!open)}
        className="group/row -mx-1.5 flex min-h-[30px] w-full min-w-0 items-center gap-2 rounded-lg px-1.5 text-left text-[13px] transition-colors hover:bg-hover/75"
      >
        <span className="relative flex h-[14px] w-[14px] shrink-0 items-center justify-center">
          {running && <span className={cn("absolute inset-0 rounded-full opacity-55 animate-pulseRing", meta.dot)} />}
          <span className={cn("relative h-[7px] w-[7px] rounded-full ring-2 ring-bg", meta.dot)} />
        </span>
        <span className="shrink-0 font-medium text-fg/90">{title}</span>
        {step.interrupted && (
          <span className="shrink-0 rounded bg-amber-500/15 px-1.5 py-[1px] text-[11px] font-medium text-amber-700 dark:text-amber-300">
            已插话纠偏
          </span>
        )}
        {running ? <span className="shimmer min-w-0 truncate">{step.label || DOING[step.role]}</span> : summary(step, spec, experimentPlan)}
        <span className="ml-auto flex shrink-0 items-center gap-2 pl-2">
          <span
            className="hidden max-w-[260px] truncate tabular-nums text-[11.5px] text-subtle opacity-0 transition-opacity duration-150 group-hover/row:opacity-100 group-focus-within/row:opacity-100 sm:inline"
            title={step.model !== picked ? `请求 ${step.model}，Magpie 命中 ${picked}` : picked}
          >
            {picked}
            {step.status === "done" && step.cost != null && ` · ${fmtCost(step.cost)}`}
            {step.status === "done" && step.ms != null && ` · ${fmtDuration(step.ms)}`}
          </span>
          {!!step.fallbacks && <span className="text-[11px] tabular-nums text-amber-600 dark:text-amber-400" title="路由组发生了容灾切换">切换 ×{step.fallbacks}</span>}
          {hasBody && <ChevronRight size={13} className={cn("text-subtle transition-transform duration-200 ease-spring", open && "rotate-90")} />}
        </span>
      </button>
      {!open && showDigest && <CoreDigest step={step} spec={spec} experimentPlan={experimentPlan} onExpand={() => hasBody && setOpen(true)} />}
      <Collapse open={open} unmountOnExit>
        <div className="mb-2 ml-[6.5px] mt-0.5 border-l border-hairline-strong pl-[14px]">
          <StepBody
            step={step}
            runId={runId}
            spec={spec}
            specForced={specForced}
            specEdited={specEdited}
            experimentPlan={experimentPlan}
            experimentPlanForced={experimentPlanForced}
            experimentPlanEdited={experimentPlanEdited}
          />
          {step.usage && (
            <div className="mt-2 font-mono text-[11px] tabular-nums text-subtle">
              入 {fmtTokens(step.usage.prompt)}
              {step.usage.cached > 0 && `（缓存 ${fmtTokens(step.usage.cached)}）`} · 出 {fmtTokens(step.usage.completion)}
              {step.effort && ` · effort ${step.effort}`}
            </div>
          )}
        </div>
      </Collapse>
    </div>
  );
}

function StepBody({
  step, runId, spec, specForced, specEdited, experimentPlan, experimentPlanForced, experimentPlanEdited,
}: {
  step: Step;
  runId?: string;
  spec?: ExecutionSpec | null;
  specForced?: boolean;
  specEdited?: boolean;
  experimentPlan?: ExperimentPlan | null;
  experimentPlanForced?: boolean;
  experimentPlanEdited?: boolean;
}) {
  const tools = step.tools.length > 0 && (
    <div className="mb-1.5">
      {step.tools.map((t) => (
        <ToolRow key={t.id} t={t} runId={runId} />
      ))}
    </div>
  );
  switch (step.role) {
    case "critic":
      return (
        <>
          {tools}
          {step.verdict ? <VerdictView v={step.verdict} /> : <div className="text-[13px] text-subtle">（没有评审结果）</div>}
        </>
      );
    case "converger":
      if (experimentPlan) {
        return <ExperimentPlanView plan={experimentPlan} forced={!!experimentPlanForced} edited={experimentPlanEdited} />;
      }
      return spec ? <SpecView spec={spec} forced={!!specForced} edited={specEdited} bare /> : <div className="text-[13px] text-subtle">规格书已被后续轮次替换</div>;
    case "verifier":
      return (
        <>
          {tools}
          {step.researchVerdict ? (
            <ResearchVerdictCard verdict={step.researchVerdict} compact />
          ) : step.verification ? (
            <VerificationView v={step.verification} />
          ) : null}
        </>
      );
    default:
      return (
        <>
          {tools}
          {step.text ? (
            <div className="max-h-[460px] overflow-y-auto pr-1">
              <Markdown text={step.text} compact streaming={step.status === "running"} />
            </div>
          ) : (
            !tools && <div className="text-[13px] text-subtle">（没有文字输出）</div>
          )}
        </>
      );
  }
}

const SEVERITY: Record<string, { label: string; cls: string }> = {
  blocking: { label: "阻断", cls: "bg-red-500/10 text-red-600 dark:text-red-400" },
  major: { label: "重要", cls: "bg-orange-500/10 text-orange-600 dark:text-orange-400" },
  minor: { label: "次要", cls: "bg-hover text-muted" },
};

export function VerdictView({ v }: { v: VerdictInfo }) {
  return (
    <div className="space-y-2.5 py-1">
      {v.issues.length > 0 ? (
        <ul className="space-y-2">
          {v.issues.map((i, k) => {
            const s = SEVERITY[i.severity] ?? SEVERITY.minor;
            return (
              <li key={k} className="text-[13px] leading-6">
                <span className={cn("mr-1.5 inline-block rounded px-1.5 text-[11px] font-medium leading-5", s.cls)}>{s.label}</span>
                {i.problem}
                {i.fix_hint && <div className="text-[12.5px] leading-5 text-subtle">建议：{i.fix_hint}</div>}
              </li>
            );
          })}
        </ul>
      ) : (
        <div className="text-[13px] text-muted">没有提出问题。</div>
      )}
      {v.strengths.length > 0 && (
        <div className="text-[12.5px] text-muted">
          <div className="font-medium text-emerald-700 dark:text-emerald-400">值得保留</div>
          <ul className="mt-0.5 list-disc space-y-0.5 pl-4 leading-5">
            {v.strengths.map((s, k) => (
              <li key={k}>{s}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

export function VerificationView({ v }: { v: VerificationInfo }) {
  return (
    <ul className="space-y-1 py-1">
      {v.attempt > 1 && <li className="text-[12px] text-subtle">第 {v.attempt} 次验收</li>}
      {v.checks.map((c, k) => (
        <li key={k} className="flex gap-1.5 text-[13px] leading-6">
          {c.met ? (
            <CircleCheck size={14} className="mt-1 shrink-0 text-emerald-500" />
          ) : (
            <AlertTriangle size={14} className="mt-1 shrink-0 text-amber-500" />
          )}
          <span>
            {c.criterion}
            {!c.met && c.note && <span className="block text-[12.5px] text-subtle">{c.note}</span>}
          </span>
        </li>
      ))}
    </ul>
  );
}
