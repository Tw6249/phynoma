import React from "react";
import ReactDOM from "react-dom/client";
// 界面字体随应用打包，不依赖系统字体与网络（字体栈见 tailwind.config.js）
import "@fontsource-variable/google-sans-flex/opsz.css"; // 字重轴 + 光学尺寸轴：小字号自动更开阔
import "@fontsource-variable/noto-sans-sc";
import "@fontsource-variable/google-sans-code";
import "@fontsource-variable/google-sans-code/wght-italic.css"; // 代码注释用真斜体
import "katex/dist/katex.min.css";
import "./index.css";
import { applyTheme, getThemePref } from "./lib/theme";
import { DialogProvider } from "./components/DialogProvider";
import App from "./App";

applyTheme(getThemePref(), false); // 渲染前就套用主题，避免闪烁

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <DialogProvider>
      <App />
    </DialogProvider>
  </React.StrictMode>,
);
