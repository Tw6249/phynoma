const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("studioDesktop", {
  isDesktop: true,
  hostKind: "electron",
  platform: process.platform,
  minimize: () => ipcRenderer.invoke("studio:window-action", "minimize"),
  toggleMaximize: () => ipcRenderer.invoke("studio:window-action", "toggleMaximize"),
  close: () => ipcRenderer.invoke("studio:window-action", "close"),
  isMaximized: () => ipcRenderer.invoke("studio:window-action", "isMaximized"),
  onMaximizedChange: (cb) => {
    const handler = (_event, maximized) => cb(Boolean(maximized));
    ipcRenderer.on("studio:maximized", handler);
    return () => ipcRenderer.removeListener("studio:maximized", handler);
  },
  isFocused: () => ipcRenderer.invoke("studio:is-focused"),
  onFocusChange: (cb) => {
    const handler = (_event, focused) => cb(Boolean(focused));
    ipcRenderer.on("studio:focus", handler);
    return () => ipcRenderer.removeListener("studio:focus", handler);
  },
  getCapabilities: () => ipcRenderer.invoke("studio:capabilities"),
  setTaskbarState: (state) => ipcRenderer.invoke("studio:taskbar-state", state),
  pickFolder: (defaultPath) => ipcRenderer.invoke("studio:pick-folder", defaultPath || null),
  setTheme: (theme) => ipcRenderer.invoke("studio:set-theme", theme),
  revealPath: (targetPath) => ipcRenderer.invoke("studio:reveal-path", targetPath),
  openExternal: (url) => ipcRenderer.invoke("studio:open-external", url),
  retryBackend: () => ipcRenderer.invoke("studio:retry-backend"),
  getUpdateState: () => ipcRenderer.invoke("studio:update-state"),
  checkForUpdates: () => ipcRenderer.invoke("studio:update-check"),
  downloadUpdate: () => ipcRenderer.invoke("studio:update-download"),
  cancelUpdateDownload: () => ipcRenderer.invoke("studio:update-cancel"),
  installUpdate: () => ipcRenderer.invoke("studio:update-install"),
  onUpdateState: (cb) => {
    const handler = (_event, state) => cb(state);
    ipcRenderer.on("studio:update-state", handler);
    return () => ipcRenderer.removeListener("studio:update-state", handler);
  },
});
