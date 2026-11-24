import { useState } from "react";
import {
  AlertTriangle, Ban, Check, ChevronRight, CircleAlert, Cpu, FileMinus2, FilePen, FilePlus2, FileSearch, FileText,
  FolderSearch, FolderTree, Globe, HelpCircle, Info, ListChecks, Loader2, MoveRight, Send, ShieldQuestion,
  SquareTerminal, Telescope, Undo2, Wrench, type LucideIcon,
} from "lucide-react";
import { api } from "../lib/api";
import type { ChangeSummary, QuestionPrompt, ToolCall } from "../lib/runReducer";
import { useWorkbench } from "../workbench/WorkbenchContext";
import { stripAnsi } from "../workbench/TerminalPanel";
import { useDialog } from "./DialogProvider";
import { Button, cn, Collapse, Ring } from "./ui";

const TOOLS: Record<string, { verb: string; doing: string; icon: LucideIcon }> = {
  read_file: { verb: "读取", doing: "正在读取", icon: FileText },
  list_dir: { verb: "列出", doing: "正在列出", icon: FolderTree },
  search_files: { verb: "搜索", doing: "正在搜索", icon: FileSearch },
  glob_files: { verb: "匹配文件", doing: "正在匹配文件", icon: FolderSearch },
  write_file: { verb: "写入", doing: "正在写入", icon: FilePlus2 },
  edit_file: { verb: "编辑", doing: "正在编辑", icon: FilePen },
  delete_file: { verb: "删除", doing: "正在删除", icon: FileMinus2 },
  move_file: { verb: "移动", doing: "正在移动", icon: MoveRight },
  run_command: { verb: "运行", doing: "正在运行", icon: SquareTerminal },
  delegate: { verb: "派生子智能体", doing: "子智能体执行中", icon: Cpu },
  ask_user: { verb: "向你提问", doing: "等待你的回答", icon: HelpCircle },
  web_search: { verb: "搜索网页", doing: "正在搜索网页", icon: Globe },
  web_fetch: { verb: "读取网页", doing: "正在读取网页", icon: Globe },
  plan: { verb: "更新计划", doing: "正在更新计划", icon: ListChecks },
  todo_list: { verb: "更新计划", doing: "正在更新计划", icon: ListChecks },
};

export const EXPLORE_TOOLS = new Set(["read_file", "list_dir", "search_files", "glob_files"]);

export function toolVerb(t: ToolCall): string {
  const m = TOOLS[t.tool];
  if (!m) return t.status === "running" ? `正在调用 ${t.tool}` : `调用 ${t.tool}`;
  return t.status === "running" ? m.doing : m.verb;
}

function toolTarget(t: ToolCall): string {
  if (t.tool === "run_command") return String(t.args.command ?? t.approval?.command ?? "");
  if (t.tool === "search_files" || t.tool === "glob_files") return String(t.args.pattern ?? t.args.query ?? "");
  if (t.tool === "move_file") return `${String(t.args.src ?? "")} → ${String(t.args.dst ?? "")}`;
  if (t.tool === "delegate") return String(t.args.task ?? "");
  if (t.tool === "ask_user") return String(t.args.question ?? "");
  if (t.tool.startsWith("web")) return String(t.args.query ?? t.args.url ?? "");
  const p = String(t.path ?? t.args.path ?? "");
  if (t.tool === "list_dir") return p === "." || p === "" ? "./" : `${p.replace(/\/$/, "")}/`;
  return p;
}

/** 正在进行的活动的一句话描述（用于工作记录标题） */
export function describeTool(t: ToolCall): string {
  const target = toolTarget(t);
  const short = target.length > 48 ? `${target.slice(0, 46)}…` : target;
  if (t.status === "awaiting_approval") return "等待你批准命令";
  return short ? `${toolVerb(t)} ${short}` : toolVerb(t);
}

