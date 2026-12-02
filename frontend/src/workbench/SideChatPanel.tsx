import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowUp, CornerUpLeft, Loader2, MessageSquarePlus, MessagesSquare, Plus, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { loadConfig } from "../lib/config";
import type { Conversation, RunEvent, RunRow } from "../lib/types";
import { useRunStream } from "../hooks/useRunStream";
import { Markdown } from "../components/Markdown";
import { cn } from "../components/ui";
import { useWorkbench } from "./WorkbenchContext";

export function SideChatPanel({ active = true }: { active?: boolean }) {
  const wb = useWorkbench();
  const parentId = wb.conversationId;
  const [sideChats, setSideChats] = useState<Conversation[]>([]);
  const [activeSideId, setActiveSideId] = useState<string | null>(null);
  const [runs, setRuns] = useState<RunRow[]>([]);
  const [eventsByRun, setEventsByRun] = useState<Record<string, RunEvent[]>>({});
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [loading, setLoading] = useState(false);
  const lastHandledNonce = useRef(0);
  const bottomRef = useRef<HTMLDivElement>(null);

  const loadList = useCallback(async () => {
    if (!parentId) {
      setSideChats([]);
      setActiveSideId(null);
      setRuns([]);
      return;
    }
    try {
      const res = await api.sideChats(parentId);
      setSideChats(res.side_chats);
      setActiveSideId((cur) => {
        if (cur && res.side_chats.some((c) => c.id === cur)) return cur;
        return res.side_chats[0]?.id ?? null;
      });
    } catch {
      /* ignore */
    }
  }, [parentId]);

  const loadDetail = useCallback(async (scId: string) => {
    setLoading(true);
    try {
      const res = await api.conversation(scId, true);
      setRuns(res.runs);
      setEventsByRun(res.events_by_run ?? {});
    } catch {
      setRuns([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!active) return;
    void loadList();
  }, [active, loadList]);

  useEffect(() => {
    if (activeSideId) void loadDetail(activeSideId);
    else setRuns([]);
  }, [activeSideId, loadDetail]);

  // 响应从主输入框发出的 `/side <question>` 或 `/btw <question>`
  useEffect(() => {
    const req = wb.sideChatFocus;
    if (!req.nonce || req.nonce === lastHandledNonce.current || !parentId) return;
    lastHandledNonce.current = req.nonce;
    if (req.sideChatId) {
      setActiveSideId(req.sideChatId);
      return;
    }
    if (req.question && req.question.trim()) {
      void (async () => {
        setSending(true);
        try {
          const cfg = { ...(loadConfig() ?? (await api.defaults())), mode: "direct" };
          const res = await api.createSideChat(parentId, { question: req.question!.trim(), config: cfg });
          await loadList();
          setActiveSideId(res.side_chat.id);
          await loadDetail(res.side_chat.id);
        } catch (e) {
          wb.toast(e instanceof Error ? e.message : String(e));
        } finally {
          setSending(false);
        }
      })();
    }
  }, [wb.sideChatFocus, parentId, loadList, loadDetail, wb]);

  const createNew = async () => {
    if (!parentId) return;
    try {
      const res = await api.createSideChat(parentId, { title: "侧边提问" });
      await loadList();
      setActiveSideId(res.side_chat.id);
    } catch (e) {
      wb.toast(e instanceof Error ? e.message : String(e));
    }
  };

  const deleteSide = async (id: string) => {
    try {
      await api.deleteConversation(id);
      if (activeSideId === id) setActiveSideId(null);
      await loadList();
    } catch (e) {
      wb.toast(e instanceof Error ? e.message : String(e));
    }
  };

  const send = async () => {
    const text = input.trim();
    if (!text || !parentId || sending) return;
    setSending(true);
    setInput("");
    try {
      const cfg = { ...(loadConfig() ?? (await api.defaults())), mode: "direct" };
      let targetId = activeSideId;
      if (!targetId) {
        const created = await api.createSideChat(parentId, { question: text, config: cfg });
        targetId = created.side_chat.id;
        await loadList();
        setActiveSideId(targetId);
        await loadDetail(targetId);
      } else {
        await api.startRun(targetId, text, cfg);
        await loadDetail(targetId);
      }
      requestAnimationFrame(() => bottomRef.current?.scrollIntoView({ block: "end" }));
    } catch (e) {
      setInput(text);
      wb.toast(e instanceof Error ? e.message : String(e));
    } finally {
      setSending(false);
    }
  };

  const bringBack = (question: string, answer: string) => {
    const title = sideChats.find((c) => c.id === activeSideId)?.title || "侧边提问";
    wb.addContextChip({
      kind: "side_chat",
      label: `侧聊结论 · ${title.slice(0, 18)}`,
      content: `### 来自侧边提问「${title}」的结论\n**问题**：${question}\n**结论**：\n${answer}`,
      meta: { sourceTitle: title },
    });
    wb.toast("已将侧边提问结论带回主输入框");
  };

  if (!parentId) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-2 p-6 text-center text-xs text-subtle">
        <MessagesSquare size={20} className="text-subtle" />
        <p>请先进入或开始一个主会话，再发起不污染主上下文的侧边提问（支持在输入框直接输入 <code className="font-mono">/side 问题</code>）。</p>
      </div>
    );
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* 顶部侧聊标签栏 */}
      <div className="flex shrink-0 items-center gap-1 border-b border-hairline px-2 py-1.5">
        <div className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto">
          {sideChats.map((sc) => (
            <div
              key={sc.id}
              className={cn(
                "group inline-flex max-w-[160px] shrink-0 items-center gap-1 rounded-md px-2 py-1 text-[12px] transition-colors",
                activeSideId === sc.id ? "bg-panel font-medium text-fg shadow-pill" : "text-muted hover:bg-hover hover:text-fg",
              )}
            >
              <button type="button" onClick={() => setActiveSideId(sc.id)} className="min-w-0 truncate">
                {sc.title}
              </button>
              <button
                type="button"
                title="删除此侧聊"
                onClick={() => void deleteSide(sc.id)}
                className="rounded p-0.5 text-subtle opacity-0 hover:text-red-500 group-hover:opacity-100"
              >
                <Trash2 size={10.5} />
              </button>
            </div>
          ))}
        </div>
        <button
          type="button"
          onClick={() => void createNew()}
          title="新建侧边提问"
          className="inline-flex h-7 shrink-0 items-center gap-1 rounded-md border border-hairline px-2 text-[11.5px] text-muted hover:bg-hover hover:text-fg"
        >
          <Plus size={12} />
          新建
        </button>
      </div>

      {/* 对话区 */}
      <div className="min-h-0 flex-1 overflow-y-auto px-3 py-3 space-y-4">
        {loading && runs.length === 0 && (
          <div className="flex items-center justify-center py-8 text-subtle">
            <Loader2 size={16} className="animate-spin" />
          </div>
        )}
        {!loading && runs.length === 0 && (
          <div className="flex flex-col items-center justify-center gap-2 py-10 text-center text-[12px] text-subtle">
            <MessageSquarePlus size={18} />
            <p className="max-w-[260px] leading-5">
              侧边提问自动继承主线程上下文与工作区，不会污染主线历史；得出结论后可一键「带回主对话」。
            </p>
          </div>
        )}
        {runs.map((r) => (
          <SideChatTurn
            key={r.id}
            run={r}
            initialEvents={eventsByRun[r.id]}
            onBringBack={(ans) => bringBack(r.message, ans)}
          />
        ))}
        <div ref={bottomRef} />
      </div>

      {/* 输入栏 */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void send();
        }}
        className="flex shrink-0 items-center gap-1.5 border-t border-hairline p-2"
      >
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="顺便问一句（不污染主会话）…"
          className="h-8 min-w-0 flex-1 rounded-lg border border-hairline-strong bg-bg px-2.5 text-[12.5px] outline-none focus:border-accent"
        />
        <button
          type="submit"
          disabled={!input.trim() || sending}
          className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-fg text-bg hover:opacity-90 disabled:opacity-35"
        >
          {sending ? <Loader2 size={13} className="animate-spin" /> : <ArrowUp size={14} />}
        </button>
      </form>
    </div>
  );
}

