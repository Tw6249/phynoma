import type { ReactNode } from "react";
import { Code2, FileSearch, FlaskConical, ListTodo, Sparkles } from "lucide-react";
import { ROLE_META, roleMeta } from "../lib/roles";
import type { ModeSpec, RunConfig, Workspace } from "../lib/types";
import { modeIcon } from "../modes/iconMap";
import { Logo } from "./Logo";
import { cn } from "./ui";

interface ExampleItem {
  icon: typeof Sparkles;
  title: string;
  prompt: string;
}

const GENERAL: ExampleItem[] = [
  { icon: Code2, title: "写一个重复图片扫描脚本", prompt: "写一个 Python 脚本：扫描指定目录下的重复图片（按内容哈希），输出分组报告。" },
  { icon: ListTodo, title: "规划 30 分钟高效周会", prompt: "给一个 5 人的研发团队设计每周例会的流程和模板，目标是 30 分钟内结束。" },
  { icon: Sparkles, title: "梳理产品技术方案", prompt: "帮我拆解一个本地优先桌面应用的架构设计要点，列出核心权衡与最小落地方案。" },
];

const CODING: ExampleItem[] = [
  { icon: FileSearch, title: "速览项目结构与入口", prompt: "读一下这个项目的结构，用一段话说明它是做什么的，并列出核心入口文件。" },
  { icon: ListTodo, title: "扫描全仓 TODO 清单", prompt: "找出项目里所有的 TODO，按文件整理成清单并标注优先级。" },
  { icon: Code2, title: "检查近期改动与测试", prompt: "检查当前工作区的未提交改动，评估潜在边界问题并运行相关测试。" },
];

const RESEARCH: ExampleItem[] = [
  {
    icon: FlaskConical,
    title: "预测误差触发记忆重放对照实验",
    prompt: "检验一个核心假说：在非平稳奖励环境下，具备显式预测误差触发记忆重放的智能体是否比标准无状态基线更快适应规则突变？请设计公平对照实验。",
  },
  {
    icon: FlaskConical,
    title: "小样本信用分配对照",
    prompt: "探索信用分配机制：局部对比预测更新 vs 标准反向传播在极小样本（N=50）组合泛化任务上谁更优？给出可证伪的死刑线与最小 Python 对照实验。",
  },
];

export function Welcome({
  onPick,
  workspace,
  mode,
  modeSpec,
  picker,
}: {
  onPick: (text: string) => void;
  workspace: Workspace | null;
  mode: RunConfig["mode"];
  modeSpec?: ModeSpec | null;
  picker: ReactNode;
}) {
  const specExamples: ExampleItem[] =
    modeSpec && modeSpec.examples.length > 0
      ? modeSpec.examples
          .filter((ex) => ex.requires_workspace === null || (ex.requires_workspace ? !!workspace : !workspace))
          .slice(0, 3)
          .map((ex) => ({ icon: modeIcon(ex.icon), title: ex.title, prompt: ex.prompt }))
      : [];
  const examples =
    specExamples.length > 0
      ? specExamples
      : mode === "research"
        ? RESEARCH
        : workspace
          ? CODING
          : GENERAL;

  const isExtensionStageMode =
    mode === "collab" || mode === "discuss" || mode === "research" || (modeSpec && modeSpec.stages.length > 1);

  return (
    <div className="studio-hero-glow flex min-h-[calc(100vh-280px)] flex-col items-center justify-center rounded-3xl px-2 pb-4 pt-12 text-center">
      <div className="animate-staggerIn">
        <Logo size={34} />
      </div>

      <h1
        className="hero-title mt-4 font-display text-[26px] font-semibold tracking-[-0.025em] text-fg animate-staggerIn"
        style={{ animationDelay: "35ms" }}
      >
        {mode === "research"
          ? "验证一个可证伪假说"
          : modeSpec && mode !== "direct" && mode !== "plan"
            ? modeSpec.name
            : workspace
              ? workspace.name
              : "开始一个新任务"}
      </h1>

      <div
        className="mt-2.5 inline-flex items-center gap-1 rounded-full border border-hairline-strong bg-panel/85 px-2.5 py-0.5 text-[13px] text-muted shadow-pill backdrop-blur-sm animate-staggerIn"
        style={{ animationDelay: "70ms" }}
      >
        {picker}
      </div>

      {/* 仅在用户显式启用了多阶段扩展模式时，展示简洁的阶段提示；核心底座保持极致留白 */}
      {isExtensionStageMode && modeSpec && modeSpec.stages.length > 1 ? (
        <div
          className="mt-4 inline-flex flex-wrap items-center justify-center gap-1.5 rounded-full border border-mode/20 bg-mode/[0.06] px-3 py-1 text-[12px] text-fg/80 animate-staggerIn"
          style={{ animationDelay: "100ms" }}
        >
          {modeSpec.stages.map((stage, i) => (
            <span key={`${stage.role}-${i}`} className="inline-flex items-center gap-1">
              <span className={cn("h-1.5 w-1.5 rounded-full", (ROLE_META[stage.role as keyof typeof ROLE_META] ?? roleMeta(stage.role)).dot)} />
              <span>{stage.label}</span>
              {i < modeSpec.stages.length - 1 && <span className="ml-0.5 text-subtle/60">→</span>}
            </span>
          ))}
        </div>
      ) : (
        modeSpec && mode !== "direct" && modeSpec.tagline && (
          <p className="mt-3 max-w-[460px] text-[12.5px] text-subtle animate-staggerIn" style={{ animationDelay: "100ms" }}>
            {modeSpec.tagline}
          </p>
        )
      )}

      {/* 极简单行提示胶囊（取代沉重的大卡片墙） */}
      <div
        key={`${mode}-${workspace ? "ws" : "free"}`}
        className="mt-7 flex max-w-[640px] flex-wrap items-center justify-center gap-2 animate-staggerIn"
        style={{ animationDelay: "120ms" }}
      >
        {examples.map((item) => {
          const Icon = item.icon;
          return (
            <button
              key={item.title}
              type="button"
              onClick={() => onPick(item.prompt)}
              className="group inline-flex items-center gap-1.5 rounded-full border border-hairline bg-panel/80 px-3.5 py-1.5 text-[12.5px] text-muted shadow-pill transition-all duration-150 hover:border-mode/35 hover:bg-panel hover:text-fg active:scale-[0.98]"
            >
              <Icon size={13.5} className="shrink-0 text-subtle transition-colors group-hover:text-mode" />
              <span>{item.title}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
