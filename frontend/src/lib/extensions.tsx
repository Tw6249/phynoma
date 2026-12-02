/**
 * Obsidian 式扩展插件上下文：所有可选UI槽位（模式、顶栏按钮、右侧面板 Tab、Composer 控件、设置页）
 * 均由这里实时驱动；关闭或卸载插件后界面立即零残留。
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api } from "./api";
import type { ExtensionItem, SampleExtensionItem } from "./types";

interface ExtensionsApi {
  extensions: ExtensionItem[];
  samples: SampleExtensionItem[];
  extDir: string;
  loading: boolean;
  enabledIds: Set<string>;
  isEnabled: (id: string) => boolean;
  hasPanel: (panelId: string) => boolean;
  hasHeaderAction: (actionId: string) => boolean;
  hasWidget: (widgetId: string) => boolean;
  hasSlash: (cmd: string) => boolean;
  hasSettingsTab: (tabId: string) => boolean;
  refresh: () => Promise<void>;
  toggle: (id: string, enabled: boolean) => Promise<void>;
  install: (body: { path?: string; sample_id?: string; manifest?: Record<string, unknown> }) => Promise<ExtensionItem>;
  uninstall: (id: string) => Promise<void>;
}

const DEFAULT_ENABLED = new Set(["side-chat", "autonomous-goal", "remote-sync"]);

const ExtensionsCtx = createContext<ExtensionsApi | null>(null);

export function ExtensionsProvider({
  onModesChanged,
  children,
}: {
  onModesChanged?: () => void;
  children: ReactNode;
}) {
  const [extensions, setExtensions] = useState<ExtensionItem[]>([]);
  const [samples, setSamples] = useState<SampleExtensionItem[]>([]);
  const [extDir, setExtDir] = useState("");
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    try {
      const res = await api.extensions();
      setExtensions(res.extensions);
      setSamples(res.samples);
      setExtDir(res.ext_dir);
    } catch {
      /* 后端暂不可用时保持已有状态 */
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const toggle = useCallback(
    async (id: string, enabled: boolean) => {
      const res = await api.toggleExtension(id, enabled);
      setExtensions(res.extensions);
      onModesChanged?.();
    },
    [onModesChanged],
  );

  const install = useCallback(
    async (body: { path?: string; sample_id?: string; manifest?: Record<string, unknown> }) => {
      const res = await api.installExtension(body);
      setExtensions(res.extensions);
      setSamples(res.samples);
      onModesChanged?.();
      return res.extension;
    },
    [onModesChanged],
  );

  const uninstall = useCallback(
    async (id: string) => {
      const res = await api.uninstallExtension(id);
      setExtensions(res.extensions);
      setSamples(res.samples);
      onModesChanged?.();
    },
    [onModesChanged],
  );

  const value = useMemo<ExtensionsApi>(() => {
    const activeExts = extensions.filter((e) => e.enabled);
    const enabledIds =
      extensions.length > 0 ? new Set(activeExts.map((e) => e.id)) : DEFAULT_ENABLED;

    const panels = new Set<string>();
    const headerActions = new Set<string>();
    const widgets = new Set<string>();
    const slashes = new Set<string>();
    const settingsTabs = new Set<string>();

    if (extensions.length === 0) {
      // 首次加载完成前的保守默认（与官方默认启停完全一致：协作与科研默认关闭，底座极致干净）
      panels.add("sidechat");
      slashes.add("/side");
      slashes.add("/btw");
      slashes.add("/goal");
      widgets.add("goal_bar");
      settingsTabs.add("remote");
      settingsTabs.add("sync");
    } else {
      for (const e of activeExts) {
        for (const p of e.contributes.panels) panels.add(p);
        for (const h of e.contributes.header_actions) headerActions.add(h);
        for (const w of e.contributes.composer_widgets) widgets.add(w);
        for (const s of e.contributes.slash_commands) slashes.add(s);
        for (const t of e.contributes.settings_tabs) settingsTabs.add(t);
      }
    }

    return {
      extensions,
      samples,
      extDir,
      loading,
      enabledIds,
      isEnabled: (id) => enabledIds.has(id),
      hasPanel: (id) => panels.has(id),
      hasHeaderAction: (id) => headerActions.has(id),
      hasWidget: (id) => widgets.has(id),
      hasSlash: (cmd) => slashes.has(cmd),
      hasSettingsTab: (id) => settingsTabs.has(id),
      refresh,
      toggle,
      install,
      uninstall,
    };
  }, [extensions, samples, extDir, loading, refresh, toggle, install, uninstall]);

  return <ExtensionsCtx.Provider value={value}>{children}</ExtensionsCtx.Provider>;
}

export function useExtensions(): ExtensionsApi {
  const ctx = useContext(ExtensionsCtx);
  if (!ctx) throw new Error("useExtensions must be used within ExtensionsProvider");
  return ctx;
}
