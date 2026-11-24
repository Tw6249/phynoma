export interface WebviewHtmlOptions {
  indexHtml: string;
  cspSource: string;
  nonce: string;
  previewOrigin: string;
  resolveAssetUri: (relPath: string) => string;
  bootstrapScript: string;
}

/**
 * 将 Vite 构建的 index.html 改写为可直接在 VS Code Webview 中运行的 HTML：
 * - 将相对路径 ./assets/... 与 /assets/... 重写为 webview.asWebviewUri(...)
 * - 移除可能触发 Webview 资源代理异常的 crossorigin 属性
 * - 注入严格 CSP 与前置宿主桥接脚本（window.studioDesktop）
 */
export function buildWebviewHtml(opts: WebviewHtmlOptions): string {
  const { cspSource, nonce, previewOrigin, resolveAssetUri, bootstrapScript } = opts;
  const csp = [
    "default-src 'none'",
    `img-src ${cspSource} ${previewOrigin} http://127.0.0.1:* http://localhost:* data: blob:`,
    `font-src ${cspSource} data:`,
    `style-src ${cspSource} 'unsafe-inline'`,
    `script-src ${cspSource} 'nonce-${nonce}'`,
    `connect-src ${cspSource} ${previewOrigin} http://127.0.0.1:* http://localhost:*`,
    `frame-src ${previewOrigin} http://127.0.0.1:* http://localhost:* https:`,
  ].join("; ");

  let html = opts.indexHtml;

  // 移除静态链接上的 crossorigin 属性，避免在部分 VS Code 版本中与资源代理冲突
  html = html.replace(/\s+crossorigin(?:="[^"]*")?/gi, "");

  // 重写 src/href 中的相对或根路径 assets 引用
  html = html.replace(
    /\b(src|href)=("|\')(\.?\/assets\/[^"\']+)\2/gi,
    (_full, attr: string, quote: string, rawPath: string) => {
      const cleanRel = rawPath.replace(/^\.?\//, "");
      return `${attr}=${quote}${resolveAssetUri(cleanRel)}${quote}`;
    },
  );

  // 给现有 module script 添加 nonce（符合 CSP script-src）
  html = html.replace(/<script\b([^>]*\btype="module"[^>]*)>/gi, `<script nonce="${nonce}"$1>`);

  const headInject = [
    `<meta http-equiv="Content-Security-Policy" content="${csp}" />`,
    `<script nonce="${nonce}">${bootstrapScript}</script>`,
  ].join("\n    ");

  if (/<head[^>]*>/i.test(html)) {
    html = html.replace(/<head[^>]*>/i, (match) => `${match}\n    ${headInject}`);
  } else {
    html = `${headInject}\n${html}`;
  }
  return html;
}

/** 仅允许代理本地后端的安全路径（/api/... 或 /preview/...），防止任意路径穿越。 */
export function sanitizeBackendPath(rawPath: string): string {
  if (typeof rawPath !== "string" || !rawPath.startsWith("/")) {
    throw new Error("非法的后端请求路径");
  }
  if (rawPath.startsWith("//") || rawPath.includes("\r") || rawPath.includes("\n")) {
    throw new Error("非法的后端请求路径");
  }
  if (!rawPath.startsWith("/api/") && !rawPath.startsWith("/preview/")) {
    throw new Error("仅允许访问 /api/ 与 /preview/ 端点");
  }
  return rawPath;
}
