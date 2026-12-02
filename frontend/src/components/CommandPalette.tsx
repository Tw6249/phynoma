import { useEffect, useMemo, useRef, useState } from "react";
import { CornerDownLeft, Loader2, MessageSquare, Search, type LucideIcon } from "lucide-react";
import { api } from "../lib/api";
import type { Conversation } from "../lib/types";
import { relTime } from "../lib/format";
import { cn, Kbd } from "./ui";

export interface PaletteAction {
  id: string;
  label: string;
  icon: LucideIcon;
  keys?: string[];
  run: () => void;
}

type Entry =
  | { kind: "action"; key: string; a: PaletteAction }
  | { kind: "conv"; key: string; c: Conversation };

export function CommandPalette({ open, onClose, actions, conversations, onSelect }: {
  open: boolean;
  onClose: () => void;
  actions: PaletteAction[];
  conversations: Conversation[];
  onSelect: (id: string) => void;
}) {
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const [mounted, setMounted] = useState(open);
  const [closing, setClosing] = useState(false);
  const [remoteHits, setRemoteHits] = useState<Conversation[] | null>(null);
  const [searching, setSearching] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (open) {
      setMounted(true);
      setClosing(false);
      setQ("");
      setSel(0);
      setRemoteHits(null);
      requestAnimationFrame(() => inputRef.current?.focus());
      return;
    }
    if (!mounted) return;
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
      setMounted(false);
      setClosing(false);
      return;
    }
    setClosing(true);
    const t = window.setTimeout(() => {
      setMounted(false);
      setClosing(false);
    }, 135);
    return () => window.clearTimeout(t);
  }, [open, mounted]);

  // 输入关键字时触发服务端全文搜索（匹配标题、工作区、分支及历史消息正文）
  useEffect(() => {
    const trimmed = q.trim();
    if (!open || trimmed.length < 2) {
      setRemoteHits(null);
      setSearching(false);
      return;
    }
    let alive = true;
    setSearching(true);
    const timer = window.setTimeout(() => {
      api
        .searchConversations(trimmed, true, 25)
        .then((res) => {
          if (alive) setRemoteHits(res.conversations);
        })
        .catch(() => {
          if (alive) setRemoteHits(null);
        })
        .finally(() => {
          if (alive) setSearching(false);
        });
    }, 180);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [q, open]);

  const entries = useMemo<Entry[]>(() => {
    const needle = q.trim().toLowerCase();
    const hit = (s: string) => !needle || s.toLowerCase().includes(needle);
    const acts = actions.filter((a) => hit(a.label)).map<Entry>((a) => ({ kind: "action", key: `a-${a.id}`, a }));
    const sourceConvs = remoteHits ?? [...conversations]
      .sort((a, b) => b.updated_at - a.updated_at)
      .filter((c) => hit(c.title) || hit(c.workspace?.name ?? "") || hit(c.workspace?.branch ?? ""))
      .slice(0, needle ? 30 : 8);
    const convs = sourceConvs.map<Entry>((c) => ({ kind: "conv", key: `c-${c.id}`, c }));
    return [...acts, ...convs];
  }, [q, actions, conversations, remoteHits]);

  useEffect(() => setSel(0), [q]);
  useEffect(() => {
    listRef.current?.querySelector(`[data-idx="${sel}"]`)?.scrollIntoView({ block: "nearest" });
  }, [sel]);

  if (!mounted) return null;

  const run = (e: Entry | undefined) => {
    if (!e) return;
    onClose();
    if (e.kind === "action") e.a.run();
    else onSelect(e.c.id);
  };

  const firstConv = entries.findIndex((e) => e.kind === "conv");

  return (
    <div
      className={cn(
        "fixed inset-0 z-[80] flex justify-center bg-black/25 px-4 pt-[14vh] backdrop-blur-[3px]",
        closing ? "pointer-events-none animate-overlayOut" : "animate-overlay",
      )}
      onMouseDown={onClose}
    >
      <div
        className={cn(
          "flex h-fit max-h-[62vh] w-full max-w-[580px] flex-col overflow-hidden rounded-2xl border border-hairline-strong bg-panel shadow-pop",
          closing ? "animate-popOut" : "animate-popIn",
        )}
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-2.5 border-b border-hairline px-4">
          {searching ? <Loader2 size={16} className="shrink-0 animate-spin text-subtle" /> : <Search size={16} className="shrink-0 text-subtle" />}
          <input
            ref={inputRef}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="全文搜索会话、分支、消息内容，或输入命令…"
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                e.preventDefault();
                onClose();
              } else if (e.key === "ArrowDown") {
                e.preventDefault();
                setSel((s) => Math.min(s + 1, entries.length - 1));
              } else if (e.key === "ArrowUp") {
                e.preventDefault();
                setSel((s) => Math.max(s - 1, 0));
              } else if (e.key === "Enter" && !e.nativeEvent.isComposing) {
                e.preventDefault();
                run(entries[sel]);
              }
            }}
            className="h-12 min-w-0 flex-1 bg-transparent text-[14.5px] outline-none placeholder:text-subtle"
          />
          <Kbd>Esc</Kbd>
        </div>
        <div ref={listRef} className="min-h-0 flex-1 overflow-y-auto p-1.5">
          {entries.length === 0 && <div className="px-3 py-6 text-center text-[13px] text-subtle">没有匹配的结果</div>}
          {entries.map((e, i) => (
            <div key={e.key}>
              {i === 0 && e.kind === "action" && <Label>操作</Label>}
              {i === firstConv && <Label>{remoteHits ? "全文匹配会话" : "会话"}</Label>}
              <button
                type="button"
                data-idx={i}
                onMouseMove={() => setSel(i)}
                onClick={() => run(e)}
                className={cn("flex min-h-9 w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-left text-[13.5px]", i === sel && "bg-hover")}
              >
                {e.kind === "action" ? (
                  <>
                    <e.a.icon size={15} strokeWidth={1.75} className="shrink-0 text-muted" />
                    <span className="min-w-0 flex-1 truncate">{e.a.label}</span>
                    {e.a.keys && (
                      <span className="flex shrink-0 gap-0.5">
                        {e.a.keys.map((k) => (
                          <Kbd key={k}>{k}</Kbd>
                        ))}
                      </span>
                    )}
                  </>
                ) : (
                  <>
                    <MessageSquare size={15} strokeWidth={1.75} className="shrink-0 text-muted" />
                    <div className="min-w-0 flex-1">
                      <div className="truncate">{e.c.title}</div>
                      {e.c.matched_message && (
                        <div className="truncate text-[11.5px] text-subtle">{e.c.matched_message}</div>
                      )}
                    </div>
                    {e.c.workspace && <span className="max-w-[140px] shrink-0 truncate text-[12px] text-subtle">{e.c.workspace.name}</span>}
                    <span className="w-14 shrink-0 text-right text-[11.5px] text-subtle">{relTime(e.c.updated_at)}</span>
                  </>
                )}
                {i === sel && <CornerDownLeft size={13} className="shrink-0 text-subtle" />}
              </button>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function Label({ children }: { children: React.ReactNode }) {
  return <div className="px-2.5 pb-1 pt-2 text-[11.5px] font-medium text-subtle">{children}</div>;
}
