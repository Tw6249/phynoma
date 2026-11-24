# Phynoma 架构、编排管线与评估记录

本文档说明 Phynoma 的代码结构、多角色协作状态机、模型与编码评估数据，以及当前已知局限。

## 目录结构

```text
backend/
  studio/core/      编排内核（纯 Python，无第三方 Agent 框架）
    builtin_gateway.py 内置多协议网关（OpenAI / Anthropic / Gemini、路由组、容灾、预算）
    gateway.py         外部 Magpie 网关客户端与统一抽象
    contracts.py       Pydantic 契约：Verdict / ExecutionSpec / ExperimentPlan / RunConfig
    roles.py           各角色消息构造与上下文隔离
    pipeline.py        deliberate() 与 execute() 状态机，一切进度以结构化事件流输出
    tools.py           工作区文件读写、搜索、命令执行与权限裁剪
    codex.py           OpenAI Codex CLI 沙箱执行引擎桥接
  studio/workspace/ 文件树访问（fs.py）、改动快照与撤销（changes.py）、进程执行（proc.py）
  studio/store/     SQLite 持久化：会话、运行、事件日志、预设、假说台账与用量
  studio/api/       FastAPI：REST + 可续读 SSE、工具审批、终端；托管 frontend/dist
  studio/cli.py     命令行入口
  prompts/          各角色提示词模板（修改提示词无需改代码）
  eval/             价值评估（协作 vs 直答盲评）与编码评估（隐藏测试集）
  tests/            单元测试（离线假网关，无需联网）
frontend/           React + Vite + TypeScript + Tailwind 工作台前端
desktop/            Electron 跨平台桌面端（Windows Mica / macOS Vibrancy / Linux 原生打包）
vscode-extension/   VS Code 扩展（Activity Bar 侧边栏 + 编辑器标签页 + Node 侧代理）
logo/               Phynoma 品牌规范、参数化生成器与交互式调试工坊
magpie-plugin/      可选外部 Magpie Agent 插件
scripts/            Windows (.ps1) 与 macOS/Linux (.sh) 启动、开发与桌面集成脚本
docs/               参考文档、架构文档、API 契约与历史设计笔记（docs/notes/）
```

## 多角色协作管线

| 角色 | 默认模型（路由组） | 输入 | 输出 |
| --- | --- | --- | --- |
| **发散** | `group/explorer`（如 GPT / DeepSeek） | 任务、会话上下文、（上一稿 + 评审意见） | Markdown 方案（流式，绑定工作区时可只读代码） |
| **评审** | `group/critic`（默认严格服从契约的模型） | 任务、当前稿 | `Verdict`（分数 + 分级问题 `blocking / major / minor`） |
| **收敛** | `group/critic`（推理强度 `low`） | 终稿 + 最后一次评审 + 执行者工具清单 | `ExecutionSpec` |
| **执行** | `group/executor` | **仅接收规格书（上下文隔离）** | 交付物（流式，可调用工作区工具） |
| **验收（可选）** | 同收敛 | 验收标准 + 交付物 | 逐条核对；不通过则自动返工一次 |

关键设计约束：

- **代码决策放行**：是否进入收敛由确定性条件 `score >= pass_score（默认 7）且无 blocking 问题` 控制，而非模型自判。
- **强制收敛兜底**：达到最大辩论轮次仍未通过时强制收敛，无法当场消化的问题必须写入非空的 `unresolved_risks` 并在界面显式标黄。
- **会话上下文隔离**：历史上下文仅保留前几轮的「用户提问 + 最终交付」，永不把中间辩论噪声灌入下一轮。
- **统一日期注入**：所有角色系统提示自动注入当天日期。

## 价值评估（M1 闸门：协作 vs 直答）

在 8 个开放式日常与规划任务（[`backend/eval/tasks.yaml`](../backend/eval/tasks.yaml)）上对比「评审模型单独直答」与「完整协作管线」，使用第三方模型交换 A/B 顺序各评一次（两次不一致记为平局）：

| 轮次 | 收敛者提示词策略 | 协作胜 / 直答胜 / 平 | 每题成本（协作 / 直答） | 平均耗时（协作 / 直答） |
| --- | --- | --- | --- | --- |
| v1 | 初版 | 7 / 0 / 1 | `$0.095` / `$0.011` | `262s` / `55s` |
| v2 | + 日期、工具感知、验收覆盖、**规格书仅写做法** | 4 / 1 / 3 | `$0.109` / `$0.012` | `304s` / `60s` |
| v3 | 撤回「仅写做法」，其余保留（当前版本） | **7 / 1 / 0** | `$0.122` / `$0.010` | `342s` / `51s` |

