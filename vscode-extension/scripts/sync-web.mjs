import { execSync } from "child_process";
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const extRoot = path.resolve(__dirname, "..");
const repoRoot = path.resolve(extRoot, "..");
const frontendDir = path.join(repoRoot, "frontend");
const frontendDist = path.join(frontendDir, "dist");
const targetWebDir = path.join(extRoot, "media", "web");
const backendDir = path.join(repoRoot, "backend");
const targetBackendDir = path.join(extRoot, "resources", "backend");

const forceRebuild = process.argv.includes("--rebuild");

if (forceRebuild || !fs.existsSync(path.join(frontendDist, "index.html"))) {
  console.log("[phynoma-vscode] Building frontend...");
  execSync("npm run build", { cwd: frontendDir, stdio: "inherit" });
}

if (!fs.existsSync(path.join(frontendDist, "index.html"))) {
  throw new Error(`frontend/dist/index.html not found at ${frontendDist}`);
}

fs.rmSync(targetWebDir, { recursive: true, force: true });
fs.mkdirSync(targetWebDir, { recursive: true });
fs.cpSync(frontendDist, targetWebDir, { recursive: true });
console.log(`[phynoma-vscode] Synced frontend dist -> ${targetWebDir}`);

const EXCLUDED_DIRS = new Set([".venv", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", "tests", "eval"]);

function shouldCopyBackend(src) {
  const rel = path.relative(backendDir, src);
  if (!rel) return true;
  const parts = rel.split(path.sep);
  if (parts.some((p) => EXCLUDED_DIRS.has(p))) return false;
  const base = parts[parts.length - 1];
  if (base.endsWith(".pyc") || base.endsWith(".pyo") || base === ".DS_Store") return false;
  return true;
}

if (!fs.existsSync(path.join(backendDir, "studio", "api", "server.py"))) {
  throw new Error(`backend/studio/api/server.py not found at ${backendDir}`);
}

fs.rmSync(targetBackendDir, { recursive: true, force: true });
fs.mkdirSync(targetBackendDir, { recursive: true });
fs.cpSync(backendDir, targetBackendDir, { recursive: true, filter: shouldCopyBackend });
console.log(`[phynoma-vscode] Synced standalone backend -> ${targetBackendDir}`);
