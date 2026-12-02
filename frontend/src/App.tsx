import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowDown, Cpu, FileDiff, FlaskConical, FolderOpen, FolderSync, GitBranch, Globe, MessagesSquare, Monitor, Moon, MoreHorizontal, PanelLeft, PanelLeftOpen, PanelRight,
  PanelRightClose, Pencil, Play, Puzzle, Server, Settings2, Sparkles, SquarePen, SquareTerminal, Sun, Trash2, TriangleAlert, Wallet, Wifi,
} from "lucide-react";
import { api } from "./lib/api";
import { FALLBACK_CONFIG, loadConfig, normalizeConfig, saveConfig, storageGet, storageSet } from "./lib/config";
import { ExtensionsProvider, useExtensions } from "./lib/extensions";
import { getDesktop, getHost, getPlatform, isVscodeHost, MOD_KEY, modKbd, modKeys } from "./lib/desktop";
import { applyTheme, getThemePref, isDark, onThemeChange, type ThemePref } from "./lib/theme";
import type {
  Conversation, ImageAttachment, LifecycleState, ModeSpec, ProjectConfig, QueuedMessage,
  RunConfig, RunEvent, RunRow, RunStatus, Workspace,
} from "./lib/types";
import { modeIcon } from "./modes/iconMap";
import { switchModePatch, useModes } from "./modes/useModes";
import { useHealth, useModels, usePresets, useQuotas } from "./hooks/useMagpie";
import { useStickToBottom } from "./hooks/useStickToBottom";
import { Sidebar } from "./components/Sidebar";
import { RunTurn } from "./components/RunTurn";
import { Composer } from "./components/Composer";
import { Welcome } from "./components/Welcome";
import { FolderDialog, WorkspacePicker } from "./components/WorkspacePicker";
import { GitHeaderBar } from "./components/GitHeaderBar";
import { RemoteAuthGate } from "./components/RemoteAuthGate";
import type { PaletteAction } from "./components/CommandPalette";
import type { GatewayTab } from "./components/GatewayModal";
import { useDialog } from "./components/DialogProvider";
import { Button, cn, IconButton, MenuItem, Popover, ResizeHandle } from "./components/ui";
import { WindowControls } from "./components/WindowControls";
import { useWorkbench, WorkbenchProvider } from "./workbench/WorkbenchContext";

const CommandPalette = lazy(() => import("./components/CommandPalette").then((m) => ({ default: m.CommandPalette })));
const GatewayModal = lazy(() => import("./components/GatewayModal").then((m) => ({ default: m.GatewayModal })));
const RightPanel = lazy(() => import("./workbench/RightPanel").then((m) => ({ default: m.RightPanel })));

interface CachedConversation {
  conversation: Conversation;
  runs: RunRow[];
  eventsByRun: Record<string, RunEvent[]>;
  queue: QueuedMessage[];
}

const CONV_CACHE_LIMIT = 24;

const ACTIVE_KEY = "studio.activeConversation";
const PRESET_KEY = "studio.preset";
const SIDEBAR_KEY = "studio.sidebar";
const SIDEBAR_WIDTH_KEY = "studio.sidebar.width";
const SIDEBAR_DEFAULT_WIDTH = 268;
const LAST_WS_KEY = "studio.lastWorkspace";
const GAP_FOR_STAMP = 30 * 60; // 两轮之间隔了 30 分钟以上才显示时间

export default function App() {
  return (
    <ExtensionsProvider>
      <AppShell />
    </ExtensionsProvider>
  );
}

