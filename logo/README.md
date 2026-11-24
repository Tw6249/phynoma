# Phynoma 品牌与 Logo 参数规范

Phynoma 的正式视觉标识采用 **Scheme 01 · 黄金涌现（Golden Phi / Unfold）**，将自然黄金法则符号 `Φ` 与品牌首字母 `P` 融为一体，基于斐波那契黄金比例（`r₁ = 21`, `r₂ = 34`, `r₂/r₁ ≈ φ`）由中心公理奇点向外展开。

## 当前定稿参数

所有参数与配色统一记录在 [`brand.config.json`](./brand.config.json)（单一数据源）：

- **方案**：`golden-phi`（Golden Phi / Unfold）
- **线条粗细（`geometry.strokeWidth`）**：`5`
- **黄金外环展开角（`geometry.unfoldSweep`）**：`174°`
- **中心公理奇点半径（`geometry.coreRadius`）**：`6`
- **品牌渐变色（深色）**：`#6366F1`（0%）→ `#14B8A6`（52%）→ `#10B981`（100%）
- **品牌渐变色（浅色高对比）**：`#4F46E5`（0%）→ `#0D9488`（52%）→ `#059669`（100%）
- **桌面应用图标（`colors.appIcon`）**：玉白冰青浅彩底（`#EDF1FF → #F4FDFA → #DFFAF0` + 细雅青色描边）搭配高对比极光渐变图腾（`light-gradient`），通透轻盈，在浅色 Windows 任务栏与深色 Dock 下均清晰柔和；若需切换满底渐变白标或深色底，直接调整 `bgStops` 与 `markColor` 后重新生成即可。

## 以后如何修改参数或配色

1. **交互式预览调试**：在浏览器直接打开 [`studio.html`](./studio.html)，拖动滑块或调整色值观察不同尺寸与深浅背景效果。
2. **修改单一配置文件**：编辑 [`brand.config.json`](./brand.config.json) 中的 `geometry`、`optical` 或 `colors` 字段。
3. **一键同步全项目资产**（纯 Python 标准库，无第三方依赖）：

```bash
python scripts/generate_logo.py
# 或：python logo/phynoma_logo.py
```

该命令会自动重新生成并同步以下全部位置：

| 目标 | 产物 |
| --- | --- |
| 品牌主资产（`logo/out/`） | `phynoma-icon-color.svg`、`phynoma-icon-mono.svg`、`phynoma-app-icon.svg`、`phynoma-lockup-dark.svg`、`phynoma-lockup-light.svg`、`app-icon-1024.png`、`favicon.svg`、`favicon.ico` |
| 桌面端（`desktop/`） | `icon.svg`、`icon.png`（512×512）、`icon.ico`（Windows 多分辨率）、`icon.icns`（macOS 128–1024）、`main.cjs` 启动页内嵌 Logo |
| 前端 Web UI（`frontend/`） | `src/brand/logoConfig.ts`、`index.html` Favicon、`src/index.css` 品牌色变量 |
| VS Code 插件（`vscode-extension/`） | `media/icon.png`（128×128）、`media/activity-bar.svg`（24px 纯单色侧边栏图标）、`src/webviewHost.ts` 启动/错误页内嵌 Logo |
