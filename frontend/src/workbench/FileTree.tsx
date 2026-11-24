import { useCallback, useEffect, useState } from "react";
import { ChevronDown, ChevronRight, File, FileCode2, FileImage, FileText, Folder, FolderOpen, RefreshCw } from "lucide-react";
import { api } from "../lib/api";
import type { FsEntry } from "../lib/types";
import { cn } from "../components/ui";
import { useWorkbench } from "./WorkbenchContext";

const CODE = /\.(py|js|jsx|ts|tsx|json|css|scss|html?|vue|rs|go|java|c|cpp|h|hpp|sh|ps1|ya?ml|toml|sql|rb|lua)$/i;
const IMG = /\.(png|jpe?g|gif|webp|svg|ico|bmp)$/i;
const DOC = /\.(md|markdown|mdx|txt|rst)$/i;

export function fileIcon(name: string) {
  if (IMG.test(name)) return FileImage;
  if (DOC.test(name)) return FileText;
  if (CODE.test(name)) return FileCode2;
  return File;
}

export function FileTree() {
  const wb = useWorkbench();
  const ws = wb.workspace;
  const [expanded, setExpanded] = useState<Set<string>>(new Set([""]));
  const [children, setChildren] = useState<Record<string, FsEntry[]>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});

  const load = useCallback(async (dir: string) => {
    if (!ws) return;
    try {
      const r = await api.tree(ws.id, dir);
      setChildren((c) => ({ ...c, [dir]: r.entries }));
      setErrors((e) => {
        if (!(dir in e)) return e;
        const n = { ...e };
        delete n[dir];
        return n;
      });
    } catch (e) {
      setErrors((x) => ({ ...x, [dir]: e instanceof Error ? e.message : String(e) }));
    }
  }, [ws]);

  // 工作区切换：重置
  useEffect(() => {
    setExpanded(new Set([""]));
    setChildren({});
    setErrors({});
  }, [ws?.id]);

  // 首次加载与文件变化后刷新所有已展开的文件夹
  useEffect(() => {
    if (!ws) return;
    for (const dir of expanded) void load(dir);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ws?.id, wb.treeVersion, load]);

  const toggle = (dir: string) => {
    setExpanded((s) => {
      const n = new Set(s);
      if (n.has(dir)) n.delete(dir);
      else {
        n.add(dir);
        if (!children[dir]) void load(dir);
      }
      return n;
    });
  };

  if (!ws) return null;

  const render = (dir: string, depth: number) => {
    const items = children[dir];
    if (errors[dir]) return <div className="px-3 py-1 text-xs text-red-500" style={{ paddingLeft: 12 + depth * 14 }}>{errors[dir]}</div>;
    if (!items) return <div className="px-3 py-1 text-xs text-subtle" style={{ paddingLeft: 12 + depth * 14 }}>加载中…</div>;
    if (items.length === 0 && depth > 0) return <div className="py-1 text-xs text-subtle" style={{ paddingLeft: 12 + depth * 14 }}>（空）</div>;
    return items.map((e) => {
      const open = expanded.has(e.path);
      const active = wb.activePath === e.path && wb.tab === "files";
      const Icon = e.type === "dir" ? (open ? FolderOpen : Folder) : fileIcon(e.name);
      return (
        <div key={e.path}>
          <button
            type="button"
            title={e.path}
            onClick={() => (e.type === "dir" ? toggle(e.path) : wb.openFile(e.path))}
            className={cn(
              "flex w-full items-center gap-1 rounded-md py-[3px] pr-2 text-left text-[13px] hover:bg-hover",
              active && "bg-hover font-medium",
            )}
            style={{ paddingLeft: 6 + depth * 14 }}
          >
            {e.type === "dir" ? (
              open ? <ChevronDown size={13} className="shrink-0 text-subtle" /> : <ChevronRight size={13} className="shrink-0 text-subtle" />
            ) : (
              <span className="w-[13px] shrink-0" />
            )}
            <Icon size={14} className={cn("shrink-0", e.type === "dir" ? "text-sky-500" : "text-subtle")} />
            <span className="truncate">{e.name}</span>
          </button>
          {e.type === "dir" && open && render(e.path, depth + 1)}
        </div>
      );
    });
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center gap-1 px-3 pb-1 pt-2 text-[11px] font-medium uppercase tracking-wide text-subtle">
        <span className="min-w-0 flex-1 truncate" title={ws.path}>{ws.name}</span>
        <button type="button" title="刷新" onClick={() => wb.refreshAll()} className="rounded p-1 hover:bg-hover hover:text-fg">
          <RefreshCw size={12} />
        </button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-1.5 pb-2">{render("", 0)}</div>
    </div>
  );
}