function AppShell() {
  const dlg = useDialog();
  const setToast = dlg.toast;
  const ext = useExtensions();

  // ---------- 配置 ----------
  const [config, setConfigState] = useState<RunConfig>(() => loadConfig() ?? FALLBACK_CONFIG);
  const [presetName, setPresetName] = useState<string | null>(() => storageGet(PRESET_KEY));
  const setConfig = useCallback((c: RunConfig, preset: string | null = null) => {
    const n = normalizeConfig(c);
    setConfigState(n);
    saveConfig(n);
    setPresetName(preset);
    storageSet(PRESET_KEY, preset);
  }, []);
  const { modes, byId: modesById, pinnedIds, togglePin, reload: reloadModes } = useModes();
  const activeModeSpec = modesById.get(config.mode) ?? null;

  // 扩展列表变更时同步刷新模式目录；若当前模式所属扩展被停用/卸载，平滑回退到核心直达模式
  useEffect(() => {
    if (!ext.loading) void reloadModes();
  }, [ext.extensions, ext.loading, reloadModes]);

  useEffect(() => {
    if (ext.loading || modes.length === 0) return;
    if (!modes.some((m) => m.id === config.mode)) {
      setConfig({ ...config, mode: "direct" }, null);
    }
  }, [modes, config, ext.loading, setConfig]);

  useEffect(() => {
    if (loadConfig()) return;
    api.defaults().then((d) => setConfig(d, null)).catch(() => undefined);
  }, [setConfig]);

  // ---------- 主题 ----------
  const [theme, setTheme] = useState<ThemePref>(getThemePref);
  const changeTheme = useCallback((t: ThemePref) => {
    setTheme(t);
    applyTheme(t);
  }, []);

  useEffect(() => {
    const root = document.documentElement;
    root.dataset.mode = config.mode;
    const syncAccent = () => {
      const accent = isDark()
        ? (activeModeSpec?.accent_dark ?? activeModeSpec?.accent_light)
        : (activeModeSpec?.accent_light ?? activeModeSpec?.accent_dark);
      if (accent) root.style.setProperty("--mode-accent", accent);
      else root.style.removeProperty("--mode-accent");
    };
    syncAccent();
    return onThemeChange(syncAccent);
  }, [config.mode, activeModeSpec, theme]);

  useEffect(() => {
    void getHost()?.setTheme(theme);
  }, [theme]);

  // ---------- 宿主原生状态（Electron Mica/Vibrancy/交通灯/焦点，或 VS Code 宿主标识） ----------
  useEffect(() => {
    const root = document.documentElement;
    const host = getHost();
    if (host?.hostKind === "vscode") {
      root.dataset.host = "vscode";
      if (host.viewMode) root.dataset.viewMode = host.viewMode;
      return;
    }
    const desk = getDesktop();
    if (!desk) return;
    root.dataset.host = "electron";
    root.dataset.windowFocused = "true";
    void desk.getCapabilities?.().then((caps) => {
      if (caps?.mica) root.dataset.mica = "true";
      if (caps?.vibrancy) root.dataset.vibrancy = "true";
      if (caps?.trafficLights) root.dataset.trafficLights = "true";
    }).catch(() => undefined);
    void desk.isFocused?.().then((focused) => {
      root.dataset.windowFocused = String(focused);
    }).catch(() => undefined);
    void desk.isMaximized().then((max) => {
      root.dataset.maximized = String(max);
    }).catch(() => undefined);
    const offFocus = desk.onFocusChange?.((focused) => {
      root.dataset.windowFocused = String(focused);
    });
    const offMax = desk.onMaximizedChange((max) => {
      root.dataset.maximized = String(max);
    });
    return () => {
      offFocus?.();
      offMax();
    };
  }, []);

  // ---------- Magpie ----------
  const { health, backendDown, refresh: refreshHealth } = useHealth();
  const magpieUp = !!health?.magpie;
  const isBuiltinGateway = health?.gateway_mode === "builtin" || !!health?.magpie?.builtin;
  const hasReadyExternalEngine = Boolean(
    health?.claude || health?.codex || health?.engines?.some((e) => e.id !== "builtin" && e.available),
  );
  const needsProviderSetup = !backendDown && isBuiltinGateway && health?.providers_count === 0;
  const showSetupBanner = needsProviderSetup && !hasReadyExternalEngine;
  const { quotas, refresh: refreshQuotas } = useQuotas(magpieUp);
  const { models, error: modelsError, reload: reloadModels } = useModels(magpieUp);
  const { presets, reload: reloadPresets } = usePresets();
  const [gatewayModal, setGatewayModal] = useState<{ open: boolean; tab: GatewayTab; nonce: number; everOpened: boolean }>({ open: false, tab: "engines", nonce: 0, everOpened: false });
  const openGateway = useCallback((tab?: GatewayTab) => {
    setGatewayModal((cur) => ({
      open: true,
      tab: tab ?? cur.tab,
      nonce: tab ? cur.nonce + 1 : cur.nonce,
      everOpened: true,
    }));
  }, []);

  // 桌面端启动静默检查发现新版本时，弹出克制的升级通知
  useEffect(() => {
    const desk = getDesktop();
    if (!desk?.onUpdateState) return;
    let notifiedVer: string | null = null;
    return desk.onUpdateState((st) => {
      if ((st.status === "available" || st.status === "downloaded") && st.latestVersion && st.latestVersion !== notifiedVer) {
        notifiedVer = st.latestVersion;
        setToast({
          message: `发现 Phynoma 新版本 v${st.latestVersion}`,
          duration: 8000,
          action: {
            label: "去更新",
            onClick: () => openGateway("general"),
          },
        });
      }
    });
  }, [openGateway, setToast]);
  const refreshConversationsRef = useRef<() => Promise<void>>(async () => {});
  const autoSwitchedExtEngineRef = useRef(false);
  useEffect(() => {
    if (autoSwitchedExtEngineRef.current) return;
    if (!needsProviderSetup || !hasReadyExternalEngine) return;
    autoSwitchedExtEngineRef.current = true;
    if (!config.engine || config.engine === "builtin") {
      const targetEngine = health?.claude ? "claude" : health?.codex ? "codex" : null;
      if (targetEngine) {
        setConfig({ ...config, engine: targetEngine, engine_id: null }, null);
      }
    }
  }, [needsProviderSetup, hasReadyExternalEngine, health?.claude, health?.codex, config, setConfig]);

  const onGatewayChanged = useCallback(() => {
    void refreshHealth();
    void reloadModels(true);
    void refreshQuotas();
    void reloadModes();
    void ext.refresh();
    void refreshConversationsRef.current();
  }, [refreshHealth, reloadModels, refreshQuotas, reloadModes, ext]);

  // ---------- 工作区 ----------
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [lastWsId, setLastWsId] = useState<string | null>(() => storageGet(LAST_WS_KEY));
  const [browsing, setBrowsing] = useState(false);
  const refreshWorkspaces = useCallback(async () => {
    try {
      setWorkspaces((await api.workspaces()).workspaces);
    } catch {
      /* 后端离线 */
    }
  }, []);
  useEffect(() => {
    void refreshWorkspaces();
  }, [refreshWorkspaces, backendDown]);
  const rememberWs = (id: string | null) => {
    setLastWsId(id);
    storageSet(LAST_WS_KEY, id);
  };

  // ---------- 远程配对与认证门禁 ----------
  const [remoteAuthRequired, setRemoteAuthRequired] = useState(false);

  // ---------- 会话 ----------
  const [sidebarOpen, setSidebarOpen] = useState(() => {
    const host = getHost();
    if (host?.hostKind === "vscode" && host.viewMode === "sidebar") return false;
    if (typeof window !== "undefined" && window.innerWidth < 768) return false;
    return storageGet(SIDEBAR_KEY) !== "closed";
  });
  const [sidebarWidth, setSidebarWidthState] = useState(() => {
    const w = Number(storageGet(SIDEBAR_WIDTH_KEY));
    return Number.isFinite(w) && w >= 200 && w <= 480 ? w : SIDEBAR_DEFAULT_WIDTH;
  });
  const [sidebarDragging, setSidebarDragging] = useState(false);
  const sidebarDragStartRef = useRef(SIDEBAR_DEFAULT_WIDTH);
  const sidebarLiveWidthRef = useRef(sidebarWidth);
  sidebarLiveWidthRef.current = sidebarWidth;
  const setSidebarWidth = useCallback((w: number) => {
    const max = Math.max(240, Math.min(480, Math.round(window.innerWidth * 0.42)));
    const clamped = Math.round(Math.min(max, Math.max(200, w)));
    setSidebarWidthState(clamped);
    storageSet(SIDEBAR_WIDTH_KEY, String(clamped));
  }, []);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeId, setActiveId] = useState<string | null>(
    () => /#c=([\w-]+)/.exec(window.location.hash)?.[1] ?? storageGet(ACTIVE_KEY),
  );
  const activeIdRef = useRef(activeId);
  activeIdRef.current = activeId;
  const [activeConv, setActiveConv] = useState<Conversation | null>(null);
  const [runs, setRuns] = useState<RunRow[]>([]);
  const [eventsByRun, setEventsByRun] = useState<Record<string, RunEvent[]>>({});
  const [queue, setQueue] = useState<QueuedMessage[]>([]);
  const [projectConfig, setProjectConfig] = useState<ProjectConfig | null>(null);
  const [loadingConv, setLoadingConv] = useState(false);
  const [statuses, setStatuses] = useState<Record<string, RunStatus>>({});
  const [stopping, setStopping] = useState(false);
  const [seed, setSeed] = useState<{ text: string; nonce: number; append?: boolean } | null>(null);
  const [focusNonce, setFocusNonce] = useState(0);
  const [palette, setPalette] = useState(false);
  const [paletteEverOpened, setPaletteEverOpened] = useState(false);
  const sidebarWrapRef = useRef<HTMLDivElement>(null);
  const loadSeq = useRef(0);
  const convCacheRef = useRef<Map<string, CachedConversation>>(new Map());
  const { scrollRef, contentRef, scrollToBottom, atBottom } = useStickToBottom<HTMLDivElement, HTMLDivElement>();

  const refreshConversations = useCallback(async () => {
    try {
      setConversations((await api.conversations()).conversations);
    } catch {
      /* 后端离线 */
    }
  }, []);
  refreshConversationsRef.current = refreshConversations;

  useEffect(() => {
    void refreshConversations();
  }, [refreshConversations, backendDown]);

  // 监听远程认证 401 事件，以及自动兑换 URL 中的一次性配对码 ?pair=...
  useEffect(() => {
    const onAuthReq = () => setRemoteAuthRequired(true);
    window.addEventListener("studio-remote-auth-required", onAuthReq);
    const params = new URLSearchParams(window.location.search);
    const pairToken = params.get("pair");
    if (pairToken) {
      const label = /iphone|android|mobile/i.test(navigator.userAgent) ? "我的手机" : "远程浏览器";
      void api
        .redeemRemotePair(pairToken, label)
        .then(() => {
          try {
            window.history.replaceState(null, "", window.location.pathname + window.location.hash);
          } catch {
            /* ignore */
          }
          setRemoteAuthRequired(false);
          setToast("远程设备配对成功");
          void refreshHealth();
          void refreshWorkspaces();
          void refreshConversations();
        })
        .catch((e) => {
          setToast(e instanceof Error ? e.message : String(e));
          setRemoteAuthRequired(true);
        });
    }
    return () => window.removeEventListener("studio-remote-auth-required", onAuthReq);
  }, [refreshConversations, refreshHealth, refreshWorkspaces, setToast]);

  const selectConversation = useCallback((id: string | null) => {
    setActiveId(id);
    storageSet(ACTIVE_KEY, id);
    if (typeof window !== "undefined" && window.innerWidth < 768) {
      setSidebarOpen(false);
    }
    if (!isVscodeHost()) {
      try {
        window.history.replaceState(null, "", id ? `#c=${id}` : window.location.pathname);
      } catch {
        /* ignore in sandboxed frames */
      }
    }
  }, []);

  useEffect(() => {
    if (isVscodeHost()) return;
    if (activeId && !window.location.hash) {
      try {
        window.history.replaceState(null, "", `#c=${activeId}`);
      } catch {
        /* ignore */
      }
    }
    const onHash = () => {
      const id = /#c=([\w-]+)/.exec(window.location.hash)?.[1] ?? null;
      setActiveId(id);
      storageSet(ACTIVE_KEY, id);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const writeConvCache = useCallback((cid: string, entry: CachedConversation) => {
    const cache = convCacheRef.current;
    cache.delete(cid);
    cache.set(cid, entry);
    while (cache.size > CONV_CACHE_LIMIT) {
      const oldest = cache.keys().next().value;
      if (oldest) cache.delete(oldest);
      else break;
    }
  }, []);

  const loadRuns = useCallback(async (cid: string, silent = false) => {
    const my = ++loadSeq.current;
    if (!silent) setLoadingConv(true);
    try {
      const r = await api.conversation(cid, true);
      const evMap = r.events_by_run ?? {};
      const q = r.queue ?? [];
      writeConvCache(cid, { conversation: r.conversation, runs: r.runs, eventsByRun: evMap, queue: q });
      if (my === loadSeq.current) {
        setRuns(r.runs);
        setEventsByRun(evMap);
        setQueue(q);
        setActiveConv(r.conversation);
        setLoadingConv(false);
      }
    } catch (e) {
      if (my !== loadSeq.current) return;
      setLoadingConv(false);
      if (!silent) {
        setRuns([]);
        setEventsByRun({});
        setQueue([]);
        setActiveConv(null);
      }
      if (e instanceof Error && "status" in e && (e as { status: number }).status === 404) {
        convCacheRef.current.delete(cid);
        selectConversation(null);
      }
    }
  }, [selectConversation, writeConvCache]);

  useEffect(() => {
    setStatuses({});
    if (activeId) {
      const cached = convCacheRef.current.get(activeId);
      if (cached) {
        setRuns(cached.runs);
        setEventsByRun(cached.eventsByRun);
        setQueue(cached.queue ?? []);
        setActiveConv(cached.conversation);
        setLoadingConv(false);
        requestAnimationFrame(() => scrollToBottom());
        void loadRuns(activeId, true);
      } else {
        setRuns([]);
        setEventsByRun({});
        setQueue([]);
        setActiveConv(null);
        setLoadingConv(true);
        void loadRuns(activeId, false).then(() => requestAnimationFrame(() => scrollToBottom()));
      }
    } else {
      loadSeq.current++;
      setRuns([]);
      setEventsByRun({});
      setQueue([]);
      setActiveConv(null);
      setLoadingConv(false);
    }
  }, [activeId, loadRuns, scrollToBottom]);

  const onStatus = useCallback(
    (rid: string, status: RunStatus) => {
      setStatuses((prev) => {
        if (prev[rid] === status) return prev;
        if (prev[rid] !== undefined) {
          void refreshConversations(); // 状态变化时刷新侧栏指示
          if (status === "completed" || status === "failed" || status === "cancelled") {
            const cid = activeIdRef.current;
            if (cid) {
              window.setTimeout(() => {
                if (activeIdRef.current === cid) void loadRuns(cid, true);
              }, 260);
            }
          }
        }
        return { ...prev, [rid]: status };
      });
    },
    [loadRuns, refreshConversations],
  );

  // 当前工作区：已有会话用会话绑定的；新会话用上次选择的。
  // 刚切换 / 刚创建会话、详情还没加载到时沿用上一个工作区，避免右侧面板被瞬间清空。
  const listed = conversations.find((c) => c.id === activeId);
  const convLoaded = !!activeConv && activeConv.id === activeId;
  const lastWsRef = useRef<Workspace | null>(null);
  let currentWorkspace: Workspace | null;
  if (!activeId) currentWorkspace = workspaces.find((w) => w.id === lastWsId) ?? null;
  else if (convLoaded) currentWorkspace = activeConv!.workspace ?? null;
  else if (listed) currentWorkspace = listed.workspace ?? null;
  else currentWorkspace = lastWsRef.current;
  lastWsRef.current = currentWorkspace;

  const pickWorkspace = useCallback(
    async (ws: Workspace | null) => {
      rememberWs(ws?.id ?? null);
      void refreshWorkspaces();
      if (!activeId) return;
      try {
        await api.setConversationWorkspace(activeId, ws?.id ?? null);
        await loadRuns(activeId);
        void refreshConversations();
      } catch (e) {
        setToast(e instanceof Error ? e.message : String(e));
      }
    },
    [activeId, loadRuns, refreshConversations, refreshWorkspaces],
  );

  const newChat = useCallback(
    (ws?: Workspace | null) => {
      if (ws !== undefined) rememberWs(ws?.id ?? null);
      selectConversation(null);
      setFocusNonce((n) => n + 1);
    },
    [selectConversation],
  );

  const runningIds = runs.filter((r) => (statuses[r.id] ?? r.status) === "running").map((r) => r.id);
  const awaitingApproval = runs.some((r) => (statuses[r.id] ?? r.status) === "awaiting_approval");

  useEffect(() => {
    if (runningIds.length === 0) setStopping(false);
  }, [runningIds.length]);

  useEffect(() => {
    const host = getHost();
    if (!host?.setTaskbarState) return;
    const state = runningIds.length > 0 ? "running" : awaitingApproval ? "attention" : "idle";
    void host.setTaskbarState(state).catch(() => undefined);
  }, [runningIds.length, awaitingApproval]);

  useEffect(() => {
    document.documentElement.dataset.sidebarOpen = String(sidebarOpen);
    const el = sidebarWrapRef.current as (HTMLDivElement & { inert?: boolean }) | null;
    if (el) el.inert = !sidebarOpen;
  }, [sidebarOpen]);

  const send = useCallback(
    async (text: string, attachments: string[], images: ImageAttachment[] = []): Promise<boolean> => {
      try {
        let cid = activeId;
        if (!cid) {
          cid = (await api.createConversation(currentWorkspace?.id ?? null)).id;
        }
        await api.startRun(cid, text, config, currentWorkspace ? attachments : [], images);
        if (cid !== activeId) selectConversation(cid);
        else await loadRuns(cid);
        scrollToBottom();
        void refreshConversations();
        return true;
      } catch (e) {
        setToast(e instanceof Error ? e.message : String(e));
        return false;
      }
    },
    [activeId, config, currentWorkspace, loadRuns, refreshConversations, scrollToBottom, selectConversation],
  );

  const stop = useCallback(async () => {
    if (!runningIds.length) return;
    setStopping(true);
    const errs: string[] = [];
    await Promise.all(
      runningIds.map((id) =>
        api.cancel(id).catch((e) => {
          errs.push(e instanceof Error ? e.message : String(e));
        }),
      ),
    );
    if (errs.length) {
      setStopping(false);
      setToast(`停止失败：${errs[0]}`);
      return;
    }
    if (activeId) {
      window.setTimeout(() => {
        void loadRuns(activeId);
        void refreshConversations();
      }, 450);
    }
  }, [runningIds, activeId, loadRuns, refreshConversations]);

  const steer = useCallback(
    async (text: string): Promise<boolean> => {
      const target = runningIds[runningIds.length - 1];
      if (!target) return false;
      try {
        await api.steerRun(target, text);
        return true;
      } catch (e) {
        setToast(e instanceof Error ? e.message : String(e));
        return false;
      }
    },
    [runningIds],
  );

  const enqueueMessage = useCallback(
    async (text: string, attachments: string[], images: ImageAttachment[] = []): Promise<boolean> => {
      try {
        let cid = activeId;
        if (!cid) {
          cid = (await api.createConversation(currentWorkspace?.id ?? null)).id;
        }
        const res = await api.enqueueMessage(cid, text, config, currentWorkspace ? attachments : [], images);
        setQueue(res.queue);
        if (cid !== activeId) selectConversation(cid);
        void refreshConversations();
        return true;
      } catch (e) {
        setToast(e instanceof Error ? e.message : String(e));
        return false;
      }
    },
    [activeId, config, currentWorkspace, refreshConversations, selectConversation, setToast],
  );

  const steerQueued = useCallback(
    async (qid: string) => {
      if (!activeId) return;
      try {
        await api.steerQueuedMessage(activeId, qid);
        await loadRuns(activeId, true);
        void refreshConversations();
      } catch (e) {
        setToast(e instanceof Error ? e.message : String(e));
      }
    },
    [activeId, loadRuns, refreshConversations, setToast],
  );

  const deleteQueued = useCallback(
    async (qid: string) => {
      if (!activeId) return;
      try {
        const res = await api.deleteQueuedMessage(activeId, qid);
        setQueue(res.queue);
        void refreshConversations();
      } catch (e) {
        setToast(e instanceof Error ? e.message : String(e));
      }
    },
    [activeId, refreshConversations, setToast],
  );

  const resumeQueue = useCallback(async () => {
    if (!activeId) return;
    try {
      await api.resumeQueue(activeId);
      await loadRuns(activeId, true);
      void refreshConversations();
    } catch (e) {
      setToast(e instanceof Error ? e.message : String(e));
    }
  }, [activeId, loadRuns, refreshConversations, setToast]);

  const handleGoalCommand = useCallback(
    async (action: "set" | "pause" | "resume" | "clear", criteria?: string) => {
      try {
        let cid = activeId;
        if (!cid) {
          if (action !== "set") return;
          cid = (await api.createConversation(currentWorkspace?.id ?? null)).id;
          selectConversation(cid);
        }
        const patch =
          action === "set"
            ? { goal_text: (criteria ?? "").trim(), goal_status: "active" as const }
            : action === "pause"
              ? { goal_status: "paused" as const }
              : action === "resume"
                ? { goal_status: "active" as const }
                : { goal_text: "", goal_status: "" as const };
        await api.patchConversation(cid, patch);
        await loadRuns(cid, true);
        void refreshConversations();
        const msg =
          action === "set"
            ? "已设定长期目标，每轮执行后将自动验收"
            : action === "pause"
              ? "已暂停目标自动验收"
              : action === "resume"
                ? "已恢复目标自动验收"
                : "已清除会话目标";
        setToast(msg);
      } catch (e) {
        setToast(e instanceof Error ? e.message : String(e));
      }
    },
    [activeId, currentWorkspace, loadRuns, refreshConversations, selectConversation, setToast],
  );

  const toggleSidebar = useCallback((open: boolean) => {
    setSidebarOpen(open);
    storageSet(SIDEBAR_KEY, open ? "open" : "closed");
  }, []);

  // ---------- VS Code 宿主协同（自动绑定工作区、接收编辑器选区与命令） ----------
  const vscodeInitWsRef = useRef(false);
  useEffect(() => {
    const host = getHost();
    if (host?.hostKind !== "vscode" || backendDown) return;
    const bindPath = async (folderPath: string) => {
      try {
        const ws = await api.addWorkspace(folderPath);
        rememberWs(ws.id);
        await refreshWorkspaces();
      } catch {
        /* 忽略无效或尚未就绪的目录 */
      }
    };
    if (!vscodeInitWsRef.current && host.initialWorkspace) {
      vscodeInitWsRef.current = true;
      void bindPath(host.initialWorkspace);
    }
    return host.onHostEvent?.((ev) => {
      if (ev.type === "workspace" && ev.path) {
        void bindPath(ev.path);
      } else if (ev.type === "seedComposer") {
        setSeed({ text: ev.text, nonce: Date.now(), append: ev.append });
        if (ev.focus !== false) setFocusNonce((n) => n + 1);
      } else if (ev.type === "command") {
        if (ev.command === "newChat") newChat();
        else if (ev.command === "openSettings") openGateway();
        else if (ev.command === "focusComposer") setFocusNonce((n) => n + 1);
        else if (ev.command === "toggleSidebar") setSidebarOpen((cur) => !cur);
      }
    });
  }, [backendDown, newChat, openGateway, refreshWorkspaces]);

  const renameConversation = useCallback(
    async (id: string, title: string) => {
      await api.renameConversation(id, title).catch((e) => setToast(String(e)));
      void refreshConversations();
      if (id === activeId) void loadRuns(id, true);
    },
    [activeId, loadRuns, refreshConversations],
  );
  const deleteConversation = useCallback(
    async (id: string) => {
      await api.deleteConversation(id).catch((e) => setToast(String(e)));
      convCacheRef.current.delete(id);
      if (id === activeId) selectConversation(null);
      void refreshConversations();
    },
    [activeId, refreshConversations, selectConversation],
  );

  const togglePinConversation = useCallback(
    async (c: Conversation) => {
      const next = !c.pinned;
      try {
        await api.patchConversation(c.id, { pinned: next });
        void refreshConversations();
        if (c.id === activeId) void loadRuns(c.id, true);
        setToast({
          message: next ? `已置顶「${c.title}」` : `已取消置顶「${c.title}」`,
          duration: 5000,
          action: {
            label: "撤销",
            onClick: () => {
              void api.patchConversation(c.id, { pinned: !next }).then(() => {
                void refreshConversations();
                if (c.id === activeIdRef.current) void loadRuns(c.id, true);
              });
            },
          },
        });
      } catch (e) {
        setToast(e instanceof Error ? e.message : String(e));
      }
    },
    [activeId, loadRuns, refreshConversations, setToast],
  );

  const setConversationLifecycle = useCallback(
    async (c: Conversation, nextState: LifecycleState, snoozeUntil?: number | null) => {
      const prevState: LifecycleState = c.lifecycle_state ?? "active";
      const prevSnooze = c.snooze_until ?? null;
      try {
        await api.patchConversation(c.id, {
          lifecycle_state: nextState,
          snooze_until: nextState === "snoozed" ? (snoozeUntil ?? -1) : null,
        });
        void refreshConversations();
        if (c.id === activeId) void loadRuns(c.id, true);
        const label =
          nextState === "settled"
            ? "已标记完成"
            : nextState === "snoozed"
              ? "已延后提醒"
              : nextState === "archived"
                ? "已归档（只读锁定）"
                : "已恢复活跃";
        setToast({
          message: `${label}「${c.title}」`,
          duration: 5000,
          action: {
            label: "撤销",
            onClick: () => {
              void api
                .patchConversation(c.id, { lifecycle_state: prevState, snooze_until: prevSnooze })
                .then(() => {
                  void refreshConversations();
                  if (c.id === activeIdRef.current) void loadRuns(c.id, true);
                });
            },
          },
        });
      } catch (e) {
        setToast(e instanceof Error ? e.message : String(e));
      }
    },
    [activeId, loadRuns, refreshConversations, setToast],
  );

  const regenerateTitle = useCallback(
    async (c: Conversation) => {
      try {
        const res = await api.generateTitle(c.id);
        void refreshConversations();
        if (c.id === activeId) void loadRuns(c.id, true);
        setToast(`标题已更新为「${res.title}」`);
      } catch (e) {
        setToast(e instanceof Error ? e.message : String(e));
      }
    },
    [activeId, loadRuns, refreshConversations, setToast],
  );

  const createWorktreeSession = useCallback(
    async (ws: Workspace) => {
      const raw = await dlg.prompt({
        title: "新建隔离 Git Worktree 会话",
        description: `将在独立目录和分支中为「${ws.name}」创建隔离工作区，避免与当前改动冲突。`,
        placeholder: "任务名（可选，留空自动生成）",
        confirmLabel: "创建 Worktree",
      });
      if (raw === null) return;
      try {
        const res = await api.createWorktree(ws.id, {
          name: raw.trim() || undefined,
          create_conversation: true,
        });
        rememberWs(res.workspace.id);
        await refreshWorkspaces();
        await refreshConversations();
        if (res.conversation) selectConversation(res.conversation.id);
        setToast(`已创建隔离 Worktree（分支 ${res.branch}）`);
      } catch (e) {
        setToast(e instanceof Error ? e.message : String(e));
      }
    },
    [dlg, refreshConversations, refreshWorkspaces, selectConversation, setToast],
  );

  const rewindToRun = useCallback(
    async (runId: string) => {
      if (!activeId) return;
      try {
        const res = await api.rewindConversation(activeId, runId);
        convCacheRef.current.delete(activeId);
        await loadRuns(activeId);
        void refreshConversations();
        if (res.restored_message) {
          setSeed({ text: res.restored_message, nonce: Date.now() });
          setFocusNonce((n) => n + 1);
        }
        const filesMsg = res.reverted_files.length ? `，还原 ${res.reverted_files.length} 个文件` : "";
        setToast(`已回退 ${res.removed_runs.length} 轮对话${filesMsg}，原提问已带回输入框`);
      } catch (e) {
        setToast(e instanceof Error ? e.message : String(e));
      }
    },
    [activeId, loadRuns, refreshConversations],
  );

  const forkFromRun = useCallback(
    async (runId: string, opts: { includeRun: boolean; createWorktree?: boolean }) => {
      if (!activeId) return;
      try {
        const res = await api.forkConversation(activeId, runId, {
          include_run: opts.includeRun,
          create_worktree: !!opts.createWorktree,
        });
        if (res.conversation.workspace) rememberWs(res.conversation.workspace.id);
        await refreshWorkspaces();
        await refreshConversations();
        selectConversation(res.conversation.id);
        if (res.seed_message) {
          setSeed({ text: res.seed_message, nonce: Date.now() });
          setFocusNonce((n) => n + 1);
        }
        const wtMsg = res.branch ? `（独立 Worktree 分支 ${res.branch}）` : `（保留 ${res.copied_runs} 轮上下文）`;
        setToast(`已创建分支会话${wtMsg}`);
      } catch (e) {
        setToast(e instanceof Error ? e.message : String(e));
      }
    },
    [activeId, refreshConversations, refreshWorkspaces, selectConversation],
  );

  // ---------- 全局快捷键（与工作台无关的部分） ----------
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.ctrlKey || e.metaKey;
      const k = e.key.toLowerCase();
      if (mod && !e.shiftKey && !e.altKey && k === "k") {
        e.preventDefault();
        setPaletteEverOpened(true);
        setPalette((v) => !v);
      } else if (mod && !e.shiftKey && !e.altKey && e.key === ",") {
        e.preventDefault();
        setGatewayModal((cur) => ({ ...cur, open: !cur.open, everOpened: true }));
      } else if (mod && e.shiftKey && k === "o") {
        e.preventDefault();
        newChat();
      } else if (mod && !e.shiftKey && !e.altKey && k === "b") {
        e.preventDefault();
        toggleSidebar(!sidebarOpen);
      } else if (e.key === "/" && !mod && !isTyping(e.target)) {
        e.preventDefault();
        setFocusNonce((n) => n + 1);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [newChat, sidebarOpen, toggleSidebar]);

  const usingExternalEngine = config.engine === "codex" || config.engine === "claude" || config.engine === "acp";
  const composerDisabled = backendDown || (!usingExternalEngine && ((health != null && !magpieUp) || needsProviderSetup));
  const sentPrompts = useMemo(() => runs.map((r) => r.message).filter(Boolean), [runs]);
  const onToast = useCallback((m: string) => setToast(m), []);
  const seedResearch = useCallback(
    (prompt: string) => {
      setConfig({ ...config, mode: "research", max_rounds: Math.max(config.max_rounds, 3), require_approval: true }, null);
      setSeed({ text: prompt, nonce: Date.now() });
      setFocusNonce((n) => n + 1);
    },
    [config, setConfig],
  );
  const handleTransition = useCallback(
    (mode: RunConfig["mode"], seedText?: string) => {
      const target = modesById.get(mode);
      setConfig(target ? { ...config, ...switchModePatch(config, target) } : { ...config, mode }, null);
      if (seedText) setSeed({ text: seedText, nonce: Date.now() });
      else setFocusNonce((n) => n + 1);
    },
    [config, modesById, setConfig],
  );
  const handleComposerConfig = useCallback((c: RunConfig, preset?: string | null) => setConfig(c, preset ?? null), [setConfig]);
  const handleStop = useCallback(() => { void stop(); }, [stop]);
  const handleReloadModels = useCallback(() => { void reloadModels(true); }, [reloadModels]);
  const handleSavePreset = useCallback(
    async (name: string) => {
      await api.savePreset(name, config);
      await reloadPresets();
      setPresetName(name);
      storageSet(PRESET_KEY, name);
    },
    [config, reloadPresets],
  );
  const handleDeletePreset = useCallback(
    async (name: string) => {
      await api.deletePreset(name).catch((e) => setToast(String(e)));
      await reloadPresets();
      if (presetName === name) setPresetName(null);
    },
    [presetName, reloadPresets],
  );
  const handleCollapseSidebar = useCallback(() => toggleSidebar(false), [toggleSidebar]);
  const handleOpenPalette = useCallback(() => {
    setPaletteEverOpened(true);
    setPalette(true);
  }, []);
  const handleRenameSidebar = useCallback((id: string, t: string) => { void renameConversation(id, t); }, [renameConversation]);
  const handleDeleteSidebar = useCallback((id: string) => { void deleteConversation(id); }, [deleteConversation]);
  const handleCreateWorktree = useCallback((ws: Workspace) => { void createWorktreeSession(ws); }, [createWorktreeSession]);

  const openBrowse = useCallback(async () => {
    const host = getHost();
    if (host?.pickFolder) {
      try {
        const chosen = await host.pickFolder(currentWorkspace?.path ?? null);
        if (!chosen) return;
        const ws = await api.addWorkspace(chosen);
        await pickWorkspace(ws);
      } catch (e) {
        setToast(e instanceof Error ? e.message : String(e));
      }
      return;
    }
    setBrowsing(true);
  }, [currentWorkspace?.path, pickWorkspace]);
  const handleBrowse = useCallback(() => { void openBrowse(); }, [openBrowse]);

  const picker = (
    <WorkspacePicker
      current={currentWorkspace}
      workspaces={workspaces}
      onPick={(ws) => void pickWorkspace(ws)}
      onBrowse={() => void openBrowse()}
      onCreateWorktree={(ws) => void createWorktreeSession(ws)}
      onRemove={async (id) => {
        await api.removeWorkspace(id).catch((e) => setToast(String(e)));
        if (lastWsId === id) rememberWs(null);
        void refreshWorkspaces();
      }}
      disabled={backendDown}
    />
  );

  if (remoteAuthRequired) {
    return (
      <RemoteAuthGate
        onAuthed={() => {
          setRemoteAuthRequired(false);
          void refreshHealth();
          void refreshWorkspaces();
          void refreshConversations();
        }}
      />
    );
  }

  return (
    <WorkbenchProvider
      workspace={currentWorkspace}
      conversationId={activeId}
      runs={runs}
      onToast={onToast}
      onSeedResearch={seedResearch}
    >
      <GitAutoRefresh running={runningIds.length > 0} />
      <div className="studio-shell relative flex h-full overflow-hidden">
        {sidebarOpen && (
          <div
            aria-hidden="true"
            onClick={() => toggleSidebar(false)}
            className="sidebar-mobile-backdrop fixed inset-0 z-30 hidden bg-black/35 backdrop-blur-[1px]"
          />
        )}
        <div
          ref={sidebarWrapRef}
          aria-hidden={!sidebarOpen || undefined}
          className={cn(
            "studio-sidebar-wrap h-full shrink-0",
            !sidebarDragging && "transition-[width,opacity] duration-200 ease-spring",
            sidebarOpen ? "opacity-100" : "overflow-hidden opacity-0",
          )}
          style={{ width: sidebarOpen ? sidebarWidth : 0 }}
        >
          <Sidebar
            conversations={conversations}
            activeId={activeId}
            onSelect={selectConversation}
            onNew={newChat}
            onBrowse={handleBrowse}
            onCreateWorktree={handleCreateWorktree}
            onRename={handleRenameSidebar}
            onDelete={handleDeleteSidebar}
            onTogglePin={(c) => void togglePinConversation(c)}
            onSetLifecycle={(c, st, snooze) => void setConversationLifecycle(c, st, snooze)}
            onRegenerateTitle={(c) => void regenerateTitle(c)}
            onCollapse={handleCollapseSidebar}
            onSearch={handleOpenPalette}
            onOpenGateway={openGateway}
            health={health}
            backendDown={backendDown}
            quotas={quotas}
          />
        </div>

        {sidebarOpen && (
          <ResizeHandle
            orientation="vertical"
            label="拖动调整左侧栏宽度"
            className="studio-sidebar-resizer"
            onStart={() => {
              sidebarDragStartRef.current = sidebarWrapRef.current?.offsetWidth ?? sidebarWidth;
              sidebarLiveWidthRef.current = sidebarDragStartRef.current;
              setSidebarDragging(true);
            }}
            onDrag={(delta) => {
              const max = Math.max(240, Math.min(480, Math.round(window.innerWidth * 0.42)));
              const next = Math.round(Math.min(max, Math.max(200, sidebarDragStartRef.current + delta)));
              sidebarLiveWidthRef.current = next;
              if (sidebarWrapRef.current) sidebarWrapRef.current.style.width = `${next}px`;
            }}
            onEnd={() => {
              setSidebarWidth(sidebarLiveWidthRef.current);
              setSidebarDragging(false);
            }}
            onReset={() => setSidebarWidth(SIDEBAR_DEFAULT_WIDTH)}
            onStep={(d) => setSidebarWidth(sidebarWidth + d)}
          />
        )}

        <div className="studio-canvas flex min-w-0 flex-1 overflow-hidden bg-bg">
          <main className="relative flex min-w-0 flex-1 flex-col bg-bg">
            <header className="studio-main-header app-drag window-chrome z-20 flex h-11 shrink-0 items-center gap-1 border-b border-hairline bg-bg/85 pl-3 backdrop-blur-md">
            <div className="app-no-drag flex min-w-0 items-center gap-1">
              {!sidebarOpen && (
                <>
                  <IconButton icon={PanelLeftOpen} label="展开侧栏" kbd={modKbd("B")} onClick={() => toggleSidebar(true)} size={15} tipAlign="left" />
                  <IconButton icon={SquarePen} label="新线程" kbd={modKbd("⇧ O")} onClick={() => newChat()} size={15} />
                  <span className="mx-1 h-4 w-px bg-line" />
                </>
              )}
              {(activeId || runs.length > 0) && picker /* 欢迎页中间已有项目选择器 */}
              {activeConv && (
                <>
                  <span className="select-none text-[13px] text-line">/</span>
                  <ConversationTitle conv={activeConv} onRename={(t) => void renameConversation(activeConv.id, t)} />
                </>
              )}
            </div>
            <div className="app-no-drag ml-auto flex h-full shrink-0 items-center">
              <div className="flex items-center gap-0.5 pr-1.5">
                {currentWorkspace && (
                  <div className="hidden items-center sm:flex">
                    <GitHeaderBar
                      workspace={currentWorkspace}
                      conversationId={activeId}
                      onCreateWorktree={handleCreateWorktree}
                      onProjectConfigLoaded={setProjectConfig}
                    />
                    <span className="mx-1 h-4 w-px bg-line" />
                  </div>
                )}
                {activeConv && (
                  <HeaderConvMenu
                    onRegenerateTitle={() => void regenerateTitle(activeConv)}
                    onDelete={async () => {
                      const ok = await dlg.confirm({
                        title: `删除会话「${activeConv.title}」？`,
                        description: "此操作将永久删除该会话及其运行记录，无法恢复。",
                        confirmLabel: "确认删除",
                        danger: true,
                      });
                      if (ok) void deleteConversation(activeConv.id);
                    }}
                  />
                )}
                <WorkbenchButtons />
              </div>
              <MainWindowControls />
            </div>
          </header>

          {health && (!health.api_version || health.api_version < 2 || health.stale) && (
            // 后端进程比代码旧：新界面配旧后端时，智能体拿不到文件和命令工具
            <div className="mx-3 mb-1 flex items-start gap-2 rounded-xl border border-amber-500/30 bg-amber-500/[0.07] px-3.5 py-2 text-[12.5px] leading-5 text-amber-800 dark:text-amber-200">
              <TriangleAlert size={15} className="mt-0.5 shrink-0" />
              <span className="flex-1">
                后端运行的是旧版本代码{health.api_version ? "（代码已更新但进程没有重启）" : ""}，智能体可能无法读写文件或执行命令。
                {isVscodeHost() ? (
                  <>
                    {" "}可点击右侧按钮或在命令面板执行「Phynoma: 重启本地后端」。
                  </>
                ) : (
                  <>
                    请关闭此窗口，重新运行{" "}
                    <code className="font-mono">{getPlatform() === "win32" ? "scripts\\launch.ps1" : "./scripts/launch.sh"}</code>
                    （它会自动重启后端）。
                  </>
                )}
              </span>
              {getHost()?.restartBackend && (
                <Button size="sm" variant="outline" onClick={() => void getHost()?.restartBackend?.()}>
                  重启后端
                </Button>
              )}
            </div>
          )}

          {showSetupBanner && (
            <div className="mx-3 mb-1 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-accent/30 bg-accent/[0.06] px-3.5 py-2.5 text-[12.5px] leading-5 text-fg">
              <div className="flex min-w-0 items-center gap-2">
                <Server size={15} className="shrink-0 text-accent" />
                <span>
                  内置模型网关已就绪，尚未配置模型源。
                  {health?.local_magpie_detected || health?.local_magpie_plugins_detected
                    ? "已检测到本机 Magpie 配置与社区插件，可一键原生迁移。"
                    : "可在设置中添加 API 供应商、安装社区插件或导入备份。"}
                </span>
              </div>
              <div className="flex shrink-0 items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => openGateway("general:backup")}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-fg px-2.5 py-1 text-[12px] font-medium text-bg transition-opacity hover:opacity-90"
                >
                  <FolderSync size={13} />
                  {health?.local_magpie_detected || health?.local_magpie_plugins_detected ? "一键迁移 Magpie" : "导入配置"}
                </button>
                <button
                  type="button"
                  onClick={() => openGateway("models")}
                  className="inline-flex items-center gap-1 rounded-lg border border-line bg-panel px-2.5 py-1 text-[12px] font-medium text-fg transition-colors hover:bg-hover"
                >
                  打开设置
                </button>
              </div>
            </div>
          )}

          <div ref={scrollRef} className="chat-scroller min-h-0 flex-1 overflow-y-auto">
            <div ref={contentRef} className="mx-auto w-full max-w-[780px] px-6 pb-14 pt-6">
              {activeId && loadingConv && runs.length === 0 ? (
                <div className="space-y-6 pt-4 animate-fadeIn" aria-busy="true" aria-label="正在加载会话">
                  <div className="skeleton-bar ml-auto h-10 w-[55%] rounded-2xl" />
                  <div className="space-y-2.5 pt-2">
                    <div className="skeleton-bar h-3.5 w-[32%] rounded-md" />
                    <div className="skeleton-bar h-3.5 w-[88%] rounded-md" />
                    <div className="skeleton-bar h-3.5 w-[74%] rounded-md" />
                  </div>
                </div>
              ) : runs.length === 0 ? (
                <Welcome workspace={currentWorkspace} mode={config.mode} modeSpec={activeModeSpec} picker={picker} onPick={(text) => setSeed({ text, nonce: Date.now() })} />
              ) : (
                <div key={activeId ?? "runs"} className="space-y-12 animate-fadeIn">
                  {runs.map((r, i) => (
                    <RunTurn
                      key={r.id}
                      run={r}
                      initialEvents={eventsByRun[r.id]}
                      modeSpec={modesById.get(r.config.mode) ?? null}
                      onStatus={onStatus}
                      onRewind={runningIds.length === 0 ? rewindToRun : undefined}
                      onFork={runningIds.length === 0 ? forkFromRun : undefined}
                      onTransition={runningIds.length === 0 ? handleTransition : undefined}
                      onSeedResearch={runningIds.length === 0 ? seedResearch : undefined}
                      isGitWorkspace={!!currentWorkspace?.is_git}
                      isLast={i === runs.length - 1}
                      showStamp={i === 0 || r.created_at - runs[i - 1].created_at > GAP_FOR_STAMP}
                    />
                  ))}
                </div>
              )}
            </div>
          </div>

          <div className="composer-scrim relative z-10 -mt-7 mx-auto w-full max-w-[780px] px-4 pb-4 pt-7">
            {!atBottom && runs.length > 0 && (
              <button
                type="button"
                aria-label="回到最新"
                onClick={() => scrollToBottom(true)}
                className="absolute -top-6 left-1/2 z-10 inline-flex h-8 -translate-x-1/2 animate-fadeIn items-center gap-1.5 rounded-full border border-hairline-strong bg-panel/95 px-3 text-[12px] font-medium text-muted shadow-card backdrop-blur-md transition-[color,background-color,transform,box-shadow] duration-150 hover:bg-panel hover:text-fg active:scale-[0.96]"
              >
                <ArrowDown size={13.5} />
                <span>回到最新</span>
              </button>
            )}
            <Composer
              config={config}
              onConfig={handleComposerConfig}
              onSend={send}
              onSteer={steer}
              onEnqueue={enqueueMessage}
              queue={queue}
              onSteerQueued={steerQueued}
              onDeleteQueued={deleteQueued}
              onResumeQueue={resumeQueue}
              sentPrompts={sentPrompts}
              conversations={conversations}
              activeConversation={activeConv}
              onGoalCommand={handleGoalCommand}
              running={runningIds.length > 0}
              stopping={stopping}
              onStop={handleStop}
              disabled={composerDisabled}
              disabledReason={
                backendDown
                  ? "后端未连接"
                  : needsProviderSetup
                    ? `尚未配置模型源，请按 ${MOD_KEY}+, 打开设置迁移或添加`
                    : "外部 Magpie 未运行，请启动 Magpie 或切换到内置网关"
              }
              workspace={currentWorkspace}
              seed={seed}
              codexAvailable={!!health?.codex}
              engines={health?.engines}
              models={models}
              modelsError={modelsError}
              onReloadModels={handleReloadModels}
              presets={presets}
              presetName={presetName}
              onSavePreset={handleSavePreset}
              onDeletePreset={handleDeletePreset}
              onBrowse={handleBrowse}
              onOpenSettings={openGateway}
              focusNonce={focusNonce}
              modes={modes}
              pinnedModeIds={pinnedIds}
              onTogglePinMode={togglePin}
            />
          </div>
          </main>

          <RightPanelHost />
        </div>
      </div>

      {browsing && (
        <FolderDialog
          initial={currentWorkspace?.path ?? null}
          onClose={() => setBrowsing(false)}
          onChoose={(ws) => {
            setBrowsing(false);
            void pickWorkspace(ws);
          }}
        />
      )}

      {paletteEverOpened && (
        <PaletteHost
          open={palette}
          onClose={() => setPalette(false)}
          conversations={conversations}
          onSelect={selectConversation}
          newChat={newChat}
          browse={() => void openBrowse()}
          worktree={currentWorkspace?.is_git ? () => void createWorktreeSession(currentWorkspace) : undefined}
          workspace={currentWorkspace}
          conversationId={activeId}
          projectConfig={projectConfig}
          onToast={onToast}
          config={config}
          setConfig={setConfig}
          modes={modes}
          sidebarOpen={sidebarOpen}
          toggleSidebar={toggleSidebar}
          changeTheme={changeTheme}
          openGateway={openGateway}
        />
      )}

      {gatewayModal.everOpened && (
        <Suspense fallback={null}>
          <GatewayModal
            open={gatewayModal.open}
            initialTab={gatewayModal.tab}
            targetNonce={gatewayModal.nonce}
            theme={theme}
            onTheme={changeTheme}
            quotas={quotas}
            onClose={() => setGatewayModal((s) => ({ ...s, open: false }))}
            onChanged={onGatewayChanged}
            onToast={onToast}
          />
        </Suspense>
      )}
    </WorkbenchProvider>
  );
}

function isTyping(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  if (!el) return false;
  return el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName) || !!el.closest?.(".cm-editor");
}

/** 顶栏的会话标题：双击或菜单里「重命名」可以就地修改 */
function ConversationTitle({ conv, onRename }: { conv: Conversation; onRename: (t: string) => void }) {
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(conv.title);
  useEffect(() => {
    const on = () => {
      setTitle(conv.title);
      setEditing(true);
    };
    window.addEventListener("studio-rename", on);
    return () => window.removeEventListener("studio-rename", on);
  }, [conv.title]);
  if (editing) {
    const commit = () => {
      const t = title.trim();
      if (t && t !== conv.title) onRename(t);
      setEditing(false);
    };
    return (
      <input
        autoFocus
        value={title}
        onChange={(e) => setTitle(e.target.value)}
        onFocus={(e) => e.target.select()}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.nativeEvent.isComposing) commit();
          if (e.key === "Escape") setEditing(false);
        }}
        className="h-8 min-w-0 max-w-[420px] flex-1 rounded-lg bg-hover px-2 text-[13.5px] outline-none"
      />
    );
  }
  return (
    <span
      onDoubleClick={() => {
        setTitle(conv.title);
        setEditing(true);
      }}
      title={`${conv.title}（双击重命名）`}
      className="min-w-0 truncate px-1.5 text-[13.5px] text-fg/85"
    >
      {conv.title}
    </span>
  );
}

