#!/usr/bin/env bash
# 开发模式（Linux / macOS）：后端自动重载（8765）+ Vite 热更新（5173）+ 可选 Electron 窗口
# 用法：./scripts/dev.sh [--port 8765] [--electron]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BACKEND="$ROOT/backend"
FRONTEND="$ROOT/frontend"
DESKTOP="$ROOT/desktop"

PORT="${STUDIO_PORT:-8765}"
WITH_ELECTRON=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --port|-p)
      PORT="$2"
      shift 2
      ;;
    --electron)
      WITH_ELECTRON=1
      shift
      ;;
    *)
      echo "未知参数: $1" >&2
      exit 1
      ;;
  esac
done

VENV_PY="$BACKEND/.venv/bin/python"
if [[ ! -x "$VENV_PY" ]]; then
  echo "未找到 $VENV_PY，请先运行 ./scripts/launch.sh 初始化环境。" >&2
  exit 1
fi

BE_PID=""
EL_PID=""
cleanup() {
  [[ -n "$EL_PID" ]] && kill "$EL_PID" 2>/dev/null || true
  [[ -n "$BE_PID" ]] && kill "$BE_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

(
  cd "$BACKEND"
  PYTHONUTF8=1 exec "$VENV_PY" -m studio.api.server --port "$PORT" --reload
) &
BE_PID=$!

if [[ "$WITH_ELECTRON" -eq 1 ]]; then
  (
    sleep 2
    cd "$DESKTOP"
    unset ELECTRON_RUN_AS_NODE || true
    exec node start.cjs --dev --port "$PORT"
  ) &
  EL_PID=$!
fi

cd "$FRONTEND"
npm run dev
