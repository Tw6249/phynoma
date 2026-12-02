import { memo, useMemo, useState } from "react";
import {
  AlarmClock, Archive, ArchiveRestore, Check, CheckCircle2, ChevronRight, Folder, FolderOpen,
  FolderPlus, GitBranch, GitFork, MoreHorizontal, PanelLeftClose, Pencil, Pin, PinOff, Puzzle,
  RotateCcw, Search, Settings2, Sparkles, SquarePen, Trash2, X,
} from "lucide-react";
import type { Conversation, Health, KeyLimit, LifecycleState, Quota, Workspace } from "../lib/types";
import { MOD_KEY, modKbd } from "../lib/desktop";
import { relTime } from "../lib/format";
import { formatQuotaBrief } from "../lib/quota";
import type { GatewayTab } from "./GatewayModal";
import { Logo } from "./Logo";
import { cn, Collapse, IconButton, Kbd, MenuItem, MenuLabel, MenuSeparator, Popover, Ring, Tip } from "./ui";

export { Logo };

interface Props {
  conversations: Conversation[];
  activeId: string | null;
  onSelect: (id: string) => void;
  onNew: (ws?: Workspace | null) => void;
  onBrowse?: () => void;
  onCreateWorktree?: (ws: Workspace) => void;
  onRename: (id: string, title: string) => void;
  onDelete: (id: string) => void;
  onTogglePin?: (c: Conversation) => void;
  onSetLifecycle?: (c: Conversation, state: LifecycleState, snoozeUntil?: number | null) => void;
  onRegenerateTitle?: (c: Conversation) => void;
  onCollapse: () => void;
  onSearch: () => void;
  onOpenGateway: (tab?: GatewayTab) => void;
  health: Health | null;
  backendDown: boolean;
  quotas: Quota[];
}

interface Group {
  key: string;
  ws: Workspace | null;
  items: Conversation[];
}

const SHOW = 5;

function snoozePresetTs(kind: "1h" | "3h" | "tomorrow" | "indefinite"): number {
  const now = Date.now() / 1000;
  if (kind === "1h") return now + 3600;
  if (kind === "3h") return now + 3 * 3600;
  if (kind === "tomorrow") {
    const d = new Date();
    d.setDate(d.getDate() + 1);
    d.setHours(9, 0, 0, 0);
    return d.getTime() / 1000;
  }
  return -1;
}

