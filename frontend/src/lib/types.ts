// 与 backend/studio/core/contracts.py、api/server.py、core/pipeline.py 保持一致

export type Role = "explorer" | "planner" | "critic" | "converger" | "executor" | "verifier" | "direct" | "subagent";
export type LineupRole = "explorer" | "critic" | "converger" | "executor";
export type ToolName = "web_search";
export type Permission = "read_only" | "workspace" | "full";
export type RunStatus = "running" | "awaiting_approval" | "completed" | "failed" | "cancelled";

export interface ImageAttachment {
  name: string;
  data_url: string;
}

export interface RoleConfig {
  model: string;
  effort: string | null;
  temperature: number | null;
}

export interface Lineup {
  explorer: RoleConfig;
  critic: RoleConfig;
  converger: RoleConfig | null; // null = 同评审
  executor: RoleConfig;
  direct: RoleConfig | null; // null = 同评审
  extra?: Record<string, RoleConfig>;
}

export interface RunConfig {
  mode: string;
  lineup: Lineup;
  max_rounds: number;
  pass_score: number;
  require_approval: boolean;
  verify: boolean;
  tools: ToolName[];
  budget_usd: number;
  history_turns: number;
  permission: Permission;
  max_tool_rounds: number;
  engine: "builtin" | "codex"; // 动手的角色用内置循环还是 Codex CLI
  mode_params?: Record<string, unknown>;
}

// ---------- 可插拔模式协议（与 backend/studio/modes/spec.py 一致） ----------

export interface RoleSlotSpec {
  id: string;
  label: string;
  lineup_key: string;
  fallback_key: string | null;
  default: RoleConfig | null;
  tool_access: "none" | "read_only" | "workspace" | "verify";
  uses_engine: boolean;
  optional?: boolean;
  description: string;
}

export interface ModeOptionSpec {
  key: string;
  label: string;
  kind: "bool" | "int" | "float" | "select" | "string";
  default: unknown;
  min: number | null;
  max: number | null;
  choices: { value: unknown; label: string }[];
  help: string;
}

export interface ApprovalActionSpec {
  id: string;
  label: string;
  primary: boolean;
  requires_workspace: boolean;
}

export interface StageSpec {
  role: string;
  label: string;
}

export interface PanelSpec {
  id: string;
  label: string;
  record_namespace: string | null;
}

export interface ModeExampleSpec {
  title: string;
  desc: string;
  prompt: string;
  icon: string;
  requires_workspace: boolean | null;
}

export interface ModeCapabilities {
  requires_workspace: "no" | "optional" | "required";
  forced_permission: Permission | null;
  tracks_file_changes: boolean;
  supports_approval: boolean;
  supports_steering: boolean;
  supports_codex_engine: boolean;
  resumes_codex_thread?: boolean;
  supports_worktree_isolation: boolean;
  allow_delegate: boolean;
  allow_ask_user: boolean;
  load_instructions: boolean;
  long_running: boolean;
}

export interface ModeSpec {
  id: string;
  name: string;
  short_name: string;
  tagline: string;
  category: "coding" | "deliberation" | "research" | "audit" | "custom";
  tier: "primary" | "library";
  order: number;
  icon: string;
  accent_light: string | null;
  accent_dark: string | null;
  lineup_summary: string;
  roles: RoleSlotSpec[];
  stages: StageSpec[];
  options: ModeOptionSpec[];
  capabilities: ModeCapabilities;
  artifact_kinds: string[];
  panels: PanelSpec[];
  final_step_roles: string[];
  default_overrides: Record<string, unknown>;
  examples: ModeExampleSpec[];
  source: "builtin" | "local_yaml" | "local_py";
}

export interface ArtifactEnvelope {
  kind: string;
  title: string;
  data: Record<string, unknown>;
  editable: boolean;
  forced: boolean;
  actions: ApprovalActionSpec[];
}

export interface ModeRecord {
  id: string;
  namespace: string;
  scope_key: string;
  conversation_id: string | null;
  run_id: string | null;
  kind: string;
  status: string;
  title: string;
  payload: Record<string, unknown>;
  created_at: number;
  updated_at: number;
}

export interface Issue {
  severity: "blocking" | "major" | "minor";
  problem: string;
  fix_hint: string;
}