function StatusMark({ t }: { t: ToolCall }) {
  if (t.status === "running") return <Ring size={12} className="text-subtle" />;
  if (t.status === "awaiting_approval") return <ShieldQuestion size={13} className="shrink-0 text-amber-500" />;
  if (t.status === "denied") return <span className="shrink-0 text-[11.5px] text-red-500">已拒绝</span>;
  if (t.status === "error") return <CircleAlert size={13} className="shrink-0 text-red-500" />;
  return null;
}

function Stats({ c }: { c?: ChangeSummary }) {
  if (!c) return null;
  return (
    <span className="shrink-0 font-mono text-[11.5px] tabular-nums">
      {c.additions > 0 && <span className="text-emerald-600 dark:text-emerald-400">+{c.additions}</span>}
      {c.additions > 0 && c.deletions > 0 && " "}
      {c.deletions > 0 && <span className="text-red-600 dark:text-red-400">−{c.deletions}</span>}
    </span>
  );
}

const ROW = "flex min-h-[28px] w-full min-w-0 items-center gap-2 rounded-md px-1.5 -mx-1.5 text-left text-[13px]";

/** 单个工具调用（文件 / 网络 / 其它）：一行 */
export function ToolRow({ t, runId, stats }: { t: ToolCall; runId?: string; stats?: ChangeSummary }) {
  if (t.tool === "run_command") return <CommandRow t={t} runId={runId} />;
  if (t.tool === "codex") return <NoticeRow t={t} />;
  return <FileRow t={t} runId={runId} stats={stats} />;
}

function FileRow({ t, runId, stats }: { t: ToolCall; runId?: string; stats?: ChangeSummary }) {
  const wb = useWorkbench();
  const Icon = TOOLS[t.tool]?.icon ?? Wrench;
  const target = toolTarget(t);
  const isPath = !t.tool.startsWith("web") && t.tool !== "search_files";
  const path = String(t.path ?? t.args.path ?? "");
  const changed = (t.tool === "write_file" || t.tool === "edit_file" || t.tool === "delete_file") && t.status === "done";
  const openable = !!wb.workspace && !!path && (t.tool === "read_file" || changed);
  const onClick = !openable ? undefined : changed && runId ? () => wb.openChanges(runId, path) : () => wb.openFile(path);
  const Tag = onClick ? "button" : "div";
  return (
    <Tag
      type={onClick ? "button" : undefined}
      onClick={onClick}
      title={t.status === "error" ? t.preview : onClick ? (changed ? "查看改动" : "在右侧打开") : t.preview}
      className={cn(ROW, onClick && "group/row hover:bg-hover")}
    >
      <Icon size={14} strokeWidth={1.75} className={cn("shrink-0", t.status === "error" ? "text-red-500" : "text-subtle")} />
      <span className={cn("shrink-0", t.status === "running" ? "shimmer" : "text-muted")}>{toolVerb(t)}</span>
      {target && (
        <span className={cn("min-w-0 truncate", isPath ? "font-mono text-[12.5px] text-fg/90" : "text-fg/90", onClick && "group-hover/row:text-accent")}>
          {target}
        </span>
      )}
      <Stats c={stats} />
      <StatusMark t={t} />
    </Tag>
  );
}

function NoticeRow({ t }: { t: ToolCall }) {
  return (
    <div className={cn(ROW, "text-subtle")} title={t.preview}>
      <Info size={14} strokeWidth={1.75} className="shrink-0" />
      <span className="min-w-0 truncate">Codex：{t.preview ?? String(t.args.message ?? "")}</span>
    </div>
  );
}

