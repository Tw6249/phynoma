import { memo, useEffect, useRef, useState, type ClipboardEvent } from "react";
import {
  ArrowUp, AtSign, Bookmark, ChevronDown, Compass, FolderOpen, ImagePlus, Pin, Plus, Send, Shield,
  ShieldAlert, ShieldCheck, SlidersHorizontal, Square, Trash2, X,
} from "lucide-react";
import { api } from "../lib/api";
import type { ImageAttachment, Lineup, ModeOptionSpec, ModeSpec, ModelInfo, Permission, Preset, RoleConfig, RunConfig, Workspace } from "../lib/types";
import { roleMeta } from "../lib/roles";
import { modeIcon } from "../modes/iconMap";
import { FALLBACK_MODES, getOptionValue, optionPatch, switchModePatch } from "../modes/useModes";
import { fileIcon } from "../workbench/FileTree";
import type { GatewayTab } from "./GatewayModal";
import { EFFORT_CN, ModelPicker, readLineupRole, RoleBar, writeLineupRole } from "./RoleBar";
import { Button, cn, MenuItem, MenuLabel, MenuSeparator, Popover, Segmented, Switch } from "./ui";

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
  running: boolean;
  stopping?: boolean;
  onStop: () => void;
  disabled?: boolean;
  disabledReason?: string;
  workspace: Workspace | null;
  /** 外部填入的文本（例如欢迎页示例或 VS Code 发送选区），nonce 变化时生效 */
  seed?: { text: string; nonce: number; append?: boolean } | null;
  /** 本机装了 Codex CLI 时显示「引擎」切换 */
  codexAvailable?: boolean;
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

