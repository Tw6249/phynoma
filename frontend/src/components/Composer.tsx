import { memo, useEffect, useMemo, useRef, useState, type ClipboardEvent } from "react";
import {
  Archive, ArrowUp, AtSign, Bookmark, ChevronDown, Clock, Compass, CornerUpLeft, Cpu, FileText, FolderOpen,
  ImagePlus, ListOrdered, MessageSquare, MessageSquareQuote, Pause, Pencil, Pin, Play, Plus, Puzzle, Send, Shield,
  ShieldAlert, ShieldCheck, SlidersHorizontal, Square, Target, Trash2, X,
} from "lucide-react";
import { api } from "../lib/api";
import { storageGet, storageSet } from "../lib/config";
import { useExtensions } from "../lib/extensions";
import type {
  ComposerContextChip, Conversation, EngineInfo, ImageAttachment, Lineup, ModeOptionSpec, ModeSpec,
  ModelInfo, Permission, Preset, QueuedMessage, RoleConfig, RunConfig, Workspace,
} from "../lib/types";
import { roleMeta } from "../lib/roles";
import { modeIcon } from "../modes/iconMap";
import { FALLBACK_MODES, getOptionValue, optionPatch, switchModePatch } from "../modes/useModes";
import { fileIcon } from "../workbench/FileTree";
import { useWorkbench } from "../workbench/WorkbenchContext";
import type { GatewayTab } from "./GatewayModal";
import { EFFORT_CN, ModelPicker, readLineupRole, RoleBar, writeLineupRole } from "./RoleBar";
import { Button, cn, MenuItem, MenuLabel, MenuSeparator, Popover, Segmented, Switch } from "./ui";

const STASH_KEY = "studio.composer.stash.v1";
const FOLLOW_UP_KEY = "studio.composer.followUp";
const LARGE_PASTE_THRESHOLD = 24_000;

interface StashEntry {
  id: string;
  text: string;
  attachments: string[];
  chips: ComposerContextChip[];
  savedAt: number;
}

function loadStashes(): StashEntry[] {
  try {
    const raw = storageGet(STASH_KEY);
    if (!raw) return [];
    const arr = JSON.parse(raw);
    return Array.isArray(arr) ? arr.slice(0, 50) : [];
  } catch {
    return [];
  }
}

function saveStashes(items: StashEntry[]): void {
  try {
    storageSet(STASH_KEY, JSON.stringify(items.slice(0, 50)));
  } catch {
    /* ignore */
  }
}

export const PERMISSIONS: Record<Permission, { label: string; desc: string; icon: typeof Shield; cls: string }> = {
  read_only: { label: "只读", desc: "只能读取文件，不能修改，也不能运行命令", icon: ShieldCheck, cls: "text-emerald-600 dark:text-emerald-400" },
  workspace: { label: "工作区", desc: "可以直接修改项目里的文件（可撤销）；运行命令前先问你", icon: Shield, cls: "text-sky-600 dark:text-sky-400" },
  full: { label: "完全访问", desc: "修改文件和运行命令都不再询问，只在信任的任务里使用", icon: ShieldAlert, cls: "text-orange-600 dark:text-orange-400" },
};


export function modelShort(id: string): string {
  if (id.startsWith("group/")) return `${id.slice(6)} 组`;
  const i = id.lastIndexOf("/");
  return i >= 0 ? id.slice(i + 1) : id;
}

export function roleLabel(rc: RoleConfig | null | undefined): string {
  if (!rc) return "";
  return `${modelShort(rc.model)}${rc.effort ? ` · ${EFFORT_CN[rc.effort] ?? rc.effort}` : ""}`;
}

interface Props {
  config: RunConfig;
  onConfig: (c: RunConfig, preset?: string | null) => void;
  onSend: (text: string, attachments: string[], images: ImageAttachment[]) => Promise<boolean>;
  onSteer?: (text: string) => Promise<boolean>;
  onEnqueue?: (text: string, attachments: string[], images: ImageAttachment[]) => Promise<boolean>;
  queue?: QueuedMessage[];
  onSteerQueued?: (qid: string) => Promise<void>;
  onDeleteQueued?: (qid: string) => Promise<void>;
  onResumeQueue?: () => Promise<void>;
  sentPrompts?: string[];
  conversations?: Conversation[];
  activeConversation?: Conversation | null;
  onGoalCommand?: (action: "set" | "pause" | "resume" | "clear", criteria?: string) => Promise<void>;
  running: boolean;
  stopping?: boolean;
  onStop: () => void;
  disabled?: boolean;
  disabledReason?: string;
  workspace: Workspace | null;
  /** 外部填入的文本（例如欢迎页示例或 VS Code 发送选区），nonce 变化时生效 */
  seed?: { text: string; nonce: number; append?: boolean } | null;
  /** 本机装了 Codex CLI 时显示「引擎」切换（向下兼容，优先使用 engines 列表） */
  codexAvailable?: boolean;
  engines?: EngineInfo[];
  models: ModelInfo[];
  modelsError: string | null;
  onReloadModels: () => void;
  presets: Preset[];
  presetName: string | null;
  onSavePreset: (name: string) => Promise<void>;
  onDeletePreset: (name: string) => Promise<void>;
  onBrowse: () => void;
  onOpenSettings?: (tab?: GatewayTab) => void;
  focusNonce?: number;
  modes?: ModeSpec[];
  pinnedModeIds?: string[];
  onTogglePinMode?: (id: string) => void;
}

interface Mention {
  start: number; // @ 的位置
  end: number; // 光标位置
  query: string;
}

function findMention(text: string, caret: number): Mention | null {
  const before = text.slice(0, caret);
  const m = /(?:^|\s)@([^\s@]*)$/.exec(before);
  if (!m) return null;
  return { start: caret - m[1].length - 1, end: caret, query: m[1] };
}

const BAR_BTN = "composer-bar-btn inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 text-[13px] transition-colors duration-150";

type MentionOption =
  | { kind: "file"; path: string }
  | { kind: "thread"; conv: Conversation };