function SidebarImpl(p: Props) {
  const [settledOpen, setSettledOpen] = useState(false);
  const [snoozedOpen, setSnoozedOpen] = useState(false);
  const [archivedOpen, setArchivedOpen] = useState(false);

  const buckets = useMemo(() => {
    const sorted = [...p.conversations].sort((a, b) => b.updated_at - a.updated_at);
    const pinned: Conversation[] = [];
    const working: Conversation[] = [];
    const active: Conversation[] = [];
    const settled: Conversation[] = [];
    const snoozed: Conversation[] = [];
    const archived: Conversation[] = [];

    for (const c of sorted) {
      const st = c.lifecycle_state ?? "active";
      if (st === "archived") {
        archived.push(c);
      } else if (st === "settled") {
        settled.push(c);
      } else if (st === "snoozed") {
        snoozed.push(c);
      } else if (c.pinned) {
        pinned.push(c);
      } else if (c.last_status === "running" || c.last_status === "awaiting_approval") {
        working.push(c);
      } else {
        active.push(c);
      }
    }

    const m = new Map<string, Group>();
    const loose: Conversation[] = [];
    for (const c of active) {
      if (!c.workspace) {
        loose.push(c);
        continue;
      }
      if (!m.has(c.workspace.id)) m.set(c.workspace.id, { key: c.workspace.id, ws: c.workspace, items: [] });
      m.get(c.workspace.id)!.items.push(c);
    }
    return { pinned, working, projects: [...m.values()], chats: loose, settled, snoozed, archived };
  }, [p.conversations]);

  return (
    <aside className="studio-sidebar window-chrome flex h-full w-full flex-col border-r border-hairline bg-sidebar">
      <div className="studio-sidebar-header app-drag flex h-11 shrink-0 items-center gap-2.5 pl-3.5 pr-2">
        <Logo size={15} />
        <span className="min-w-0 truncate font-display text-[13.5px] font-semibold tracking-[-0.015em] text-fg/95">Phynoma</span>
        <div className="app-no-drag ml-auto flex items-center gap-0.5">
          <IconButton icon={Search} label="搜索与命令" kbd={modKbd("K")} onClick={p.onSearch} size={15} />
          <IconButton icon={PanelLeftClose} label="收起侧栏" kbd={modKbd("B")} onClick={p.onCollapse} size={15} tipAlign="right" />
        </div>
      </div>

      <div className="flex items-center gap-1.5 px-2.5 pb-1 pt-1">
        <button
          type="button"
          onClick={() => p.onNew()}
          className="group flex h-8 flex-1 items-center gap-2 rounded-lg border border-hairline-strong bg-panel/85 px-2.5 text-[13px] font-medium text-fg/90 shadow-pill transition-[color,background-color,border-color,box-shadow,transform] duration-150 ease-out hover:bg-panel active:scale-[0.98] dark:bg-panel/70 dark:hover:bg-panel"
        >
          <SquarePen size={14} strokeWidth={1.85} className="text-mode" />
          <span>新线程</span>
          <span className="ml-auto hidden items-center gap-0.5 group-hover:flex group-focus-visible:flex">
            <Kbd>{MOD_KEY}</Kbd>
            <Kbd>⇧</Kbd>
            <Kbd>O</Kbd>
          </span>
        </button>
        {p.onBrowse && (
          <button
            type="button"
            title="打开项目文件夹"
            onClick={p.onBrowse}
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-hairline-strong bg-panel/75 text-muted shadow-pill transition-[color,background-color,transform] duration-150 ease-out hover:bg-panel hover:text-fg active:scale-[0.95]"
          >
            <FolderPlus size={14} strokeWidth={1.8} />
          </button>
        )}
      </div>

      <nav className="sidebar-scroller mt-2.5 min-h-0 flex-1 overflow-y-auto px-2 pb-3">
        {p.conversations.length === 0 && (
          <p className="px-2.5 py-4 text-[12.5px] leading-5 text-subtle">还没有会话。选择一个项目文件夹，或直接开始聊天。</p>
        )}

        {buckets.pinned.length > 0 && (
          <div className="mb-3">
            <SectionLabel>置顶</SectionLabel>
            <Items items={buckets.pinned} {...p} />
          </div>
        )}

        {buckets.working.length > 0 && (
          <div className="mb-3">
            <SectionLabel>进行中 ({buckets.working.length})</SectionLabel>
            <Items items={buckets.working} {...p} />
          </div>
        )}

        {buckets.projects.length > 0 && <SectionLabel>项目</SectionLabel>}
        {buckets.projects.map((g) => (
          <ProjectGroup key={g.key} g={g} {...p} />
        ))}

        {buckets.chats.length > 0 && <SectionLabel className={buckets.projects.length ? "mt-3" : ""}>聊天</SectionLabel>}
        <Items items={buckets.chats} {...p} />

        {buckets.snoozed.length > 0 && (
          <CollapsibleDrawer
            title={`已延后 (${buckets.snoozed.length})`}
            open={snoozedOpen || buckets.snoozed.some((c) => c.id === p.activeId)}
            onToggle={() => setSnoozedOpen((v) => !v)}
          >
            <Items items={buckets.snoozed} {...p} />
          </CollapsibleDrawer>
        )}

        {buckets.settled.length > 0 && (
          <CollapsibleDrawer
            title={`已完成 (${buckets.settled.length})`}
            open={settledOpen || buckets.settled.some((c) => c.id === p.activeId)}
            onToggle={() => setSettledOpen((v) => !v)}
          >
            <Items items={buckets.settled} {...p} />
          </CollapsibleDrawer>
        )}

        {buckets.archived.length > 0 && (
          <CollapsibleDrawer
            title={`已归档 (${buckets.archived.length})`}
            open={archivedOpen || buckets.archived.some((c) => c.id === p.activeId)}
            onToggle={() => setArchivedOpen((v) => !v)}
          >
            <Items items={buckets.archived} {...p} />
          </CollapsibleDrawer>
        )}
      </nav>

      <StatusFooter {...p} />
    </aside>
  );
}

