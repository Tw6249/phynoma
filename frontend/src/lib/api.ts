import type {
  BrowseResult, Conversation, EngineInfo, EngineSettings, ExecutionSpec, ExperimentPlan, FileChange, FsEntry, FsFile,
  GitBranch, GitCommit, GitStatus, Health,
  GatewayBudget, GatewayGroup, GatewayImportPreview, GatewayImportSummary, GatewayProvider,
  GatewayState, GatewayWebSearch, LifecycleState, LocalMagpieInfo,
  PluginAuthStartResult, PluginProviderInfo, PluginsState, PluginUsageResult,
  ProjectConfig, ProjectScript, QueuedMessage, RemotePairingResult, RemoteStatus,
  HypothesisItem, HypothesisStatus, ImageAttachment, ModelInfo, ModeRecord, ModeSpec, Preset, Quota, RunConfig, RunEvent, RunRow,
  Workspace, WorktreeItem,
} from "./types";
import { getHost } from "./desktop";

export class ApiError extends Error {
  constructor(message: string, public status: number, public body?: unknown) {
    super(message);
  }
}

/** 所有非 GET 请求都带 X-Studio-Client 头（后端据此拒绝跨站请求） */
async function req<T>(path: string, init?: RequestInit & { json?: unknown }): Promise<T> {
  const { json, ...rest } = init ?? {};
  const method = (rest.method ?? "GET").toUpperCase();
  const headers: Record<string, string> = {
    ...(json !== undefined ? { "Content-Type": "application/json" } : {}),
    ...(method !== "GET" && method !== "HEAD" ? { "X-Studio-Client": "1" } : {}),
    ...((rest.headers as Record<string, string> | undefined) ?? {}),
  };
  const bodyStr = json !== undefined ? JSON.stringify(json) : (typeof rest.body === "string" ? rest.body : undefined);

  const host = getHost();
  if (host?.request) {
    const res = await host.request(path, { method, headers, body: bodyStr });
    if (res.status < 200 || res.status >= 300) {
      let msg = `${res.status} ${res.statusText}`;
      let body: unknown;
      try {
        body = JSON.parse(res.bodyText);
        const detail = (body as { detail?: unknown })?.detail;
        if (detail) msg = typeof detail === "string" ? detail : JSON.stringify(detail);
      } catch {
        /* 非 JSON 响应 */
      }
      throw new ApiError(msg, res.status, body);
    }
    return (res.bodyText ? JSON.parse(res.bodyText) : {}) as T;
  }

  const res = await fetch(path, {
    ...rest,
    headers,
    body: bodyStr ?? rest.body,
  });
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    let body: unknown;
    try {
      body = await res.json();
      const detail = (body as { detail?: unknown })?.detail;
      if (detail) msg = typeof detail === "string" ? detail : JSON.stringify(detail);
      if (res.status === 401 && (body as { code?: string })?.code === "remote_auth_required") {
        window.dispatchEvent(new Event("studio-remote-auth-required"));
      }
    } catch {
      /* 非 JSON 响应 */
    }
    throw new ApiError(msg, res.status, body);
  }
  return res.json() as Promise<T>;
}

/** 订阅后端 SSE 事件流：浏览器/Electron 走原生 EventSource，VS Code Webview 走宿主桥代理。 */
export function subscribeEventStream(
  url: string,
  eventTypes: readonly string[],
  onEvent: (type: string, data: string) => void,
  onError: () => void,
): () => void {
  const host = getHost();
  if (host?.openEventStream) {
    const allowed = new Set(eventTypes);
    return host.openEventStream(url, {
      onEvent: (type, data) => {
        if (allowed.has(type)) onEvent(type, data);
      },
      onError,
    });
  }
  const es = new EventSource(url);
  for (const t of eventTypes) {
    es.addEventListener(t, ((e: MessageEvent) => onEvent(t, e.data)) as EventListener);
  }
  es.onerror = onError;
  return () => es.close();
}

