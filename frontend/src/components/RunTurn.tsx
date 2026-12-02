import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle, ArrowRightLeft, Check, Compass, Copy, FlaskConical, GitBranch, GitFork,
  MessageSquareQuote, MessageSquareText, Play, RotateCcw, Target,
} from "lucide-react";
import type { ModeSpec, RunConfig, RunEvent, RunRow, RunStatus } from "../lib/types";
import { useRunStream } from "../hooks/useRunStream";
import { fmtCost, fmtDuration, fmtStamp, fmtTokens } from "../lib/format";
import { useWorkbench, type AgentCommand } from "../workbench/WorkbenchContext";
import { fileIcon } from "../workbench/FileTree";
import { ApprovalCard } from "./ApprovalCard";
import { Markdown } from "./Markdown";
import { ExperimentApprovalCard, ResearchVerdictCard } from "./ResearchCards";
import { ChangesCard, QuestionBar } from "./ToolCallView";
import { buildLog, WorkLog } from "./WorkLog";
import { useDialog } from "./DialogProvider";
import { cn, MenuItem, MenuLabel, MenuSeparator, Popover, Tip } from "./ui";

interface Props {
  run: RunRow;
  initialEvents?: RunEvent[];
  modeSpec?: ModeSpec | null;
  onStatus: (runId: string, status: RunStatus) => void;
  onRewind?: (runId: string) => Promise<void>;
  onFork?: (runId: string, opts: { includeRun: boolean; createWorktree?: boolean }) => Promise<void>;
  onTransition?: (mode: RunConfig["mode"], seedText?: string) => void;
  onSeedResearch?: (prompt: string) => void;
  isGitWorkspace?: boolean;
  isLast?: boolean;
  showStamp?: boolean;
}

