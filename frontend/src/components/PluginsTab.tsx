import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle, BarChart3, Check, CheckCircle2, ChevronDown, ChevronUp, Copy,
  Download, ExternalLink, FolderSync, KeyRound, Loader2, LogIn, LogOut,
  MoreHorizontal, PackagePlus, Plus, Power, Puzzle, RefreshCw, Terminal, Trash2, Upload, X,
} from "lucide-react";
import { api } from "../lib/api";
import {
  extractWindowReset, formatPct, formatResetInfo, groupUsageWindows,
  localizeWindowName, parseWindowPercent, pctBarClass, pctTextClass,
} from "../lib/quota";
import type {
  GatewayProtocol, GatewayState, PluginAuthStartResult, PluginProviderInfo,
  PluginsState, PluginStatusItem, PluginUsageResult, PluginUsageWindow,
} from "../lib/types";
import { Badge, Button, cn, Collapse, MenuItem, MenuLabel, MenuSeparator, Popover, Switch } from "./ui";
import { useDialog } from "./DialogProvider";

const PROTO_LABEL: Record<GatewayProtocol, string> = {
  chat: "OpenAI Chat",
  responses: "OpenAI Responses",
  anthropic: "Anthropic",
  gemini: "Google Gemini",
};

const INPUT_CLS =
  "h-8 w-full rounded-lg border border-line bg-bg px-2.5 text-[13px] text-fg transition-colors focus:border-accent placeholder:text-subtle";

function pkgNameFromSpec(spec: string): string {
  const s = spec.trim();
  if (!s) return "";
  if (s.startsWith("@")) {
    const slash = s.indexOf("/");
    if (slash < 0) return s;
    const at = s.indexOf("@", slash + 1);
    return at > 0 ? s.slice(0, at) : s;
  }
  const at = s.indexOf("@");
  return at > 0 ? s.slice(0, at) : s;
}

function shortPkgName(pkgName: string): string {
  const idx = pkgName.lastIndexOf("/");
  return idx >= 0 ? pkgName.slice(idx + 1) : pkgName;
}

function friendlyPkgLabel(pkgName: string): string {
  const short = shortPkgName(pkgName);
  return short.replace(/^opencode-/, "").replace(/-auth$/, "") || short;
}

