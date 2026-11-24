import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ChevronDown, ChevronRight, FileDiff, Loader2, RefreshCw, Undo2 } from "lucide-react";
import { api } from "../lib/api";
import { storageGet, storageSet } from "../lib/config";
import type { FileChange, RunRow } from "../lib/types";
import { Button, cn, ResizeHandle } from "../components/ui";
import { useDialog } from "../components/DialogProvider";
import { DiffView } from "./DiffView";
import { useWorkbench } from "./WorkbenchContext";

const LIST_HEIGHT_KEY = "studio.changes.listHeight";
const DEFAULT_LIST_HEIGHT = 220;

const STATUS: Record<FileChange["status"], { label: string; cls: string }> = {
  added: { label: "新增", cls: "text-emerald-600 dark:text-emerald-400" },
  modified: { label: "修改", cls: "text-amber-600 dark:text-amber-400" },
  deleted: { label: "删除", cls: "text-red-600 dark:text-red-400" },
};

export function ChangesPanel({ active = true }: { active?: boolean }) {
  const wb = useWorkbench();
  const dlg = useDialog();
  const runs = useMemo(() => [...wb.runs].reverse().slice(0, 15), [wb.runs]);
  const [data, setData] = useState<Record<string, FileChange[] | "error">>({});
  const [loading, setLoading] = useState(false);
  const [openRuns, setOpenRuns] = useState<Set<string>>(new Set());
  const [sel, setSel] = useState<{ runId: string; path: string } | null>(null);
  const [reverting, setReverting] = useState<string | null>(null);
  const [revertingFile, setRevertingFile] = useState<string | null>(null);
  const [listHeight, setListHeightState] = useState(() => {
    const h = Number(storageGet(LIST_HEIGHT_KEY));
    return Number.isFinite(h) && h >= 96 && h <= 640 ? h : DEFAULT_LIST_HEIGHT;
  });
  const containerRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const dragStartRef = useRef(listHeight);
  const liveHeightRef = useRef(listHeight);
  liveHeightRef.current = listHeight;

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

  const load = useCallback(async () => {
    setLoading(true);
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
    setLoading(false);
  }, [runs]);

  useEffect(() => {
    if (!active) return;
    void load();
  }, [active, load, wb.changesVersion]);

  // 从对话区跳转过来：展开指定运行 / 选中指定文件
  useEffect(() => {
    const { runId, path } = wb.changesFocus;
    if (!wb.changesFocus.nonce) return;
    if (runId) setOpenRuns((s) => new Set(s).add(runId));
    if (runId && path) setSel({ runId, path });
    else if (runId) setSel(null);
    if (active) void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wb.changesFocus.nonce]);

  const withChanges = runs.filter((r) => Array.isArray(data[r.id]) && (data[r.id] as FileChange[]).length > 0);

  // 默认展开最新一次有改动的运行
  useEffect(() => {
    if (openRuns.size === 0 && withChanges[0]) setOpenRuns(new Set([withChanges[0].id]));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [withChanges.length]);

  const selChange =
    sel && Array.isArray(data[sel.runId]) ? (data[sel.runId] as FileChange[]).find((c) => c.path === sel.path) : undefined;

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
      if (sel?.runId === runId && sel.path === path) setSel(null);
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

  return (
    <div ref={containerRef} className="flex h-full min-h-0 flex-col">
      <div
        ref={listRef}
        className={cn("min-h-0 overflow-y-auto", selChange ? "shrink-0 border-b border-hairline" : "flex-1")}
        style={selChange ? { height: listHeight } : undefined}
      >
        <div className="flex items-center px-3 pb-1 pt-2.5 text-[11px] font-medium uppercase tracking-wide text-subtle">
          <span className="flex-1">本会话的改动</span>
          <button type="button" title="刷新" onClick={() => void load()} className="rounded p-1 hover:bg-hover hover:text-fg">
            {loading ? <Loader2 size={12} className="animate-spin" /> : <RefreshCw size={12} />}
          </button>
        </div>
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
                    const active = sel?.runId === r.id && sel.path === c.path;
                    const fileKey = `${r.id}:${c.path}`;
                    return (
                      <div key={c.path} className={cn("group/f flex items-center gap-1 rounded-md pr-1 hover:bg-hover", active && "bg-hover")}>
                        <button
                          type="button"
                          onClick={() => setSel(active ? null : { runId: r.id, path: c.path })}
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
              {selChange.status !== "deleted" && (
                <button type="button" onClick={() => wb.openFile(selChange.path)} className="shrink-0 whitespace-nowrap text-accent hover:underline">
                  打开文件
                </button>
              )}
            </div>
            <div className="min-h-0 flex-1 overflow-auto">
              <DiffView before={selChange.before} after={selChange.after} />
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