/** 后台运行结束后自动刷新 Git 状态与差异面板 */
function GitAutoRefresh({ running }: { running: boolean }) {
  const wb = useWorkbench();
  const prevRef = useRef(running);
  useEffect(() => {
    if (prevRef.current && !running) {
      wb.bumpGit();
    }
    prevRef.current = running;
  }, [running, wb]);
  return null;
}

/** 顶栏会话操作菜单（在 WorkbenchProvider 内以便直接打开侧边提问） */
function HeaderConvMenu({
  onRegenerateTitle,
  onDelete,
}: {
  onRegenerateTitle: () => void;
  onDelete: () => Promise<void>;
}) {
  const wb = useWorkbench();
  const ext = useExtensions();
  return (
    <Popover
      align="right"
      className="w-[210px] p-1"
      trigger={({ toggle, open }) => (
        <IconButton icon={MoreHorizontal} label="会话操作" onClick={toggle} active={open} size={15} />
      )}
    >
      {(close) => (
        <>
          {ext.hasPanel("sidechat") && (
            <MenuItem
              icon={MessagesSquare}
              label="侧边提问 (/side)"
              onClick={() => {
                close();
                wb.openSideChat();
              }}
            />
          )}
          <MenuItem
            icon={Sparkles}
            label="AI 重新生成标题"
            onClick={() => {
              close();
              onRegenerateTitle();
            }}
          />
          <MenuItem
            icon={Pencil}
            label="重命名"
            onClick={() => {
              close();
              window.dispatchEvent(new Event("studio-rename"));
            }}
          />
          <MenuItem
            icon={Trash2}
            label="删除会话"
            danger
            iconClass="text-red-500"
            onClick={async () => {
              close();
              await onDelete();
            }}
          />
        </>
      )}
    </Popover>
  );
}

