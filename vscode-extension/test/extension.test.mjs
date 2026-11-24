import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { SseParser } from "../out/sseParser.js";
import { buildWebviewHtml, sanitizeBackendPath } from "../out/htmlBuilder.js";
import { createBridgeScript } from "../out/webviewBridgeScript.js";

const EXT_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

test("SseParser handles chunked frames, keepalive comments, CRLF, and multiline data", () => {
  const frames = [];
  const parser = new SseParser((frame) => frames.push(frame));

  parser.feed(": keepalive\r\n\r\n");
  parser.feed("event: token\r\ndata: {\"seq\":1");
  parser.feed(",\"text\":\"hi\"}\r\n\r\nevent: done\ndata: line1\ndata: line2\n\n");

  assert.deepEqual(frames, [
    { event: "token", data: '{"seq":1,"text":"hi"}' },
    { event: "done", data: "line1\nline2" },
  ]);
});

test("buildWebviewHtml rewrites relative assets, strips crossorigin, and injects CSP + bridge", () => {
  const src = `<!doctype html>
<html>
  <head>
    <title>Phynoma</title>
    <script type="module" crossorigin src="./assets/index-abc.js"></script>
    <link rel="stylesheet" crossorigin href="./assets/index-abc.css">
  </head>
  <body><div id="root"></div></body>
</html>`;

  const out = buildWebviewHtml({
    indexHtml: src,
    cspSource: "https://file+.vscode-resource.vscode-cdn.net",
    nonce: "NONCE123",
    previewOrigin: "http://127.0.0.1:8765",
    resolveAssetUri: (rel) => `https://webview.local/${rel}`,
    bootstrapScript: "window.__TEST__=1;",
  });

  assert.ok(out.includes('Content-Security-Policy'));
  assert.ok(out.includes('<script nonce="NONCE123">window.__TEST__=1;</script>'));
  assert.ok(out.includes('<script nonce="NONCE123" type="module" src="https://webview.local/assets/index-abc.js"></script>'));
  assert.ok(out.includes('<link rel="stylesheet" href="https://webview.local/assets/index-abc.css">'));
  assert.ok(!out.includes("crossorigin"));
});

test("sanitizeBackendPath allows only /api/ and /preview/ local paths", () => {
  assert.equal(sanitizeBackendPath("/api/health"), "/api/health");
  assert.equal(sanitizeBackendPath("/preview/ws1/index.html?v=1"), "/preview/ws1/index.html?v=1");
  assert.throws(() => sanitizeBackendPath("http://evil.com/api/health"));
  assert.throws(() => sanitizeBackendPath("//evil.com/api/health"));
  assert.throws(() => sanitizeBackendPath("/v1/chat/completions"));
  assert.throws(() => sanitizeBackendPath("/api/health\r\nX-Injected: 1"));
});

test("createBridgeScript escapes </script> sequences safely", () => {
  const script = createBridgeScript({
    platform: "linux",
    viewMode: "sidebar",
    backendOrigin: "http://127.0.0.1:8765",
    initialWorkspace: "/tmp/</script><img src=x>",
    isDark: true,
    storage: {},
  });
  assert.ok(!script.includes("</script>"));
  assert.ok(script.includes("\\u003c/script>"));
});

test("SseParser parses live chunked HTTP text/event-stream responses end-to-end", async () => {
  const server = http.createServer((_req, res) => {
    res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" });
    res.write(": keepalive\n\n");
    res.write("event: step_start\ndata: {\"seq\":1,\"data\":{\"role\":\"direct\"}}\n\n");
    setTimeout(() => {
      res.write("event: done\ndata: {\"seq\":2,\"data\":{\"ok\":true}}\n\n");
      res.end();
    }, 15);
  });

  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address();
  try {
    const received = [];
    await new Promise((resolve, reject) => {
      const parser = new SseParser((frame) => received.push(frame));
      const req = http.get(`http://127.0.0.1:${port}/api/runs/r1/events`, (res) => {
        res.setEncoding("utf8");
        res.on("data", (chunk) => parser.feed(chunk));
        res.on("end", () => {
          parser.flush();
          resolve();
        });
        res.on("error", reject);
      });
      req.on("error", reject);
    });
    assert.equal(received.length, 2);
    assert.equal(received[0].event, "step_start");
    assert.equal(received[1].event, "done");
  } finally {
    server.close();
  }
});

test("sync-web bundles both frontend dist and standalone backend without tests or venv", () => {
  assert.ok(fs.existsSync(path.join(EXT_ROOT, "media", "web", "index.html")));
  assert.ok(fs.existsSync(path.join(EXT_ROOT, "resources", "backend", "studio", "api", "server.py")));
  assert.ok(fs.existsSync(path.join(EXT_ROOT, "resources", "backend", "requirements.txt")));
  assert.ok(!fs.existsSync(path.join(EXT_ROOT, "resources", "backend", ".venv")));
  assert.ok(!fs.existsSync(path.join(EXT_ROOT, "resources", "backend", "tests")));
});