const q = (params: Record<string, string | number | undefined | null>) =>
  Object.entries(params)
    .filter(([, v]) => v !== undefined && v !== null)
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`)
    .join("&");

export const api = {
  health: () => req<Health>("/api/health"),
  models: (refresh = false) => req<{ models: ModelInfo[] }>(`/api/models${refresh ? "?refresh=true" : ""}`),
  quotas: () => req<{ data: Quota[] }>("/api/quotas"),
  defaults: () => req<RunConfig>("/api/defaults"),
  modes: () => req<{ modes: ModeSpec[] }>("/api/modes"),

  presets: () => req<{ presets: Preset[] }>("/api/presets"),
  savePreset: (name: string, config: RunConfig) =>
    req<{ ok: boolean }>(`/api/presets/${encodeURIComponent(name)}`, { method: "PUT", json: { config } }),
  deletePreset: (name: string) =>
    req<{ ok: boolean }>(`/api/presets/${encodeURIComponent(name)}`, { method: "DELETE" }),

  conversations: (includeArchived = true) =>
    req<{ conversations: Conversation[] }>(`/api/conversations?include_archived=${includeArchived ? "1" : "0"}`),
  searchConversations: (query: string, includeArchived = false, limit = 30) =>
    req<{ conversations: Conversation[] }>(`/api/conversations/search?${q({ q: query, include_archived: includeArchived ? 1 : 0, limit })}`),
  createConversation: (workspace?: string | null, title = "新会话") =>
    req<Conversation>("/api/conversations", {
      method: "POST", json: workspace ? { title, workspace } : { title },
    }),
  conversation: (cid: string, includeEvents = true) =>
    req<{
      conversation: Conversation;
      runs: RunRow[];
      queue?: QueuedMessage[];
      side_chats?: Conversation[];
      events_by_run?: Record<string, RunEvent[]>;
    }>(
      `/api/conversations/${cid}${includeEvents ? "?include_events=1" : ""}`,
    ),
  renameConversation: (cid: string, title: string) =>
    req<{ ok: boolean }>(`/api/conversations/${cid}`, { method: "PATCH", json: { title } }),
  setConversationWorkspace: (cid: string, workspace: string | null) =>
    req<{ ok: boolean }>(`/api/conversations/${cid}`, { method: "PATCH", json: { workspace: workspace ?? "" } }),
  patchConversation: (
    cid: string,
    patch: {
      title?: string;
      workspace?: string;
      pinned?: boolean;
      lifecycle_state?: LifecycleState;
      snooze_until?: number | null;
      goal_text?: string | null;
      goal_status?: "active" | "paused" | "completed" | "" | null;
    },
  ) =>
    req<{ ok: boolean; conversation?: Conversation | null; stopped_terminals?: string[]; settle_scripts?: string[] }>(
      `/api/conversations/${cid}`,
      { method: "PATCH", json: patch },
    ),
  generateTitle: (cid: string) =>
    req<{ title: string }>(`/api/conversations/${cid}/generate-title`, { method: "POST" }),
  sideChats: (cid: string) => req<{ side_chats: Conversation[] }>(`/api/conversations/${cid}/side-chats`),
  createSideChat: (cid: string, opts: { title?: string; question?: string; config?: RunConfig }) =>
    req<{ side_chat: Conversation; run_id: string | null }>(`/api/conversations/${cid}/side-chats`, {
      method: "POST",
      json: opts,
    }),

  // ---------- 服务端消息队列 ----------
  queue: (cid: string) => req<{ queue: QueuedMessage[] }>(`/api/conversations/${cid}/queue`),
  enqueueMessage: (cid: string, message: string, config: RunConfig, attachments: string[] = [], images: ImageAttachment[] = []) =>
    req<{ item: QueuedMessage; queue: QueuedMessage[] }>(`/api/conversations/${cid}/queue`, {
      method: "POST",
      json: { message, config, attachments, images },
    }),
  updateQueuedMessage: (cid: string, qid: string, message: string) =>
    req<{ item: QueuedMessage; queue: QueuedMessage[] }>(`/api/conversations/${cid}/queue/${encodeURIComponent(qid)}`, {
      method: "PATCH",
      json: { message },
    }),
  deleteQueuedMessage: (cid: string, qid: string) =>
    req<{ ok: boolean; queue: QueuedMessage[] }>(`/api/conversations/${cid}/queue/${encodeURIComponent(qid)}`, {
      method: "DELETE",
    }),
  steerQueuedMessage: (cid: string, qid: string) =>
    req<{ action: "steered" | "started"; run_id: string; queue: QueuedMessage[] }>(
      `/api/conversations/${cid}/queue/${encodeURIComponent(qid)}/steer`,
      { method: "POST" },
    ),
  resumeQueue: (cid: string) =>
    req<{ started: boolean; run_id: string | null; queue: QueuedMessage[] }>(`/api/conversations/${cid}/queue/resume`, {
      method: "POST",
    }),

  // ---------- 多执行引擎 ----------
  engines: () => req<{ engines: EngineInfo[]; settings: EngineSettings }>("/api/engines"),
  saveEngineSettings: (settings: EngineSettings) =>
    req<{ settings: EngineSettings; engines: EngineInfo[] }>("/api/settings/engines", {
      method: "PUT",
      json: settings,
    }),

  // ---------- 内置 Git 交付与多源 Diff ----------
  gitStatus: (ws: string) => req<GitStatus>(`/api/git/status?${q({ ws })}`),
  gitBranches: (ws: string) => req<{ current: string | null; branches: GitBranch[] }>(`/api/git/branches?${q({ ws })}`),
  gitCheckout: (ws: string, branch: string, opts?: { create?: boolean; base_ref?: string }) =>
    req<GitStatus>("/api/git/checkout", { method: "POST", json: { ws, branch, ...opts } }),
  gitUncommitted: (ws: string) => req<{ changes: FileChange[] }>(`/api/git/diff/uncommitted?${q({ ws })}`),
  gitBranchDiff: (ws: string, base?: string | null) =>
    req<{ base_ref: string | null; merge_base: string | null; changes: FileChange[] }>(`/api/git/diff/branch?${q({ ws, base })}`),
  gitCommits: (ws: string, limit = 50) => req<{ commits: GitCommit[] }>(`/api/git/commits?${q({ ws, limit })}`),
  gitCommitDiff: (ws: string, sha: string) =>
    req<GitCommit & { changes: FileChange[] }>(`/api/git/commits/${encodeURIComponent(sha)}?${q({ ws })}`),
  gitCommit: (ws: string, message: string, opts?: { paths?: string[]; stage_all?: boolean }) =>
    req<{ ok: boolean; sha: string; short_sha: string; branch: string | null; message: string; status: GitStatus }>(
      "/api/git/commit",
      { method: "POST", json: { ws, message, stage_all: true, ...opts } },
    ),
  gitPush: (ws: string, setUpstream = true) =>
    req<{ ok: boolean; branch: string; output: string; status: GitStatus }>("/api/git/push", {
      method: "POST",
      json: { ws, set_upstream: setUpstream },
    }),
  gitCreatePr: (ws: string, title: string, body: string, opts?: { base?: string; draft?: boolean; auto_push?: boolean }) =>
    req<{ ok: boolean; url: string; output: string }>("/api/git/pr", {
      method: "POST",
      json: { ws, title, body, auto_push: true, ...opts },
    }),
  gitGenerateMessage: (ws: string, kind: "commit" | "pr", opts?: { model?: string; base?: string }) =>
    req<{ message?: string; title?: string; body?: string }>("/api/git/generate-message", {
      method: "POST",
      json: { ws, kind, ...opts },
    }),

  // ---------- 项目配置（phynoma.json / t3.json）与动作脚本 ----------
  workspaceConfig: (wsId: string) => req<ProjectConfig>(`/api/workspaces/${encodeURIComponent(wsId)}/config`),
  runWorkspaceScript: (wsId: string, scriptId: string, conversationId?: string | null) =>
    req<{ terminal_id: string; script: ProjectScript; preview_url: string | null; auto_open_preview: boolean }>(
      `/api/workspaces/${encodeURIComponent(wsId)}/scripts/${encodeURIComponent(scriptId)}/run`,
      { method: "POST", json: { conversation_id: conversationId ?? null } },
    ),

  // ---------- 可选局域网 / Tailscale 远程托管 ----------
  remoteStatus: () => req<RemoteStatus>("/api/remote/status"),
  saveRemoteSettings: (settings: { enabled: boolean; allow_lan: boolean; allow_tailscale: boolean; session_ttl_days: number }) =>
    req<RemoteStatus>("/api/remote/settings", { method: "PUT", json: settings }),
  createRemotePair: (label = "手机 / 远程设备") =>
    req<RemotePairingResult>("/api/remote/pair", { method: "POST", json: { label } }),
  redeemRemotePair: (token: string, label?: string) =>
    req<{ ok: boolean; session_token: string; session: { id: string; label: string; expires_at: number } }>("/api/remote/redeem", {
      method: "POST",
      json: { token, label },
    }),
  logoutRemote: () => req<{ ok: boolean }>("/api/remote/logout", { method: "POST" }),
  revokeRemoteSession: (sid: string) =>
    req<{ ok: boolean }>(`/api/remote/sessions/${encodeURIComponent(sid)}`, { method: "DELETE" }),
  revokeAllRemoteSessions: () => req<{ ok: boolean; revoked: number }>("/api/remote/sessions/revoke-all", { method: "POST" }),

  // ---------- Obsidian 式可扩展插件 ----------
  extensions: () =>
    req<{
      extensions: import("./types").ExtensionItem[];
      samples: import("./types").SampleExtensionItem[];
      ext_dir: string;
    }>("/api/extensions"),
  toggleExtension: (extId: string, enabled: boolean) =>
    req<{
      extension: import("./types").ExtensionItem;
      extensions: import("./types").ExtensionItem[];
    }>(`/api/extensions/${encodeURIComponent(extId)}`, { method: "PUT", json: { enabled } }),
  installExtension: (body: { path?: string; sample_id?: string; manifest?: Record<string, unknown> }) =>
    req<{
      extension: import("./types").ExtensionItem;
      extensions: import("./types").ExtensionItem[];
      samples: import("./types").SampleExtensionItem[];
    }>("/api/extensions/install", { method: "POST", json: body }),
  uninstallExtension: (extId: string) =>
    req<{
      ok: boolean;
      extensions: import("./types").ExtensionItem[];
      samples: import("./types").SampleExtensionItem[];
    }>(`/api/extensions/${encodeURIComponent(extId)}`, { method: "DELETE" }),

  // ---------- Vault 多端同步 ----------
  syncStatus: () => req<import("./types").SyncStatus>("/api/sync/status"),
  saveSyncConfig: (cfg: import("./types").SyncConfig) =>
    req<import("./types").SyncStatus>("/api/sync/config", { method: "PUT", json: cfg }),
  syncNow: () => req<import("./types").SyncResult>("/api/sync/now", { method: "POST" }),
  exportSyncSnapshot: () => req<Record<string, unknown>>("/api/sync/export"),
  importSyncSnapshot: (snapshot: Record<string, unknown>) =>
    req<{
      ok: boolean;
      inserted_conversations: number;
      updated_conversations: number;
      skipped_conversations: number;
      extensions_merged: number;
      engines_updated: boolean;
      presets_imported: number;
      status: import("./types").SyncStatus;
    }>("/api/sync/import", { method: "POST", json: { snapshot } }),
  deleteConversation: (cid: string) => req<{ ok: boolean }>(`/api/conversations/${cid}`, { method: "DELETE" }),
  rewindConversation: (cid: string, runId: string) =>
    req<{
      removed_runs: string[];
      reverted_files: string[];
      restored_message?: string;
      restored_attachments?: string[];
    }>(`/api/conversations/${cid}/rewind`, {
      method: "POST", json: { run_id: runId },
    }),
  forkConversation: (
    cid: string,
    runId: string,
    opts: { include_run?: boolean; create_worktree?: boolean; worktree_name?: string } = {},
  ) =>
    req<{
      conversation: Conversation;
      copied_runs: number;
      seed_message: string;
      branch: string | null;
    }>(`/api/conversations/${cid}/fork`, {
      method: "POST",
      json: { run_id: runId, include_run: true, create_worktree: false, ...opts },
    }),

  startRun: (cid: string, message: string, config: RunConfig, attachments: string[] = [], images: ImageAttachment[] = []) =>
    req<{ run_id: string }>(`/api/conversations/${cid}/runs`, {
      method: "POST", json: { message, config, attachments, images },
    }),
  run: (rid: string, events = true) =>
    req<{ run: RunRow; active: boolean; events?: RunEvent[] }>(`/api/runs/${rid}?events=${events}`),
  approve: (
    rid: string,
    spec?: ExecutionSpec | null,
    opts?: { experimentPlan?: ExperimentPlan | null; recordOnly?: boolean; artifact?: Record<string, unknown> | null; action?: string | null },
  ) =>
    req<{ ok: boolean }>(`/api/runs/${rid}/approve`, {
      method: "POST",
      json: {
        spec: spec ?? null,
        experiment_plan: opts?.experimentPlan ?? null,
        record_only: !!opts?.recordOnly,
        artifact: opts?.artifact ?? null,
        action: opts?.action ?? null,
      },
    }),
  revise: (rid: string, comment: string) =>
    req<{ ok: boolean }>(`/api/runs/${rid}/revise`, { method: "POST", json: { comment } }),
  cancel: (rid: string) => req<{ ok: boolean }>(`/api/runs/${rid}/cancel`, { method: "POST" }),
  decideApproval: (rid: string, approvalId: string, decision: "approve" | "deny" | "always" | "allow_prefix") =>
    req<{ ok: boolean }>(`/api/runs/${rid}/approvals/${encodeURIComponent(approvalId)}`, {
      method: "POST", json: { decision },
    }),
  steerRun: (rid: string, message: string) =>
    req<{ ok: boolean }>(`/api/runs/${rid}/steer`, { method: "POST", json: { message } }),
  answerQuestion: (rid: string, questionId: string, answer: string) =>
    req<{ ok: boolean }>(`/api/runs/${rid}/questions/${encodeURIComponent(questionId)}`, {
      method: "POST", json: { answer },
    }),
  changes: (rid: string) => req<{ changes: FileChange[] }>(`/api/runs/${rid}/changes`),
  revert: (rid: string) => req<{ reverted: string[] }>(`/api/runs/${rid}/revert`, { method: "POST" }),
  revertFile: (rid: string, path: string) =>
    req<{ reverted: boolean; path: string }>(`/api/runs/${rid}/revert-file`, { method: "POST", json: { path } }),
  commandRules: () => req<{ allow: string[]; deny: string[]; recommended_allow: string[] }>("/api/settings/command-rules"),
  saveCommandRules: (allow: string[], deny: string[]) =>
    req<{ allow: string[]; deny: string[] }>("/api/settings/command-rules", { method: "PUT", json: { allow, deny } }),

  // ---------- 工作区 / 文件 ----------
  workspaces: () => req<{ workspaces: Workspace[] }>("/api/workspaces"),
  addWorkspace: (path: string) => req<Workspace>("/api/workspaces", { method: "POST", json: { path } }),
  removeWorkspace: (id: string) => req<{ ok: boolean }>(`/api/workspaces/${id}`, { method: "DELETE" }),
  listWorktrees: (wsId: string) => req<{ is_git: boolean; worktrees: WorktreeItem[] }>(`/api/workspaces/${wsId}/worktrees`),
  createWorktree: (wsId: string, opts: { name?: string; base_ref?: string; create_conversation?: boolean } = {}) =>
    req<{ workspace: Workspace; branch: string; conversation: Conversation | null }>(
      `/api/workspaces/${wsId}/worktrees`,
      { method: "POST", json: { create_conversation: true, ...opts } },
    ),
  removeWorktree: (wsId: string, path: string, force = false) =>
    req<{ ok: boolean }>(`/api/workspaces/${wsId}/worktrees`, {
      method: "DELETE", json: { path, force },
    }),
  browse: (path?: string | null) => req<BrowseResult>(`/api/fs/browse?${q({ path: path ?? "" })}`),
  tree: (ws: string, path = "") => req<{ entries: FsEntry[] }>(`/api/fs/tree?${q({ ws, path })}`),
  file: (ws: string, path: string) => req<FsFile>(`/api/fs/file?${q({ ws, path })}`),
  saveFile: (ws: string, path: string, content: string, baseMtime?: number | null) =>
    req<{ mtime: number }>("/api/fs/file", {
      method: "PUT", json: { ws, path, content, ...(baseMtime != null ? { base_mtime: baseMtime } : {}) },
    }),
  search: (ws: string, query: string, limit = 30) =>
    req<{ files: string[] }>(`/api/fs/search?${q({ ws, q: query, limit })}`),

  // ---------- 终端 ----------
  runCommand: (ws: string, command: string) =>
    req<{ id: string }>("/api/terminal", { method: "POST", json: { ws, command } }),
  killCommand: (id: string) => req<{ ok: boolean }>(`/api/terminal/${id}/kill`, { method: "POST" }),

  // ---------- 科研假设账本 ----------
  hypotheses: (opts: { workspace?: string | null; conversationId?: string | null; limit?: number }) => {
    const params: Record<string, string | number> = {};
    if (opts.workspace) params.workspace = opts.workspace;
    if (opts.conversationId) params.conversation_id = opts.conversationId;
    if (opts.limit) params.limit = opts.limit;
    return req<{ hypotheses: HypothesisItem[]; scope_key: string }>(`/api/hypotheses?${q(params)}`);
  },
  createHypothesis: (body: {
    workspace?: string | null;
    conversation_id?: string;
    title: string;
    claim: string;
    prediction?: string;
    baseline?: string;
    falsification_criteria?: string[];
    status?: HypothesisStatus;
    confidence?: number;
    lesson_learned?: string;
  }) => req<{ hypothesis: HypothesisItem }>("/api/hypotheses", { method: "POST", json: body }),
  updateHypothesis: (
    hid: string,
    patch: Partial<Pick<
      HypothesisItem,
      | "title" | "claim" | "prediction" | "baseline" | "falsification_criteria"
      | "status" | "confidence" | "evidence" | "counterexamples" | "confounds"
      | "lesson_learned" | "next_hypotheses"
    >>,
  ) => req<{ hypothesis: HypothesisItem }>(`/api/hypotheses/${encodeURIComponent(hid)}`, { method: "PATCH", json: patch }),
  deleteHypothesis: (hid: string) =>
    req<{ ok: boolean }>(`/api/hypotheses/${encodeURIComponent(hid)}`, { method: "DELETE" }),
  modeRecords: (namespace: string, opts: { workspace?: string | null; conversationId?: string | null; kind?: string; limit?: number }) => {
    const params = new URLSearchParams({ namespace });
    if (opts.workspace) params.set("workspace", opts.workspace);
    if (opts.conversationId) params.set("conversation_id", opts.conversationId);
    if (opts.kind) params.set("kind", opts.kind);
    if (opts.limit) params.set("limit", String(opts.limit));
    return req<{ records: ModeRecord[]; namespace: string; scope_key: string }>(`/api/mode-records?${params.toString()}`);
  },
  createModeRecord: (body: {
    namespace: string; workspace?: string | null; conversation_id?: string | null;
    run_id?: string | null; kind?: string; status?: string; title?: string; payload?: Record<string, unknown>;
  }) => req<{ record: ModeRecord }>("/api/mode-records", { method: "POST", json: body }),
  updateModeRecord: (id: string, patch: { kind?: string; status?: string; title?: string; payload?: Record<string, unknown> }) =>
    req<{ record: ModeRecord }>(`/api/mode-records/${encodeURIComponent(id)}`, { method: "PATCH", json: patch }),
  deleteModeRecord: (id: string) => req<{ ok: boolean }>(`/api/mode-records/${encodeURIComponent(id)}`, { method: "DELETE" }),

  // ---------- 内置网关与 Magpie 导入 ----------
  gatewayState: () => req<GatewayState>("/api/gateway/state"),
  updateGatewaySettings: (patch: {
    mode?: "builtin" | "external";
    external_url?: string;
    external_key?: string;
    clear_external_key?: boolean;
    default_proxy?: string;
    web_search?: GatewayWebSearch;
    clear_search_key?: boolean;
  }) => req<GatewayState>("/api/gateway/settings", { method: "PUT", json: patch }),
  saveGatewayProvider: (provider: GatewayProvider, opts?: { existingId?: string; clearKey?: boolean }) =>
    opts?.existingId
      ? req<GatewayState>(`/api/gateway/providers/${encodeURIComponent(opts.existingId)}`, {
          method: "PUT",
          json: { provider, clear_key: !!opts.clearKey },
        })
      : req<GatewayState>("/api/gateway/providers", {
          method: "POST",
          json: { provider, clear_key: !!opts?.clearKey },
        }),
  deleteGatewayProvider: (id: string) =>
    req<GatewayState>(`/api/gateway/providers/${encodeURIComponent(id)}`, { method: "DELETE" }),
  testGatewayProvider: (provider: GatewayProvider, existingId?: string) =>
    req<{ ok: boolean; latency_ms: number; models: string[]; error: string | null }>("/api/gateway/providers/test", {
      method: "POST",
      json: { provider, existing_id: existingId ?? null },
    }),
  saveGatewayGroup: (group: GatewayGroup, existingId?: string) =>
    existingId
      ? req<GatewayState>(`/api/gateway/groups/${encodeURIComponent(existingId)}`, { method: "PUT", json: group })
      : req<GatewayState>("/api/gateway/groups", { method: "POST", json: group }),
  deleteGatewayGroup: (id: string) =>
    req<GatewayState>(`/api/gateway/groups/${encodeURIComponent(id)}`, { method: "DELETE" }),
  updateGatewayBudget: (budget: Omit<GatewayBudget, "window_start">) =>
    req<GatewayState>("/api/gateway/budget", { method: "PUT", json: budget }),
  resetGatewayBudget: () => req<GatewayState>("/api/gateway/budget/reset", { method: "POST" }),
  detectLocalMagpie: () => req<LocalMagpieInfo>("/api/gateway/import/local"),
  importLocalMagpie: (opts: {
    provider_ids?: string[] | null;
    include_keys?: boolean;
    import_groups?: boolean;
    import_budget?: boolean;
    import_search?: boolean;
    strategy?: "merge" | "replace";
    bridge_oauth?: boolean;
    bridge_url?: string;
    bridge_key?: string;
    sync_plugins?: boolean;
  }) => req<{ summary: GatewayImportSummary; state: GatewayState }>("/api/gateway/import/local", { method: "POST", json: opts }),
  previewGatewayImport: (content: string, passphrase = "") =>
    req<{ preview: GatewayImportPreview }>("/api/gateway/import/preview", { method: "POST", json: { content, passphrase } }),
  applyGatewayImport: (body: {
    content: string;
    passphrase?: string;
    provider_ids?: string[] | null;
    include_keys?: boolean;
    import_groups?: boolean;
    import_budget?: boolean;
    import_search?: boolean;
    strategy?: "merge" | "replace";
    bridge_oauth?: boolean;
    bridge_url?: string;
    bridge_key?: string;
  }) => req<{ summary: GatewayImportSummary; state: GatewayState }>("/api/gateway/import/apply", { method: "POST", json: body }),
  exportGatewayConfig: (opts: { include_keys?: boolean; format?: "studio-json" | "magpie-backup"; passphrase?: string }) =>
    req<{ filename: string; content: string }>("/api/gateway/export", { method: "POST", json: opts }),

  // ---------- 通用插件宿主 ----------
  gatewayPlugins: () => req<PluginsState>("/api/gateway/plugins"),
  gatewayPluginInstall: (spec: string) =>
    req<{ plugins_state: PluginsState; gateway_state: GatewayState }>("/api/gateway/plugins/install", {
      method: "POST",
      json: { spec },
    }),
  gatewayPluginUninstall: (name: string) =>
    req<{ plugins_state: PluginsState; gateway_state: GatewayState }>("/api/gateway/plugins/uninstall", {
      method: "POST",
      json: { name },
    }),
  gatewayPluginToggle: (name: string, enabled: boolean) =>
    req<{ plugins_state: PluginsState; gateway_state: GatewayState }>("/api/gateway/plugins/toggle", {
      method: "POST",
      json: { name, enabled },
    }),
  gatewayPluginReload: (refreshModels = false) =>
    req<{ plugins_state: PluginsState; gateway_state: GatewayState }>("/api/gateway/plugins/reload", {
      method: "POST",
      json: { refresh_models: refreshModels },
    }),
  gatewayPluginSyncMagpie: (copyAuth = true) =>
    req<{ synced_providers: string[]; plugins_state: PluginsState; gateway_state: GatewayState }>(
      "/api/gateway/plugins/sync-magpie",
      { method: "POST", json: { copy_auth: copyAuth } },
    ),
  gatewayPluginRefreshModels: (pid: string) =>
    req<{ provider: PluginProviderInfo | null; gateway_state: GatewayState }>(
      `/api/gateway/plugins/providers/${encodeURIComponent(pid)}/models/refresh`,
      { method: "POST" },
    ),
  gatewayPluginAuthStart: (pid: string, methodIndex = 0, inputs: Record<string, unknown> = {}) =>
    req<PluginAuthStartResult>(`/api/gateway/plugins/providers/${encodeURIComponent(pid)}/auth/start`, {
      method: "POST",
      json: { method_index: methodIndex, inputs },
    }),
  gatewayPluginAuthPoll: (loginId: string) =>
    req<PluginAuthStartResult>(`/api/gateway/plugins/auth/${encodeURIComponent(loginId)}`),
  gatewayPluginAuthSubmit: (loginId: string, code: string) =>
    req<PluginAuthStartResult>(`/api/gateway/plugins/auth/${encodeURIComponent(loginId)}/submit`, {
      method: "POST",
      json: { code },
    }),
  gatewayPluginAuthImport: (pid: string, text: string) =>
    req<{ ok?: boolean; imported?: number; provider?: PluginProviderInfo | null; gateway_state: GatewayState }>(
      `/api/gateway/plugins/providers/${encodeURIComponent(pid)}/auth/import`,
      { method: "POST", json: { text } },
    ),
  gatewayPluginAuthLogout: (pid: string) =>
    req<{ ok?: boolean; provider?: PluginProviderInfo | null; gateway_state: GatewayState }>(
      `/api/gateway/plugins/providers/${encodeURIComponent(pid)}/auth`,
      { method: "DELETE" },
    ),
  gatewayPluginCliInstall: (pid: string) =>
    req<{ ok?: boolean; provider?: PluginProviderInfo | null; gateway_state: GatewayState }>(
      `/api/gateway/plugins/providers/${encodeURIComponent(pid)}/cli/install`,
      { method: "POST" },
    ),
  gatewayPluginSetOptions: (pid: string, options: Record<string, boolean>) =>
    req<{ ok?: boolean; provider?: PluginProviderInfo | null }>(
      `/api/gateway/plugins/providers/${encodeURIComponent(pid)}/options`,
      { method: "PUT", json: { options } },
    ),
  gatewayPluginUsage: (pid: string, force = false) =>
    req<PluginUsageResult>(`/api/gateway/plugins/providers/${encodeURIComponent(pid)}/usage${force ? "?force=1" : ""}`),
};

/** 工作区文件的原始地址（HTML 预览 iframe、图片） */
export function previewUrl(wsId: string, path: string, version?: number | string): string {
  const enc = path.split("/").map(encodeURIComponent).join("/");
  const origin = getHost()?.backendOrigin?.replace(/\/+$/, "") ?? "";
  return `${origin}/preview/${wsId}/${enc}${version != null ? `?v=${version}` : ""}`;
}

export const EVENT_TYPES = [
  "step_start", "route_resolved", "token", "reasoning", "step_end", "verdict", "spec_ready", "experiment_plan",
  "await_approval", "artifact_ready", "research_verdict", "hypothesis_saved", "mode_record_saved",
  "spec_approved", "tool_call", "tool_output", "approval_request", "approval_resolved", "file_changed",
  "question_request", "question_resolved", "steering", "compaction", "file_reverted",
  "engine_handoff", "goal_progress",
  "verification", "error", "budget_exceeded", "done", "reverted",
] as const;
