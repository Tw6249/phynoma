import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ChevronDown, ChevronRight, ChevronUp, Columns2, FileDiff, GitCommitHorizontal,
  Loader2, RefreshCw, Rows2, Search, Undo2, X,
} from "lucide-react";
import { api } from "../lib/api";
import { storageGet, storageSet } from "../lib/config";
import type { FileChange, GitCommit, RunRow } from "../lib/types";
import { relTime } from "../lib/format";
import { Button, cn, ResizeHandle } from "../components/ui";
import { useDialog } from "../components/DialogProvider";
import { DiffView, type DiffLayout, type InlineCommentPayload } from "./DiffView";
import { useWorkbench } from "./WorkbenchContext";

const LIST_HEIGHT_KEY = "studio.changes.listHeight";
const DIFF_LAYOUT_KEY = "studio.diff.layout";
const DIFF_WS_KEY = "studio.diff.ignoreWs";
const DEFAULT_LIST_HEIGHT = 220;

type DiffSource = "turns" | "uncommitted" | "branch" | "commits";

const STATUS: Record<FileChange["status"], { label: string; cls: string }> = {
  added: { label: "新增", cls: "text-emerald-600 dark:text-emerald-400" },
  modified: { label: "修改", cls: "text-amber-600 dark:text-amber-400" },
  deleted: { label: "删除", cls: "text-red-600 dark:text-red-400" },
};

