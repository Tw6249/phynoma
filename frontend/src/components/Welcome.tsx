import type { ReactNode } from "react";
import { ArrowUpRight, Code2, FileSearch, FlaskConical, ListTodo, Sparkles } from "lucide-react";
import { ROLE_META, roleMeta } from "../lib/roles";
import type { ModeSpec, RunConfig, Workspace } from "../lib/types";
import { modeIcon } from "../modes/iconMap";
import { Logo } from "./Logo";
import { cn } from "./ui";

interface ExampleItem {
  icon: typeof Sparkles;
  title: string;
  subtitle: string;
  prompt: string;
}

const GENERAL: ExampleItem[] = [
  {
    icon: Sparkles,
    title: "咖啡馆会员储值方案",
    subtitle: "设计档位、赠送比例、防亏损规则与百字海报文案",
    prompt: "为一家社区独立咖啡馆设计会员储值方案：档位、赠送比例、防亏损规则和一段 100 字以内的海报文案。",
  },
  {
    icon: ListTodo,
    title: "30 分钟高效创业例会",
    subtitle: "为 5 人团队梳理周会节奏、议程与复用模板",
    prompt: "给一个 5 人的创业团队设计每周例会的流程和模板，目标是 30 分钟内结束。",
  },
  {
    icon: Sparkles,
    title: "杭州两日小众行程",
    subtitle: "预算 1500 元，偏好安静出片路线与时间安排",
    prompt: "帮我规划一个两天的杭州周末行程，预算 1500 元，偏好人少、能拍照的地方。",
  },
  {
    icon: Code2,
    title: "重复图片哈希扫描脚本",
    subtitle: "用 Python 按内容哈希扫描目录并生成分组报告",
    prompt: "写一个 Python 脚本：扫描指定目录下的重复图片（按内容哈希），输出分组报告。",
  },
];

const CODING: ExampleItem[] = [
  {
    icon: FileSearch,
    title: "速览项目架构与入口",
    subtitle: "读取目录结构，一句话总结定位并列出核心入口文件",
    prompt: "读一下这个项目的结构，用一段话说明它是做什么的，并列出入口文件。",
  },
  {
    icon: ListTodo,
    title: "整理全仓 TODO 清单",
    subtitle: "扫描项目中所有待办标记并按文件归类汇总",
    prompt: "找出项目里所有的 TODO，按文件整理成清单。",
  },
  {
    icon: Code2,
    title: "补充 README 快速开始",
    subtitle: "梳理依赖安装、环境变量与本地启动的清晰步骤",
    prompt: "给 README.md 补充一节「快速开始」，写清安装和运行步骤。",
  },
  {
    icon: Sparkles,
    title: "搭建简洁个人主页",
    subtitle: "新建 index.html 现代主页并给出本地预览方式",
    prompt: "新建 index.html，做一个简洁的个人主页，然后告诉我怎么预览。",
  },
];

const RESEARCH: ExampleItem[] = [
  {
    icon: FlaskConical,
    title: "预测误差触发记忆重放",
    subtitle: "非平稳奖励环境下对比无状态基线的规则突变适应速度",
    prompt: "检验一个核心假说：在非平稳奖励环境下，具备显式预测误差触发记忆重放的智能体是否比标准无状态基线更快适应规则突变？请设计公平对照实验。",
  },
  {
    icon: FlaskConical,
    title: "小样本信用分配对照",
    subtitle: "局部对比预测更新 vs 反向传播在 N=50 组合泛化上的死刑线",
    prompt: "探索信用分配机制：局部对比预测更新 vs 标准反向传播在极小样本（N=50）组合泛化任务上谁更优？给出可证伪的死刑线与最小 Python 对照实验。",
  },
  {
    icon: FlaskConical,
    title: "好奇心采样的失败边界",
    subtitle: "稀疏奖励迷宫中同预算对比 ε-greedy 与随机重启基线",
    prompt: "检验主动信息增益采样（好奇心驱动）在稀疏奖励迷宫中是否真的优于同等预算下的 ε-greedy 与随机重启基线，并识别其失败边界。",
  },
  {
    icon: FlaskConical,
    title: "符号归纳 vs 神经外推拐点",
    subtitle: "从第一性原理构造 3× 外推长度实验并捕获崩溃反例",
    prompt: "从第一性原理构造一个可检验的符号归纳 vs 神经近似对照实验：测试外推长度 3× 时的崩溃拐点并记录反例。",
  },
];

