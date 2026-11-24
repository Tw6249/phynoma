import { useEffect, useState } from "react";
import { Copy, Minus, Square, X } from "lucide-react";
import { getDesktop, isMacPlatform } from "../lib/desktop";

export function WindowControls() {
  const desk = getDesktop();
  const [maximized, setMaximized] = useState(false);
  const [hidden, setHidden] = useState(() => isMacPlatform());

  useEffect(() => {
    if (!desk) return;
    void desk.isMaximized().then(setMaximized).catch(() => undefined);
    void desk.getCapabilities?.().then((caps) => {
      if (caps?.trafficLights || caps?.nativeFrame) setHidden(true);
    }).catch(() => undefined);
    return desk.onMaximizedChange(setMaximized);
  }, [desk]);

  if (!desk || hidden) return null;

  return (
    <div className="app-no-drag ml-1.5 flex h-full shrink-0 items-stretch border-l border-line/60 pl-1">
      <button
        type="button"
        aria-label="最小化"
        onClick={() => void desk.minimize()}
        className="flex h-full w-10 items-center justify-center text-muted transition-colors hover:bg-hover hover:text-fg"
      >
        <Minus size={14} strokeWidth={1.75} />
      </button>
      <button
        type="button"
        aria-label={maximized ? "向下还原" : "最大化"}
        onClick={() => void desk.toggleMaximize()}
        className="flex h-full w-10 items-center justify-center text-muted transition-colors hover:bg-hover hover:text-fg"
      >
        {maximized ? <Copy size={12.5} strokeWidth={1.75} className="-scale-x-100" /> : <Square size={12} strokeWidth={1.75} />}
      </button>
      <button
        type="button"
        aria-label="关闭"
        onClick={() => void desk.close()}
        className="flex h-full w-10 items-center justify-center text-muted transition-colors hover:bg-[#e81123] hover:text-white"
      >
        <X size={15} strokeWidth={1.75} />
      </button>
    </div>
  );
}
