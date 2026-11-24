import { useMemo, useState } from "react";
import { ChevronDown, Image as ImageIcon, RefreshCw, Route, Search } from "lucide-react";
import type { Lineup, ModelInfo, RoleConfig, RunConfig } from "../lib/types";
import { ROLE_META } from "../lib/roles";
import { fmtCtx, fmtPrice } from "../lib/format";
import { Badge, cn, Popover } from "./ui";

type EditableRole = "explorer" | "critic" | "converger" | "executor" | "direct";
const COLLAB_ROLES: EditableRole[] = ["explorer", "critic", "converger", "executor"];
const DISCUSS_ROLES: EditableRole[] = ["explorer", "critic", "converger"];
const FALLBACK_EFFORTS = ["low", "medium", "high"];
export const EFFORT_CN: Record<string, string> = { minimal: "最低", low: "低", medium: "中", high: "高", xhigh: "极高", max: "最高" };
const INHERITS: Partial<Record<EditableRole, string>> = { converger: "同评审", direct: "同评审" };

interface Props {
  config: RunConfig;
  models: ModelInfo[];
  modelsError: string | null;
  onReloadModels: () => void;
  onChange: (lineup: Lineup) => void;
}

export function RoleBar({ config, models, modelsError, onReloadModels, onChange, vertical, popSide = "bottom" }: Props & { vertical?: boolean; popSide?: "top" | "bottom" }) {
  const roles: EditableRole[] =
    config.mode === "direct" ? ["direct"] : config.mode === "discuss" ? DISCUSS_ROLES : COLLAB_ROLES;
  const set = (role: EditableRole, rc: RoleConfig | null) => onChange({ ...config.lineup, [role]: rc });

  return (
    <div className={cn("flex min-w-0 gap-1.5", vertical ? "flex-col items-stretch" : "flex-wrap items-center")}>
      {roles.map((role) => (
        <RoleCapsule
          key={role}
          wide={vertical}
          popSide={popSide}
          role={role}
          value={config.lineup[role]}
          inherited={role === "converger" || role === "direct" ? config.lineup.critic : null}
          models={models}
          modelsError={modelsError}
          onReloadModels={onReloadModels}
          onChange={(rc) => set(role, rc)}
        />
      ))}
    </div>
  );
}

function RoleCapsule({
  role, value, inherited, models, modelsError, onReloadModels, onChange, wide, popSide,
}: {
  wide?: boolean;
  popSide?: "top" | "bottom";
  role: EditableRole;
  value: RoleConfig | null;
  inherited: RoleConfig | null;
  models: ModelInfo[];
  modelsError: string | null;
  onReloadModels: () => void;
  onChange: (rc: RoleConfig | null) => void;
}) {
  const meta = ROLE_META[role];
  const Icon = meta.icon;
  const effective = value ?? inherited;
  const label = value ? value.model : INHERITS[role] ?? "—";

  return (
    <Popover
      className="w-[380px]"
      align={wide ? "right" : "left"}
      side={popSide}
      trigger={({ open, toggle }) => (
        <button
          type="button"
          onClick={toggle}
          title={effective ? `${meta.name}：${effective.model}${effective.effort ? ` · ${effective.effort}` : ""}` : meta.name}
          className={cn(
            "flex items-center gap-2 text-[12.5px] transition-colors",
            wide ? "h-9 w-full rounded-lg px-2.5" : "h-8 max-w-[230px] rounded-full border border-line px-2.5",
            open ? "bg-hover" : "hover:bg-hover",
          )}
        >
          <Icon size={13} className={meta.text} />
          <span className={cn("font-medium", wide && "w-11 text-left")}>{meta.name}</span>
          <span className="min-w-0 flex-1 truncate text-left font-mono text-[12px] text-muted">{label}</span>
          {value?.effort && <span className="shrink-0 text-subtle">{EFFORT_CN[value.effort] ?? value.effort}</span>}
          <ChevronDown size={12} className="shrink-0 text-subtle" />
        </button>
      )}
    >
      {(close) => (
        <ModelPicker
          role={role}
          value={value}
          canInherit={role in INHERITS}
          models={models}
          modelsError={modelsError}
          onReloadModels={onReloadModels}
          onChange={onChange}
          onClose={close}
          seed={inherited}
        />
      )}
    </Popover>
  );
}