function RunTurnImpl({ run, initialEvents, modeSpec, onStatus, onRewind, onFork, onTransition, onSeedResearch, isGitWorkspace, isLast, showStamp }: Props) {
  const wb = useWorkbench();
  const dlg = useDialog();
  const { fileChanged, reportCommands, hypothesesChanged, openHypotheses } = wb;

  // 实时事件的副作用：智能体改了文件 → 刷新右侧面板
  const onLive = useCallback(
    (ev: RunEvent) => {
      if (ev.type === "file_changed" || ev.type === "file_reverted") fileChanged(ev.data?.path ?? "");
      else if (ev.type === "done" && Array.isArray(ev.data?.changes) && ev.data.changes.length) fileChanged("");
      else if (ev.type === "hypothesis_saved" || ev.type === "research_verdict") hypothesesChanged();
    },
    [fileChanged, hypothesesChanged],
  );
  const { state, subscribe, markRunning } = useRunStream(run.id, run.status, onLive, initialEvents);
  const [revertedLocal, setRevertedLocal] = useState(false);
  const [rewinding, setRewinding] = useState(false);
  const [forking, setForking] = useState(false);
  const discuss = run.config.mode === "discuss";
  const research = run.config.mode === "research";
  const readOnlyMode = modeSpec ? modeSpec.capabilities.forced_permission === "read_only" : discuss;
  const collab =
    run.config.mode === "collab"
    || run.config.mode === "plan"
    || discuss
    || research
    || (modeSpec ? modeSpec.stages.length > 1 : false);

  useEffect(() => {
    onStatus(run.id, state.status);
  }, [run.id, state.status, onStatus]);

  // 把智能体执行过的命令同步给终端面板
  const commands = useMemo<AgentCommand[]>(
    () =>
      state.steps.flatMap((st) =>
        st.tools
          .filter((t) => t.tool === "run_command")
          .map((t) => ({
            key: `${run.id}-${t.id}`, runId: run.id, command: String(t.args.command ?? t.approval?.command ?? ""),
            output: t.output || (t.status !== "running" ? t.preview ?? "" : ""), exitCode: t.exitCode, status: t.status, ts: t.ts,
          })),
      ),
    [state.steps, run.id],
  );
  useEffect(() => {
    if (commands.length) reportCommands(run.id, commands);
  }, [commands, run.id, reportCommands]);

  const built = useMemo(
    () => buildLog(state, run.final_output ?? "", run.config.mode, modeSpec),
    [state, run.final_output, run.config.mode, modeSpec],
  );
  const statsByPath = useMemo(() => new Map((state.changes ?? []).map((c) => [c.path, c])), [state.changes]);
  const fs = built.finalStep;
  const canRewind = !!onRewind && state.status !== "running";
  const canFork = !!onFork && state.status !== "running";

  const handleRewind = useCallback(async () => {
    if (!onRewind || rewinding) return;
    const ok = await dlg.confirm({
      title: "回退到此轮之前？",
      description: "本轮及之后的所有对话和代码改动都会被撤销，原提问会自动带回输入框。",
      confirmLabel: "确认回退",
      danger: true,
    });
    if (!ok) return;
    setRewinding(true);
    try {
      await onRewind(run.id);
      fileChanged("");
    } finally {
      setRewinding(false);
    }
  }, [dlg, onRewind, rewinding, run.id, fileChanged]);

  const handleFork = useCallback(
    async (opts: { includeRun: boolean; createWorktree?: boolean }) => {
      if (!onFork || forking) return;
      setForking(true);
      try {
        await onFork(run.id, opts);
      } finally {
        setForking(false);
      }
    },
    [onFork, forking, run.id],
  );

  return (
    <div className={cn("group/turn", !isLast && "turn-deferred")}>
      {showStamp && <div className="mb-6 text-center text-[12px] text-subtle">{fmtStamp(run.created_at)}</div>}
      <UserMessage
        run={run}
        onRewind={canRewind ? () => void handleRewind() : undefined}
        rewinding={rewinding}
        onFork={canFork ? (opts) => void handleFork(opts) : undefined}
        forking={forking}
        isGitWorkspace={isGitWorkspace}
      />

      <div className="mt-6 space-y-3.5">
        <WorkLog runId={run.id} state={state} built={built} collab={collab} discuss={discuss} research={research} modeSpec={modeSpec} statsByPath={statsByPath} />

        {state.questions.map((q) => (
          <QuestionBar key={q.id} runId={run.id} q={q} />
        ))}

        {state.status === "awaiting_approval" && state.awaiting && (
          state.awaiting.experimentPlan ? (
            <ExperimentApprovalCard
              runId={run.id}
              plan={state.awaiting.experimentPlan}
              forced={state.awaiting.forced}
              executorLabel={run.config.engine === "codex" ? `Codex（${run.config.lineup.executor.model}）` : run.config.lineup.executor.model}
              onResumed={() => {
                markRunning();
                subscribe();
              }}
            />
          ) : state.awaiting.spec ? (
            <ApprovalCard
              runId={run.id}
              spec={state.awaiting.spec}
              forced={state.awaiting.forced}
              executorLabel={run.config.engine === "codex" ? `Codex（${run.config.lineup.executor.model}）` : run.config.lineup.executor.model}
              onResumed={() => {
                markRunning();
                subscribe();
              }}
            />
          ) : null
        )}

        {state.researchVerdict && (
          <ResearchVerdictCard
            planTitle={state.researchVerdict.planTitle}
            verdict={state.researchVerdict.verdict}
            onOpenLedger={openHypotheses}
            onSeedResearch={onSeedResearch}
          />
        )}

        {research && !state.researchVerdict && state.savedHypothesis && state.status === "completed" && (
          <div className="flex flex-wrap items-center gap-2 rounded-xl border border-teal-500/25 bg-teal-500/[0.06] px-3.5 py-2 text-[12.5px] text-teal-800 dark:text-teal-200">
            <FlaskConical size={14} className="shrink-0" />
            <span className="min-w-0 flex-1">
              假说「<strong>{state.savedHypothesis.title}</strong>」已写入假设账本（状态：待检验）。
            </span>
            <button
              type="button"
              onClick={openHypotheses}
              className="rounded-full border border-teal-500/30 bg-panel px-2.5 py-0.5 text-[11.5px] font-medium text-fg hover:bg-hover"
            >
              打开假设账本
            </button>
          </div>
        )}

        {state.engineHandoff && (
          <div className="inline-flex items-center gap-1.5 rounded-lg border border-accent/25 bg-accent/[0.06] px-2.5 py-1 text-[11.5px] text-muted">
            <ArrowRightLeft size={12} className="shrink-0 text-accent" />
            <span>
              已自动完成跨引擎便携上下文交接：<code className="font-mono text-fg">{state.engineHandoff.fromEngine}</code> →{" "}
              <code className="font-mono text-fg">{state.engineHandoff.toEngine}</code>（带入 {state.engineHandoff.turns} 轮摘要）
            </span>
          </div>
        )}

        {state.goalProgress.length > 0 && (
          <div className="space-y-1 rounded-xl border border-indigo-500/25 bg-indigo-500/[0.05] px-3 py-2 text-[12px]">
            <div className="flex items-center gap-1.5 font-medium text-indigo-700 dark:text-indigo-300">
              <Target size={13} className="shrink-0" />
              <span>持续目标（/goal）：{state.goalProgress[state.goalProgress.length - 1].goal}</span>
            </div>
            <div className="space-y-0.5 text-[11.5px] text-muted">
              {state.goalProgress.slice(-4).map((g, idx) => (
                <div key={`${g.iteration}-${idx}`} className="flex items-center gap-1.5">
                  <span className="font-mono text-subtle">#{g.iteration}/{g.maxIterations}</span>
                  <span>
                    {g.status === "met" ? "已达成" : g.status === "continuing" ? "未达成，继续推进" : g.status === "max_reached" ? "达到最大轮次" : "执行中"}
                  </span>
                  {g.reason && <span className="truncate text-subtle">— {g.reason}</span>}
                </div>
              ))}
            </div>
          </div>
        )}

        {built.answer.trim() && (
          <CitableMarkdown
            text={built.answer}
            streaming={built.answerStreaming}
            onCite={(snippet) => {
              wb.addContextChip({
                kind: "quote",
                label: `引用「${snippet.slice(0, 18)}${snippet.length > 18 ? "…" : ""}」`,
                content: `> ${snippet.replace(/\n/g, "\n> ")}`,
              });
              wb.toast("已将选中文本引用到输入框");
            }}
          />
        )}

        {discuss && isLast && state.status === "completed" && onTransition && (
          <div className="flex flex-wrap items-center gap-2 rounded-xl border border-line/80 bg-soft/45 px-3 py-2 text-[12.5px]">
            <span className="text-subtle">讨论已收敛（未执行写操作），接下来：</span>
            <button
              type="button"
              onClick={() => onTransition("discuss", "")}
              className="inline-flex items-center gap-1 rounded-full border border-line bg-panel px-2.5 py-1 text-fg transition-colors hover:bg-hover"
            >
              <MessageSquareText size={12.5} />
              继续深入讨论
            </button>
            <button
              type="button"
              onClick={() => onTransition("plan", "基于上面讨论达成的共识，制定可执行计划并准备落地：")}
              className="inline-flex items-center gap-1 rounded-full border border-indigo-500/30 bg-indigo-500/10 px-2.5 py-1 text-indigo-700 transition-colors hover:bg-indigo-500/15 dark:text-indigo-300"
            >
              <Compass size={12.5} />
              转入规划执行
            </button>
            <button
              type="button"
              onClick={() => onTransition("direct", "按上面讨论确定的方案开始落地实现：")}
              className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 text-emerald-700 transition-colors hover:bg-emerald-500/15 dark:text-emerald-300"
            >
              <Play size={12.5} />
              直接落地执行
            </button>
            {onSeedResearch && (
              <button
                type="button"
                onClick={() => onSeedResearch("基于上面讨论提炼一个核心可证伪假说，并设计公平对照实验进行实证检验：")}
                className="inline-flex items-center gap-1 rounded-full border border-teal-500/30 bg-teal-500/10 px-2.5 py-1 text-teal-700 transition-colors hover:bg-teal-500/15 dark:text-teal-300"
              >
                <FlaskConical size={12.5} />
                转入科研实证
              </button>
            )}
          </div>
        )}

        {state.changes && state.changes.length > 0 && (
          <ChangesCard runId={run.id} changes={state.changes} reverted={state.reverted || revertedLocal} onReverted={() => setRevertedLocal(true)} />
        )}

        {(state.error || state.budget) && (
          <div className="flex items-start gap-2 rounded-xl border border-red-500/25 bg-red-500/[0.06] px-3.5 py-2.5 text-[13px] leading-6 text-red-700 dark:text-red-300">
            <AlertCircle size={15} className="mt-[5px] shrink-0" />
            <div className="min-w-0 break-words">
              {state.budget
                ? `已达到单次预算上限 ${fmtCost(state.budget.limit)}（已花费 ${fmtCost(state.budget.spent)}），运行已停止。`
                : state.error}
            </div>
          </div>
        )}

        {state.status === "cancelled" && built.items.length === 0 && <div className="text-[12.5px] text-subtle">已停止</div>}

        {state.status !== "running" && (
          <TurnFooter
            text={built.answer}
            visible={!!isLast}
            model={fs ? fs.picked ?? fs.actualModel ?? fs.model : null}
            engine={run.config.engine}
            collab={collab && !readOnlyMode}
            cost={state.totals?.cost_usd ?? null}
            costUnknown={!!state.totals?.cost_unknown}
            tokens={state.totals?.tokens ?? null}
            ms={state.totals?.active_ms ?? null}
            onRewind={canRewind ? () => void handleRewind() : undefined}
            rewinding={rewinding}
            onFork={canFork ? (opts) => void handleFork(opts) : undefined}
            forking={forking}
            isGitWorkspace={isGitWorkspace}
          />
        )}
      </div>
    </div>
  );
}

