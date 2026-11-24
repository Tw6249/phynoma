import { AlertTriangle, ClipboardList } from "lucide-react";
import type { ExecutionSpec } from "../lib/types";
import { Badge, cn } from "./ui";

export function RiskList({ risks }: { risks: string[] }) {
  if (!risks.length) return null;
  return (
    <div className="rounded-lg border border-amber-500/30 bg-amber-500/[0.06] px-3 py-2">
      <div className="flex items-center gap-1.5 text-[12px] font-medium text-amber-700 dark:text-amber-300">
        <AlertTriangle size={13} />
        未解决的风险
      </div>
      <ul className="mt-1 list-disc space-y-0.5 pl-5 text-[13px] leading-6">
        {risks.map((r, i) => (
          <li key={i}>{r}</li>
        ))}
      </ul>
    </div>
  );
}

function Section({ title, items, numbered }: { title: string; items: string[]; numbered?: boolean }) {
  if (!items.length) return null;
  const List = numbered ? "ol" : "ul";
  return (
    <div>
      <div className="text-[12px] font-medium text-subtle">{title}</div>
      <List className={cn("mt-1 space-y-1 pl-5 text-[13px] leading-6 marker:text-subtle", numbered ? "list-decimal" : "list-disc")}>
        {items.map((s, i) => (
          <li key={i} className="whitespace-pre-wrap">
            {s}
          </li>
        ))}
      </List>
    </div>
  );
}

function Body({ spec }: { spec: ExecutionSpec }) {
  return (
    <div className="space-y-3">
      <div>
        <div className="text-[12px] font-medium text-subtle">目标</div>
        <div className="mt-0.5 text-[13px] leading-6">{spec.goal}</div>
      </div>
      <div>
        <div className="text-[12px] font-medium text-subtle">交付物格式</div>
        <div className="mt-0.5 text-[13px] leading-6">{spec.deliverable_format}</div>
      </div>
      {spec.context.trim() && (
        <div>
          <div className="text-[12px] font-medium text-subtle">背景信息</div>
          <div className="mt-0.5 whitespace-pre-wrap text-[13px] leading-6">{spec.context}</div>
        </div>
      )}
      <Section title="步骤" items={spec.steps} numbered />
      <Section title="约束" items={spec.constraints} />
      <Section title="验收标准" items={spec.acceptance_criteria} />
      <RiskList risks={spec.unresolved_risks} />
    </div>
  );
}

/** 执行规格书。bare：嵌在工作记录里，不带外框 */
export function SpecView({ spec, forced, edited, collapsedByDefault, bare }: {
  spec: ExecutionSpec; forced: boolean; edited?: boolean; collapsedByDefault?: boolean; bare?: boolean;
}) {
  if (bare) {
    return (
      <div className="py-1">
        {(forced || edited) && (
          <div className="mb-2 flex gap-1">
            {forced && <Badge className="bg-amber-500/15 text-amber-700 dark:text-amber-300">强制收敛</Badge>}
            {edited && <Badge className="bg-sky-500/15 text-sky-700 dark:text-sky-300">已人工修改</Badge>}
          </div>
        )}
        <Body spec={spec} />
      </div>
    );
  }
  return (
    <details open={!collapsedByDefault} className="group rounded-xl border border-line bg-panel px-3.5 py-2.5 shadow-card">
      <summary className="flex cursor-pointer list-none items-center gap-2 text-[13px] font-medium">
        <ClipboardList size={15} className="text-indigo-500" />
        执行规格书
        {forced && <Badge className="bg-amber-500/15 text-amber-700 dark:text-amber-300">强制收敛</Badge>}
        {edited && <Badge className="bg-sky-500/15 text-sky-700 dark:text-sky-300">已人工修改</Badge>}
        <span className="ml-auto text-xs font-normal text-subtle group-open:hidden">展开</span>
      </summary>
      <div className="mt-3">
        <Body spec={spec} />
      </div>
    </details>
  );
}
