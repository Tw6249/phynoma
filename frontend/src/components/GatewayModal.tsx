import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowDown, ArrowUp, Check, ChevronDown, Copy, Cpu, Download, FolderSync, Globe, KeyRound, Keyboard, Layers, Loader2, Lock,
  Monitor, Moon, Plus, Puzzle, RefreshCw, RotateCcw, Server, ShieldCheck, SlidersHorizontal, Sun, Trash2, Upload, Wallet, Wifi, X,
} from "lucide-react";
import { ApiError, api } from "../lib/api";
import { storageGet, storageSet } from "../lib/config";
import { MOD_KEY, modKeys } from "../lib/desktop";
import {
  extractWindowReset, formatPct, formatResetInfo, parseWindowPercent, pctBarClass, pctTextClass,
} from "../lib/quota";
import type { ThemePref } from "../lib/theme";
import type {
  GatewayAffinityMode, GatewayBudgetPeriod, GatewayGroup, GatewayImportPreview,
  GatewayImportSummary, GatewayPreset, GatewayProtocol, GatewayProvider,
  GatewayRoutingMode, GatewaySearchProvider, GatewayState, LocalMagpieInfo, PluginsState, Quota,
} from "../lib/types";
import { Badge, Button, cn, Collapse, Kbd, ResizeHandle, Segmented } from "./ui";
import { useDialog } from "./DialogProvider";
import { EnginesTab } from "./EnginesTab";
import { ExtensionsTab } from "./ExtensionsTab";
import { PluginsTab } from "./PluginsTab";
import { RemoteAccessTab } from "./RemoteAccessTab";
import { SyncTab } from "./SyncTab";
import { UpdateCard } from "./UpdateCard";
import { useExtensions } from "../lib/extensions";

export type GatewayTab =
  | "extensions"
  | "models"
  | "models:api"
  | "models:plugins"
  | "groups"
  | "engines"
  | "budget"
  | "network"
  | "remote"
  | "sync"
  | "general"
  | "general:backup";

type SettingsSection = "extensions" | "models" | "groups" | "engines" | "budget" | "network" | "remote" | "sync" | "general";
type ModelsSub = "api" | "plugins";
type GeneralSub = "prefs" | "backup";

export const SHORTCUTS: [string, string[]][] = [
  ["打开设置", modKeys(",")],
  ["搜索与命令", modKeys("K")],
  ["新聊天", modKeys("⇧", "O")],
  ["侧栏", modKeys("B")],
  ["右侧面板", modKeys("\\")],
  ["终端", modKeys("`")],
  ["聚焦输入框", ["/"]],
  ["停止运行", ["Esc"]],
];

function parseTarget(target: GatewayTab): { section: SettingsSection; modelsSub?: ModelsSub; generalSub?: GeneralSub } {
  if (target === "extensions") return { section: "extensions" };
  if (target === "models:api") return { section: "models", modelsSub: "api" };
  if (target === "models:plugins") return { section: "models", modelsSub: "plugins" };
  if (target === "models") return { section: "models" };
  if (target === "groups") return { section: "groups" };
  if (target === "engines") return { section: "engines" };
  if (target === "budget") return { section: "budget" };
  if (target === "network") return { section: "network" };
  if (target === "remote") return { section: "remote" };
  if (target === "sync") return { section: "sync" };
  if (target === "general:backup") return { section: "general", generalSub: "backup" };
  return { section: "general", generalSub: "prefs" };
}

const PROTO_LABEL: Record<GatewayProtocol, string> = {
  chat: "OpenAI Chat",
  responses: "OpenAI Responses",
  anthropic: "Anthropic",
  gemini: "Google Gemini",
};

const PERIOD_LABEL: Record<GatewayBudgetPeriod, string> = {
  "5h": "5 小时",
  day: "每日",
  week: "每周",
  month: "每月",
  total: "累计",
};

function emptyProvider(preset?: GatewayPreset): GatewayProvider {
  return {
    id: preset?.id ?? "",
    name: preset?.name ?? "",
    preset: preset?.id ?? "",
    enabled: true,
    api_key: "",
    extra_keys: [],
    base_api: preset?.base_api ?? "chat",
    chat_url: preset?.chat_url ?? "",
    responses_url: preset?.responses_url ?? "",
    anthropic_url: preset?.anthropic_url ?? "",
    gemini_url: preset?.gemini_url ?? "",
    models: preset?.models ? [...preset.models] : [],
    headers: {},
    proxy: "",
    fallback: "",
    upstream_prefix: "",
    source: "manual",
    note: "",
  };
}

function emptyGroup(id = ""): GatewayGroup {
  return {
    id,
    name: id,
    members: [],
    routing: "order",
    weights: {},
    affinity: "session",
    effort: "",
  };
}

