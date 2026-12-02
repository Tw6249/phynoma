import { useCallback, useEffect, useState } from "react";
import {
  ArrowDown, ArrowUp, Bug, Check, ChevronDown, ExternalLink, FlaskConical, GitBranch,
  GitCommitHorizontal, GitPullRequest, Hammer, Loader2, Play, Plus, RefreshCw, ShieldAlert,
  Sparkles, Upload, Wrench, X,
} from "lucide-react";
import { api } from "../lib/api";
import type { GitBranch as GitBranchInfo, GitStatus, ProjectConfig, ProjectScript, Workspace } from "../lib/types";
import { useWorkbench } from "../workbench/WorkbenchContext";
import { useDialog } from "./DialogProvider";
import { Button, cn, MenuItem, MenuLabel, MenuSeparator, Popover } from "./ui";

const SCRIPT_ICONS = {
  play: Play,
  test: FlaskConical,
  lint: ShieldAlert,
  configure: Wrench,
  build: Hammer,
  debug: Bug,
} as const;

export function GitHeaderBar({
  workspace,
  conversationId,
  onCreateWorktree,
  onProjectConfigLoaded,
}: {
  workspace: Workspace | null;
  conversationId: string | null;
  onCreateWorktree?: (ws: Workspace) => void;
  onProjectConfigLoaded?: (cfg: ProjectConfig | null) => void;
}) {
  const wb = useWorkbench();
  const dlg = useDialog();
  const [status, setStatus] = useState<GitStatus | null>(null);
  const [branches, setBranches] = useState<GitBranchInfo[]>([]);
  const [projCfg, setProjCfg] = useState<ProjectConfig | null>(null);
  const [deliverOpen, setDeliverOpen] = useState(false);
  const [switching, setSwitching] = useState(false);

  const load = useCallback(async () => {
    if (!workspace) {
      setStatus(null);
      setBranches([]);
      setProjCfg(null);
      onProjectConfigLoaded?.(null);
      return;
    }
    const [stRes, cfgRes] = await Promise.allSettled([
      workspace.is_git ? api.gitStatus(workspace.id) : Promise.resolve(null),
      api.workspaceConfig(workspace.id),
    ]);
    if (stRes.status === "fulfilled") setStatus(stRes.value);
    if (cfgRes.status === "fulfilled") {
      setProjCfg(cfgRes.value);
      onProjectConfigLoaded?.(cfgRes.value);
    } else {
      setProjCfg(null);
      onProjectConfigLoaded?.(null);
    }
  }, [workspace, onProjectConfigLoaded]);

  useEffect(() => {
    void load();
  }, [load, wb.gitVersion]);

  const loadBranches = async () => {
    if (!workspace?.is_git) return;
    try {
      const r = await api.gitBranches(workspace.id);
      setBranches(r.branches);
    } catch {
      /* ignore */
    }
  };

  const checkout = async (name: string, create = false) => {
    if (!workspace) return;
    setSwitching(true);
    try {
      const st = await api.gitCheckout(workspace.id, name, { create });
      setStatus(st);
      wb.refreshAll();
      wb.toast(create ? `已创建并切换到分支 ${name}` : `已切换到分支 ${name}`);
    } catch (e) {
      wb.toast(e instanceof Error ? e.message : String(e));
    } finally {
      setSwitching(false);
    }
  };

  const runScript = async (sc: ProjectScript) => {
    if (!workspace) return;
    try {
      const res = await api.runWorkspaceScript(workspace.id, sc.id, conversationId);
      wb.attachTerminalStream(res.terminal_id, `[${sc.name}] ${sc.command}`);
      if (res.auto_open_preview && res.preview_url) {
        wb.openBrowser(res.preview_url);
      }
      wb.toast(`已运行项目动作「${sc.name}」`);
    } catch (e) {
      wb.toast(e instanceof Error ? e.message : String(e));
    }
  };

  if (!workspace) return null;

  return (
    <div className="flex items-center gap-1">
      {/* Git 分支与交付入口 */}
      {workspace.is_git && status?.is_git && (
        <Popover
          align="left"
          className="w-[290px] p-1"
          trigger={({ toggle, open }) => (
            <button
              type="button"
              onClick={() => {
                if (!open) void loadBranches();
                toggle();
              }}
              title={`当前分支 ${status.branch ?? "HEAD"}${status.dirty_count ? ` · ${status.dirty_count} 处未提交改动` : ""}`}
              className={cn(
                "inline-flex h-7 max-w-[180px] items-center gap-1 rounded-lg border border-hairline px-2 text-[12px] text-muted transition-colors hover:bg-hover hover:text-fg",
                open && "bg-hover text-fg",
                status.is_dirty && "border-amber-500/35",
              )}
            >
              <GitBranch size={12.5} className={cn("shrink-0", workspace.is_worktree ? "text-accent" : "text-subtle")} />
              <span className="min-w-0 truncate font-mono text-[11.5px] text-fg/90">{status.branch ?? "HEAD"}</span>
              {status.dirty_count > 0 && (
                <span className="shrink-0 rounded bg-amber-500/15 px-1 font-mono text-[10px] font-medium text-amber-700 dark:text-amber-300">
                  {status.dirty_count}
                </span>
              )}
              {(status.ahead > 0 || status.behind > 0) && (
                <span className="hidden shrink-0 items-center gap-0.5 font-mono text-[10px] text-subtle sm:inline-flex">
                  {status.ahead > 0 && <span className="inline-flex items-center"><ArrowUp size={9} />{status.ahead}</span>}
                  {status.behind > 0 && <span className="inline-flex items-center"><ArrowDown size={9} />{status.behind}</span>}
                </span>
              )}
              <ChevronDown size={11} className="shrink-0 text-subtle" />
            </button>
          )}
        >
          {(close) => (
            <>
              <div className="flex items-center justify-between px-2.5 py-1.5">
                <div className="min-w-0">
                  <div className="truncate font-mono text-[12px] font-medium text-fg">{status.branch ?? "HEAD"}</div>
                  <div className="text-[11px] text-subtle">
                    {status.dirty_count > 0 ? `${status.dirty_count} 个未提交变更` : "工作区干净"}
                    {status.ahead > 0 ? ` · 领先 ${status.ahead}` : ""}
                    {status.behind > 0 ? ` · 落后 ${status.behind}` : ""}
                  </div>
                </div>
                <button
                  type="button"
                  title="刷新 Git 状态"
                  onClick={() => { void load(); void loadBranches(); }}
                  className="rounded p-1 text-subtle hover:bg-hover hover:text-fg"
                >
                  <RefreshCw size={12} />
                </button>
              </div>
              {status.active_run && (
                <div className="mx-1.5 mb-1 rounded-lg bg-amber-500/10 px-2 py-1 text-[11px] text-amber-800 dark:text-amber-200">
                  智能体正在当前工作树运行，已锁定分支切换防冲突。
                </div>
              )}
              <MenuSeparator />
              <MenuItem
                icon={GitCommitHorizontal}
                label="提交 / 推送 / 创建 PR…"
                desc="支持 AI 自动生成提交信息与 PR 说明"
                onClick={() => {
                  close();
                  setDeliverOpen(true);
                }}
              />
              {onCreateWorktree && (
                <MenuItem
                  icon={GitBranch}
                  iconClass="text-accent"
                  label="新建隔离 Worktree 会话…"
                  desc="独立目录与分支并行开发"
                  onClick={() => {
                    close();
                    onCreateWorktree(workspace);
                  }}
                />
              )}
              <MenuItem
                icon={Plus}
                label="新建分支并切换…"
                disabled={switching || !!status.active_run}
                onClick={async () => {
                  close();
                  const name = await dlg.prompt({
                    title: "新建 Git 分支",
                    description: `基于当前 HEAD 在「${workspace.name}」创建新分支并切换。`,
                    placeholder: "例如 feat/my-feature",
                    confirmLabel: "创建并切换",
                  });
                  if (name && name.trim()) await checkout(name.trim(), true);
                }}
              />
              {branches.length > 0 && (
                <>
                  <MenuSeparator />
                  <MenuLabel>切换本地分支</MenuLabel>
                  <div className="max-h-[190px] overflow-y-auto">
                    {branches.slice(0, 20).map((b) => (
                      <button
                        key={b.name}
                        type="button"
                        disabled={b.current || switching || !!status.active_run}
                        onClick={() => {
                          close();
                          void checkout(b.name, false);
                        }}
                        className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[12.5px] transition-colors hover:bg-hover disabled:opacity-55"
                      >
                        <Check size={12} className={cn("shrink-0", b.current ? "text-accent opacity-100" : "opacity-0")} />
                        <span className="min-w-0 flex-1 truncate font-mono">{b.name}</span>
                        <span className="shrink-0 font-mono text-[10.5px] text-subtle">{b.sha}</span>
                      </button>
                    ))}
                  </div>
                </>
              )}
            </>
          )}
        </Popover>
      )}

      {/* 项目动作脚本菜单（来自 phynoma.json 或 t3.json） */}
      {projCfg && projCfg.scripts.length > 0 && (
        <Popover
          align="left"
          className="w-[270px] p-1"
          trigger={({ toggle, open }) => (
            <button
              type="button"
              onClick={toggle}
              title={`项目动作（来自 ${projCfg.source_file}）`}
              className={cn(
                "inline-flex h-7 items-center gap-1 rounded-lg border border-hairline px-2 text-[12px] text-muted transition-colors hover:bg-hover hover:text-fg",
                open && "bg-hover text-fg",
              )}
            >
              <Play size={11.5} className="text-emerald-600 dark:text-emerald-400" />
              <span className="hidden sm:inline">动作</span>
              <span className="font-mono text-[10.5px] text-subtle">{projCfg.scripts.length}</span>
            </button>
          )}
        >
          {(close) => (
            <>
              <MenuLabel>项目动作（{projCfg.source_file}）</MenuLabel>
              {projCfg.scripts.map((sc) => {
                const Icon = SCRIPT_ICONS[sc.icon] ?? Play;
                return (
                  <MenuItem
                    key={sc.id}
                    icon={Icon}
                    label={sc.name}
                    desc={sc.command}
                    onClick={() => {
                      close();
                      void runScript(sc);
                    }}
                  />
                );
              })}
            </>
          )}
        </Popover>
      )}

      {deliverOpen && status && (
        <GitDeliverModal
          workspace={workspace}
          status={status}
          onClose={() => setDeliverOpen(false)}
          onDone={() => {
            wb.bumpGit();
            void load();
          }}
        />
      )}
    </div>
  );
}

