/** 按扩展名按需加载 CodeMirror 语言包（动态 import，不进主包） */
import type { Extension } from "@codemirror/state";

type Loader = () => Promise<Extension>;

async function stream(mod: Promise<object>, name: string): Promise<Extension> {
  const [{ StreamLanguage }, m] = await Promise.all([import("@codemirror/language"), mod]);
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  return StreamLanguage.define((m as Record<string, any>)[name]);
}

const LOADERS: Record<string, Loader> = {
  python: () => import("@codemirror/lang-python").then((m) => m.python()),
  javascript: () => import("@codemirror/lang-javascript").then((m) => m.javascript({ jsx: true })),
  typescript: () => import("@codemirror/lang-javascript").then((m) => m.javascript({ typescript: true })),
  tsx: () => import("@codemirror/lang-javascript").then((m) => m.javascript({ typescript: true, jsx: true })),
  json: () => import("@codemirror/lang-json").then((m) => m.json()),
  css: () => import("@codemirror/lang-css").then((m) => m.css()),
  html: () => import("@codemirror/lang-html").then((m) => m.html()),
  markdown: () => import("@codemirror/lang-markdown").then((m) => m.markdown()),
  yaml: () => import("@codemirror/lang-yaml").then((m) => m.yaml()),
  sql: () => import("@codemirror/lang-sql").then((m) => m.sql()),
  rust: () => import("@codemirror/lang-rust").then((m) => m.rust()),
  go: () => import("@codemirror/lang-go").then((m) => m.go()),
  java: () => import("@codemirror/lang-java").then((m) => m.java()),
  cpp: () => import("@codemirror/lang-cpp").then((m) => m.cpp()),
  shell: () => stream(import("@codemirror/legacy-modes/mode/shell"), "shell"),
  powershell: () => stream(import("@codemirror/legacy-modes/mode/powershell"), "powerShell"),
  toml: () => stream(import("@codemirror/legacy-modes/mode/toml"), "toml"),
  dockerfile: () => stream(import("@codemirror/legacy-modes/mode/dockerfile"), "dockerFile"),
  ruby: () => stream(import("@codemirror/legacy-modes/mode/ruby"), "ruby"),
  lua: () => stream(import("@codemirror/legacy-modes/mode/lua"), "lua"),
  properties: () => stream(import("@codemirror/legacy-modes/mode/properties"), "properties"),
};

const EXT: Record<string, string> = {
  py: "python", pyw: "python", pyi: "python",
  js: "javascript", mjs: "javascript", cjs: "javascript", jsx: "javascript",
  ts: "typescript", mts: "typescript", cts: "typescript", tsx: "tsx",
  json: "json", jsonc: "json", json5: "json", ipynb: "json",
  css: "css", scss: "css", less: "css",
  html: "html", htm: "html", vue: "html", svelte: "html", xml: "html", svg: "html",
  md: "markdown", markdown: "markdown", mdx: "markdown",
  yml: "yaml", yaml: "yaml",
  sql: "sql",
  rs: "rust", go: "go", java: "java", kt: "java",
  c: "cpp", h: "cpp", cc: "cpp", cpp: "cpp", cxx: "cpp", hpp: "cpp", hh: "cpp",
  sh: "shell", bash: "shell", zsh: "shell",
  ps1: "powershell", psm1: "powershell", psd1: "powershell",
  toml: "toml", rb: "ruby", lua: "lua", ini: "properties", cfg: "properties", env: "properties",
};

/** 由文件名推断语言名（后端给的 language 优先） */
export function languageOf(path: string, hint?: string | null): string | null {
  if (hint && LOADERS[hint]) return hint;
  const base = path.split("/").pop() ?? path;
  if (/^dockerfile$/i.test(base)) return "dockerfile";
  const ext = base.includes(".") ? base.split(".").pop()!.toLowerCase() : "";
  return EXT[ext] ?? (hint && LOADERS[hint.toLowerCase()] ? hint.toLowerCase() : null);
}

export async function loadLanguage(lang: string | null): Promise<Extension | null> {
  if (!lang || !LOADERS[lang]) return null;
  try {
    return await LOADERS[lang]();
  } catch {
    return null;
  }
}
