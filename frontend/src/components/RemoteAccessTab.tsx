import { useCallback, useEffect, useState } from "react";
import {
  Check, Copy, KeyRound, Laptop, Loader2, LogOut, RefreshCw, Shield, Smartphone, Trash2, TriangleAlert, Wifi,
} from "lucide-react";
import { api } from "../lib/api";
import { getHost } from "../lib/desktop";
import type { RemotePairingResult, RemoteStatus } from "../lib/types";
import { Badge, Button, Switch } from "./ui";

export function RemoteAccessTab({
  onChanged,
  onToast,
}: {
  onChanged?: () => void;
  onToast?: (msg: string) => void;
}) {
  const [status, setStatus] = useState<RemoteStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [pairLabel, setPairLabel] = useState("我的手机");
  const [pairing, setPairing] = useState<RemotePairingResult | null>(null);
  const [copiedUrl, setCopiedUrl] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setStatus(await api.remoteStatus());
    } catch (e) {
      onToast?.(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [onToast]);

  useEffect(() => {
    void load();
  }, [load]);

  const update = async (patch: Partial<{ enabled: boolean; allow_lan: boolean; allow_tailscale: boolean; session_ttl_days: number }>) => {
    if (!status) return;
    setBusy(true);
    try {
      const next = await api.saveRemoteSettings({
        enabled: patch.enabled ?? status.enabled,
        allow_lan: patch.allow_lan ?? status.allow_lan,
        allow_tailscale: patch.allow_tailscale ?? status.allow_tailscale,
        session_ttl_days: patch.session_ttl_days ?? status.session_ttl_days,
      });
      setStatus(next);
      if (!next.enabled) setPairing(null);
      onChanged?.();
      onToast?.(next.enabled ? "已开启局域网 / Tailscale 远程托管模式" : "已关闭远程访问（恢复纯本机 127.0.0.1 模式）");
    } catch (e) {
      onToast?.(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const mintPairing = async () => {
    setBusy(true);
    try {
      const res = await api.createRemotePair(pairLabel.trim() || "远程设备");
      setPairing(res);
      await load();
      onToast?.("已生成一次性配对链接（10 分钟内有效）");
    } catch (e) {
      onToast?.(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const copy = (text: string) => {
    void navigator.clipboard?.writeText(text).then(() => {
      setCopiedUrl(text);
      window.setTimeout(() => setCopiedUrl(null), 1600);
    });
  };

  const revokeOne = async (sid: string) => {
    try {
      await api.revokeRemoteSession(sid);
      await load();
      onToast?.("已撤销该远程设备授权");
    } catch (e) {
      onToast?.(e instanceof Error ? e.message : String(e));
    }
  };

  const revokeAll = async () => {
    try {
      const r = await api.revokeAllRemoteSessions();
      await load();
      onToast?.(`已注销全部 ${r.revoked} 台远程设备`);
    } catch (e) {
      onToast?.(e instanceof Error ? e.message : String(e));
    }
  };

  if (loading || !status) {
    return (
      <div className="flex items-center justify-center py-12 text-subtle">
        <Loader2 size={18} className="animate-spin" />
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="font-display text-[15px] font-semibold">局域网 / Tailscale 远程托管模式</h3>
          <p className="mt-1 text-[12.5px] leading-5 text-muted">
            默认严格封闭在 <code className="font-mono">127.0.0.1</code>。开启后可通过一次性配对链接在手机或另一台电脑上实时查看线程、审批命令与发送后续指令，所有代码与密钥始终停留在主机本地。
          </p>
        </div>
        <Button size="sm" variant="outline" onClick={() => void load()}>
          <RefreshCw size={12.5} />
          刷新
        </Button>
      </div>

      {!status.is_local && (
        <div className="flex items-start gap-2 rounded-xl border border-amber-500/30 bg-amber-500/[0.08] px-3.5 py-2.5 text-[12px] text-amber-800 dark:text-amber-200">
          <Shield size={14} className="mt-0.5 shrink-0" />
          <span>当前正通过远程会话访问。出于安全边界约束，开关远程模式与签发配对码仅允许在主机本机控制台操作。</span>
        </div>
      )}

      {/* 主开关与监听状态 */}
      <section className="space-y-3 rounded-xl border border-hairline bg-panel p-4">
        <div className="flex items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2 text-[13.5px] font-semibold">
              <Wifi size={14} className={status.enabled ? "text-emerald-500" : "text-subtle"} />
              <span>启用局域网 / Tailscale 远程访问</span>
              <Badge
                className={
                  status.enabled
                    ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                    : "bg-soft text-subtle"
                }
              >
                {status.enabled ? "已开启" : "已关闭"}
              </Badge>
            </div>
            <div className="mt-0.5 text-[12px] text-subtle">
              当前监听：<code className="font-mono">{status.listening_host}:{status.port}</code>
            </div>
          </div>
          <Switch
            checked={status.enabled}
            disabled={busy || !status.is_local}
            onChange={(v) => void update({ enabled: v })}
          />
        </div>

        {status.needs_restart_to_bind && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/35 bg-amber-500/[0.08] px-3 py-2 text-[12px] text-amber-800 dark:text-amber-200">
            <div className="flex items-start gap-2">
              <TriangleAlert size={14} className="mt-0.5 shrink-0" />
              <span>
                远程模式已开启，但当前进程仍绑定在 <code className="font-mono">127.0.0.1</code>。请重启后端（或使用{" "}
                <code className="font-mono">python -m studio.api.server --remote</code>）以监听 <code className="font-mono">0.0.0.0</code>。
              </span>
            </div>
            {getHost()?.restartBackend && (
              <Button size="sm" variant="outline" onClick={() => void getHost()?.restartBackend?.()}>
                立即重启后端
              </Button>
            )}
          </div>
        )}

        <div className="grid grid-cols-1 gap-3 border-t border-hairline pt-3 sm:grid-cols-3">
          <label className="flex items-center justify-between rounded-lg bg-soft/50 px-3 py-2 text-[12.5px]">
            <span>生成局域网链接</span>
            <Switch
              checked={status.allow_lan}
              disabled={busy || !status.is_local}
              onChange={(v) => void update({ allow_lan: v })}
            />
          </label>
          <label className="flex items-center justify-between rounded-lg bg-soft/50 px-3 py-2 text-[12.5px]">
            <span>生成 Tailscale 链接</span>
            <Switch
              checked={status.allow_tailscale}
              disabled={busy || !status.is_local}
              onChange={(v) => void update({ allow_tailscale: v })}
            />
          </label>
          <label className="flex items-center justify-between rounded-lg bg-soft/50 px-3 py-2 text-[12.5px]">
            <span>会话有效期（天）</span>
            <input
              type="number"
              min={1}
              max={90}
              disabled={busy || !status.is_local}
              value={status.session_ttl_days}
              onChange={(e) => {
                const n = parseInt(e.target.value, 10);
                if (Number.isFinite(n) && n >= 1 && n <= 90) void update({ session_ttl_days: n });
              }}
              className="h-7 w-14 rounded-md border border-hairline-strong bg-bg px-1.5 text-center font-mono text-[12px] outline-none"
            />
          </label>
        </div>

        {(status.addresses.tailscale.length > 0 || status.addresses.lan.length > 0) && (
          <div className="flex flex-wrap items-center gap-1.5 text-[11.5px] text-subtle">
            <span>检测到的本机地址：</span>
            {status.addresses.tailscale.map((ip) => (
              <span key={ip} className="rounded bg-indigo-500/10 px-1.5 py-0.5 font-mono text-indigo-700 dark:text-indigo-300">
                Tailscale {ip}
              </span>
            ))}
            {status.addresses.lan.map((ip) => (
              <span key={ip} className="rounded bg-soft px-1.5 py-0.5 font-mono text-fg/80">
                LAN {ip}
              </span>
            ))}
          </div>
        )}
      </section>

      {/* 生成一次性配对链接 */}
      {status.enabled && status.is_local && (
        <section className="space-y-3 rounded-xl border border-hairline bg-panel p-4">
          <div>
            <h4 className="text-[13.5px] font-semibold">生成一次性设备配对链接</h4>
            <p className="text-[12px] text-subtle">链接 10 分钟内单次有效，打开后即自动签发加密 HttpOnly 会话并销毁配对码。</p>
          </div>
          <div className="flex items-center gap-2">
            <input
              value={pairLabel}
              onChange={(e) => setPairLabel(e.target.value)}
              placeholder="设备备注名（如 iPhone 16 / 客厅 MacBook）"
              className="h-8 min-w-0 flex-1 rounded-lg border border-hairline-strong bg-bg px-2.5 text-[12.5px] outline-none focus:border-accent"
            />
            <Button size="sm" variant="primary" disabled={busy} onClick={() => void mintPairing()}>
              <KeyRound size={12.5} />
              生成配对链接
            </Button>
          </div>

          {pairing && (
            <div className="space-y-2 rounded-xl border border-emerald-500/30 bg-emerald-500/[0.06] p-3">
              <div className="flex items-center justify-between text-[12px] text-emerald-800 dark:text-emerald-200">
                <span className="font-medium">一次性配对链接已就绪（有效 10 分钟）</span>
                <button
                  type="button"
                  onClick={() => copy(pairing.token)}
                  className="inline-flex items-center gap-1 rounded-md border border-emerald-500/30 bg-panel px-2 py-0.5 text-[11px] font-medium text-fg hover:bg-hover"
                >
                  {copiedUrl === pairing.token ? <Check size={11} className="text-emerald-500" /> : <Copy size={11} />}
                  仅复制配对码
                </button>
              </div>
              {pairing.urls.map((u) => (
                <div key={u.url} className="flex items-center gap-2 rounded-lg bg-panel px-2.5 py-1.5 text-[12px]">
                  <Badge
                    className={
                      u.kind === "tailscale"
                        ? "bg-sky-500/15 text-sky-700 dark:text-sky-300"
                        : "bg-soft text-subtle"
                    }
                  >
                    {u.kind.toUpperCase()}
                  </Badge>
                  <code className="min-w-0 flex-1 truncate font-mono text-[11.5px] text-fg">{u.url}</code>
                  <button
                    type="button"
                    onClick={() => copy(u.url)}
                    className="inline-flex shrink-0 items-center gap-1 rounded-md px-2 py-1 text-[11.5px] font-medium text-accent hover:bg-hover"
                  >
                    {copiedUrl === u.url ? <Check size={12} className="text-emerald-500" /> : <Copy size={12} />}
                    {copiedUrl === u.url ? "已复制" : "复制"}
                  </button>
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {/* 已授权远程设备列表 */}
      <section className="space-y-2.5 rounded-xl border border-hairline bg-panel p-4">
        <div className="flex items-center justify-between">
          <h4 className="text-[13.5px] font-semibold">已授权远程设备（{status.sessions.length}）</h4>
          {status.sessions.length > 0 && status.is_local && (
            <Button size="sm" variant="outline" onClick={() => void revokeAll()}>
              <LogOut size={12} />
              全部撤销
            </Button>
          )}
        </div>
        {status.sessions.length === 0 ? (
          <div className="py-3 text-center text-[12px] text-subtle">当前没有已配对的远程设备。</div>
        ) : (
          <div className="space-y-1.5">
            {status.sessions.map((s) => (
              <div key={s.id} className="flex items-center gap-2.5 rounded-lg border border-hairline bg-soft/45 px-3 py-2 text-[12.5px]">
                {/iphone|android|mobile|ipad/i.test(s.user_agent) ? (
                  <Smartphone size={14} className="shrink-0 text-accent" />
                ) : (
                  <Laptop size={14} className="shrink-0 text-muted" />
                )}
                <div className="min-w-0 flex-1">
                  <div className="font-medium text-fg">{s.label}</div>
                  <div className="text-[11px] text-subtle">
                    IP {s.client_ip || "未知"} · 最近活跃{" "}
                    {new Date(s.last_seen_at * 1000).toLocaleString("zh-CN", { hour12: false })}
                  </div>
                </div>
                {status.is_local && (
                  <button
                    type="button"
                    title="撤销此设备"
                    onClick={() => void revokeOne(s.id)}
                    className="rounded p-1.5 text-subtle hover:bg-hover hover:text-red-500"
                  >
                    <Trash2 size={13} />
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