export function ChangesPanel({ active = true }: { active?: boolean }) {
  const wb = useWorkbench();
  const dlg = useDialog();
  const isGit = !!wb.workspace?.is_git;
  const runs = useMemo(() => [...wb.runs].reverse().slice(0, 15), [wb.runs]);

  const [source, setSource] = useState<DiffSource>("turns");
  const [layout, setLayout] = useState<DiffLayout>(() => (storageGet(DIFF_LAYOUT_KEY) === "split" ? "split" : "unified"));
  const [ignoreWs, setIgnoreWs] = useState(() => storageGet(DIFF_WS_KEY) === "1");
  const [findOpen, setFindOpen] = useState(false);
  const [findQuery, setFindQuery] = useState("");
  const [matchCount, setMatchCount] = useState(0);
  const [matchIdx, setMatchIdx] = useState(0);

  // Turns data
  const [data, setData] = useState<Record<string, FileChange[] | "error">>({});
  const [openRuns, setOpenRuns] = useState<Set<string>>(new Set());

  // Git multi-source data
  const [uncommitted, setUncommitted] = useState<FileChange[]>([]);
  const [branchInfo, setBranchInfo] = useState<{ baseRef: string | null; changes: FileChange[] }>({ baseRef: null, changes: [] });
  const [commits, setCommits] = useState<GitCommit[]>([]);
  const [selectedCommitSha, setSelectedCommitSha] = useState<string | null>(null);
  const [commitChanges, setCommitChanges] = useState<FileChange[]>([]);

  const [loading, setLoading] = useState(false);
  const [sel, setSel] = useState<{ scope: string; path: string } | null>(null);
  const [reverting, setReverting] = useState<string | null>(null);
  const [revertingFile, setRevertingFile] = useState<string | null>(null);
  const [listHeight, setListHeightState] = useState(() => {
    const h = Number(storageGet(LIST_HEIGHT_KEY));
    return Number.isFinite(h) && h >= 96 && h <= 640 ? h : DEFAULT_LIST_HEIGHT;
  });

  const containerRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const findInputRef = useRef<HTMLInputElement>(null);
  const dragStartRef = useRef(listHeight);
  const liveHeightRef = useRef(listHeight);
  liveHeightRef.current = listHeight;

  useEffect(() => {
    if (!isGit && source !== "turns") setSource("turns");
  }, [isGit, source]);

  const clampListHeight = useCallback((h: number) => {
    const total = containerRef.current?.offsetHeight ?? 600;
    const max = Math.max(160, total - 140);
    return Math.round(Math.min(max, Math.max(96, h)));
  }, []);

  const setListHeight = useCallback((h: number) => {
    const clamped = clampListHeight(h);
    setListHeightState(clamped);
    storageSet(LIST_HEIGHT_KEY, String(clamped));
  }, [clampListHeight]);

  const toggleLayout = () => {
    const next: DiffLayout = layout === "unified" ? "split" : "unified";
    setLayout(next);
    storageSet(DIFF_LAYOUT_KEY, next);
  };

  const toggleIgnoreWs = () => {
    const next = !ignoreWs;
    setIgnoreWs(next);
    storageSet(DIFF_WS_KEY, next ? "1" : "0");
  };

  const load = useCallback(async () => {
    if (!wb.workspace) return;
    setLoading(true);
    try {
      if (source === "turns") {
        const entries = await Promise.all(
          runs.map(async (r) => {
            try {
              return [r.id, (await api.changes(r.id)).changes] as const;
            } catch {
              return [r.id, "error" as const] as const;
            }
          }),
        );
        setData(Object.fromEntries(entries));
      } else if (source === "uncommitted" && isGit) {
        const res = await api.gitUncommitted(wb.workspace.id);
        setUncommitted(res.changes);
      } else if (source === "branch" && isGit) {
        const res = await api.gitBranchDiff(wb.workspace.id);
        setBranchInfo({ baseRef: res.base_ref, changes: res.changes });
      } else if (source === "commits" && isGit) {
        const res = await api.gitCommits(wb.workspace.id, 60);
        setCommits(res.commits);
        const targetSha = selectedCommitSha ?? res.commits[0]?.sha ?? null;
        if (targetSha) {
          setSelectedCommitSha(targetSha);
          const det = await api.gitCommitDiff(wb.workspace.id, targetSha);
          setCommitChanges(det.changes);
        } else {
          setCommitChanges([]);
        }
      }
    } catch {
      /* 忽略瞬时读取错误 */
    } finally {
      setLoading(false);
    }
  }, [wb.workspace, source, runs, isGit, selectedCommitSha]);

  useEffect(() => {
    if (!active) return;
    void load();
  }, [active, load, wb.changesVersion, wb.gitVersion]);

  // 切换具体提交时加载该提交的 Diff
  const selectCommit = async (sha: string) => {
    if (!wb.workspace) return;
    setSelectedCommitSha(sha);
    setSel(null);
    setLoading(true);
    try {
      const det = await api.gitCommitDiff(wb.workspace.id, sha);
      setCommitChanges(det.changes);
    } catch (e) {
      wb.toast(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  };

  // 从对话区跳转过来：切到 Turns 并展开指定运行 / 选中指定文件
  useEffect(() => {
    const { runId, path } = wb.changesFocus;
    if (!wb.changesFocus.nonce) return;
    setSource("turns");
    if (runId) setOpenRuns((s) => new Set(s).add(runId));
    if (runId && path) setSel({ scope: runId, path });
    else if (runId) setSel(null);
    if (active) void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wb.changesFocus.nonce]);

  // Ctrl/Cmd + F 打开 Diff 内搜索
  useEffect(() => {
    if (!active) return;
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f") {
        const root = containerRef.current;
        if (!root || !root.contains(document.activeElement)) return;
        e.preventDefault();
        setFindOpen(true);
        requestAnimationFrame(() => findInputRef.current?.focus());
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [active]);

  const withChanges = runs.filter((r) => Array.isArray(data[r.id]) && (data[r.id] as FileChange[]).length > 0);

  useEffect(() => {
    if (source === "turns" && openRuns.size === 0 && withChanges[0]) {
      setOpenRuns(new Set([withChanges[0].id]));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [withChanges.length, source]);

  const selChange: FileChange | undefined = useMemo(() => {
    if (!sel) return undefined;
    if (source === "turns") {
      const arr = data[sel.scope];
      return Array.isArray(arr) ? arr.find((c) => c.path === sel.path) : undefined;
    }
    if (source === "uncommitted") return uncommitted.find((c) => c.path === sel.path);
    if (source === "branch") return branchInfo.changes.find((c) => c.path === sel.path);
    if (source === "commits") return commitChanges.find((c) => c.path === sel.path);
    return undefined;
  }, [sel, source, data, uncommitted, branchInfo.changes, commitChanges]);

  const handleAddComment = useCallback(
    (payload: InlineCommentPayload) => {
      const loc = `${payload.path}:L${payload.lineNo}`;
      wb.addContextChip({
        kind: "review_comment",
        label: `批注 ${loc}`,
        content: `### 审阅意见：\`${loc}\`\n\`\`\`\n${payload.lineText}\n\`\`\`\n意见：${payload.comment}`,
        meta: { path: payload.path, line: payload.lineNo, comment: payload.comment },
      });
      wb.toast(`已将 ${loc} 审阅批注附到输入框`);
    },
    [wb],
  );

  const revert = async (r: RunRow) => {
    const ok = await dlg.confirm({
      title: "还原本次运行的所有改动？",
      description: "修改过的文件将恢复到改动前状态，新增的文件会被删除。",
      confirmLabel: "确认还原",
      danger: true,
    });
    if (!ok) return;
    setReverting(r.id);
    try {
      const res = await api.revert(r.id);
      wb.toast(`已还原 ${res.reverted.length} 个文件`);
      wb.refreshAll();
    } catch (e) {
      wb.toast(`撤销失败：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setReverting(null);
    }
  };

  const revertOne = async (runId: string, path: string) => {
    const ok = await dlg.confirm({
      title: "还原单个文件？",
      description: `将「${path}」恢复到本次运行前的状态。`,
      confirmLabel: "确认还原",
      danger: true,
    });
    if (!ok) return;
    const key = `${runId}:${path}`;
    setRevertingFile(key);
    try {
      const res = await api.revertFile(runId, path);
      wb.toast(res.reverted ? `已还原 ${path}` : `${path} 无需还原`);
      if (sel?.scope === runId && sel.path === path) setSel(null);
      wb.refreshAll();
      await load();
    } catch (e) {
      wb.toast(`撤销失败：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setRevertingFile(null);
    }
  };

  if (!wb.workspace) {
    return <Empty text="当前会话没有绑定工作区。" />;
  }

  const renderFlatFileList = (items: FileChange[], scope: string, emptyText: string) => (
    <>
      {!loading && items.length === 0 && <Empty text={emptyText} />}
      <div className="space-y-0.5 px-1.5 pb-2">
        {items.map((c) => {
          const isAct = sel?.scope === scope && sel.path === c.path;
          return (
            <button
              key={c.path}
              type="button"
              onClick={() => setSel(isAct ? null : { scope, path: c.path })}
              className={cn(
                "flex w-full items-center gap-1.5 rounded-md px-2 py-1 text-left text-[12.5px] hover:bg-hover",
                isAct && "bg-hover font-medium",
              )}
            >
              <FileDiff size={13} className="shrink-0 text-subtle" />
              <span className="min-w-0 flex-1 truncate font-mono" title={c.path}>{c.path}</span>
              {c.staged && (
                <span className="shrink-0 rounded bg-emerald-500/15 px-1 text-[10px] text-emerald-700 dark:text-emerald-300">已暂存</span>
              )}
              <span className={cn("shrink-0 text-[11px]", STATUS[c.status].cls)}>{STATUS[c.status].label}</span>
              <span className="shrink-0 font-mono text-[11px]">
                <span className="text-emerald-600 dark:text-emerald-400">+{c.additions}</span>{" "}
                <span className="text-red-600 dark:text-red-400">−{c.deletions}</span>
              </span>
            </button>
          );
        })}
      </div>
    </>
  );

  const sourceTabs: { id: DiffSource; label: string; gitOnly?: boolean }[] = [
    { id: "turns", label: "本轮" },
    { id: "uncommitted", label: "未提交", gitOnly: true },
    { id: "branch", label: "分支对比", gitOnly: true },
    { id: "commits", label: "提交历史", gitOnly: true },
  ];

  return (
    <div ref={containerRef} tabIndex={-1} className="flex h-full min-h-0 flex-col outline-none">
      {/* 顶栏：多源 Diff 切换 + 布局/空白/搜索工具栏 */}
      <div className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-hairline px-2.5 py-1.5">
        <div className="inline-flex items-center gap-0.5 rounded-lg bg-soft/80 p-0.5">
          {sourceTabs
            .filter((t) => !t.gitOnly || isGit)
            .map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => {
                  setSource(t.id);
                  setSel(null);
                }}
                className={cn(
                  "rounded-md px-2 py-0.5 text-[11.5px] transition-colors",
                  source === t.id ? "bg-panel font-medium text-fg shadow-pill" : "text-muted hover:text-fg",
                )}
              >
                {t.label}
              </button>
            ))}
        </div>
        <div className="ml-auto flex items-center gap-0.5">
          <button
            type="button"
            title={layout === "split" ? "切换为统一视图" : "切换为双栏对比（Split）"}
            onClick={toggleLayout}
            className={cn("rounded p-1 text-subtle hover:bg-hover hover:text-fg", layout === "split" && "bg-hover text-fg")}
          >
            {layout === "split" ? <Rows2 size={13} /> : <Columns2 size={13} />}
          </button>
          <button
            type="button"
            title={ignoreWs ? "已忽略空白差异（点击关闭）" : "忽略空白改动"}
            onClick={toggleIgnoreWs}
            className={cn(
              "rounded px-1.5 py-0.5 font-mono text-[10.5px] text-subtle hover:bg-hover hover:text-fg",
              ignoreWs && "bg-hover font-medium text-fg",
            )}
          >
            −w
          </button>
          <button
            type="button"
            title="在 Diff 中查找（Ctrl+F）"
            onClick={() => {
              setFindOpen((v) => !v);
              requestAnimationFrame(() => findInputRef.current?.focus());
            }}
            className={cn("rounded p-1 text-subtle hover:bg-hover hover:text-fg", findOpen && "bg-hover text-fg")}
          >
            <Search size={12.5} />
          </button>
          <button type="button" title="刷新" onClick={() => void load()} className="rounded p-1 text-subtle hover:bg-hover hover:text-fg">
            {loading ? <Loader2 size={12.5} className="animate-spin" /> : <RefreshCw size={12.5} />}
          </button>
        </div>
      </div>

      {/* 文件/提交列表 */}
      <div
        ref={listRef}
        className={cn("min-h-0 overflow-y-auto", selChange ? "shrink-0 border-b border-hairline" : "flex-1")}
        style={selChange ? { height: listHeight } : undefined}
      >
        {source === "turns" && (
          <>
            <div className="px-3 pb-1 pt-2 text-[11px] font-medium uppercase tracking-wide text-subtle">本会话各轮智能体改动</div>
            {!loading && withChanges.length === 0 && <Empty text="这个会话里的智能体还没有改过文件。" />}
            {withChanges.map((r) => {
              const changes = data[r.id] as FileChange[];
              const open = openRuns.has(r.id);
              const add = changes.reduce((s, c) => s + c.additions, 0);
              const del = changes.reduce((s, c) => s + c.deletions, 0);
              return (
                <div key={r.id} className="px-1.5 pb-1">
                  <div className="group flex items-center gap-1 rounded-md px-1.5 py-1.5 hover:bg-hover/60">
                    <button
                      type="button"
                      onClick={() => setOpenRuns((s) => {
                        const n = new Set(s);
                        if (n.has(r.id)) n.delete(r.id);
                        else n.add(r.id);
                        return n;
                      })}
                      className="flex min-w-0 flex-1 items-center gap-1 text-left text-[13px]"
                    >
                      {open ? <ChevronDown size={13} className="shrink-0 text-subtle" /> : <ChevronRight size={13} className="shrink-0 text-subtle" />}
                      <span className="truncate">{r.message.split("\n")[0]}</span>
                    </button>
                    <span className="shrink-0 font-mono text-[11px]">
                      <span className="text-emerald-600 dark:text-emerald-400">+{add}</span>{" "}
                      <span className="text-red-600 dark:text-red-400">−{del}</span>
                    </span>
                    <Button
                      size="sm"
                      variant="ghost"
                      title="撤销本次运行的全部改动"
                      disabled={reverting === r.id}
                      onClick={() => void revert(r)}
                      className="h-6 px-1.5"
                    >
                      {reverting === r.id ? <Loader2 size={12} className="animate-spin" /> : <Undo2 size={12} />}
                    </Button>
                  </div>
                  {open && (
                    <div className="ml-4 space-y-0.5 border-l border-line pl-1.5">
                      {changes.map((c) => {
                        const isAct = sel?.scope === r.id && sel.path === c.path;
                        const fileKey = `${r.id}:${c.path}`;
                        return (
                          <div key={c.path} className={cn("group/f flex items-center gap-1 rounded-md pr-1 hover:bg-hover", isAct && "bg-hover")}>
                            <button
                              type="button"
                              onClick={() => setSel(isAct ? null : { scope: r.id, path: c.path })}
                              className="flex min-w-0 flex-1 items-center gap-1.5 px-2 py-1 text-left text-[12.5px]"
                            >
                              <FileDiff size={13} className="shrink-0 text-subtle" />
                              <span className="min-w-0 flex-1 truncate font-mono" title={c.path}>{c.path}</span>
                              <span className={cn("shrink-0 text-[11px]", STATUS[c.status].cls)}>{STATUS[c.status].label}</span>
                              <span className="shrink-0 font-mono text-[11px]">
                                <span className="text-emerald-600 dark:text-emerald-400">+{c.additions}</span>{" "}
                                <span className="text-red-600 dark:text-red-400">−{c.deletions}</span>
                              </span>
                            </button>
                            <button
                              type="button"
                              title={`只还原 ${c.path}`}
                              disabled={revertingFile === fileKey}
                              onClick={() => void revertOne(r.id, c.path)}
                              className="rounded p-1 text-subtle opacity-0 transition-opacity hover:bg-line/60 hover:text-fg group-hover/f:opacity-100 disabled:opacity-50"
                            >
                              {revertingFile === fileKey ? <Loader2 size={11} className="animate-spin" /> : <Undo2 size={11} />}
                            </button>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })}
          </>
        )}

        {source === "uncommitted" && (
          <>
            <div className="px-3 pb-1 pt-2 text-[11px] font-medium uppercase tracking-wide text-subtle">
              工作区未提交改动（{uncommitted.length}）
            </div>
            {renderFlatFileList(uncommitted, "uncommitted", "工作区干净，没有未提交的改动。")}
          </>
        )}

        {source === "branch" && (
          <>
            <div className="px-3 pb-1 pt-2 text-[11px] font-medium uppercase tracking-wide text-subtle">
              对比基准分支 {branchInfo.baseRef ?? "main"}（{branchInfo.changes.length} 个文件）
            </div>
            {renderFlatFileList(branchInfo.changes, "branch", "当前分支与基准分支相比没有差异。")}
          </>
        )}

        {source === "commits" && (
          <div className="p-2 space-y-2">
            <div className="max-h-[140px] space-y-0.5 overflow-y-auto rounded-lg border border-hairline bg-soft/35 p-1">
              {commits.length === 0 && !loading && <Empty text="暂无本地提交历史。" />}
              {commits.map((cm) => (
                <button
                  key={cm.sha}
                  type="button"
                  onClick={() => void selectCommit(cm.sha)}
                  className={cn(
                    "flex w-full items-center gap-2 rounded-md px-2 py-1 text-left text-[12px] hover:bg-hover",
                    selectedCommitSha === cm.sha && "bg-panel font-medium text-fg shadow-pill",
                  )}
                >
                  <GitCommitHorizontal size={12.5} className="shrink-0 text-subtle" />
                  <span className="shrink-0 font-mono text-[11px] text-accent">{cm.short_sha}</span>
                  <span className="min-w-0 flex-1 truncate">{cm.subject}</span>
                  <span className="shrink-0 text-[10.5px] text-subtle">{relTime(cm.ts)}</span>
                </button>
              ))}
            </div>
            {selectedCommitSha && renderFlatFileList(commitChanges, `commit:${selectedCommitSha}`, "该提交没有文本改动。")}
          </div>
        )}
      </div>

      {selChange && (
        <>
          <ResizeHandle
            orientation="horizontal"
            label="拖动调整改动列表与 Diff 高度"
            onStart={() => {
              dragStartRef.current = listRef.current?.offsetHeight ?? listHeight;
              liveHeightRef.current = dragStartRef.current;
            }}
            onDrag={(delta) => {
              const next = clampListHeight(dragStartRef.current + delta);
              liveHeightRef.current = next;
              if (listRef.current) listRef.current.style.height = `${next}px`;
            }}
            onEnd={() => setListHeight(liveHeightRef.current)}
            onReset={() => setListHeight(DEFAULT_LIST_HEIGHT)}
            onStep={(d) => setListHeight(listHeight + d)}
          />
          <div className="flex min-h-0 flex-1 flex-col">
            <div className="flex h-8 shrink-0 items-center gap-2 border-b border-hairline px-3 text-xs">
              <span className="min-w-0 flex-1 truncate font-mono text-muted">{selChange.path}</span>
              <span className="hidden text-[11px] text-subtle sm:inline">悬停行号点击 + 可添加行内批注</span>
              {selChange.status !== "deleted" && (
                <button type="button" onClick={() => wb.openFile(selChange.path)} className="shrink-0 whitespace-nowrap text-accent hover:underline">
                  打开文件
                </button>
              )}
            </div>
            {findOpen && (
              <div className="flex shrink-0 items-center gap-1.5 border-b border-hairline bg-soft/50 px-2.5 py-1 text-[12px]">
                <Search size={12.5} className="shrink-0 text-subtle" />
                <input
                  ref={findInputRef}
                  value={findQuery}
                  onChange={(e) => {
                    setFindQuery(e.target.value);
                    setMatchIdx(0);
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && matchCount > 0) {
                      e.preventDefault();
                      setMatchIdx((i) => (e.shiftKey ? (i - 1 + matchCount) % matchCount : (i + 1) % matchCount));
                    } else if (e.key === "Escape") {
                      setFindOpen(false);
                      setFindQuery("");
                    }
                  }}
                  placeholder="在 Diff 中查找…"
                  className="h-6 min-w-0 flex-1 bg-transparent outline-none"
                />
                {findQuery.trim() && (
                  <span className="shrink-0 font-mono text-[11px] text-subtle">
                    {matchCount > 0 ? `${(matchIdx % matchCount) + 1}/${matchCount}` : "0/0"}
                  </span>
                )}
                <button
                  type="button"
                  disabled={matchCount === 0}
                  onClick={() => setMatchIdx((i) => (i - 1 + matchCount) % matchCount)}
                  className="rounded p-0.5 text-subtle hover:bg-hover hover:text-fg disabled:opacity-40"
                >
                  <ChevronUp size={13} />
                </button>
                <button
                  type="button"
                  disabled={matchCount === 0}
                  onClick={() => setMatchIdx((i) => (i + 1) % matchCount)}
                  className="rounded p-0.5 text-subtle hover:bg-hover hover:text-fg disabled:opacity-40"
                >
                  <ChevronDown size={13} />
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setFindOpen(false);
                    setFindQuery("");
                  }}
                  className="rounded p-0.5 text-subtle hover:bg-hover hover:text-fg"
                >
                  <X size={13} />
                </button>
              </div>
            )}
            <div className="min-h-0 flex-1 overflow-auto">
              <DiffView
                before={selChange.before}
                after={selChange.after}
                path={selChange.path}
                layout={layout}
                ignoreWhitespace={ignoreWs}
                searchQuery={findOpen ? findQuery : ""}
                activeMatchIndex={matchIdx}
                onMatchCountChange={setMatchCount}
                onAddComment={handleAddComment}
              />
            </div>
          </div>
        </>
      )}
    </div>
  );
}

function Empty({ text }: { text: string }) {
  return <div className="px-4 py-8 text-center text-xs text-subtle">{text}</div>;
}
