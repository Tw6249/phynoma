import { useState } from "react";
import { KeyRound, Loader2, ShieldCheck } from "lucide-react";
import { api } from "../lib/api";
import { Logo } from "./Logo";
import { Button } from "./ui";

export function RemoteAuthGate({ onAuthed }: { onAuthed: () => void }) {
  const [token, setToken] = useState("");
  const [label, setLabel] = useState(() => (/iphone|android|mobile/i.test(navigator.userAgent) ? "我的手机" : "远程浏览器"));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const submit = async () => {
    const t = token.trim();
    if (!t) return;
    setBusy(true);
    setErr(null);
    try {
      await api.redeemRemotePair(t, label.trim() || "远程设备");
      onAuthed();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex h-full min-h-screen w-full items-center justify-center bg-bg p-4 text-fg">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
        className="w-full max-w-[400px] space-y-4 rounded-2xl border border-hairline-strong bg-panel p-6 shadow-pop"
      >
        <div className="flex items-center gap-2.5">
          <Logo size={20} />
          <div>
            <h1 className="font-display text-[16px] font-semibold">Phynoma 远程配对验证</h1>
            <p className="text-[12px] text-subtle">请输入主机生成的一次性配对码，或直接打开完整配对链接。</p>
          </div>
        </div>

        {err && (
          <div className="rounded-xl border border-red-500/30 bg-red-500/[0.07] px-3 py-2 text-[12px] text-red-700 dark:text-red-300">
            {err}
          </div>
        )}

        <label className="block space-y-1">
          <span className="text-[12px] text-muted">一次性配对码</span>
          <div className="flex items-center gap-2 rounded-xl border border-hairline-strong bg-bg px-3">
            <KeyRound size={14} className="shrink-0 text-subtle" />
            <input
              autoFocus
              value={token}
              onChange={(e) => setToken(e.target.value)}
              placeholder="粘贴配对码…"
              className="h-9 min-w-0 flex-1 bg-transparent font-mono text-[13px] outline-none"
            />
          </div>
        </label>

        <label className="block space-y-1">
          <span className="text-[12px] text-muted">设备名称</span>
          <input
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            placeholder="例如 我的手机"
            className="h-9 w-full rounded-xl border border-hairline-strong bg-bg px-3 text-[13px] outline-none focus:border-accent"
          />
        </label>

        <Button type="submit" variant="primary" disabled={busy || !token.trim()} className="h-9 w-full justify-center">
          {busy ? <Loader2 size={14} className="animate-spin" /> : <ShieldCheck size={14} />}
          完成配对并连接主机
        </Button>
      </form>
    </div>
  );
}