export const Sidebar = memo(SidebarImpl);

function SectionLabel({ children, className }: { children: React.ReactNode; className?: string }) {
  return <div className={cn("px-2.5 pb-1 pt-1 text-[11.5px] font-medium text-subtle", className)}>{children}</div>;
}

function CollapsibleDrawer({
  title,
  open,
  onToggle,
  children,
}: {
  title: string;
  open: boolean;
  onToggle: () => void;
  children: React.ReactNode;
}) {
  return (
    <div className="mt-3">
      <button
        type="button"
        onClick={onToggle}
        className="flex w-full items-center gap-1.5 rounded-lg px-2 py-1 text-[11.5px] font-medium text-subtle transition-colors hover:bg-hover/60 hover:text-fg"
      >
        <ChevronRight size={12} className={cn("transition-transform duration-150", open && "rotate-90")} />
        <span>{title}</span>
      </button>
      <Collapse open={open}>
        <div className="mt-0.5">{children}</div>
      </Collapse>
    </div>
  );
}

function ProjectGroup({ g, ...p }: { g: Group } & Props) {
  const [collapsed, setCollapsed] = useState(false);
  const hasActive = g.items.some((c) => c.id === p.activeId);
  const FolderIcon = g.ws?.is_worktree ? GitBranch : collapsed ? Folder : FolderOpen;
  return (
    <div className="mb-1.5">
      <div
        role="button"
        tabIndex={0}
        title={g.ws?.path}
        onClick={() => setCollapsed(!collapsed)}
        onKeyDown={(e) => e.key === "Enter" && setCollapsed(!collapsed)}
        className="group/proj flex h-8 cursor-pointer items-center gap-2 rounded-lg px-2 text-[12.5px] transition-colors hover:bg-hover/70"
      >
        <FolderIcon
          size={14}
          strokeWidth={1.8}
          className={cn("shrink-0", g.ws?.is_worktree ? "text-accent" : hasActive ? "text-fg/85" : "text-subtle")}
        />
        <span className="min-w-0 flex-1 truncate font-medium text-fg/85">{g.ws?.name}</span>
        {g.ws?.branch && (
          <span className="max-w-[74px] shrink-0 truncate rounded bg-soft px-1.5 py-0.5 font-mono text-[10px] text-subtle group-hover/proj:hidden">
            {g.ws.branch}
          </span>
        )}
        <ChevronRight size={12.5} className={cn("shrink-0 text-subtle opacity-0 transition-all duration-200 ease-spring group-hover/proj:opacity-100 group-focus-within/proj:opacity-100", !collapsed && "rotate-90")} />
        {g.ws?.is_git && p.onCreateWorktree && (
          <span className="group/tip relative hidden group-hover/proj:inline-flex group-focus-within/proj:inline-flex">
            <button
              type="button"
              aria-label="新建隔离 Worktree 会话"
              onClick={(e) => {
                e.stopPropagation();
                if (g.ws) p.onCreateWorktree?.(g.ws);
              }}
              className="rounded p-0.5 text-subtle hover:bg-line hover:text-accent"
            >
              <GitBranch size={12.5} />
            </button>
            <Tip align="right">新建隔离 Worktree</Tip>
          </span>
        )}
        <span className="group/tip relative hidden group-hover/proj:inline-flex group-focus-within/proj:inline-flex">
          <button
            type="button"
            aria-label="在此项目中新建线程"
            onClick={(e) => {
              e.stopPropagation();
              p.onNew(g.ws);
            }}
            className="rounded p-0.5 text-subtle hover:bg-line hover:text-fg"
          >
            <SquarePen size={12.5} />
          </button>
          <Tip align="right">在此项目中新建线程</Tip>
        </span>
      </div>
      <Collapse open={!collapsed}>
        <Items items={g.items} indent {...p} />
      </Collapse>
    </div>
  );
}

