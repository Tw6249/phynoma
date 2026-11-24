import { useEffect, useState } from "react";
import { ArrowUp, Check, ChevronDown, Folder, FolderOpen, FolderPlus, FolderX, GitBranch, HardDrive, Home, Loader2, X } from "lucide-react";
import { api } from "../lib/api";
import type { BrowseResult, Workspace } from "../lib/types";
import { Button, cn, MenuItem, MenuLabel, MenuSeparator, Popover } from "./ui";

interface Props {
  current: Workspace | null;
  workspaces: Workspace[];
  onPick: (ws: Workspace | null) => void;
  onRemove: (id: string) => void;
  onBrowse: () => void;
  onCreateWorktree?: (ws: Workspace) => void;
  disabled?: boolean;
}

export function WorkspacePicker({ current, workspaces, onPick, onRemove, onBrowse, onCreateWorktree, disabled }: Props) {
  return (
    <Popover
      className="w-[340px] p-1"
      wrapperClassName="inline-flex min-w-0 max-w-[220px] shrink"
      trigger={({ open, toggle }) => (
        <button
          type="button"
          onClick={toggle}
          disabled={disabled}
          title={current?.path ?? "选择项目文件夹"}
          className={cn(
            "flex h-8 min-w-0 max-w-full items-center gap-1.5 rounded-lg px-2 text-[13.5px] transition-colors disabled:opacity-50",
            open ? "bg-hover" : "hover:bg-hover",
          )}
        >
          {current?.is_worktree ? (
            <GitBranch size={15} strokeWidth={1.75} className="shrink-0 text-accent" />
          ) : current ? (
            <FolderOpen size={15} strokeWidth={1.75} className="shrink-0 text-muted" />
          ) : (
            <FolderPlus size={15} strokeWidth={1.75} className="shrink-0 text-subtle" />
          )}
          <span className={cn("truncate", current ? "font-medium" : "text-muted")}>{current?.name ?? "选择项目"}</span>
          {current?.branch && (
            <span className="hidden max-w-[96px] shrink-0 truncate rounded bg-soft px-1.5 py-0.5 font-mono text-[10.5px] text-subtle sm:inline-block" title={`Git 分支：${current.branch}`}>
              {current.branch}
            </span>
          )}
          <ChevronDown size={13} className="shrink-0 text-subtle" />
        </button>
      )}
    >
      {(close) => (
        <>
          <MenuLabel>最近的项目</MenuLabel>
          {workspaces.length === 0 && <div className="px-2.5 py-2 text-[12.5px] text-subtle">还没有打开过文件夹。</div>}
          {workspaces.map((w) => (
            <div
              key={w.id}
              role="button"
              tabIndex={0}
              onClick={() => {
                onPick(w);
                close();
              }}
              className="group flex cursor-pointer items-center gap-2.5 rounded-lg px-2.5 py-1.5 transition-colors hover:bg-hover"
            >
              {w.is_worktree ? (
                <GitBranch size={15} strokeWidth={1.75} className="shrink-0 text-accent" />
              ) : (
                <Folder size={15} strokeWidth={1.75} className="shrink-0 text-muted" />
              )}
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-1.5">
                  <span className="truncate text-[13px]">{w.name}</span>
                  {w.branch && (
                    <span className="max-w-[110px] shrink-0 truncate rounded bg-soft px-1 py-0.5 font-mono text-[10px] text-subtle">
                      {w.branch}
                    </span>
                  )}
                </div>
                <div className="truncate text-[11.5px] text-subtle">{w.path}</div>
              </div>
              <button
                type="button"
                title="从列表移除（不删除文件）"
                onClick={(e) => {
                  e.stopPropagation();
                  onRemove(w.id);
                }}
                className="hidden shrink-0 rounded p-0.5 text-subtle hover:text-red-500 group-hover:block"
              >
                <X size={13} />
              </button>
              <Check size={15} className={cn("shrink-0", current?.id === w.id ? "text-fg" : "invisible")} />
            </div>
          ))}
          <MenuSeparator />
          {current?.is_git && onCreateWorktree && (
            <MenuItem
              icon={GitBranch}
              label="新建隔离 Worktree 会话…"
              onClick={() => {
                close();
                onCreateWorktree(current);
              }}
            />
          )}
          <MenuItem icon={FolderPlus} label="打开文件夹…" onClick={() => { close(); onBrowse(); }} />
          <MenuItem icon={FolderX} label="不使用项目（只聊天）" checked={!current} onClick={() => { onPick(null); close(); }} />
        </>
      )}
    </Popover>
  );
}

