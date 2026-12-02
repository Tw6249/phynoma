import type { ThemePref } from "./theme";

export type TaskbarState = "idle" | "running" | "attention";
export type HostKind = "electron" | "vscode" | "web";
export type HostViewMode = "window" | "sidebar" | "panel";

export interface DesktopCapabilities {
  hostKind?: HostKind;
  platform?: string;
  mica: boolean;
  vibrancy?: boolean;
  trafficLights?: boolean;
  nativeFrame?: boolean;
}

export type UpdateStatus =
  | "idle"
  | "checking"
  | "available"
  | "up-to-date"
  | "downloading"
  | "downloaded"
  | "installing"
  | "error";

export interface UpdateState {
  status: UpdateStatus;
  currentVersion: string;
  latestVersion: string | null;
  releaseName: string | null;
  releaseNotes: string;
  releaseUrl: string;
  publishedAt: string | null;
  assetName: string | null;
  assetUrl: string | null;
  assetSize: number;
  downloadedBytes: number;
  percent: number;
  bytesPerSecond: number;
  downloadedPath: string | null;
  sha256Verified: boolean;
  canAutoInstall: boolean;
  checkedAt: number | null;
  error: string | null;
  repo: string;
}

export const APP_VERSION = "0.3.2";
export const RELEASES_URL = "https://github.com/Tw6249/phynoma/releases";

export type HostEvent =
  | { type: "theme"; isDark: boolean }
  | { type: "workspace"; path: string | null }
  | { type: "seedComposer"; text: string; append?: boolean; focus?: boolean }
  | { type: "command"; command: "newChat" | "openSettings" | "focusComposer" | "toggleSidebar" | "togglePanel" };

export interface HostHttpResponse {
  status: number;
  statusText: string;
  bodyText: string;
}

export interface StudioDesktopBridge {
  isDesktop: boolean;
  hostKind?: "electron" | "vscode";
  viewMode?: HostViewMode;
  platform: string;
  backendOrigin?: string;
  initialWorkspace?: string | null;
  minimize: () => Promise<boolean>;
  toggleMaximize: () => Promise<boolean>;
  close: () => Promise<boolean>;
  isMaximized: () => Promise<boolean>;
  onMaximizedChange: (cb: (maximized: boolean) => void) => () => void;
  isFocused?: () => Promise<boolean>;
  onFocusChange?: (cb: (focused: boolean) => void) => () => void;
  getCapabilities?: () => Promise<DesktopCapabilities>;
  setTaskbarState?: (state: TaskbarState) => Promise<void>;
  pickFolder: (defaultPath?: string | null) => Promise<string | null>;
  setTheme: (theme: ThemePref) => Promise<void>;
  revealPath: (targetPath: string) => Promise<void>;
  openExternal: (url: string) => Promise<void>;
  openInEditor?: (filePath: string, line?: number) => Promise<void>;
  restartBackend?: () => Promise<void>;
  isDarkTheme?: () => boolean;
  request?: (
    path: string,
    opts: { method: string; headers?: Record<string, string>; body?: string },
  ) => Promise<HostHttpResponse>;
  openEventStream?: (
    url: string,
    handlers: { onEvent: (type: string, data: string) => void; onError: () => void },
  ) => () => void;
  storageGet?: (key: string) => string | null;
  storageSet?: (key: string, value: string | null) => void;
  onHostEvent?: (cb: (ev: HostEvent) => void) => () => void;
  getUpdateState?: () => Promise<UpdateState>;
  checkForUpdates?: () => Promise<UpdateState>;
  downloadUpdate?: () => Promise<UpdateState>;
  cancelUpdateDownload?: () => Promise<UpdateState>;
  installUpdate?: () => Promise<UpdateState>;
  onUpdateState?: (cb: (state: UpdateState) => void) => () => void;
}

declare global {
  interface Window {
    studioDesktop?: StudioDesktopBridge;
  }
}

/** 返回任何已注入的原生宿主桥（Electron 桌面端或 VS Code 插件）。 */
export function getHost(): StudioDesktopBridge | null {
  return typeof window !== "undefined" && window.studioDesktop ? window.studioDesktop : null;
}

/** 仅在独立 Electron 桌面窗口内返回宿主桥（用于窗口控制、Mica/Vibrancy 等桌面特性）。 */
export function getDesktop(): StudioDesktopBridge | null {
  const host = getHost();
  if (!host || !host.isDesktop || host.hostKind === "vscode") return null;
  return host;
}

export const isDesktopApp = (): boolean => getDesktop() !== null;

export const isVscodeHost = (): boolean => getHost()?.hostKind === "vscode";

export function getPlatform(): string {
  const host = getHost();
  if (host?.platform) return host.platform;
  if (typeof navigator !== "undefined") {
    const p = (navigator.platform || navigator.userAgent || "").toLowerCase();
    if (p.includes("mac")) return "darwin";
    if (p.includes("linux")) return "linux";
  }
  return "win32";
}

export const isMacPlatform = (): boolean => getPlatform() === "darwin";

export const MOD_KEY = isMacPlatform() ? "⌘" : "Ctrl";

export function modKbd(rest: string): string {
  return `${MOD_KEY} ${rest}`;
}

export function modKeys(...rest: string[]): string[] {
  return [MOD_KEY, ...rest];
}
