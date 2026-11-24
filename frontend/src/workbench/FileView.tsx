import { lazy, Suspense, useEffect, useRef } from "react";
import { AlertTriangle, Code2, ExternalLink, Eye, Globe, Loader2, RotateCw, Save, X } from "lucide-react";
import { previewUrl } from "../lib/api";
import { getHost } from "../lib/desktop";
import { Markdown } from "../components/Markdown";
import { useDialog } from "../components/DialogProvider";
import { Button, cn } from "../components/ui";
import { useWorkbench, type OpenFile } from "./WorkbenchContext";
import { fileIcon } from "./FileTree";

const CodeEditor = lazy(() => import("./CodeEditor"));

const isMd = (p: string) => /\.(md|markdown|mdx)$/i.test(p);
const isHtml = (p: string) => /\.html?$/i.test(p);

export function FileTabs() {
  const wb = useWorkbench();
  const dlg = useDialog();
  const scrollerRef = useRef<HTMLDivElement>(null);
  const tabRefs = useRef<Map<string, HTMLDivElement>>(new Map());

  useEffect(() => {
    if (!wb.activePath) return;
    tabRefs.current
      .get(wb.activePath)
      ?.scrollIntoView({ block: "nearest", inline: "nearest", container: "nearest" } as ScrollIntoViewOptions);
  }, [wb.activePath]);

  if (wb.files.length === 0) return null;
  return (
    <div
      ref={scrollerRef}
      onWheel={(e) => {
        const el = scrollerRef.current;
        if (!el || el.scrollWidth <= el.clientWidth) return;
        if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) el.scrollLeft += e.deltaY;
      }}
      className="tab-scroller flex shrink-0 border-b border-hairline bg-sidebar/60"
    >
      {wb.files.map((f) => {
        const Icon = fileIcon(f.path);
        const active = f.path === wb.activePath;
        const name = f.path.split("/").pop();
        return (
          <div
            key={f.path}
            ref={(el) => {
              if (el) tabRefs.current.set(f.path, el);
              else tabRefs.current.delete(f.path);
            }}
            title={f.path}
            onClick={() => wb.setActivePath(f.path)}
            onAuxClick={(e) => e.button === 1 && wb.closeFile(f.path)}
            className={cn(
              "group flex h-8 max-w-[200px] shrink-0 snap-start cursor-pointer items-center gap-1.5 border-r border-hairline pl-2.5 pr-1 text-[12.5px] transition-colors",
              active ? "bg-bg text-fg" : "text-muted hover:bg-hover/60",
            )}
          >
            <Icon size={13} className="shrink-0 text-subtle" />
            <span className="truncate">{name}</span>
            <button
              type="button"
              title={f.draft != null ? "有未保存的修改" : "关闭"}
              onClick={async (e) => {
                e.stopPropagation();
                if (f.draft != null) {
                  const ok = await dlg.confirm({
                    title: `关闭「${name}」？`,
                    description: "此文件有尚未保存的修改，关闭后未保存内容将丢失。",
                    confirmLabel: "不保存并关闭",
                    danger: true,
                  });
                  if (!ok) return;
                }
                wb.closeFile(f.path);
              }}
              className="flex h-5 w-5 shrink-0 items-center justify-center rounded hover:bg-line"
            >
              {f.draft != null ? (
                <span className="h-2 w-2 rounded-full bg-fg group-hover:hidden" />
              ) : null}
              <X size={12} className={cn(f.draft != null ? "hidden group-hover:block" : active ? "" : "opacity-0 group-hover:opacity-100")} />
            </button>
          </div>
        );
      })}
    </div>
  );
}

export function FileView() {
  const wb = useWorkbench();
  const f = wb.files.find((x) => x.path === wb.activePath);
  if (!f) {
    return (
      <div className="flex h-full items-center justify-center p-6 text-center text-xs text-subtle">
        在左侧文件树中选择文件，或在对话里点击文件路径。
      </div>
    );
  }
  return <OneFile key={f.path} f={f} />;
}