function Items({ items, indent, ...p }: { items: Conversation[]; indent?: boolean } & Props) {
  const [all, setAll] = useState(false);
  const activeIdx = items.findIndex((c) => c.id === p.activeId);
  const limit = all ? items.length : Math.max(SHOW, activeIdx + 1);
  return (
    <>
      {items.slice(0, limit).map((c) => (
        <ConversationItem
          key={c.id}
          c={c}
          indent={indent}
          active={c.id === p.activeId}
          onSelect={() => p.onSelect(c.id)}
          onRename={(t) => p.onRename(c.id, t)}
          onDelete={() => p.onDelete(c.id)}
          onTogglePin={p.onTogglePin ? () => p.onTogglePin?.(c) : undefined}
          onSetLifecycle={p.onSetLifecycle ? (st, su) => p.onSetLifecycle?.(c, st, su) : undefined}
          onRegenerateTitle={p.onRegenerateTitle ? () => p.onRegenerateTitle?.(c) : undefined}
        />
      ))}
      {items.length > SHOW && (
        <button
          type="button"
          onClick={() => setAll(!all)}
          className={cn("flex h-7 w-full items-center rounded-lg text-[12.5px] text-subtle transition-colors hover:text-fg", indent ? "pl-[34px]" : "pl-2.5")}
        >
          {all ? "收起" : `展开显示（还有 ${items.length - limit} 个）`}
        </button>
      )}
    </>
  );
}