/** 顶栏右侧：极简核心按钮 + 扩展按需注入（零视觉噪音） */
function WorkbenchButtons() {
  const wb = useWorkbench();
  const ext = useExtensions();
  const toggleTerminal = useCallback(() => {
    if (wb.panelOpen && wb.tab === "terminal") wb.setPanelOpen(false);
    else wb.openTerminal();
  }, [wb]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.ctrlKey || e.metaKey;
      if (mod && e.key === "\\") {
        e.preventDefault();
        wb.setPanelOpen(!wb.panelOpen);
      } else if (mod && e.key === "`") {
        e.preventDefault();
        toggleTerminal();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [wb, toggleTerminal]);

  const on = (t: string) => wb.panelOpen && wb.tab === t;
  const hasWork = Boolean(wb.workspace || wb.conversationId);
  return (
    <>
      {ext.hasHeaderAction("hypotheses") && (
        <IconButton
          icon={FlaskConical}
          label="科研假设账本"
          onClick={() => (on("hypotheses") ? wb.setPanelOpen(false) : wb.openHypotheses())}
          active={on("hypotheses")}
          size={16}
        />
      )}
      {hasWork && (
        <IconButton icon={FileDiff} label="改动" onClick={() => (on("changes") ? wb.setPanelOpen(false) : wb.openChanges())} active={on("changes")} size={16} />
      )}
      <IconButton icon={SquareTerminal} label="终端" kbd={modKbd("`")} onClick={toggleTerminal} active={on("terminal")} size={16} />
      <IconButton
        icon={wb.panelOpen ? PanelRightClose : PanelRight}
        label={wb.panelOpen ? "关闭工作台" : "打开工作台"}
        kbd={modKbd("\\")}
        onClick={() => wb.setPanelOpen(!wb.panelOpen)}
        active={wb.panelOpen}
        size={16}
        tipAlign="right"
      />
    </>
  );
}

/** 右侧面板关闭时，把桌面窗口控制键留在主栏最右上角；右侧面板打开时由 RightPanel 承接 */
function MainWindowControls() {
  const wb = useWorkbench();
  if (wb.panelOpen) return null;
  return <WindowControls />;
}

/** 右侧面板首次打开前不加载其代码，打开过一次后保留挂载以便平滑滑入/滑出并保留终端与浏览器状态 */
function RightPanelHost() {
  const wb = useWorkbench();
  const [everOpened, setEverOpened] = useState(() => wb.panelOpen);
  useEffect(() => {
    if (wb.panelOpen) setEverOpened(true);
  }, [wb.panelOpen]);
  if (!everOpened) return null;
  return (
    <Suspense fallback={null}>
      <RightPanel />
    </Suspense>
  );
}

/** 命令面板（放在工作台内部，才能操作右侧面板） */
function PaletteHost(p: {
  open: boolean;
  onClose: () => void;
  conversations: Conversation[];
  onSelect: (id: string) => void;
  newChat: () => void;
  browse: () => void;
  worktree?: () => void;
  workspace: Workspace | null;
  conversationId: string | null;
  projectConfig: ProjectConfig | null;
  onToast: (msg: string) => void;
  config: RunConfig;
  setConfig: (c: RunConfig) => void;
  modes: ModeSpec[];
  sidebarOpen: boolean;
  toggleSidebar: (open: boolean) => void;
  changeTheme: (t: ThemePref) => void;
  openGateway: (tab?: GatewayTab) => void;
}) {
  const wb = useWorkbench();
  const ext = useExtensions();
  const actions = useMemo<PaletteAction[]>(
    () => [
      { id: "new", label: "新聊天", icon: SquarePen, keys: modKeys("⇧", "O"), run: p.newChat },
      { id: "open", label: "打开项目文件夹…", icon: FolderOpen, run: p.browse },
      ...(p.worktree ? [{ id: "worktree", label: "新建隔离 Worktree 会话…", icon: GitBranch, run: p.worktree }] : []),
      ...(p.workspace && p.projectConfig?.scripts?.length
        ? p.projectConfig.scripts.map((s) => ({
            id: `project-script-${s.id}`,
            label: `项目脚本：${s.name}`,
            icon: Play,
            run: () => {
              if (!p.workspace) return;
              void api
                .runWorkspaceScript(p.workspace.id, s.id, p.conversationId)
                .then((res) => {
                  wb.attachTerminalStream(res.terminal_id, s.command);
                  if (res.auto_open_preview && res.preview_url) {
                    window.setTimeout(() => wb.openBrowser(res.preview_url!), 1200);
                  }
                })
                .catch((e) => p.onToast(e instanceof Error ? e.message : String(e)));
            },
          }))
        : []),
      { id: "settings-extensions", label: "扩展插件（安装 / 启停官方与自定义扩展）", icon: Puzzle, run: () => p.openGateway("extensions") },
      { id: "settings-engines", label: "设置：执行引擎（Claude Code / Codex / ACP）", icon: Cpu, run: () => p.openGateway("engines") },
      ...(ext.hasSettingsTab("remote") ? [{ id: "settings-remote", label: "设置：局域网 / Tailscale 远程访问", icon: Wifi, run: () => p.openGateway("remote") }] : []),
      ...(ext.hasSettingsTab("sync") ? [{ id: "settings-sync", label: "设置：Vault 多端同步与快照", icon: FolderSync, run: () => p.openGateway("sync") }] : []),
      { id: "settings", label: "打开设置中心", icon: Settings2, keys: modKeys(","), run: () => p.openGateway() },
      { id: "settings-models", label: "设置：模型源（直连 API / 社区插件）", icon: Server, run: () => p.openGateway("models:api") },
      { id: "settings-budget", label: "设置：周期预算与实时用量", icon: Wallet, run: () => p.openGateway("budget") },
      ...p.modes
        .filter((m) => m.id !== p.config.mode)
        .map((m) => ({
          id: `mode-${m.id}`,
          label: `切换到${m.name}模式`,
          icon: modeIcon(m.icon),
          run: () => p.setConfig({ ...p.config, ...switchModePatch(p.config, m) }),
        })),
      ...(ext.hasPanel("sidechat") ? [{ id: "sidechat", label: "打开侧边提问 (/side)", icon: MessagesSquare, run: () => wb.openSideChat() }] : []),
      ...(ext.hasPanel("hypotheses") ? [{ id: "hypotheses", label: "打开科研假设账本", icon: FlaskConical, run: () => wb.openHypotheses() }] : []),
      { id: "changes", label: "查看改动", icon: FileDiff, run: () => wb.openChanges() },
      { id: "terminal", label: "打开终端", icon: SquareTerminal, keys: modKeys("`"), run: () => wb.openTerminal() },
      { id: "browser", label: "打开内置浏览器", icon: Globe, run: () => { wb.setTab("browser"); wb.setPanelOpen(true); } },
      { id: "panel", label: wb.panelOpen ? "关闭右侧面板" : "打开右侧面板", icon: PanelRight, keys: modKeys("\\"), run: () => wb.setPanelOpen(!wb.panelOpen) },
      { id: "sidebar", label: p.sidebarOpen ? "收起侧栏" : "展开侧栏", icon: PanelLeft, keys: modKeys("B"), run: () => p.toggleSidebar(!p.sidebarOpen) },
      { id: "light", label: "外观：浅色", icon: Sun, run: () => p.changeTheme("light") },
      { id: "dark", label: "外观：深色", icon: Moon, run: () => p.changeTheme("dark") },
      { id: "system", label: "外观：跟随系统", icon: Monitor, run: () => p.changeTheme("system") },
    ],
    [p, wb, ext],
  );
  return (
    <Suspense fallback={null}>
      <CommandPalette open={p.open} onClose={p.onClose} actions={actions} conversations={p.conversations} onSelect={p.onSelect} />
    </Suspense>
  );
}

