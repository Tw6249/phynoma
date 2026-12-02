/**
 * 工作台状态：右侧面板（文件 / 改动 / 浏览器 / 终端）与对话区之间共享。
 * 对话区里点文件路径、看改动、智能体改了文件，都通过这里通知右侧面板。
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, ApiError } from "../lib/api";
import { storageGet, storageSet } from "../lib/config";
import type { ComposerContextChip, FsFile, RunRow, Workspace } from "../lib/types";
import type { ToolStatus } from "../lib/runReducer";

export type PanelTab = "files" | "changes" | "hypotheses" | "browser" | "terminal" | "sidechat";

export interface OpenFile {
  path: string;
  file: FsFile | null;
  loading: boolean;
  error: string | null;
  draft: string | null; // 有未保存修改时为编辑中的内容
  mode: "preview" | "source";
  conflict: boolean; // 有未保存修改时磁盘上的文件被改了
  saving: boolean;
}

export interface AgentCommand {
  key: string;
  runId: string;
  command: string;
  output: string;
  exitCode?: number | null;
  status: ToolStatus;
  ts: number;
}

interface Workbench {
  workspace: Workspace | null;
  conversationId: string | null;
  runs: RunRow[];
  panelOpen: boolean;
  setPanelOpen: (open: boolean) => void;
  tab: PanelTab;
  setTab: (t: PanelTab) => void;
  width: number;
  setWidth: (w: number) => void;

  files: OpenFile[];
  activePath: string | null;
  setActivePath: (p: string | null) => void;
  openFile: (path: string) => void;
  closeFile: (path: string) => void;
  setDraft: (path: string, draft: string | null) => void;
  setMode: (path: string, mode: "preview" | "source") => void;
  reloadFile: (path: string) => Promise<void>;
  saveFile: (path: string, force?: boolean) => Promise<"ok" | "conflict" | "error">;

  treeVersion: number;
  fileChanged: (path: string) => void;
  refreshAll: () => void;

  changesFocus: { runId: string | null; path: string | null; nonce: number };
  openChanges: (runId?: string | null, path?: string | null) => void;
  changesVersion: number;

  hypothesesVersion: number;
  hypothesesChanged: () => void;
  openHypotheses: () => void;
  seedResearch: (prompt: string) => void;

  browserUrl: string;
  browserNonce: number;
  openBrowser: (url: string) => void;

  agentCommands: Record<string, AgentCommand[]>;
  reportCommands: (runId: string, cmds: AgentCommand[]) => void;
  openTerminal: () => void;
  attachTerminalStream: (termId: string, command: string) => void;
  externalTerminalTrigger: { id: string; command: string; nonce: number } | null;

  contextChips: ComposerContextChip[];
  addContextChip: (chip: Omit<ComposerContextChip, "id">) => void;
  removeContextChip: (id: string) => void;
  clearContextChips: () => void;

  sideChatFocus: { question?: string; sideChatId?: string; nonce: number };
  openSideChat: (opts?: { question?: string; sideChatId?: string }) => void;

  gitVersion: number;
  bumpGit: () => void;

  toast: (msg: string) => void;
}

const Ctx = createContext<Workbench | null>(null);

const OPEN_KEY = "studio.panel.open";
const TAB_KEY = "studio.panel.tab";
const WIDTH_KEY = "studio.panel.width";
const URL_KEY = "studio.browser.url";

const PREVIEW_EXT = /\.(md|markdown|mdx|html?)$/i;

export function WorkbenchProvider({
  workspace, conversationId, runs, onToast, onSeedResearch, children,
}: {
  workspace: Workspace | null;
  conversationId: string | null;
  runs: RunRow[];
  onToast: (m: string) => void;
  onSeedResearch?: (prompt: string) => void;
  children: ReactNode;
}) {
  const [panelOpen, setPanelOpenState] = useState(() => storageGet(OPEN_KEY) === "open");
  const [tab, setTabState] = useState<PanelTab>(() => (storageGet(TAB_KEY) as PanelTab) || "files");
  const [width, setWidthState] = useState(() => {
    const w = Number(storageGet(WIDTH_KEY));
    return Number.isFinite(w) && w >= 320 ? w : 560;
  });
  const [files, setFiles] = useState<OpenFile[]>([]);
  const [activePath, setActivePath] = useState<string | null>(null);
  const [treeVersion, setTreeVersion] = useState(0);
  const [changesVersion, setChangesVersion] = useState(0);
  const [hypothesesVersion, setHypothesesVersion] = useState(0);
  const [changesFocus, setChangesFocus] = useState<Workbench["changesFocus"]>({ runId: null, path: null, nonce: 0 });
  const [browserUrl, setBrowserUrl] = useState(() => storageGet(URL_KEY) || "http://localhost:5173");
  const [browserNonce, setBrowserNonce] = useState(0);
  const [agentCommands, setAgentCommands] = useState<Record<string, AgentCommand[]>>({});
  const [contextChips, setContextChips] = useState<ComposerContextChip[]>([]);
  const [sideChatFocus, setSideChatFocus] = useState<Workbench["sideChatFocus"]>({ nonce: 0 });
  const [externalTerminalTrigger, setExternalTerminalTrigger] = useState<Workbench["externalTerminalTrigger"]>(null);
  const [gitVersion, setGitVersion] = useState(0);
  const filesRef = useRef(files);
  filesRef.current = files;
  const wsId = workspace?.id ?? null;
  const wsRef = useRef(wsId);
  wsRef.current = wsId;

  const setPanelOpen = useCallback((open: boolean) => {
    setPanelOpenState(open);
    storageSet(OPEN_KEY, open ? "open" : "closed");
  }, []);
  const setTab = useCallback((t: PanelTab) => {
    setTabState(t);
    storageSet(TAB_KEY, t);
  }, []);
  const setWidth = useCallback((w: number) => {
    setWidthState(w);
    storageSet(WIDTH_KEY, String(Math.round(w)));
  }, []);

  // 切换到另一个工作区时关闭所有文件标签（切到「无工作区」再切回来则保留）
  const lastRealWs = useRef<string | null>(wsId);
  useEffect(() => {
    if (wsId && wsId !== lastRealWs.current) {
      setFiles([]);
      setActivePath(null);
      lastRealWs.current = wsId;
    }
    setTreeVersion((v) => v + 1);
  }, [wsId]);

  const patch = useCallback((path: string, p: Partial<OpenFile>) => {
    setFiles((fs) => fs.map((f) => (f.path === path ? { ...f, ...p } : f)));
  }, []);

  const load = useCallback(async (path: string) => {
    const ws = wsRef.current;
    if (!ws) return;
    patch(path, { loading: true, error: null });
    try {
      const file = await api.file(ws, path);
      if (wsRef.current !== ws) return;
      patch(path, { file, loading: false, error: null, draft: null, conflict: false });
    } catch (e) {
      patch(path, { loading: false, error: e instanceof Error ? e.message : String(e) });
    }
  }, [patch]);

  const openFile = useCallback((path: string) => {
    if (!wsRef.current) {
      onToast("当前会话没有绑定工作区");
      return;
    }
    const clean = path.replace(/\\/g, "/").replace(/^\.\//, "").replace(/^\/+/, "");
    setPanelOpen(true);
    setTab("files");
    setActivePath(clean);
    if (!filesRef.current.some((f) => f.path === clean)) {
      setFiles((fs) => [
        ...fs,
        {
          path: clean, file: null, loading: true, error: null, draft: null, conflict: false, saving: false,
          mode: PREVIEW_EXT.test(clean) ? "preview" : "source",
        },
      ]);
      void load(clean);
    }
  }, [load, onToast, setPanelOpen, setTab]);

  const closeFile = useCallback((path: string) => {
    setFiles((fs) => {
      const i = fs.findIndex((f) => f.path === path);
      const next = fs.filter((f) => f.path !== path);
      setActivePath((cur) => (cur === path ? (next[Math.min(i, next.length - 1)]?.path ?? null) : cur));
      return next;
    });
  }, []);

  const setDraft = useCallback((path: string, draft: string | null) => patch(path, { draft }), [patch]);
  const setMode = useCallback((path: string, mode: "preview" | "source") => patch(path, { mode }), [patch]);

  const saveFile = useCallback(async (path: string, force = false): Promise<"ok" | "conflict" | "error"> => {
    const ws = wsRef.current;
    const f = filesRef.current.find((x) => x.path === path);
    if (!ws || !f || f.draft == null) return "ok";
    patch(path, { saving: true });
    try {
      const r = await api.saveFile(ws, path, f.draft, force ? null : f.file?.mtime ?? null);
      const file: FsFile = { ...(f.file ?? { path, kind: "text", size: 0 }), content: f.draft, mtime: r.mtime, size: f.draft.length } as FsFile;
      patch(path, { file, draft: null, saving: false, conflict: false });
      setTreeVersion((v) => v + 1);
      return "ok";
    } catch (e) {
      patch(path, { saving: false });
      if (e instanceof ApiError && e.status === 409) {
        patch(path, { conflict: true });
        return "conflict";
      }
      onToast(`保存失败：${e instanceof Error ? e.message : String(e)}`);
      return "error";
    }
  }, [onToast, patch]);

  const fileChanged = useCallback((path: string) => {
    setTreeVersion((v) => v + 1);
    setChangesVersion((v) => v + 1);
    setGitVersion((v) => v + 1);
    if (!path) {
      // path 为空：命令可能改了任何文件，重新检查所有已打开的标签
      for (const f of filesRef.current) {
        if (f.draft == null) void load(f.path);
      }
      return;
    }
    const clean = path.replace(/\\/g, "/");
    const f = filesRef.current.find((x) => x.path === clean);
    if (!f) return;
    if (f.draft == null) void load(clean);
    else patch(clean, { conflict: true });
  }, [load, patch]);

  const refreshAll = useCallback(() => {
    setTreeVersion((v) => v + 1);
    setChangesVersion((v) => v + 1);
    setHypothesesVersion((v) => v + 1);
    setGitVersion((v) => v + 1);
    for (const f of filesRef.current) if (f.draft == null) void load(f.path);
  }, [load]);

  const hypothesesChanged = useCallback(() => {
    setHypothesesVersion((v) => v + 1);
  }, []);

  const openHypotheses = useCallback(() => {
    setPanelOpen(true);
    setTab("hypotheses");
    setHypothesesVersion((v) => v + 1);
  }, [setPanelOpen, setTab]);

  const seedResearch = useCallback(
    (prompt: string) => {
      onSeedResearch?.(prompt);
    },
    [onSeedResearch],
  );

  const openChanges = useCallback((runId: string | null = null, path: string | null = null) => {
    setPanelOpen(true);
    setTab("changes");
    setChangesFocus((c) => ({ runId, path, nonce: c.nonce + 1 }));
  }, [setPanelOpen, setTab]);

  const openBrowser = useCallback((url: string) => {
    setBrowserUrl(url);
    storageSet(URL_KEY, url);
    setBrowserNonce((n) => n + 1);
    setPanelOpen(true);
    setTab("browser");
  }, [setPanelOpen, setTab]);

  const reportCommands = useCallback((runId: string, cmds: AgentCommand[]) => {
    setAgentCommands((prev) => {
      const old = prev[runId];
      if (old && old.length === cmds.length && old.every((c, i) => c.output === cmds[i].output && c.status === cmds[i].status && c.exitCode === cmds[i].exitCode)) {
        return prev;
      }
      return { ...prev, [runId]: cmds };
    });
  }, []);

  const openTerminal = useCallback(() => {
    setPanelOpen(true);
    setTab("terminal");
  }, [setPanelOpen, setTab]);

  const attachTerminalStream = useCallback((id: string, command: string) => {
    setExternalTerminalTrigger({ id, command, nonce: Date.now() + Math.random() });
    setPanelOpen(true);
    setTab("terminal");
  }, [setPanelOpen, setTab]);

  const addContextChip = useCallback((chip: Omit<ComposerContextChip, "id">) => {
    const id = `chip-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    setContextChips((prev) => [...prev.slice(-19), { ...chip, id }]);
  }, []);

  const removeContextChip = useCallback((id: string) => {
    setContextChips((prev) => prev.filter((c) => c.id !== id));
  }, []);

  const clearContextChips = useCallback(() => {
    setContextChips([]);
  }, []);

  const openSideChat = useCallback((opts?: { question?: string; sideChatId?: string }) => {
    setPanelOpen(true);
    setTab("sidechat");
    setSideChatFocus((prev) => ({
      question: opts?.question,
      sideChatId: opts?.sideChatId,
      nonce: prev.nonce + 1,
    }));
  }, [setPanelOpen, setTab]);

  const bumpGit = useCallback(() => {
    setGitVersion((v) => v + 1);
    setChangesVersion((v) => v + 1);
  }, []);

  const value = useMemo<Workbench>(() => ({
    workspace, conversationId, runs, panelOpen, setPanelOpen, tab, setTab, width, setWidth,
    files, activePath, setActivePath, openFile, closeFile, setDraft, setMode, reloadFile: load, saveFile,
    treeVersion, fileChanged, refreshAll, changesFocus, openChanges, changesVersion,
    hypothesesVersion, hypothesesChanged, openHypotheses, seedResearch,
    browserUrl, browserNonce, openBrowser, agentCommands, reportCommands, openTerminal,
    attachTerminalStream, externalTerminalTrigger,
    contextChips, addContextChip, removeContextChip, clearContextChips,
    sideChatFocus, openSideChat, gitVersion, bumpGit,
    toast: onToast,
  }), [
    workspace, conversationId, runs, panelOpen, setPanelOpen, tab, setTab, width, setWidth, files, activePath, openFile, closeFile,
    setDraft, setMode, load, saveFile, treeVersion, fileChanged, refreshAll, changesFocus, openChanges,
    changesVersion, hypothesesVersion, hypothesesChanged, openHypotheses, seedResearch,
    browserUrl, browserNonce, openBrowser, agentCommands, reportCommands, openTerminal,
    attachTerminalStream, externalTerminalTrigger,
    contextChips, addContextChip, removeContextChip, clearContextChips,
    sideChatFocus, openSideChat, gitVersion, bumpGit, onToast,
  ]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useWorkbench(): Workbench {
  const v = useContext(Ctx);
  if (!v) throw new Error("useWorkbench 必须在 WorkbenchProvider 内使用");
  return v;
}