function ConversationItem({
  c, active, indent, onSelect, onRename, onDelete, onTogglePin, onSetLifecycle, onRegenerateTitle,
}: {
  c: Conversation;
  active: boolean;
  indent?: boolean;
  onSelect: () => void;
  onRename: (t: string) => void;
  onDelete: () => void;
  onTogglePin?: () => void;
  onSetLifecycle?: (state: LifecycleState, snoozeUntil?: number | null) => void;
  onRegenerateTitle?: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(c.title);
  const [confirm, setConfirm] = useState(false);
  const state = c.lifecycle_state ?? "active";

  if (editing) {
    const commit = () => {
      const t = title.trim();
      if (t && t !== c.title) onRename(t);
      setEditing(false);
    };
    return (
      <div className={cn("flex h-8 items-center rounded-lg bg-panel pr-2 shadow-pill", indent ? "pl-[34px]" : "pl-2.5")}>
        <input
          autoFocus
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          onFocus={(e) => e.target.select()}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.nativeEvent.isComposing) commit();
            if (e.key === "Escape") setEditing(false);
          }}
          onBlur={commit}
          className="min-w-0 flex-1 bg-transparent text-[13px] outline-none"
        />
      </div>
    );
  }

  return (
    <div
      role="button"
      tabIndex={0}
      onClick={onSelect}
      onKeyDown={(e) => e.key === "Enter" && onSelect()}
      onMouseLeave={() => setConfirm(false)}
      className={cn(
        "group relative flex h-8 cursor-pointer items-center rounded-lg pr-1.5 text-[13px] transition-colors duration-100",
        indent ? "pl-[34px]" : "pl-2.5",
        active
          ? "bg-panel font-medium text-fg shadow-pill dark:bg-panel dark:ring-1 dark:ring-white/[0.08]"
          : "text-fg/75 hover:bg-hover/65 hover:text-fg",
        state === "archived" && "opacity-60",
      )}
    >
      {active && <span className="absolute left-1 top-1.5 bottom-1.5 w-[2.5px] rounded-full bg-mode transition-colors duration-200" />}
      {c.pinned && <Pin size={10.5} className="mr-1 shrink-0 fill-current text-accent" aria-label="已置顶" />}
      {c.parent_id && <GitFork size={11.5} className="mr-1 shrink-0 text-subtle" aria-label="分支会话" />}
      <span className="min-w-0 flex-1 truncate">{c.title}</span>
      {Boolean(c.queued_count && c.queued_count > 0) && (
        <span className="ml-1 shrink-0 rounded bg-sky-500/15 px-1 font-mono text-[10px] text-sky-700 dark:text-sky-300" title={`排队中：${c.queued_count} 条`}>
          +{c.queued_count}
        </span>
      )}
      <span className={cn("ml-1.5 flex shrink-0 items-center group-hover:hidden group-focus-within:hidden", confirm && "hidden")}>
        {c.last_status === "running" ? (
          <Ring size={11} className="text-mode" />
        ) : c.last_status === "awaiting_approval" ? (
          <span className="h-[7px] w-[7px] rounded-full bg-amber-500" title="等待你确认" />
        ) : state === "snoozed" ? (
          <AlarmClock size={11.5} className="text-subtle" />
        ) : (
          <span className="text-[11.5px] tabular-nums text-subtle">{relTime(c.updated_at)}</span>
        )}
      </span>
      <div className={cn("ml-1 hidden shrink-0 items-center group-hover:flex group-focus-within:flex", confirm && "flex")} onClick={(e) => e.stopPropagation()}>
        {confirm ? (
          <>
            <button type="button" title="确认删除" onClick={onDelete} className="rounded p-1 text-red-500 hover:bg-red-500/10">
              <Check size={13} />
            </button>
            <button type="button" title="取消" onClick={() => setConfirm(false)} className="rounded p-1 text-muted hover:bg-line">
              <X size={13} />
            </button>
          </>
        ) : (
          <>
            {onSetLifecycle && state === "active" && (
              <button
                type="button"
                title="标记已完成（Settle）"
                onClick={() => onSetLifecycle("settled")}
                className="rounded p-1 text-subtle hover:bg-line hover:text-emerald-600 dark:hover:text-emerald-400"
              >
                <CheckCircle2 size={12.5} />
              </button>
            )}
            {onSetLifecycle && state !== "active" && (
              <button
                type="button"
                title="恢复为活跃"
                onClick={() => onSetLifecycle("active")}
                className="rounded p-1 text-subtle hover:bg-line hover:text-fg"
              >
                <RotateCcw size={12} />
              </button>
            )}
            <Popover
              align="right"
              className="w-[196px] p-1"
              trigger={({ toggle, open }) => (
                <button
                  type="button"
                  title="更多线程操作"
                  onClick={toggle}
                  className={cn("rounded p-1 text-subtle hover:bg-line hover:text-fg", open && "bg-line text-fg")}
                >
                  <MoreHorizontal size={12.5} />
                </button>
              )}
            >
              {(close) => (
                <>
                  {onTogglePin && (
                    <MenuItem
                      icon={c.pinned ? PinOff : Pin}
                      label={c.pinned ? "取消置顶" : "置顶线程"}
                      onClick={() => { close(); onTogglePin(); }}
                    />
                  )}
                  <MenuItem
                    icon={Pencil}
                    label="重命名"
                    onClick={() => { close(); setTitle(c.title); setEditing(true); }}
                  />
                  {onRegenerateTitle && (
                    <MenuItem
                      icon={Sparkles}
                      label="AI 重新生成标题"
                      onClick={() => { close(); onRegenerateTitle(); }}
                    />
                  )}
                  {onSetLifecycle && (
                    <>
                      <MenuSeparator />
                      {state !== "settled" ? (
                        <MenuItem
                          icon={CheckCircle2}
                          label="标记已完成（Settle）"
                          onClick={() => { close(); onSetLifecycle("settled"); }}
                        />
                      ) : (
                        <MenuItem
                          icon={RotateCcw}
                          label="取消完成（重新激活）"
                          onClick={() => { close(); onSetLifecycle("active"); }}
                        />
                      )}
                      {state !== "snoozed" ? (
                        <>
                          <MenuLabel>延后提醒（Snooze）</MenuLabel>
                          <MenuItem icon={AlarmClock} label="延后 1 小时" onClick={() => { close(); onSetLifecycle("snoozed", snoozePresetTs("1h")); }} />
                          <MenuItem icon={AlarmClock} label="延后 3 小时" onClick={() => { close(); onSetLifecycle("snoozed", snoozePresetTs("3h")); }} />
                          <MenuItem icon={AlarmClock} label="明天上午 9:00" onClick={() => { close(); onSetLifecycle("snoozed", snoozePresetTs("tomorrow")); }} />
                          <MenuItem icon={AlarmClock} label="无限期延后" onClick={() => { close(); onSetLifecycle("snoozed", snoozePresetTs("indefinite")); }} />
                        </>
                      ) : (
                        <MenuItem
                          icon={AlarmClock}
                          label="立即唤醒"
                          onClick={() => { close(); onSetLifecycle("active"); }}
                        />
                      )}
                      <MenuSeparator />
                      {state !== "archived" ? (
                        <MenuItem
                          icon={Archive}
                          label="归档线程"
                          onClick={() => { close(); onSetLifecycle("archived"); }}
                        />
                      ) : (
                        <MenuItem
                          icon={ArchiveRestore}
                          label="取消归档"
                          onClick={() => { close(); onSetLifecycle("active"); }}
                        />
                      )}
                    </>
                  )}
                  <MenuSeparator />
                  <MenuItem
                    icon={Trash2}
                    label="删除线程"
                    danger
                    iconClass="text-red-500"
                    onClick={() => { close(); setConfirm(true); }}
                  />
                </>
              )}
            </Popover>
          </>
        )}
      </div>
    </div>
  );
}

