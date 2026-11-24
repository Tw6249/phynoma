/** @type {import('tailwindcss').Config} */
const token = (name) => `rgb(var(--${name}) / <alpha-value>)`;

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  // 跟随系统，或由 <html class="light|dark"> 手动指定
  darkMode: ["variant", ["@media (prefers-color-scheme: dark) { &:not(.light *) }", "&:is(.dark *)"]],
  theme: {
    extend: {
      colors: {
        bg: token("bg"),
        panel: token("panel"),
        sidebar: token("sidebar"),
        hover: token("hover"),
        soft: token("soft"),
        line: token("line"),
        fg: token("fg"),
        muted: token("muted"),
        subtle: token("subtle"),
        accent: token("accent"),
        mode: token("mode-accent"),
      },
      // 前三项字体随应用打包（main.tsx 引入 @fontsource-variable），其余仅作兜底。
      // Google Sans Flex 带光学尺寸轴，标题与正文同一字体即可，大字号会自动收紧
      fontFamily: {
        sans: [
          "Google Sans Flex Variable", "Noto Sans SC Variable", "Segoe UI Variable Text", "Segoe UI", "-apple-system",
          "PingFang SC", "Microsoft YaHei UI", "Microsoft YaHei", "sans-serif",
        ],
        display: [
          "Google Sans Flex Variable", "Noto Sans SC Variable", "Segoe UI Variable Display", "Segoe UI", "-apple-system",
          "PingFang SC", "Microsoft YaHei UI", "sans-serif",
        ],
        // Google Sans Code 没有中文，代码里的中文落到思源黑体；它缺的符号（制表线等）先由 Cascadia Code 补，保持等宽
        mono: [
          "Google Sans Code Variable", "Cascadia Code", "Noto Sans SC Variable", "ui-monospace", "SFMono-Regular",
          "Consolas", "Menlo", "monospace",
        ],
      },
      boxShadow: {
        pill: "var(--shadow-pill)",
        card: "var(--shadow-card)",
        composer: "var(--shadow-composer)",
        pop: "var(--shadow-pop)",
        canvas: "var(--shadow-canvas)",
      },
      transitionTimingFunction: {
        spring: "cubic-bezier(0.22, 1, 0.36, 1)",
        snappy: "cubic-bezier(0.16, 1, 0.3, 1)",
      },
      keyframes: {
        pulseDot: { "0%,100%": { opacity: "0.28" }, "50%": { opacity: "1" } },
        pulseRing: {
          "0%": { transform: "scale(0.85)", opacity: "0.7" },
          "70%": { transform: "scale(2.15)", opacity: "0" },
          "100%": { transform: "scale(2.15)", opacity: "0" },
        },
        fadeIn: { from: { opacity: "0", transform: "translateY(4px)" }, to: { opacity: "1", transform: "translateY(0)" } },
        staggerIn: {
          from: { opacity: "0", transform: "translateY(8px) scale(0.985)" },
          to: { opacity: "1", transform: "translateY(0) scale(1)" },
        },
        popIn: { from: { opacity: "0", transform: "scale(.96) translateY(-4px)" }, to: { opacity: "1", transform: "scale(1) translateY(0)" } },
        popUp: { from: { opacity: "0", transform: "scale(.96) translateY(4px)" }, to: { opacity: "1", transform: "scale(1) translateY(0)" } },
        popOut: { from: { opacity: "1", transform: "scale(1) translateY(0)" }, to: { opacity: "0", transform: "scale(.96) translateY(-3px)" } },
        popUpOut: { from: { opacity: "1", transform: "scale(1) translateY(0)" }, to: { opacity: "0", transform: "scale(.96) translateY(3px)" } },
        overlay: { from: { opacity: "0" }, to: { opacity: "1" } },
        overlayOut: { from: { opacity: "1" }, to: { opacity: "0" } },
        toastIn: { from: { opacity: "0", transform: "translateY(10px) scale(0.96)" }, to: { opacity: "1", transform: "translateY(0) scale(1)" } },
        toastOut: { from: { opacity: "1", transform: "translateY(0) scale(1)" }, to: { opacity: "0", transform: "translateY(6px) scale(0.96)" } },
        beamSlide: {
          "0%": { transform: "translateX(-100%)" },
          "100%": { transform: "translateX(260%)" },
        },
        skeletonSweep: {
          "0%": { backgroundPosition: "200% 0" },
          "100%": { backgroundPosition: "-200% 0" },
        },
      },
      animation: {
        pulseDot: "pulseDot 1.2s ease-in-out infinite",
        pulseRing: "pulseRing 1.8s cubic-bezier(0.22, 1, 0.36, 1) infinite",
        fadeIn: "fadeIn .2s cubic-bezier(0.22, 1, 0.36, 1) both",
        staggerIn: "staggerIn .32s cubic-bezier(0.22, 1, 0.36, 1) both",
        popIn: "popIn .18s cubic-bezier(0.22, 1, 0.36, 1) both",
        popUp: "popUp .18s cubic-bezier(0.22, 1, 0.36, 1) both",
        popOut: "popOut .13s ease-in both",
        popUpOut: "popUpOut .13s ease-in both",
        overlay: "overlay .16s ease-out both",
        overlayOut: "overlayOut .13s ease-in both",
        toastIn: "toastIn .24s cubic-bezier(0.22, 1, 0.36, 1) both",
        toastOut: "toastOut .16s ease-in both",
        beamSlide: "beamSlide 2.2s cubic-bezier(0.4, 0, 0.2, 1) infinite",
        skeletonSweep: "skeletonSweep 1.6s ease-in-out infinite",
      },
    },
  },
  plugins: [],
};
