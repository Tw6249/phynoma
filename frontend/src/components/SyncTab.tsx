import { useCallback, useEffect, useRef, useState } from "react";
import {
  CheckCircle2, Cloud, Download, FolderSync, GitBranch, HardDrive, Loader2, RefreshCw, ShieldCheck, Upload,
} from "lucide-react";
import { api } from "../lib/api";
import type { SyncConfig, SyncResult, SyncStatus } from "../lib/types";
import { Badge, Button, Switch } from "./ui";

export function SyncTab({
  onChanged,
  onToast,
}: {
  onChanged?: () => void;
  onToast?: (msg: string) => void;
}) {
  const [status, setStatus] = useState<SyncStatus | null>(null);
  const [draft, setDraft] = useState<SyncConfig | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [lastResult, setLastResult] = useState<SyncResult | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const st = await api.syncStatus();
      setStatus(st);
      setDraft(st.config);
    } catch (e) {
      onToast?.(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [onToast]);

  useEffect(() => {
    void load();
  }, [load]);

  const save = async (next: SyncConfig, quiet = false) => {
    setSaving(true);
    try {
      const st = await api.saveSyncConfig(next);
      setStatus(st);
      setDraft(st.config);
      if (!quiet) onToast?.("Vault 同步配置已保存");
    } catch (e) {
      onToast?.(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  const runSync = async () => {
    if (!draft) return;
    setSyncing(true);
    try {
      if (status && JSON.stringify(draft) !== JSON.stringify(status.config)) {
        await api.saveSyncConfig(draft);
      }
      const res = await api.syncNow();
      setLastResult(res);
      setStatus(res.status);
      setDraft(res.status.config);
      onChanged?.();
      onToast?.(`同步完成：${res.summary}`);
    } catch (e) {
      onToast?.(e instanceof Error ? e.message : String(e));
    } finally {
      setSyncing(false);
    }
  };

  const handleExport = async () => {
    try {
      const snap = await api.exportSyncSnapshot();
      const blob = new Blob([JSON.stringify(snap, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      const day = new Date().toISOString().slice(0, 10);
      a.href = url;
      a.download = `phynoma-vault-${day}.json`;
      a.click();
      URL.revokeObjectURL(url);
      onToast?.("已导出便携 Vault 快照（不含 API 密钥）");
    } catch (e) {
      onToast?.(e instanceof Error ? e.message : String(e));
    }
  };

  const handleImportFile = async (file: File) => {
    try {
      const text = await file.text();
      const snap = JSON.parse(text) as Record<string, unknown>;
      const res = await api.importSyncSnapshot(snap);
      setStatus(res.status);
      setDraft(res.status.config);
      onChanged?.();
      onToast?.(
        `导入完成：新增 ${res.inserted_conversations} / 更新 ${res.updated_conversations} 条会话，合并 ${res.extensions_merged} 项扩展`,
      );
    } catch (e) {
      onToast?.(e instanceof Error ? e.message : String(e));
    }
  };

  if (loading || !status || !draft) {
    return (
      <div className="flex h-40 items-center justify-center gap-2 text-[13px] text-muted">
        <Loader2 size={15} className="animate-spin" />
        正在读取 Vault 同步状态…
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-hairline pb-3.5">
        <div>
          <div className="flex items-center gap-2">
            <h3 className="text-[15px] font-semibold text-fg">Vault 多端同步</h3>
            <Badge className="bg-soft text-muted">{status.device.name}</Badge>
          </div>
          <p className="mt-1 text-[12px] leading-5 text-subtle">
            像 Obsidian Vault 一样本地优先：每条会话以独立 JSON 文件做无锁增量合并，可直接指向 iCloud、OneDrive、Dropbox、Syncthing 或私有 Git 仓库，跨电脑无缝同步会话、扩展清单与偏好。
          </p>
        </div>
        <Button size="sm" variant="ghost" onClick={() => void load()}>
          <RefreshCw size={13} />
          刷新
        </Button>
      </div>

      {/* 安全边界说明 */}
      <div className="flex items-start gap-2 rounded-xl border border-emerald-500/25 bg-emerald-500/[0.06] px-3.5 py-2.5 text-[12px] text-emerald-800 dark:text-emerald-200">
        <ShieldCheck size={15} className="mt-0.5 shrink-0" />
        <span>
          默认<strong>零密钥外泄</strong>：Vault 同步不会写入 API Keys、OAuth 登录凭证或远程配对 Token，可放心放在云盘或私有 Git 仓库中。
        </span>
      </div>

      {/* Vault 目录与立即同步 */}
      <section className="space-y-3.5 rounded-xl border border-hairline bg-panel p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-[13.5px] font-semibold text-fg">
            <FolderSync size={15} className="text-accent" />
            <span>同步 Vault 目录</span>
            {status.vault_exists && (
              <Badge className="bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">目录就绪</Badge>
            )}
            {status.is_git && (
              <Badge className="bg-sky-500/15 text-sky-700 dark:text-sky-300">Git 仓库</Badge>
            )}
          </div>
          <div className="flex items-center gap-2 text-[11.5px] text-subtle">
            <span>本地 {status.local_conversations} 条会话</span>
            <span>·</span>
            <span>Vault {status.vault_conversations} 条会话</span>
          </div>
        </div>

        <div className="flex flex-wrap gap-2">
          <input
            value={draft.vault_path}
            onChange={(e) => setDraft({ ...draft, vault_path: e.target.value })}
            placeholder="例如：C:\Users\你\OneDrive\PhynomaVault 或 ~/Syncthing/phynoma-vault"
            className="h-9 min-w-[240px] flex-1 rounded-lg border border-hairline-strong bg-bg px-3 font-mono text-[12px] outline-none focus:border-accent"
          />
          <Button size="sm" variant="outline" disabled={saving} onClick={() => void save(draft)}>
            保存目录
          </Button>
          <Button
            size="sm"
            variant="primary"
            disabled={syncing || !draft.vault_path.trim()}
            onClick={() => void runSync()}
          >
            {syncing ? <Loader2 size={13} className="animate-spin" /> : <Cloud size={13} />}
            立即双向同步
          </Button>
        </div>

        <div className="grid grid-cols-1 gap-2 pt-1 sm:grid-cols-2">
          <ScopeToggle
            label="会话与对话历史"
            desc="按会话 ID 独立文件双向 LWW 合并"
            checked={draft.sync_conversations}
            onChange={(v) => {
              const next = { ...draft, sync_conversations: v };
              setDraft(next);
              void save(next, true);
            }}
          />
          <ScopeToggle
            label="扩展插件清单与启停状态"
            desc="包含已安装的自定义扩展 manifest.json"
            checked={draft.sync_extensions}
            onChange={(v) => {
              const next = { ...draft, sync_extensions: v };
              setDraft(next);
              void save(next, true);
            }}
          />
          <ScopeToggle
            label="执行引擎配置"
            desc="Claude 路径、ACP 代理列表与交接预算"
            checked={draft.sync_engines}
            onChange={(v) => {
              const next = { ...draft, sync_engines: v };
              setDraft(next);
              void save(next, true);
            }}
          />
          <ScopeToggle
            label="自定义预设"
            desc="个人保存的常用运行预设"
            checked={draft.sync_presets}
            onChange={(v) => {
              const next = { ...draft, sync_presets: v };
              setDraft(next);
              void save(next, true);
            }}
          />
        </div>

        <div className="flex items-center justify-between border-t border-hairline pt-3">
          <div className="flex items-center gap-2">
            <GitBranch size={14} className="text-subtle" />
            <div>
              <div className="text-[12.5px] font-medium text-fg">Git 自动拉取与推送</div>
              <div className="text-[11.5px] text-subtle">
                当 Vault 目录是 Git 仓库时，同步前后自动执行 <code className="font-mono">git pull --rebase</code> 与 <code className="font-mono">git push</code>
              </div>
            </div>
          </div>
          <Switch
            checked={draft.git_auto_sync}
            disabled={!status.git_available}
            onChange={(v) => {
              const next = { ...draft, git_auto_sync: v };
              setDraft(next);
              void save(next, true);
            }}
          />
        </div>

        {(lastResult || status.config.last_sync_at) && (
          <div className="flex flex-wrap items-center gap-2 rounded-lg bg-soft/60 px-3 py-2 text-[12px] text-muted">
            <CheckCircle2 size={14} className="shrink-0 text-emerald-500" />
            <span>
              最近同步：
              {new Date((lastResult?.synced_at ?? status.config.last_sync_at ?? 0) * 1000).toLocaleString("zh-CN")}
              {" · "}
              {lastResult?.summary || status.config.last_summary}
              {lastResult?.git_note ? `（${lastResult.git_note}）` : ""}
            </span>
          </div>
        )}
      </section>

      {/* 便携单文件快照（免目录直接跨设备导入导出） */}
      <section className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-hairline bg-panel p-4">
        <div className="flex items-start gap-2.5">
          <HardDrive size={16} className="mt-0.5 shrink-0 text-subtle" />
          <div>
            <div className="text-[13px] font-semibold text-fg">便携快照导入 / 导出</div>
            <p className="mt-0.5 text-[12px] text-subtle">
              无需配置同步文件夹，随时导出单份 <code className="font-mono">.json</code> 在另一台设备上无损合并导入。
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <input
            ref={fileRef}
            type="file"
            accept=".json,application/json"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void handleImportFile(f);
              e.target.value = "";
            }}
          />
          <Button size="sm" variant="outline" onClick={() => fileRef.current?.click()}>
            <Upload size={13} />
            导入快照
          </Button>
          <Button size="sm" variant="outline" onClick={() => void handleExport()}>
            <Download size={13} />
            导出快照
          </Button>
        </div>
      </section>
    </div>
  );
}

function ScopeToggle({
  label,
  desc,
  checked,
  onChange,
}: {
  label: string;
  desc: string;
  checked: boolean;
  onChange: (v: boolean) => void;
}) {
  return (
    <div className="flex items-center justify-between gap-2 rounded-lg border border-hairline bg-bg/70 px-3 py-2">
      <div className="min-w-0">
        <div className="text-[12.5px] font-medium text-fg">{label}</div>
        <div className="truncate text-[11px] text-subtle">{desc}</div>
      </div>
      <Switch checked={checked} onChange={onChange} />
    </div>
  );
}
