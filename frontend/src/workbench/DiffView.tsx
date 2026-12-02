import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { MessageSquarePlus, Send, X } from "lucide-react";
import { toSplitRows, unifiedDiff } from "./diff";
import { cn } from "../components/ui";

export type DiffLayout = "unified" | "split";

export interface InlineCommentPayload {
  path: string;
  lineNo: number;
  side: "old" | "new";
  lineText: string;
  comment: string;
}

function highlightMatch(text: string, query: string): React.ReactNode {
  const q = query.trim();
  if (!q) return text || " ";
  const low = text.toLowerCase();
  const needle = q.toLowerCase();
  const parts: React.ReactNode[] = [];
  let idx = 0;
  let k = 0;
  while (idx < text.length) {
    const pos = low.indexOf(needle, idx);
    if (pos < 0) {
      parts.push(text.slice(idx));
      break;
    }
    if (pos > idx) parts.push(text.slice(idx, pos));
    parts.push(
      <mark key={k++} className="rounded bg-amber-400/45 px-0.5 text-fg dark:bg-amber-400/35">
        {text.slice(pos, pos + needle.length)}
      </mark>,
    );
    idx = pos + needle.length;
  }
  return parts.length ? parts : " ";
}

export function DiffView({
  before,
  after,
  path = "",
  layout = "unified",
  ignoreWhitespace = false,
  searchQuery = "",
  activeMatchIndex = 0,
  onMatchCountChange,
  onAddComment,
}: {
  before: string | null | undefined;
  after: string | null | undefined;
  path?: string;
  layout?: DiffLayout;
  ignoreWhitespace?: boolean;
  searchQuery?: string;
  activeMatchIndex?: number;
  onMatchCountChange?: (count: number) => void;
  onAddComment?: (payload: InlineCommentPayload) => void;
}) {
  const lines = useMemo(() => unifiedDiff(before, after, 3, ignoreWhitespace), [before, after, ignoreWhitespace]);
  const splitRows = useMemo(() => (layout === "split" ? toSplitRows(lines) : []), [layout, lines]);
  const [draftLine, setDraftLine] = useState<{ key: string; lineNo: number; side: "old" | "new"; text: string } | null>(null);
  const [commentText, setCommentText] = useState("");
  const containerRef = useRef<HTMLDivElement>(null);

  const matchKeys = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return [] as string[];
    const hits: string[] = [];
    if (layout === "split") {
      splitRows.forEach((r, idx) => {
        if (r.kind !== "row") return;
        if (r.left.text.toLowerCase().includes(q) || r.right.text.toLowerCase().includes(q)) {
          hits.push(`s-${idx}`);
        }
      });
    } else {
      lines.forEach((l, idx) => {
        if (l.kind !== "gap" && l.text.toLowerCase().includes(q)) hits.push(`u-${idx}`);
      });
    }
    return hits;
  }, [layout, lines, searchQuery, splitRows]);

  useEffect(() => {
    onMatchCountChange?.(matchKeys.length);
  }, [matchKeys.length, onMatchCountChange]);

  const activeKey = matchKeys.length ? matchKeys[((activeMatchIndex % matchKeys.length) + matchKeys.length) % matchKeys.length] : null;

  useEffect(() => {
    if (!activeKey || !containerRef.current) return;
    containerRef.current.querySelector(`[data-diff-row="${activeKey}"]`)?.scrollIntoView({ block: "center" });
  }, [activeKey]);

  if (before == null && after == null) {
    return <div className="p-4 text-xs text-subtle">二进制文件，无法显示差异。</div>;
  }
  if (lines.length === 0) {
    return <div className="p-4 text-xs text-subtle">内容没有变化。</div>;
  }

  const submitComment = () => {
    if (!draftLine || !commentText.trim() || !onAddComment) return;
    onAddComment({
      path,
      lineNo: draftLine.lineNo,
      side: draftLine.side,
      lineText: draftLine.text,
      comment: commentText.trim(),
    });
    setDraftLine(null);
    setCommentText("");
  };

  if (layout === "split") {
    return (
      <div ref={containerRef} className="overflow-x-auto font-mono text-[12px] leading-[1.6]">
        <table className="w-full table-fixed border-collapse">
          <colgroup>
            <col className="w-10" />
            <col className="w-[calc(50%-40px)]" />
            <col className="w-10" />
            <col className="w-[calc(50%-40px)]" />
          </colgroup>
          <tbody>
            {splitRows.map((row, idx) => {
              const rowKey = `s-${idx}`;
              if (row.kind === "gap") {
                return (
                  <tr key={rowKey} className="bg-hover/60 text-subtle">
                    <td colSpan={4} className="px-3 py-0.5 text-[11px]">⋯ 未改动的 {row.hidden} 行</td>
                  </tr>
                );
              }
              const isActiveMatch = activeKey === rowKey;
              const targetNo = row.right.no ?? row.left.no ?? 0;
              const targetSide: "old" | "new" = row.right.no != null ? "new" : "old";
              const targetText = row.right.no != null ? row.right.text : row.left.text;
              return (
                <Fragment key={rowKey}>
                  <tr
                    data-diff-row={rowKey}
                    className={cn("group/drow", isActiveMatch && "ring-1 ring-inset ring-amber-500/70")}
                  >
                    <td className={cn("select-none border-r border-line/60 px-1.5 text-right text-subtle", row.left.kind === "del" && "bg-red-500/15")}>
                      {row.left.no ?? ""}
                    </td>
                    <td
                      className={cn(
                        "overflow-hidden whitespace-pre-wrap break-all border-r border-line px-2",
                        row.left.kind === "del" && "bg-red-500/10",
                        row.left.kind === "empty" && "bg-soft/40",
                      )}
                    >
                      {highlightMatch(row.left.text, searchQuery)}
                    </td>
                    <td className={cn("relative select-none border-r border-line/60 px-1.5 text-right text-subtle", row.right.kind === "add" && "bg-emerald-500/15")}>
                      {onAddComment && targetNo > 0 && (
                        <button
                          type="button"
                          title={`在第 ${targetNo} 行添加行内审阅批注`}
                          onClick={() => {
                            setDraftLine({ key: rowKey, lineNo: targetNo, side: targetSide, text: targetText });
                            setCommentText("");
                          }}
                          className="absolute left-0.5 top-0.5 rounded bg-accent/90 p-0.5 text-white opacity-0 transition-opacity group-hover/drow:opacity-100"
                        >
                          <MessageSquarePlus size={10} />
                        </button>
                      )}
                      {row.right.no ?? ""}
                    </td>
                    <td
                      className={cn(
                        "overflow-hidden whitespace-pre-wrap break-all px-2",
                        row.right.kind === "add" && "bg-emerald-500/10",
                        row.right.kind === "empty" && "bg-soft/40",
                      )}
                    >
                      {highlightMatch(row.right.text, searchQuery)}
                    </td>
                  </tr>
                  {draftLine?.key === rowKey && (
                    <tr className="bg-panel">
                      <td colSpan={4} className="border-y border-accent/30 px-3 py-2 font-sans">
                        <InlineCommentBox
                          path={path}
                          lineNo={draftLine.lineNo}
                          value={commentText}
                          onChange={setCommentText}
                          onSubmit={submitComment}
                          onCancel={() => setDraftLine(null)}
                        />
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    );
  }

  return (
    <div ref={containerRef} className="overflow-x-auto font-mono text-[12px] leading-[1.6]">
      <table className="w-full border-collapse">
        <tbody>
          {lines.map((l, i) => {
            const rowKey = `u-${i}`;
            if (l.kind === "gap") {
              return (
                <tr key={rowKey} className="bg-hover/60 text-subtle">
                  <td colSpan={4} className="px-3 py-0.5 text-[11px]">⋯ 未改动的 {l.hidden} 行</td>
                </tr>
              );
            }
            const isActiveMatch = activeKey === rowKey;
            const lineNo = l.newNo ?? l.oldNo ?? 0;
            const side: "old" | "new" = l.newNo != null ? "new" : "old";
            return (
              <Fragment key={rowKey}>
                <tr
                  data-diff-row={rowKey}
                  className={cn(
                    "group/drow",
                    l.kind === "add" && "bg-emerald-500/10",
                    l.kind === "del" && "bg-red-500/10",
                    isActiveMatch && "ring-1 ring-inset ring-amber-500/70",
                  )}
                >
                  <td className="relative w-10 select-none border-r border-line/60 px-2 text-right text-subtle">
                    {onAddComment && lineNo > 0 && (
                      <button
                        type="button"
                        title={`在第 ${lineNo} 行添加行内审阅批注`}
                        onClick={() => {
                          setDraftLine({ key: rowKey, lineNo, side, text: l.text });
                          setCommentText("");
                        }}
                        className="absolute left-0.5 top-0.5 rounded bg-accent/90 p-0.5 text-white opacity-0 transition-opacity group-hover/drow:opacity-100"
                      >
                        <MessageSquarePlus size={10} />
                      </button>
                    )}
                    {l.oldNo ?? ""}
                  </td>
                  <td className="w-10 select-none border-r border-line/60 px-2 text-right text-subtle">{l.newNo ?? ""}</td>
                  <td
                    className={cn(
                      "w-5 select-none text-center",
                      l.kind === "add" && "text-emerald-600 dark:text-emerald-400",
                      l.kind === "del" && "text-red-600 dark:text-red-400",
                    )}
                  >
                    {l.kind === "add" ? "+" : l.kind === "del" ? "−" : ""}
                  </td>
                  <td className="whitespace-pre pr-4">{highlightMatch(l.text, searchQuery)}</td>
                </tr>
                {draftLine?.key === rowKey && (
                  <tr className="bg-panel">
                    <td colSpan={4} className="border-y border-accent/30 px-3 py-2 font-sans">
                      <InlineCommentBox
                        path={path}
                        lineNo={draftLine.lineNo}
                        value={commentText}
                        onChange={setCommentText}
                        onSubmit={submitComment}
                        onCancel={() => setDraftLine(null)}
                      />
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function InlineCommentBox({
  path,
  lineNo,
  value,
  onChange,
  onSubmit,
  onCancel,
}: {
  path: string;
  lineNo: number;
  value: string;
  onChange: (v: string) => void;
  onSubmit: () => void;
  onCancel: () => void;
}) {
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between text-[11.5px] text-muted">
        <span className="font-mono text-fg">审阅批注 · {path ? `${path}:L${lineNo}` : `L${lineNo}`}</span>
        <button type="button" onClick={onCancel} className="rounded p-0.5 text-subtle hover:bg-hover hover:text-fg">
          <X size={12} />
        </button>
      </div>
      <div className="flex items-center gap-1.5">
        <input
          autoFocus
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.nativeEvent.isComposing) {
              e.preventDefault();
              onSubmit();
            } else if (e.key === "Escape") {
              e.preventDefault();
              onCancel();
            }
          }}
          placeholder="写下针对该行的修改意见，回车附到输入框…"
          className="h-8 min-w-0 flex-1 rounded-lg border border-hairline-strong bg-bg px-2.5 text-[12.5px] text-fg outline-none focus:border-accent"
        />
        <button
          type="button"
          disabled={!value.trim()}
          onClick={onSubmit}
          className="inline-flex h-8 shrink-0 items-center gap-1 rounded-lg bg-fg px-2.5 text-[12px] font-medium text-bg hover:opacity-90 disabled:opacity-40"
        >
          <Send size={11.5} />
          附到输入框
        </button>
      </div>
    </div>
  );
}