// ---------- 底部状态与设置 ----------

const PERIOD: Record<string, string> = { week: "本周", day: "今日", month: "本月", "5h": "5 小时内", total: "累计" };

function hostOf(url: string | undefined): string {
  if (!url) return "";
  try {
    return new URL(url).host;
  } catch {
    return url;
  }
}

function StatusFooter(p: Props) {
  const { health, backendDown, quotas } = p;
  const isBuiltin = health?.gateway_mode === "builtin" || !!health?.magpie?.builtin;
  const providersCount = health?.providers_count ?? health?.magpie?.providers ?? 0;
  const groupsCount = health?.groups_count ?? health?.magpie?.groups ?? 0;
  const hasExternalReady = Boolean(health?.claude || health?.codex || health?.engines?.some((e) => e.id !== "builtin" && e.available));
  const noProviders = isBuiltin && !!health && providersCount === 0;
  const externalOnlyReady = noProviders && hasExternalReady;
  const up = !!health?.magpie && !backendDown;
  const state = backendDown
    ? "后端未连接"
    : health && !health.magpie
      ? "外部 Magpie 未运行"
      : externalOnlyReady
        ? health?.claude
          ? "Claude Code 就绪"
          : "Codex 就绪"
        : noProviders
          ? "待配置模型源"
          : isBuiltin && health
            ? "内置网关"
            : health
              ? "外部 Magpie"
              : "正在连接…";
  const lim = health?.key_limit;
  const needsAttention = Boolean((noProviders && !hasExternalReady) || (health?.local_magpie_plugins_detected && !health?.magpie?.plugins && !hasExternalReady));
  return (
    <div className="flex shrink-0 items-center gap-1 border-t border-hairline p-2">
      <div className="min-w-0 flex-1">
        <Popover
          side="top"
          className="w-[272px]"
          trigger={({ toggle, open }) => (
            <button
              type="button"
              onClick={toggle}
              title="查看引擎与网关运行状态"
              className={cn(
                "flex h-9 w-full items-center gap-2 rounded-lg px-2.5 text-left text-[12.5px] transition-colors hover:bg-hover/70",
                open && "bg-hover/70",
              )}
            >
              <span
                className={cn(
                  "h-[7px] w-[7px] shrink-0 rounded-full",
                  backendDown || (health && !health.magpie)
                    ? "bg-red-500"
                    : noProviders && !hasExternalReady
                      ? "bg-amber-500"
                      : up
                        ? "bg-emerald-500"
                        : "bg-subtle",
                )}
              />
              <span className={cn("truncate font-medium", !up && health && "text-red-600 dark:text-red-400", noProviders && !hasExternalReady && "text-amber-600 dark:text-amber-400")}>
                {state}
              </span>
              {up && !noProviders && !lim && (
                <span className="min-w-0 truncate text-[11.5px] text-subtle">
                  {isBuiltin ? `${providersCount} 模型源${groupsCount ? ` · ${groupsCount} 组` : ""}` : hostOf(health?.gateway)}
                </span>
              )}
              {up && lim && (
                <span className={cn("ml-auto shrink-0 font-mono text-[11.5px] tabular-nums", lim.spent ? "text-red-500" : "text-subtle")}>
                  ${(lim.cost ?? 0).toFixed(2)}
                  {lim.cost_limit != null && `/${lim.cost_limit.toFixed(0)}`}
                </span>
              )}
            </button>
          )}
        >
          {(close) => (
            <div className="p-1.5">
              {backendDown ? (
                <div className="px-2 py-1.5 text-[12.5px] leading-5">
                  <div className="font-medium text-red-600 dark:text-red-400">后端未连接</div>
                  <div className="mt-1 text-muted">重新运行 scripts\launch.ps1，或在 backend 目录运行 python -m studio.api.server。</div>
                </div>
              ) : health && !health.magpie ? (
                <div className="px-2 py-1.5 text-[12.5px] leading-5">
                  <div className="font-medium text-red-600 dark:text-red-400">外部 Magpie 未运行</div>
                  <div className="mt-1 text-muted">请启动 Magpie（{health.gateway}），或在设置中切换回内置网关。</div>
                </div>
              ) : isBuiltin ? (
                <div className="px-2 pb-1 pt-1.5">
                  <div className="flex items-center gap-2 text-[13px]">
                    <span className={cn("h-[7px] w-[7px] rounded-full", noProviders ? "bg-amber-500" : "bg-emerald-500")} />
                    <span className="font-medium">{noProviders ? "尚未配置模型源" : "内置网关运行中"}</span>
                  </div>
                  <div className="mt-1 text-[12px] text-subtle">
                    {noProviders
                      ? "打开设置一键迁移本机 Magpie 配置或添加 API"
                      : `${providersCount} 个模型源 · ${groupsCount} 个路由组 · 独立运行`}
                  </div>
                  {lim && <KeyLimitBar limit={lim} />}
                </div>
              ) : (
                <div className="px-2 pb-1 pt-1.5">
                  <div className="flex items-center gap-2 text-[13px]">
                    <span className="h-[7px] w-[7px] rounded-full bg-emerald-500" />
                    <span className="font-medium">外部 Magpie 已连接</span>
                    {health?.magpie && <span className="text-[12px] text-subtle">v{health.magpie.version}</span>}
                  </div>
                  <div className="mt-1 text-[12px] text-subtle">
                    网关 {hostOf(health?.gateway)}
                    {health?.plugin && " · 已接入 Agents"}
                  </div>
                  {lim && <KeyLimitBar limit={lim} />}
                </div>
              )}
              {quotas.length > 0 && (
                <>
                  <MenuSeparator />
                  <MenuLabel>{isBuiltin ? "本周期用量与配额" : "供应商余额"}</MenuLabel>
                  <div className="space-y-0.5 px-2 pb-1">
                    {quotas.slice(0, 6).map((quota) => {
                      const brief = formatQuotaBrief(quota);
                      const tip = [brief.tooltip, readAt(quota)].filter(Boolean).join("\n") || undefined;
                      return (
                        <div key={quota.provider} className="flex items-center justify-between gap-2 text-[12px]" title={tip}>
                          <span className="truncate text-muted">{quota.name}</span>
                          <span className="shrink-0 font-mono text-[11.5px]">{brief.text}</span>
                        </div>
                      );
                    })}
                  </div>
                </>
              )}
              {!backendDown && (
                <>
                  <MenuSeparator />
                  <div className="flex items-center justify-between gap-2 px-1.5 pt-0.5">
                    <button
                      type="button"
                      onClick={() => {
                        close();
                        p.onOpenGateway(noProviders ? "general:backup" : "budget");
                      }}
                      className="rounded-md px-2 py-1 text-[12px] font-medium text-accent hover:bg-hover"
                    >
                      {noProviders ? "一键迁移 Magpie →" : "预算与用量 →"}
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        close();
                        p.onOpenGateway("models");
                      }}
                      className="rounded-md px-2 py-1 text-[12px] text-muted hover:bg-hover hover:text-fg"
                    >
                      全部设置
                    </button>
                  </div>
                </>
              )}
            </div>
          )}
        </Popover>
      </div>
      <div className="relative flex shrink-0 items-center gap-0.5">
        <IconButton
          icon={Puzzle}
          label="扩展插件"
          tipSide="top"
          tipAlign="right"
          onClick={() => p.onOpenGateway("extensions")}
          className="h-9 w-9"
        />
        <IconButton
          icon={Settings2}
          label="设置"
          kbd={modKbd(",")}
          tipSide="top"
          tipAlign="right"
          onClick={() => p.onOpenGateway()}
          className="h-9 w-9"
        />
        {needsAttention && !backendDown && (
          <span className="pointer-events-none absolute right-1.5 top-1.5 h-2 w-2 rounded-full bg-accent ring-2 ring-sidebar" />
        )}
      </div>
    </div>
  );
}