function SideChatTurn({
  run,
  initialEvents,
  onBringBack,
}: {
  run: RunRow;
  initialEvents?: RunEvent[];
  onBringBack: (answer: string) => void;
}) {
  const { state } = useRunStream(run.id, run.status, undefined, initialEvents);
  const streamed = state.steps.map((s) => s.text).filter(Boolean).join("\n\n");
  const answer = state.finalOutput || streamed || run.final_output || "";
  const isRunning = state.status === "running";

  return (
    <div className="space-y-2 text-[13px]">
      <div className="ml-auto max-w-[90%] rounded-xl border border-hairline bg-soft/85 px-3 py-1.5 text-[12.5px] leading-5">
        {run.message}
      </div>
      <div className="space-y-1.5">
        {answer ? (
          <Markdown text={answer} compact streaming={isRunning} />
        ) : isRunning ? (
          <div className="inline-flex items-center gap-1.5 text-[12px] text-subtle">
            <Loader2 size={12} className="animate-spin" />
            思考中…
          </div>
        ) : state.error ? (
          <div className="text-[12px] text-red-600 dark:text-red-400">{state.error}</div>
        ) : null}
        {!isRunning && answer.trim() && (
          <button
            type="button"
            onClick={() => onBringBack(answer.trim())}
            className="inline-flex items-center gap-1 rounded-md border border-hairline bg-panel px-2 py-0.5 text-[11px] font-medium text-muted hover:bg-hover hover:text-fg"
          >
            <CornerUpLeft size={11} />
            带回主对话
          </button>
        )}
      </div>
    </div>
  );
}