export const RunTurn = memo(RunTurnImpl);

function ForkMenu({
  onFork,
  forking,
  isGitWorkspace,
  align = "left",
  side = "bottom",
  label,
}: {
  onFork: (opts: { includeRun: boolean; createWorktree?: boolean }) => void;
  forking?: boolean;
  isGitWorkspace?: boolean;
  align?: "left" | "right";
  side?: "top" | "bottom";
  label?: string;
}) {
  return (
    <Popover
      align={align}
      side={side}
      className="w-[248px] p-1"
      trigger={({ toggle, open }) => (
        <span className="group/tip relative inline-flex">
          <button
            type="button"
            aria-label="创建分支会话"
            disabled={forking}
            onClick={toggle}
            className={cn(
              "inline-flex items-center gap-1 rounded-md p-1.5 text-subtle transition-colors hover:bg-hover hover:text-fg disabled:opacity-40",
              label && "px-2 py-1 text-[11.5px]",
              open && "bg-hover text-fg",
            )}
          >
            <GitFork size={13.5} />
            {label && <span>{label}</span>}
          </button>
          {!open && <Tip side={side === "top" ? "top" : "bottom"} align={align}>从此轮创建分支会话</Tip>}
        </span>
      )}
    >
      {(close) => (
        <>
          <MenuLabel>分支会话（保留原会话）</MenuLabel>
          <MenuItem
            icon={GitFork}
            label="保留本轮并分支"
            desc="复制截至本轮的上下文到新分支继续对话"
            onClick={() => {
              close();
              onFork({ includeRun: true });
            }}
          />
          <MenuItem
            icon={RotateCcw}
            label="从本轮重新分支"
            desc="复制本轮之前的上下文，把此条提问带入新分支改写"
            onClick={() => {
              close();
              onFork({ includeRun: false });
            }}
          />
          {isGitWorkspace && (
            <>
              <MenuSeparator />
              <MenuItem
                icon={GitBranch}
                iconClass="text-accent"
                label="分支 + 独立 Git Worktree"
                desc="复制上下文并在新隔离目录与分支上并行修改代码"
                onClick={() => {
                  close();
                  onFork({ includeRun: true, createWorktree: true });
                }}
              />
            </>
          )}
        </>
      )}
    </Popover>
  );
}

