import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ChevronRight,
  FlaskConical,
  Lightbulb,
  Plus,
  RefreshCw,
  ShieldAlert,
  Trash2,
  X,
} from "lucide-react";
import { api } from "../lib/api";
import { relTime } from "../lib/format";
import type { HypothesisItem, HypothesisStatus } from "../lib/types";
import { HYPOTHESIS_STATUS_META } from "../components/ResearchCards";
import { Badge, Button, cn } from "../components/ui";
import { useDialog } from "../components/DialogProvider";
import { useWorkbench } from "./WorkbenchContext";

const STATUS_ORDER: HypothesisStatus[] = ["falsified", "supported", "inconclusive", "proposed"];

export function HypothesesPanel({ active = true }: { active?: boolean }) {
  const wb = useWorkbench();
  const dlg = useDialog();
  const [items, setItems] = useState<HypothesisItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [filter, setFilter] = useState<"all" | HypothesisStatus>("all");
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [adding, setAdding] = useState(false);
  const [saving, setSaving] = useState(false);

  // 手动登记表单
  const [title, setTitle] = useState("");
  const [claim, setClaim] = useState("");
  const [prediction, setPrediction] = useState("");
  const [baseline, setBaseline] = useState("");
  const [criteria, setCriteria] = useState("");
  const [status, setStatus] = useState<HypothesisStatus>("proposed");

  const wsId = wb.workspace?.id ?? null;
  const convId = wb.conversationId;
  const hasScope = !!(wsId || convId);
  const scopeLabel = wb.workspace ? `工作区 · ${wb.workspace.name}` : convId ? "当前会话" : "未选择作用域";

  const load = useCallback(async () => {
    if (!wsId && !convId) {
      setItems([]);
      return;
    }
    setLoading(true);
    setErr(null);
    try {
      const res = await api.hypotheses({ workspace: wsId, conversationId: convId, limit: 100 });
      setItems(res.hypotheses);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [wsId, convId]);

  useEffect(() => {
    if (!active) return;
    void load();
  }, [active, load, wb.hypothesesVersion]);

  const counts = useMemo(() => {
    const c: Record<HypothesisStatus, number> = { supported: 0, falsified: 0, inconclusive: 0, proposed: 0 };
    for (const it of items) c[it.status] = (c[it.status] ?? 0) + 1;
    return c;
  }, [items]);

  const visible = useMemo(
    () => (filter === "all" ? items : items.filter((it) => it.status === filter)),
    [items, filter],
  );

  const submitAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim() || !claim.trim() || !hasScope) return;
    setSaving(true);
    try {
      await api.createHypothesis({
        workspace: wsId,
        conversation_id: convId ?? "",
        title: title.trim(),
        claim: claim.trim(),
        prediction: prediction.trim(),
        baseline: baseline.trim(),
        falsification_criteria: criteria
          .split(/\r?\n/)
          .map((s) => s.trim())
          .filter(Boolean),
        status,
      });
      setTitle("");
      setClaim("");
      setPrediction("");
      setBaseline("");
      setCriteria("");
      setStatus("proposed");
      setAdding(false);
      wb.toast("已将假说登记至假设账本");
      await load();
    } catch (e2) {
      wb.toast(e2 instanceof Error ? e2.message : String(e2));
    } finally {
      setSaving(false);
    }
  };

  const changeStatus = async (item: HypothesisItem, nextStatus: HypothesisStatus) => {
    if (item.status === nextStatus) return;
    try {
      const res = await api.updateHypothesis(item.id, { status: nextStatus });
      setItems((prev) => prev.map((x) => (x.id === item.id ? res.hypothesis : x)));
    } catch (e) {
      wb.toast(e instanceof Error ? e.message : String(e));
    }
  };

  const removeItem = async (item: HypothesisItem) => {
    const ok = await dlg.confirm({
      title: `删除假设记录「${item.title}」？`,
      description: "删除后将无法在假设账本中查看此条记录。",
      confirmLabel: "确认删除",
      danger: true,
    });
    if (!ok) return;
    try {
      await api.deleteHypothesis(item.id);
      setItems((prev) => prev.filter((x) => x.id !== item.id));
      wb.toast("已删除假设记录");
    } catch (e) {
      wb.toast(e instanceof Error ? e.message : String(e));
    }
  };

  const seedForItem = (item: HypothesisItem) => {
    let prompt: string;
    if (item.status === "falsified") {
      prompt = `吸收已证伪假说「${item.title}」的教训${item.lesson_learned ? `（${item.lesson_learned}）` : ""}，不要重复这条死路，请提出一个更本质的替代机制假说并设计最小对照实验验证：`;
    } else if (item.status === "supported") {
      prompt = `尝试从极端边界条件、分布外泛化或更强基线角度红队证伪已获支持的假说「${item.title}」：\n原假说：${item.claim}`;
    } else {
      prompt = `针对假设账本中的假说「${item.title}」，补全公平基线与明确证伪死刑线并开展最小实证检验：\n核心假说：${item.claim}${item.baseline ? `\n原基线：${item.baseline}` : ""}`;
    }
    wb.seedResearch(prompt);
  };

  return (
    <div className="flex h-full flex-col">
      <div className="border-b border-line px-3 py-2.5">
        <div className="flex items-start justify-between gap-2">
          <div className="flex min-w-0 flex-1 items-start gap-2 pt-0.5">
            <FlaskConical size={15} className="mt-0.5 shrink-0 text-teal-600 dark:text-teal-400" />
            <div className="hyp-header-meta flex min-w-0 flex-1">
              <span className="shrink-0 whitespace-nowrap text-[13px] font-semibold leading-5">科研假设账本</span>
              <span className="min-w-0 max-w-full truncate text-[11.5px] leading-5 text-subtle" title={scopeLabel}>
                {scopeLabel}
              </span>
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-1">
            <button
              type="button"
              title="刷新账本"
              onClick={() => void load()}
              className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-subtle hover:bg-hover hover:text-fg"
            >
              <RefreshCw size={13.5} className={cn(loading && "animate-spin")} />
            </button>
            {hasScope && (
              <Button size="sm" variant={adding ? "secondary" : "primary"} onClick={() => setAdding((v) => !v)}>
                {adding ? <X size={12.5} /> : <Plus size={12.5} />}
                {adding ? "收起" : "登记假说"}
              </Button>
            )}
          </div>
        </div>

        <div className="mt-2 flex flex-wrap items-center gap-1">
          <FilterChip active={filter === "all"} onClick={() => setFilter("all")} label={`全部 ${items.length}`} />
          {STATUS_ORDER.map((st) => {
            const meta = HYPOTHESIS_STATUS_META[st];
            return (
              <FilterChip
                key={st}
                active={filter === st}
                onClick={() => setFilter(st)}
                label={`${meta.short} ${counts[st]}`}
                badgeCls={counts[st] > 0 ? meta.badgeCls : undefined}
              />
            );
          })}
        </div>
      </div>

      {adding && (
        <form onSubmit={(e) => void submitAdd(e)} className="space-y-2 border-b border-line bg-soft/45 p-3 text-[12.5px]">
          <div className="font-medium text-fg">手动登记新假说（后续科研探索会自动注入记忆）</div>
          <input
            required
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="假说标题（如：预测误差门控提升小样本泛化）"
            className="w-full rounded-lg border border-line bg-panel px-2.5 py-1.5 outline-none focus:border-fg/30"
          />
          <textarea
            required
            rows={2}
            value={claim}
            onChange={(e) => setClaim(e.target.value)}
            placeholder="核心机制假说陈述…"
            className="w-full resize-none rounded-lg border border-line bg-panel px-2.5 py-1.5 outline-none focus:border-fg/30"
          />
          <div className="hyp-form-grid grid gap-2">
            <input
              value={prediction}
              onChange={(e) => setPrediction(e.target.value)}
              placeholder="量化预测（可选）"
              className="rounded-lg border border-line bg-panel px-2.5 py-1.5 outline-none focus:border-fg/30"
            />
            <input
              value={baseline}
              onChange={(e) => setBaseline(e.target.value)}
              placeholder="公平对照基线（可选）"
              className="rounded-lg border border-line bg-panel px-2.5 py-1.5 outline-none focus:border-fg/30"
            />
          </div>
          <textarea
            rows={2}
            value={criteria}
            onChange={(e) => setCriteria(e.target.value)}
            placeholder="证伪死刑线（每行一条，可选）"
            className="w-full resize-none rounded-lg border border-line bg-panel px-2.5 py-1.5 outline-none focus:border-fg/30"
          />
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1">
              {STATUS_ORDER.map((st) => (
                <button
                  key={st}
                  type="button"
                  onClick={() => setStatus(st)}
                  className={cn(
                    "shrink-0 whitespace-nowrap rounded-md border px-2 py-0.5 text-[11.5px]",
                    status === st ? "border-fg/40 bg-panel font-medium text-fg" : "border-line text-subtle hover:text-fg",
                  )}
                >
                  {HYPOTHESIS_STATUS_META[st].short}
                </button>
              ))}
            </div>
            <Button type="submit" size="sm" variant="primary" disabled={saving || !title.trim() || !claim.trim()}>
              保存记录
            </Button>
          </div>
        </form>
      )}

      <div className="min-h-0 flex-1 overflow-y-auto p-3">
        {err && (
          <div className="mb-3 rounded-xl border border-red-500/25 bg-red-500/[0.06] px-3 py-2 text-[12.5px] text-red-600 dark:text-red-400">
            {err}
          </div>
        )}
        {!hasScope ? (
          <EmptyState text="先打开一个会话或选择项目工作区，科研探索产出的假说与实证裁决会自动沉淀在这里。" />
        ) : visible.length === 0 ? (
          <EmptyState
            text={
              items.length === 0
                ? "当前作用域还没有假说记录。切换到「科研探索」模式发起一轮实验，系统会自动沉淀已证伪死路、实证证据与科学教训。"
                : "当前筛选条件下没有匹配的假说记录。"
            }
          />
        ) : (
          <div className="space-y-2.5">
            {visible.map((item) => {
              const meta = HYPOTHESIS_STATUS_META[item.status] ?? HYPOTHESIS_STATUS_META.proposed;
              const Icon = meta.icon;
              const open = !!expanded[item.id];
              return (
                <div
                  key={item.id}
                  className={cn("rounded-xl border bg-panel/80 transition-colors", meta.borderCls)}
                >
                  <div
                    onClick={() => setExpanded((m) => ({ ...m, [item.id]: !m[item.id] }))}
                    className="cursor-pointer p-3"
                  >
                    <div className="flex items-start gap-2">
                      <span className={cn("mt-0.5 inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold", meta.badgeCls)}>
                        <Icon size={11.5} />
                        {meta.short}
                      </span>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5">
                          <span className="truncate text-[13px] font-semibold text-fg">{item.title}</span>
                          {item.confidence > 0 && (
                            <Badge className="shrink-0 font-mono text-[10.5px]">{item.confidence}/10</Badge>
                          )}
                        </div>
                        <p className="mt-1 line-clamp-2 text-[12.5px] leading-[1.55] text-muted">{item.claim}</p>
                      </div>
                      <div className="flex shrink-0 items-center gap-1 text-[11px] text-subtle">
                        <span>{relTime(item.updated_at)}</span>
                        <ChevronRight size={13} className={cn("transition-transform", open && "rotate-90")} />
                      </div>
                    </div>
                    {item.lesson_learned && (
                      <div className="mt-2 flex items-start gap-1.5 rounded-lg bg-soft/75 px-2.5 py-1.5 text-[12px] leading-[1.5] text-fg/85">
                        <Lightbulb size={13} className="mt-[3px] shrink-0 text-amber-500" />
                        <span className={cn(!open && "line-clamp-2")}>{item.lesson_learned}</span>
                      </div>
                    )}
                  </div>

                  {open && (
                    <div className="space-y-2.5 border-t border-line/70 px-3 pb-3 pt-2.5 text-[12px] leading-[1.6]">
                      {item.prediction && (
                        <div>
                          <span className="font-medium text-subtle">量化预测：</span>
                          <span className="text-fg/90">{item.prediction}</span>
                        </div>
                      )}
                      {item.baseline && (
                        <div>
                          <span className="font-medium text-subtle">公平基线：</span>
                          <span className="text-fg/90">{item.baseline}</span>
                        </div>
                      )}
                      {item.falsification_criteria.length > 0 && (
                        <div>
                          <div className="font-medium text-rose-600 dark:text-rose-400">证伪死刑线</div>
                          <ul className="mt-0.5 list-disc space-y-0.5 pl-4 text-fg/85">
                            {item.falsification_criteria.map((c, i) => (
                              <li key={i}>{c}</li>
                            ))}
                          </ul>
                        </div>
                      )}
                      {item.evidence.length > 0 && (
                        <div>
                          <div className="font-medium text-emerald-700 dark:text-emerald-400">实证证据</div>
                          <ul className="mt-0.5 list-disc space-y-0.5 pl-4 text-fg/85">
                            {item.evidence.map((e, i) => (
                              <li key={i}>{e}</li>
                            ))}
                          </ul>
                        </div>
                      )}
                      {item.counterexamples.length > 0 && (
                        <div>
                          <div className="font-medium text-rose-600 dark:text-rose-400">反例与失败边界</div>
                          <ul className="mt-0.5 list-disc space-y-0.5 pl-4 text-fg/85">
                            {item.counterexamples.map((c, i) => (
                              <li key={i}>{c}</li>
                            ))}
                          </ul>
                        </div>
                      )}
                      {item.confounds.length > 0 && (
                        <div className="rounded-lg border border-amber-500/25 bg-amber-500/[0.06] px-2.5 py-1.5 text-amber-800 dark:text-amber-200">
                          <div className="flex items-center gap-1 font-medium">
                            <ShieldAlert size={12.5} /> 代码审计发现的混淆
                          </div>
                          <ul className="mt-0.5 list-disc space-y-0.5 pl-4">
                            {item.confounds.map((c, i) => (
                              <li key={i}>{c}</li>
                            ))}
                          </ul>
                        </div>
                      )}

                      <div className="flex flex-wrap items-center gap-1.5 border-t border-line/60 pt-2">
                        <span className="text-[11px] text-subtle">标记状态：</span>
                        {STATUS_ORDER.map((st) => (
                          <button
                            key={st}
                            type="button"
                            onClick={() => void changeStatus(item, st)}
                            className={cn(
                              "rounded-md border px-1.5 py-0.5 text-[11px] transition-colors",
                              item.status === st
                                ? "border-fg/35 bg-hover font-medium text-fg"
                                : "border-line text-subtle hover:bg-hover hover:text-fg",
                            )}
                          >
                            {HYPOTHESIS_STATUS_META[st].short}
                          </button>
                        ))}
                      </div>

                      <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                        <Button size="sm" variant="secondary" onClick={() => seedForItem(item)}>
                          <FlaskConical size={12.5} className="text-teal-600 dark:text-teal-400" />
                          发起深挖 / 证伪
                        </Button>
                        <button
                          type="button"
                          title="删除记录"
                          onClick={() => void removeItem(item)}
                          className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-md px-2 py-1 text-[11.5px] text-subtle hover:bg-red-500/10 hover:text-red-600 dark:hover:text-red-400"
                        >
                          <Trash2 size={12.5} />
                          删除
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}

function FilterChip({
  active,
  label,
  badgeCls,
  onClick,
}: {
  active: boolean;
  label: string;
  badgeCls?: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "shrink-0 whitespace-nowrap rounded-full px-2 py-0.5 text-[11.5px] transition-colors",
        active
          ? "bg-fg font-medium text-bg"
          : badgeCls
            ? cn(badgeCls, "opacity-85 hover:opacity-100")
            : "bg-soft text-muted hover:bg-hover hover:text-fg",
      )}
    >
      {label}
    </button>
  );
}

function EmptyState({ text }: { text: string }) {
  return (
    <div className="flex h-full min-h-[220px] flex-col items-center justify-center gap-2.5 p-6 text-center text-[12.5px] leading-6 text-subtle">
      <FlaskConical size={28} className="text-line" />
      <p className="max-w-[300px]">{text}</p>
    </div>
  );
}