export function ModelPicker({
  role, value, canInherit, models, modelsError, onReloadModels, onChange, onClose, seed,
}: {
  role: EditableRole;
  value: RoleConfig | null;
  canInherit: boolean;
  models: ModelInfo[];
  modelsError: string | null;
  onReloadModels: () => void;
  onChange: (rc: RoleConfig | null) => void;
  onClose: () => void;
  seed: RoleConfig | null;
}) {
  const [q, setQ] = useState("");
  const meta = ROLE_META[role];

  const sections = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const hit = (m: ModelInfo) =>
      !needle || m.id.toLowerCase().includes(needle) || m.name.toLowerCase().includes(needle);
    const groups = models.filter((m) => m.is_group && hit(m));
    const byProvider = new Map<string, ModelInfo[]>();
    for (const m of models) {
      if (m.is_group || !hit(m)) continue;
      const k = m.provider ?? m.id.split("/")[0];
      byProvider.set(k, [...(byProvider.get(k) ?? []), m]);
    }
    const out: [string, ModelInfo[]][] = [];
    if (groups.length) out.push(["路由组", groups]);
    for (const [k, v] of byProvider) out.push([k, v]);
    return out;
  }, [models, q]);

  const current = models.find((m) => m.id === value?.model);
  const baseEfforts = current?.efforts.length ? current.efforts : value ? FALLBACK_EFFORTS : [];
  // 当前配置的 effort 不在目录里时（例如路由组只报 low/high/max）也要能看到它
  const efforts = value?.effort && !baseEfforts.includes(value.effort) ? [...baseEfforts, value.effort] : baseEfforts;

  const pick = (m: ModelInfo) => {
    const base = value ?? seed ?? { model: m.id, effort: null, temperature: null };
    const effort = base.effort && (m.efforts.length === 0 || m.efforts.includes(base.effort)) ? base.effort : null;
    onChange({ ...base, model: m.id, effort });
  };

  return (
    <div className="flex max-h-[min(70vh,560px)] flex-col">
      <div className="flex items-center gap-2 border-b border-line px-3 py-2">
        <Search size={14} className="text-subtle" />
        <input
          autoFocus
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder={`为「${meta.name}」选择模型…`}
          className="min-w-0 flex-1 bg-transparent py-1 text-sm outline-none placeholder:text-subtle"
        />
        <button
          type="button"
          title="刷新模型目录"
          onClick={onReloadModels}
          className="rounded p-1 text-subtle hover:bg-hover hover:text-fg"
        >
          <RefreshCw size={13} />
        </button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto p-1.5">
        {canInherit && (
          <button
            type="button"
            onClick={() => {
              onChange(null);
              onClose();
            }}
            className={cn(
              "mb-1 flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left text-sm hover:bg-hover",
              value === null && "bg-hover",
            )}
          >
            <span>同评审</span>
            <span className="text-xs text-subtle">沿用评审的模型与推理强度</span>
          </button>
        )}
        {modelsError && (
          <div className="m-1 rounded-lg bg-red-500/10 p-2 text-xs text-red-600 dark:text-red-400">{modelsError}</div>
        )}
        {!modelsError && models.length === 0 && <div className="p-3 text-xs text-subtle">正在加载模型目录…</div>}
        {sections.map(([title, items]) => (
          <div key={title} className="mb-1">
            <div className="px-2.5 pb-1 pt-2 text-[11px] font-medium uppercase tracking-wide text-subtle">{title}</div>
            {items.map((m) => (
              <ModelRow key={m.id} m={m} selected={m.id === value?.model} onPick={() => pick(m)} />
            ))}
          </div>
        ))}
        {sections.length === 0 && models.length > 0 && <div className="p-3 text-xs text-subtle">没有匹配的模型。</div>}
      </div>

      {value && (
        <div className="border-t border-line px-3 py-2.5">
          <div className="mb-1.5 text-[11px] font-medium text-subtle">推理强度</div>
          <div className="flex flex-wrap gap-1">
            {[null, ...efforts].map((e) => (
              <button
                key={e ?? "default"}
                type="button"
                onClick={() => onChange({ ...value, effort: e })}
                className={cn(
                  "rounded-md border px-2 py-1 text-xs",
                  value.effort === e ? "border-fg/40 bg-hover font-medium" : "border-line text-muted hover:bg-hover",
                )}
              >
                {e ? EFFORT_CN[e] ?? e : "默认"}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function ModelRow({ m, selected, onPick }: { m: ModelInfo; selected: boolean; onPick: () => void }) {
  const ctx = fmtCtx(m.context);
  const price = fmtPrice(m);
  return (
    <button
      type="button"
      onClick={onPick}
      className={cn(
        "flex w-full flex-col gap-1 rounded-lg px-2.5 py-2 text-left hover:bg-hover",
        selected && "bg-hover ring-1 ring-inset ring-fg/15",
      )}
    >
      <div className="flex w-full items-center gap-2">
        <span className="min-w-0 flex-1 truncate font-mono text-[12.5px]">{m.id}</span>
        {m.is_group && (
          <Badge className="bg-indigo-500/10 text-indigo-600 dark:text-indigo-300">
            <Route size={10} />
            路由组
          </Badge>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-1 text-subtle">
        {m.name !== m.id && <span className="mr-1 truncate text-[11px]">{m.name}</span>}
        {ctx && <Badge>{ctx} ctx</Badge>}
        {m.images && (
          <Badge title="支持图片输入">
            <ImageIcon size={10} />
            多模态
          </Badge>
        )}
        {price && <Badge title="每百万 token 输入 / 输出（美元）">{price}</Badge>}
        {m.efforts.length > 0 && <Badge title="可选推理强度">{m.efforts.join("/")}</Badge>}
      </div>
    </button>
  );
}