function UserMessage({
  run,
  onRewind,
  rewinding,
  onFork,
  forking,
  isGitWorkspace,
}: {
  run: RunRow;
  onRewind?: () => void;
  rewinding?: boolean;
  onFork?: (opts: { includeRun: boolean; createWorktree?: boolean }) => void;
  forking?: boolean;
  isGitWorkspace?: boolean;
}) {
  const wb = useWorkbench();
  const [copied, setCopied] = useState(false);
  const attachments = run.attachments ?? [];
  const extra = attachments.filter((a) => !run.message.includes(`@${a}`));
  const parts = run.message.split(/(@[^\s@]+)/g);
  return (
    <div className="group/user flex flex-col items-end">
      <div className="max-w-[82%] whitespace-pre-wrap break-words rounded-[18px] border border-hairline bg-soft/85 px-4 py-2.5 text-[14.5px] leading-[1.7] shadow-pill">
        {parts.map((p, i) => {
          const path = p.startsWith("@") ? p.slice(1) : null;
          if (path && attachments.includes(path)) {
            return (
              <button key={i} type="button" onClick={() => wb.openFile(path)} className="font-medium text-accent hover:underline" title={`打开 ${path}`}>
                {p}
              </button>
            );
          }
          return <span key={i}>{p}</span>;
        })}
      </div>
      {extra.length > 0 && (
        <div className="mt-1.5 flex max-w-[82%] flex-wrap justify-end gap-1">
          {extra.map((a) => {
            const Icon = fileIcon(a);
            return (
              <button
                key={a}
                type="button"
                title={`打开 ${a}`}
                onClick={() => wb.openFile(a)}
                className="inline-flex max-w-[260px] items-center gap-1 rounded-md border border-line bg-panel px-1.5 py-0.5 text-[11.5px] text-muted hover:bg-hover hover:text-fg"
              >
                <Icon size={11} className="shrink-0" />
                <span className="truncate font-mono">{a}</span>
              </button>
            );
          })}
        </div>
      )}
      <div className="mt-1 flex h-7 items-center gap-0.5 opacity-0 transition-opacity group-hover/user:opacity-100 group-focus-within/user:opacity-100">
        <span className="group/tip relative inline-flex">
          <button
            type="button"
            aria-label="复制"
            onClick={() => {
              void navigator.clipboard?.writeText(run.message).then(() => {
                setCopied(true);
                window.setTimeout(() => setCopied(false), 1500);
              });
            }}
            className="rounded-md p-1.5 text-subtle hover:bg-hover hover:text-fg"
          >
            {copied ? <Check size={14} /> : <Copy size={14} />}
          </button>
          <Tip>复制</Tip>
        </span>
        {onRewind && (
          <span className="group/tip relative inline-flex">
            <button
              type="button"
              aria-label="回退并编辑"
              disabled={rewinding}
              onClick={onRewind}
              className="rounded-md p-1.5 text-subtle hover:bg-hover hover:text-fg disabled:opacity-40"
            >
              <RotateCcw size={13.5} />
            </button>
            <Tip>回退到此条之前并编辑（含代码）</Tip>
          </span>
        )}
        {onFork && <ForkMenu onFork={onFork} forking={forking} isGitWorkspace={isGitWorkspace} align="right" />}
      </div>
    </div>
  );
}