export interface ExecutionSpec {
  goal: string;
  deliverable_format: string;
  context: string;
  steps: string[];
  constraints: string[];
  acceptance_criteria: string[];
  unresolved_risks: string[];
}

export interface CriterionCheck {
  criterion: string;
  met: boolean;
  note: string;
}

export interface ExperimentPlan {
  title: string;
  hypothesis: string;
  prediction: string;
  baseline: string;
  falsification_criteria: string[];
  experiment_steps: string[];
  metrics: string[];
  assumptions: string[];
}

export type ResearchOutcome = "supported" | "falsified" | "inconclusive";
export type HypothesisStatus = "proposed" | ResearchOutcome;

export interface ResearchVerdict {
  outcome: ResearchOutcome;
  confidence: number;
  evidence: string[];
  counterexamples: string[];
  confounds: string[];
  lesson_learned: string;
  next_hypotheses: string[];
}

export interface HypothesisItem {
  id: string;
  scope_key: string;
  conversation_id: string;
  run_id: string | null;
  title: string;
  claim: string;
  prediction: string;
  baseline: string;
  falsification_criteria: string[];
  status: HypothesisStatus;
  confidence: number;
  evidence: string[];
  counterexamples: string[];
  confounds: string[];
  lesson_learned: string;
  next_hypotheses: string[];
  created_at: number;
  updated_at: number;
}

export interface ModelInfo {
  id: string;
  name: string;
  provider: string | null;
  is_group: boolean;
  context: number | null;
  output: number | null;
  efforts: string[];
  images: boolean;
  pricing: { prompt?: string; completion?: string; input_cache_read?: string } | null;
}

export interface Workspace {
  id: string;
  path: string;
  name: string;
  is_git?: boolean;
  is_worktree?: boolean;
  branch?: string | null;
}

export interface WorktreeItem {
  id: string;
  path: string;
  name: string;
  head: string;
  branch: string | null;
  is_main: boolean;
}

export interface Conversation {
  id: string;
  title: string;
  created_at: number;
  updated_at: number;
  last_status: RunStatus | null;
  workspace?: Workspace | null;
  parent_id?: string | null;
}

export interface RunRow {
  id: string;
  conversation_id: string;
  message: string;
  attachments?: string[] | null;
  config: RunConfig;
  status: RunStatus;
  spec: ExecutionSpec | ExperimentPlan | null;
  final_output: string | null;
  error: string | null;
  cost_usd: number;
  tokens: number;
  steps: number;
  active_ms: number;
  cost_unknown: boolean;
  created_at: number;
  updated_at: number;
}

export interface RunEvent {
  seq: number;
  type: string;
  data: any; // eslint-disable-line @typescript-eslint/no-explicit-any
  ts: number;
}

export interface Preset {
  name: string;
  config: RunConfig;
  builtin: boolean;
  updated_at: number;
}

export interface KeyLimit {
  period: string; // week | day | month | 5h | total …
  cost?: number | null;
  cost_limit?: number | null;
  reset?: string | null;
  spent: boolean;
}

export interface Health {
  ok: boolean;
  magpie: { name: string; version: string; builtin?: boolean; providers?: number; groups?: number; plugins?: number } | null;
  gateway: string;
  gateway_mode?: "builtin" | "external";
  providers_count?: number;
  groups_count?: number;
  local_magpie_detected?: boolean;
  local_magpie_plugins_detected?: boolean;
  plugin?: boolean; // 是否已通过 Agent 插件接入 Magpie 的 Agents 页
  key_source?: string;
  key_limit?: KeyLimit | null;
  api_version?: number; // 旧后端没有这个字段
  started_at?: number;
  stale?: boolean; // 后端代码比运行中的进程新，需要重启
  pid?: number;
  codex?: boolean; // 本机是否装了 Codex CLI
}

// ---------- 内置网关与 Magpie 导入 ----------

export type GatewayProtocol = "chat" | "responses" | "anthropic" | "gemini";
export type GatewayRoutingMode = "order" | "round_robin" | "weighted" | "random";
export type GatewayAffinityMode = "" | "session" | "turn" | "off" | "strict";
export type GatewayBudgetPeriod = "5h" | "day" | "week" | "month" | "total";
export type GatewaySearchProvider = "duckduckgo" | "tavily" | "brave" | "serper" | "exa" | "magpie";

