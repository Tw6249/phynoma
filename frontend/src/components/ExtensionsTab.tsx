import { useState } from "react";
import {
  BookOpen, Check, Code2, Download, FlaskConical, FolderOpen, Loader2, MessageSquare,
  Plus, Puzzle, RefreshCw, Shield, Sparkles, Target, Trash2, Users, Wifi, X,
} from "lucide-react";
import { useExtensions } from "../lib/extensions";
import type { ExtensionItem } from "../lib/types";
import { Badge, Button, cn, Switch } from "./ui";

const ICON_MAP: Record<string, typeof Puzzle> = {
  users: Users,
  flask: FlaskConical,
  message: MessageSquare,
  target: Target,
  wifi: Wifi,
  shield: Shield,
  book: BookOpen,
  sparkles: Sparkles,
  puzzle: Puzzle,
};

const MODE_LABELS: Record<string, string> = {
  collab: "协作执行",
  discuss: "多轮讨论",
  council: "圆桌议会",
  research: "科研探索",
};

const PANEL_LABELS: Record<string, string> = {
  hypotheses: "假设账本面板",
  sidechat: "侧边提问面板",
};

const WIDGET_LABELS: Record<string, string> = {
  lineup: "多角色阵容栏",
  rounds: "辩论轮次控件",
  goal_bar: "/goal 目标条",
};

const SETTINGS_LABELS: Record<string, string> = {
  remote: "远程访问",
  sync: "Vault 同步",
};

const SAMPLE_JSON_TEMPLATE = JSON.stringify(
  {
    id: "my-custom-reviewer",
    name: "PR 变更速审官",
    version: "1.0.0",
    author: "Me",
    icon: "sparkles",
    tagline: "聚焦 Diff 风险与测试缺口的轻量评审模式",
    description: "安装后新增只读模式「变更速审」，可在输入框模式列表中直接切换使用。",
    custom_modes: [
      {
        id: "pr_quick_review",
        name: "变更速审",
        short_name: "速审",
        tagline: "聚焦边界条件与回归风险的只读审查",
        icon: "sparkles",
        read_only: true,
        system_prompt: "请以资深代码评审者身份，先聚焦改动影响面与潜在回归，给出简明逐条建议。",
      },
    ],
  },
  null,
  2,
);

function contributionBadges(ext: ExtensionItem): string[] {
  const out: string[] = [];
  for (const m of ext.contributes.modes) out.push(`模式：${MODE_LABELS[m] ?? m}`);
  for (const p of ext.contributes.panels) out.push(PANEL_LABELS[p] ?? `面板：${p}`);
  for (const w of ext.contributes.composer_widgets) out.push(WIDGET_LABELS[w] ?? `控件：${w}`);
  for (const s of ext.contributes.slash_commands) out.push(`指令 ${s}`);
  for (const t of ext.contributes.settings_tabs) out.push(`设置：${SETTINGS_LABELS[t] ?? t}`);
  return out;
}

