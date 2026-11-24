export interface BridgeInitPayload {
  platform: string;
  viewMode: "sidebar" | "panel";
  backendOrigin: string;
  initialWorkspace: string | null;
  isDark: boolean;
  storage: Record<string, string>;
}

/**
 * 生成注入 Webview <head> 的内联启动脚本：
 * 在前端 React 应用加载前挂载 window.studioDesktop（hostKind="vscode"），
 * 接管 HTTP/SSE 代理、持久化存储、主题同步、文件打开与宿主命令通道。
 */
export function createBridgeScript(init: BridgeInitPayload): string {
  const serialized = JSON.stringify(init).replace(/</g, "\\u003c");
  return `(function () {
  const vscode = acquireVsCodeApi();
  const INIT = ${serialized};
  const storage = Object.assign(Object.create(null), INIT.storage || {});
  let currentIsDark = Boolean(INIT.isDark);
  let nextId = 1;
  const pending = new Map();
  const streams = new Map();
  const hostListeners = new Set();
  const bufferedHostEvents = [];

  function invokeRpc(type, payload) {
    const id = "rpc_" + (nextId++);
    return new Promise((resolve, reject) => {
      pending.set(id, { resolve, reject });
      vscode.postMessage(Object.assign({ type, id }, payload || {}));
    });
  }

  function emitHostEvent(ev) {
    if (ev && ev.type === "theme" && typeof ev.isDark === "boolean") {
      currentIsDark = ev.isDark;
    }
    if (hostListeners.size === 0) {
      bufferedHostEvents.push(ev);
      return;
    }
    for (const cb of hostListeners) {
      try { cb(ev); } catch (_) {}
    }
  }

  window.addEventListener("message", (event) => {
    const msg = event.data;
    if (!msg || typeof msg !== "object") return;
    if (msg.type === "rpc:result") {
      const slot = pending.get(msg.id);
      if (!slot) return;
      pending.delete(msg.id);
      if (msg.error) slot.reject(new Error(String(msg.error)));
      else slot.resolve(msg.result);
    } else if (msg.type === "sse:event") {
      const slot = streams.get(msg.id);
      if (slot) slot.onEvent(msg.event, msg.data);
    } else if (msg.type === "sse:error") {
      const slot = streams.get(msg.id);
      if (slot) {
        streams.delete(msg.id);
        slot.onError();
      }
    } else if (msg.type === "sse:end") {
      const slot = streams.get(msg.id);
      if (slot) {
        streams.delete(msg.id);
        slot.onError();
      }
    } else if (msg.type === "host:event" && msg.event) {
      emitHostEvent(msg.event);
    }
  });

  window.studioDesktop = {
    isDesktop: true,
    hostKind: "vscode",
    viewMode: INIT.viewMode,
    platform: INIT.platform,
    backendOrigin: INIT.backendOrigin,
    initialWorkspace: INIT.initialWorkspace,
    minimize: async () => false,
    toggleMaximize: async () => false,
    close: async () => false,
    isMaximized: async () => false,
    onMaximizedChange: () => () => {},
    isFocused: async () => true,
    onFocusChange: () => () => {},
    getCapabilities: async () => ({
      hostKind: "vscode",
      platform: INIT.platform,
      mica: false,
      vibrancy: false,
      trafficLights: false,
      nativeFrame: true,
    }),
    setTaskbarState: (state) => invokeRpc("host:taskbarState", { state }),
    pickFolder: (defaultPath) => invokeRpc("host:pickFolder", { defaultPath: defaultPath || null }),
    setTheme: (theme) => invokeRpc("host:setTheme", { theme }),
    revealPath: (targetPath) => invokeRpc("host:revealPath", { targetPath }),
    openExternal: (url) => invokeRpc("host:openExternal", { url }),
    openInEditor: (filePath, line) => invokeRpc("host:openInEditor", { filePath, line }),
    restartBackend: () => invokeRpc("host:restartBackend", {}),
    isDarkTheme: () => currentIsDark,
    request: (reqPath, opts) => invokeRpc("api:request", { path: reqPath, opts }),
    openEventStream: (url, handlers) => {
      const id = "sse_" + (nextId++);
      streams.set(id, handlers);
      vscode.postMessage({ type: "sse:open", id, url });
      return () => {
        if (!streams.has(id)) return;
        streams.delete(id);
        vscode.postMessage({ type: "sse:close", id });
      };
    },
    storageGet: (key) => (Object.prototype.hasOwnProperty.call(storage, key) ? storage[key] : null),
    storageSet: (key, value) => {
      if (value == null) delete storage[key];
      else storage[key] = String(value);
      vscode.postMessage({ type: "storage:set", key, value: value == null ? null : String(value) });
    },
    onHostEvent: (cb) => {
      hostListeners.add(cb);
      if (bufferedHostEvents.length > 0) {
        const queued = bufferedHostEvents.splice(0, bufferedHostEvents.length);
        for (const ev of queued) {
          try { cb(ev); } catch (_) {}
        }
      }
      return () => hostListeners.delete(cb);
    },
  };

  vscode.postMessage({ type: "webview:ready" });
})();`;
}