function TurnFooter({
  text, visible, model, engine, collab, cost, costUnknown, tokens, ms,
  onRewind, rewinding, onFork, forking, isGitWorkspace,
}: {
  text: string; visible: boolean; model: string | null; engine: string; collab: boolean;
  cost: number | null; costUnknown: boolean; tokens: number | null; ms: number | null;
  onRewind?: () => void; rewinding?: boolean;
  onFork?: (opts: { includeRun: boolean; createWorktree?: boolean }) => void; forking?: boolean;
  isGitWorkspace?: boolean;
}) {
  const [copied, setCopied] = useState(false);
  const engineTag = engine === "codex" ? "Codex · " : engine === "claude" ? "Claude Code · " : engine === "acp" ? "ACP · " : "";
  const bits = [
    model && `${collab ? "执行：" : ""}${engineTag}${model}`,
    cost != null && `${fmtCost(cost)}${costUnknown ? "+" : ""}`,
    tokens != null && `${fmtTokens(tokens)} tokens`,
    ms != null && fmtDuration(ms),
  ].filter(Boolean);
  return (
    <div
      className={cn(
        "-ml-1.5 flex flex-wrap items-center gap-1 text-[12px] text-subtle transition-opacity",
        visible ? "opacity-100" : "opacity-65 group-hover/turn:opacity-100",
      )}
    >
      {text.trim() && (
        <span className="group/tip relative inline-flex">
          <button
            type="button"
            aria-label="复制回答"
            onClick={() => {
              void navigator.clipboard?.writeText(text).then(() => {
                setCopied(true);
                window.setTimeout(() => setCopied(false), 1500);
              });
            }}
            className="rounded-md p-1.5 hover:bg-hover hover:text-fg"
          >
            {copied ? <Check size={14} /> : <Copy size={14} />}
          </button>
          <Tip side="bottom" align="left">复制回答</Tip>
        </span>
      )}
      {onRewind && (
        <span className="group/tip relative inline-flex">
          <button
            type="button"
            aria-label="回退到此轮之前"
            disabled={rewinding}
            onClick={onRewind}
            className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11.5px] hover:bg-hover hover:text-fg disabled:opacity-40"
          >
            <RotateCcw size={13} />
            <span>回退</span>
          </button>
          <Tip side="bottom" align="left">回退到此轮之前并带回原提问（含代码撤销）</Tip>
        </span>
      )}
      {onFork && <ForkMenu onFork={onFork} forking={forking} isGitWorkspace={isGitWorkspace} align="left" label="分支" />}
      <span className="truncate tabular-nums" title={costUnknown ? "部分模型价格未知，成本可能偏低" : undefined}>
        {bits.join(" · ")}
      </span>
    </div>
  );
}