export function ExtensionsTab({
  onChanged,
  onToast,
}: {
  onChanged?: () => void;
  onToast?: (msg: string) => void;
}) {
  const ext = useExtensions();
  const [busyId, setBusyId] = useState<string | null>(null);
  const [installMode, setInstallMode] = useState<"none" | "path" | "json">("none");
  const [localPath, setLocalPath] = useState("");
  const [manifestJson, setManifestJson] = useState(SAMPLE_JSON_TEMPLATE);

  const official = ext.extensions.filter((e) => e.official);
  const custom = ext.extensions.filter((e) => !e.official);
  const enabledCount = ext.extensions.filter((e) => e.enabled).length;

  const handleToggle = async (item: ExtensionItem, next: boolean) => {
    setBusyId(item.id);
    try {
      await ext.toggle(item.id, next);
      onChanged?.();
      onToast?.(`${next ? "已启用" : "已停用"}扩展「${item.name}」`);
    } catch (e) {
      onToast?.(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyId(null);
    }
  };

  const handleInstallSample = async (sampleId: string, name: string) => {
    setBusyId(`sample:${sampleId}`);
    try {
      await ext.install({ sample_id: sampleId });
      onChanged?.();
      onToast?.(`已安装并启用扩展「${name}」，可在输入框模式切换中使用`);
    } catch (e) {
      onToast?.(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyId(null);
    }
  };

  const handleInstallPath = async () => {
    if (!localPath.trim()) return;
    setBusyId("install-path");
    try {
      const item = await ext.install({ path: localPath.trim() });
      setLocalPath("");
      setInstallMode("none");
      onChanged?.();
      onToast?.(`已从本地目录安装扩展「${item.name}」`);
    } catch (e) {
      onToast?.(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyId(null);
    }
  };

  const handleInstallJson = async () => {
    setBusyId("install-json");
    try {
      const parsed = JSON.parse(manifestJson) as Record<string, unknown>;
      const item = await ext.install({ manifest: parsed });
      setInstallMode("none");
      onChanged?.();
      onToast?.(`已创建并启用扩展「${item.name}」`);
    } catch (e) {
      onToast?.(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyId(null);
    }
  };

  const handleUninstall = async (item: ExtensionItem) => {
    setBusyId(item.id);
    try {
      await ext.uninstall(item.id);
      onChanged?.();
      onToast?.(`已彻底卸载扩展「${item.name}」`);
    } catch (e) {
      onToast?.(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-hairline pb-3.5">
        <div>
          <div className="flex items-center gap-2">
            <h3 className="text-[15px] font-semibold text-fg">扩展插件（Extensions）</h3>
            <Badge className="bg-soft text-muted">
              已启用 {enabledCount} / {ext.extensions.length}
            </Badge>
          </div>
          <p className="mt-1 text-[12px] leading-5 text-subtle">
            Phynoma 采用 Obsidian 式「极简核心底座 + 可插拔扩展」架构。按需启停官方插件，或随时安装、卸载自定义模式与工具扩展——停用即从界面彻底隐藏，零视觉负担。
          </p>
        </div>
        <div className="flex items-center gap-1.5">
          <Button size="sm" variant="ghost" onClick={() => void ext.refresh()}>
            <RefreshCw size={13} />
            刷新
          </Button>
          <Button
            size="sm"
            variant="outline"
            onClick={() => setInstallMode((m) => (m === "path" ? "none" : "path"))}
          >
            <FolderOpen size={13} />
            本地目录导入
          </Button>
          <Button
            size="sm"
            variant="primary"
            onClick={() => setInstallMode((m) => (m === "json" ? "none" : "json"))}
          >
            <Plus size={13} />
            新建扩展
          </Button>
        </div>
      </div>

      {/* 本地目录导入表单 */}
      {installMode === "path" && (
        <div className="space-y-2.5 rounded-xl border border-accent/30 bg-accent/[0.04] p-3.5">
          <div className="flex items-center justify-between">
            <span className="text-[12.5px] font-semibold text-fg">从本地文件夹安装扩展（含 manifest.json）</span>
            <button type="button" onClick={() => setInstallMode("none")} className="text-subtle hover:text-fg">
              <X size={14} />
            </button>
          </div>
          <div className="flex gap-2">
            <input
              value={localPath}
              onChange={(e) => setLocalPath(e.target.value)}
              placeholder="输入包含 manifest.json 的本地目录绝对路径…"
              className="h-9 min-w-0 flex-1 rounded-lg border border-hairline-strong bg-panel px-3 font-mono text-[12px] outline-none focus:border-accent"
            />
            <Button size="sm" variant="primary" disabled={busyId === "install-path" || !localPath.trim()} onClick={() => void handleInstallPath()}>
              {busyId === "install-path" ? <Loader2 size={13} className="animate-spin" /> : <Download size={13} />}
              安装
            </Button>
          </div>
          {ext.extDir && (
            <div className="text-[11px] text-subtle">
              已安装扩展目录：<code className="font-mono">{ext.extDir}</code>
            </div>
          )}
        </div>
      )}

      {/* JSON Manifest 创建表单 */}
      {installMode === "json" && (
        <div className="space-y-2.5 rounded-xl border border-accent/30 bg-accent/[0.04] p-3.5">
          <div className="flex items-center justify-between">
            <span className="flex items-center gap-1.5 text-[12.5px] font-semibold text-fg">
              <Code2 size={14} className="text-accent" />
              粘贴或编辑扩展 manifest.json
            </span>
            <button type="button" onClick={() => setInstallMode("none")} className="text-subtle hover:text-fg">
              <X size={14} />
            </button>
          </div>
          <textarea
            rows={11}
            value={manifestJson}
            onChange={(e) => setManifestJson(e.target.value)}
            spellCheck={false}
            className="w-full rounded-lg border border-hairline-strong bg-panel p-3 font-mono text-[11.5px] leading-5 outline-none focus:border-accent"
          />
          <div className="flex items-center justify-between">
            <span className="text-[11px] text-subtle">安装后将立即向模式列表注入声明的自定义模式，并可随时停用或卸载。</span>
            <Button size="sm" variant="primary" disabled={busyId === "install-json"} onClick={() => void handleInstallJson()}>
              {busyId === "install-json" ? <Loader2 size={13} className="animate-spin" /> : <Check size={13} />}
              保存并安装
            </Button>
          </div>
        </div>
      )}

      {/* 1. 官方核心插件 */}
      <section className="space-y-2.5">
        <div className="flex items-center justify-between">
          <h4 className="text-[12.5px] font-semibold tracking-wide text-muted">官方核心插件（Core Extensions）</h4>
          <span className="text-[11.5px] text-subtle">随底座附带 · 可随时开关，即时生效</span>
        </div>
        <div className="grid grid-cols-1 gap-2.5">
          {official.map((item) => (
            <ExtensionCard
              key={item.id}
              item={item}
              busy={busyId === item.id}
              onToggle={(next) => void handleToggle(item, next)}
            />
          ))}
        </div>
      </section>

      {/* 2. 已安装的社区 / 自定义扩展 */}
      <section className="space-y-2.5">
        <div className="flex items-center justify-between">
          <h4 className="text-[12.5px] font-semibold tracking-wide text-muted">
            已安装的自定义扩展（{custom.length}）
          </h4>
          {ext.extDir && (
            <span className="truncate font-mono text-[11px] text-subtle" title={ext.extDir}>
              {ext.extDir}
            </span>
          )}
        </div>
        {custom.length === 0 ? (
          <div className="rounded-xl border border-dashed border-line bg-soft/30 px-4 py-4 text-[12px] text-subtle">
            尚未安装自定义扩展。你可以直接从下方官方示例包一键体验「安装 → 启用 → 切换模式 → 卸载」完整流程，或点击右上角导入自己的 <code className="font-mono">manifest.json</code>。
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-2.5">
            {custom.map((item) => (
              <ExtensionCard
                key={item.id}
                item={item}
                busy={busyId === item.id}
                onToggle={(next) => void handleToggle(item, next)}
                onUninstall={() => void handleUninstall(item)}
              />
            ))}
          </div>
        )}
      </section>

      {/* 3. 示例扩展精选（一键安装测试） */}
      {ext.samples.length > 0 && (
        <section className="space-y-2.5">
          <div className="flex items-center justify-between">
            <h4 className="text-[12.5px] font-semibold tracking-wide text-muted">示例扩展包（一键体验插件安装与卸载）</h4>
          </div>
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            {ext.samples.map((s) => {
              const Icon = ICON_MAP[s.icon] ?? Puzzle;
              const isBusy = busyId === `sample:${s.id}`;
              return (
                <div
                  key={s.id}
                  className="flex flex-col justify-between gap-2.5 rounded-xl border border-hairline bg-panel p-3.5"
                >
                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2 text-[13px] font-semibold text-fg">
                        <Icon size={14.5} className="text-accent" />
                        <span>{s.name}</span>
                      </div>
                      <Badge className="bg-soft text-subtle">示例</Badge>
                    </div>
                    <p className="mt-1.5 text-[12px] leading-5 text-subtle">{s.description}</p>
                  </div>
                  <div className="flex items-center justify-between pt-1">
                    <span className="font-mono text-[11px] text-subtle">{s.id}</span>
                    {s.installed ? (
                      <span className="inline-flex items-center gap-1 text-[12px] text-emerald-600 dark:text-emerald-400">
                        <Check size={13} />
                        已安装
                      </span>
                    ) : (
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={isBusy}
                        onClick={() => void handleInstallSample(s.id, s.name)}
                      >
                        {isBusy ? <Loader2 size={12.5} className="animate-spin" /> : <Download size={12.5} />}
                        安装试用
                      </Button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}
    </div>
  );
}

function ExtensionCard({
  item,
  busy,
  onToggle,
  onUninstall,
}: {
  item: ExtensionItem;
  busy: boolean;
  onToggle: (next: boolean) => void;
  onUninstall?: () => void;
}) {
  const Icon = ICON_MAP[item.icon] ?? Puzzle;
  const badges = contributionBadges(item);
  return (
    <div
      className={cn(
        "rounded-xl border p-3.5 transition-colors",
        item.enabled ? "border-hairline-strong bg-panel" : "border-hairline bg-soft/35",
      )}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 items-start gap-2.5">
          <div
            className={cn(
              "mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border",
              item.enabled
                ? "border-accent/25 bg-accent/[0.08] text-accent"
                : "border-hairline bg-panel text-subtle",
            )}
          >
            <Icon size={15.5} />
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[13.5px] font-semibold text-fg">{item.name}</span>
              <span className="font-mono text-[11px] text-subtle">v{item.version}</span>
              <Badge
                className={
                  item.official
                    ? "bg-accent/10 text-accent"
                    : "bg-soft text-muted"
                }
              >
                {item.official ? "官方" : "自定义"}
              </Badge>
              {item.error && <Badge className="bg-red-500/15 text-red-600 dark:text-red-400">清单错误</Badge>}
            </div>
            <p className="mt-1 text-[12px] leading-5 text-subtle">{item.description || item.tagline}</p>
            {badges.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1.5">
                {badges.map((b) => (
                  <span
                    key={b}
                    className="rounded-md border border-hairline bg-bg px-1.5 py-0.5 text-[11px] text-muted"
                  >
                    {b}
                  </span>
                ))}
              </div>
            )}
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-2 pt-0.5">
          {item.removable && onUninstall && (
            <button
              type="button"
              disabled={busy}
              title="彻底卸载该扩展"
              onClick={onUninstall}
              className="flex h-7 w-7 items-center justify-center rounded-lg text-subtle transition-colors hover:bg-red-500/10 hover:text-red-500"
            >
              <Trash2 size={14} />
            </button>
          )}
          <Switch checked={item.enabled} disabled={busy || Boolean(item.error)} onChange={onToggle} />
        </div>
      </div>
    </div>
  );
}