export function GatewayModal({
  open,
  initialTab = "models",
  targetNonce = 0,
  theme,
  onTheme,
  quotas = [],
  onClose,
  onChanged,
  onToast,
}: {
  open: boolean;
  initialTab?: GatewayTab;
  targetNonce?: number;
  theme: ThemePref;
  onTheme: (t: ThemePref) => void;
  quotas?: Quota[];
  onClose: () => void;
  onChanged: () => void;
  onToast: (msg: string) => void;
}) {
  const ext = useExtensions();
  const parsedInit = parseTarget(initialTab);
  const [section, setSection] = useState<SettingsSection>(parsedInit.section);
  const [modelsSub, setModelsSub] = useState<ModelsSub>(parsedInit.modelsSub ?? "api");
  const [generalSub, setGeneralSub] = useState<GeneralSub>(parsedInit.generalSub ?? "prefs");
  const [state, setState] = useState<GatewayState | null>(null);
  const [pluginsState, setPluginsState] = useState<PluginsState | null>(null);
  const [loading, setLoading] = useState(false);
  const [pluginsLoading, setPluginsLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [mounted, setMounted] = useState(open);
  const [closing, setClosing] = useState(false);
  const [navWidth, setNavWidthState] = useState(() => {
    const w = Number(storageGet("studio.gateway.navWidth"));
    return Number.isFinite(w) && w >= 156 && w <= 300 ? w : 196;
  });
  const navRef = useRef<HTMLElement>(null);
  const navDragStartRef = useRef(navWidth);
  const navLiveWidthRef = useRef(navWidth);
  navLiveWidthRef.current = navWidth;
  const setNavWidth = useCallback((w: number) => {
    const clamped = Math.round(Math.min(300, Math.max(156, w)));
    setNavWidthState(clamped);
    storageSet("studio.gateway.navWidth", String(clamped));
  }, []);

  useEffect(() => {
    if (open) {
      setMounted(true);
      setClosing(false);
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

  useEffect(() => {
    if (!open || targetNonce === 0) return;
    const parsed = parseTarget(initialTab);
    setSection(parsed.section);
    if (parsed.modelsSub) setModelsSub(parsed.modelsSub);
    if (parsed.generalSub) setGeneralSub(parsed.generalSub);
  }, [open, targetNonce, initialTab]);

  const loadPlugins = useCallback(async () => {
    setPluginsLoading(true);
    try {
      setPluginsState(await api.gatewayPlugins());
    } catch {
      /* 插件状态加载失败时不阻塞网关主视图 */
    } finally {
      setPluginsLoading(false);
    }
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      const [gwRes, plRes] = await Promise.allSettled([api.gatewayState(), api.gatewayPlugins()]);
      if (gwRes.status === "fulfilled") {
        setState(gwRes.value);
      } else {
        setErr(gwRes.reason instanceof Error ? gwRes.reason.message : String(gwRes.reason));
      }
      if (plRes.status === "fulfilled") {
        setPluginsState(plRes.value);
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (open) void load();
  }, [open, load]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const applyState = useCallback(
    (next: GatewayState, msg?: string) => {
      setState(next);
      onChanged();
      if (msg) onToast(msg);
    },
    [onChanged, onToast],
  );

  if (!mounted) return null;

  const directProviders = state?.config.providers.filter((p) => p.source !== "plugin" && !p.plugin_id) ?? [];
  const enabledDirectCount = directProviders.filter((p) => p.enabled).length;
  const pluginProvidersCount =
    state?.config.providers.filter((p) => (p.source === "plugin" || Boolean(p.plugin_id)) && p.enabled).length ??
    pluginsState?.providers.filter((p) => p.account?.signed_in).length ??
    0;
  const totalSourcesCount = enabledDirectCount + pluginProvidersCount;
  const hasUnsyncedLocalPlugins = Boolean(
    pluginsState?.local_magpie?.found && pluginsState.local_magpie.has_auth && pluginProvidersCount === 0,
  );

  const enabledExtCount = ext.extensions.filter((e) => e.enabled).length;
  const showRemote = ext.hasSettingsTab("remote");
  const showSync = ext.hasSettingsTab("sync");

  const navGroups: {
    title: string;
    items: { id: SettingsSection; label: string; icon: typeof Server; badge?: number; dot?: boolean }[];
  }[] = [
    {
      title: "核心底座",
      items: [
        { id: "engines", label: "执行引擎", icon: Cpu },
        { id: "extensions", label: "扩展插件", icon: Puzzle, badge: enabledExtCount },
        { id: "general", label: "外观与通用", icon: SlidersHorizontal },
      ],
    },
    ...(showRemote || showSync
      ? [
          {
            title: "多端与同步",
            items: [
              ...(showRemote ? [{ id: "remote" as const, label: "远程访问", icon: Wifi }] : []),
              ...(showSync ? [{ id: "sync" as const, label: "Vault 同步", icon: FolderSync }] : []),
            ],
          },
        ]
      : []),
    {
      title: "模型网关",
      items: [
        { id: "models", label: "模型源", icon: Server, badge: totalSourcesCount, dot: hasUnsyncedLocalPlugins },
        { id: "groups", label: "路由组", icon: Layers, badge: state?.config.groups.length },
        { id: "budget", label: "预算与用量", icon: Wallet },
        { id: "network", label: "联网与高级", icon: Globe },
      ],
    },
  ];

  return (
    <div
      className={cn(
        "fixed inset-0 z-[85] flex items-center justify-center bg-black/35 p-4 backdrop-blur-[3px]",
        closing ? "pointer-events-none animate-overlayOut" : "animate-overlay",
      )}
      onMouseDown={onClose}
    >
      <div
        className={cn(
          "flex h-[min(760px,88vh)] w-[min(980px,95vw)] flex-col overflow-hidden rounded-2xl border border-hairline-strong bg-panel shadow-pop",
          closing ? "animate-popOut" : "animate-popIn",
        )}
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="flex h-13 shrink-0 items-center justify-between border-b border-hairline px-5 py-3">
          <div className="flex items-center gap-2.5">
            <span className={cn("h-2 w-2 rounded-full", state?.config.mode === "builtin" ? "bg-emerald-500" : "bg-sky-500")} />
            <h2 className="text-[15px] font-semibold text-fg">设置</h2>
            {state && (
              <Badge className="bg-soft text-muted">
                {state.config.mode === "builtin" ? "内置网关" : "外部 Magpie 模式"}
              </Badge>
            )}
          </div>
          <div className="flex items-center gap-1.5">
            <span className="mr-1 hidden items-center gap-0.5 sm:inline-flex">
              <Kbd>{MOD_KEY}</Kbd>
              <Kbd>,</Kbd>
            </span>
            <Button variant="ghost" size="sm" onClick={() => void load()} disabled={loading}>
              <RefreshCw size={13.5} className={cn(loading && "animate-spin")} />
              刷新
            </Button>
            <button
              type="button"
              onClick={onClose}
              aria-label="关闭"
              className="flex h-8 w-8 items-center justify-center rounded-lg text-muted hover:bg-hover hover:text-fg"
            >
              <X size={16} />
            </button>
          </div>
        </div>

        <div className="flex min-h-0 flex-1">
          <nav
            ref={navRef}
            className="flex shrink-0 flex-col gap-3 border-r border-hairline bg-sidebar/60 p-2.5"
            style={{ width: navWidth }}
          >
            {navGroups.map((group) => (
              <div key={group.title} className="space-y-0.5">
                <div className="px-2.5 pb-1 pt-1 text-[11px] font-medium tracking-wide text-subtle/85">
                  {group.title}
                </div>
                {group.items.map((t) => {
                  const Icon = t.icon;
                  const active = section === t.id;
                  return (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => setSection(t.id)}
                      className={cn(
                        "flex h-9 w-full items-center gap-2.5 rounded-lg px-2.5 text-left text-[13px] transition-colors",
                        active ? "bg-panel font-medium text-fg shadow-sm ring-1 ring-line/70" : "text-muted hover:bg-hover/80 hover:text-fg",
                      )}
                    >
                      <Icon size={15} strokeWidth={1.8} className={active ? "text-accent" : "text-subtle"} />
                      <span className="min-w-0 flex-1 truncate">{t.label}</span>
                      {t.badge !== undefined && t.badge > 0 && (
                        <span className="rounded-full bg-soft px-1.5 py-0.5 font-mono text-[10.5px] text-subtle">{t.badge}</span>
                      )}
                      {(!t.badge || t.badge === 0) && t.dot && (
                        <span className="h-2 w-2 rounded-full bg-accent" title="检测到本机 Magpie 社区插件可一键同步" />
                      )}
                    </button>
                  );
                })}
              </div>
            ))}
          </nav>
          <ResizeHandle
            orientation="vertical"
            label="拖动调整导航栏宽度"
            onStart={() => {
              navDragStartRef.current = navRef.current?.offsetWidth ?? navWidth;
              navLiveWidthRef.current = navDragStartRef.current;
            }}
            onDrag={(delta) => {
              const next = Math.round(Math.min(300, Math.max(156, navDragStartRef.current + delta)));
              navLiveWidthRef.current = next;
              if (navRef.current) navRef.current.style.width = `${next}px`;
            }}
            onEnd={() => setNavWidth(navLiveWidthRef.current)}
            onReset={() => setNavWidth(196)}
            onStep={(d) => setNavWidth(navWidth + d)}
          />

          <div className="min-h-0 flex-1 overflow-y-auto p-5">
            {err && (
              <div className="mb-4 rounded-xl border border-red-500/30 bg-red-500/[0.07] px-3.5 py-2.5 text-[13px] text-red-600 dark:text-red-400">
                {err}
              </div>
            )}
            {section === "extensions" ? (
              <ExtensionsTab onChanged={onChanged} onToast={onToast} />
            ) : section === "engines" ? (
              <EnginesTab onChanged={onChanged} onToast={onToast} />
            ) : section === "remote" ? (
              <RemoteAccessTab onChanged={onChanged} onToast={onToast} />
            ) : section === "sync" ? (
              <SyncTab onChanged={onChanged} onToast={onToast} />
            ) : section === "general" && generalSub === "prefs" ? (
              <GeneralTab
                sub={generalSub}
                onSub={setGeneralSub}
                theme={theme}
                onTheme={onTheme}
                state={state}
                onSave={applyState}
                onGoPlugins={() => {
                  setSection("models");
                  setModelsSub("plugins");
                }}
                onPluginsSynced={() => void loadPlugins()}
                onToast={onToast}
              />
            ) : !state ? (
              <div className="flex h-48 items-center justify-center gap-2 text-muted">
                <Loader2 size={16} className="animate-spin" />
                正在加载设置…
              </div>
            ) : section === "models" ? (
              <ModelsHubTab
                sub={modelsSub}
                onSub={setModelsSub}
                state={state}
                directProviders={directProviders}
                pluginCount={pluginProvidersCount}
                pluginsState={pluginsState}
                pluginsLoading={pluginsLoading || loading}
                onPluginsState={setPluginsState}
                onSave={applyState}
                onRefreshPlugins={() => void loadPlugins()}
                onGoBackup={() => {
                  setSection("general");
                  setGeneralSub("backup");
                }}
                onToast={onToast}
              />
            ) : section === "groups" ? (
              <GroupsTab state={state} onSave={applyState} onToast={onToast} />
            ) : section === "budget" ? (
              <BudgetTab state={state} quotas={quotas} onSave={applyState} onToast={onToast} />
            ) : section === "network" ? (
              <NetworkAdvancedTab state={state} onSave={applyState} onToast={onToast} />
            ) : (
              <GeneralTab
                sub={generalSub}
                onSub={setGeneralSub}
                theme={theme}
                onTheme={onTheme}
                state={state}
                onSave={applyState}
                onGoPlugins={() => {
                  setSection("models");
                  setModelsSub("plugins");
                }}
                onPluginsSynced={() => void loadPlugins()}
                onToast={onToast}
              />
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

// ==================== 1. 模型源（直连 API + 社区插件） ====================

function ModelsHubTab({
  sub,
  onSub,
  state,
  directProviders,
  pluginCount,
  pluginsState,
  pluginsLoading,
  onPluginsState,
  onSave,
  onRefreshPlugins,
  onGoBackup,
  onToast,
}: {
  sub: ModelsSub;
  onSub: (s: ModelsSub) => void;
  state: GatewayState;
  directProviders: GatewayProvider[];
  pluginCount: number;
  pluginsState: PluginsState | null;
  pluginsLoading: boolean;
  onPluginsState: (next: PluginsState) => void;
  onSave: (s: GatewayState, msg?: string) => void;
  onRefreshPlugins: () => void;
  onGoBackup: () => void;
  onToast: (msg: string) => void;
}) {
  const hasAnySource = directProviders.length > 0 || pluginCount > 0;
  const localDetected = state.local_magpie_found || Boolean(pluginsState?.local_magpie?.found);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2.5 border-b border-hairline pb-3">
        <div className="flex flex-wrap items-center gap-3">
          <h3 className="text-[15px] font-semibold text-fg">模型源</h3>
          <Segmented
            size="sm"
            value={sub}
            onChange={onSub}
            options={[
              {
                value: "api",
                label: (
                  <span className="inline-flex items-center gap-1.5">
                    <span>直连 API</span>
                    <span className="font-mono text-[11px] opacity-70">{directProviders.length}</span>
                  </span>
                ),
              },
              {
                value: "plugins",
                label: (
                  <span className="inline-flex items-center gap-1.5">
                    <span>社区插件</span>
                    <span className="font-mono text-[11px] opacity-70">{pluginCount}</span>
                  </span>
                ),
              },
            ]}
          />
        </div>
        <Button variant="ghost" size="sm" onClick={onGoBackup}>
          <FolderSync size={13.5} />
          迁移 / 备份
        </Button>
      </div>

      {!hasAnySource && localDetected && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-accent/35 bg-accent/[0.06] px-4 py-3">
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2 text-[13px] font-semibold text-fg">
              <FolderSync size={14.5} className="text-accent" />
              检测到本机已有 Magpie 配置与社区插件
            </div>
            <p className="mt-0.5 text-[12px] text-subtle">
              支持一次性将直连 API、社区 OAuth/CLI 插件、登录态、路由组与预算全部原生迁移到应用内。
            </p>
          </div>
          <Button variant="primary" size="sm" onClick={onGoBackup}>
            去一键迁移
          </Button>
        </div>
      )}

      {sub === "api" ? (
        <ProvidersTab
          state={state}
          providers={directProviders}
          pluginCount={pluginCount}
          onSave={onSave}
          onGoBackup={onGoBackup}
          onGoPlugins={() => onSub("plugins")}
          onToast={onToast}
        />
      ) : (
        <PluginsTab
          embedded
          pluginsState={pluginsState}
          loading={pluginsLoading}
          onPluginsState={onPluginsState}
          onGatewayState={onSave}
          onRefresh={onRefreshPlugins}
          onToast={onToast}
        />
      )}
    </div>
  );
}

function ProvidersTab({
  state,
  providers,
  pluginCount,
  onSave,
  onGoBackup,
  onGoPlugins,
  onToast,
}: {
  state: GatewayState;
  providers: GatewayProvider[];
  pluginCount: number;
  onSave: (s: GatewayState, msg?: string) => void;
  onGoBackup: () => void;
  onGoPlugins: () => void;
  onToast: (msg: string) => void;
}) {
  const dlg = useDialog();
  const [editing, setEditing] = useState<{ draft: GatewayProvider; existingId?: string } | null>(null);
  const [pickingPreset, setPickingPreset] = useState(false);
  const [testingId, setTestingId] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [modelsInput, setModelsInput] = useState("");
  const [testResult, setTestResult] = useState<{ ok: boolean; latency_ms: number; models: string[]; error: string | null } | null>(null);

  const startEdit = (p: GatewayProvider, existingId?: string) => {
    setEditing({ draft: { ...p, api_key: "" }, existingId });
    setModelsInput(p.models.join("\n"));
    setTestResult(null);
    setPickingPreset(false);
  };

  const startPreset = (preset?: GatewayPreset) => {
    const p = emptyProvider(preset);
    setEditing({ draft: p });
    setModelsInput(p.models.join("\n"));
    setTestResult(null);
    setPickingPreset(false);
  };

  const saveDraft = async () => {
    if (!editing) return;
    const models = modelsInput
      .split(/[\n,]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    const payload: GatewayProvider = {
      ...editing.draft,
      id: editing.draft.id.trim() || editing.draft.name.trim(),
      name: editing.draft.name.trim() || editing.draft.id.trim(),
      models: Array.from(new Set(models)),
    };
    if (!payload.id) {
      onToast("请填写供应商 ID 或名称");
      return;
    }
    setSaving(true);
    try {
      const next = await api.saveGatewayProvider(payload, { existingId: editing.existingId });
      onSave(next, `已保存供应商「${payload.name}」`);
      setEditing(null);
    } catch (e) {
      onToast(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  const testDraft = async () => {
    if (!editing) return;
    setTestingId("__draft__");
    setTestResult(null);
    try {
      const res = await api.testGatewayProvider(editing.draft, editing.existingId);
      setTestResult(res);
      if (res.ok && res.models.length > 0 && !modelsInput.trim()) {
        setModelsInput(res.models.slice(0, 12).join("\n"));
      }
    } catch (e) {
      setTestResult({ ok: false, latency_ms: 0, models: [], error: e instanceof Error ? e.message : String(e) });
    } finally {
      setTestingId(null);
    }
  };

  const toggleEnabled = async (p: GatewayProvider) => {
    try {
      const next = await api.saveGatewayProvider({ ...p, api_key: "", enabled: !p.enabled }, { existingId: p.id });
      onSave(next, `${p.name || p.id} 已${p.enabled ? "停用" : "启用"}`);
    } catch (e) {
      onToast(e instanceof Error ? e.message : String(e));
    }
  };

  const removeProvider = async (p: GatewayProvider) => {
    const ok = await dlg.confirm({
      title: `删除供应商「${p.name || p.id}」？`,
      description: "删除后将移除该供应商配置及其 API Key，路由组中引用它的模型会失效。",
      confirmLabel: "确认删除",
      danger: true,
    });
    if (!ok) return;
    try {
      const next = await api.deleteGatewayProvider(p.id);
      onSave(next, `已删除供应商「${p.name || p.id}」`);
    } catch (e) {
      onToast(e instanceof Error ? e.message : String(e));
    }
  };

  if (editing) {
    const d = editing.draft;
    const setD = (patch: Partial<GatewayProvider>) => setEditing((cur) => (cur ? { ...cur, draft: { ...cur.draft, ...patch } } : cur));
    return (
      <div className="space-y-4">
        <div className="flex items-center justify-between">
          <h3 className="text-[14.5px] font-semibold">{editing.existingId ? `编辑供应商：${editing.existingId}` : "添加供应商"}</h3>
          <Button variant="ghost" size="sm" onClick={() => setEditing(null)}>
            返回列表
          </Button>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <Field label="供应商 ID（用于模型前缀，如 deepseek）">
            <input
              value={d.id}
              onChange={(e) => setD({ id: e.target.value })}
              placeholder="my-openai"
              className={INPUT_CLS}
            />
          </Field>
          <Field label="显示名称">
            <input
              value={d.name}
              onChange={(e) => setD({ name: e.target.value })}
              placeholder="My OpenAI"
              className={INPUT_CLS}
            />
          </Field>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <Field label="主协议（Base API）">
            <select
              value={d.base_api}
              onChange={(e) => setD({ base_api: e.target.value as GatewayProtocol })}
              className={INPUT_CLS}
            >
              <option value="chat">OpenAI Chat Completions (/chat/completions)</option>
              <option value="responses">OpenAI Responses API (/responses)</option>
              <option value="anthropic">Anthropic Messages (/v1/messages)</option>
              <option value="gemini">Google Gemini (/v1beta/models/...)</option>
            </select>
          </Field>
          <Field label={`API Key${d.has_key ? `（已保存：${d.api_key_masked}，留空保持不变）` : ""}`}>
            <input
              type="password"
              value={d.api_key}
              onChange={(e) => setD({ api_key: e.target.value })}
              placeholder={d.has_key ? "留空保持原密钥不变" : "sk-..."}
              className={INPUT_CLS}
            />
          </Field>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <Field label="Chat Completions Base URL（含 /v1）">
            <input value={d.chat_url} onChange={(e) => setD({ chat_url: e.target.value })} placeholder="https://api.deepseek.com/v1" className={INPUT_CLS} />
          </Field>
          <Field label="Responses API Base URL（含 /v1）">
            <input value={d.responses_url} onChange={(e) => setD({ responses_url: e.target.value })} placeholder="https://api.openai.com/v1" className={INPUT_CLS} />
          </Field>
          <Field label="Anthropic Base URL">
            <input value={d.anthropic_url} onChange={(e) => setD({ anthropic_url: e.target.value })} placeholder="https://api.anthropic.com" className={INPUT_CLS} />
          </Field>
          <Field label="Gemini Base URL">
            <input value={d.gemini_url} onChange={(e) => setD({ gemini_url: e.target.value })} placeholder="https://generativelanguage.googleapis.com/v1beta" className={INPUT_CLS} />
          </Field>
        </div>

        <Field label="模型列表（每行一个，或逗号分隔）">
          <textarea
            rows={4}
            value={modelsInput}
            onChange={(e) => setModelsInput(e.target.value)}
            placeholder={"deepseek-chat\ndeepseek-reasoner"}
            className={cn(INPUT_CLS, "h-auto py-2 font-mono text-[12.5px]")}
          />
        </Field>

        <div className="flex flex-wrap items-center gap-2">
          <Button variant="outline" size="sm" onClick={() => void testDraft()} disabled={testingId === "__draft__"}>
            {testingId === "__draft__" ? <Loader2 size={13.5} className="animate-spin" /> : <Wifi size={13.5} />}
            测试连接并拉取模型
          </Button>
          {testResult && (
            <span className={cn("text-[12.5px]", testResult.ok ? "text-emerald-600 dark:text-emerald-400" : "text-red-500")}>
              {testResult.ok ? `连通正常（${testResult.latency_ms}ms，发现 ${testResult.models.length} 个模型）` : `失败：${testResult.error}`}
            </span>
          )}
        </div>

        {testResult?.ok && testResult.models.length > 0 && (
          <div className="rounded-xl border border-line bg-soft/50 p-3">
            <div className="mb-2 flex items-center justify-between text-[12px] text-muted">
              <span>点击添加从上游发现的模型（共 {testResult.models.length} 个）</span>
              <button
                type="button"
                className="text-accent hover:underline"
                onClick={() => {
                  const cur = new Set(modelsInput.split(/[\n,]+/).map((s) => s.trim()).filter(Boolean));
                  testResult.models.forEach((m) => cur.add(m));
                  setModelsInput([...cur].join("\n"));
                }}
              >
                全部加入
              </button>
            </div>
            <div className="flex max-h-28 flex-wrap gap-1.5 overflow-y-auto">
              {testResult.models.slice(0, 60).map((m) => (
                <button
                  key={m}
                  type="button"
                  onClick={() => {
                    const cur = modelsInput.split(/[\n,]+/).map((s) => s.trim()).filter(Boolean);
                    if (!cur.includes(m)) setModelsInput([...cur, m].join("\n"));
                  }}
                  className="rounded-md border border-line bg-panel px-2 py-0.5 font-mono text-[11.5px] text-fg hover:border-accent"
                >
                  + {m}
                </button>
              ))}
            </div>
          </div>
        )}

        <div className="grid grid-cols-3 gap-3">
          <Field label="单供应商代理（可选）">
            <input value={d.proxy} onChange={(e) => setD({ proxy: e.target.value })} placeholder="http://127.0.0.1:7890" className={INPUT_CLS} />
          </Field>
          <Field label="容灾回退目标（可选）">
            <input value={d.fallback} onChange={(e) => setD({ fallback: e.target.value })} placeholder="provider/model 或 group/id" className={INPUT_CLS} />
          </Field>
          <Field label="上游模型前缀（桥接用，可选）">
            <input value={d.upstream_prefix} onChange={(e) => setD({ upstream_prefix: e.target.value })} placeholder="如 agy-cli/" className={INPUT_CLS} />
          </Field>
        </div>

        <div className="flex items-center justify-between border-t border-line pt-3">
          <label className="flex items-center gap-2 text-[13px] text-fg">
            <input type="checkbox" checked={d.enabled} onChange={(e) => setD({ enabled: e.target.checked })} />
            启用该供应商
          </label>
          <div className="flex items-center gap-2">
            <Button variant="ghost" onClick={() => setEditing(null)}>取消</Button>
            <Button variant="primary" onClick={() => void saveDraft()} disabled={saving}>
              {saving && <Loader2 size={13.5} className="animate-spin" />}
              保存供应商
            </Button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-[12.5px] text-subtle">管理直连 API 密钥、端点协议与模型列表，支持 OpenAI / Anthropic / Gemini 全协议。</p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="primary" size="sm" onClick={() => setPickingPreset((v) => !v)}>
            <Plus size={14} />
            添加 API 供应商
          </Button>
        </div>
      </div>

      {pickingPreset && (
        <div className="rounded-xl border border-line bg-soft/45 p-3.5">
          <div className="mb-2.5 text-[12.5px] font-medium text-muted">选择预设模板快速创建</div>
          <div className="grid grid-cols-3 gap-2 sm:grid-cols-4">
            {Object.values(state.presets).map((pr) => (
              <button
                key={pr.id}
                type="button"
                onClick={() => startPreset(pr)}
                className="flex flex-col items-start rounded-lg border border-line bg-panel px-2.5 py-2 text-left transition-colors hover:border-accent"
              >
                <span className="text-[12.5px] font-medium text-fg">{pr.name}</span>
                <span className="mt-0.5 text-[11px] text-subtle">{PROTO_LABEL[pr.base_api]}</span>
              </button>
            ))}
          </div>
        </div>
      )}

      {providers.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-line bg-soft/30 px-6 py-10 text-center">
          <Server size={28} className="text-subtle" />
          <div className="mt-3 text-[14px] font-medium text-fg">尚未添加直连 API 供应商</div>
          <p className="mt-1 max-w-md text-[12.5px] text-subtle">
            点击上方「添加 API 供应商」填写任意厂商 API Key，或通过右上角「迁移 / 备份」导入已有配置。
          </p>
          <div className="mt-4 flex items-center gap-2">
            <Button variant="primary" onClick={() => setPickingPreset(true)}>
              <Plus size={14} />
              添加直连 API
            </Button>
            <Button variant="outline" onClick={onGoBackup}>
              <FolderSync size={14} />
              迁移 / 导入配置
            </Button>
          </div>
        </div>
      ) : (
        <div className="space-y-2.5">
          {providers.map((p) => {
            const previewModels = p.models.slice(0, 10);
            const extraModels = Math.max(0, p.models.length - previewModels.length);
            return (
            <div
              key={p.id}
              className={cn(
                "rounded-xl border border-line bg-panel p-3.5 transition-opacity",
                !p.enabled && "opacity-60",
              )}
            >
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className={cn("h-2 w-2 rounded-full", p.enabled ? "bg-emerald-500" : "bg-subtle")} />
                    <span className="text-[14px] font-semibold text-fg">{p.name || p.id}</span>
                    <span className="font-mono text-[11.5px] text-subtle">{p.id}</span>
                    <Badge>{PROTO_LABEL[p.base_api]}</Badge>
                    {p.source === "magpie-bridge" ? (
                      <Badge className="bg-sky-500/15 text-sky-600 dark:text-sky-300">Magpie 桥接</Badge>
                    ) : p.has_key ? (
                      <Badge className="bg-emerald-500/10 text-emerald-700 dark:text-emerald-300">
                        <KeyRound size={10.5} />
                        {p.api_key_masked}
                      </Badge>
                    ) : (
                      <Badge className="bg-amber-500/15 text-amber-700 dark:text-amber-300">未设密钥</Badge>
                    )}
                  </div>
                  {p.note && <div className="mt-1 text-[12px] text-subtle">{p.note}</div>}
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {previewModels.length > 0 ? (
                      <>
                        {previewModels.map((m) => (
                          <span key={m} className="rounded-md bg-soft px-2 py-0.5 font-mono text-[11.5px] text-muted">
                            {p.id}/{m}
                          </span>
                        ))}
                        {extraModels > 0 && (
                          <span className="rounded-md bg-soft/60 px-2 py-0.5 text-[11.5px] text-subtle">
                            +{extraModels} 更多
                          </span>
                        )}
                      </>
                    ) : (
                      <span className="text-[12px] text-subtle">未填写模型（点编辑测试拉取）</span>
                    )}
                  </div>
                </div>
                <div className="flex shrink-0 items-center gap-1">
                  <Button variant="ghost" size="sm" onClick={() => void toggleEnabled(p)}>
                    {p.enabled ? "停用" : "启用"}
                  </Button>
                  {p.source === "magpie-bridge" && (
                    <Button variant="outline" size="sm" onClick={onGoPlugins} title="同步原生插件以脱离外部 Magpie">
                      <Puzzle size={13} />
                      转原生插件
                    </Button>
                  )}
                  <Button variant="outline" size="sm" onClick={() => startEdit(p, p.id)}>
                    编辑
                  </Button>
                  <button
                    type="button"
                    onClick={() => void removeProvider(p)}
                    title="删除供应商"
                    className="flex h-7 w-7 items-center justify-center rounded-lg text-subtle hover:bg-hover hover:text-red-500"
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              </div>
            </div>
            );
          })}
        </div>
      )}

      {pluginCount > 0 && (
        <div className="flex items-center justify-between gap-2 rounded-xl border border-line/70 bg-soft/35 px-3.5 py-2.5 text-[12.5px]">
          <span className="inline-flex items-center gap-2 text-muted">
            <Puzzle size={14} className="text-accent" />
            另有 <strong className="font-mono text-fg">{pluginCount}</strong> 个 OAuth / CLI 供应商由「社区插件」原生托管
          </span>
          <button type="button" onClick={onGoPlugins} className="font-medium text-accent hover:underline">
            查看社区插件 →
          </button>
        </div>
      )}
    </div>
  );
}

// ==================== 2. 路由组 Tab ====================

function GroupsTab({
  state,
  onSave,
  onToast,
}: {
  state: GatewayState;
  onSave: (s: GatewayState, msg?: string) => void;
  onToast: (msg: string) => void;
}) {
  const dlg = useDialog();
  const [editing, setEditing] = useState<{ draft: GatewayGroup; existingId?: string } | null>(null);
  const [pickModel, setPickModel] = useState("");
  const [saving, setSaving] = useState(false);

  const allDirectModels = useMemo(() => {
    const list: string[] = [];
    for (const p of state.config.providers) {
      if (!p.enabled) continue;
      for (const m of p.models) list.push(`${p.id}/${m}`);
    }
    return list;
  }, [state.config.providers]);

  const autoGroups = useMemo(() => {
    const counts = new Map<string, string[]>();
    for (const p of state.config.providers) {
      if (!p.enabled) continue;
      for (const m of p.models) {
        const arr = counts.get(m) ?? [];
        arr.push(`${p.id}/${m}`);
        counts.set(m, arr);
      }
    }
    return [...counts.entries()].filter(([, arr]) => arr.length >= 2);
  }, [state.config.providers]);

  const availableChoices = useMemo(() => {
    const autos = autoGroups.map(([bare]) => `auto/${bare}`);
    return [...autos, ...allDirectModels];
  }, [autoGroups, allDirectModels]);

  const enabledProviderIds = useMemo(
    () => new Set(state.config.providers.filter((p) => p.enabled).map((p) => p.id)),
    [state.config.providers],
  );

  const initDefaultGroups = async () => {
    const first = availableChoices[0];
    if (!first) {
      onToast("请先至少添加一个启用的供应商和模型");
      return;
    }
    setSaving(true);
    try {
      let latest = state;
      for (const gid of ["explorer", "critic", "executor"]) {
        if (latest.config.groups.some((g) => g.id === gid)) continue;
        latest = await api.saveGatewayGroup({
          id: gid,
          name: gid,
          members: allDirectModels.slice(0, 3),
          routing: "order",
          weights: {},
          affinity: "session",
          effort: "",
        });
      }
      onSave(latest, "已初始化 explorer / critic / executor 路由组");
    } catch (e) {
      onToast(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  const saveDraft = async () => {
    if (!editing) return;
    const g = {
      ...editing.draft,
      id: editing.draft.id.trim() || editing.draft.name.trim(),
      name: editing.draft.name.trim() || editing.draft.id.trim(),
    };
    if (!g.id) {
      onToast("请填写路由组 ID（如 explorer）");
      return;
    }
    setSaving(true);
    try {
      const next = await api.saveGatewayGroup(g, editing.existingId);
      onSave(next, `已保存路由组 group/${g.id}`);
      setEditing(null);
    } catch (e) {
      onToast(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  const removeGroup = async (gid: string) => {
    const ok = await dlg.confirm({
      title: `删除路由组 group/${gid}？`,
      description: "删除后，依赖该路由组的预设或角色将无法命中。",
      confirmLabel: "确认删除",
      danger: true,
    });
    if (!ok) return;
    try {
      const next = await api.deleteGatewayGroup(gid);
      onSave(next, `已删除路由组 group/${gid}`);
    } catch (e) {
      onToast(e instanceof Error ? e.message : String(e));
    }
  };

  if (editing) {
    const d = editing.draft;
    const setD = (patch: Partial<GatewayGroup>) => setEditing((cur) => (cur ? { ...cur, draft: { ...cur.draft, ...patch } } : cur));
    const addMember = (m: string) => {
      const clean = m.trim();
      if (!clean || d.members.includes(clean)) return;
      setD({ members: [...d.members, clean] });
      setPickModel("");
    };
    const move = (idx: number, dir: -1 | 1) => {
      const to = idx + dir;
      if (to < 0 || to >= d.members.length) return;
      const arr = [...d.members];
      [arr[idx], arr[to]] = [arr[to], arr[idx]];
      setD({ members: arr });
    };
    return (
      <div className="space-y-4">
        <div className="flex items-center justify-between">
          <h3 className="text-[14.5px] font-semibold">{editing.existingId ? `编辑路由组：group/${editing.existingId}` : "新建路由组"}</h3>
          <Button variant="ghost" size="sm" onClick={() => setEditing(null)}>返回列表</Button>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <Field label="路由组 ID（引用为 group/<id>）">
            <input value={d.id} onChange={(e) => setD({ id: e.target.value })} placeholder="explorer" className={INPUT_CLS} />
          </Field>
          <Field label="显示名称">
            <input value={d.name} onChange={(e) => setD({ name: e.target.value })} placeholder="explorer" className={INPUT_CLS} />
          </Field>
          <Field label="路由策略">
            <select value={d.routing} onChange={(e) => setD({ routing: e.target.value as GatewayRoutingMode })} className={INPUT_CLS}>
              <option value="order">按顺序优先 & 自动容灾（order）</option>
              <option value="round_robin">轮询均衡（round_robin）</option>
              <option value="weighted">按权重分配（weighted）</option>
              <option value="random">随机（random）</option>
            </select>
          </Field>
          <Field label="会话粘性（缓存命中）">
            <select value={d.affinity} onChange={(e) => setD({ affinity: e.target.value as GatewayAffinityMode })} className={INPUT_CLS}>
              <option value="session">同会话保持同一上游（session）</option>
              <option value="strict">严格锁定上游（strict）</option>
              <option value="turn">仅单轮保持（turn）</option>
              <option value="off">关闭粘性（off）</option>
            </select>
          </Field>
        </div>

        <div className="space-y-2">
          <div className="text-[12.5px] font-medium text-muted">成员模型（优先顺序从上到下，失败自动切换下一个）</div>
          <div className="flex gap-2">
            <select
              value={pickModel}
              onChange={(e) => setPickModel(e.target.value)}
              className={cn(INPUT_CLS, "flex-1")}
            >
              <option value="">选择要加入的模型…</option>
              {availableChoices.map((m) => (
                <option key={m} value={m}>{m}</option>
              ))}
            </select>
            <Button variant="outline" onClick={() => addMember(pickModel)} disabled={!pickModel}>
              <Plus size={14} /> 加入
            </Button>
          </div>

          <div className="space-y-1.5 rounded-xl border border-line bg-soft/30 p-2.5">
            {d.members.length === 0 && <div className="py-3 text-center text-[12.5px] text-subtle">暂无成员模型，请从上方下拉框加入</div>}
            {d.members.map((m, idx) => {
              const prefix = m.includes("/") ? m.split("/", 1)[0] : "";
              const missing = prefix !== "group" && prefix !== "auto" && prefix && !enabledProviderIds.has(prefix);
              return (
                <div key={`${m}-${idx}`} className="flex items-center gap-2 rounded-lg border border-line bg-panel px-2.5 py-1.5">
                  <span className="w-5 font-mono text-[11px] text-subtle">#{idx + 1}</span>
                  <span className="min-w-0 flex-1 truncate font-mono text-[12.5px] text-fg">{m}</span>
                  {missing && <Badge className="bg-amber-500/15 text-amber-700 dark:text-amber-300">供应商未启用</Badge>}
                  <button type="button" onClick={() => move(idx, -1)} disabled={idx === 0} className="rounded p-1 text-subtle hover:bg-hover disabled:opacity-30">
                    <ArrowUp size={13} />
                  </button>
                  <button type="button" onClick={() => move(idx, 1)} disabled={idx === d.members.length - 1} className="rounded p-1 text-subtle hover:bg-hover disabled:opacity-30">
                    <ArrowDown size={13} />
                  </button>
                  <button
                    type="button"
                    onClick={() => setD({ members: d.members.filter((_, i) => i !== idx) })}
                    className="rounded p-1 text-subtle hover:bg-hover hover:text-red-500"
                  >
                    <X size={13} />
                  </button>
                </div>
              );
            })}
          </div>
        </div>

        <div className="flex justify-end gap-2 border-t border-line pt-3">
          <Button variant="ghost" onClick={() => setEditing(null)}>取消</Button>
          <Button variant="primary" onClick={() => void saveDraft()} disabled={saving}>
            {saving && <Loader2 size={13.5} className="animate-spin" />}
            保存路由组
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-[14.5px] font-semibold">路由组与自动容灾</h3>
          <p className="mt-0.5 text-[12.5px] text-subtle">把多个供应商的模型编排成 `group/explorer`、`group/critic`、`group/executor`，遇到 429/5xx 自动切换并冷却。</p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" size="sm" onClick={() => void initDefaultGroups()} disabled={saving || availableChoices.length === 0}>
            初始化三角色组
          </Button>
          <Button variant="primary" size="sm" onClick={() => setEditing({ draft: emptyGroup() })}>
            <Plus size={14} /> 新建路由组
          </Button>
        </div>
      </div>

      {state.config.groups.length === 0 ? (
        <div className="rounded-xl border border-dashed border-line bg-soft/30 px-5 py-8 text-center text-[13px] text-subtle">
          还没有自定义路由组。你可以点击「初始化三角色组」或「新建路由组」，也可以从 Magpie 导入现有路由组。
        </div>
      ) : (
        <div className="space-y-2.5">
          {state.config.groups.map((g) => {
            const missing = g.members.filter((m) => {
              const prefix = m.includes("/") ? m.split("/", 1)[0] : "";
              return prefix !== "group" && prefix !== "auto" && prefix && !enabledProviderIds.has(prefix);
            });
            return (
              <div key={g.id} className="rounded-xl border border-line bg-panel p-3.5">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-[13.5px] font-semibold text-fg">group/{g.id}</span>
                      <Badge>{g.routing}</Badge>
                      {g.affinity && <Badge>粘性: {g.affinity}</Badge>}
                      {missing.length > 0 && (
                        <Badge className="bg-amber-500/15 text-amber-700 dark:text-amber-300">
                          含 {missing.length} 个未启用成员
                        </Badge>
                      )}
                    </div>
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {g.members.map((m, idx) => (
                        <span key={`${m}-${idx}`} className="rounded-md bg-soft px-2 py-0.5 font-mono text-[11.5px] text-muted">
                          {idx + 1}. {m}
                        </span>
                      ))}
                    </div>
                  </div>
                  <div className="flex shrink-0 items-center gap-1">
                    <Button variant="outline" size="sm" onClick={() => setEditing({ draft: { ...g, members: [...g.members] }, existingId: g.id })}>
                      编辑
                    </Button>
                    <button
                      type="button"
                      onClick={() => void removeGroup(g.id)}
                      className="flex h-7 w-7 items-center justify-center rounded-lg text-subtle hover:bg-hover hover:text-red-500"
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {autoGroups.length > 0 && (
        <div className="rounded-xl border border-line/80 bg-soft/35 p-3.5">
          <div className="text-[12.5px] font-medium text-muted">自动同名聚合组（多供应商提供同名模型时自动生成，支持零配置故障切换）</div>
          <div className="mt-2 space-y-1.5">
            {autoGroups.map(([bare, members]) => (
              <div key={bare} className="flex flex-wrap items-center gap-2 text-[12px]">
                <span className="font-mono font-medium text-fg">auto/{bare}</span>
                <span className="text-subtle">→ {members.join("  ·  ")}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

// ==================== 3. Magpie 导入 / 导出 Tab ====================

function ImportExportTab({
  state,
  onSave,
  onGoPlugins,
  onPluginsSynced,
  onToast,
}: {
  state: GatewayState;
  onSave: (s: GatewayState, msg?: string) => void;
  onGoPlugins: () => void;
  onPluginsSynced: () => void;
  onToast: (msg: string) => void;
}) {
  const [localInfo, setLocalInfo] = useState<LocalMagpieInfo | null>(null);
  const [localLoading, setLocalLoading] = useState(false);

  // 文件/剪贴板导入状态
  const fileRef = useRef<HTMLInputElement>(null);
  const [rawContent, setRawContent] = useState("");
  const [fileName, setFileName] = useState("");
  const [passphrase, setPassphrase] = useState("");
  const [needPass, setNeedPass] = useState(false);
  const [filePreview, setFilePreview] = useState<GatewayImportPreview | null>(null);
  const [fileErr, setFileErr] = useState<string | null>(null);

  // 通用导入选项（作用于当前激活的预览：文件优先，否则本机）
  const activeSource: "file" | "local" | null = filePreview ? "file" : localInfo?.found && localInfo.preview ? "local" : null;
  const activePreview = activeSource === "file" ? filePreview : localInfo?.preview ?? null;

  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [includeKeys, setIncludeKeys] = useState(true);
  const [importGroups, setImportGroups] = useState(true);
  const [importBudget, setImportBudget] = useState(true);
  const [strategy, setStrategy] = useState<"merge" | "replace">("merge");
  const [syncPlugins, setSyncPlugins] = useState(false);
  const [bridgeOauth, setBridgeOauth] = useState(false);
  const [importing, setImporting] = useState(false);
  const [lastSummary, setLastSummary] = useState<GatewayImportSummary | null>(null);

  // 导出状态
  const [exportFmt, setExportFmt] = useState<"studio-json" | "magpie-backup">("magpie-backup");
  const [exportKeys, setExportKeys] = useState(true);
  const [exportPass, setExportPass] = useState("");
  const [exporting, setExporting] = useState(false);

  const scanLocal = useCallback(async () => {
    setLocalLoading(true);
    try {
      const info = await api.detectLocalMagpie();
      setLocalInfo(info);
      setSyncPlugins(Boolean(info.local_plugins?.found && info.local_plugins.has_auth));
      if (info.found && info.preview && !filePreview) {
        setSelectedIds(new Set(info.preview.providers.filter((p) => p.selected_default).map((p) => p.id)));
      }
    } catch {
      /* ignore */
    } finally {
      setLocalLoading(false);
    }
  }, [filePreview]);

  useEffect(() => {
    void scanLocal();
  }, [scanLocal]);

  const runFilePreview = async (content: string, pass: string) => {
    setFileErr(null);
    try {
      const res = await api.previewGatewayImport(content, pass);
      setFilePreview(res.preview);
      setNeedPass(false);
      setSelectedIds(new Set(res.preview.providers.filter((p) => p.selected_default).map((p) => p.id)));
    } catch (e) {
      if (e instanceof ApiError && (e.body as { need_passphrase?: boolean } | undefined)?.need_passphrase) {
        setNeedPass(true);
        setFileErr(e.message);
      } else {
        setFileErr(e instanceof Error ? e.message : String(e));
      }
    }
  };

  const handleFile = async (f: File) => {
    const txt = await f.text();
    setRawContent(txt);
    setFileName(f.name);
    setFilePreview(null);
    setLastSummary(null);
    await runFilePreview(txt, passphrase);
  };

  const executeImport = async () => {
    if (!activeSource || !activePreview) return;
    setImporting(true);
    setLastSummary(null);
    try {
      const common = {
        provider_ids: [...selectedIds],
        include_keys: includeKeys,
        import_groups: importGroups,
        import_budget: importBudget,
        import_search: true,
        strategy,
        bridge_oauth: bridgeOauth,
        bridge_url: localInfo?.gateway_url || "http://127.0.0.1:3425",
      };
      const res =
        activeSource === "file"
          ? await api.applyGatewayImport({ ...common, content: rawContent, passphrase })
          : await api.importLocalMagpie({ ...common, sync_plugins: syncPlugins && !bridgeOauth });
      setLastSummary(res.summary);
      if (activeSource === "local" && (res.summary.synced_plugins?.length || res.summary.synced_plugin_providers?.length)) {
        onPluginsSynced();
      }
      const pluginPart = res.summary.synced_plugin_providers?.length
        ? `，已原生迁移 ${res.summary.synced_plugin_providers.length} 个插件`
        : "";
      onSave(
        res.state,
        `导入完成：新增 ${res.summary.providers_added} / 更新 ${res.summary.providers_updated} 个供应商，路由组 +${res.summary.groups_added}${pluginPart}`,
      );
    } catch (e) {
      onToast(e instanceof Error ? e.message : String(e));
    } finally {
      setImporting(false);
    }
  };

  const executeExport = async () => {
    if (exportFmt === "magpie-backup" && !exportPass.trim()) {
      onToast("导出加密 .magpie-backup 必须输入保护口令");
      return;
    }
    setExporting(true);
    try {
      const res = await api.exportGatewayConfig({
        include_keys: exportKeys,
        format: exportFmt,
        passphrase: exportPass,
      });
      const blob = new Blob([res.content], { type: "application/json;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = res.filename;
      a.click();
      URL.revokeObjectURL(url);
      onToast(`已导出 ${res.filename}`);
    } catch (e) {
      onToast(e instanceof Error ? e.message : String(e));
    } finally {
      setExporting(false);
    }
  };

  const toggleId = (id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const hasOauthInPreview = !!activePreview && (
    activePreview.counts.oauth_plugin > 0 || activePreview.groups.some((g) => g.oauth_members.length > 0)
  );
  const localPluginsList = localInfo?.local_plugins?.plugins ?? [];
  const hasLocalPlugins = Boolean(localInfo?.local_plugins?.found);

  return (
    <div className="space-y-4">
      <p className="text-[12.5px] text-subtle">
        支持一键迁移本机 Magpie 配置与社区插件，或导入/导出加密备份（<code className="font-mono">.magpie-backup</code>）与明文 JSON。
      </p>

      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        {/* 卡片 A：上传 .magpie-backup / JSON */}
        <div className="rounded-xl border border-line bg-panel p-4">
          <div className="flex items-center gap-2 text-[13.5px] font-semibold">
            <Upload size={15} className="text-accent" />
            导入备份文件（.magpie-backup / JSON）
          </div>
          <p className="mt-1 text-[12px] text-subtle">在 Magpie 的「设置 → 备份与导出」导出的加密包，直接拖拽或选择即可本地解密。</p>
          <input
            ref={fileRef}
            type="file"
            accept=".magpie-backup,.json,application/json"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void handleFile(f);
              e.target.value = "";
            }}
          />
          <div className="mt-3 flex items-center gap-2">
            <Button variant="outline" size="sm" onClick={() => fileRef.current?.click()}>
              <Upload size={13.5} />
              {fileName ? `已选：${fileName}` : "选择导出文件…"}
            </Button>
            {filePreview && (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                  setFilePreview(null);
                  setFileName("");
                  setRawContent("");
                  setNeedPass(false);
                  setFileErr(null);
                  if (localInfo?.preview) {
                    setSelectedIds(new Set(localInfo.preview.providers.filter((p) => p.selected_default).map((p) => p.id)));
                  }
                }}
              >
                清除文件
              </Button>
            )}
          </div>
          {(needPass || fileName.endsWith(".magpie-backup")) && (
            <div className="mt-3 flex items-center gap-2">
              <div className="relative flex-1">
                <Lock size={13} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-subtle" />
                <input
                  type="password"
                  value={passphrase}
                  onChange={(e) => setPassphrase(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && rawContent) void runFilePreview(rawContent, passphrase);
                  }}
                  placeholder="输入 .magpie-backup 口令"
                  className={cn(INPUT_CLS, "pl-8")}
                />
              </div>
              <Button variant="primary" size="sm" onClick={() => void runFilePreview(rawContent, passphrase)} disabled={!rawContent}>
                解密预览
              </Button>
            </div>
          )}
          {fileErr && <div className="mt-2 text-[12px] text-red-500">{fileErr}</div>}
        </div>

        {/* 卡片 B：本机 ~/.config/magpie 一键扫描 */}
        <div className="rounded-xl border border-line bg-panel p-4">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-[13.5px] font-semibold">
              <FolderSync size={15} className="text-emerald-500" />
              本机 Magpie 配置目录
            </div>
            <Button variant="ghost" size="sm" onClick={() => void scanLocal()} disabled={localLoading}>
              <RefreshCw size={12.5} className={cn(localLoading && "animate-spin")} />
            </Button>
          </div>
          {localInfo?.found ? (
            <div className="mt-1.5 space-y-1 text-[12px] text-subtle">
              <div className="truncate font-mono" title={localInfo.config_dir}>{localInfo.config_dir}</div>
              <div className="flex flex-wrap items-center gap-1.5 pt-1">
                <Badge className="bg-emerald-500/10 text-emerald-700 dark:text-emerald-300">
                  {localInfo.preview?.counts.ready ?? 0} 个直连 API 就绪
                </Badge>
                {hasLocalPlugins && (
                  <Badge className="bg-indigo-500/15 text-indigo-700 dark:text-indigo-300">
                    {localPluginsList.length} 个社区插件
                  </Badge>
                )}
                <Badge>{localInfo.preview?.counts.groups ?? 0} 个路由组</Badge>
                {localInfo.preview?.budget && (
                  <Badge>预算 ${localInfo.preview.budget.cost_limit_usd ?? "—"}/{PERIOD_LABEL[localInfo.preview.budget.period]}</Badge>
                )}
              </div>
            </div>
          ) : (
            <div className="mt-2 text-[12px] text-subtle">未检测到本机 Magpie 配置目录（可直接使用左侧上传导出文件）。</div>
          )}
        </div>
      </div>

      {/* 导入预览清单 */}
      {activePreview && (
        <div className="space-y-3 rounded-xl border border-line bg-soft/35 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <ShieldCheck size={16} className="text-emerald-500" />
              <span className="text-[13.5px] font-semibold">
                {activeSource === "file" ? `导入预览：${fileName}` : "本机 Magpie 配置预览"}
              </span>
              <Badge>{activePreview.format}</Badge>
              {activePreview.app && <span className="text-[12px] text-subtle">{activePreview.app}</span>}
            </div>
            <div className="flex items-center gap-2 text-[12px]">
              <button
                type="button"
                className="text-accent hover:underline"
                onClick={() => setSelectedIds(new Set(activePreview.providers.filter((p) => p.status === "ready").map((p) => p.id)))}
              >
                仅选直连 API
              </button>
              <span className="text-line">·</span>
              <button
                type="button"
                className="text-accent hover:underline"
                onClick={() => setSelectedIds(new Set(activePreview.providers.filter((p) => p.status !== "disabled").map((p) => p.id)))}
              >
                全选可用
              </button>
            </div>
          </div>

          <div className="grid max-h-56 grid-cols-1 gap-2 overflow-y-auto pr-1 sm:grid-cols-2">
            {activePreview.providers.map((p) => {
              const checked = selectedIds.has(p.id);
              return (
                <label
                  key={p.id}
                  className={cn(
                    "flex cursor-pointer items-start gap-2.5 rounded-lg border bg-panel p-2.5 text-[12.5px] transition-colors",
                    checked ? "border-accent/60" : "border-line/80 opacity-80",
                  )}
                >
                  <input type="checkbox" checked={checked} onChange={() => toggleId(p.id)} className="mt-0.5" />
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-medium text-fg">{p.name}</span>
                      <span className="font-mono text-[11px] text-subtle">{p.id}</span>
                      {p.status === "ready" && <Badge className="bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">直连就绪</Badge>}
                      {p.status === "oauth_plugin" && <Badge className="bg-amber-500/15 text-amber-700 dark:text-amber-300">OAuth/插件</Badge>}
                      {p.status === "needs_key" && <Badge className="bg-sky-500/15 text-sky-700 dark:text-sky-300">需补 Key</Badge>}
                      {p.status === "disabled" && <Badge>已停用</Badge>}
                    </div>
                    <div className="mt-1 truncate font-mono text-[11px] text-subtle">
                      {p.models.length > 0 ? p.models.join(", ") : "无模型"}
                      {p.key_masked ? ` · ${p.key_masked}` : ""}
                    </div>
                  </div>
                </label>
              );
            })}
          </div>

          {activePreview.groups.length > 0 && (
            <div className="rounded-lg border border-line bg-panel px-3 py-2 text-[12px]">
              <div className="font-medium text-muted">包含路由组（{activePreview.groups.length} 个）：</div>
              <div className="mt-1 flex flex-wrap gap-2">
                {activePreview.groups.map((g) => (
                  <span key={g.id} className="inline-flex items-center gap-1 rounded bg-soft px-2 py-0.5 font-mono text-[11.5px]">
                    group/{g.id}
                    <span className="text-subtle">({g.members.length})</span>
                    {g.oauth_members.length > 0 && <span className="text-amber-600 dark:text-amber-400">·含插件模型</span>}
                  </span>
                ))}
              </div>
            </div>
          )}

          <div className="flex flex-wrap items-center gap-x-5 gap-y-2 pt-1 text-[12.5px]">
            <label className="flex items-center gap-1.5">
              <input type="checkbox" checked={includeKeys} onChange={(e) => setIncludeKeys(e.target.checked)} />
              同步 API 密钥
            </label>
            <label className="flex items-center gap-1.5">
              <input type="checkbox" checked={importGroups} onChange={(e) => setImportGroups(e.target.checked)} />
              导入路由组
            </label>
            {activePreview.budget && (
              <label className="flex items-center gap-1.5">
                <input type="checkbox" checked={importBudget} onChange={(e) => setImportBudget(e.target.checked)} />
                导入周期预算（${activePreview.budget.cost_limit_usd ?? "—"}/{PERIOD_LABEL[activePreview.budget.period]}）
              </label>
            )}
            <div className="flex items-center gap-1.5">
              <span className="text-subtle">冲突策略：</span>
              <Segmented
                size="sm"
                value={strategy}
                onChange={setStrategy}
                options={[
                  { value: "merge", label: "合并" },
                  { value: "replace", label: "覆盖" },
                ]}
              />
            </div>
          </div>

          {activeSource === "local" && (hasLocalPlugins || hasOauthInPreview) ? (
            <div className="space-y-2">
              <label className="flex items-start gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/[0.06] px-3 py-2.5 text-[12px] text-fg">
                <input
                  type="checkbox"
                  checked={syncPlugins && !bridgeOauth}
                  onChange={(e) => {
                    const checked = e.target.checked;
                    setSyncPlugins(checked);
                    if (checked) setBridgeOauth(false);
                  }}
                  className="mt-0.5"
                />
                <span>
                  <strong>原生迁移本机 Magpie 插件与已登录账号到内置插件宿主（可选）</strong>
                  {hasLocalPlugins && (
                    <span className="mt-0.5 block text-subtle">
                      检测到 {localPluginsList.map((p) => p.pkgName.split("/").pop()).join("、")}
                      {localInfo?.local_plugins?.has_auth ? "（含有效登录凭证）" : "（当前均未登录，默认不勾选）"}；仅已登录插件会自动启用，未登录插件不会出现在模型列表中。
                    </span>
                  )}
                </span>
              </label>
              {hasOauthInPreview && (
                <label className="flex items-start gap-2 rounded-lg border border-line/80 bg-panel/70 px-3 py-2 text-[11.5px] text-subtle">
                  <input
                    type="checkbox"
                    checked={bridgeOauth}
                    onChange={(e) => {
                      const checked = e.target.checked;
                      setBridgeOauth(checked);
                      if (checked) setSyncPlugins(false);
                    }}
                    className="mt-0.5"
                  />
                  <span>改用旧版 Magpie 端口桥接（兼容回退选项，勾选后需保持外部 Magpie 在本机运行）。</span>
                </label>
              )}
            </div>
          ) : hasOauthInPreview ? (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-indigo-500/25 bg-indigo-500/[0.06] px-3 py-2 text-[12px] text-fg">
                <span>
                  备份文件仅包含配置，不含插件本体。导入后可前往「插件」页直接安装并登录对应社区插件，完全独立运行。
                </span>
                <Button variant="outline" size="sm" onClick={onGoPlugins}>
                  <Puzzle size={12.5} />
                  前往插件页
                </Button>
              </div>
              <label className="flex items-start gap-2 rounded-lg border border-line/80 bg-panel/70 px-3 py-2 text-[11.5px] text-subtle">
                <input type="checkbox" checked={bridgeOauth} onChange={(e) => setBridgeOauth(e.target.checked)} className="mt-0.5" />
                <span>改用旧版 Magpie 端口桥接（需保持外部 Magpie 运行）。</span>
              </label>
            </div>
          ) : null}

          <div className="flex items-center justify-end gap-2 pt-1">
            <Button variant="primary" onClick={() => void executeImport()} disabled={importing || (selectedIds.size === 0 && !importGroups && !importBudget)}>
              {importing ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}
              立即导入并启用内置网关
            </Button>
          </div>
        </div>
      )}

      {lastSummary && (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/[0.07] p-3.5 text-[12.5px]">
          <div className="font-semibold text-emerald-700 dark:text-emerald-300">
            导入成功：新增 {lastSummary.providers_added} / 更新 {lastSummary.providers_updated} 个供应商，路由组 +{lastSummary.groups_added} / 更新 {lastSummary.groups_updated}
            {lastSummary.budget_imported && "，已同步周期预算"}
          </div>
          {(lastSummary.synced_plugin_providers?.length ?? 0) > 0 && (
            <div className="mt-1 text-emerald-700 dark:text-emerald-300">
              已原生迁移 {lastSummary.synced_plugin_providers!.length} 个插件供应商（{lastSummary.synced_plugin_providers!.join("、")}）
              {(lastSummary.synced_plugin_auth?.length ?? 0) > 0 && `，并同步 ${lastSummary.synced_plugin_auth!.length} 份登录态`}
              。
            </div>
          )}
          {lastSummary.plugin_sync_error && (
            <div className="mt-1 text-amber-700 dark:text-amber-300">
              插件同步未完成：{lastSummary.plugin_sync_error}（可前往「插件」页手动同步）
            </div>
          )}
          {lastSummary.warnings.length > 0 && (
            <ul className="mt-1.5 list-disc space-y-0.5 pl-4 text-amber-700 dark:text-amber-300">
              {lastSummary.warnings.map((w, i) => <li key={i}>{w}</li>)}
            </ul>
          )}
        </div>
      )}

      {/* 导出卡片 */}
      <div className="rounded-xl border border-line bg-panel p-4">
        <div className="flex items-center gap-2 text-[13.5px] font-semibold">
          <Download size={15} className="text-accent" />
          导出当前 Phynoma 网关配置
        </div>
        <p className="mt-1 text-[12px] text-subtle">
          支持导出为 Magpie 兼容的 AES-256-GCM 加密备份（<code className="font-mono">.magpie-backup</code>）或明文 JSON，当前共有 {state.config.providers.length} 个供应商、{state.config.groups.length} 个路由组。
        </p>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <Segmented
            size="sm"
            value={exportFmt}
            onChange={setExportFmt}
            options={[
              { value: "magpie-backup", label: ".magpie-backup 加密" },
              { value: "studio-json", label: "Phynoma JSON" },
            ]}
          />
          <label className="flex items-center gap-1.5 text-[12.5px]">
            <input type="checkbox" checked={exportKeys} onChange={(e) => setExportKeys(e.target.checked)} />
            包含 API 密钥
          </label>
          {exportFmt === "magpie-backup" && (
            <input
              type="password"
              value={exportPass}
              onChange={(e) => setExportPass(e.target.value)}
              placeholder="设置加密口令"
              className={cn(INPUT_CLS, "w-44")}
            />
          )}
          <Button variant="outline" size="sm" onClick={() => void executeExport()} disabled={exporting} className="ml-auto">
            {exporting ? <Loader2 size={13.5} className="animate-spin" /> : <Download size={13.5} />}
            导出文件
          </Button>
        </div>
      </div>
    </div>
  );
}

// ==================== 4. 预算与用量 Tab ====================

function BudgetTab({
  state,
  quotas,
  onSave,
  onToast,
}: {
  state: GatewayState;
  quotas: Quota[];
  onSave: (s: GatewayState, msg?: string) => void;
  onToast: (msg: string) => void;
}) {
  const [enabled, setEnabled] = useState(state.config.budget.enabled);
  const [period, setPeriod] = useState<GatewayBudgetPeriod>(state.config.budget.period);
  const [costLimit, setCostLimit] = useState(state.config.budget.cost_limit_usd != null ? String(state.config.budget.cost_limit_usd) : "");
  const [tokenLimit, setTokenLimit] = useState(state.config.budget.token_limit != null ? String(state.config.budget.token_limit) : "");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    setEnabled(state.config.budget.enabled);
    setPeriod(state.config.budget.period);
    setCostLimit(state.config.budget.cost_limit_usd != null ? String(state.config.budget.cost_limit_usd) : "");
    setTokenLimit(state.config.budget.token_limit != null ? String(state.config.budget.token_limit) : "");
  }, [state.config.budget]);

  const bs = state.budget_status;
  const ratio = bs.cost_limit ? Math.min(bs.cost / bs.cost_limit, 1) : 0;

  const saveBudget = async () => {
    setSaving(true);
    try {
      const next = await api.updateGatewayBudget({
        enabled,
        period,
        cost_limit_usd: costLimit.trim() !== "" ? Math.max(0, Number(costLimit)) : null,
        token_limit: tokenLimit.trim() !== "" ? Math.max(0, Math.floor(Number(tokenLimit))) : null,
      });
      onSave(next, "已保存内置网关周期预算");
    } catch (e) {
      onToast(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  const resetCounter = async () => {
    setSaving(true);
    try {
      const next = await api.resetGatewayBudget();
      onSave(next, "已重置当前周期用量计数");
    } catch (e) {
      onToast(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-5">
      <div>
        <h3 className="text-[14.5px] font-semibold">周期预算与实时用量</h3>
        <p className="mt-0.5 text-[12.5px] text-subtle">
          此处设置跨会话累计的全局周期上限；若需临时限制单次对话开销，可在输入框「选项 → 本次任务上限」单独调整。
        </p>
      </div>

      <div className="rounded-xl border border-line bg-panel p-4 space-y-4">
        <div className="flex items-center justify-between">
          <label className="flex items-center gap-2 text-[13.5px] font-medium">
            <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
            启用内置周期预算上限
          </label>
          <div className="flex items-center gap-2">
            <Button variant="outline" size="sm" onClick={() => void resetCounter()} disabled={saving}>
              <RotateCcw size={13} />
              重置当前周期已用
            </Button>
            <Button variant="primary" size="sm" onClick={() => void saveBudget()} disabled={saving}>
              {saving && <Loader2 size={13} className="animate-spin" />}
              保存预算
            </Button>
          </div>
        </div>

        <div className="grid grid-cols-3 gap-3">
          <Field label="统计周期">
            <select value={period} onChange={(e) => setPeriod(e.target.value as GatewayBudgetPeriod)} className={INPUT_CLS}>
              <option value="day">每日</option>
              <option value="week">每周（周一重置）</option>
              <option value="month">每月（1 日重置）</option>
              <option value="5h">每 5 小时</option>
              <option value="total">累计总额</option>
            </select>
          </Field>
          <Field label="美元上限（USD，留空不限）">
            <input
              type="number"
              step="0.5"
              min="0"
              value={costLimit}
              onChange={(e) => setCostLimit(e.target.value)}
              placeholder="如 20"
              className={INPUT_CLS}
            />
          </Field>
          <Field label="Token 上限（可选，留空不限）">
            <input
              type="number"
              step="100000"
              min="0"
              value={tokenLimit}
              onChange={(e) => setTokenLimit(e.target.value)}
              placeholder="留空不限"
              className={INPUT_CLS}
            />
          </Field>
        </div>

        <div className="rounded-lg bg-soft/60 p-3">
          <div className="flex items-center justify-between text-[12.5px]">
            <span className="text-muted">当前{PERIOD_LABEL[bs.period]}已用（{bs.calls} 次调用 · {bs.tokens.toLocaleString()} tokens）</span>
            <span className={cn("font-mono font-semibold", bs.spent ? "text-red-500" : "text-fg")}>
              ${bs.cost.toFixed(4)}
              {bs.cost_limit != null && <span className="font-normal text-subtle"> / ${bs.cost_limit.toFixed(2)}</span>}
            </span>
          </div>
          {bs.cost_limit != null && (
            <div className="mt-2 h-2 overflow-hidden rounded-full bg-line/70">
              <div
                className={cn("h-full rounded-full transition-[width]", bs.spent ? "bg-red-500" : ratio > 0.8 ? "bg-amber-500" : "bg-emerald-500")}
                style={{ width: `${Math.max(ratio * 100, ratio > 0 ? 2 : 0)}%` }}
              />
            </div>
          )}
          {bs.reset && (
            <div className="mt-1.5 text-[11.5px] text-subtle">
              下次自动重置：{new Date(bs.reset).toLocaleString("zh-CN", { hour12: false })}
            </div>
          )}
        </div>
      </div>

      {quotas.length > 0 && (
        <div className="rounded-xl border border-line bg-panel overflow-hidden">
          <div className="border-b border-line bg-soft/40 px-4 py-2.5 text-[12.5px] font-semibold text-muted">
            供应商实时额度与本周期汇总
          </div>
          <div className="divide-y divide-line/60">
            {quotas.map((q) => {
              const wins = (q.windows ?? []).filter(
                (win) => parseWindowPercent(win) !== null || Boolean(win.display),
              );
              return (
                <div key={q.provider} className="space-y-2 px-4 py-2.5 text-[12.5px]">
                  <div className="flex items-center justify-between gap-3">
                    <div className="flex min-w-0 flex-1 items-center gap-2">
                      <span className="truncate font-medium text-fg">{q.name}</span>
                      <span className="shrink-0 font-mono text-[11px] text-subtle">{q.provider}</span>
                      {q.plan && <Badge>{q.plan}</Badge>}
                    </div>
                    {(q.balance || wins.length === 0) && (
                      <div className="shrink-0 font-mono text-[12px] text-muted">
                        {q.balance || q.kind}
                      </div>
                    )}
                  </div>
                  {wins.length > 0 && (
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                      {wins.map((win, idx) => {
                        const pct = parseWindowPercent(win);
                        const { raw, isExpiry } = extractWindowReset(win);
                        const resetInfo = formatResetInfo(raw, isExpiry);
                        return (
                          <div
                            key={`${q.provider}-${win.name || idx}-${idx}`}
                            title={resetInfo?.full}
                            className="rounded-lg border border-line/60 bg-soft/35 px-2.5 py-2"
                          >
                            <div className="flex items-baseline justify-between gap-2 text-[11.5px]">
                              <span className="truncate text-muted">{win.label || win.name || `窗口 ${idx + 1}`}</span>
                              <span className={cn("shrink-0 font-mono font-semibold", pct !== null ? pctTextClass(pct) : "text-muted")}>
                                {win.display ? `${win.display}${pct !== null ? ` (${formatPct(pct)})` : ""}` : pct !== null ? formatPct(pct) : "—"}
                              </span>
                            </div>
                            {pct !== null && (
                              <div className="mt-1 h-1 overflow-hidden rounded-full bg-line/65">
                                {pct > 0 && (
                                  <div
                                    className={cn("h-full rounded-full", pctBarClass(pct))}
                                    style={{ width: `${Math.min(100, Math.max(3, pct))}%` }}
                                  />
                                )}
                              </div>
                            )}
                            {resetInfo && (
                              <div className="mt-1 text-[10.5px] text-subtle">{resetInfo.short}</div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      <div className="rounded-xl border border-line bg-panel overflow-hidden">
        <div className="border-b border-line bg-soft/40 px-4 py-2.5 text-[12.5px] font-semibold text-muted">
          本周期按模型用量明细
        </div>
        {state.usage.length === 0 ? (
          <div className="px-4 py-8 text-center text-[12.5px] text-subtle">本周期暂无内置网关调用记录</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[12.5px]">
              <thead>
                <tr className="border-b border-line text-[11.5px] text-subtle">
                  <th className="px-4 py-2 font-medium">模型</th>
                  <th className="px-3 py-2 text-right font-medium">调用</th>
                  <th className="px-3 py-2 text-right font-medium">输入 / 缓存</th>
                  <th className="px-3 py-2 text-right font-medium">输出</th>
                  <th className="px-3 py-2 text-right font-medium">均耗</th>
                  <th className="px-4 py-2 text-right font-medium">费用</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line/60 font-mono text-[12px]">
                {state.usage.map((u) => (
                  <tr key={`${u.provider_id}-${u.actual_model}`}>
                    <td className="px-4 py-2 text-fg">{u.actual_model}</td>
                    <td className="px-3 py-2 text-right text-muted">{u.calls}</td>
                    <td className="px-3 py-2 text-right text-muted">
                      {u.prompt_tokens.toLocaleString()}
                      {u.cached_tokens > 0 && <span className="text-emerald-600 dark:text-emerald-400"> ({u.cached_tokens.toLocaleString()})</span>}
                    </td>
                    <td className="px-3 py-2 text-right text-muted">{u.completion_tokens.toLocaleString()}</td>
                    <td className="px-3 py-2 text-right text-subtle">{Math.round(u.avg_ms)}ms</td>
                    <td className="px-4 py-2 text-right font-medium text-fg">${u.cost_usd.toFixed(4)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

// ==================== 5. 联网与高级 Tab ====================

function NetworkAdvancedTab({
  state,
  onSave,
  onToast,
}: {
  state: GatewayState;
  onSave: (s: GatewayState, msg?: string) => void;
  onToast: (msg: string) => void;
}) {
  const [mode, setMode] = useState<"builtin" | "external">(state.config.mode);
  const [extUrl, setExtUrl] = useState(state.config.external_url);
  const [extKey, setExtKey] = useState("");
  const [proxy, setProxy] = useState(state.config.default_proxy);
  const [searchProvider, setSearchProvider] = useState<GatewaySearchProvider>(state.config.web_search.provider);
  const [searchKey, setSearchKey] = useState("");
  const [saving, setSaving] = useState(false);
  const [copied, setCopied] = useState(false);
  const [compatOpen, setCompatOpen] = useState(state.config.mode === "external");

  const save = async () => {
    setSaving(true);
    try {
      const next = await api.updateGatewaySettings({
        mode,
        external_url: extUrl,
        ...(extKey ? { external_key: extKey } : {}),
        default_proxy: proxy,
        web_search: {
          provider: searchProvider,
          api_key: searchKey,
          base_url: state.config.web_search.base_url,
        },
      });
      setExtKey("");
      setSearchKey("");
      onSave(next, "已保存网关模式与联网搜索设置");
    } catch (e) {
      onToast(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  const copyEndpoint = () => {
    void navigator.clipboard.writeText(state.local_endpoint);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1800);
  };

  return (
    <div className="space-y-4">
      <div>
        <h3 className="text-[15px] font-semibold text-fg">联网与高级</h3>
        <p className="mt-0.5 text-[12.5px] text-subtle">配置联网搜索引擎、网络代理及本地 API 兼容接口。</p>
      </div>

      <div className="rounded-xl border border-line bg-panel p-4 space-y-3">
        <div className="text-[13.5px] font-semibold">内置联网搜索（web_search / web_fetch）</div>
        <p className="text-[12px] text-subtle">在输入框开启「联网搜索」时使用的搜索引擎；默认免密钥使用 DuckDuckGo，也可接入专业搜索 API。</p>
        <div className="grid grid-cols-2 gap-3">
          <Field label="搜索提供方">
            <select value={searchProvider} onChange={(e) => setSearchProvider(e.target.value as GatewaySearchProvider)} className={INPUT_CLS}>
              <option value="duckduckgo">DuckDuckGo（内置免密钥）</option>
              <option value="tavily">Tavily Search API</option>
              <option value="brave">Brave Search API</option>
              <option value="serper">Serper (Google) API</option>
              <option value="exa">Exa Search API</option>
              <option value="magpie">外部 Magpie 搜索 MCP</option>
            </select>
          </Field>
          {searchProvider !== "duckduckgo" && searchProvider !== "magpie" && (
            <Field label={`搜索 API Key${state.config.web_search.has_key ? `（已存：${state.config.web_search.api_key_masked}）` : ""}`}>
              <input
                type="password"
                value={searchKey}
                onChange={(e) => setSearchKey(e.target.value)}
                placeholder={state.config.web_search.has_key ? "留空保持不变" : "填入搜索 API Key"}
                className={INPUT_CLS}
              />
            </Field>
          )}
        </div>
      </div>

      <div className="rounded-xl border border-line bg-panel p-4 space-y-3">
        <div className="text-[13.5px] font-semibold">网络代理与本地接口</div>
        <Field label="全局默认代理（可选，单个供应商未设代理时生效）">
          <input value={proxy} onChange={(e) => setProxy(e.target.value)} placeholder="http://127.0.0.1:7890" className={INPUT_CLS} />
        </Field>
        <div className="rounded-lg bg-soft/60 px-3 py-2.5 text-[12px]">
          <div className="flex items-center justify-between gap-2">
            <span className="text-muted">本地 OpenAI / Responses 兼容地址（Codex CLI 自动接入）：</span>
            <button type="button" onClick={copyEndpoint} className="inline-flex items-center gap-1 text-accent hover:underline">
              {copied ? <Check size={12.5} /> : <Copy size={12.5} />}
              {copied ? "已复制" : "复制"}
            </button>
          </div>
          <div className="mt-1 font-mono text-fg">{state.local_endpoint}</div>
        </div>
      </div>

      <div className="rounded-xl border border-line bg-panel overflow-hidden">
        <button
          type="button"
          onClick={() => setCompatOpen((v) => !v)}
          className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left transition-colors hover:bg-hover/40"
        >
          <div className="flex items-center gap-2">
            <span className="text-[13.5px] font-semibold text-fg">高级：网关运行模式</span>
            <Badge className={mode === "builtin" ? "bg-emerald-500/12 text-emerald-700 dark:text-emerald-300" : "bg-sky-500/12 text-sky-700 dark:text-sky-300"}>
              {mode === "builtin" ? "内置网关（默认）" : "外部 Magpie"}
            </Badge>
          </div>
          <ChevronDown size={15} className={cn("text-subtle transition-transform duration-200", compatOpen && "rotate-180")} />
        </button>
        <Collapse open={compatOpen}>
          <div className="space-y-3 border-t border-line p-4">
            <div className="grid grid-cols-2 gap-2.5">
              <button
                type="button"
                onClick={() => setMode("builtin")}
                className={cn(
                  "rounded-xl border p-3 text-left transition-colors",
                  mode === "builtin" ? "border-accent bg-accent/[0.06]" : "border-line hover:bg-hover/40",
                )}
              >
                <div className="text-[13px] font-semibold text-fg">内置网关（独立运行 · 推荐）</div>
                <div className="mt-1 text-[12px] text-subtle">直接由本应用托管多协议模型、社区插件、容灾与预算，无需启动外部 Magpie。</div>
              </button>
              <button
                type="button"
                onClick={() => setMode("external")}
                className={cn(
                  "rounded-xl border p-3 text-left transition-colors",
                  mode === "external" ? "border-accent bg-accent/[0.06]" : "border-line hover:bg-hover/40",
                )}
              >
                <div className="text-[13px] font-semibold text-fg">外部 Magpie 网关（回退）</div>
                <div className="mt-1 text-[12px] text-subtle">仅当你仍希望由独立运行的外部 Magpie 服务接管所有请求时开启。</div>
              </button>
            </div>
            {mode === "external" && (
              <div className="grid grid-cols-2 gap-3 pt-1">
                <Field label="外部 Magpie 地址（留空自动探测本机端口）">
                  <input value={extUrl} onChange={(e) => setExtUrl(e.target.value)} placeholder="http://127.0.0.1:3425" className={INPUT_CLS} />
                </Field>
                <Field label={`外部网关 Key${state.config.has_external_key ? `（已存：${state.config.external_key_masked}）` : "（留空自动读取）"}`}>
                  <input type="password" value={extKey} onChange={(e) => setExtKey(e.target.value)} placeholder="留空自动读取" className={INPUT_CLS} />
                </Field>
              </div>
            )}
          </div>
        </Collapse>
      </div>

      <div className="flex justify-end">
        <Button variant="primary" onClick={() => void save()} disabled={saving}>
          {saving && <Loader2 size={14} className="animate-spin" />}
          保存设置
        </Button>
      </div>
    </div>
  );
}

// ==================== 6. 通用与外观 Tab（主题 / 快捷键 / 迁移备份） ====================

function GeneralTab({
  sub,
  onSub,
  theme,
  onTheme,
  state,
  onSave,
  onGoPlugins,
  onPluginsSynced,
  onToast,
}: {
  sub: GeneralSub;
  onSub: (s: GeneralSub) => void;
  theme: ThemePref;
  onTheme: (t: ThemePref) => void;
  state: GatewayState | null;
  onSave: (s: GatewayState, msg?: string) => void;
  onGoPlugins: () => void;
  onPluginsSynced: () => void;
  onToast: (msg: string) => void;
}) {
  const themeOptions: { value: ThemePref; label: string; desc: string; icon: typeof Sun }[] = [
    { value: "system", label: "跟随系统", desc: "自动匹配 Windows 浅/深色", icon: Monitor },
    { value: "light", label: "浅色", desc: "日间高对比度阅读", icon: Sun },
    { value: "dark", label: "深色", desc: "低眩光夜间专注", icon: Moon },
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2.5 border-b border-hairline pb-3">
        <div className="flex flex-wrap items-center gap-3">
          <h3 className="text-[15px] font-semibold text-fg">通用与外观</h3>
          <Segmented
            size="sm"
            value={sub}
            onChange={onSub}
            options={[
              { value: "prefs", label: "偏好与快捷键" },
              { value: "backup", label: "迁移与备份" },
            ]}
          />
        </div>
      </div>

      {sub === "prefs" ? (
        <div className="space-y-4">
          <UpdateCard onToast={onToast} />

          <div className="rounded-xl border border-line bg-panel p-4 space-y-3">
            <div className="text-[13.5px] font-semibold text-fg">外观主题</div>
            <div className="grid grid-cols-3 gap-2.5">
              {themeOptions.map((opt) => {
                const Icon = opt.icon;
                const active = theme === opt.value;
                return (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => onTheme(opt.value)}
                    className={cn(
                      "flex flex-col items-start gap-1.5 rounded-xl border p-3 text-left transition-colors",
                      active ? "border-accent bg-accent/[0.06]" : "border-line hover:bg-hover/40",
                    )}
                  >
                    <div className="flex w-full items-center justify-between">
                      <Icon size={15} className={active ? "text-accent" : "text-muted"} />
                      {active && <Check size={14} className="text-accent" />}
                    </div>
                    <div className="text-[13px] font-medium text-fg">{opt.label}</div>
                    <div className="text-[11.5px] text-subtle">{opt.desc}</div>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="rounded-xl border border-line bg-panel p-4 space-y-3">
            <div className="flex items-center gap-2 text-[13.5px] font-semibold text-fg">
              <Keyboard size={15} className="text-muted" />
              快捷键速查
            </div>
            <div className="grid grid-cols-1 gap-x-8 gap-y-2 sm:grid-cols-2">
              {SHORTCUTS.map(([label, keys]) => (
                <div key={label} className="flex items-center justify-between border-b border-hairline/70 py-1.5 text-[12.5px]">
                  <span className="text-muted">{label}</span>
                  <span className="flex items-center gap-0.5">
                    {keys.map((k) => (
                      <Kbd key={k}>{k}</Kbd>
                    ))}
                  </span>
                </div>
              ))}
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-panel p-4">
            <div>
              <div className="flex items-center gap-2 text-[13.5px] font-semibold text-fg">
                <FolderSync size={15} className="text-accent" />
                配置迁移与数据备份
              </div>
              <p className="mt-0.5 text-[12px] text-subtle">
                从本机 Magpie 一键原生迁移直连 API、社区插件与登录态，或导入/导出加密 `.magpie-backup` 备份文件。
              </p>
            </div>
            <Button variant="outline" size="sm" onClick={() => onSub("backup")}>
              打开迁移与备份
            </Button>
          </div>
        </div>
      ) : state ? (
        <ImportExportTab
          state={state}
          onSave={onSave}
          onGoPlugins={onGoPlugins}
          onPluginsSynced={onPluginsSynced}
          onToast={onToast}
        />
      ) : (
        <div className="flex h-40 items-center justify-center gap-2 text-muted">
          <Loader2 size={16} className="animate-spin" />
          正在加载配置…
        </div>
      )}
    </div>
  );
}

const INPUT_CLS =
  "h-8 w-full rounded-lg border border-line bg-bg px-2.5 text-[13px] text-fg transition-colors focus:border-accent placeholder:text-subtle";

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block space-y-1">
      <span className="block text-[12px] font-medium text-muted">{label}</span>
      {children}
    </label>
  );
}
