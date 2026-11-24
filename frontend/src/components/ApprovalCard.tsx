import { useEffect, useRef, useState } from "react";
import { MessageSquarePlus, PauseCircle, Plus, Play, X } from "lucide-react";
import type { ExecutionSpec } from "../lib/types";
import { api } from "../lib/api";
import { RiskList } from "./SpecView";
import { Badge, Button, cn } from "./ui";

interface Props {
  runId: string;
  spec: ExecutionSpec;
  forced: boolean;
  executorLabel: string;
  onResumed: () => void;
}

function AutoTextarea({ value, onChange, placeholder, className }: {
  value: string; onChange: (v: string) => void; placeholder?: string; className?: string;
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

function ListEditor({ title, items, onChange, numbered }: {
  title: string; items: string[]; onChange: (v: string[]) => void; numbered?: boolean;
}) {
  return (
    <div className="pt-2.5">
      <div className="mb-1 px-2 text-[11.5px] font-medium text-subtle">{title}</div>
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

export function ApprovalCard({ runId, spec, forced, executorLabel, onResumed }: Props) {
  const [draft, setDraft] = useState<ExecutionSpec>(spec);
  const [dirty, setDirty] = useState(false);
  const [mode, setMode] = useState<"view" | "revise">("view");
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    setDraft(spec);
    setDirty(false);
  }, [spec]);

  const edit = <K extends keyof ExecutionSpec>(k: K, v: ExecutionSpec[K]) => {
    setDraft((d) => ({ ...d, [k]: v }));
    setDirty(true);
  };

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

  const clean = (xs: string[]) => xs.map((s) => s.trim()).filter(Boolean);

  return (
    <div className="animate-fadeIn rounded-2xl border border-hairline-strong bg-panel p-4 shadow-card">
      <div className="flex items-center gap-2">
        <PauseCircle size={17} className="text-amber-500" />
        <div className="font-display text-[14.5px] font-semibold">执行前请确认规格书</div>
        {forced && <Badge className="bg-amber-500/15 text-amber-700 dark:text-amber-300">强制收敛</Badge>}
        {dirty && <Badge className="bg-indigo-500/15 text-indigo-600 dark:text-indigo-300">已编辑</Badge>}
      </div>
      <p className="mt-1 text-[13px] text-muted">
        批准后交由 <span className="font-mono text-fg">{executorLabel}</span> 执行。点击任意条目即可就地修订。
      </p>

      <div className="mt-3 divide-y divide-[var(--hairline)] rounded-xl border border-hairline bg-soft/35 px-2.5 py-2">
        <div className="pb-2">
          <div className="mb-0.5 px-2 text-[11.5px] font-medium text-subtle">目标</div>
          <AutoTextarea value={draft.goal} onChange={(v) => edit("goal", v)} className="font-medium" />
        </div>
        <div className="py-2">
          <div className="mb-0.5 px-2 text-[11.5px] font-medium text-subtle">交付物格式</div>
          <AutoTextarea value={draft.deliverable_format} onChange={(v) => edit("deliverable_format", v)} />
        </div>
        <div className="py-2">
          <div className="mb-0.5 px-2 text-[11.5px] font-medium text-subtle">背景信息</div>
          <AutoTextarea value={draft.context} onChange={(v) => edit("context", v)} placeholder="（无）" />
        </div>
        <ListEditor title="步骤" items={draft.steps} onChange={(v) => edit("steps", v)} numbered />
        <ListEditor title="约束" items={draft.constraints} onChange={(v) => edit("constraints", v)} />
        <ListEditor title="验收标准" items={draft.acceptance_criteria} onChange={(v) => edit("acceptance_criteria", v)} />
        {draft.unresolved_risks.length > 0 && (
          <div className="pt-2.5">
            <RiskList risks={draft.unresolved_risks} />
          </div>
        )}
      </div>

      {mode === "revise" && (
        <div className="mt-3">
          <AutoTextarea
            value={comment}
            onChange={setComment}
            placeholder="写下你的补充意见，发散者会据此在上一稿基础上修订，再经评审与收敛…"
            className="min-h-[72px]"
          />
        </div>
      )}

      {err && <div className="mt-2 text-sm text-red-500">{err}</div>}

      <div className="mt-3 flex flex-wrap items-center gap-2">
        {mode === "view" ? (
          <>
            <Button
              variant="primary"
              disabled={busy}
              onClick={() =>
                act(() =>
                  api.approve(
                    runId,
                    dirty
                      ? {
                          ...draft,
                          steps: clean(draft.steps),
                          constraints: clean(draft.constraints),
                          acceptance_criteria: clean(draft.acceptance_criteria),
                        }
                      : undefined,
                  ),
                )
              }
            >
              <Play size={14} />
              {dirty ? "按修改后的规格书执行" : "批准执行"}
            </Button>
            <Button variant="outline" disabled={busy} onClick={() => setMode("revise")}>
              <MessageSquarePlus size={14} />
              补充意见重来
            </Button>
            {dirty && (
              <Button variant="ghost" disabled={busy} onClick={() => { setDraft(spec); setDirty(false); }}>
                撤销修改
              </Button>
            )}
          </>
        ) : (
          <>
            <Button variant="primary" disabled={busy || !comment.trim()} onClick={() => act(() => api.revise(runId, comment.trim()))}>
              提交意见，再辩一轮
            </Button>
            <Button variant="ghost" disabled={busy} onClick={() => setMode("view")}>
              返回
            </Button>
          </>
        )}
        <Button variant="ghost" className="ml-auto" disabled={busy} onClick={() => act(() => api.cancel(runId))}>
          取消运行
        </Button>
      </div>
    </div>
  );
}