function CommandRow({ t, runId }: { t: ToolCall; runId?: string }) {
  const command = toolTarget(t);
  const live = t.status === "running" || t.status === "awaiting_approval";
  const output = stripAnsi(t.output || (!live && t.preview ? t.preview : "")).replace(/\s+$/, "");
  const [open, setOpen] = useState<boolean | null>(null);
  const expanded = open ?? (t.status === "running" && !!output);
  const exit = t.exitCode;
  const awaiting = t.status === "awaiting_approval" && t.approval && t.approval.decision == null && runId;
  return (
    <div className="min-w-0">
      <button type="button" onClick={() => setOpen(!expanded)} className={cn(ROW, "group/row hover:bg-hover")}>
        <SquareTerminal size={14} strokeWidth={1.75} className={cn("shrink-0", t.status === "error" || (exit != null && exit !== 0) ? "text-red-500" : "text-subtle")} />
        <span className={cn("shrink-0", t.status === "running" ? "shimmer" : "text-muted")}>{toolVerb(t)}</span>
        <code className="min-w-0 truncate font-mono text-[12.5px] text-fg/90">{command}</code>
        {exit != null && exit !== 0 && <span className="shrink-0 text-[11.5px] text-red-500">退出码 {exit}</span>}
        <StatusMark t={t} />
        {(output || !live) && (
          <ChevronRight size={13} className={cn("ml-auto shrink-0 text-subtle opacity-0 transition-all duration-200 ease-spring group-hover/row:opacity-100", expanded && "rotate-90 opacity-100")} />
        )}
      </button>
      <Collapse open={expanded}>
        <div className="mb-1.5 ml-[22px] mt-0.5 overflow-hidden rounded-xl border border-hairline-strong bg-[var(--code-bg)]">
          <div className="flex items-center gap-2 border-b border-hairline px-3 py-1.5 font-mono text-[11.5px] text-muted">
            <span className="text-subtle">$</span>
            <span className="min-w-0 flex-1 truncate">{command}</span>
            {exit != null && <span className={cn("shrink-0 tabular-nums", exit === 0 ? "text-emerald-600 dark:text-emerald-400" : "text-red-500")}>exit {exit}</span>}
          </div>
          <pre className="max-h-[300px] overflow-auto whitespace-pre-wrap break-all px-3 py-2 font-mono text-[11.5px] leading-[1.6] text-fg/80">
            {output || <span className="text-subtle">（没有输出）</span>}
          </pre>
        </div>
      </Collapse>
      {awaiting && (
        <ApprovalBar
          runId={runId}
          approvalId={t.approval!.id}
          cwd={t.approval!.cwd}
          command={command}
          prefix={t.approval!.prefix}
          dangerous={t.approval!.dangerous}
        />
      )}
      {t.approval?.decision && t.approval.decision !== "approve" && (
        <div className="ml-[22px] text-[11.5px] text-subtle">
          {t.approval.decision === "deny"
            ? "你拒绝了这条命令"
            : t.approval.decision === "allow_prefix"
              ? `已允许并记住命令前缀（${t.approval.prefix ?? ""}）`
              : "已批准，本次运行的后续命令自动批准"}
        </div>
      )}
    </div>
  );
}

function ApprovalBar({
  runId, approvalId, cwd, command, prefix, dangerous,
}: {
  runId: string; approvalId: string; cwd: string; command: string; prefix?: string; dangerous?: boolean;
}) {
  const wb = useWorkbench();
  const norm = (p: string) => p.replace(/[\\/]+$/, "").toLowerCase();
  const where = wb.workspace && cwd && norm(cwd) === norm(wb.workspace.path) ? `项目根目录（${wb.workspace.name}）` : cwd;
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const decide = async (d: "approve" | "deny" | "always" | "allow_prefix") => {
    setBusy(d);
    setErr(null);
    try {
      await api.decideApproval(runId, approvalId, d);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
      setBusy(null);
    }
  };
  return (
    <div className={cn("my-2 overflow-hidden rounded-xl border bg-panel shadow-card animate-fadeIn", dangerous ? "border-red-500/50" : "border-amber-500/35")}>
      <div className="flex items-start gap-2.5 px-3.5 pt-3">
        {dangerous ? <AlertTriangle size={16} className="mt-0.5 shrink-0 text-red-500" /> : <ShieldQuestion size={16} className="mt-0.5 shrink-0 text-amber-500" />}
        <div className="min-w-0 flex-1">
          <div className="text-[13px] font-medium">
            {dangerous ? "高危命令确认：允许运行吗？" : "允许运行这条命令吗？"}
          </div>
          {cwd && <div className="mt-0.5 truncate text-[12px] text-subtle" title={cwd}>在 {where} 中执行</div>}
        </div>
      </div>
      <pre className="mx-3.5 mt-2.5 max-h-40 overflow-auto whitespace-pre-wrap break-all rounded-lg bg-soft px-3 py-2 font-mono text-[12px] leading-[1.6]">{command}</pre>
      <div className="flex flex-wrap items-center justify-end gap-1.5 px-3.5 py-3">
        {err && <span className="mr-auto text-[12px] text-red-500">{err}</span>}
        <Button size="sm" variant="ghost" disabled={!!busy} onClick={() => void decide("deny")}>
          {busy === "deny" ? <Loader2 size={12} className="animate-spin" /> : <Ban size={12} />}
          拒绝
        </Button>
        {prefix && !dangerous && (
          <Button size="sm" variant="outline" disabled={!!busy} onClick={() => void decide("allow_prefix")}
            title={`将「${prefix}」加入持久允许前缀白名单`}>
            始终允许 {prefix}
          </Button>
        )}
        <Button size="sm" variant="outline" disabled={!!busy} onClick={() => void decide("always")}>
          本次运行都允许
        </Button>
        <Button size="sm" variant="primary" disabled={!!busy} onClick={() => void decide("approve")}>
          {busy === "approve" ? <Loader2 size={12} className="animate-spin" /> : <Check size={12} />}
          允许
        </Button>
      </div>
    </div>
  );
}