function ComposerImpl(p: Props) {
  const wb = useWorkbench();
  const ext = useExtensions();
  const { config, onConfig, onSend, onSteer, onEnqueue, running, stopping, onStop, disabled, disabledReason, workspace, seed, codexAvailable } = p;
  const modeList = p.modes && p.modes.length > 0 ? p.modes : FALLBACK_MODES;
  const activeMode = modeList.find((m) => m.id === config.mode) ?? modeList.find((m) => m.id === "direct") ?? modeList[0];
  const pinnedModeIds = p.pinnedModeIds ?? [];
  const queue = p.queue ?? [];
  const sentPrompts = p.sentPrompts ?? [];

  const [text, setText] = useState("");
  const [attachments, setAttachments] = useState<string[]>([]);
  const [images, setImages] = useState<ImageAttachment[]>([]);
  const [sending, setSending] = useState(false);
  const [mention, setMention] = useState<Mention | null>(null);
  const [results, setResults] = useState<string[]>([]);
  const [sel, setSel] = useState(0);
  const [searching, setSearching] = useState(false);
  const [followUpMode, setFollowUpMode] = useState<"queue" | "steer">(() =>
    storageGet(FOLLOW_UP_KEY) === "steer" ? "steer" : "queue",
  );
  const [stashes, setStashes] = useState<StashEntry[]>(loadStashes);
  const [historyIdx, setHistoryIdx] = useState<number | null>(null);
  const [historyDraft, setHistoryDraft] = useState("");
  const ref = useRef<HTMLTextAreaElement>(null);
  const imgInputRef = useRef<HTMLInputElement>(null);

  const toggleFollowUpMode = (next: "queue" | "steer") => {
    setFollowUpMode(next);
    storageSet(FOLLOW_UP_KEY, next);
  };

  // @ 联想合并：工作区文件 + 其他会话（@thread:<id>）
  const threadMatches = useMemo(() => {
    if (!mention) return [] as Conversation[];
    const q = mention.query.toLowerCase();
    const activeCid = p.activeConversation?.id;
    return (p.conversations ?? [])
      .filter((c) => c.id !== activeCid && (c.lifecycle_state ?? "active") !== "archived")
      .filter((c) => !q || c.title.toLowerCase().includes(q) || `thread:${c.id}`.includes(q))
      .slice(0, 5);
  }, [mention, p.conversations, p.activeConversation?.id]);

  const mentionOptions = useMemo<MentionOption[]>(() => [
    ...results.map<MentionOption>((path) => ({ kind: "file", path })),
    ...threadMatches.map<MentionOption>((conv) => ({ kind: "thread", conv })),
  ], [results, threadMatches]);

  const stashDraft = () => {
    if (!text.trim() && attachments.length === 0 && wb.contextChips.length === 0) return;
    const entry: StashEntry = {
      id: `st-${Date.now()}`,
      text,
      attachments: [...attachments],
      chips: [...wb.contextChips],
      savedAt: Date.now(),
    };
    const next = [entry, ...stashes].slice(0, 50);
    setStashes(next);
    saveStashes(next);
    setText("");
    setAttachments([]);
    wb.clearContextChips();
    wb.toast("已暂存草稿（空输入框按 Ctrl+S 可恢复）");
  };

  const restoreStash = (entry: StashEntry) => {
    setText(entry.text);
    setAttachments(entry.attachments);
    for (const ch of entry.chips) {
      wb.addContextChip({ kind: ch.kind, label: ch.label, content: ch.content, meta: ch.meta });
    }
    const next = stashes.filter((s) => s.id !== entry.id);
    setStashes(next);
    saveStashes(next);
    ref.current?.focus();
  };

  const deleteStash = (id: string) => {
    const next = stashes.filter((s) => s.id !== id);
    setStashes(next);
    saveStashes(next);
  };

  useEffect(() => {
    if (!seed) return;
    setText((prev) => (seed.append && prev.trim() ? `${prev.trimEnd()}\n\n${seed.text}` : seed.text));
    ref.current?.focus();
  }, [seed]);

  useEffect(() => {
    if (p.focusNonce) ref.current?.focus();
  }, [p.focusNonce]);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    // Chromium 123+ / Electron 35 原生支持 field-sizing: content，零同步回流
    if (typeof window !== "undefined" && window.CSS?.supports?.("field-sizing", "content")) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 260)}px`;
  }, [text]);

  // 工作区切换后清掉附件
  useEffect(() => {
    setAttachments([]);
    setMention(null);
  }, [workspace?.id]);

  // @ 联想：防抖 120ms
  useEffect(() => {
    if (!mention || !workspace) {
      setResults([]);
      return;
    }
    let alive = true;
    setSearching(true);
    const t = window.setTimeout(() => {
      api
        .search(workspace.id, mention.query, 20)
        .then((r) => {
          if (!alive) return;
          setResults(r.files);
          setSel(0);
        })
        .catch(() => alive && setResults([]))
        .finally(() => alive && setSearching(false));
    }, 120);
    return () => {
      alive = false;
      window.clearTimeout(t);
    };
  }, [mention?.query, mention != null, workspace?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const syncMention = () => {
    const el = ref.current;
    if (!el) return;
    setMention(findMention(el.value, el.selectionStart ?? el.value.length));
  };

  const pickOption = (opt: MentionOption) => {
    if (!mention) return;
    if (opt.kind === "file") {
      const insert = `@${opt.path} `;
      const next = text.slice(0, mention.start) + insert + text.slice(mention.end);
      setText(next);
      setAttachments((a) => (a.includes(opt.path) ? a : [...a, opt.path]));
      setMention(null);
      const caret = mention.start + insert.length;
      requestAnimationFrame(() => {
        ref.current?.focus();
        ref.current?.setSelectionRange(caret, caret);
      });
      return;
    }
    const insert = `@thread:${opt.conv.id} `;
    const next = text.slice(0, mention.start) + insert + text.slice(mention.end);
    setText(next);
    setMention(null);
    const caret = mention.start + insert.length;
    requestAnimationFrame(() => {
      ref.current?.focus();
      ref.current?.setSelectionRange(caret, caret);
    });
  };

  const insertAt = () => {
    const el = ref.current;
    if (!el) return;
    const caret = el.selectionStart ?? text.length;
    const needSpace = caret > 0 && !/\s/.test(text[caret - 1]);
    const next = `${text.slice(0, caret)}${needSpace ? " " : ""}@${text.slice(caret)}`;
    setText(next);
    const c = caret + (needSpace ? 2 : 1);
    requestAnimationFrame(() => {
      el.focus();
      el.setSelectionRange(c, c);
      setMention(findMention(next, c));
    });
  };

  const set = (patch: Partial<RunConfig>) => onConfig({ ...config, ...patch }, null);

  const readImageFiles = (files: FileList | File[]) => {
    Array.from(files)
      .filter((f) => f.type.startsWith("image/"))
      .slice(0, 6)
      .forEach((file) => {
        const reader = new FileReader();
        reader.onload = () => {
          if (typeof reader.result === "string") {
            setImages((prev) => [...prev, { name: file.name || "pasted-image.png", data_url: reader.result as string }].slice(0, 6));
          }
        };
        reader.readAsDataURL(file);
      });
  };

  const onPaste = (e: ClipboardEvent<HTMLTextAreaElement>) => {
    const imgs = Array.from(e.clipboardData.items)
      .filter((it) => it.type.startsWith("image/"))
      .map((it) => it.getAsFile())
      .filter((f): f is File => !!f);
    if (imgs.length > 0) {
      e.preventDefault();
      readImageFiles(imgs);
      return;
    }
    const plain = e.clipboardData.getData("text/plain");
    if (plain && plain.length >= LARGE_PASTE_THRESHOLD) {
      e.preventDefault();
      const kb = (plain.length / 1024).toFixed(1);
      wb.addContextChip({
        kind: "paste",
        label: `大段粘贴文本 (${kb} KB)`,
        content: `### 粘贴的长文本片段（${kb} KB）\n\`\`\`\n${plain}\n\`\`\``,
      });
      wb.toast(`长文本 (${kb} KB) 已自动折叠为上下文芯片，避免输入框卡顿`);
    }
  };

  const composeWithChips = (rawText: string) => {
    if (wb.contextChips.length === 0) return rawText;
    const chipBlock = wb.contextChips.map((ch) => ch.content).join("\n\n");
    return rawText ? `${chipBlock}\n\n${rawText}` : chipBlock;
  };

  const hasContent = !!text.trim() || images.length > 0 || wb.contextChips.length > 0;
  const canFollowUp = hasContent && !sending && running && !disabled && (!!onSteer || !!onEnqueue);
  const canSend = hasContent && !sending && !running && !disabled;

  const submit = async (overrideFollowUp?: "queue" | "steer") => {
    const trimmed = text.trim();

    // 侧边提问指令：无论主线程是否正在运行均可立即打开右侧侧聊
    const sideMatch = /^\/(?:side|btw)(?:\s+([\s\S]*))?$/i.exec(trimmed);
    if (sideMatch) {
      const q = (sideMatch[1] ?? "").trim();
      setText("");
      wb.openSideChat({ question: q || undefined });
      return;
    }

    // 持续目标指令：/goal <criteria | pause | resume | clear>
    const goalMatch = /^\/goal(?:\s+([\s\S]*))?$/i.exec(trimmed);
    if (goalMatch && p.onGoalCommand) {
      const arg = (goalMatch[1] ?? "").trim();
      setText("");
      if (!arg) {
        const cur = p.activeConversation?.goal_text;
        wb.toast(cur ? `当前目标（${p.activeConversation?.goal_status ?? "active"}）：${cur}` : "当前会话未设置持续目标，用法：/goal 所有单测通过");
        return;
      }
      const low = arg.toLowerCase();
      if (low === "clear") await p.onGoalCommand("clear");
      else if (low === "pause") await p.onGoalCommand("pause");
      else if (low === "resume") await p.onGoalCommand("resume");
      else await p.onGoalCommand("set", arg);
      return;
    }

    if (running) {
      if (!canFollowUp) return;
      const effectiveMode: "queue" | "steer" =
        overrideFollowUp ?? (isMultiStage ? "steer" : onEnqueue ? followUpMode : "steer");
      const fullText = composeWithChips(trimmed || "请查看附带的上下文。");
      setSending(true);
      let ok = false;
      if (effectiveMode === "queue" && onEnqueue) {
        ok = await onEnqueue(fullText, attachments, images);
      } else if (onSteer) {
        ok = await onSteer(fullText);
      }
      setSending(false);
      if (ok) {
        setText("");
        setAttachments([]);
        setImages([]);
        setMention(null);
        setHistoryIdx(null);
        wb.clearContextChips();
      }
      ref.current?.focus();
      return;
    }

    if (!canSend) return;
    // 支持常用斜杠命令快速切模式
    const slash = /^\/([a-z0-9_-]+)(?:\s+([\s\S]*))?$/i.exec(trimmed);
    const slashTarget = slash ? modeList.find((m) => m.id.toLowerCase() === slash[1].toLowerCase()) : undefined;
    if (slash && slashTarget) {
      const rest = (slash[2] ?? "").trim();
      set(switchModePatch(config, slashTarget));
      if (!rest && wb.contextChips.length === 0 && images.length === 0) {
        setText("");
        return;
      }
      setSending(true);
      const ok = await onSend(composeWithChips(rest || "请查看附带内容。"), attachments, images);
      setSending(false);
      if (ok) {
        setText("");
        setAttachments([]);
        setImages([]);
        setMention(null);
        setHistoryIdx(null);
        wb.clearContextChips();
      }
      ref.current?.focus();
      return;
    }
    setSending(true);
    const ok = await onSend(composeWithChips(trimmed || (images.length > 0 ? "请查看附带的图片。" : "请根据以上审阅批注与引用内容进行处理。")), attachments, images);
    setSending(false);
    if (ok) {
      setText("");
      setAttachments([]);
      setImages([]);
      setMention(null);
      setHistoryIdx(null);
      wb.clearContextChips();
    }
    ref.current?.focus();
  };

  const discuss = config.mode === "discuss";
  const planMode = config.mode === "plan";
  const research = config.mode === "research";
  const direct = config.mode === "direct";
  const isMultiStage = activeMode.stages.length > 1;
  const showSteerBanner = running && activeMode.capabilities.supports_steering && isMultiStage && !!onSteer;
  const popupOpen = mention != null;
  const activeGoal = p.activeConversation?.goal_text;
  const activeGoalStatus = p.activeConversation?.goal_status;
  const defaultFollowUp: "queue" | "steer" = isMultiStage ? "steer" : onEnqueue ? followUpMode : "steer";

  return (
    <div className="relative">
      {/* 持续目标（/goal）状态条（由 autonomous-goal 扩展提供） */}
      {ext.hasWidget("goal_bar") && activeGoal && activeGoalStatus && activeGoalStatus !== "completed" && (
        <div className="mb-2 flex items-center gap-2 rounded-xl border border-indigo-500/30 bg-indigo-500/[0.06] px-3 py-1.5 text-[12px]">
          <Target size={13.5} className="shrink-0 text-indigo-600 dark:text-indigo-400" />
          <span className="min-w-0 flex-1 truncate text-fg/90" title={activeGoal}>
            <strong className="font-medium text-indigo-700 dark:text-indigo-300">
              {activeGoalStatus === "paused" ? "目标已暂停：" : "持续目标："}
            </strong>
            {activeGoal}
          </span>
          {p.onGoalCommand && (
            <div className="flex shrink-0 items-center gap-1">
              <button
                type="button"
                onClick={() => void p.onGoalCommand?.(activeGoalStatus === "paused" ? "resume" : "pause")}
                className="inline-flex items-center gap-1 rounded-md border border-indigo-500/30 bg-panel px-2 py-0.5 text-[11px] text-fg hover:bg-hover"
              >
                {activeGoalStatus === "paused" ? <Play size={10} /> : <Pause size={10} />}
                {activeGoalStatus === "paused" ? "继续" : "暂停"}
              </button>
              <button
                type="button"
                title="清除目标"
                onClick={() => void p.onGoalCommand?.("clear")}
                className="rounded p-0.5 text-subtle hover:bg-hover hover:text-fg"
              >
                <X size={12} />
              </button>
            </div>
          )}
        </div>
      )}

      {/* 服务端排队消息架（Queued Messages Shelf） */}
      {queue.length > 0 && (
        <div className="mb-2 rounded-xl border border-hairline-strong bg-panel/95 p-2 text-[12px] shadow-pill">
          <div className="mb-1 flex items-center justify-between px-1">
            <span className="inline-flex items-center gap-1.5 font-medium text-muted">
              <ListOrdered size={12.5} className="text-sky-600 dark:text-sky-400" />
              排队中（{queue.length}）{running ? "· 本轮完成后自动执行" : "· 已暂停"}
            </span>
            {!running && p.onResumeQueue && (
              <button
                type="button"
                onClick={() => void p.onResumeQueue?.()}
                className="inline-flex items-center gap-1 rounded-md bg-fg px-2 py-0.5 text-[11px] font-medium text-bg hover:opacity-90"
              >
                <Play size={10} />
                继续执行队列
              </button>
            )}
          </div>
          <div className="space-y-1">
            {queue.map((q) => (
              <div key={q.id} className="group flex items-center gap-1.5 rounded-lg bg-soft/75 px-2.5 py-1.5">
                <span className="min-w-0 flex-1 truncate text-fg/85" title={q.message}>{q.message}</span>
                {p.onSteerQueued && (
                  <button
                    type="button"
                    title={running ? "立即作为插话注入当前运行" : "立即发送此条"}
                    onClick={() => void p.onSteerQueued?.(q.id)}
                    className="shrink-0 rounded px-1.5 py-0.5 text-[11px] font-medium text-sky-700 hover:bg-sky-500/15 dark:text-sky-300"
                  >
                    立即发送
                  </button>
                )}
                {p.onDeleteQueued && (
                  <>
                    <button
                      type="button"
                      title="拉回输入框编辑"
                      onClick={() => {
                        setText((prev) => (prev.trim() ? `${q.message}\n\n${prev}` : q.message));
                        void p.onDeleteQueued?.(q.id);
                        ref.current?.focus();
                      }}
                      className="rounded p-1 text-subtle hover:bg-line hover:text-fg"
                    >
                      <Pencil size={11.5} />
                    </button>
                    <button
                      type="button"
                      title="移出队列"
                      onClick={() => void p.onDeleteQueued?.(q.id)}
                      className="rounded p-1 text-subtle hover:bg-line hover:text-red-500"
                    >
                      <X size={11.5} />
                    </button>
                  </>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {popupOpen && (
        <div className="absolute bottom-full left-2 right-2 z-40 mb-2 max-h-[320px] origin-bottom animate-popUp overflow-y-auto rounded-xl border border-line bg-panel p-1 shadow-pop dark:border-white/10">
          {mentionOptions.length === 0 ? (
            <div className="px-3 py-2.5 text-[12.5px] text-subtle">
              {searching ? "搜索中…" : !workspace ? "选择项目文件夹可引用文件；或输入关键词引用其他会话" : mention.query ? `没有匹配「${mention.query}」的文件或会话` : "没有匹配项"}
            </div>
          ) : (
            <>
              {results.length > 0 && <MenuLabel>引用工作区文件</MenuLabel>}
              {mentionOptions.map((opt, i) => {
                const isFirstThread = opt.kind === "thread" && i === results.length;
                if (opt.kind === "file") {
                  const Icon = fileIcon(opt.path);
                  const name = opt.path.split("/").pop() ?? opt.path;
                  const dir = opt.path.slice(0, opt.path.length - name.length).replace(/\/$/, "");
                  return (
                    <button
                      key={`f:${opt.path}`}
                      type="button"
                      onMouseDown={(e) => {
                        e.preventDefault();
                        pickOption(opt);
                      }}
                      onMouseEnter={() => setSel(i)}
                      className={cn("flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left", i === sel && "bg-hover")}
                    >
                      <Icon size={14} className="shrink-0 text-subtle" />
                      <span className="shrink-0 text-[13px]">{name}</span>
                      <span className="min-w-0 truncate text-[12px] text-subtle">{dir}</span>
                    </button>
                  );
                }
                return (
                  <div key={`t:${opt.conv.id}`}>
                    {isFirstThread && (
                      <>
                        {results.length > 0 && <MenuSeparator />}
                        <MenuLabel>引用其他会话上下文</MenuLabel>
                      </>
                    )}
                    <button
                      type="button"
                      onMouseDown={(e) => {
                        e.preventDefault();
                        pickOption(opt);
                      }}
                      onMouseEnter={() => setSel(i)}
                      className={cn("flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left", i === sel && "bg-hover")}
                    >
                      <MessageSquare size={13.5} className="shrink-0 text-accent" />
                      <span className="min-w-0 flex-1 truncate text-[13px]">{opt.conv.title}</span>
                      <span className="shrink-0 font-mono text-[11px] text-subtle">@thread:{opt.conv.id.slice(0, 6)}</span>
                    </button>
                  </div>
                );
              })}
              <div className="flex gap-3 border-t border-line px-2.5 pb-1 pt-1.5 text-[11px] text-subtle">
                <span>↑↓ 选择</span>
                <span>Enter 确认</span>
                <span>Esc 关闭</span>
              </div>
            </>
          )}
        </div>
      )}

      <div
        className={cn(
          "relative rounded-[20px] border border-hairline-strong bg-panel shadow-composer ring-1 ring-inset ring-black/[0.02] transition-[border-color,box-shadow] duration-200 dark:ring-white/[0.04]",
          "focus-within:border-mode/50 focus-within:ring-2 focus-within:ring-mode/15",
          running && "border-mode/35",
        )}
      >
        {/* 运行中顶部极细流光进度条，随当前模式氛围色呼吸 */}
        {running && (
          <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0 z-10 h-[2px] overflow-hidden rounded-t-[20px] bg-mode/15">
            <div className="h-full w-2/5 rounded-full bg-gradient-to-r from-transparent via-mode to-transparent animate-beamSlide" />
          </div>
        )}
        {showSteerBanner && onSteer && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-t-[20px] border-b border-hairline bg-sky-500/[0.06] px-3.5 py-1.5 text-[12px] text-sky-800 dark:text-sky-200">
            <span className="flex items-center gap-1.5">
              <Compass size={13} className="shrink-0 text-sky-600 dark:text-sky-400" />
              <span>主导者模式：发现方向偏离时可直接输入插话，立即打断当前发言并回正方向</span>
            </span>
            {(discuss || research) && (
              <button
                type="button"
                disabled={sending || disabled}
                onClick={() => void onSteer("/converge")}
                className="shrink-0 rounded-full border border-sky-500/30 bg-panel/80 px-2.5 py-0.5 text-[11.5px] font-medium text-sky-700 transition-colors hover:bg-sky-500/15 disabled:opacity-50 dark:text-sky-300"
              >
                {research ? "提前收敛为实验方案" : "提前总结共识"}
              </button>
            )}
          </div>
        )}

        {/* 上下文芯片栏：文件附件 + 行内审阅批注 / 引用回复 / 侧聊结论 / 大段粘贴 */}
        {(attachments.length > 0 || wb.contextChips.length > 0) && (
          <div className="flex flex-wrap gap-1 px-3 pt-3">
            {attachments.map((a) => {
              const Icon = fileIcon(a);
              return (
                <span key={a} title={a} className="inline-flex max-w-[240px] items-center gap-1 rounded-lg bg-soft py-1 pl-2 pr-1 text-[12px]">
                  <Icon size={12} className="shrink-0 text-subtle" />
                  <span className="truncate">{a.split("/").pop()}</span>
                  <button
                    type="button"
                    aria-label="移除引用"
                    onClick={() => setAttachments((xs) => xs.filter((x) => x !== a))}
                    className="rounded p-0.5 text-subtle hover:bg-line hover:text-fg"
                  >
                    <X size={11} />
                  </button>
                </span>
              );
            })}
            {wb.contextChips.map((ch) => {
              const Icon =
                ch.kind === "review_comment" ? Pencil
                  : ch.kind === "quote" ? MessageSquareQuote
                    : ch.kind === "side_chat" ? CornerUpLeft
                      : FileText;
              return (
                <span
                  key={ch.id}
                  title={ch.content.slice(0, 400)}
                  className="inline-flex max-w-[260px] items-center gap-1 rounded-lg border border-accent/25 bg-accent/[0.08] py-1 pl-2 pr-1 text-[12px] text-fg"
                >
                  <Icon size={11.5} className="shrink-0 text-accent" />
                  <span className="truncate">{ch.label}</span>
                  <button
                    type="button"
                    aria-label="移除上下文芯片"
                    onClick={() => wb.removeContextChip(ch.id)}
                    className="rounded p-0.5 text-subtle hover:bg-line hover:text-fg"
                  >
                    <X size={11} />
                  </button>
                </span>
              );
            })}
          </div>
        )}

        <input
          ref={imgInputRef}
          type="file"
          accept="image/*"
          multiple
          className="hidden"
          onChange={(e) => {
            if (e.target.files) readImageFiles(e.target.files);
            e.target.value = "";
          }}
        />
        {images.length > 0 && (
          <div className="flex flex-wrap gap-2 px-3.5 pt-2.5">
            {images.map((img, idx) => (
              <div key={`${img.name}-${idx}`} className="group/img relative h-14 w-14 overflow-hidden rounded-lg border border-line bg-soft">
                <img src={img.data_url} alt={img.name} className="h-full w-full object-cover" />
                <button
                  type="button"
                  aria-label="移除图片"
                  onClick={() => setImages((xs) => xs.filter((_, j) => j !== idx))}
                  className="absolute right-0.5 top-0.5 rounded-full bg-fg/80 p-0.5 text-bg opacity-0 transition-opacity group-hover/img:opacity-100"
                >
                  <X size={10} />
                </button>
              </div>
            ))}
          </div>
        )}
        <textarea
          ref={ref}
          rows={1}
          value={text}
          disabled={disabled}
          onPaste={onPaste}
          onChange={(e) => {
            setText(e.target.value);
            if (historyIdx !== null) setHistoryIdx(null);
            setMention(findMention(e.target.value, e.target.selectionStart ?? e.target.value.length));
          }}
          onClick={syncMention}
          onKeyUp={(e) => {
            if (["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) syncMention();
          }}
          onBlur={() => window.setTimeout(() => setMention(null), 120)}
          onKeyDown={(e) => {
            const mod = e.ctrlKey || e.metaKey;
            if (popupOpen && mentionOptions.length > 0) {
              if (e.key === "ArrowDown") {
                e.preventDefault();
                setSel((s) => (s + 1) % mentionOptions.length);
                return;
              }
              if (e.key === "ArrowUp") {
                e.preventDefault();
                setSel((s) => (s - 1 + mentionOptions.length) % mentionOptions.length);
                return;
              }
              if ((e.key === "Enter" || e.key === "Tab") && !e.nativeEvent.isComposing) {
                e.preventDefault();
                pickOption(mentionOptions[sel] ?? mentionOptions[0]);
                return;
              }
            }
            if (popupOpen && e.key === "Escape") {
              e.preventDefault();
              setMention(null);
              return;
            }
            // Prompt Stash：Ctrl/Cmd + S 暂存或恢复草稿
            if (mod && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "s") {
              e.preventDefault();
              if (text.trim() || attachments.length > 0 || wb.contextChips.length > 0) {
                stashDraft();
              } else if (stashes.length > 0) {
                restoreStash(stashes[0]);
                wb.toast("已恢复最近暂存的草稿");
              }
              return;
            }
            // Alt+Up 拉回最新排队消息到输入框编辑
            if (e.altKey && e.key === "ArrowUp" && queue.length > 0 && p.onDeleteQueued) {
              e.preventDefault();
              const latest = queue[queue.length - 1];
              setText(latest.message);
              void p.onDeleteQueued(latest.id);
              return;
            }
            // 历史提示词回溯（空输入框或正在浏览历史时按 ↑ / ↓）
            if (!e.shiftKey && !mod && !e.altKey && sentPrompts.length > 0) {
              const caretAtStart = (ref.current?.selectionStart ?? 0) === 0 && (ref.current?.selectionEnd ?? 0) === 0;
              if (e.key === "ArrowUp" && (text === "" || (historyIdx !== null && caretAtStart))) {
                e.preventDefault();
                if (historyIdx === null) {
                  setHistoryDraft(text);
                  const nextIdx = sentPrompts.length - 1;
                  setHistoryIdx(nextIdx);
                  setText(sentPrompts[nextIdx]);
                } else if (historyIdx > 0) {
                  const nextIdx = historyIdx - 1;
                  setHistoryIdx(nextIdx);
                  setText(sentPrompts[nextIdx]);
                }
                return;
              }
              if (e.key === "ArrowDown" && historyIdx !== null) {
                e.preventDefault();
                if (historyIdx < sentPrompts.length - 1) {
                  const nextIdx = historyIdx + 1;
                  setHistoryIdx(nextIdx);
                  setText(sentPrompts[nextIdx]);
                } else {
                  setHistoryIdx(null);
                  setText(historyDraft);
                }
                return;
              }
            }
            if (e.key === "Escape" && running) {
              e.preventDefault();
              onStop();
              return;
            }
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              if (running && mod) {
                // Ctrl/Cmd+Enter 在运行中执行相反动作（Queue <-> Steer）
                void submit(defaultFollowUp === "queue" ? "steer" : "queue");
              } else {
                void submit();
              }
            }
          }}
          placeholder={
            disabled
              ? disabledReason
              : running
                ? defaultFollowUp === "queue"
                  ? "运行中：Enter 加入下一轮队列，Ctrl+Enter 立即插话…"
                  : "运行中：Enter 立即插话纠偏，Ctrl+Enter 加入队列…"
                : planMode
                  ? "描述目标，智能体先调研并给出计划，待你批准后执行…"
                  : direct
                    ? workspace
                      ? "输入任务，@ 引用文件或会话…"
                      : "输入问题或任务…"
                    : `${activeMode.name}：${activeMode.tagline || "输入你的问题或任务"}`
          }
          className="composer-autosize block max-h-[260px] w-full resize-none bg-transparent px-4 pb-1 pt-3.5 text-[14.5px] leading-6 outline-none placeholder:text-subtle disabled:opacity-60"
        />

        <div className="composer-bar flex flex-wrap items-center justify-between gap-x-1 gap-y-1 px-2 pb-2 pt-1">
          <div className="flex min-w-0 flex-wrap items-center gap-0.5">
            <PlusMenu
              workspace={workspace}
              onAt={insertAt}
              onBrowse={p.onBrowse}
              onPickImages={() => imgInputRef.current?.click()}
              onOpenSideChat={ext.hasPanel("sidechat") ? () => wb.openSideChat() : undefined}
              onStash={hasContent ? stashDraft : undefined}
            />
            {stashes.length > 0 && (
              <Popover
                side="top"
                className="w-[300px] p-1"
                trigger={({ toggle, open }) => (
                  <button
                    type="button"
                    onClick={toggle}
                    title={`草稿暂存箱（${stashes.length} 条，Ctrl+S 暂存/恢复）`}
                    className={cn(BAR_BTN, "px-2", open ? "bg-hover text-fg" : "text-muted hover:bg-hover hover:text-fg")}
                  >
                    <Archive size={14} />
                    <span className="font-mono text-[11px]">{stashes.length}</span>
                  </button>
                )}
              >
                {(close) => (
                  <div className="max-h-[260px] overflow-y-auto">
                    <MenuLabel>暂存草稿（Ctrl+S）</MenuLabel>
                    {stashes.map((st) => (
                      <div key={st.id} className="group flex items-center gap-1 rounded-lg px-2 py-1.5 hover:bg-hover">
                        <button
                          type="button"
                          onClick={() => {
                            restoreStash(st);
                            close();
                          }}
                          className="min-w-0 flex-1 text-left"
                        >
                          <div className="truncate text-[12.5px] text-fg">{st.text || `（${st.chips.length} 个上下文芯片）`}</div>
                          <div className="text-[10.5px] text-subtle">
                            {new Date(st.savedAt).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })}
                            {st.attachments.length ? ` · ${st.attachments.length} 文件` : ""}
                            {st.chips.length ? ` · ${st.chips.length} 芯片` : ""}
                          </div>
                        </button>
                        <button
                          type="button"
                          title="删除暂存"
                          onClick={() => deleteStash(st.id)}
                          className="rounded p-1 text-subtle hover:text-red-500"
                        >
                          <Trash2 size={12} />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </Popover>
            )}
            <ModeMenu
              config={config}
              set={set}
              modes={modeList}
              activeMode={activeMode}
              pinnedModeIds={pinnedModeIds}
              onTogglePinMode={p.onTogglePinMode}
              onOpenExtensions={p.onOpenSettings ? () => p.onOpenSettings?.("extensions") : undefined}
            />
            {workspace && activeMode.capabilities.forced_permission !== "read_only" && <PermissionMenu config={config} set={set} />}
            <OptionsMenu {...p} set={set} codex={!!(workspace && codexAvailable)} activeMode={activeMode} modes={modeList} />
          </div>

          <div className="ml-auto flex min-w-0 max-w-full items-center gap-1">
            <EngineMenu
              config={config}
              set={set}
              engines={p.engines}
              codexAvailable={!!codexAvailable}
              activeMode={activeMode}
              onOpenEngineSettings={p.onOpenSettings ? () => p.onOpenSettings?.("engines") : undefined}
            />
            {(!config.engine || config.engine === "builtin") && (
              <ModelMenu config={config} activeMode={activeMode} models={p.models} modelsError={p.modelsError} onReloadModels={p.onReloadModels}
                onChange={(lineup) => set({ lineup })} />
            )}
            {running ? (
              <div className="flex items-center gap-1">
                {canFollowUp && (
                  <div className="flex items-center gap-0.5 rounded-full border border-hairline-strong bg-soft/80 p-0.5">
                    {!isMultiStage && onEnqueue && (
                      <button
                        type="button"
                        onClick={() => toggleFollowUpMode(defaultFollowUp === "queue" ? "steer" : "queue")}
                        title="切换运行中默认行为（Enter 默认 / Ctrl+Enter 相反）"
                        className="rounded-full px-1.5 py-0.5 text-[10.5px] text-muted hover:bg-panel hover:text-fg"
                      >
                        {defaultFollowUp === "queue" ? "排队" : "插话"}
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => void submit(defaultFollowUp)}
                      title={defaultFollowUp === "queue" ? "加入下一轮队列（Enter）；Ctrl+Enter 立即插话" : "立即插话纠偏（Enter）；Ctrl+Enter 加入排队"}
                      className={cn(
                        "flex h-7 shrink-0 items-center justify-center gap-1 rounded-full px-2.5 text-[12px] font-medium text-white transition-transform active:scale-95",
                        defaultFollowUp === "queue" ? "bg-indigo-600 hover:bg-indigo-500" : "bg-sky-600 hover:bg-sky-500",
                      )}
                    >
                      {defaultFollowUp === "queue" ? <Clock size={12} /> : <Send size={12} />}
                      <span>{defaultFollowUp === "queue" ? "入队" : "插话"}</span>
                    </button>
                  </div>
                )}
                <button
                  type="button"
                  onClick={onStop}
                  disabled={stopping}
                  title={stopping ? "正在停止…" : "停止（Esc）"}
                  className={cn(
                    "flex h-8 shrink-0 items-center justify-center gap-1.5 rounded-full bg-fg text-bg transition-all hover:bg-fg/85 active:scale-95 disabled:opacity-60",
                    stopping ? "px-2.5 text-[12px]" : "w-8",
                  )}
                >
                  <Square size={12} fill="currentColor" />
                  {stopping && <span>停止中</span>}
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => void submit()}
                disabled={!canSend}
                title="发送（Enter）"
                className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-fg text-bg transition-all hover:bg-fg/85 active:scale-95 disabled:bg-fg/15 disabled:text-bg"
              >
                <ArrowUp size={17} strokeWidth={2.25} />
              </button>
            )}
          </div>
        </div>
      </div>

      {!workspace && !disabled && !!p.activeConversation && (
        <div className="mt-2 flex flex-wrap items-center justify-center gap-x-1.5 px-2 text-[11.5px] text-subtle">
          <FolderOpen size={12.5} className="shrink-0" />
          <span>当前为纯对话会话，</span>
          <button type="button" onClick={p.onBrowse} className="font-medium text-accent hover:underline">
            绑定项目文件夹
          </button>
          <span>后可读写代码与执行命令。</span>
        </div>
      )}
    </div>
  );
}

export const Composer = memo(ComposerImpl);

// ---------- 底栏菜单 ----------

function PlusMenu({ workspace, onAt, onBrowse, onPickImages, onOpenSideChat, onStash }: {
  workspace: Workspace | null;
  onAt: () => void;
  onBrowse: () => void;
  onPickImages: () => void;
  onOpenSideChat?: () => void;
  onStash?: () => void;
}) {
  return (
    <Popover
      side="top"
      className="w-[268px] p-1"
      trigger={({ toggle, open }) => (
        <button type="button" onClick={toggle} aria-label="添加上下文" title="添加文件、图片或切换项目" className={cn("flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-muted transition-colors hover:bg-hover hover:text-fg", open && "bg-hover text-fg")}>
          <Plus size={18} strokeWidth={1.75} />
        </button>
      )}
    >
      {(close) => (
        <>
          <MenuItem icon={AtSign} label="引用文件或会话" desc={workspace ? "输入 @ 联想工作区文件与其他会话" : "输入 @ 引用其他会话上下文"}
            onClick={() => { close(); onAt(); }} />
          <MenuItem icon={ImagePlus} label="添加图片" desc="也可以直接在输入框粘贴截图（最多 6 张）"
            onClick={() => { close(); onPickImages(); }} />
          {onOpenSideChat && (
            <MenuItem icon={MessageSquare} label="打开侧边提问（/side）" desc="不污染主对话上下文的独立旁路提问"
              onClick={() => { close(); onOpenSideChat(); }} />
          )}
          {onStash && (
            <MenuItem icon={Archive} label="暂存当前草稿（Ctrl+S）" desc="保留文本与芯片到草稿箱，稍后恢复"
              onClick={() => { close(); onStash(); }} />
          )}
          <MenuSeparator />
          <MenuItem icon={FolderOpen} label={workspace ? "换一个项目文件夹…" : "选择项目文件夹…"} onClick={() => { close(); onBrowse(); }} />
        </>
      )}
    </Popover>
  );
}

function modeIconColor(spec: ModeSpec): string | undefined {
  if (spec.id === "research") return "text-teal-600 dark:text-teal-400";
  if (spec.id === "council") return "text-amber-600 dark:text-amber-400";
  return undefined;
}

function ModeMenu({
  config, set, modes, activeMode, pinnedModeIds, onTogglePinMode, onOpenExtensions,
}: {
  config: RunConfig;
  set: (p: Partial<RunConfig>) => void;
  modes: ModeSpec[];
  activeMode: ModeSpec;
  pinnedModeIds: string[];
  onTogglePinMode?: (id: string) => void;
  onOpenExtensions?: () => void;
}) {
  const mode = config.mode;
  const Icon = modeIcon(activeMode.icon);
  const label = activeMode.short_name || activeMode.name;
  const pinnedSet = new Set(pinnedModeIds);
  const primaryModes = modes.filter((m) => m.tier === "primary" || pinnedSet.has(m.id));
  const libraryModes = modes.filter((m) => m.tier === "library" && !pinnedSet.has(m.id));

  const renderModeRow = (m: ModeSpec, close: () => void, pinnable: boolean) => {
    const MIcon = modeIcon(m.icon);
    const isPinned = pinnedSet.has(m.id);
    const item = (
      <MenuItem
        key={m.id}
        icon={MIcon}
        iconClass={modeIconColor(m)}
        label={m.name}
        desc={m.tagline}
        checked={mode === m.id}
        onClick={() => {
          set(switchModePatch(config, m));
          close();
        }}
      />
    );
    if (!pinnable || !onTogglePinMode) return item;
    return (
      <div key={m.id} className="group flex items-center gap-0.5">
        <div className="min-w-0 flex-1">{item}</div>
        <button
          type="button"
          title={isPinned ? "从常用模式取消置顶" : "置顶到常用工作方式"}
          aria-label={isPinned ? "取消置顶" : "置顶模式"}
          onClick={() => onTogglePinMode(m.id)}
          className={cn(
            "mr-1 shrink-0 rounded-md p-1.5 transition-colors",
            isPinned
              ? "text-mode hover:bg-hover"
              : "text-subtle opacity-60 hover:bg-hover hover:text-fg hover:opacity-100 group-hover:opacity-100",
          )}
        >
          <Pin size={13} className={cn(isPinned && "fill-current")} />
        </button>
      </div>
    );
  };

  return (
    <Popover
      side="top"
      className="w-[340px] p-1"
      trigger={({ toggle, open }) => (
        <button
          type="button"
          onClick={toggle}
          className={cn(
            BAR_BTN,
            mode !== "direct"
              ? "bg-mode/[0.09] text-fg ring-1 ring-inset ring-mode/20 hover:bg-mode/[0.14]"
              : open
                ? "bg-hover text-fg"
                : "text-muted hover:bg-hover hover:text-fg",
          )}
        >
          <Icon size={15} strokeWidth={1.75} className={cn(mode !== "direct" && "text-mode")} />
          <span>{label}</span>
          <ChevronDown size={12} className="text-subtle" />
        </button>
      )}
    >
      {(close) => (
        <div className="max-h-[min(70vh,520px)] overflow-y-auto">
          <MenuLabel>工作方式</MenuLabel>
          {primaryModes.map((m) => renderModeRow(m, close, m.tier === "library"))}
          {libraryModes.length > 0 && (
            <>
              <MenuSeparator />
              <MenuLabel>扩展模式</MenuLabel>
              {libraryModes.map((m) => renderModeRow(m, close, true))}
            </>
          )}
          {onOpenExtensions && (
            <>
              <MenuSeparator />
              <MenuItem
                icon={Puzzle}
                label="管理扩展插件…"
                desc="按需启用多模型协作、科研工作台或自定义模式"
                onClick={() => {
                  close();
                  onOpenExtensions();
                }}
              />
            </>
          )}
        </div>
      )}
    </Popover>
  );
}

/** 输入框右侧的一级引擎切换胶囊：支持在内置引擎、Claude Code、Codex 与 ACP 之间 1 键切换 */
function EngineMenu({
  config,
  set,
  engines,
  codexAvailable,
  activeMode,
  onOpenEngineSettings,
}: {
  config: RunConfig;
  set: (patch: Partial<RunConfig>) => void;
  engines?: EngineInfo[];
  codexAvailable: boolean;
  activeMode: ModeSpec;
  onOpenEngineSettings?: () => void;
}) {
  if (!activeMode.capabilities.supports_codex_engine) return null;
  const list = engines ?? [];
  const availableExternal = list.filter((e) => e.id !== "builtin" && e.available);
  if (availableExternal.length === 0 && !codexAvailable) return null;

  const currentKey = config.engine === "acp" && config.engine_id ? `acp:${config.engine_id}` : (config.engine ?? "builtin");
  const currentLabel =
    config.engine === "claude"
      ? "Claude Code"
      : config.engine === "codex"
        ? "Codex"
        : config.engine === "acp"
          ? list.find((e) => e.id === currentKey)?.name || "ACP"
          : "内置";
  const isExternal = config.engine && config.engine !== "builtin";

  return (
    <Popover
      side="top"
      align="right"
      className="w-[290px] p-1"
      trigger={({ toggle, open }) => (
        <button
          type="button"
          onClick={toggle}
          title="切换执行引擎（支持跨引擎便携交接上下文）"
          className={cn(
            BAR_BTN,
            isExternal
              ? "bg-accent/[0.1] text-accent ring-1 ring-inset ring-accent/20 hover:bg-accent/[0.15]"
              : open
                ? "bg-hover text-fg"
                : "text-muted hover:bg-hover hover:text-fg",
          )}
        >
          <Cpu size={14} strokeWidth={1.8} />
          <span className="max-w-[120px] truncate">{currentLabel}</span>
          <ChevronDown size={11.5} className="opacity-70" />
        </button>
      )}
    >
      {(close) => (
        <div>
          <MenuLabel>执行引擎（中途切换自动交接上下文）</MenuLabel>
          <MenuItem
            icon={Cpu}
            label="Phynoma 内置引擎"
            desc="通过内置网关或 API 模型执行"
            checked={!config.engine || config.engine === "builtin"}
            onClick={() => {
              set({ engine: "builtin", engine_id: null });
              close();
            }}
          />
          {availableExternal.map((eng) => {
            const checked = currentKey === eng.id;
            return (
              <MenuItem
                key={eng.id}
                icon={Cpu}
                label={eng.name}
                desc={eng.description}
                checked={checked}
                onClick={() => {
                  if (eng.kind === "acp") {
                    set({ engine: "acp", engine_id: eng.id.replace(/^acp:/, "") });
                  } else {
                    set({ engine: eng.kind, engine_id: null });
                  }
                  close();
                }}
              />
            );
          })}
          {onOpenEngineSettings && (
            <>
              <MenuSeparator />
              <MenuItem
                icon={SlidersHorizontal}
                label="配置执行引擎与 ACP 代理…"
                onClick={() => {
                  close();
                  onOpenEngineSettings();
                }}
              />
            </>
          )}
        </div>
      )}
    </Popover>
  );
}

function PermissionMenu({ config, set }: { config: RunConfig; set: (p: Partial<RunConfig>) => void }) {
  const perm = PERMISSIONS[config.permission] ?? PERMISSIONS.workspace;
  const Icon = perm.icon;
  return (
    <Popover
      side="top"
      className="w-[310px] p-1"
      trigger={({ toggle, open }) => (
        <button type="button" onClick={toggle} title={perm.desc} className={cn(BAR_BTN, perm.cls, open ? "bg-hover" : "hover:bg-hover")}>
          <Icon size={15} strokeWidth={1.75} />
          <span>{perm.label}</span>
          <ChevronDown size={12} className="opacity-60" />
        </button>
      )}
    >
      {(close) => (
        <>
          <MenuLabel>智能体可以做什么</MenuLabel>
          {(Object.keys(PERMISSIONS) as Permission[]).map((k) => {
            const m = PERMISSIONS[k];
            return (
              <MenuItem key={k} icon={m.icon} iconClass={m.cls} label={m.label} desc={m.desc} checked={config.permission === k}
                onClick={() => { set({ permission: k }); close(); }} />
            );
          })}
        </>
      )}
    </Popover>
  );
}

function summarizeOption(config: RunConfig, opt: ModeOptionSpec, modeId: string): string | null {
  const val = getOptionValue(config, opt);
  if (opt.key === "max_rounds" && typeof val === "number") return `${val} 轮`;
  if (opt.kind === "bool") {
    if (!val) return null;
    if (opt.key === "require_approval" && modeId === "collab") return "审批";
    if (opt.key === "verify" && modeId === "collab") return "验收";
    return opt.label;
  }
  if (opt.kind === "select") {
    const found = opt.choices.find((c) => c.value === val || String(c.value) === String(val));
    return found ? found.label : val != null ? String(val) : null;
  }
  if ((opt.kind === "int" || opt.kind === "float") && val != null) {
    return `${opt.label} ${val}`;
  }
  return null;
}

function ModeOptionRow({ opt, config, set }: {
  opt: ModeOptionSpec;
  config: RunConfig;
  set: (patch: Partial<RunConfig>) => void;
}) {
  const val = getOptionValue(config, opt);
  if (opt.kind === "bool") {
    return (
      <OptionRow label={opt.label} desc={opt.help || undefined}>
        <Switch checked={Boolean(val)} onChange={(v) => set(optionPatch(config, opt, v))} />
      </OptionRow>
    );
  }
  if (opt.kind === "int" && opt.min !== null && opt.max !== null && opt.max - opt.min <= 6) {
    const nums: number[] = [];
    for (let n = opt.min; n <= opt.max; n += 1) nums.push(n);
    return (
      <OptionRow label={opt.label} desc={opt.help || undefined}>
        <Segmented
          size="sm"
          value={Number(val ?? opt.default ?? opt.min)}
          onChange={(v) => set(optionPatch(config, opt, v))}
          options={nums.map((n) => ({ value: n, label: n }))}
        />
      </OptionRow>
    );
  }
  if (opt.kind === "select" && opt.choices.length > 0) {
    return (
      <OptionRow label={opt.label} desc={opt.help || undefined}>
        <Segmented
          size="sm"
          value={String(val ?? opt.default ?? opt.choices[0].value)}
          onChange={(v) => {
            const matched = opt.choices.find((c) => String(c.value) === v);
            set(optionPatch(config, opt, matched ? matched.value : v));
          }}
          options={opt.choices.map((c) => ({ value: String(c.value), label: c.label }))}
        />
      </OptionRow>
    );
  }
  if (opt.kind === "int" || opt.kind === "float") {
    return (
      <OptionRow label={opt.label} desc={opt.help || undefined}>
        <input
          type="number"
          min={opt.min ?? undefined}
          max={opt.max ?? undefined}
          step={opt.kind === "float" ? 0.1 : 1}
          value={Number(val ?? opt.default ?? 0)}
          onChange={(e) => {
            const parsed = opt.kind === "float" ? parseFloat(e.target.value) : parseInt(e.target.value, 10);
            if (Number.isFinite(parsed)) set(optionPatch(config, opt, parsed));
          }}
          className="h-7 w-16 rounded-md border border-line bg-transparent px-2 text-[12.5px] text-fg outline-none focus:border-fg/30"
        />
      </OptionRow>
    );
  }
  return (
    <OptionRow label={opt.label} desc={opt.help || undefined}>
      <input
        type="text"
        value={String(val ?? opt.default ?? "")}
        onChange={(e) => set(optionPatch(config, opt, e.target.value))}
        className="h-7 w-28 rounded-md border border-line bg-transparent px-2 text-[12.5px] text-fg outline-none focus:border-fg/30"
      />
    </OptionRow>
  );
}

function OptionsMenu(p: Props & { set: (patch: Partial<RunConfig>) => void; codex: boolean; activeMode: ModeSpec; modes: ModeSpec[] }) {
  const { config, set, activeMode, modes } = p;
  const engines = p.engines ?? [];
  const supportsExternalEngine = !!p.workspace && activeMode.capabilities.supports_codex_engine;
  const externalEngines = engines.filter((e) => e.id !== "builtin" && e.available);
  const canExternal = supportsExternalEngine && (p.codex || externalEngines.length > 0);
  const currentEngineKey = config.engine === "acp" && config.engine_id ? `acp:${config.engine_id}` : (config.engine ?? "builtin");
  const currentEngineName =
    config.engine === "codex" ? "Codex"
      : config.engine === "claude" ? "Claude Code"
        : config.engine === "acp" ? (engines.find((e) => e.id === currentEngineKey)?.name || "ACP")
          : null;
  const [name, setName] = useState("");
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const summary = [
    ...activeMode.options.map((opt) => summarizeOption(config, opt, activeMode.id)),
    config.tools.includes("web_search") && "联网",
    supportsExternalEngine && currentEngineName,
  ].filter(Boolean) as string[];

  return (
    <Popover
      side="top"
      className="w-[330px]"
      trigger={({ toggle, open }) => (
        <button type="button" onClick={toggle} title={summary.length ? `运行选项：${summary.join(" · ")}` : "运行选项与预设"} className={cn(BAR_BTN, "min-w-0 shrink", open ? "bg-hover text-fg" : "text-muted hover:bg-hover hover:text-fg")}>
          <SlidersHorizontal size={15} strokeWidth={1.75} className="shrink-0" />
          {summary.length > 0 && <span className="composer-options-summary min-w-0 max-w-[140px] truncate">{summary.join(" · ")}</span>}
        </button>
      )}
    >
      {(close) => (
        <div className="max-h-[min(72vh,640px)] overflow-y-auto p-1">
          <MenuLabel>预设</MenuLabel>
          {p.presets.map((pr) => (
            <div key={pr.name} className="group flex items-center">
              <MenuItem
                icon={Bookmark}
                label={pr.name}
                checked={p.presetName === pr.name}
                right={<span className="mt-[2px] shrink-0 text-[11.5px] text-subtle">{describe(pr.config, modes)}</span>}
                onClick={() => { p.onConfig(pr.config, pr.name); close(); }}
              />
              {!pr.builtin && (
                <button type="button" aria-label="删除预设" onClick={() => void p.onDeletePreset(pr.name)}
                  className="mr-1 hidden rounded p-1 text-subtle hover:text-red-500 group-hover:block">
                  <Trash2 size={13} />
                </button>
              )}
            </div>
          ))}
          <form
            className="flex gap-1.5 px-2.5 pb-1 pt-1.5"
            onSubmit={async (e) => {
              e.preventDefault();
              const n = name.trim();
              if (!n) return;
              setSaving(true);
              setErr(null);
              try {
                await p.onSavePreset(n);
                setName("");
              } catch (x) {
                setErr(x instanceof Error ? x.message : String(x));
              } finally {
                setSaving(false);
              }
            }}
          >
            <input value={name} onChange={(e) => setName(e.target.value)} placeholder="把当前设置存为预设…"
              className="h-7 min-w-0 flex-1 rounded-md border border-line bg-transparent px-2 text-[12.5px] outline-none transition-colors focus:border-fg/30" />
            <Button type="submit" size="sm" variant="secondary" disabled={saving || !name.trim()}>保存</Button>
          </form>
          {err && <div className="px-2.5 text-[12px] text-red-500">{err}</div>}

          {activeMode.options.length > 0 && (
            <>
              <MenuSeparator />
              <MenuLabel>{activeMode.name}</MenuLabel>
              {activeMode.options.map((opt) => (
                <ModeOptionRow key={opt.key} opt={opt} config={config} set={set} />
              ))}
            </>
          )}

          <MenuSeparator />
          <MenuLabel>本次任务</MenuLabel>
          <OptionRow label="联网搜索" desc="搜索网页并读取内容（在设置中可切换搜索引擎）">
            <Switch checked={config.tools.includes("web_search")}
              onChange={(v) => set({ tools: v ? [...config.tools.filter((t) => t !== "web_search"), "web_search"] : config.tools.filter((t) => t !== "web_search") })} />
          </OptionRow>
          {supportsExternalEngine && (
            <div className="rounded-lg px-2.5 py-[7px]">
              <div className="flex items-center justify-between gap-2">
                <div className="text-[13px] leading-5">执行引擎（多代理控制平面）</div>
                {p.onOpenSettings && (
                  <button
                    type="button"
                    onClick={() => {
                      close();
                      p.onOpenSettings!("engines");
                    }}
                    className="text-[11.5px] font-medium text-accent hover:underline"
                  >
                    配置 Claude / ACP →
                  </button>
                )}
              </div>
              <div className="mt-1.5 flex flex-wrap gap-1">
                <button
                  type="button"
                  onClick={() => set({ engine: "builtin", engine_id: null })}
                  className={cn(
                    "rounded-md border px-2 py-1 text-[11.5px] transition-colors",
                    currentEngineKey === "builtin"
                      ? "border-fg bg-fg font-medium text-bg"
                      : "border-hairline-strong bg-soft/60 text-muted hover:text-fg",
                  )}
                >
                  内置引擎
                </button>
                {(canExternal ? (engines.length > 0 ? engines.filter((e) => e.id !== "builtin") : [{ id: "codex", kind: "codex" as const, name: "Codex", available: p.codex, description: "" }]) : []).map((eng) => {
                  const selected = currentEngineKey === eng.id;
                  return (
                    <button
                      key={eng.id}
                      type="button"
                      disabled={!eng.available}
                      title={eng.available ? eng.description : `${eng.name}（本机未检测到 CLI）`}
                      onClick={() => {
                        if (eng.kind === "acp") set({ engine: "acp", engine_id: eng.agent_id ?? eng.id.replace(/^acp:/, "") });
                        else set({ engine: eng.kind, engine_id: null });
                      }}
                      className={cn(
                        "rounded-md border px-2 py-1 text-[11.5px] transition-colors disabled:opacity-40",
                        selected
                          ? "border-fg bg-fg font-medium text-bg"
                          : "border-hairline-strong bg-soft/60 text-muted hover:text-fg",
                      )}
                    >
                      {eng.name.replace(" CLI", "").replace("OpenAI ", "")}
                    </button>
                  );
                })}
              </div>
              <div className="mt-1 text-[11px] leading-4 text-subtle">
                中途切换引擎时，Phynoma 会自动按预算打包便携上下文交接（Portable Handoff）给新引擎。
              </div>
            </div>
          )}
          <OptionRow
            label="本次任务上限"
            desc={
              <span className="inline-flex flex-wrap items-center gap-x-1.5">
                <span>单次运行达到即停</span>
                {p.onOpenSettings && (
                  <button
                    type="button"
                    onClick={() => {
                      close();
                      p.onOpenSettings!("budget");
                    }}
                    className="font-medium text-accent hover:underline"
                  >
                    周期总预算 →
                  </button>
                )}
              </span>
            }
          >
            <label className="flex h-7 items-center rounded-md border border-line px-2 text-[12.5px] text-muted focus-within:border-fg/30">
              $
              <input type="number" min={0.01} step={0.1} value={config.budget_usd}
                onChange={(e) => {
                  const v = parseFloat(e.target.value);
                  if (Number.isFinite(v) && v > 0) set({ budget_usd: v });
                }}
                className="w-12 bg-transparent pl-0.5 text-fg outline-none [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none" />
            </label>
          </OptionRow>
        </div>
      )}
    </Popover>
  );
}

function OptionRow({ label, desc, children }: { label: string; desc?: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="flex items-center gap-3 rounded-lg px-2.5 py-[7px]">
      <div className="min-w-0 flex-1">
        <div className="text-[13px] leading-5">{label}</div>
        {desc && <div className="text-[11.5px] leading-[17px] text-subtle">{desc}</div>}
      </div>
      {children}
    </div>
  );
}

function describe(c: RunConfig, modes?: ModeSpec[]): string {
  if (c.mode === "direct") return "智能体";
  if (c.mode === "research") return `科研 · ${c.max_rounds} 轮${c.require_approval ? " · 确认" : ""}`;
  if (c.mode === "discuss") return `纯讨论 · ${c.max_rounds} 轮`;
  if (c.mode === "plan") return "规划执行";
  if (c.mode === "collab") {
    const parts = [`${c.max_rounds} 轮`];
    if (c.require_approval) parts.push("审批");
    if (c.verify) parts.push("验收");
    return parts.join(" · ");
  }
  const spec = modes?.find((m) => m.id === c.mode);
  if (!spec) return c.mode;
  const optParts = spec.options.map((opt) => summarizeOption(c, opt, spec.id)).filter(Boolean) as string[];
  return optParts.length > 0 ? `${spec.short_name || spec.name} · ${optParts.slice(0, 2).join(" · ")}` : spec.name;
}

function ModelMenu({ config, activeMode, models, modelsError, onReloadModels, onChange }: {
  config: RunConfig; activeMode: ModeSpec; models: ModelInfo[]; modelsError: string | null; onReloadModels: () => void; onChange: (l: Lineup) => void;
}) {
  const roles = activeMode.roles;
  if (roles.length === 1) {
    const slot = roles[0];
    const value = readLineupRole(config.lineup, slot.lineup_key);
    const inherited = slot.fallback_key ? readLineupRole(config.lineup, slot.fallback_key) : null;
    const effective = value ?? inherited;
    const inheritLabel = slot.fallback_key ? `同${roleMeta(slot.fallback_key).name}` : undefined;
    return (
      <Popover
        side="top"
        align="right"
        className="w-[380px]"
        wrapperClassName="inline-flex min-w-0 max-w-full shrink"
        trigger={({ toggle, open }) => (
          <button
            type="button"
            onClick={toggle}
            title={effective ? `${slot.label}模型：${effective.model}${value ? "" : inheritLabel ? `（${inheritLabel}）` : ""}` : slot.label}
            className={cn(BAR_BTN, "min-w-0 max-w-full shrink sm:max-w-[180px]", open ? "bg-hover text-fg" : "text-muted hover:bg-hover hover:text-fg")}>
            <span className="min-w-0 truncate">{roleLabel(effective) || "—"}</span>
            <ChevronDown size={12} className="shrink-0 text-subtle" />
          </button>
        )}
      >
        {(close) => (
          <ModelPicker
            role={slot.id}
            roleLabel={slot.label}
            inheritLabel={inheritLabel}
            value={value}
            canInherit={!!slot.fallback_key}
            models={models}
            modelsError={modelsError}
            onReloadModels={onReloadModels}
            onChange={(rc) => onChange(writeLineupRole(config.lineup, slot.lineup_key, rc))}
            onClose={close}
            seed={inherited}
          />
        )}
      </Popover>
    );
  }
  const lineupSummary = activeMode.lineup_summary || `${activeMode.name}阵容`;
  return (
    <Popover
      side="top"
      align="right"
      className="w-[340px]"
      trigger={({ toggle, open }) => (
        <button type="button" onClick={toggle} title={lineupSummary}
          className={cn(BAR_BTN, open ? "bg-hover text-fg" : "text-muted hover:bg-hover hover:text-fg")}>
          <span className="flex -space-x-[3px]">
            {roles.map((slot) => (
              <span
                key={`${slot.id}:${slot.lineup_key}`}
                className={cn("h-2 w-2 rounded-full ring-[1.5px] ring-panel", roleMeta(slot.id).dot, slot.optional && "opacity-55")}
              />
            ))}
          </span>
          <span>阵容</span>
          <ChevronDown size={12} className="text-subtle" />
        </button>
      )}
    >
      {() => (
        <div className="p-1.5">
          <MenuLabel className="pt-1">{lineupSummary}</MenuLabel>
          <RoleBar vertical popSide="top" config={config} modeSpec={activeMode} models={models} modelsError={modelsError} onReloadModels={onReloadModels} onChange={onChange} />
        </div>
      )}
    </Popover>
  );
}
