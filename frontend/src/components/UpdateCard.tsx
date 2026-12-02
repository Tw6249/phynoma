import { useEffect, useState } from "react";
import {
  ArrowDownToLine, CheckCircle2, ExternalLink, Loader2, RefreshCw, RotateCcw, ShieldCheck, Sparkles, X,
} from "lucide-react";
import { APP_VERSION, getDesktop, RELEASES_URL, type UpdateState } from "../lib/desktop";
import { Badge, Button, cn } from "./ui";

function formatBytes(n: number): string {
  if (!n || n <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let v = n;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v >= 10 || i === 0 ? v.toFixed(0) : v.toFixed(1)} ${units[i]}`;
}

export function UpdateCard({ onToast }: { onToast?: (msg: string) => void }) {
  const desk = getDesktop();
  const hasDesktopUpdater = Boolean(desk?.checkForUpdates && desk?.getUpdateState);
  const [state, setState] = useState<UpdateState | null>(null);
  const [webChecking, setWebChecking] = useState(false);
  const [webLatest, setWebLatest] = useState<{ version: string; url: string; newer: boolean } | null>(null);
  const [notesOpen, setNotesOpen] = useState(false);

  useEffect(() => {
    if (!hasDesktopUpdater || !desk) return;
    let alive = true;
    void desk.getUpdateState?.().then((s) => {
      if (alive && s) setState(s);
    });
    const off = desk.onUpdateState?.((s) => {
      if (alive) setState(s);
    });
    return () => {
      alive = false;
      off?.();
    };
  }, [desk, hasDesktopUpdater]);

  const openUrl = (url: string) => {
    if (desk?.openExternal) void desk.openExternal(url);
    else window.open(url, "_blank", "noopener,noreferrer");
  };

  const checkWeb = async () => {
    setWebChecking(true);
    try {
      const r = await fetch("https://api.github.com/repos/Tw6249/phynoma/releases/latest", {
        headers: { Accept: "application/vnd.github+json" },
      });
      if (r.status === 404) {
        setWebLatest({ version: APP_VERSION, url: RELEASES_URL, newer: false });
        onToast?.("当前已是最新版本");
        return;
      }
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const rel = (await r.json()) as { tag_name?: string; html_url?: string };
      const latest = (rel.tag_name || APP_VERSION).replace(/^v/i, "");
      const newer = latest !== APP_VERSION;
      setWebLatest({ version: latest, url: rel.html_url || RELEASES_URL, newer });
      onToast?.(newer ? `发现新版本 v${latest}` : "当前已是最新版本");
    } catch (e) {
      onToast?.(`检查更新失败：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setWebChecking(false);
    }
  };

  if (!hasDesktopUpdater) {
    return (
      <div className="rounded-xl border border-line bg-panel p-4 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Sparkles size={15} className="text-accent" />
            <span className="text-[13.5px] font-semibold text-fg">应用版本与更新</span>
            <Badge className="bg-soft font-mono text-muted">v{APP_VERSION}</Badge>
          </div>
          <div className="flex items-center gap-1.5">
            <Button variant="outline" size="sm" disabled={webChecking} onClick={() => void checkWeb()}>
              {webChecking ? <Loader2 size={13} className="animate-spin" /> : <RefreshCw size={13} />}
              检查更新
            </Button>
            <Button variant="ghost" size="sm" onClick={() => openUrl(webLatest?.url || RELEASES_URL)}>
              <ExternalLink size={13} />
              GitHub Releases
            </Button>
          </div>
        </div>
        <p className="text-[12px] leading-5 text-subtle">
          {webLatest?.newer
            ? `发现新版本 v${webLatest.version}，可前往 GitHub Releases 下载安装包覆盖升级；在独立桌面端中支持一键应用内下载与安装。`
            : "当前运行在浏览器模式；在独立 Electron 桌面端内支持一键检查、校验 SHA-256 并自动拉起安装升级。"}
        </p>
      </div>
    );
  }

  const st = state;
  const status = st?.status ?? "idle";
  const curVer = st?.currentVersion || APP_VERSION;

  return (
    <div className="rounded-xl border border-line bg-panel p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Sparkles size={15} className="text-accent" />
          <span className="text-[13.5px] font-semibold text-fg">应用版本与更新</span>
          <Badge className="bg-soft font-mono text-muted">v{curVer}</Badge>
          {status === "up-to-date" && (
            <Badge className="bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">已是最新</Badge>
          )}
          {(status === "available" || status === "downloaded") && st?.latestVersion && (
            <Badge className="bg-accent/15 text-accent">新版本 v{st.latestVersion}</Badge>
          )}
        </div>
        <div className="flex items-center gap-1.5">
          <Button
            variant="outline"
            size="sm"
            disabled={status === "checking" || status === "downloading" || status === "installing"}
            onClick={() => void desk?.checkForUpdates?.()}
          >
            <RefreshCw size={13} className={cn(status === "checking" && "animate-spin")} />
            {status === "checking" ? "检查中…" : "检查更新"}
          </Button>
          <Button variant="ghost" size="sm" onClick={() => openUrl(st?.releaseUrl || RELEASES_URL)}>
            <ExternalLink size={13} />
            发布页
          </Button>
        </div>
      </div>

      {status === "available" && st && (
        <div className="space-y-2.5 rounded-xl border border-accent/25 bg-accent/[0.05] p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="text-[13px] font-medium text-fg">
                发现新版本 {st.releaseName || `v${st.latestVersion}`}
              </div>
              <div className="mt-0.5 text-[11.5px] text-subtle">
                {st.assetName
                  ? `${st.assetName}${st.assetSize ? ` · ${formatBytes(st.assetSize)}` : ""}`
                  : "请点击右侧“发布页”手动选择适配的安装包"}
              </div>
            </div>
            <div className="flex items-center gap-1.5">
              {st.releaseNotes && (
                <Button variant="ghost" size="sm" onClick={() => setNotesOpen((v) => !v)}>
                  {notesOpen ? "收起日志" : "更新日志"}
                </Button>
              )}
              {st.assetUrl && (
                <Button variant="primary" size="sm" onClick={() => void desk?.downloadUpdate?.()}>
                  <ArrowDownToLine size={13} />
                  下载更新
                </Button>
              )}
            </div>
          </div>
          {notesOpen && st.releaseNotes && (
            <pre className="max-h-40 overflow-y-auto whitespace-pre-wrap rounded-lg border border-hairline bg-panel p-2.5 font-sans text-[12px] leading-5 text-muted">
              {st.releaseNotes}
            </pre>
          )}
        </div>
      )}

      {status === "downloading" && st && (
        <div className="space-y-2 rounded-xl border border-hairline bg-soft/45 p-3">
          <div className="flex items-center justify-between text-[12px]">
            <span className="font-medium text-fg">正在下载 {st.assetName}…</span>
            <div className="flex items-center gap-2 font-mono text-[11.5px] text-muted">
              <span>
                {formatBytes(st.downloadedBytes)}
                {st.assetSize ? ` / ${formatBytes(st.assetSize)}` : ""}
              </span>
              {st.bytesPerSecond > 0 && <span>{formatBytes(st.bytesPerSecond)}/s</span>}
              <span>{st.percent}%</span>
              <button
                type="button"
                title="取消下载"
                onClick={() => void desk?.cancelUpdateDownload?.()}
                className="rounded p-0.5 text-subtle hover:bg-hover hover:text-fg"
              >
                <X size={12.5} />
              </button>
            </div>
          </div>
          <div className="h-1.5 overflow-hidden rounded-full bg-line/70">
            <div
              className="h-full rounded-full bg-accent transition-[width] duration-200"
              style={{ width: `${Math.max(4, st.percent)}%` }}
            />
          </div>
        </div>
      )}

      {status === "downloaded" && st && (
        <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-xl border border-emerald-500/30 bg-emerald-500/[0.07] p-3">
          <div className="flex items-start gap-2">
            {st.sha256Verified ? (
              <ShieldCheck size={16} className="mt-0.5 shrink-0 text-emerald-600 dark:text-emerald-400" />
            ) : (
              <CheckCircle2 size={16} className="mt-0.5 shrink-0 text-emerald-600 dark:text-emerald-400" />
            )}
            <div>
              <div className="text-[13px] font-medium text-fg">
                v{st.latestVersion} 已下载就绪{st.sha256Verified ? "（SHA-256 校验通过）" : ""}
              </div>
              <div className="text-[11.5px] text-subtle">
                点击安装将自动停止本地后端并启动新版安装程序，你的所有会话、插件与设置都会完整保留。
              </div>
            </div>
          </div>
          <Button variant="primary" size="sm" onClick={() => void desk?.installUpdate?.()}>
            <RotateCcw size={13} />
            立即安装更新
          </Button>
        </div>
      )}

      {status === "installing" && (
        <div className="flex items-center gap-2 text-[12.5px] text-muted">
          <Loader2 size={14} className="animate-spin text-accent" />
          正在准备安装程序并退出当前窗口…
        </div>
      )}

      {status === "error" && st?.error && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/[0.07] px-3 py-2 text-[12px] text-red-700 dark:text-red-300">
          更新检查或下载失败：{st.error}
        </div>
      )}

      {status === "idle" && (
        <p className="text-[12px] text-subtle">
          从 GitHub Releases（<code className="font-mono">{st?.repo || "Tw6249/phynoma"}</code>）自动检查并校验安装包完整性，更新不会清除本地数据。
        </p>
      )}
    </div>
  );
}
