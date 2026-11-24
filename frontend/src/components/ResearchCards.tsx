import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  BookmarkPlus,
  CheckCircle2,
  FlaskConical,
  HelpCircle,
  Lightbulb,
  MessageSquarePlus,
  Play,
  Plus,
  ShieldAlert,
  X,
  XCircle,
} from "lucide-react";
import type { ExperimentPlan, HypothesisStatus, ResearchVerdict } from "../lib/types";
import { api } from "../lib/api";
import { Badge, Button, cn } from "./ui";

export const HYPOTHESIS_STATUS_META: Record<
  HypothesisStatus,
  { label: string; short: string; badgeCls: string; borderCls: string; bgCls: string; icon: typeof CheckCircle2 }
> = {
  supported: {
    label: "获得实验支持",
    short: "已支持",
    badgeCls: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300",
    borderCls: "border-emerald-500/30",
    bgCls: "bg-emerald-500/[0.04]",
    icon: CheckCircle2,
  },
  falsified: {
    label: "已被实验证伪",
    short: "已证伪",
    badgeCls: "bg-rose-500/15 text-rose-700 dark:text-rose-300",
    borderCls: "border-rose-500/30",
    bgCls: "bg-rose-500/[0.04]",
    icon: XCircle,
  },
  inconclusive: {
    label: "证据不足 / 存在混淆",
    short: "待复测",
    badgeCls: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
    borderCls: "border-amber-500/30",
    bgCls: "bg-amber-500/[0.04]",
    icon: HelpCircle,
  },
  proposed: {
    label: "已登记待检验",
    short: "待检验",
    badgeCls: "bg-sky-500/15 text-sky-700 dark:text-sky-300",
    borderCls: "border-sky-500/30",
    bgCls: "bg-sky-500/[0.04]",
    icon: FlaskConical,
  },
};

function AutoTextarea({
  value,
  onChange,
  placeholder,
  className,
}: {
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
  className?: string;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, [value]);
  return (
    <textarea
      ref={ref}
      rows={1}
      value={value}
      placeholder={placeholder}
      onChange={(e) => onChange(e.target.value)}
      className={cn(
        "w-full resize-none rounded-lg border border-transparent bg-transparent px-2 py-1 text-[13px] leading-6 text-fg outline-none transition-[background-color,border-color,box-shadow] duration-150 hover:bg-hover/45 focus:border-mode/45 focus:bg-panel focus:ring-2 focus:ring-mode/15",
        className,
      )}
    />
  );
}

function ListEditor({
  title,
  items,
  onChange,
  numbered,
  accent,
}: {
  title: string;
  items: string[];
  onChange: (v: string[]) => void;
  numbered?: boolean;
  accent?: "danger" | "default";
}) {
  return (
    <div className="pt-2.5">
      <div className={cn("mb-1 px-2 text-[11.5px] font-medium", accent === "danger" ? "text-rose-600 dark:text-rose-400" : "text-subtle")}>
        {title}
      </div>
      <div className="space-y-0.5">
        {items.map((s, i) => (
          <div key={i} className="group/item flex items-start gap-1">
            <span className="mt-1.5 w-5 shrink-0 text-right text-xs tabular-nums text-subtle">{numbered ? `${i + 1}.` : "•"}</span>
            <AutoTextarea value={s} onChange={(v) => onChange(items.map((x, j) => (j === i ? v : x)))} />
            <button
              type="button"
              title="删除这一条"
              onClick={() => onChange(items.filter((_, j) => j !== i))}
              className="mt-1 rounded p-1 text-subtle opacity-0 transition-opacity hover:bg-hover hover:text-red-500 group-hover/item:opacity-100 group-focus-within/item:opacity-100"
            >
              <X size={13.5} />
            </button>
          </div>
        ))}
        <button
          type="button"
          onClick={() => onChange([...items, ""])}
          className="ml-6 mt-1 inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs text-subtle transition-colors hover:bg-hover hover:text-fg"
        >
          <Plus size={12.5} /> 添加一条
        </button>
      </div>
    </div>
  );
}