export function QuestionBar({ runId, q }: { runId: string; q: QuestionPrompt }) {
  const [custom, setCustom] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const submit = async (ans: string) => {
    if (!ans.trim() || busy) return;
    setBusy(true);
    setErr(null);
    try {
      await api.answerQuestion(runId, q.id, ans.trim());
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  };

  if (q.answer != null) {
    return (
      <div className="rounded-xl border border-line bg-soft/60 px-3.5 py-2.5 text-[12.5px] text-muted">
        <div className="font-medium text-fg">智能体提问：{q.question}</div>
        <div className="mt-1">你的回答：{q.answer}</div>
      </div>
    );
  }

  return (
    <div className="my-2 overflow-hidden rounded-xl border border-sky-500/40 bg-panel p-3.5 shadow-card animate-fadeIn">
      <div className="flex items-start gap-2">
        <HelpCircle size={16} className="mt-0.5 shrink-0 text-sky-500" />
        <div className="text-[13.5px] font-medium leading-6">{q.question}</div>
      </div>
      {q.options.length > 0 && (
        <div className="mt-2.5 flex flex-wrap gap-1.5">
          {q.options.map((opt) => (
            <Button key={opt} size="sm" variant="outline" disabled={busy} onClick={() => void submit(opt)}>
              {opt}
            </Button>
          ))}
        </div>
      )}
      <div className="mt-2.5 flex items-center gap-1.5">
        <input
          type="text"
          value={custom}
          disabled={busy}
          onChange={(e) => setCustom(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.nativeEvent.isComposing) {
              e.preventDefault();
              void submit(custom);
            }
          }}
          placeholder="或者直接输入补充说明…"
          className="h-8 flex-1 rounded-lg border border-line bg-soft px-2.5 text-[13px] outline-none focus:border-fg/30"
        />
        <Button size="sm" variant="primary" disabled={busy || !custom.trim()} onClick={() => void submit(custom)}>
          {busy ? <Loader2 size={12} className="animate-spin" /> : <Send size={12} />}
          回答
        </Button>
      </div>
      {err && <div className="mt-1.5 text-[12px] text-red-500">{err}</div>}
    </div>
  );
}

