import { memo, useMemo, useState, type ComponentProps, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import rehypeHighlight from "rehype-highlight";
import rehypeKatex from "rehype-katex";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import remarkCjkFriendly from "remark-cjk-friendly"; // 修复「**中文标点。**后接汉字」时粗体不生效
import { Check, Copy, WrapText } from "lucide-react";
import { cn } from "./ui";

function textOf(node: ReactNode): string {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (typeof node === "object" && "props" in node) {
    return textOf((node as { props: { children?: ReactNode } }).props.children);
  }
  return "";
}

/**
 * 模型常用 \[ … \] / \( … \) 写公式，remark-math 只认 $ 定界符，这里在代码块之外做转换；
 * 同时把「$0.22」这类金额里的 $ 转义，避免被当成行内公式。
 */
export function normalizeMath(src: string): string {
  if (!/[\\$]/.test(src)) return src;
  // 按代码块 / 行内代码切开，只处理代码之外的部分
  const parts = src.split(/(```[\s\S]*?(?:```|$)|`[^`\n]*`)/g);
  return parts
    .map((p, i) => {
      if (i % 2 === 1) return p;
      return p
        .replace(/\\\[([\s\S]+?)\\\]/g, (_, m: string) => `\n$$\n${m.trim()}\n$$\n`)
        .replace(/\\\(([\s\S]+?)\\\)/g, (_, m: string) => `$${m.trim()}$`)
        .replace(/(^|[^\\$\w])\$(?=\d)/gm, "$1\\$");
    })
    .join("");
}

function CodeBlock({ children }: { children?: ReactNode }) {
  const [copied, setCopied] = useState(false);
  const [wrapped, setWrapped] = useState(false);
  const child = Array.isArray(children) ? children[0] : children;
  const cls = (child as { props?: { className?: string } } | undefined)?.props?.className ?? "";
  const lang = /language-(\S+)/.exec(cls)?.[1];
  return (
    <pre className={cn("group/code", wrapped && "code-wrap")}>
      <div className="flex h-8 items-center justify-between border-b border-hairline bg-panel/55 px-3.5 text-[11.5px] text-subtle">
        <span className="font-mono text-[11px] font-medium tracking-[0.02em] text-muted">{lang ?? "code"}</span>
        <div className="flex items-center gap-1">
          <button
            type="button"
            title={wrapped ? "取消自动换行" : "自动换行"}
            onClick={() => setWrapped((v) => !v)}
            className={cn(
              "inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 font-sans transition-[opacity,color,background-color,transform] duration-150 hover:bg-hover hover:text-fg active:scale-[0.96]",
              wrapped ? "bg-hover/80 text-fg opacity-100" : "opacity-55 group-hover/code:opacity-100",
            )}
          >
            <WrapText size={12} />
          </button>
          <button
            type="button"
            className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 font-sans opacity-65 transition-[opacity,color,background-color,transform] duration-150 hover:bg-hover hover:text-fg active:scale-[0.96] group-hover/code:opacity-100"
            onClick={() => {
              void navigator.clipboard?.writeText(textOf(children)).then(() => {
                setCopied(true);
                window.setTimeout(() => setCopied(false), 1500);
              });
            }}
          >
            {copied ? <Check size={12} className="text-emerald-500" /> : <Copy size={12} />}
            {copied ? "已复制" : "复制"}
          </button>
        </div>
      </div>
      {children}
    </pre>
  );
}

/**
 * 将 Markdown 按顶层独立块切分（尊重代码围栏 ``` / ~~~ 与 $$ 公式块，避免截断）。
 * 流式输出时前面的已完成块全部被 React.memo 冻结，只重新解析末尾正在增长的最后 1 块。
 */
function splitMarkdownBlocks(src: string): string[] {
  const lines = src.split("\n");
  const blocks: string[] = [];
  let cur: string[] = [];
  let fenceChar = "";
  let fenceLen = 0;
  let inMath = false;

  const flush = () => {
    if (cur.length === 0) return;
    const joined = cur.join("\n").trim();
    if (joined) blocks.push(joined);
    cur = [];
  };

  for (const line of lines) {
    const trimmed = line.trim();
    if (fenceChar) {
      cur.push(line);
      const closeRe = fenceChar === "`" ? /^`{3,}\s*$/ : /^~{3,}\s*$/;
      if (closeRe.test(trimmed) && trimmed.length >= fenceLen) {
        fenceChar = "";
        fenceLen = 0;
      }
      continue;
    }
    if (inMath) {
      cur.push(line);
      if (trimmed === "$$" || (trimmed.endsWith("$$") && trimmed !== "$$")) {
        inMath = false;
      }
      continue;
    }

    const fenceMatch = /^(`{3,}|~{3,})/.exec(trimmed);
    if (fenceMatch) {
      fenceChar = fenceMatch[1][0];
      fenceLen = fenceMatch[1].length;
      cur.push(line);
      continue;
    }
    if (trimmed === "$$" || (trimmed.startsWith("$$") && !trimmed.slice(2).includes("$$"))) {
      inMath = true;
      cur.push(line);
      continue;
    }
    if (trimmed === "") {
      flush();
      continue;
    }
    cur.push(line);
  }
  flush();
  return blocks;
}

function hasUnclosedFence(block: string): boolean {
  let open = false;
  let ch = "";
  let len = 0;
  for (const line of block.split("\n")) {
    const t = line.trim();
    if (!open) {
      const m = /^(`{3,}|~{3,})/.exec(t);
      if (m) {
        open = true;
        ch = m[1][0];
        len = m[1].length;
      }
    } else if (t.startsWith(ch.repeat(len)) && new RegExp(`^${ch}{${len},}\\s*$`).test(t)) {
      open = false;
    }
  }
  return open;
}

const REMARK = [remarkGfm, remarkCjkFriendly, remarkMath];
const REHYPE_FULL = [rehypeHighlight, [rehypeKatex, { throwOnError: false, strict: false }]] as ComponentProps<typeof ReactMarkdown>["rehypePlugins"];
const REHYPE_LIGHT = [[rehypeKatex, { throwOnError: false, strict: false }]] as ComponentProps<typeof ReactMarkdown>["rehypePlugins"];
const COMPONENTS: ComponentProps<typeof ReactMarkdown>["components"] = {
  pre: ({ children }) => <CodeBlock>{children}</CodeBlock>,
  table: ({ children }) => (
    <div className="md-table-wrap">
      <table>{children}</table>
    </div>
  ),
  a: ({ children, href }) => (
    <a href={href} target="_blank" rel="noreferrer">
      {children}
    </a>
  ),
};

const MarkdownBlock = memo(function MarkdownBlock({ src, deferHighlight }: { src: string; deferHighlight: boolean }) {
  const normalized = useMemo(() => normalizeMath(src), [src]);
  return (
    <ReactMarkdown
      remarkPlugins={REMARK}
      rehypePlugins={deferHighlight ? REHYPE_LIGHT : REHYPE_FULL}
      components={COMPONENTS}
    >
      {normalized}
    </ReactMarkdown>
  );
});

function MarkdownImpl({ text, compact, streaming }: { text: string; compact?: boolean; streaming?: boolean }) {
  const blocks = useMemo(() => splitMarkdownBlocks(text), [text]);
  return (
    <div className={cn("md", compact && "compact", streaming && "streaming")}>
      {blocks.map((block, idx) => {
        const isTail = idx === blocks.length - 1;
        const deferHighlight = !!streaming && isTail && hasUnclosedFence(block);
        return <MarkdownBlock key={idx} src={block} deferHighlight={deferHighlight} />;
      })}
    </div>
  );
}

export const Markdown = memo(MarkdownImpl);