**主要结论**：

- 开放式规划与高复杂度文案/方案任务中，协作管线在边界条件、口径一致性和可验证标准上显著优于单次直答；代价是约 12 倍成本与 6–7 倍耗时，因此简单任务应直接使用单模型模式。
- 质量增益主要来源于收敛者写出的具体规格内容；过度精简规格书（v2）会让廉价执行者掉分。
- 初评样本量为 8 题，建议结合 `eval/results/<时间>/blind.md` 进行人工盲评（盲评前勿查看 `key.json`）。

## 编码评估（10 道隐藏测试项目题）

在 10 道带隐藏测试的小项目题（[`backend/eval/coding/tasks`](../backend/eval/coding/tasks)）上走与界面完全一致的生产路径，覆盖跨文件修 Bug、新功能、多文件 CLI、重构、遵守 `AGENTS.md` 约定与表达式求值（2026-11-21 结果）：

| 组合 | 解决 | 每题成本 | 平均耗时 |
| --- | --- | --- | --- |
| 内置智能体 + DeepSeek V4 Pro | **10/10** | **`$0.006`** | **`19s`** |
| 内置智能体 + GPT-6.2 Sol | 10/10 | `$0.08` | `73s` |
| Codex + GPT-6.2 Sol | 10/10 | `$0.12` | `89s` |
| 协作（默认阵容，执行者 DeepSeek Flash） | 9/10 | `$0.09` | `234s` |
| 协作 + Codex 执行 | 9/10 | `$0.19` | `240s` |

**主要结论**：

- **明确编码任务优先使用「智能体」模式 + 高性价比推理模型**：正确率与昂贵组合持平，成本低一个数量级，速度快 4–5 倍。
- **协作模式不适合需求已明确的小型编码题**，更适合开放式方案设计与多视角论证。
- **Codex CLI 引擎的核心价值在于 OS 级沙箱安全**（免逐条确认命令），代价是同模型下约 1.5 倍输入 token 开销。

## M0 模型探测记录（2026-11-21）

运行 `scripts/probe_models.py` 探测不同上游通道对结构化契约与系统提示的服从度：

| 模型 | 严格 JSON Schema | 服从自定义系统提示 | 固定开销（输入 token） |
| --- | --- | --- | --- |
| `deepseek/deepseek-v4-pro` | ✅ | ✅ | `7` |
| `deepseek/deepseek-flash` | ✅ | ✅ | `33` |
| `my-gpt/gpt-6.2-sol` | ✅ | ❌（注入 Codex 系统提示） | `13` |
| `my-gpt/gpt-6.2-astra` | ✅ | ⚠️ 时好时坏 | `13` |
| `kdy-gpt-l/gpt-6.2-sol` | ✅ | ❌（注入 Codex 系统提示） | `5423` |

因此默认阵容将需要严格遵守 JSON 契约和角色边界的 **评审 / 收敛** 路由至高服从度模型，而把自由发散交给擅长创意探索的模型。

## 已知局限与演进方向

- **评审者暂未配备只读工具**：遇到外部事实核查类任务时，评审者可能因无法直接查证而误判；计划为评审者补充只读文件与检索工具。
- **终端面板非交互式 PTY**：每条命令以独立进程执行，不支持交互式键盘输入；常驻开发服务器需在终端面板内运行并手动停止。
- **内置浏览器基于 iframe**：适合预览本地开发服务器与工作区 HTML，部分禁止嵌入的外部站点需在外部浏览器打开。
- **协作耗时优化**：单次多轮协作约 3–10 分钟（主要消耗在推理 token），可通过降低发散者推理强度或在首轮评审达到高分时快捷收敛来提速。
- **前端打包体积**：目前前端主 bundle 约 580 KB，尚未做细粒度路由/组件级代码分割。

## 历史设计文档归档

- HTTP / SSE v2 契约：[docs/api-v2.md](./api-v2.md)
- 初版架构规划：[docs/notes/规划方案.md](./notes/规划方案.md)
- 演进与改进记录：[docs/notes/继续改进.md](./notes/继续改进.md)
- 产品设计理念：[docs/notes/理念.md](./notes/理念.md)
- 早期背景讨论：[docs/notes/原始对话.md](./notes/原始对话.md)