export function ExperimentPlanView({
  plan,
  forced,
  edited,
}: {
  plan: ExperimentPlan;
  forced?: boolean;
  edited?: boolean;
}) {
  return (
    <div className="space-y-2.5 py-1 text-[13px] leading-6">
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="font-semibold text-fg">{plan.title}</span>
        {forced && <Badge className="bg-amber-500/15 text-amber-700 dark:text-amber-300">带质疑收敛</Badge>}
        {edited && <Badge className="bg-indigo-500/15 text-indigo-600 dark:text-indigo-300">人工修订</Badge>}
      </div>
      <div>
        <span className="font-medium text-subtle">核心假说：</span>
        <span>{plan.hypothesis}</span>
      </div>
      <div>
        <span className="font-medium text-subtle">量化预测：</span>
        <span>{plan.prediction}</span>
      </div>
      <div>
        <span className="font-medium text-subtle">公平基线：</span>
        <span>{plan.baseline}</span>
      </div>
      {plan.falsification_criteria.length > 0 && (
        <div>
          <div className="text-[12px] font-medium text-rose-600 dark:text-rose-400">证伪死刑线</div>
          <ul className="mt-0.5 list-disc space-y-0.5 pl-4 text-fg/85">
            {plan.falsification_criteria.map((c, i) => (
              <li key={i}>{c}</li>
            ))}
          </ul>
        </div>
      )}
      {plan.experiment_steps.length > 0 && (
        <div>
          <div className="text-[12px] font-medium text-subtle">最小实验步骤</div>
          <ol className="mt-0.5 list-decimal space-y-0.5 pl-4 text-fg/85">
            {plan.experiment_steps.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ol>
        </div>
      )}
      {plan.metrics.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-[12px] font-medium text-subtle">硬指标：</span>
          {plan.metrics.map((m, i) => (
            <Badge key={i} className="font-mono text-[11px]">{m}</Badge>
          ))}
        </div>
      )}
      {plan.assumptions.length > 0 && (
        <div className="rounded-lg border border-amber-500/25 bg-amber-500/[0.06] px-2.5 py-2 text-[12.5px] text-amber-800 dark:text-amber-200">
          <div className="mb-0.5 flex items-center gap-1 font-medium">
            <AlertTriangle size={13} /> 已知前提与残留质疑
          </div>
          <ul className="list-disc space-y-0.5 pl-4">
            {plan.assumptions.map((a, i) => (
              <li key={i}>{a}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

export function ExperimentApprovalCard({
  runId,
  plan,
  forced,
  executorLabel,
  onResumed,
}: {
  runId: string;
  plan: ExperimentPlan;
  forced: boolean;
  executorLabel: string;
  onResumed: () => void;
}) {
  const [draft, setDraft] = useState<ExperimentPlan>(plan);
  const [dirty, setDirty] = useState(false);
  const [mode, setMode] = useState<"view" | "revise">("view");
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    setDraft(plan);
    setDirty(false);
  }, [plan]);

  const edit = <K extends keyof ExperimentPlan>(k: K, v: ExperimentPlan[K]) => {
    setDraft((d) => ({ ...d, [k]: v }));
    setDirty(true);
  };

  const clean = (xs: string[]) => xs.map((s) => s.trim()).filter(Boolean);
  const cleanedPlan = (): ExperimentPlan => ({
    ...draft,
    title: draft.title.trim() || plan.title,
    hypothesis: draft.hypothesis.trim() || plan.hypothesis,
    prediction: draft.prediction.trim(),
    baseline: draft.baseline.trim(),
    falsification_criteria: clean(draft.falsification_criteria),
    experiment_steps: clean(draft.experiment_steps),
    metrics: clean(draft.metrics),
    assumptions: clean(draft.assumptions),
  });

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setErr(null);
    try {
      await fn();
      onResumed();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="animate-fadeIn rounded-2xl border border-teal-500/30 bg-panel p-4 shadow-card">
      <div className="flex flex-wrap items-center gap-2">
        <FlaskConical size={17} className="text-teal-600 dark:text-teal-400" />
        <div className="text-[14px] font-semibold">实验前请审阅假说与最小对照方案</div>
        {forced && <Badge className="bg-amber-500/15 text-amber-700 dark:text-amber-300">存在残留质疑</Badge>}
        {dirty && <Badge className="bg-indigo-500/15 text-indigo-600 dark:text-indigo-300">已修订</Badge>}
      </div>
      <p className="mt-1 text-[13px] text-muted">
        批准后由 <span className="font-mono text-fg">{executorLabel}</span> 在 <code className="font-mono text-xs">experiments/</code> 中实现基线与假说并运行实证，随后交由实证裁决官审计代码并写入假设账本。
      </p>

      <div className="mt-3 divide-y divide-[var(--hairline)] rounded-xl border border-hairline bg-soft/35 px-2.5 py-2">
        <div className="pb-2">
          <div className="mb-0.5 px-2 text-[11.5px] font-medium text-subtle">假说标题</div>
          <AutoTextarea value={draft.title} onChange={(v) => edit("title", v)} className="font-medium" />
        </div>
        <div className="py-2">
          <div className="mb-0.5 px-2 text-[11.5px] font-medium text-subtle">核心机制假说</div>
          <AutoTextarea value={draft.hypothesis} onChange={(v) => edit("hypothesis", v)} />
        </div>
        <div className="grid grid-cols-1 gap-2 py-2 sm:grid-cols-2">
          <div>
            <div className="mb-0.5 px-2 text-[11.5px] font-medium text-subtle">量化预测</div>
            <AutoTextarea value={draft.prediction} onChange={(v) => edit("prediction", v)} />
          </div>
          <div>
            <div className="mb-0.5 px-2 text-[11.5px] font-medium text-subtle">公平对照基线</div>
            <AutoTextarea value={draft.baseline} onChange={(v) => edit("baseline", v)} />
          </div>
        </div>
        <ListEditor
          title="证伪死刑线（满足任一条即判假说失败）"
          items={draft.falsification_criteria}
          onChange={(v) => edit("falsification_criteria", v)}
          accent="danger"
        />
        <ListEditor
          title="最小可复现实验步骤"
          items={draft.experiment_steps}
          onChange={(v) => edit("experiment_steps", v)}
          numbered
        />
        <ListEditor
          title="必须原样报告的硬指标"
          items={draft.metrics}
          onChange={(v) => edit("metrics", v)}
        />
        {draft.assumptions.length > 0 && (
          <div className="pt-2.5">
            <div className="rounded-lg border border-amber-500/25 bg-amber-500/[0.06] px-3 py-2 text-[12.5px] text-amber-800 dark:text-amber-200">
              <div className="mb-1 flex items-center gap-1 font-medium">
                <AlertTriangle size={13.5} /> 已知前提与残留质疑
              </div>
              <ul className="list-disc space-y-0.5 pl-4">
                {draft.assumptions.map((a, i) => (
                  <li key={i}>{a}</li>
                ))}
              </ul>
            </div>
          </div>
        )}
      </div>

      {mode === "revise" && (
        <div className="mt-3 space-y-2">
          <textarea
            rows={3}
            autoFocus
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            placeholder="指出假说漏洞、要求更换更强的基线或收紧证伪判据…"
            className="w-full rounded-xl border border-line bg-bg px-3 py-2 text-[13px] leading-6 outline-none focus:border-fg/30"
          />
          <div className="flex items-center gap-2">
            <Button
              variant="primary"
              disabled={busy || !comment.trim()}
              onClick={() => void act(() => api.revise(runId, comment.trim()))}
            >
              发送质疑，重新推演假说
            </Button>
            <Button variant="ghost" disabled={busy} onClick={() => setMode("view")}>
              取消
            </Button>
          </div>
        </div>
      )}

      {err && <div className="mt-2 text-[12.5px] text-red-600 dark:text-red-400">{err}</div>}

      {mode === "view" && (
        <div className="mt-3.5 flex flex-wrap items-center gap-2">
          <Button
            variant="primary"
            disabled={busy}
            onClick={() => void act(() => api.approve(runId, null, { experimentPlan: dirty ? cleanedPlan() : undefined }))}
          >
            <Play size={14} />
            {dirty ? "按修订版批准并运行实验" : "批准并运行实验"}
          </Button>
          <Button variant="secondary" disabled={busy} onClick={() => setMode("revise")}>
            <MessageSquarePlus size={14} />
            质疑假说，继续推演
          </Button>
          <Button
            variant="ghost"
            disabled={busy}
            onClick={() => void act(() => api.approve(runId, null, { experimentPlan: dirty ? cleanedPlan() : undefined, recordOnly: true }))}
          >
            <BookmarkPlus size={14} />
            仅存入账本，暂不运行
          </Button>
        </div>
      )}
    </div>
  );
}

function ConfidenceMeter({ value, outcome }: { value: number; outcome: HypothesisStatus }) {
  const clamped = Math.max(0, Math.min(10, Math.round(value)));
  const fillCls =
    outcome === "supported"
      ? "bg-emerald-500"
      : outcome === "falsified"
        ? "bg-rose-500"
        : outcome === "inconclusive"
          ? "bg-amber-500"
          : "bg-sky-500";
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-hairline bg-panel/80 px-2 py-0.5 text-[11px] font-medium text-muted" title={`裁决置信度 ${value}/10`}>
      <span className="inline-flex items-center gap-[2px]" aria-hidden>
        {Array.from({ length: 10 }, (_, idx) => (
          <span key={idx} className={cn("h-2 w-[3px] rounded-full transition-colors", idx < clamped ? fillCls : "bg-line/70")} />
        ))}
      </span>
      <span className="font-mono tabular-nums text-fg/85">{value}/10</span>
    </span>
  );
}

export function ResearchVerdictCard({
  planTitle,
  verdict,
  onSeedResearch,
  onOpenLedger,
  compact,
}: {
  planTitle?: string;
  verdict: ResearchVerdict;
  onSeedResearch?: (prompt: string) => void;
  onOpenLedger?: () => void;
  compact?: boolean;
}) {
  const meta = HYPOTHESIS_STATUS_META[verdict.outcome] ?? HYPOTHESIS_STATUS_META.inconclusive;
  const Icon = meta.icon;
  return (
    <div className={cn("animate-fadeIn rounded-2xl border p-4 shadow-card", meta.borderCls, meta.bgCls, compact && "rounded-xl p-3")}>
      <div className="flex flex-wrap items-center gap-2">
        <span className={cn("inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[12.5px] font-semibold", meta.badgeCls)}>
          <Icon size={14} />
          {meta.label}
        </span>
        <ConfidenceMeter value={verdict.confidence} outcome={verdict.outcome} />
        {planTitle && <span className="min-w-0 truncate text-[13px] font-medium text-fg">{planTitle}</span>}
        {onOpenLedger && (
          <button
            type="button"
            onClick={onOpenLedger}
            className="ml-auto inline-flex items-center gap-1 rounded-full border border-line bg-panel px-2.5 py-0.5 text-[11.5px] text-muted transition-colors hover:bg-hover hover:text-fg"
          >
            <FlaskConical size={12} />
            查看假设账本
          </button>
        )}
      </div>

      {verdict.lesson_learned && (
        <div className="mt-3 flex items-start gap-2 rounded-xl border border-line/80 bg-panel/90 px-3 py-2.5 text-[13px] leading-6 text-fg">
          <Lightbulb size={15} className="mt-1 shrink-0 text-amber-500" />
          <div className="min-w-0">
            <span className="mr-1.5 text-[11.5px] font-semibold uppercase tracking-wide text-subtle">核心科学教训（已写入账本）</span>
            <div className="mt-0.5">{verdict.lesson_learned}</div>
          </div>
        </div>
      )}

      <div className="mt-3 grid grid-cols-1 gap-3 text-[12.5px] leading-[1.6] sm:grid-cols-2">
        {verdict.evidence.length > 0 && (
          <div className="rounded-xl border border-line/70 bg-panel/60 p-3">
            <div className="mb-1 text-[11.5px] font-semibold text-subtle">定量实证证据</div>
            <ul className="list-disc space-y-1 pl-4 text-fg/90">
              {verdict.evidence.map((e, i) => (
                <li key={i}>{e}</li>
              ))}
            </ul>
          </div>
        )}
        {verdict.counterexamples.length > 0 && (
          <div className="rounded-xl border border-rose-500/20 bg-panel/60 p-3">
            <div className="mb-1 text-[11.5px] font-semibold text-rose-600 dark:text-rose-400">反例与失败边界</div>
            <ul className="list-disc space-y-1 pl-4 text-fg/90">
              {verdict.counterexamples.map((c, i) => (
                <li key={i}>{c}</li>
              ))}
            </ul>
          </div>
        )}
      </div>

      {verdict.confounds.length > 0 && (
        <div className="mt-3 rounded-xl border border-amber-500/25 bg-amber-500/[0.07] px-3 py-2 text-[12.5px] leading-5 text-amber-800 dark:text-amber-200">
          <div className="mb-1 flex items-center gap-1.5 font-semibold">
            <ShieldAlert size={13.5} /> 代码审计发现的混淆或作弊风险
          </div>
          <ul className="list-disc space-y-0.5 pl-4">
            {verdict.confounds.map((c, i) => (
              <li key={i}>{c}</li>
            ))}
          </ul>
        </div>
      )}

      {!compact && verdict.next_hypotheses.length > 0 && (
        <div className="mt-3.5">
          <div className="mb-1.5 text-[11.5px] font-medium text-subtle">
            {onSeedResearch ? "点击直接发起下一轮科研探索：" : "建议的下一步探索假说："}
          </div>
          <div className="flex flex-wrap gap-1.5">
            {verdict.next_hypotheses.map((h, i) =>
              onSeedResearch ? (
                <button
                  key={i}
                  type="button"
                  onClick={() => onSeedResearch(`基于上一轮「${planTitle || "实验"}」的实证教训，设计并验证新假说：${h}`)}
                  className="inline-flex items-center gap-1.5 rounded-full border border-teal-500/30 bg-panel px-3 py-1 text-left text-[12.5px] text-fg shadow-sm transition-colors hover:border-teal-500/60 hover:bg-teal-500/10"
                >
                  <FlaskConical size={12.5} className="shrink-0 text-teal-600 dark:text-teal-400" />
                  <span>{h}</span>
                  <ArrowRight size={12} className="shrink-0 text-subtle" />
                </button>
              ) : (
                <Badge key={i} className="text-[12px]">{h}</Badge>
              ),
            )}
          </div>
        </div>
      )}
    </div>
  );
}