export interface GatewayKeyAccount {
  name: string;
  key: string;
  key_masked?: string;
  has_key?: boolean;
  protocol: string;
  weight: number;
  enabled: boolean;
}

export interface GatewayProvider {
  id: string;
  name: string;
  preset: string;
  enabled: boolean;
  api_key: string;
  api_key_masked?: string;
  has_key?: boolean;
  extra_keys: GatewayKeyAccount[];
  base_api: GatewayProtocol;
  chat_url: string;
  responses_url: string;
  anthropic_url: string;
  gemini_url: string;
  models: string[];
  headers: Record<string, string>;
  proxy: string;
  fallback: string;
  upstream_prefix: string;
  plugin_id?: string;
  source: string;
  note: string;
}

export interface GatewayGroup {
  id: string;
  name: string;
  members: string[];
  routing: GatewayRoutingMode;
  weights: Record<string, number>;
  affinity: GatewayAffinityMode;
  effort: string;
}

export interface GatewayBudget {
  enabled: boolean;
  period: GatewayBudgetPeriod;
  cost_limit_usd: number | null;
  token_limit: number | null;
  window_start?: number;
}

export interface GatewayBudgetStatus {
  enabled: boolean;
  period: GatewayBudgetPeriod;
  cost: number;
  cost_limit: number | null;
  tokens: number;
  token_limit: number | null;
  calls: number;
  reset: string | null;
  since: number;
  spent: boolean;
}

export interface GatewayWebSearch {
  provider: GatewaySearchProvider;
  api_key: string;
  api_key_masked?: string;
  has_key?: boolean;
  base_url: string;
}

export interface GatewayConfigData {
  mode: "builtin" | "external";
  external_url: string;
  external_key: string;
  external_key_masked?: string;
  has_external_key?: boolean;
  default_proxy: string;
  providers: GatewayProvider[];
  groups: GatewayGroup[];
  budget: GatewayBudget;
  web_search: GatewayWebSearch;
}

export interface GatewayPreset {
  id: string;
  name: string;
  base_api: GatewayProtocol;
  chat_url?: string;
  responses_url?: string;
  anthropic_url?: string;
  gemini_url?: string;
  models: string[];
  website?: string;
}

export interface GatewayUsageRow {
  provider_id: string;
  actual_model: string;
  calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  cached_tokens: number;
  cost_usd: number;
  avg_ms: number;
  last_ts: number;
}

export interface GatewayState {
  config: GatewayConfigData;
  presets: Record<string, GatewayPreset>;
  budget_status: GatewayBudgetStatus;
  usage: GatewayUsageRow[];
  local_endpoint: string;
  local_magpie_found: boolean;
  external_hello: { name: string; version: string } | null;
}

export interface ImportProviderPreview {
  id: string;
  name: string;
  preset: string;
  status: "ready" | "needs_key" | "oauth_plugin" | "disabled";
  enabled: boolean;
  base_api: GatewayProtocol;
  protocols: GatewayProtocol[];
  models: string[];
  has_key: boolean;
  key_masked: string;
  extra_keys_count: number;
  note: string;
  selected_default: boolean;
}

export interface ImportGroupPreview {
  id: string;
  name: string;
  members: string[];
  routing: GatewayRoutingMode;
  affinity: GatewayAffinityMode;
  oauth_members: string[];
}

export interface GatewayImportPreview {
  format: string;
  app: string;
  created: string;
  has_keys: boolean | null;
  counts: {
    total_providers: number;
    ready: number;
    needs_key: number;
    oauth_plugin: number;
    disabled: number;
    groups: number;
  };
  providers: ImportProviderPreview[];
  groups: ImportGroupPreview[];
  budget: GatewayBudget | null;
  web_search: { provider: string; has_key: boolean; key_masked: string } | null;
}

export interface LocalMagpieInfo {
  found: boolean;
  config_dir: string;
  gateway_url: string;
  gateway_running: boolean;
  preview?: GatewayImportPreview;
  local_plugins?: LocalMagpiePluginsInfo;
}

export interface GatewayImportSummary {
  providers_added: number;
  providers_updated: number;
  bridged_providers: string[];
  groups_added: number;
  groups_updated: number;
  budget_imported: boolean;
  search_imported: boolean;
  warnings: string[];
  synced_plugins?: string[];
  synced_plugin_providers?: string[];
  synced_plugin_auth?: string[];
  plugin_sync_error?: string;
}