export function FolderDialog({ initial, onClose, onChoose }: { initial: string | null; onClose: () => void; onChoose: (ws: Workspace) => void }) {
  const [data, setData] = useState<BrowseResult | null>(null);
  const [path, setPath] = useState<string | null>(initial);
  const [input, setInput] = useState(initial ?? "");
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setErr(null);
    api
      .browse(path)
      .then((r) => {
        if (!alive) return;
        setData(r);
        setInput(r.path ?? "");
      })
      .catch((e) => alive && setErr(e instanceof Error ? e.message : String(e)))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [path]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const choose = async (p: string) => {
    setBusy(true);
    setErr(null);
    try {
      onChoose(await api.addWorkspace(p));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-[60] flex animate-overlay items-center justify-center bg-black/25 p-4" onMouseDown={onClose}>
      <div
        className="flex max-h-[80vh] w-full max-w-[560px] animate-popIn flex-col overflow-hidden rounded-2xl border border-line bg-panel shadow-pop dark:border-white/10"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-line px-4 py-3">
          <div className="text-[14px] font-semibold">打开项目文件夹</div>
          <button type="button" onClick={onClose} className="rounded p-1 text-muted hover:bg-hover hover:text-fg">
            <X size={16} />
          </button>
        </div>
        <form
          className="flex gap-2 border-b border-line px-4 py-2.5"
          onSubmit={(e) => {
            e.preventDefault();
            if (input.trim()) setPath(input.trim());
          }}
        >
          <button
            type="button"
            title="上一级"
            disabled={!data?.parent && !data?.path}
            onClick={() => setPath(data?.parent ?? null)}
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-line text-muted hover:bg-hover disabled:opacity-30"
          >
            <ArrowUp size={14} />
          </button>
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="粘贴文件夹路径，回车跳转，例如 C:\Users\me\project"
            spellCheck={false}
            className="h-8 min-w-0 flex-1 rounded-lg border border-line bg-bg px-2.5 font-mono text-[12px] outline-none focus:border-fg/30"
          />
        </form>
        <div className="min-h-[240px] flex-1 overflow-y-auto p-1.5">
          {loading && (
            <div className="flex items-center gap-1.5 p-3 text-xs text-subtle">
              <Loader2 size={13} className="animate-spin" /> 加载中…
            </div>
          )}
          {!loading && data && data.entries.length === 0 && <div className="p-3 text-xs text-subtle">（没有子文件夹）</div>}
          {!loading &&
            data?.entries.map((e) => {
              const Icon = data.path == null ? (/^[A-Z]:[\\/]?$/i.test(e.path) ? HardDrive : Home) : Folder;
              return (
                <button
                  key={e.path}
                  type="button"
                  onClick={() => setPath(e.path)}
                  onDoubleClick={() => void choose(e.path)}
                  className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-sm hover:bg-hover"
                >
                  <Icon size={15} strokeWidth={1.75} className="shrink-0 text-muted" />
                  <span className="truncate">{e.name}</span>
                </button>
              );
            })}
        </div>
        {err && <div className="border-t border-line px-4 py-2 text-xs text-red-500">{err}</div>}
        <div className="flex items-center gap-2 border-t border-line px-4 py-3">
          <span className="min-w-0 flex-1 truncate font-mono text-[11px] text-subtle" title={data?.path ?? ""}>
            {data?.path ?? "选择一个盘符或文件夹"}
          </span>
          <Button variant="ghost" size="sm" onClick={onClose}>
            取消
          </Button>
          <Button variant="primary" size="sm" disabled={!data?.path || busy} onClick={() => data?.path && void choose(data.path)}>
            {busy && <Loader2 size={12} className="animate-spin" />}
            选择此文件夹
          </Button>
        </div>
      </div>
    </div>
  );
}
