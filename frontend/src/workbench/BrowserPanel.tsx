import { useEffect, useRef, useState } from "react";
import { ArrowLeft, ArrowRight, ExternalLink, Info, RotateCw } from "lucide-react";
import { storageSet } from "../lib/config";
import { getHost } from "../lib/desktop";
import { cn } from "../components/ui";
import { useWorkbench } from "./WorkbenchContext";

function normalize(u: string): string {
  const t = u.trim();
  if (!t) return t;
  if (/^[a-z][a-z0-9+.-]*:/i.test(t)) return t;
  if (/^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?/i.test(t)) return `http://${t}`;
  if (t.startsWith("/")) {
    const base = getHost()?.backendOrigin || window.location.origin;
    return new URL(t, base).toString();
  }
  return `https://${t}`;
}

/** 内置浏览器：iframe 加载，主要用于预览本地开发服务器和工作区里的网页 */
export function BrowserPanel() {
  const wb = useWorkbench();
  const [history, setHistory] = useState<string[]>([wb.browserUrl]);
  const [idx, setIdx] = useState(0);
  const [input, setInput] = useState(wb.browserUrl);
  const [reload, setReload] = useState(0);
  const [loading, setLoading] = useState(true);
  const first = useRef(true);

  // 从别处（例如 HTML 文件的「在浏览器标签中打开」）跳转过来
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    navigate(wb.browserUrl, false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wb.browserNonce]);

  const current = history[idx] ?? "";

  function navigate(raw: string, remember = true) {
    const url = normalize(raw);
    if (!url) return;
    setHistory((h) => [...h.slice(0, idx + 1), url]);
    setIdx((i) => i + 1);
    setInput(url);
    setLoading(true);
    if (remember) storageSet("studio.browser.url", url);
  }

  const go = (d: -1 | 1) => {
    const n = idx + d;
    if (n < 0 || n >= history.length) return;
    setIdx(n);
    setInput(history[n]);
    setLoading(true);
  };

  let sameOrigin = false;
  try {
    const targetOrigin = new URL(current, window.location.href).origin;
    const backendOrigin = getHost()?.backendOrigin ? new URL(getHost()!.backendOrigin!).origin : null;
    sameOrigin = targetOrigin === window.location.origin || (backendOrigin !== null && targetOrigin === backendOrigin);
  } catch {
    /* 非法地址 */
  }
  const external = /^https?:/i.test(current) && !sameOrigin;
  // 与本应用同源的页面（例如 /preview/ 下的工作区网页）绝不能保留同源身份，否则它能调用本地接口
  const sandbox = `allow-scripts allow-forms allow-popups allow-modals allow-downloads${sameOrigin ? "" : " allow-same-origin"}`;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex h-10 shrink-0 items-center gap-1 border-b border-line px-2">
        <NavBtn title="后退" disabled={idx === 0} onClick={() => go(-1)}>
          <ArrowLeft size={14} />
        </NavBtn>
        <NavBtn title="前进" disabled={idx >= history.length - 1} onClick={() => go(1)}>
          <ArrowRight size={14} />
        </NavBtn>
        <NavBtn
          title="刷新"
          onClick={() => {
            setReload((r) => r + 1);
            setLoading(true);
          }}
        >
          <RotateCw size={13} className={cn(loading && "animate-spin")} />
        </NavBtn>
        <form
          className="min-w-0 flex-1"
          onSubmit={(e) => {
            e.preventDefault();
            navigate(input);
          }}
        >
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onFocus={(e) => e.currentTarget.select()}
            placeholder="输入网址，例如 localhost:3000"
            spellCheck={false}
            className="h-7 w-full rounded-full border border-line bg-bg px-3 font-mono text-[12px] outline-none focus:border-fg/30"
          />
        </form>
        <button
          type="button"
          title="在外部浏览器打开"
          onClick={() => {
            const host = getHost();
            if (host?.openExternal) void host.openExternal(current);
            else window.open(current, "_blank", "noreferrer");
          }}
          className="shrink-0 rounded-md p-1.5 text-muted hover:bg-hover hover:text-fg"
        >
          <ExternalLink size={14} />
        </button>
      </div>
      {external && (
        <div className="flex shrink-0 items-center gap-1.5 border-b border-line bg-hover/50 px-3 py-1 text-[11px] text-subtle">
          <Info size={12} className="shrink-0" />
          很多外部网站禁止被嵌入显示，空白时请用右上角按钮在外部浏览器打开。内置浏览器最适合预览本地开发服务器。
        </div>
      )}
      <div className="relative min-h-0 flex-1 bg-white">
        {current ? (
          <iframe
            key={`${idx}-${reload}-${sandbox}`}
            title="内置浏览器"
            src={current}
            onLoad={() => setLoading(false)}
            sandbox={sandbox}
            className="h-full w-full border-0"
          />
        ) : (
          <div className="flex h-full items-center justify-center text-xs text-neutral-500">输入网址开始浏览</div>
        )}
      </div>
    </div>
  );
}

function NavBtn({ children, ...rest }: React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      {...rest}
      className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-muted hover:bg-hover hover:text-fg disabled:opacity-30 disabled:hover:bg-transparent"
    >
      {children}
    </button>
  );
}