export function Welcome({ onPick, workspace, mode, modeSpec, picker }: {
  onPick: (text: string) => void;
  workspace: Workspace | null;
  mode: RunConfig["mode"];
  modeSpec?: ModeSpec | null;
  picker: ReactNode;
}) {
  const specExamples: ExampleItem[] = modeSpec && modeSpec.examples.length > 0
    ? modeSpec.examples
        .filter((ex) => ex.requires_workspace === null || (ex.requires_workspace ? !!workspace : !workspace))
        .map((ex) => ({
          icon: modeIcon(ex.icon),
          title: ex.title,
          subtitle: ex.desc,
          prompt: ex.prompt,
        }))
    : [];
  const examples = specExamples.length > 0 ? specExamples : mode === "research" ? RESEARCH : workspace ? CODING : GENERAL;
  const isLegacyMode = mode === "research" || mode === "discuss" || mode === "collab" || mode === "plan" || mode === "direct";
  const flow = ["explorer", "critic", "converger", "executor"] as const;
  const discussFlow = ["explorer", "critic", "converger"] as const;
  const researchFlow = [
    { key: "explorer" as const, name: "假说探索" },
    { key: "critic" as const, name: "红队证伪" },
    { key: "converger" as const, name: "实验设计" },
    { key: "executor" as const, name: "对照执行" },
    { key: "verifier" as const, name: "实证裁决" },
  ];
  return (
    <div className="studio-hero-glow flex min-h-[calc(100vh-270px)] flex-col items-center justify-center rounded-3xl px-2 pb-6 pt-10 text-center">
      <div className="animate-staggerIn">
        <Logo size={36} />
      </div>
      <h1
        className="hero-title mt-5 font-display text-[28px] font-semibold tracking-[-0.025em] text-fg animate-staggerIn"
        style={{ animationDelay: "40ms" }}
      >
        {mode === "research"
          ? "今天要证伪哪个假说？"
          : !isLegacyMode && modeSpec
            ? modeSpec.name
            : workspace
              ? "接下来构建什么？"
              : "今天想做点什么？"}
      </h1>
      <div
        className="mt-2.5 inline-flex items-center gap-1 rounded-full border border-hairline-strong bg-panel/85 px-2.5 py-0.5 text-[13px] text-muted shadow-pill backdrop-blur-sm animate-staggerIn"
        style={{ animationDelay: "80ms" }}
      >
        <span className="pl-1 text-[12px] text-subtle">工作区</span>
        {picker}
      </div>

      <div
        className="mt-4 flex flex-wrap items-center justify-center gap-1.5 text-[12.5px] text-subtle animate-staggerIn"
        style={{ animationDelay: "120ms" }}
      >
        {mode === "research" ? (
          <div className="inline-flex flex-wrap items-center justify-center gap-1.5 rounded-full border border-mode/20 bg-mode/[0.06] px-3 py-1">
            {researchFlow.map((r, i) => (
              <span key={r.key} className="inline-flex items-center gap-1 text-fg/80">
                <span className={cn("h-1.5 w-1.5 rounded-full", ROLE_META[r.key].dot)} />
                <span>{r.name}</span>
                {i < researchFlow.length - 1 && <span className="ml-0.5 text-subtle/60">{i === 0 ? "⇄" : "→"}</span>}
              </span>
            ))}
          </div>
        ) : mode === "discuss" ? (
          <div className="inline-flex flex-wrap items-center justify-center gap-1.5 rounded-full border border-mode/20 bg-mode/[0.06] px-3 py-1">
            {discussFlow.map((r, i) => (
              <span key={r} className="inline-flex items-center gap-1 text-fg/80">
                <span className={cn("h-1.5 w-1.5 rounded-full", ROLE_META[r].dot)} />
                <span>{ROLE_META[r].name}</span>
                {i < discussFlow.length - 1 && <span className="ml-0.5 text-subtle/60">{i === 0 ? "⇄" : "→"}</span>}
              </span>
            ))}
            <span className="ml-1 text-[11.5px] text-subtle">· 只读探讨</span>
          </div>
        ) : mode === "collab" ? (
          <div className="inline-flex flex-wrap items-center justify-center gap-1.5 rounded-full border border-mode/20 bg-mode/[0.06] px-3 py-1">
            {flow.map((r, i) => (
              <span key={r} className="inline-flex items-center gap-1 text-fg/80">
                <span className={cn("h-1.5 w-1.5 rounded-full", ROLE_META[r].dot)} />
                <span>{ROLE_META[r].name}</span>
                {i < flow.length - 1 && <span className="ml-0.5 text-subtle/60">→</span>}
              </span>
            ))}
          </div>
        ) : mode === "plan" ? (
          <span>规划执行：先只读调研并给出可执行计划，等你批准后再动手修改代码。</span>
        ) : !isLegacyMode && modeSpec ? (
          modeSpec.stages.length > 1 ? (
            <div className="flex flex-col items-center gap-1.5">
              <div className="inline-flex flex-wrap items-center justify-center gap-1.5 rounded-full border border-mode/20 bg-mode/[0.06] px-3 py-1">
                {modeSpec.stages.map((stage, i) => (
                  <span key={`${stage.role}-${i}`} className="inline-flex items-center gap-1 text-fg/80">
                    <span className={cn("h-1.5 w-1.5 rounded-full", roleMeta(stage.role).dot)} />
                    <span>{stage.label}</span>
                    {i < modeSpec.stages.length - 1 && <span className="ml-0.5 text-subtle/60">→</span>}
                  </span>
                ))}
              </div>
              {modeSpec.tagline && <span className="max-w-[560px] text-[12px] text-subtle">{modeSpec.tagline}</span>}
            </div>
          ) : (
            <span>{modeSpec.tagline || modeSpec.name}</span>
          )
        ) : workspace ? (
          <span>智能体会读代码、改文件、跑命令；所有改动都有快照，可以一键撤销。</span>
        ) : (
          <span>智能体模式：单个模型直接回答。选择项目文件夹后，它还能读写文件、运行命令。</span>
        )}
      </div>

      <div key={`${mode}-${workspace ? "ws" : "free"}`} className="mt-8 grid w-full max-w-[660px] grid-cols-1 gap-2.5 text-left sm:grid-cols-2">
        {examples.map((item, idx) => {
          const Icon = item.icon;
          return (
            <button
              key={item.title}
              type="button"
              onClick={() => onPick(item.prompt)}
              style={{ animationDelay: `${140 + idx * 45}ms` }}
              className="group animate-staggerIn flex flex-col justify-between gap-2 rounded-2xl border border-hairline bg-panel/80 p-3.5 text-left shadow-pill transition-[color,background-color,border-color,box-shadow,transform] duration-200 ease-spring hover:-translate-y-[2px] hover:border-mode/35 hover:bg-panel hover:shadow-card active:translate-y-0 active:scale-[0.985]"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-soft text-subtle transition-colors duration-200 group-hover:bg-mode/15 group-hover:text-mode">
                  <Icon size={14} strokeWidth={1.85} />
                </span>
                <ArrowUpRight size={14} className="shrink-0 text-subtle opacity-0 transition-[opacity,transform,color] duration-200 ease-spring group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-mode group-hover:opacity-100" />
              </div>
              <div className="min-w-0">
                <div className="truncate text-[13.5px] font-medium text-fg/90 transition-colors group-hover:text-fg">
                  {item.title}
                </div>
                <div className="mt-0.5 line-clamp-2 text-[12px] leading-[1.55] text-subtle transition-colors group-hover:text-muted">
                  {item.subtitle}
                </div>
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
}