// ---------- 通用插件宿主（Magpie / OpenCode 插件） ----------

export interface LocalMagpiePluginEntry {
  spec: string;
  pkgName: string;
}

export interface LocalMagpiePluginsInfo {
  found: boolean;
  magpie_dir?: string;
  plugins: LocalMagpiePluginEntry[];
  has_auth: boolean;
}

export interface RecommendedPlugin {
  id: string;
  name: string;
  spec: string;
  description: string;
}

export interface PluginStatusItem {
  spec: string;
  pkg_name: string;
  enabled: boolean;
  source: string;
  version: string;
  description: string;
  providers: string[];
  error: string | null;
}

export interface PluginAuthPrompt {
  key: string;
  type: string;
  message: string;
  placeholder: string;
}

export interface PluginAuthMethod {
  index: number;
  type: string;
  label: string;
  placeholder: string;
  prompts: PluginAuthPrompt[];
}

export interface PluginOptionItem {
  key: string;
  label: string;
  description: string;
  value: boolean;
}

export interface PluginCliInfo {
  name: string;
  installed: boolean;
  can_install: boolean;
  manual: string;
}

export interface PluginAccountSummary {
  signed_in: boolean;
  type: string;
  label: string;
  expires?: number | null;
}

export interface PluginProviderInfo {
  id: string;
  name: string;
  plugin_spec: string;
  pkg_name: string;
  version: string;
  npm: string;
  protocol: GatewayProtocol;
  base_url: string;
  models: string[];
  account: PluginAccountSummary;
  cli: PluginCliInfo | null;
  methods: PluginAuthMethod[];
  options: PluginOptionItem[];
  can_import: boolean;
  import_hint: string;
  has_usage: boolean;
}

export interface PluginsState {
  ok: boolean;
  node_available: boolean;
  running: boolean;
  plugin_dir?: string;
  plugins: PluginStatusItem[];
  providers: PluginProviderInfo[];
  local_magpie: LocalMagpiePluginsInfo;
  recommended: RecommendedPlugin[];
  error?: string;
  synced?: string[];
  auth_copied?: string[];
}

export interface PluginAuthStartResult {
  login_id?: string;
  provider_id?: string;
  status: "pending" | "completed" | "failed";
  method?: string;
  url?: string;
  instructions?: string;
  error?: string | null;
  provider?: PluginProviderInfo | null;
  gateway_state?: GatewayState;
}

export interface PluginUsageWindow {
  label?: string;
  name?: string;
  window_name?: string;
  pool?: string;
  model?: string;
  family?: string;
  models?: string[];
  used?: number;
  used_percent?: number;
  percent?: number;
  remaining?: number;
  amount?: number;
  limit?: number;
  unit?: string;
  display?: string;
  span?: number;
  aside?: boolean;
  resetsAt?: string | number;
  resets_at?: string | number;
  resets?: string | number;
  runsOutAt?: string | number;
  runs_out_at?: string | number;
}

export interface PluginUsageResult {
  supported?: boolean;
  provider_id?: string;
  provider_name?: string;
  plan?: string;
  user?: string;
  used?: number;
  used_percent?: number;
  resetsAt?: string | number;
  resets_at?: string | number;
  resets?: string | number;
  windows?: PluginUsageWindow[];
  balance?: string;
  signIn?: string;
  error?: string;
  [key: string]: unknown;
}

// ---------- 文件系统 ----------

export interface FsEntry {
  name: string;
  path: string; // 相对工作区根目录，正斜杠
  type: "file" | "dir";
  size?: number;
  mtime?: number;
}

export interface FsFile {
  path: string;
  kind: "text" | "image" | "binary";
  content?: string;
  size: number;
  mtime: number;
  language?: string;
}

export interface BrowseResult {
  path: string | null;
  parent: string | null;
  entries: { name: string; path: string }[];
}

export interface FileChange {
  path: string;
  status: "added" | "modified" | "deleted";
  before?: string | null;
  after?: string | null;
  additions: number;
  deletions: number;
}

export interface Quota {
  provider: string;
  name: string;
  kind: string;
  balance?: string;
  plan?: string;
  windows?: PluginUsageWindow[];
}