function OneFile({ f }: { f: OpenFile }) {
  const wb = useWorkbench();
  const dlg = useDialog();
  const ws = wb.workspace;
  const file = f.file;
  const text = f.draft ?? file?.content ?? "";
  const md = isMd(f.path);
  const html = isHtml(f.path);
  const previewable = (md || html) && file?.kind === "text";
  const showPreview = previewable && f.mode === "preview";
  const dirty = f.draft != null;

  const save = async () => {
    const r = await wb.saveFile(f.path);
    if (r === "conflict") {
      /* 冲突提示由横幅处理 */
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex h-9 shrink-0 items-center gap-1 border-b border-line px-2 text-xs">
        <span className="min-w-0 flex-1 truncate font-mono text-[11.5px] text-muted" title={f.path}>{f.path}</span>
        {previewable && (
          <div className="flex h-6 shrink-0 items-center rounded-md border border-line p-0.5">
            <button
              type="button"
              onClick={() => wb.setMode(f.path, "preview")}
              className={cn("flex h-5 shrink-0 items-center gap-1 whitespace-nowrap rounded px-1.5", f.mode === "preview" ? "bg-hover text-fg" : "text-muted hover:text-fg")}
            >
              <Eye size={12} /> 预览
            </button>
            <button
              type="button"
              onClick={() => wb.setMode(f.path, "source")}
              className={cn("flex h-5 shrink-0 items-center gap-1 whitespace-nowrap rounded px-1.5", f.mode === "source" ? "bg-hover text-fg" : "text-muted hover:text-fg")}
            >
              <Code2 size={12} /> 源码
            </button>
          </div>
        )}
        {html && ws && (
          <button
            type="button"
            title="在浏览器标签中打开"
            onClick={() => {
              const raw = previewUrl(ws.id, f.path);
              const full = /^https?:\/\//i.test(raw) ? raw : new URL(raw, window.location.origin).toString();
              wb.openBrowser(full);
            }}
            className="shrink-0 rounded p-1 text-muted hover:bg-hover hover:text-fg"
          >
            <Globe size={14} />
          </button>
        )}
        {html && ws && (
          <button
            type="button"
            title="在外部浏览器打开"
            onClick={() => {
              const raw = previewUrl(ws.id, f.path);
              const full = /^https?:\/\//i.test(raw) ? raw : new URL(raw, window.location.origin).toString();
              const host = getHost();
              if (host?.openExternal) void host.openExternal(full);
              else window.open(full, "_blank", "noreferrer");
            }}
            className="shrink-0 rounded p-1 text-muted hover:bg-hover hover:text-fg"
          >
            <ExternalLink size={14} />
          </button>
        )}
        {ws && getHost()?.openInEditor && (
          <button
            type="button"
            title="在 VS Code 编辑器中打开"
            onClick={() => {
              const sep = ws.path.includes("\\") ? "\\" : "/";
              const abs = `${ws.path.replace(/[\\/]+$/, "")}${sep}${f.path.replace(/\//g, sep)}`;
              void getHost()?.openInEditor?.(abs);
            }}
            className="flex h-6 shrink-0 items-center gap-1 whitespace-nowrap rounded px-1.5 text-[11px] text-muted hover:bg-hover hover:text-fg"
          >
            <Code2 size={12.5} />
            <span>VS Code</span>
          </button>
        )}
        <button
          type="button"
          title="从磁盘重新加载"
          onClick={async () => {
            if (dirty) {
              const ok = await dlg.confirm({
                title: "放弃未保存的修改？",
                description: "从磁盘重新加载将覆盖当前未保存的编辑内容。",
                confirmLabel: "放弃并重载",
                danger: true,
              });
              if (!ok) return;
            }
            void wb.reloadFile(f.path);
          }}
          className="shrink-0 rounded p-1 text-muted hover:bg-hover hover:text-fg"
        >
          <RotateCw size={13} />
        </button>
        {file?.kind === "text" && (
          <Button size="sm" variant={dirty ? "primary" : "ghost"} disabled={!dirty || f.saving} onClick={() => void save()} title="保存（Ctrl+S）">
            {f.saving ? <Loader2 size={12} className="animate-spin" /> : <Save size={12} />}
            保存
          </Button>
        )}
      </div>

      {f.conflict && (
        <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-amber-500/30 bg-amber-500/10 px-3 py-1.5 text-xs text-amber-800 dark:text-amber-200">
          <AlertTriangle size={13} />
          <span className="flex-1">文件已在磁盘上被修改（可能是智能体改的），而你有未保存的修改。</span>
          <Button size="sm" variant="outline" onClick={() => void wb.reloadFile(f.path)}>
            重新加载
          </Button>
          <Button size="sm" variant="outline" onClick={() => void wb.saveFile(f.path, true)}>
            用我的版本覆盖
          </Button>
        </div>
      )}

      <div className="min-h-0 flex-1 overflow-hidden">
        {f.loading && !file ? (
          <div className="flex h-full items-center justify-center text-xs text-subtle">
            <Loader2 size={14} className="mr-1.5 animate-spin" /> 加载中…
          </div>
        ) : f.error ? (
          <div className="p-4 text-xs text-red-500">{f.error}</div>
        ) : !file ? null : file.kind === "image" && ws ? (
          <div className="flex h-full items-center justify-center overflow-auto bg-[repeating-conic-gradient(rgb(var(--hover))_0%_25%,transparent_0%_50%)] bg-[length:16px_16px] p-4">
            <img src={previewUrl(ws.id, f.path, file.mtime)} alt={f.path} className="max-h-full max-w-full object-contain shadow" />
          </div>
        ) : file.kind === "binary" ? (
          <div className="flex h-full items-center justify-center p-6 text-center text-xs text-subtle">
            二进制或过大的文件（{Math.round(file.size / 1024)} KB），无法预览。
          </div>
        ) : showPreview && md ? (
          <div className="h-full overflow-y-auto px-6 py-5">
            <Markdown text={text} />
          </div>
        ) : showPreview && html && ws ? (
          <div className="flex h-full flex-col">
            {dirty && (
              <div className="shrink-0 bg-hover px-3 py-1 text-[11px] text-muted">预览显示的是磁盘上已保存的版本，保存后刷新。</div>
            )}
            <iframe
              title={f.path}
              src={previewUrl(ws.id, f.path, file.mtime)}
              sandbox="allow-scripts allow-forms allow-popups allow-modals"
              className="min-h-0 w-full flex-1 border-0 bg-white"
            />
          </div>
        ) : (
          <Suspense fallback={<div className="p-4 text-xs text-subtle">正在加载编辑器…</div>}>
            <CodeEditor
              path={f.path}
              value={text}
              language={file.language}
              onChange={(v) => wb.setDraft(f.path, v === (file.content ?? "") ? null : v)}
              onSave={() => void save()}
            />
          </Suspense>
        )}
      </div>
    </div>
  );
}