function KeyLimitBar({ limit }: { limit: KeyLimit }) {
  const cost = limit.cost ?? 0;
  const cap = limit.cost_limit ?? null;
  const ratio = cap ? Math.min(cost / cap, 1) : limit.spent ? 1 : 0;
  const reset = limit.reset ? new Date(limit.reset) : null;
  return (
    <div className="mt-3">
      <div className="flex items-center justify-between text-[12.5px]">
        <span className="text-muted">{PERIOD[limit.period] ?? limit.period}预算</span>
        <span className={cn("font-mono text-[12px]", limit.spent && "font-semibold text-red-500")}>
          {limit.spent && "已用尽 · "}${cost.toFixed(2)}
          {cap != null && <span className="text-subtle"> / ${cap.toFixed(2)}</span>}
        </span>
      </div>
      <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-hover">
        <div
          className={cn("h-full rounded-full transition-[width] duration-500", limit.spent ? "bg-red-500" : ratio > 0.8 ? "bg-amber-500" : "bg-fg/70")}
          style={{ width: `${Math.max(ratio * 100, ratio > 0 ? 2 : 0)}%` }}
        />
      </div>
      {reset && !Number.isNaN(reset.getTime()) && (
        <div className="mt-1 text-[11px] text-subtle">重置于 {reset.toLocaleString("zh-CN", { hour12: false, month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" })}</div>
      )}
    </div>
  );
}

function readAt(q: Quota & { readAt?: string }): string | undefined {
  if (!q.readAt) return undefined;
  const d = new Date(q.readAt);
  return Number.isNaN(d.getTime()) ? undefined : `Magpie 读取于 ${d.toLocaleString("zh-CN", { hour12: false })}`;
}