export function PluginsTab({
  pluginsState,
  loading,
  embedded = false,
  onPluginsState,
  onGatewayState,
  onRefresh,
  onToast,
}: {
  pluginsState: PluginsState | null;
  loading: boolean;
  embedded?: boolean;
  onPluginsState: (next: PluginsState) => void;
  onGatewayState: (next: GatewayState, msg?: string) => void;
  onRefresh: () => void;
  onToast: (msg: string) => void;
}) {
  const dlg = useDialog();
  const [installSpec, setInstallSpec] = useState("");
  const [installingSpec, setInstallingSpec] = useState<string | null>(null);
  const [syncingMagpie, setSyncingMagpie] = useState(false);
  const [copyMagpieAuth, setCopyMagpieAuth] = useState(true);
  const [reloading, setReloading] = useState(false);
  const [busyPlugin, setBusyPlugin] = useState<string | null>(null);
  const [installOpen, setInstallOpen] = useState(false);
  const [inactiveOpen, setInactiveOpen] = useState<boolean | null>(null);

  const installedPkgs = useMemo(() => {
    const set = new Set<string>();
    for (const pl of pluginsState?.plugins ?? []) {
      if (pl.pkg_name) set.add(pl.pkg_name);
      if (pl.spec) set.add(pkgNameFromSpec(pl.spec));
    }
    return set;
  }, [pluginsState]);

  const pluginByPkg = useMemo(() => {
    const map = new Map<string, PluginStatusItem>();
    for (const pl of pluginsState?.plugins ?? []) {
      map.set(pl.pkg_name, pl);
    }
    return map;
  }, [pluginsState]);

  const updateProviderInState = useCallback(
    (updated: PluginProviderInfo) => {
      if (!pluginsState) return;
      const exists = pluginsState.providers.some((p) => p.id === updated.id);
      const nextProviders = exists
        ? pluginsState.providers.map((p) => (p.id === updated.id ? updated : p))
        : [...pluginsState.providers, updated];
      onPluginsState({ ...pluginsState, providers: nextProviders });
    },
    [pluginsState, onPluginsState],
  );

  const handleInstall = async (specRaw: string) => {
    const spec = specRaw.trim();
    if (!spec) {
      onToast("请先输入 npm 插件包名或本地路径");
      return;
    }
    setInstallingSpec(spec);
    try {
      const res = await api.gatewayPluginInstall(spec);
      onPluginsState(res.plugins_state);
      onGatewayState(res.gateway_state, `已安装插件 ${pkgNameFromSpec(spec)}`);
      if (specRaw === installSpec) setInstallSpec("");
    } catch (e) {
      onToast(e instanceof Error ? e.message : String(e));
    } finally {
      setInstallingSpec(null);
    }
  };

  const handleSyncMagpie = async () => {
    setSyncingMagpie(true);
    try {
      const res = await api.gatewayPluginSyncMagpie(copyMagpieAuth);
      onPluginsState(res.plugins_state);
      const count = res.synced_providers.length;
      const authCount = res.plugins_state.auth_copied?.length ?? 0;
      const msg =
        count > 0
          ? `已原生同步 ${count} 个插件供应商${authCount > 0 ? `（含 ${authCount} 份登录态）` : ""}，可完全脱离 Magpie 运行`
          : "已同步本机 Magpie 插件目录";
      onGatewayState(res.gateway_state, msg);
    } catch (e) {
      onToast(e instanceof Error ? e.message : String(e));
    } finally {
      setSyncingMagpie(false);
    }
  };

  const handleReload = async () => {
    if (!pluginsState?.running) {
      onRefresh();
      return;
    }
    setReloading(true);
    try {
      const res = await api.gatewayPluginReload(true);
      onPluginsState(res.plugins_state);
      onGatewayState(res.gateway_state, "已重载全部插件并刷新模型目录");
    } catch (e) {
      onToast(e instanceof Error ? e.message : String(e));
    } finally {
      setReloading(false);
    }
  };

  const handleTogglePlugin = async (name: string, enabled: boolean) => {
    setBusyPlugin(name);
    try {
      const res = await api.gatewayPluginToggle(name, enabled);
      onPluginsState(res.plugins_state);
      onGatewayState(res.gateway_state, `${shortPkgName(name)} 已${enabled ? "启用" : "停用"}`);
    } catch (e) {
      onToast(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyPlugin(null);
    }
  };

  const handleUninstallPlugin = async (name: string, label?: string) => {
    const ok = await dlg.confirm({
      title: `卸载插件「${label || shortPkgName(name)}」？`,
      description: "卸载后会移除该插件托管的模型供应商，引用它的路由组成员将无法继续调度该插件。",
      confirmLabel: "确认卸载",
      danger: true,
    });
    if (!ok) return;
    setBusyPlugin(name);
    try {
      const res = await api.gatewayPluginUninstall(name);
      onPluginsState(res.plugins_state);
      onGatewayState(res.gateway_state, `已卸载插件 ${label || shortPkgName(name)}`);
    } catch (e) {
      onToast(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyPlugin(null);
    }
  };

  if (!pluginsState && loading) {
    return (
      <div className="flex h-48 items-center justify-center gap-2 text-muted">
        <Loader2 size={16} className="animate-spin" />
        正在加载插件宿主状态…
      </div>
    );
  }

  const localMagpie = pluginsState?.local_magpie;
  const localPlugins = localMagpie?.plugins ?? [];
  const pendingLocalCount = localPlugins.filter((item) => !installedPkgs.has(item.pkgName)).length;
  const providers = pluginsState?.providers ?? [];
  const signedInCount = providers.filter((p) => p.account?.signed_in).length;
  const otherPlugins = (pluginsState?.plugins ?? []).filter(
    (pl) => !pl.enabled || Boolean(pl.error) || pl.providers.length === 0,
  );
  const nodeReady = pluginsState?.node_available !== false;
  const hasAnyError = otherPlugins.some((pl) => Boolean(pl.error));
  const showInstallPanel = installOpen || (providers.length === 0 && otherPlugins.length === 0);
  const showInactiveList = inactiveOpen ?? hasAnyError;

  return (
    <div className="space-y-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          {!embedded && <h3 className="text-[14.5px] font-semibold">社区插件宿主（OpenCode / Magpie）</h3>}
          <span className="inline-flex items-center gap-1.5 text-[12px] text-muted">
            <span
              className={cn(
                "h-2 w-2 rounded-full",
                pluginsState?.running ? "bg-emerald-500" : nodeReady ? "bg-subtle" : "bg-amber-500",
              )}
            />
            <span>
              {pluginsState?.running ? "插件宿主运行中" : nodeReady ? "插件宿主按需启动" : "缺少 Node.js"}
            </span>
            {providers.length > 0 && (
              <span className="text-subtle">
                · {signedInCount > 0 ? `${signedInCount} 个已登录` : "均未登录"}（共 {providers.length} 个插件）
              </span>
            )}
          </span>
        </div>
        <div className="flex items-center gap-1.5">
          {localMagpie?.found && nodeReady && pendingLocalCount === 0 && (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => void handleSyncMagpie()}
              disabled={syncingMagpie}
              title="重新从本机 Magpie 同步插件与登录态"
            >
              {syncingMagpie ? <Loader2 size={13} className="animate-spin" /> : <FolderSync size={13} />}
              同步 Magpie
            </Button>
          )}
          <Button
            variant="ghost"
            size="sm"
            onClick={() => void handleReload()}
            disabled={reloading || loading || !nodeReady}
            title={pluginsState?.running ? "重载全部已启用插件" : "刷新插件宿主状态"}
          >
            <RefreshCw size={13} className={cn((reloading || loading) && "animate-spin")} />
            {pluginsState?.running ? "重载" : "刷新"}
          </Button>
          <Button
            variant={showInstallPanel && providers.length > 0 ? "secondary" : providers.length === 0 ? "primary" : "outline"}
            size="sm"
            onClick={() => setInstallOpen((open) => !open)}
            disabled={!nodeReady}
          >
            {showInstallPanel && providers.length > 0 ? <X size={13} /> : <Plus size={13} />}
            {showInstallPanel && providers.length > 0 ? "收起安装" : "安装插件"}
          </Button>
        </div>
      </div>

      {!nodeReady && (
        <div className="flex items-start gap-2.5 rounded-xl border border-amber-500/35 bg-amber-500/[0.08] px-3.5 py-3 text-[12.5px] text-amber-800 dark:text-amber-200">
          <AlertTriangle size={16} className="mt-0.5 shrink-0" />
          <div>
            <div className="font-semibold">未检测到 Node.js 运行时</div>
            <div className="mt-0.5 opacity-90">
              {pluginsState?.error || "内置插件宿主需要 Node.js 18+ 才能运行社区插件，请安装 Node.js 或配置环境变量 STUDIO_NODE_BIN。"}
            </div>
          </div>
        </div>
      )}

      {localMagpie?.found && nodeReady && pendingLocalCount > 0 && (
        <div className="rounded-xl border border-accent/35 bg-accent/[0.05] px-4 py-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2 text-[13px] font-semibold text-fg">
                <FolderSync size={14.5} className="text-accent" />
                <span>发现本机 Magpie 有 {pendingLocalCount} 个待同步插件</span>
                {localMagpie.has_auth && (
                  <Badge className="bg-emerald-500/12 text-emerald-700 dark:text-emerald-300">含已保存登录态</Badge>
                )}
              </div>
              <p className="mt-0.5 text-[12px] text-subtle">
                离线复制本机 Magpie 插件与登录凭证到内置宿主，无需重新下载或扫码。
              </p>
            </div>
            <div className="flex shrink-0 items-center gap-3">
              {localMagpie.has_auth && (
                <label className="flex cursor-pointer select-none items-center gap-1.5 text-[11.5px] text-muted">
                  <input
                    type="checkbox"
                    checked={copyMagpieAuth}
                    onChange={(e) => setCopyMagpieAuth(e.target.checked)}
                  />
                  同步登录态
                </label>
              )}
              <Button variant="primary" size="sm" onClick={() => void handleSyncMagpie()} disabled={syncingMagpie}>
                {syncingMagpie ? <Loader2 size={13} className="animate-spin" /> : <FolderSync size={13} />}
                {syncingMagpie ? "同步中…" : "一键同步"}
              </Button>
            </div>
          </div>
        </div>
      )}

      <Collapse open={showInstallPanel} unmountOnExit>
        <div className="space-y-3 rounded-xl border border-line bg-panel p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-[13px] font-semibold text-fg">
              <PackagePlus size={14.5} className="text-muted" />
              <span>安装社区插件</span>
            </div>
            <span className="text-[11.5px] text-subtle">支持 `@magpie-community/*` 与 OpenCode 1.x npm 包</span>
          </div>
          <div className="flex gap-2">
            <input
              value={installSpec}
              onChange={(e) => setInstallSpec(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && installSpec.trim() && !installingSpec) {
                  void handleInstall(installSpec);
                }
              }}
              placeholder="输入 npm 包名（如 @magpie-community/opencode-agy-cli-auth@latest）或本地目录 / .tgz 路径"
              disabled={!nodeReady || Boolean(installingSpec)}
              className={cn(INPUT_CLS, "flex-1 font-mono text-[12.5px]")}
            />
            <Button
              variant="primary"
              onClick={() => void handleInstall(installSpec)}
              disabled={!nodeReady || !installSpec.trim() || Boolean(installingSpec)}
            >
              {installingSpec && installingSpec === installSpec.trim() ? (
                <Loader2 size={13.5} className="animate-spin" />
              ) : (
                <Download size={13.5} />
              )}
              安装
            </Button>
          </div>

          {(pluginsState?.recommended?.length ?? 0) > 0 && (
            <div className="space-y-1.5 pt-0.5">
              <div className="text-[11.5px] font-medium text-subtle">常用推荐插件</div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                {pluginsState!.recommended.map((rec) => {
                  const pkg = pkgNameFromSpec(rec.spec);
                  const installed = installedPkgs.has(pkg);
                  const installing = installingSpec === rec.spec;
                  return (
                    <div
                      key={rec.id}
                      className="flex items-center justify-between gap-2.5 rounded-lg border border-line/80 bg-soft/35 px-3 py-2"
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5">
                          <span className="truncate text-[12.5px] font-medium text-fg">{rec.name}</span>
                          <span className="font-mono text-[10.5px] text-subtle">{rec.id}</span>
                        </div>
                        <div className="mt-0.5 truncate text-[11.5px] text-subtle" title={rec.description}>
                          {rec.description}
                        </div>
                      </div>
                      {installed ? (
                        <span className="inline-flex shrink-0 items-center gap-1 text-[11.5px] text-emerald-600 dark:text-emerald-400">
                          <Check size={12} />
                          已安装
                        </span>
                      ) : (
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={!nodeReady || Boolean(installingSpec)}
                          onClick={() => void handleInstall(rec.spec)}
                        >
                          {installing ? <Loader2 size={12} className="animate-spin" /> : "安装"}
                        </Button>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      </Collapse>

      {providers.length === 0 && otherPlugins.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-line bg-soft/25 px-6 py-10 text-center">
          <Puzzle size={28} className="text-subtle" />
          <div className="mt-3 text-[14px] font-medium text-fg">尚未安装任何内置插件</div>
          <p className="mt-1 max-w-md text-[12.5px] text-subtle">
            {localMagpie?.found
              ? "点击上方「一键同步」，几秒内即可把本机的 OAuth / CLI 插件与登录态原生迁移过来。"
              : "你可以从上方常用插件一键安装，或输入任意兼容 OpenCode 1.x / Magpie 协议的 npm 插件包名。"}
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {providers.map((prov) => (
            <PluginProviderCard
              key={prov.id}
              provider={prov}
              pluginStatus={pluginByPkg.get(prov.pkg_name)}
              busy={busyPlugin === prov.pkg_name}
              onProviderUpdated={updateProviderInState}
              onGatewayState={onGatewayState}
              onTogglePlugin={(enabled) => void handleTogglePlugin(prov.pkg_name, enabled)}
              onUninstallPlugin={() => void handleUninstallPlugin(prov.pkg_name, prov.name)}
              onToast={onToast}
            />
          ))}
        </div>
      )}

      {otherPlugins.length > 0 && (
        <div className="overflow-hidden rounded-xl border border-line/80 bg-soft/25">
          <button
            type="button"
            onClick={() => setInactiveOpen(!showInactiveList)}
            className="flex w-full items-center justify-between gap-3 px-3.5 py-2.5 text-left transition-colors hover:bg-hover/60"
          >
            <div className="flex min-w-0 flex-1 items-center gap-2">
              <span className="shrink-0 text-[12px] font-medium text-muted">
                {hasAnyError ? "已停用或异常的插件" : "已停用的插件"}（{otherPlugins.length}）
              </span>
              {!showInactiveList && (
                <span className="truncate font-mono text-[11.5px] text-subtle">
                  {otherPlugins.map((pl) => friendlyPkgLabel(pl.pkg_name || pl.spec)).join(" · ")}
                </span>
              )}
            </div>
            <span className="inline-flex shrink-0 items-center gap-0.5 text-[11.5px] text-subtle">
              {showInactiveList ? (
                <>
                  收起 <ChevronUp size={13} />
                </>
              ) : (
                <>
                  展开 <ChevronDown size={13} />
                </>
              )}
            </span>
          </button>
          <Collapse open={showInactiveList}>
            <div className="divide-y divide-line/60 border-t border-line/60">
              {otherPlugins.map((pl) => (
                <div key={pl.pkg_name || pl.spec} className="px-3.5 py-2.5">
                  <div className="flex items-center justify-between gap-3">
                    <div className="flex min-w-0 flex-1 items-center gap-2">
                      <span className={cn("h-1.5 w-1.5 shrink-0 rounded-full", pl.error ? "bg-red-500" : "bg-subtle/70")} />
                      <span className="truncate font-mono text-[12.5px] text-fg" title={pl.pkg_name || pl.spec}>
                        {shortPkgName(pl.pkg_name || pl.spec)}
                      </span>
                      {pl.version && <span className="shrink-0 text-[11px] text-subtle">v{pl.version}</span>}
                      {pl.error && (
                        <Badge className="shrink-0 bg-red-500/12 text-red-600 dark:text-red-400">加载失败</Badge>
                      )}
                    </div>
                    <div className="flex shrink-0 items-center gap-1">
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={busyPlugin === pl.pkg_name}
                        onClick={() => void handleTogglePlugin(pl.pkg_name, !pl.enabled)}
                      >
                        {busyPlugin === pl.pkg_name ? <Loader2 size={12} className="animate-spin" /> : <Power size={12} />}
                        {pl.enabled ? "停用" : "启用"}
                      </Button>
                      <button
                        type="button"
                        title="卸载插件"
                        disabled={busyPlugin === pl.pkg_name}
                        onClick={() => void handleUninstallPlugin(pl.pkg_name)}
                        className="flex h-7 w-7 items-center justify-center rounded-lg text-subtle hover:bg-hover hover:text-red-500 disabled:opacity-40"
                      >
                        <Trash2 size={13.5} />
                      </button>
                    </div>
                  </div>
                  {pl.error && (
                    <div className="mt-1.5 rounded-lg border border-red-500/25 bg-red-500/[0.06] px-2.5 py-1.5 font-mono text-[11.5px] text-red-600 dark:text-red-400">
                      {pl.error}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </Collapse>
        </div>
      )}
    </div>
  );
}

function PluginProviderCard({
  provider,
  pluginStatus,
  busy,
  onProviderUpdated,
  onGatewayState,
  onTogglePlugin,
  onUninstallPlugin,
  onToast,
}: {
  provider: PluginProviderInfo;
  pluginStatus?: PluginStatusItem;
  busy: boolean;
  onProviderUpdated: (p: PluginProviderInfo) => void;
  onGatewayState: (s: GatewayState, msg?: string) => void;
  onTogglePlugin: (enabled: boolean) => void;
  onUninstallPlugin: () => void;
  onToast: (msg: string) => void;
}) {
  const dlg = useDialog();
  const [authOpen, setAuthOpen] = useState(false);
  const [refreshingModels, setRefreshingModels] = useState(false);
  const [installingCli, setInstallingCli] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const [savingOptKey, setSavingOptKey] = useState<string | null>(null);
  const [usageOpen, setUsageOpen] = useState(false);
  const [usageLoading, setUsageLoading] = useState(false);
  const [usageData, setUsageData] = useState<PluginUsageResult | null>(null);
  const [usageErr, setUsageErr] = useState<string | null>(null);
  const [modelsExpanded, setModelsExpanded] = useState(false);

  const handleRefreshModels = async () => {
    setRefreshingModels(true);
    try {
      const res = await api.gatewayPluginRefreshModels(provider.id);
      if (res.provider) onProviderUpdated(res.provider);
      onGatewayState(
        res.gateway_state,
        `已刷新「${provider.name}」模型目录（${res.provider?.models.length ?? provider.models.length} 个模型）`,
      );
    } catch (e) {
      onToast(e instanceof Error ? e.message : String(e));
    } finally {
      setRefreshingModels(false);
    }
  };

  const handleCliInstall = async () => {
    setInstallingCli(true);
    try {
      const res = await api.gatewayPluginCliInstall(provider.id);
      if (res.provider) onProviderUpdated(res.provider);
      onGatewayState(res.gateway_state, `已安装 ${provider.cli?.name || "CLI"}`);
    } catch (e) {
      onToast(e instanceof Error ? e.message : String(e));
    } finally {
      setInstallingCli(false);
    }
  };

  const handleLogout = async () => {
    const ok = await dlg.confirm({
      title: `退出「${provider.name}」当前账号？`,
      description: "将清除该插件保存在 Phynoma 内的登录凭证，可随时重新授权登录。",
      confirmLabel: "退出登录",
      danger: true,
    });
    if (!ok) return;
    setLoggingOut(true);
    try {
      const res = await api.gatewayPluginAuthLogout(provider.id);
      if (res.provider) onProviderUpdated(res.provider);
      setUsageData(null);
      setUsageOpen(false);
      onGatewayState(res.gateway_state, `已退出「${provider.name}」登录`);
    } catch (e) {
      onToast(e instanceof Error ? e.message : String(e));
    } finally {
      setLoggingOut(false);
    }
  };

  const handleOptionChange = async (key: string, value: boolean) => {
    setSavingOptKey(key);
    try {
      const res = await api.gatewayPluginSetOptions(provider.id, { [key]: value });
      if (res.provider) onProviderUpdated(res.provider);
      else {
        onProviderUpdated({
          ...provider,
          options: provider.options.map((o) => (o.key === key ? { ...o, value } : o)),
        });
      }
    } catch (e) {
      onToast(e instanceof Error ? e.message : String(e));
    } finally {
      setSavingOptKey(null);
    }
  };

  const handleFetchUsage = async () => {
    setUsageOpen(true);
    setUsageLoading(true);
    setUsageErr(null);
    try {
      const res = await api.gatewayPluginUsage(provider.id, true);
      if (res.error) setUsageErr(res.error);
      else setUsageData(res);
    } catch (e) {
      setUsageErr(e instanceof Error ? e.message : String(e));
    } finally {
      setUsageLoading(false);
    }
  };

  const handleToggleUsage = () => {
    if (usageOpen) {
      setUsageOpen(false);
      return;
    }
    if (usageData && !usageErr) {
      setUsageOpen(true);
      return;
    }
    void handleFetchUsage();
  };

  const canAuth = provider.methods.length > 0 || provider.can_import;
  const modelPreview = provider.models.slice(0, 3).join(" · ");

  return (
    <div className="rounded-xl border border-line bg-panel p-4 transition-colors">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span
              className={cn(
                "h-2 w-2 shrink-0 rounded-full",
                provider.account.signed_in ? "bg-emerald-500" : "bg-amber-500",
              )}
            />
            <span className="truncate text-[14px] font-semibold text-fg" title={provider.name}>
              {provider.name}
            </span>
            <span className="shrink-0 rounded bg-soft px-1.5 py-0.5 font-mono text-[11px] text-subtle">
              {provider.id}
            </span>
          </div>

          <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 pl-4 text-[12px] text-subtle">
            {provider.account.signed_in ? (
              <span className="inline-flex min-w-0 items-center gap-1 text-emerald-700 dark:text-emerald-400">
                <CheckCircle2 size={12} className="shrink-0" />
                <span className="truncate">{provider.account.label || "已登录"}</span>
              </span>
            ) : (
              <span className="text-amber-600 dark:text-amber-400">未登录</span>
            )}
            <span className="opacity-45">·</span>
            <span>{PROTO_LABEL[provider.protocol] || provider.protocol}</span>
            {provider.version && (
              <>
                <span className="opacity-45">·</span>
                <span className="font-mono text-[11.5px]">v{provider.version}</span>
              </>
            )}
            {provider.cli && (
              <>
                <span className="opacity-45">·</span>
                {provider.cli.installed ? (
                  <span className="inline-flex items-center gap-1 text-sky-600 dark:text-sky-400">
                    <Terminal size={11.5} />
                    {provider.cli.name} 已就绪
                  </span>
                ) : provider.cli.can_install ? (
                  <button
                    type="button"
                    disabled={installingCli}
                    onClick={() => void handleCliInstall()}
                    className="inline-flex items-center gap-1 rounded-md border border-amber-500/35 bg-amber-500/10 px-1.5 py-0.5 text-[11px] font-medium text-amber-700 hover:bg-amber-500/20 dark:text-amber-300"
                  >
                    {installingCli ? <Loader2 size={10.5} className="animate-spin" /> : <Download size={10.5} />}
                    安装 {provider.cli.name}
                  </button>
                ) : (
                  <span
                    title={provider.cli.manual || `请先安装 ${provider.cli.name}`}
                    className="inline-flex items-center gap-1 text-amber-600 dark:text-amber-400"
                  >
                    <Terminal size={11.5} />
                    缺少 {provider.cli.name}
                  </span>
                )}
              </>
            )}
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          {provider.has_usage && provider.account.signed_in && (
            <Button
              variant={usageOpen ? "secondary" : "outline"}
              size="sm"
              onClick={handleToggleUsage}
              disabled={usageLoading && !usageOpen}
              title="查看当前订阅配额"
            >
              {usageLoading ? <Loader2 size={13} className="animate-spin" /> : <BarChart3 size={13} />}
              额度
            </Button>
          )}
          {canAuth && (
            <Button
              variant={provider.account.signed_in ? "ghost" : "primary"}
              size="sm"
              onClick={() => setAuthOpen((open) => !open)}
            >
              <LogIn size={13} />
              {authOpen ? "收起" : provider.account.signed_in ? "切换账号" : "登录授权"}
            </Button>
          )}
          <Popover
            align="right"
            className="w-56 p-1"
            trigger={({ open, toggle }) => (
              <button
                type="button"
                onClick={toggle}
                disabled={busy}
                title="更多操作"
                aria-label="更多操作"
                className={cn(
                  "flex h-7 w-7 items-center justify-center rounded-lg text-subtle transition-colors hover:bg-hover hover:text-fg disabled:opacity-40",
                  open && "bg-hover text-fg",
                )}
              >
                <MoreHorizontal size={15} />
              </button>
            )}
          >
            {(close) => (
              <div>
                <MenuLabel className="truncate font-mono normal-case text-[11px]">
                  {shortPkgName(provider.pkg_name)}
                  {pluginStatus?.source === "magpie-sync" ? " · Magpie" : ""}
                </MenuLabel>
                <MenuItem
                  icon={RefreshCw}
                  iconClass={cn(refreshingModels && "animate-spin")}
                  label="刷新模型列表"
                  disabled={refreshingModels}
                  onClick={() => {
                    close();
                    void handleRefreshModels();
                  }}
                />
                {provider.cli && !provider.cli.installed && provider.cli.can_install && (
                  <MenuItem
                    icon={Download}
                    label={`安装 ${provider.cli.name}`}
                    disabled={installingCli}
                    onClick={() => {
                      close();
                      void handleCliInstall();
                    }}
                  />
                )}
                <MenuSeparator />
                {provider.account.signed_in && (
                  <MenuItem
                    icon={LogOut}
                    label="退出当前账号"
                    disabled={loggingOut}
                    onClick={() => {
                      close();
                      void handleLogout();
                    }}
                  />
                )}
                <MenuItem
                  icon={Power}
                  label="停用插件"
                  disabled={busy}
                  onClick={() => {
                    close();
                    onTogglePlugin(false);
                  }}
                />
                <MenuItem
                  icon={Trash2}
                  iconClass="text-red-500"
                  label="卸载插件"
                  danger
                  disabled={busy}
                  onClick={() => {
                    close();
                    onUninstallPlugin();
                  }}
                />
              </div>
            )}
          </Popover>
        </div>
      </div>

      <Collapse open={authOpen} unmountOnExit>
        <div className="mt-3 rounded-xl border border-line bg-soft/45 p-3.5">
          <ProviderAuthPanel
            provider={provider}
            onSuccess={(updatedProv, gwState) => {
              if (updatedProv) onProviderUpdated(updatedProv);
              if (gwState) onGatewayState(gwState, `「${provider.name}」登录成功`);
              else onToast(`「${provider.name}」登录成功`);
              setAuthOpen(false);
            }}
            onClose={() => setAuthOpen(false)}
            onToast={onToast}
          />
        </div>
      </Collapse>

      <Collapse open={usageOpen} unmountOnExit>
        <PluginQuotaPanel
          loading={usageLoading}
          data={usageData}
          error={usageErr}
          onRefresh={() => void handleFetchUsage()}
          onClose={() => setUsageOpen(false)}
        />
      </Collapse>

      {provider.options.length > 0 && (
        <div className="mt-3 space-y-2 border-t border-line/70 pt-3">
          {provider.options.map((opt) => (
            <div key={opt.key} className="flex items-center justify-between gap-3">
              <div className="min-w-0 flex-1">
                <div className="text-[12.5px] font-medium text-fg">{opt.label || opt.key}</div>
                {opt.description && <div className="text-[11.5px] text-subtle">{opt.description}</div>}
              </div>
              <Switch
                checked={opt.value}
                disabled={savingOptKey === opt.key}
                label={opt.label || opt.key}
                onChange={(val) => void handleOptionChange(opt.key, val)}
              />
            </div>
          ))}
        </div>
      )}

      <div className="mt-3 border-t border-line/60 pt-2.5">
        {provider.models.length > 0 ? (
          <>
            <button
              type="button"
              onClick={() => setModelsExpanded((open) => !open)}
              className="flex w-full items-center justify-between gap-3 text-left text-[12px] text-subtle transition-colors hover:text-fg"
            >
              <div className="flex min-w-0 flex-1 items-center gap-2">
                <span className="shrink-0 font-medium text-muted">可用模型（{provider.models.length}）</span>
                {!modelsExpanded && (
                  <span className="truncate font-mono text-[11.5px] text-subtle">
                    {modelPreview}
                    {provider.models.length > 3 ? ` 等 ${provider.models.length} 个` : ""}
                  </span>
                )}
              </div>
              <span className="inline-flex shrink-0 items-center gap-0.5 text-[11.5px] text-subtle">
                {modelsExpanded ? (
                  <>
                    收起 <ChevronUp size={12.5} />
                  </>
                ) : (
                  <>
                    展开 <ChevronDown size={12.5} />
                  </>
                )}
              </span>
            </button>
            <Collapse open={modelsExpanded}>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {provider.models.map((modelId) => (
                  <span
                    key={modelId}
                    className="rounded-md bg-soft px-2 py-0.5 font-mono text-[11.5px] text-muted"
                  >
                    {provider.id}/{modelId}
                  </span>
                ))}
              </div>
            </Collapse>
          </>
        ) : (
          <div className="text-[12px] text-subtle">
            {provider.account.signed_in ? "可在右上角「⋯」点击刷新模型列表" : "完成登录后自动加载可用模型"}
          </div>
        )}
      </div>
    </div>
  );
}

function QuotaWindowRow({
  win,
  labelOverride,
}: {
  win: PluginUsageWindow;
  labelOverride?: string;
}) {
  const pct = parseWindowPercent(win);
  const { raw, isExpiry } = extractWindowReset(win);
  const resetInfo = formatResetInfo(raw, isExpiry);
  const label = labelOverride ?? localizeWindowName(win.label || win.name, win.span);

  return (
    <div className="space-y-1">
      <div className="flex items-baseline justify-between gap-2 text-[12px]">
        <span className="truncate text-muted">{label}</span>
        <div className="flex shrink-0 items-baseline gap-1.5 font-mono">
          {win.display && <span className="text-[11px] text-subtle">{win.display}</span>}
          {pct !== null ? (
            <span className={cn("text-[12px] font-semibold", pctTextClass(pct))}>{formatPct(pct)}</span>
          ) : !win.display ? (
            <span className="text-[11.5px] text-subtle">—</span>
          ) : null}
        </div>
      </div>
      {pct !== null && (
        <div className="h-1.5 overflow-hidden rounded-full bg-line/65">
          {pct > 0 && (
            <div
              className={cn("h-full rounded-full transition-[width] duration-300", pctBarClass(pct))}
              style={{ width: `${Math.min(100, Math.max(3, pct))}%` }}
            />
          )}
        </div>
      )}
      {resetInfo && (
        <div className="text-[11px] text-subtle" title={resetInfo.full}>
          {resetInfo.short}
        </div>
      )}
    </div>
  );
}

function PluginQuotaPanel({
  loading,
  data,
  error,
  onRefresh,
  onClose,
}: {
  loading: boolean;
  data: PluginUsageResult | null;
  error: string | null;
  onRefresh: () => void;
  onClose: () => void;
}) {
  const [modelsOpen, setModelsOpen] = useState(false);
  const grouped = useMemo(() => groupUsageWindows(data?.windows), [data?.windows]);
  const topPct = useMemo(() => {
    if (!data) return null;
    if (typeof data.used_percent === "number") return data.used_percent;
    if (typeof data.used === "number") return data.used;
    return null;
  }, [data]);
  const hasWindows = grouped.pools.length > 0 || grouped.standalone.length > 0;

  return (
    <div className="mt-3 rounded-xl border border-line/80 bg-soft/45 p-3.5 text-[12px]">
      <div className="flex items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[12.5px] font-semibold text-fg">订阅配额</span>
          {data?.plan && <Badge>{data.plan}</Badge>}
          {data?.balance && (
            <Badge className="bg-emerald-500/12 font-mono text-emerald-700 dark:text-emerald-300">
              余额 {data.balance}
            </Badge>
          )}
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={onRefresh}
            disabled={loading}
            title="刷新配额"
            aria-label="刷新配额"
            className="flex h-6 w-6 items-center justify-center rounded-md text-subtle transition-colors hover:bg-hover hover:text-fg disabled:opacity-40"
          >
            <RefreshCw size={12.5} className={cn(loading && "animate-spin")} />
          </button>
          <button
            type="button"
            onClick={onClose}
            title="收起配额"
            aria-label="收起配额"
            className="flex h-6 w-6 items-center justify-center rounded-md text-subtle transition-colors hover:bg-hover hover:text-fg"
          >
            <X size={13} />
          </button>
        </div>
      </div>

      {loading && !data && !error ? (
        <div className="mt-3 flex items-center gap-2 text-subtle">
          <Loader2 size={13.5} className="animate-spin" />
          正在读取订阅配额…
        </div>
      ) : error ? (
        <div className="mt-2.5 flex items-center justify-between gap-3 rounded-lg border border-red-500/25 bg-red-500/[0.06] px-3 py-2 text-red-600 dark:text-red-400">
          <span className="min-w-0 flex-1 break-words">{error}</span>
          <Button variant="outline" size="sm" onClick={onRefresh} disabled={loading}>
            重试
          </Button>
        </div>
      ) : data?.supported === false ? (
        <div className="mt-2 text-subtle">该插件暂不支持额度查询</div>
      ) : (
        <div className="mt-2.5 space-y-2.5">
          {grouped.pools.length > 0 && (
            <div className={cn("grid grid-cols-1 gap-2.5", grouped.pools.length > 1 && "sm:grid-cols-2")}>
              {grouped.pools.map((group) => (
                <div key={group.pool} className="space-y-2.5 rounded-lg border border-line/70 bg-panel p-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[12.5px] font-semibold text-fg">{group.pool}</span>
                    {group.modelCount > 0 && (
                      <span className="text-[11px] text-subtle">{group.modelCount} 个模型共享</span>
                    )}
                  </div>
                  <div className="space-y-2.5">
                    {group.windows.map((win, idx) => (
                      <QuotaWindowRow key={`${group.pool}-${win.name || idx}-${idx}`} win={win} />
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}

          {grouped.standalone.length > 0 && (
            <div className={cn("grid grid-cols-1 gap-2.5", grouped.standalone.length > 1 && "sm:grid-cols-2")}>
              {grouped.standalone.map((win, idx) => (
                <div key={`${win.label || win.name || idx}-${idx}`} className="rounded-lg border border-line/70 bg-panel p-3">
                  <QuotaWindowRow win={win} />
                </div>
              ))}
            </div>
          )}

          {!hasWindows && topPct !== null && (
            <div className="rounded-lg border border-line/70 bg-panel p-3">
              <QuotaWindowRow
                win={{
                  name: data?.plan || "订阅配额",
                  used_percent: topPct,
                  resetsAt: data?.resetsAt ?? data?.resets_at ?? data?.resets,
                }}
              />
            </div>
          )}

          {!hasWindows && topPct === null && !data?.balance && (
            <div className="text-subtle">暂无可显示的配额窗口数据</div>
          )}

          {grouped.models.length > 0 && (
            <div className="border-t border-line/60 pt-2">
              <button
                type="button"
                onClick={() => setModelsOpen((open) => !open)}
                className="inline-flex items-center gap-1 text-[11.5px] text-subtle transition-colors hover:text-fg"
              >
                <span>按模型明细（{grouped.models.length}）</span>
                {modelsOpen ? <ChevronUp size={12.5} /> : <ChevronDown size={12.5} />}
              </button>
              <Collapse open={modelsOpen}>
                <div className="mt-2 grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                  {grouped.models.map((win, idx) => {
                    const pct = parseWindowPercent(win);
                    return (
                      <div
                        key={`${win.model || win.name || idx}-${idx}`}
                        className="flex items-center justify-between gap-2 rounded-md border border-line/60 bg-panel/80 px-2.5 py-1.5 text-[11.5px]"
                      >
                        <div className="min-w-0 flex-1">
                          <div className="truncate font-medium text-fg">{win.name || win.model}</div>
                          {win.pool && <div className="truncate text-[10.5px] text-subtle">{win.pool}</div>}
                        </div>
                        <span className={cn("shrink-0 font-mono font-medium", pct !== null ? pctTextClass(pct) : "text-subtle")}>
                          {pct !== null ? formatPct(pct) : win.display || "—"}
                        </span>
                      </div>
                    );
                  })}
                </div>
              </Collapse>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
function ProviderAuthPanel({
  provider,
  onSuccess,
  onClose,
  onToast,
}: {
  provider: PluginProviderInfo;
  onSuccess: (provider: PluginProviderInfo | null | undefined, gatewayState?: GatewayState) => void;
  onClose: () => void;
  onToast: (msg: string) => void;
}) {
  const [selectedTab, setSelectedTab] = useState<number | "import">(
    provider.methods.length > 0 ? 0 : "import",
  );
  const [apiKey, setApiKey] = useState("");
  const [promptVals, setPromptVals] = useState<Record<string, string>>({});
  const [importText, setImportText] = useState("");
  const [authCode, setAuthCode] = useState("");
  const [pendingFlow, setPendingFlow] = useState<PluginAuthStartResult | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [copiedUrl, setCopiedUrl] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const selectedMethod =
    typeof selectedTab === "number" ? provider.methods[selectedTab] ?? null : null;

  useEffect(() => {
    if (!pendingFlow?.login_id || pendingFlow.status !== "pending") return;
    if (pendingFlow.method === "code") return;

    let stopped = false;
    const timer = window.setInterval(async () => {
      if (stopped) return;
      try {
        const res = await api.gatewayPluginAuthPoll(pendingFlow.login_id!);
        if (stopped) return;
        if (res.status === "completed") {
          stopped = true;
          window.clearInterval(timer);
          setPendingFlow(null);
          onSuccess(res.provider, res.gateway_state);
        } else if (res.status === "failed") {
          stopped = true;
          window.clearInterval(timer);
          setErr(res.error || "授权失败");
          setPendingFlow(null);
        }
      } catch (e) {
        if (stopped) return;
        stopped = true;
        window.clearInterval(timer);
        setErr(e instanceof Error ? e.message : String(e));
        setPendingFlow(null);
      }
    }, 1200);

    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [pendingFlow, onSuccess]);

  const startMethod = async () => {
    if (!selectedMethod) return;
    setErr(null);
    const inputs: Record<string, string> = { ...promptVals };
    if (selectedMethod.type === "api") {
      if (!apiKey.trim()) {
        setErr("请输入 API Key");
        return;
      }
      inputs.key = apiKey.trim();
    }
    setSubmitting(true);
    try {
      const res = await api.gatewayPluginAuthStart(provider.id, selectedMethod.index, inputs);
      if (res.status === "completed") {
        onSuccess(res.provider, res.gateway_state);
      } else if (res.status === "failed") {
        setErr(res.error || "授权初始化失败");
      } else {
        setPendingFlow(res);
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setSubmitting(false);
    }
  };

  const submitCode = async () => {
    if (!pendingFlow?.login_id || !authCode.trim()) return;
    setErr(null);
    setSubmitting(true);
    try {
      const res = await api.gatewayPluginAuthSubmit(pendingFlow.login_id, authCode.trim());
      if (res.status === "completed") {
        setPendingFlow(null);
        setAuthCode("");
        onSuccess(res.provider, res.gateway_state);
      } else {
        setErr(res.error || "授权码校验失败");
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setSubmitting(false);
    }
  };

  const submitImport = async () => {
    if (!importText.trim()) {
      setErr("请粘贴账号 JSON 或导入内容");
      return;
    }
    setErr(null);
    setSubmitting(true);
    try {
      const res = await api.gatewayPluginAuthImport(provider.id, importText.trim());
      setImportText("");
      onSuccess(res.provider, res.gateway_state);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setSubmitting(false);
    }
  };

  const copyAuthUrl = (url: string) => {
    navigator.clipboard.writeText(url).then(() => {
      setCopiedUrl(true);
      onToast("已复制授权链接");
      window.setTimeout(() => setCopiedUrl(false), 1500);
    });
  };

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          {provider.methods.map((m) => (
            <button
              key={m.index}
              type="button"
              onClick={() => {
                setSelectedTab(m.index);
                setPendingFlow(null);
                setErr(null);
              }}
              className={cn(
                "rounded-lg px-2.5 py-1 text-[12px] font-medium transition-colors",
                selectedTab === m.index
                  ? "bg-fg text-bg shadow-sm"
                  : "bg-panel text-muted ring-1 ring-line hover:text-fg",
              )}
            >
              {m.label || (m.type === "api" ? "API Key" : `授权方式 ${m.index + 1}`)}
            </button>
          ))}
          {provider.can_import && (
            <button
              type="button"
              onClick={() => {
                setSelectedTab("import");
                setPendingFlow(null);
                setErr(null);
              }}
              className={cn(
                "inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[12px] font-medium transition-colors",
                selectedTab === "import"
                  ? "bg-fg text-bg shadow-sm"
                  : "bg-panel text-muted ring-1 ring-line hover:text-fg",
              )}
            >
              <Upload size={11.5} />
              导入账号
            </button>
          )}
        </div>
        <button type="button" onClick={onClose} className="text-subtle hover:text-fg" aria-label="收起">
          <X size={14} />
        </button>
      </div>

      {err && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/[0.07] px-3 py-2 text-[12px] text-red-600 dark:text-red-400">
          {err}
        </div>
      )}

      {selectedTab === "import" ? (
        <div className="space-y-2">
          {provider.import_hint && <div className="text-[12px] text-subtle">{provider.import_hint}</div>}
          <textarea
            rows={4}
            value={importText}
            onChange={(e) => setImportText(e.target.value)}
            placeholder="粘贴插件导出的账号 JSON / Token 文本…"
            className={cn(INPUT_CLS, "h-auto py-2 font-mono text-[12px]")}
          />
          <div className="flex justify-end">
            <Button variant="primary" size="sm" onClick={() => void submitImport()} disabled={submitting || !importText.trim()}>
              {submitting ? <Loader2 size={13} className="animate-spin" /> : <Upload size={13} />}
              导入并登录
            </Button>
          </div>
        </div>
      ) : pendingFlow ? (
        <div className="space-y-2.5 rounded-lg border border-accent/30 bg-panel p-3">
          {pendingFlow.instructions && (
            <div className="whitespace-pre-wrap text-[12.5px] leading-5 text-fg">{pendingFlow.instructions}</div>
          )}
          {pendingFlow.url && (
            <div className="flex flex-wrap items-center gap-2">
              <a
                href={pendingFlow.url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex h-7 items-center gap-1.5 rounded-lg bg-fg px-2.5 text-[12.5px] font-medium text-bg transition-opacity hover:opacity-90"
              >
                <ExternalLink size={12.5} />
                在浏览器打开授权页
              </a>
              <Button variant="outline" size="sm" onClick={() => copyAuthUrl(pendingFlow.url!)}>
                {copiedUrl ? <Check size={12.5} /> : <Copy size={12.5} />}
                {copiedUrl ? "已复制" : "复制链接"}
              </Button>
            </div>
          )}
          {pendingFlow.method === "code" ? (
            <div className="flex items-center gap-2 pt-1">
              <input
                value={authCode}
                onChange={(e) => setAuthCode(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && authCode.trim()) void submitCode();
                }}
                placeholder="粘贴浏览器返回的授权码 / 回调 URL"
                className={cn(INPUT_CLS, "flex-1 font-mono text-[12.5px]")}
              />
              <Button variant="primary" size="sm" onClick={() => void submitCode()} disabled={submitting || !authCode.trim()}>
                {submitting && <Loader2 size={12.5} className="animate-spin" />}
                提交授权码
              </Button>
            </div>
          ) : (
            <div className="flex items-center justify-between gap-2 pt-1 text-[12px] text-muted">
              <span className="inline-flex items-center gap-2">
                <Loader2 size={13} className="animate-spin text-accent" />
                正在等待浏览器完成授权回调…
              </span>
              <Button variant="ghost" size="sm" onClick={() => setPendingFlow(null)}>
                取消
              </Button>
            </div>
          )}
        </div>
      ) : selectedMethod ? (
        <div className="space-y-2.5">
          {selectedMethod.type === "api" && (
            <label className="block space-y-1">
              <span className="flex items-center gap-1 text-[12px] font-medium text-muted">
                <KeyRound size={12} />
                API Key
              </span>
              <input
                type="password"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && apiKey.trim()) void startMethod();
                }}
                placeholder={selectedMethod.placeholder || "粘贴你的 API Key"}
                className={INPUT_CLS}
              />
            </label>
          )}
          {selectedMethod.prompts.map((pr) => (
            <label key={pr.key} className="block space-y-1">
              <span className="block text-[12px] font-medium text-muted">{pr.message || pr.key}</span>
              <input
                type={pr.type === "password" ? "password" : "text"}
                value={promptVals[pr.key] ?? ""}
                onChange={(e) => setPromptVals((cur) => ({ ...cur, [pr.key]: e.target.value }))}
                placeholder={pr.placeholder || ""}
                className={INPUT_CLS}
              />
            </label>
          ))}
          <div className="flex items-center justify-end gap-2">
            <Button variant="primary" size="sm" onClick={() => void startMethod()} disabled={submitting}>
              {submitting ? <Loader2 size={13} className="animate-spin" /> : <LogIn size={13} />}
              {selectedMethod.type === "api" ? "保存密钥并登录" : "开始授权登录"}
            </Button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
