import { useCallback, useEffect, useState } from "react";
import { Cpu, Loader2, Plus, RefreshCw, Save, Terminal, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import type { AcpAgentConfig, EngineInfo, EngineSettings } from "../lib/types";
import { Badge, Button } from "./ui";

const EMPTY_SETTINGS: EngineSettings = {
  claude_binary: "",
  claude_config_dir: "",
  claude_env: {},
  claude_extra_args: [],
  acp_agents: [],
  handoff_token_budget: 16000,
};

export function EnginesTab({
  onChanged,
  onToast,
}: {
  onChanged?: () => void;
  onToast?: (msg: string) => void;
}) {
  const [engines, setEngines] = useState<EngineInfo[]>([]);
  const [settings, setSettings] = useState<EngineSettings>(EMPTY_SETTINGS);
  const [envText, setEnvText] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  // 新增本地 ACP 代理表单
  const [newName, setNewName] = useState("");
  const [newId, setNewId] = useState("");
  const [newCmd, setNewCmd] = useState("");
  const [newArgs, setNewArgs] = useState("");
  const [newDesc, setNewDesc] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.engines();
      setEngines(res.engines);
      setSettings(res.settings);
      setEnvText(
        Object.entries(res.settings.claude_env || {})
          .map(([k, v]) => `${k}=${v}`)
          .join("\n"),
      );
    } catch (e) {
      onToast?.(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [onToast]);

  useEffect(() => {
    void load();
  }, [load]);

  const parseEnvText = (raw: string): Record<string, string> => {
    const out: Record<string, string> = {};
    for (const line of raw.split(/\r?\n/)) {
      const s = line.trim();
      if (!s || s.startsWith("#")) continue;
      const eq = s.indexOf("=");
      if (eq > 0) out[s.slice(0, eq).trim()] = s.slice(eq + 1).trim();
    }
    return out;
  };

  const persist = async (next: EngineSettings) => {
    setSaving(true);
    try {
      const res = await api.saveEngineSettings(next);
      setSettings(res.settings);
      setEngines(res.engines);
      onChanged?.();
      onToast?.("已保存执行引擎配置");
    } catch (e) {
      onToast?.(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  const saveAll = async () => {
    const next: EngineSettings = {
      ...settings,
      claude_env: parseEnvText(envText),
    };
    await persist(next);
  };

  const addAcpAgent = async () => {
    const name = newName.trim();
    const cmd = newCmd.trim();
    if (!name || !cmd) return;
    const id = (newId.trim() || name.toLowerCase().replace(/[^a-z0-9_-]+/g, "-").replace(/^-|-$/g, "")) || `acp-${Date.now()}`;
    const args = newArgs.trim() ? newArgs.trim().split(/\s+/) : [];
    const item: AcpAgentConfig = {
      id,
      name,
      command: cmd,
      args,
      env: {},
      enabled: true,
      description: newDesc.trim() || `本地 ACP 命令：${cmd} ${args.join(" ")}`.trim(),
    };
    const next: EngineSettings = {
      ...settings,
      claude_env: parseEnvText(envText),
      acp_agents: [...settings.acp_agents.filter((a) => a.id !== id), item],
    };
    await persist(next);
    setNewName("");
    setNewId("");
    setNewCmd("");
    setNewArgs("");
    setNewDesc("");
  };

  const removeAcpAgent = async (id: string) => {
    const next: EngineSettings = {
      ...settings,
      claude_env: parseEnvText(envText),
      acp_agents: settings.acp_agents.filter((a) => a.id !== id),
    };
    await persist(next);
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center py-12 text-subtle">
        <Loader2 size={18} className="animate-spin" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="font-display text-[15px] font-semibold">多执行引擎控制平面（BYOS / ACP）</h3>
          <p className="mt-1 text-[12.5px] leading-5 text-muted">
            除 Phynoma 内置工具循环外，还可直接调度本机已登录的 Codex CLI、Claude Code CLI 与任意 ACP 协议代理，并支持会话中途切换时的便携上下文交接。
          </p>
        </div>
        <Button size="sm" variant="outline" onClick={() => void load()}>
          <RefreshCw size={12.5} />
          重新探测
        </Button>
      </div>

      {/* 已探测引擎状态卡片 */}
      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
        {engines.map((eng) => (
          <div key={eng.id} className="rounded-xl border border-hairline bg-soft/45 p-3">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 font-medium text-[13px]">
                <Cpu size={14} className={eng.available ? "text-emerald-500" : "text-subtle"} />
                <span>{eng.name}</span>
              </div>
              <Badge
                className={
                  eng.available
                    ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                    : "bg-soft text-subtle"
                }
              >
                {eng.available ? "就绪" : "未检测到"}
              </Badge>
            </div>
            <p className="mt-1.5 text-[11.5px] leading-4 text-subtle">{eng.description}</p>
            <div className="mt-2 flex flex-wrap gap-1 text-[10.5px] text-muted">
              {eng.capabilities.supports_resume && <span className="rounded bg-panel px-1.5 py-0.5">多轮续接</span>}
              {eng.capabilities.supports_sandbox && <span className="rounded bg-panel px-1.5 py-0.5">系统沙箱</span>}
              {eng.capabilities.supports_mcp && <span className="rounded bg-panel px-1.5 py-0.5">MCP</span>}
            </div>
          </div>
        ))}
      </div>

      {/* Claude Code CLI 设置 */}
      <section className="space-y-3 rounded-xl border border-hairline bg-panel p-4">
        <div className="flex items-center justify-between">
          <div>
            <h4 className="text-[13.5px] font-semibold">Claude Code CLI 配置</h4>
            <p className="text-[12px] text-subtle">支持多账号目录隔离（CLAUDE_CONFIG_DIR）以及 OpenRouter / 自定义中转环境变量。</p>
          </div>
          <Button size="sm" variant="primary" disabled={saving} onClick={() => void saveAll()}>
            {saving ? <Loader2 size={12.5} className="animate-spin" /> : <Save size={12.5} />}
            保存设置
          </Button>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label className="space-y-1">
            <span className="text-[12px] text-muted">可执行文件路径覆盖（留空自动查找 `claude`）</span>
            <input
              value={settings.claude_binary}
              onChange={(e) => setSettings((s) => ({ ...s, claude_binary: e.target.value }))}
              placeholder="例如 C:\Users\...\claude.exe 或 /usr/local/bin/claude"
              className="h-8 w-full rounded-lg border border-hairline-strong bg-bg px-2.5 font-mono text-[12px] outline-none focus:border-accent"
            />
          </label>
          <label className="space-y-1">
            <span className="text-[12px] text-muted">CLAUDE_CONFIG_DIR（可选，多账号隔离目录）</span>
            <input
              value={settings.claude_config_dir}
              onChange={(e) => setSettings((s) => ({ ...s, claude_config_dir: e.target.value }))}
              placeholder="例如 ~/.claude_work"
              className="h-8 w-full rounded-lg border border-hairline-strong bg-bg px-2.5 font-mono text-[12px] outline-none focus:border-accent"
            />
          </label>
        </div>
        <label className="block space-y-1">
          <span className="text-[12px] text-muted">环境变量覆盖（每行一个 `KEY=VALUE`，如 OpenRouter 的 `ANTHROPIC_BASE_URL`）</span>
          <textarea
            rows={3}
            value={envText}
            onChange={(e) => setEnvText(e.target.value)}
            placeholder={"# 示例：\n# ANTHROPIC_BASE_URL=https://openrouter.ai/api\n# ANTHROPIC_AUTH_TOKEN=..."}
            className="w-full rounded-lg border border-hairline-strong bg-bg px-2.5 py-2 font-mono text-[12px] outline-none focus:border-accent"
          />
        </label>
        <label className="flex items-center justify-between gap-3 pt-1">
          <div>
            <div className="text-[12.5px] font-medium">跨引擎便携上下文交接预算（Tokens）</div>
            <div className="text-[11.5px] text-subtle">当同一线程切换引擎（如 Codex → Claude）时，自动打包历史摘要的最大 token 上限（1024–64000）。</div>
          </div>
          <input
            type="number"
            min={1024}
            max={64000}
            step={1024}
            value={settings.handoff_token_budget}
            onChange={(e) => {
              const v = parseInt(e.target.value, 10);
              if (Number.isFinite(v)) setSettings((s) => ({ ...s, handoff_token_budget: v }));
            }}
            className="h-8 w-24 rounded-lg border border-hairline-strong bg-bg px-2 font-mono text-[12.5px] outline-none focus:border-accent"
          />
        </label>
      </section>

      {/* 本地 ACP 协议代理 */}
      <section className="space-y-3 rounded-xl border border-hairline bg-panel p-4">
        <div>
          <h4 className="text-[13.5px] font-semibold">本地 ACP（Agent Client Protocol）代理</h4>
          <p className="text-[12px] text-subtle">添加任意遵循标准 stdio ACP 规范的本地编码智能体（如 OpenCode、Kiro 或自定义 ACP CLI）。</p>
        </div>

        {settings.acp_agents.length > 0 && (
          <div className="space-y-1.5">
            {settings.acp_agents.map((ag) => (
              <div key={ag.id} className="flex items-center gap-2 rounded-lg border border-hairline bg-soft/45 px-3 py-2 text-[12.5px]">
                <Terminal size={13.5} className="shrink-0 text-accent" />
                <div className="min-w-0 flex-1">
                  <div className="font-medium text-fg">
                    {ag.name} <span className="font-mono text-[11px] text-subtle">acp:{ag.id}</span>
                  </div>
                  <div className="truncate font-mono text-[11px] text-subtle">
                    {ag.command} {ag.args.join(" ")}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => void removeAcpAgent(ag.id)}
                  className="rounded p-1 text-subtle hover:bg-hover hover:text-red-500"
                  title="移除此 ACP 代理"
                >
                  <Trash2 size={13} />
                </button>
              </div>
            ))}
          </div>
        )}

        <div className="grid grid-cols-1 gap-2 rounded-lg border border-dashed border-hairline-strong p-3 sm:grid-cols-2">
          <input
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            placeholder="显示名称（如 OpenCode ACP）"
            className="h-8 rounded-lg border border-hairline-strong bg-bg px-2.5 text-[12.5px] outline-none focus:border-accent"
          />
          <input
            value={newId}
            onChange={(e) => setNewId(e.target.value)}
            placeholder="唯一 ID（可选，如 opencode）"
            className="h-8 rounded-lg border border-hairline-strong bg-bg px-2.5 font-mono text-[12px] outline-none focus:border-accent"
          />
          <input
            value={newCmd}
            onChange={(e) => setNewCmd(e.target.value)}
            placeholder="可执行命令（如 opencode 或 kiro-cli）"
            className="h-8 rounded-lg border border-hairline-strong bg-bg px-2.5 font-mono text-[12px] outline-none focus:border-accent"
          />
          <input
            value={newArgs}
            onChange={(e) => setNewArgs(e.target.value)}
            placeholder="启动参数（空格分隔，如 acp）"
            className="h-8 rounded-lg border border-hairline-strong bg-bg px-2.5 font-mono text-[12px] outline-none focus:border-accent"
          />
          <div className="flex items-center justify-between gap-2 sm:col-span-2">
            <input
              value={newDesc}
              onChange={(e) => setNewDesc(e.target.value)}
              placeholder="简短说明（可选）"
              className="h-8 min-w-0 flex-1 rounded-lg border border-hairline-strong bg-bg px-2.5 text-[12px] outline-none focus:border-accent"
            />
            <Button size="sm" variant="secondary" disabled={saving || !newName.trim() || !newCmd.trim()} onClick={() => void addAcpAgent()}>
              <Plus size={12.5} />
              添加 ACP 代理
            </Button>
          </div>
        </div>
      </section>
    </div>
  );
}