function GitDeliverModal({
  workspace,
  status,
  onClose,
  onDone,
}: {
  workspace: Workspace;
  status: GitStatus;
  onClose: () => void;
  onDone: () => void;
}) {
  const wb = useWorkbench();
  const [tab, setTab] = useState<"commit" | "pr">(status.is_dirty ? "commit" : "pr");
  const [commitMsg, setCommitMsg] = useState("");
  const [prTitle, setPrTitle] = useState("");
  const [prBody, setPrBody] = useState("");
  const [prBase, setPrBase] = useState(status.default_branch?.replace(/^origin\//, "") || "main");
  const [prDraft, setPrDraft] = useState(false);
  const [busy, setBusy] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [prUrl, setPrUrl] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const generateAi = async (kind: "commit" | "pr") => {
    setGenerating(true);
    setErr(null);
    try {
      const res = await api.gitGenerateMessage(workspace.id, kind, { base: prBase || undefined });
      if (kind === "commit" && res.message) setCommitMsg(res.message);
      if (kind === "pr") {
        if (res.title) setPrTitle(res.title);
        if (res.body) setPrBody(res.body);
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setGenerating(false);
    }
  };

  const doCommit = async (andPush: boolean) => {
    if (!commitMsg.trim()) return;
    setBusy(true);
    setErr(null);
    try {
      const res = await api.gitCommit(workspace.id, commitMsg.trim());
      if (andPush) {
        await api.gitPush(workspace.id, true);
        wb.toast(`已提交 (${res.short_sha}) 并推送至远端`);
      } else {
        wb.toast(`已提交：${res.short_sha}`);
      }
      setCommitMsg("");
      onDone();
      if (!andPush) onClose();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const doPushOnly = async () => {
    setBusy(true);
    setErr(null);
    try {
      await api.gitPush(workspace.id, true);
      wb.toast(`已推送分支 ${status.branch}`);
      onDone();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const doCreatePr = async () => {
    if (!prTitle.trim()) return;
    setBusy(true);
    setErr(null);
    try {
      const res = await api.gitCreatePr(workspace.id, prTitle.trim(), prBody, {
        base: prBase.trim() || undefined,
        draft: prDraft,
        auto_push: true,
      });
      setPrUrl(res.url);
      wb.toast("已成功创建 Pull Request");
      onDone();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-[85] flex items-center justify-center bg-black/35 p-4 backdrop-blur-[3px]"
      onMouseDown={onClose}
    >
      <div
        className="w-full max-w-[520px] overflow-hidden rounded-2xl border border-hairline-strong bg-panel text-fg shadow-pop"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-hairline px-4 py-3">
          <div className="flex items-center gap-2">
            <GitBranch size={15} className="text-accent" />
            <span className="font-display text-[14.5px] font-semibold">Git 一键交付</span>
            <span className="rounded bg-soft px-1.5 py-0.5 font-mono text-[11px] text-muted">{status.branch}</span>
          </div>
          <button type="button" onClick={onClose} className="rounded-md p-1 text-subtle hover:bg-hover hover:text-fg">
            <X size={15} />
          </button>
        </div>

        <div className="flex items-center gap-1 border-b border-hairline bg-soft/40 px-4 py-2">
          <button
            type="button"
            onClick={() => setTab("commit")}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-lg px-3 py-1 text-[12.5px] font-medium transition-colors",
              tab === "commit" ? "bg-panel text-fg shadow-pill" : "text-muted hover:text-fg",
            )}
          >
            <GitCommitHorizontal size={13.5} />
            提交与推送
            {status.dirty_count > 0 && <span className="font-mono text-[11px] text-amber-600 dark:text-amber-400">({status.dirty_count})</span>}
          </button>
          <button
            type="button"
            onClick={() => setTab("pr")}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-lg px-3 py-1 text-[12.5px] font-medium transition-colors",
              tab === "pr" ? "bg-panel text-fg shadow-pill" : "text-muted hover:text-fg",
            )}
          >
            <GitPullRequest size={13.5} />
            创建 Pull Request
          </button>
        </div>

        <div className="space-y-3 p-4">
          {err && (
            <div className="rounded-xl border border-red-500/30 bg-red-500/[0.07] px-3 py-2 text-[12px] leading-5 text-red-700 dark:text-red-300">
              {err}
            </div>
          )}

          {tab === "commit" ? (
            <>
              <div className="flex items-center justify-between">
                <span className="text-[12.5px] font-medium text-muted">提交信息（将自动暂存所有改动）</span>
                <button
                  type="button"
                  disabled={generating || !status.is_dirty}
                  onClick={() => void generateAi("commit")}
                  className="inline-flex items-center gap-1 rounded-lg border border-hairline-strong bg-soft/70 px-2.5 py-1 text-[11.5px] font-medium text-fg transition-colors hover:bg-hover disabled:opacity-45"
                >
                  {generating ? <Loader2 size={12} className="animate-spin" /> : <Sparkles size={12} className="text-accent" />}
                  AI 生成提交信息
                </button>
              </div>
              <textarea
                rows={4}
                value={commitMsg}
                onChange={(e) => setCommitMsg(e.target.value)}
                placeholder="feat: 描述本次提交的核心改动…"
                className="w-full resize-y rounded-xl border border-hairline-strong bg-bg px-3 py-2 text-[13px] outline-none focus:border-accent"
              />
              <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
                {!status.is_dirty && (status.ahead > 0 || !status.upstream) && (
                  <Button variant="outline" disabled={busy} onClick={() => void doPushOnly()}>
                    <Upload size={13} />
                    直接推送分支
                  </Button>
                )}
                <Button variant="outline" disabled={busy || !commitMsg.trim() || !status.is_dirty} onClick={() => void doCommit(false)}>
                  {busy ? <Loader2 size={13} className="animate-spin" /> : <GitCommitHorizontal size={13} />}
                  仅提交
                </Button>
                <Button variant="primary" disabled={busy || !commitMsg.trim() || !status.is_dirty} onClick={() => void doCommit(true)}>
                  {busy ? <Loader2 size={13} className="animate-spin" /> : <Upload size={13} />}
                  提交并推送
                </Button>
              </div>
            </>
          ) : (
            <>
              {!status.gh_available && (
                <div className="rounded-xl border border-amber-500/30 bg-amber-500/[0.08] px-3 py-2 text-[12px] text-amber-800 dark:text-amber-200">
                  未检测到本机 <code className="font-mono">gh</code> CLI。安装并执行 <code className="font-mono">gh auth login</code> 后即可一键创建 PR。
                </div>
              )}
              {prUrl && (
                <div className="flex items-center justify-between gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/[0.08] px-3 py-2 text-[12.5px] text-emerald-800 dark:text-emerald-200">
                  <span className="truncate font-mono">{prUrl}</span>
                  <a href={prUrl} target="_blank" rel="noreferrer" className="inline-flex shrink-0 items-center gap-1 font-medium underline">
                    打开 <ExternalLink size={12} />
                  </a>
                </div>
              )}
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 text-[12px] text-muted">
                  <span>目标分支</span>
                  <input
                    value={prBase}
                    onChange={(e) => setPrBase(e.target.value)}
                    className="h-7 w-28 rounded-lg border border-hairline-strong bg-bg px-2 font-mono text-[12px] text-fg outline-none focus:border-accent"
                  />
                </div>
                <button
                  type="button"
                  disabled={generating}
                  onClick={() => void generateAi("pr")}
                  className="inline-flex items-center gap-1 rounded-lg border border-hairline-strong bg-soft/70 px-2.5 py-1 text-[11.5px] font-medium text-fg transition-colors hover:bg-hover disabled:opacity-45"
                >
                  {generating ? <Loader2 size={12} className="animate-spin" /> : <Sparkles size={12} className="text-accent" />}
                  AI 生成 PR 说明
                </button>
              </div>
              <input
                value={prTitle}
                onChange={(e) => setPrTitle(e.target.value)}
                placeholder="PR 标题"
                className="h-9 w-full rounded-xl border border-hairline-strong bg-bg px-3 text-[13px] outline-none focus:border-accent"
              />
              <textarea
                rows={5}
                value={prBody}
                onChange={(e) => setPrBody(e.target.value)}
                placeholder="## 改动背景&#10;…&#10;&#10;## 主要变更&#10;- …"
                className="w-full resize-y rounded-xl border border-hairline-strong bg-bg px-3 py-2 text-[12.5px] outline-none focus:border-accent"
              />
              <div className="flex items-center justify-between pt-1">
                <label className="inline-flex cursor-pointer items-center gap-1.5 text-[12px] text-muted">
                  <input type="checkbox" checked={prDraft} onChange={(e) => setPrDraft(e.target.checked)} className="rounded" />
                  创建为 Draft PR
                </label>
                <Button variant="primary" disabled={busy || !prTitle.trim() || !status.gh_available} onClick={() => void doCreatePr()}>
                  {busy ? <Loader2 size={13} className="animate-spin" /> : <GitPullRequest size={13} />}
                  推送并创建 PR
                </Button>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
