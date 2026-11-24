/** 主题：跟随系统 / 浅色 / 深色。通过 <html class="light|dark"> 覆盖系统设置。 */
import { storageGet, storageSet } from "./config";
import { getHost } from "./desktop";

export type ThemePref = "system" | "light" | "dark";
const KEY = "studio.theme";
const EVENT = "studio-theme";

export function getThemePref(): ThemePref {
  const v = storageGet(KEY);
  return v === "light" || v === "dark" ? v : "system";
}

function applyHostResolvedSystemClass(): boolean {
  const host = getHost();
  if (!host?.isDarkTheme) return false;
  const dark = host.isDarkTheme();
  const c = document.documentElement.classList;
  c.toggle("dark", dark);
  c.toggle("light", !dark);
  return true;
}

export function applyTheme(p: ThemePref, persist = true): void {
  const c = document.documentElement.classList;
  if (p === "system") {
    if (!applyHostResolvedSystemClass()) {
      c.remove("dark", "light");
    }
  } else {
    c.toggle("dark", p === "dark");
    c.toggle("light", p === "light");
  }
  if (persist) storageSet(KEY, p === "system" ? null : p);
  void getHost()?.setTheme(p);
  window.dispatchEvent(new Event(EVENT));
}

export function isDark(): boolean {
  const c = document.documentElement.classList;
  if (c.contains("dark")) return true;
  if (c.contains("light")) return false;
  const host = getHost();
  if (host?.isDarkTheme) return host.isDarkTheme();
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false;
}

/** 主题（手动或系统）变化时回调；返回取消订阅函数 */
export function onThemeChange(cb: () => void): () => void {
  const mq = window.matchMedia?.("(prefers-color-scheme: dark)");
  const host = getHost();
  const offHost = host?.onHostEvent?.((ev) => {
    if (ev.type !== "theme") return;
    if (getThemePref() === "system") {
      applyHostResolvedSystemClass();
    }
    cb();
  });
  window.addEventListener(EVENT, cb);
  mq?.addEventListener?.("change", cb);
  return () => {
    offHost?.();
    window.removeEventListener(EVENT, cb);
    mq?.removeEventListener?.("change", cb);
  };
}