/** 连续的读取 / 列目录 / 搜索，合并成一行「浏览了 N 个文件」 */
export function ExploreGroup({ tools, runId }: { tools: ToolCall[]; runId?: string }) {
  const [open, setOpen] = useState(false);
  const running = tools.some((t) => t.status === "running");
  const files = new Set(tools.filter((t) => t.tool === "read_file").map((t) => String(t.path ?? t.args.path ?? ""))).size;
  const lists = tools.filter((t) => t.tool === "list_dir").length;
  const searches = tools.filter((t) => t.tool === "search_files").length;
  const parts = [files && `${files} 个文件`, lists && `${lists} 个目录`, searches && `搜索 ${searches} 次`].filter(Boolean);
  return (
    <div className="min-w-0">
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className={cn(ROW, "group/row hover:bg-hover")}>
        <Telescope size={14} strokeWidth={1.75} className="shrink-0 text-subtle" />
        <span className={cn("shrink-0", running ? "shimmer" : "text-muted")}>{running ? "正在浏览" : "浏览了"}</span>
        <span className="min-w-0 truncate tabular-nums text-fg/90">{parts.join("、")}</span>
        <ChevronRight size={13} className={cn("ml-auto shrink-0 text-subtle opacity-0 transition-all duration-200 ease-spring group-hover/row:opacity-100", open && "rotate-90 opacity-100")} />
      </button>
      <Collapse open={open}>
        <div className="ml-[7px] border-l border-hairline-strong pl-[14px]">
          {tools.map((t) => (
            <ToolRow key={t.id} t={t} runId={runId} />
          ))}
        </div>
      </Collapse>
    </div>
  );
}

export function ChangesCard({
  runId, changes, reverted, onReverted,
}: { runId: string; changes: ChangeSummary[]; reverted: boolean; onReverted: () => void }) {
  const wb = useWorkbench();
  const dlg = useDialog();
  const [busy, setBusy] = useState(false);
  const add = changes.reduce((s, c) => s + c.additions, 0);
  const del = changes.reduce((s, c) => s + c.deletions, 0);
  const revert = async () => {
    const ok = await dlg.confirm({
      title: `还原 ${changes.length} 个文件改动？`,
      description: "本次运行修改过的所有文件将恢复到改动前状态，新增的文件会被删除。",
      confirmLabel: "确认还原",
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    try {
      const r = await api.revert(runId);
      wb.toast(`已还原 ${r.reverted.length} 个文件`);
      wb.refreshAll();
      onReverted();
    } catch (e) {
      wb.toast(`撤销失败：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy(false);
    }
  };
  const shown = changes.slice(0, 8);
  return (
    <div className={cn("overflow-hidden rounded-2xl border border-hairline-strong bg-panel shadow-card", reverted && "opacity-60")}>
      <div className="flex items-center gap-2 px-3.5 py-2.5 text-[13px]">
        <span className="font-medium tabular-nums">{changes.length} 个文件已更改</span>
        <Stats c={{ path: "", status: "modified", additions: add, deletions: del }} />
        {reverted && <span className="rounded-md bg-hover px-1.5 py-0.5 text-[11px] text-muted">已撤销</span>}
        <div className="ml-auto flex items-center gap-1">
          {!reverted && (
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => void revert()} title="还原本次运行改过的所有文件">
              {busy ? <Loader2 size={12} className="animate-spin" /> : <Undo2 size={13} />}
              撤销
            </Button>
          )}
          <Button size="sm" variant="outline" onClick={() => wb.openChanges(runId)}>
            查看改动
          </Button>
        </div>
      </div>
      <div className="border-t border-hairline">
        {shown.map((c) => (
          <button
            key={c.path}
            type="button"
            onClick={() => wb.openChanges(runId, c.path)}
            className="group flex w-full items-center gap-2 px-3.5 py-[7px] text-left text-[12.5px] transition-colors hover:bg-hover/70"
          >
            <span className="min-w-0 flex-1 truncate font-mono group-hover:text-accent">{c.path}</span>
            {c.status !== "modified" && (
              <span className={cn("shrink-0 text-[11px]", c.status === "added" ? "text-emerald-600 dark:text-emerald-400" : "text-red-500")}>
                {c.status === "added" ? "新增" : "已删除"}
              </span>
            )}
            <Stats c={c} />
          </button>
        ))}
        {changes.length > shown.length && (
          <button type="button" onClick={() => wb.openChanges(runId)} className="w-full px-3.5 py-[7px] text-left text-[12px] text-subtle hover:bg-hover/70 hover:text-fg">
            还有 {changes.length - shown.length} 个文件…
          </button>
        )}
      </div>
    </div>
  );
}