function ComposerImpl(p: Props) {
  const { config, onConfig, onSend, onSteer, running, stopping, onStop, disabled, disabledReason, workspace, seed, codexAvailable } = p;
  const modeList = p.modes && p.modes.length > 0 ? p.modes : FALLBACK_MODES;
  const activeMode = modeList.find((m) => m.id === config.mode) ?? modeList.find((m) => m.id === "collab") ?? modeList[0];
  const pinnedModeIds = p.pinnedModeIds ?? [];
  const [text, setText] = useState("");
  const [attachments, setAttachments] = useState<string[]>([]);
  const [images, setImages] = useState<ImageAttachment[]>([]);
  const [sending, setSending] = useState(false);
  const [mention, setMention] = useState<Mention | null>(null);
  const [results, setResults] = useState<string[]>([]);
  const [sel, setSel] = useState(0);
  const [searching, setSearching] = useState(false);
  const ref = useRef<HTMLTextAreaElement>(null);
  const imgInputRef = useRef<HTMLInputElement>(null);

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

  const pick = (path: string) => {
    if (!mention) return;
    const insert = `@${path} `;
    const next = text.slice(0, mention.start) + insert + text.slice(mention.end);
    setText(next);
    setAttachments((a) => (a.includes(path) ? a : [...a, path]));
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
    }
  };

  const canSteer = !!text.trim() && !sending && running && !!onSteer && !disabled;
  const canSend = (!!text.trim() || images.length > 0) && !sending && !running && !disabled;
  const submit = async () => {
    const trimmed = text.trim();
    if (running && onSteer) {
      if (!trimmed || sending || disabled) return;
      setSending(true);
      const ok = await onSteer(trimmed);
      setSending(false);
      if (ok) setText("");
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
      if (!rest) {
        setText("");
        return;
      }
      setSending(true);
      const ok = await onSend(rest, attachments, images);
      setSending(false);
      if (ok) {
        setText("");
        setAttachments([]);
        setImages([]);
        setMention(null);
      }
      ref.current?.focus();
      return;
    }
    setSending(true);
    const ok = await onSend(trimmed || "请查看附带的图片。", attachments, images);
    setSending(false);
    if (ok) {
      setText("");
      setAttachments([]);
      setImages([]);
      setMention(null);
    }
    ref.current?.focus();
  };

  const discuss = config.mode === "discuss";
  const collab = config.mode === "collab";
  const planMode = config.mode === "plan";
  const research = config.mode === "research";
  const direct = config.mode === "direct";
  const isMultiStage = activeMode.stages.length > 1;
  const showSteerBanner = running && activeMode.capabilities.supports_steering && isMultiStage && !!onSteer;
  const popupOpen = mention != null;

  return (
    <div className="relative">
      {popupOpen && (
        <div className="absolute bottom-full left-2 right-2 z-40 mb-2 max-h-[320px] origin-bottom animate-popUp overflow-y-auto rounded-xl border border-line bg-panel p-1 shadow-pop dark:border-white/10">
          {!workspace ? (
            <div className="px-3 py-2.5 text-[12.5px] text-subtle">先选择一个项目文件夹，才能用 @ 引用文件。</div>
          ) : results.length === 0 ? (
            <div className="px-3 py-2.5 text-[12.5px] text-subtle">{searching ? "搜索中…" : mention.query ? `没有匹配「${mention.query}」的文件` : "没有文件"}</div>
          ) : (
            <>
              <MenuLabel>引用文件</MenuLabel>
              {results.map((path, i) => {
                const Icon = fileIcon(path);
                const name = path.split("/").pop() ?? path;
                const dir = path.slice(0, path.length - name.length).replace(/\/$/, "");
                return (
                  <button
                    key={path}
                    type="button"
                    onMouseDown={(e) => {
                      e.preventDefault();
                      pick(path);
                    }}
                    onMouseEnter={() => setSel(i)}
                    className={cn("flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left", i === sel && "bg-hover")}
                  >
                    <Icon size={14} className="shrink-0 text-subtle" />
                    <span className="shrink-0 text-[13px]">{name}</span>
                    <span className="min-w-0 truncate text-[12px] text-subtle">{dir}</span>
                  </button>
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
        {attachments.length > 0 && (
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
            setMention(findMention(e.target.value, e.target.selectionStart ?? e.target.value.length));
          }}
          onClick={syncMention}
          onKeyUp={(e) => {
            if (["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) syncMention();
          }}
          onBlur={() => window.setTimeout(() => setMention(null), 120)}
          onKeyDown={(e) => {
            if (popupOpen && workspace && results.length > 0) {
              if (e.key === "ArrowDown") {
                e.preventDefault();
                setSel((s) => (s + 1) % results.length);
                return;
              }
              if (e.key === "ArrowUp") {
                e.preventDefault();
                setSel((s) => (s - 1 + results.length) % results.length);
                return;
              }
              if ((e.key === "Enter" || e.key === "Tab") && !e.nativeEvent.isComposing) {
                e.preventDefault();
                pick(results[sel] ?? results[0]);
                return;
              }
            }
            if (popupOpen && e.key === "Escape") {
              e.preventDefault();
              setMention(null);
              return;
            }
            if (e.key === "Escape" && running) {
              e.preventDefault();
              onStop();
              return;
            }
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              void submit();
            }
          }}
          placeholder={
            disabled
              ? disabledReason
              : running
                ? discuss || collab || research
                  ? research
                    ? "作为主导者输入纠偏指示，按 Enter 立即打断并回正假说方向（输入 /converge 提前设计实验方案）…"
                    : "作为主导者输入纠偏指示，按 Enter 立即打断当前发言并回正方向（输入 /converge 提前总结）…"
                  : "运行中：输入补充指示按 Enter 可中途纠偏（或输入 /compact 压缩上下文）…"
                : research
                  ? workspace
                    ? "提出你想验证的科学问题或机制假说：假说 ⇄ 红队证伪 → 最小对照实验 → 实证裁决并写入假设账本"
                    : "提出科学假说：探索者 ⇄ 红队证伪 → 输出最小实验蓝图并存入假设账本（绑定工作区后可自动跑实验）"
                  : discuss
                      ? `提出议题，发散与评议角色会先多轮充分讨论并汇总共识，不贸然执行${workspace ? "（仅只读参考代码）" : ""}`
                      : planMode
                        ? "规划执行：智能体先只读调研并给出可执行计划，等你批准后再动手"
                        : collab
                          ? `描述任务，发散、评审、收敛、执行四个角色会协作完成${workspace ? "，@ 引用文件，可粘贴截图" : ""}`
                          : direct
                            ? workspace
                              ? "让智能体读代码、改文件、跑命令，@ 引用文件，支持粘贴截图或 /discuss /plan /council"
                              : "有什么可以帮你？支持粘贴截图或输入 /research /discuss /council 切换模式"
                            : `${activeMode.name}：${activeMode.tagline || "输入你的问题或任务"}${workspace && activeMode.capabilities.forced_permission === "read_only" ? "（仅只读参考代码）" : ""}`
          }
          className="composer-autosize block max-h-[260px] w-full resize-none bg-transparent px-4 pb-1 pt-3.5 text-[14.5px] leading-6 outline-none placeholder:text-subtle disabled:opacity-60"
        />

        <div className="composer-bar flex flex-wrap items-center justify-between gap-x-1 gap-y-1 px-2 pb-2 pt-1">
          <div className="flex min-w-0 flex-wrap items-center gap-0.5">
            <PlusMenu workspace={workspace} onAt={insertAt} onBrowse={p.onBrowse}
              onPickImages={() => imgInputRef.current?.click()} />
            <ModeMenu
              config={config}
              set={set}
              modes={modeList}
              activeMode={activeMode}
              pinnedModeIds={pinnedModeIds}
              onTogglePinMode={p.onTogglePinMode}
            />
            {workspace && activeMode.capabilities.forced_permission !== "read_only" && <PermissionMenu config={config} set={set} />}
            <OptionsMenu {...p} set={set} codex={!!(workspace && codexAvailable)} activeMode={activeMode} modes={modeList} />
          </div>

          <div className="ml-auto flex min-w-0 max-w-full items-center gap-1">
            <ModelMenu config={config} activeMode={activeMode} models={p.models} modelsError={p.modelsError} onReloadModels={p.onReloadModels}
              onChange={(lineup) => set({ lineup })} />
            {running ? (
              <div className="flex items-center gap-1">
                {canSteer && (
                  <button
                    type="button"
                    onClick={() => void submit()}
                    title="作为主导者立即插话纠偏（Enter）"
                    className="flex h-8 shrink-0 items-center justify-center gap-1.5 rounded-full bg-sky-600 px-3 text-[12px] font-medium text-white transition-transform hover:bg-sky-500 active:scale-95"
                  >
                    <Send size={13} />
                    <span>插话纠偏</span>
                  </button>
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

      {!workspace && !disabled && (
        <div className="mt-2 flex flex-wrap items-center justify-center gap-x-1.5 px-2 text-[12px] text-subtle">
          <FolderOpen size={13} className="shrink-0" />
          <span>未选择项目文件夹：智能体现在只能聊天，不能创建、修改文件或运行命令。</span>
          <button type="button" onClick={p.onBrowse} className="font-medium text-accent hover:underline">
            选择文件夹
          </button>
        </div>
      )}
    </div>
  );
}

export const Composer = memo(ComposerImpl);

// ---------- 底栏菜单 ----------

function PlusMenu({ workspace, onAt, onBrowse, onPickImages }: {
  workspace: Workspace | null;
  onAt: () => void; onBrowse: () => void; onPickImages: () => void;
}) {
  return (
    <Popover
      side="top"
      className="w-[260px] p-1"
      trigger={({ toggle, open }) => (
        <button type="button" onClick={toggle} aria-label="添加上下文" title="添加文件、图片或切换项目" className={cn("flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-muted transition-colors hover:bg-hover hover:text-fg", open && "bg-hover text-fg")}>
          <Plus size={18} strokeWidth={1.75} />
        </button>
      )}
    >
      {(close) => (
        <>
          <MenuItem icon={AtSign} label="引用文件" desc={workspace ? "也可以直接输入 @" : "需要先选择项目文件夹"} disabled={!workspace}
            onClick={() => { close(); onAt(); }} />
          <MenuItem icon={ImagePlus} label="添加图片" desc="也可以直接在输入框粘贴截图（最多 6 张）"
            onClick={() => { close(); onPickImages(); }} />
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
  config, set, modes, activeMode, pinnedModeIds, onTogglePinMode,
}: {
  config: RunConfig;
  set: (p: Partial<RunConfig>) => void;
  modes: ModeSpec[];
  activeMode: ModeSpec;
  pinnedModeIds: string[];
  onTogglePinMode?: (id: string) => void;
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
  const canCodex = p.codex && activeMode.capabilities.supports_codex_engine;
  const [name, setName] = useState("");
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const summary = [
    ...activeMode.options.map((opt) => summarizeOption(config, opt, activeMode.id)),
    config.tools.includes("web_search") && "联网",
    canCodex && config.engine === "codex" && "Codex",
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
          {canCodex && (
            <OptionRow label="执行引擎" desc={config.engine === "codex" ? "交给本机 Codex CLI，命令在它的沙箱里运行" : "本应用的工具循环，命令逐条经你批准"}>
              <Segmented size="sm" value={config.engine ?? "builtin"} onChange={(v) => set({ engine: v })}
                options={[{ value: "builtin", label: "内置" }, { value: "codex", label: "Codex" }]} />
            </OptionRow>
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