/** 支持选中任意助手回复片段后浮现「引用到输入框」按钮（借鉴 T3 Code Cite in composer） */
function CitableMarkdown({
  text,
  streaming,
  onCite,
}: {
  text: string;
  streaming?: boolean;
  onCite: (snippet: string) => void;
}) {
  const boxRef = useRef<HTMLDivElement>(null);
  const [sel, setSel] = useState<{ text: string; top: number; left: number } | null>(null);

  const checkSelection = useCallback(() => {
    const root = boxRef.current;
    const s = window.getSelection();
    if (!root || !s || s.isCollapsed || s.rangeCount === 0) {
      setSel(null);
      return;
    }
    const str = s.toString().trim();
    if (str.length < 3 || str.length > 4000) {
      setSel(null);
      return;
    }
    const range = s.getRangeAt(0);
    if (!root.contains(range.commonAncestorContainer)) {
      setSel(null);
      return;
    }
    const r = range.getBoundingClientRect();
    const pr = root.getBoundingClientRect();
    setSel({
      text: str,
      top: Math.max(0, r.top - pr.top - 34),
      left: Math.min(Math.max(0, r.left - pr.left), Math.max(0, pr.width - 130)),
    });
  }, []);

  useEffect(() => {
    const onClear = () => {
      const s = window.getSelection();
      if (!s || s.isCollapsed) setSel(null);
    };
    document.addEventListener("selectionchange", onClear);
    return () => document.removeEventListener("selectionchange", onClear);
  }, []);

  return (
    <div ref={boxRef} className="relative" onMouseUp={checkSelection}>
      {sel && (
        <button
          type="button"
          onMouseDown={(e) => {
            e.preventDefault();
            onCite(sel.text);
            setSel(null);
            window.getSelection()?.removeAllRanges();
          }}
          style={{ top: sel.top, left: sel.left }}
          className="absolute z-30 inline-flex items-center gap-1 rounded-full border border-hairline-strong bg-panel px-2.5 py-1 text-[11.5px] font-medium text-fg shadow-pop transition-transform hover:bg-hover active:scale-95"
        >
          <MessageSquareQuote size={12} className="text-accent" />
          引用到输入框
        </button>
      )}
      <Markdown text={text} streaming={streaming} />
    </div>
  );
}
