import { useMemo } from "react";
import { unifiedDiff } from "./diff";
import { cn } from "../components/ui";

export function DiffView({ before, after }: { before: string | null | undefined; after: string | null | undefined }) {
  const lines = useMemo(() => unifiedDiff(before, after), [before, after]);
  if (before == null && after == null) {
    return <div className="p-4 text-xs text-subtle">二进制文件，无法显示差异。</div>;
  }
  if (lines.length === 0) {
    return <div className="p-4 text-xs text-subtle">内容没有变化。</div>;
  }
  return (
    <div className="overflow-x-auto font-mono text-[12px] leading-[1.6]">
      <table className="w-full border-collapse">
        <tbody>
          {lines.map((l, i) =>
            l.kind === "gap" ? (
              <tr key={i} className="bg-hover/60 text-subtle">
                <td colSpan={4} className="px-3 py-0.5 text-[11px]">⋯ 未改动的 {l.hidden} 行</td>
              </tr>
            ) : (
              <tr
                key={i}
                className={cn(
                  l.kind === "add" && "bg-emerald-500/10",
                  l.kind === "del" && "bg-red-500/10",
                )}
              >
                <td className="w-10 select-none border-r border-line/60 px-2 text-right text-subtle">{l.oldNo ?? ""}</td>
                <td className="w-10 select-none border-r border-line/60 px-2 text-right text-subtle">{l.newNo ?? ""}</td>
                <td
                  className={cn(
                    "w-5 select-none text-center",
                    l.kind === "add" && "text-emerald-600 dark:text-emerald-400",
                    l.kind === "del" && "text-red-600 dark:text-red-400",
                  )}
                >
                  {l.kind === "add" ? "+" : l.kind === "del" ? "−" : ""}
                </td>
                <td className="whitespace-pre pr-4">{l.text || " "}</td>
              </tr>
            ),
          )}
        </tbody>
      </table>
    </div>
  );
}
