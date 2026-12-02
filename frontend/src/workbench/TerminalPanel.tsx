import { useEffect, useMemo, useRef, useState } from "react";
import { Bot, Eraser, Square, TerminalSquare, User } from "lucide-react";
import { api, subscribeEventStream } from "../lib/api";
import { cn } from "../components/ui";
import { useWorkbench } from "./WorkbenchContext";

interface Entry {
  key: string;
  source: "user" | "agent";
  command: string;
  output: string;
  exitCode: number | null | undefined;
  running: boolean;
  ts: number; // 秒
  termId?: string;
  note?: string;
}

// eslint-disable-next-line no-control-regex
const ANSI = /\x1b\[[0-9;?]*[ -/]*[@-~]/g;
export const stripAnsi = (s: string) => s.replace(ANSI, "");

export function TerminalPanel({ visible }: { visible: boolean }) {
  const wb = useWorkbench();
  const ws = wb.workspace;
  const [entries, setEntries] = useState<Entry[]>([]);
  const [input, setInput] = useState("");
  const [hist, setHist] = useState<string[]>([]);
  const [hIdx, setHIdx] = useState<number | null>(null);
  const [clearedAt, setClearedAt] = useState(0);
  const sources = useRef<Record<string, () => void>>({});
  const bottom = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    setEntries([]);
    setClearedAt(0);
  }, [ws?.id]);

  useEffect(() => () => Object.values(sources.current).forEach((stop) => stop()), []);

  const attachExisting = (id: string, command: string) => {
    const key = `script-${id}`;
    setEntries((es) => (es.some((e) => e.key === key) ? es : [...es, {
      key, source: "user", command, output: "", exitCode: undefined, running: true, ts: Date.now() / 1000, termId: id,
    }]));
    let stopStream: (() => void) | null = null;
    stopStream = subscribeEventStream(
      `/api/terminal/${id}/events`,
      ["output", "exit"],
      (type, rawData) => {
        if (type === "output") {
          try {
            const d = JSON.parse(rawData);
            patch(key, (e) => ({ output: e.output + stripAnsi(d.text ?? "") }));
          } catch {
            /* ignore */
          }
        } else if (type === "exit") {
          let code: number | null = null;
          let killed = false;
          let ms: number | null = null;
          try {
            const d = JSON.parse(rawData);
            code = d.code ?? null;
            killed = !!d.killed;
            ms = typeof d.ms === "number" ? d.ms : null;
          } catch {
            /* ignore */
          }
          const took = ms != null ? ` · ${(ms / 1000).toFixed(ms < 10000 ? 1 : 0)}s` : "";
          patch(key, { exitCode: code, running: false, note: killed ? `已终止（退出码 ${code ?? "?"}）` : `退出码 ${code ?? "?"}${took}` });
          stopStream?.();
          delete sources.current[key];
        }
      },
      () => {
        stopStream?.();
        delete sources.current[key];
        patch(key, (e) => (e.running ? { running: false, note: "连接中断" } : {}));
      },
    );
    sources.current[key] = stopStream;
  };

  useEffect(() => {
    const trig = wb.externalTerminalTrigger;
    if (!trig) return;
    attachExisting(trig.id, trig.command);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wb.externalTerminalTrigger?.nonce]);

  const patch = (key: string, p: Partial<Entry> | ((e: Entry) => Partial<Entry>)) =>
    setEntries((es) => es.map((e) => (e.key === key ? { ...e, ...(typeof p === "function" ? p(e) : p) } : e)));

  const agent = useMemo<Entry[]>(
    () =>
      Object.values(wb.agentCommands)
        .flat()
        .map((c) => ({
          key: `agent-${c.key}`, source: "agent" as const, command: c.command, output: c.output, exitCode: c.exitCode,
          running: c.status === "running" || c.status === "awaiting_approval", ts: c.ts,
          note: c.status === "denied" ? "已拒绝执行" : c.status === "awaiting_approval" ? "等待批准" : undefined,
        })),
    [wb.agentCommands],
  );

  const all = useMemo(
    () => [...entries, ...agent].filter((e) => e.ts >= clearedAt).sort((a, b) => a.ts - b.ts),
    [entries, agent, clearedAt],
  );

  useEffect(() => {
    if (visible) bottom.current?.scrollIntoView({ block: "end" });
  }, [all, visible]);

  useEffect(() => {
    if (visible) inputRef.current?.focus();
  }, [visible]);

  const run = async (command: string) => {
    if (!ws || !command.trim()) return;
    const key = `user-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    setEntries((es) => [...es, { key, source: "user", command, output: "", exitCode: undefined, running: true, ts: Date.now() / 1000 }]);
    setHist((h) => (h[h.length - 1] === command ? h : [...h, command].slice(-100)));
    setHIdx(null);
    try {
      const { id } = await api.runCommand(ws.id, command);
      patch(key, { termId: id });
      let stopStream: (() => void) | null = null;
      stopStream = subscribeEventStream(
        `/api/terminal/${id}/events`,
        ["output", "exit"],
        (type, rawData) => {
          if (type === "output") {
            try {
              const d = JSON.parse(rawData);
              patch(key, (e) => ({ output: e.output + stripAnsi(d.text ?? "") }));
            } catch {
              /* ignore */
            }
          } else if (type === "exit") {
            let code: number | null = null;
            let killed = false;
            let ms: number | null = null;
            try {
              const d = JSON.parse(rawData);
              code = d.code ?? null;
              killed = !!d.killed;
              ms = typeof d.ms === "number" ? d.ms : null;
            } catch {
              /* ignore */
            }
            const took = ms != null ? ` · ${(ms / 1000).toFixed(ms < 10000 ? 1 : 0)}s` : "";
            patch(key, { exitCode: code, running: false, note: killed ? `已终止（退出码 ${code ?? "?"}）` : `退出码 ${code ?? "?"}${took}` });
            stopStream?.();
            delete sources.current[key];
          }
        },
        () => {
          stopStream?.();
          delete sources.current[key];
          patch(key, (e) => (e.running ? { running: false, note: "连接中断" } : {}));
        },
      );
      sources.current[key] = stopStream;
    } catch (e) {
      patch(key, { running: false, exitCode: null, note: e instanceof Error ? e.message : String(e) });
    }
  };

  const kill = async (e: Entry) => {
    if (e.termId) await api.killCommand(e.termId).catch(() => undefined);
  };

  if (!ws) {
    return <div className="flex h-full items-center justify-center p-6 text-xs text-subtle">当前会话没有绑定工作区，无法使用终端。</div>;
  }

  return (
    <div className="flex h-full min-h-0 flex-col bg-[#0f1115] text-[#d7dae0]" onClick={() => inputRef.current?.focus()}>
      <div className="flex h-8 shrink-0 items-center gap-2 border-b border-white/10 px-3 text-[11px] text-white/50">
        <TerminalSquare size={13} className="shrink-0" />
        <span className="min-w-0 flex-1 truncate font-mono" title={ws.path}>{ws.path}</span>
        <span className="panel-wide-only shrink-0 whitespace-nowrap">每条命令单独执行（PowerShell），不是交互式终端</span>
        <button
          type="button"
          title="清屏"
          onClick={(e) => {
            e.stopPropagation();
            setEntries((es) => es.filter((x) => x.running));
            setClearedAt(Date.now() / 1000);
          }}
          className="shrink-0 rounded p-1 hover:bg-white/10 hover:text-white"
        >
          <Eraser size={13} />
        </button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-3 py-2 font-mono text-[12px] leading-[1.55]">
        {all.length === 0 && <div className="text-white/35">在下方输入命令，回车执行。智能体执行的命令也会显示在这里。</div>}
        {all.map((e) => (
          <div key={e.key} className={cn("mb-2", e.source === "agent" && "opacity-70")}>
            <div className="flex items-center gap-1.5">
              {e.source === "agent" ? (
                <span className="inline-flex items-center gap-0.5 rounded bg-white/10 px-1 text-[10px] text-white/60"><Bot size={10} />智能体</span>
              ) : (
                <span className="inline-flex items-center gap-0.5 rounded bg-sky-500/20 px-1 text-[10px] text-sky-300"><User size={10} />你</span>
              )}
              <span className="text-emerald-400">❯</span>
              <span className="min-w-0 flex-1 whitespace-pre-wrap break-all text-white">{e.command}</span>
              {e.running && e.source === "user" && (
                <button
                  type="button"
                  title="终止"
                  onClick={(ev) => {
                    ev.stopPropagation();
                    void kill(e);
                  }}
                  className="inline-flex items-center gap-1 rounded border border-white/15 px-1.5 text-[10px] text-white/70 hover:bg-white/10"
                >
                  <Square size={8} fill="currentColor" /> 终止
                </button>
              )}
            </div>
            {e.output && <pre className="mt-0.5 whitespace-pre-wrap break-all text-[#c9ccd3]">{e.output}</pre>}
            <div className="mt-0.5 text-[10.5px] text-white/35">
              {e.note ? e.note : e.running ? "运行中…" : e.exitCode != null ? `退出码 ${e.exitCode}` : ""}
            </div>
          </div>
        ))}
        <div ref={bottom} />
      </div>
      <form
        className="flex shrink-0 items-center gap-2 border-t border-white/10 px-3 py-2"
        onSubmit={(e) => {
          e.preventDefault();
          const c = input;
          setInput("");
          void run(c);
        }}
      >
        <span className="font-mono text-[12px] text-emerald-400">❯</span>
        <input
          ref={inputRef}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "ArrowUp" && hist.length) {
              e.preventDefault();
              const i = hIdx == null ? hist.length - 1 : Math.max(0, hIdx - 1);
              setHIdx(i);
              setInput(hist[i]);
            } else if (e.key === "ArrowDown" && hIdx != null) {
              e.preventDefault();
              const i = hIdx + 1;
              if (i >= hist.length) {
                setHIdx(null);
                setInput("");
              } else {
                setHIdx(i);
                setInput(hist[i]);
              }
            }
          }}
          placeholder="输入命令，回车执行（↑↓ 翻历史）"
          spellCheck={false}
          className="min-w-0 flex-1 bg-transparent font-mono text-[12px] text-white outline-none placeholder:text-white/30"
        />
      </form>
    </div>
  );
}
