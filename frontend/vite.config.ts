import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  base: "./",
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": { target: "http://127.0.0.1:8765", changeOrigin: false },
      "/preview": { target: "http://127.0.0.1:8765", changeOrigin: false },
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
    chunkSizeWarningLimit: 900,
    rollupOptions: {
      output: {
        manualChunks(rawId) {
          const id = rawId.replace(/\\/g, "/");
          if (!id.includes("/node_modules/")) return;
          const pkgPath = id.split("/node_modules/").pop() ?? "";
          if (/^(react|react-dom|scheduler)\//.test(pkgPath)) return "vendor-react";
          if (/^katex\//.test(pkgPath)) return "vendor-katex";
          if (/^(highlight\.js|lowlight|fault)\//.test(pkgPath)) return "vendor-highlight";
          if (/^@codemirror\/(lang-|legacy-modes)/.test(pkgPath)) return "vendor-codemirror-langs";
          if (/^(@codemirror\/|@lezer\/|crelt\/|style-mod\/|w3c-keyname\/)/.test(pkgPath)) return "vendor-codemirror";
          if (/^lucide-react\//.test(pkgPath)) return "vendor-icons";
          if (
            /^(react-markdown|remark-|rehype-|unified|micromark|mdast|hast|unist|vfile|property-information|space-separated-tokens|comma-separated-tokens|decode-named-character-reference|character-entities|zwitch|longest-streak|devlop|markdown-table|trim-lines|ccount|escape-string-regexp|trough|bail|is-plain-obj|html-void-elements|parse-entities|stringify-entities|estree-util|trim-trailing-lines|inline-style-parser|style-to-object|style-to-js|html-url-attributes)/.test(
              pkgPath,
            )
          ) {
            return "vendor-markdown";
          }
        },
      },
    },
  },
});
