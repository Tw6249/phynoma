#!/usr/bin/env bash
# 启动 Phynoma（Linux / macOS）
# 默认启动独立 Electron 桌面端（自动托管后端）；传入 --browser 可回退到系统浏览器。
# 用法：
#   ./scripts/launch.sh [--port 8765] [--rebuild] [--browser] [--dev] [--native-frame]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BACKEND="$ROOT/backend"
FRONTEND="$ROOT/frontend"
DESKTOP="$ROOT/desktop"
DATA_DIR="$ROOT/data"
PID_FILE="$DATA_DIR/server.pid"

PORT="${STUDIO_PORT:-8765}"
REBUILD=0
BROWSER=0
DEV_MODE=0
NATIVE_FRAME=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --port|-p)
      PORT="$2"
      shift 2
      ;;
    --rebuild)
      REBUILD=1
      shift
      ;;
    --browser)
      BROWSER=1
      shift
      ;;
    --dev)
      DEV_MODE=1
      shift
      ;;
    --native-frame)
      NATIVE_FRAME=1
      shift
      ;;
    -h|--help)
      sed -n '2,6p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *)
      echo "未知参数: $1" >&2
      exit 1
      ;;
  esac
done

# 补齐 macOS / Linux GUI 启动时可能缺失的常用工具链路径
for extra_dir in /opt/homebrew/bin /opt/homebrew/sbin /usr/local/bin "$HOME/.local/bin" "$HOME/.volta/bin" "$HOME/.asdf/shims" "$HOME/.npm-global/bin"; do
  if [[ -d "$extra_dir" && ":$PATH:" != *":$extra_dir:"* ]]; then
    export PATH="$extra_dir:$PATH"
  fi
done

URL="http://127.0.0.1:$PORT"

find_python() {
  for py in python3.13 python3.12 python3.11 python3 python; do
    if command -v "$py" >/dev/null 2>&1; then
      if "$py" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
        echo "$py"
        return 0
      fi
    fi
  done
  echo "错误：未找到 Python 3.11+，请先安装 Python 3.11 或更高版本。" >&2
  exit 1
}

VENV_PY="$BACKEND/.venv/bin/python"
if [[ ! -x "$VENV_PY" ]]; then
  SYS_PY="$(find_python)"
  echo "首次运行：使用 $SYS_PY 创建 Python 虚拟环境并安装依赖…"
  "$SYS_PY" -m venv "$BACKEND/.venv"
  "$VENV_PY" -m pip install --upgrade pip -q
  "$VENV_PY" -m pip install -q -r "$BACKEND/requirements.txt"
fi

if [[ "$REBUILD" -eq 1 || ! -f "$FRONTEND/dist/index.html" ]]; then
  if ! command -v npm >/dev/null 2>&1; then
    echo "错误：构建前端需要 Node.js / npm，请先安装 Node.js 18+。" >&2
    exit 1
  fi
  echo "构建前端…"
  (
    cd "$FRONTEND"
    if [[ ! -d node_modules ]]; then
      npm ci --no-audit --no-fund
    fi
    npm run build
  )
fi

if [[ "$BROWSER" -eq 0 ]]; then
  ELECTRON_BIN="$DESKTOP/node_modules/.bin/electron"
  if [[ ! -x "$ELECTRON_BIN" ]]; then
    if ! command -v npm >/dev/null 2>&1; then
      echo "警告：未找到 npm，无法安装 Electron，将回退到浏览器模式。" >&2
      BROWSER=1
    else
      echo "首次启动桌面端：安装 Electron 运行时…"
      (cd "$DESKTOP" && npm install --no-audit --no-fund)
    fi
  fi

  if [[ "$BROWSER" -eq 0 && -x "$ELECTRON_BIN" ]]; then
    unset ELECTRON_RUN_AS_NODE || true
    EXTRA_ARGS=(--port "$PORT")
    [[ "$DEV_MODE" -eq 1 ]] && EXTRA_ARGS+=(--dev)
    [[ "$NATIVE_FRAME" -eq 1 ]] && EXTRA_ARGS+=(--native-frame)
    mkdir -p "$DATA_DIR"
    nohup "$ELECTRON_BIN" "$DESKTOP" "${EXTRA_ARGS[@]}" >/dev/null 2>&1 &
    disown || true
    exit 0
  fi
fi

# 浏览器回退模式
check_health() {
  curl -fsS --max-time 2 "$URL/api/health" 2>/dev/null
}

HEALTH_JSON="$(check_health || true)"
if [[ -n "$HEALTH_JSON" ]]; then
  NEED_RESTART="$("$VENV_PY" -c 'import json,sys
try:
    d=json.loads(sys.argv[1])
    print("1" if (not d.get("api_version") or d["api_version"] < 2 or d.get("stale")) else "0")
except Exception:
    print("1")' "$HEALTH_JSON")"
  if [[ "$NEED_RESTART" == "1" ]]; then
    echo "后端运行的是旧代码，正在重启…"
    "$SCRIPT_DIR/stop.sh" --port "$PORT" || true
    for _ in $(seq 1 20); do
      check_health >/dev/null 2>&1 || break
      sleep 0.25
    done
  fi
fi

if ! check_health >/dev/null 2>&1; then
  mkdir -p "$DATA_DIR"
  (
    cd "$BACKEND"
    PYTHONUTF8=1 nohup "$VENV_PY" -m studio.api.server --port "$PORT" \
      >>"$DATA_DIR/server.out.log" 2>>"$DATA_DIR/server.log" &
    echo $! >"$PID_FILE"
  )
  READY=0
  for _ in $(seq 1 40); do
    if check_health >/dev/null 2>&1; then
      READY=1
      break
    fi
    sleep 0.25
  done
  if [[ "$READY" -ne 1 ]]; then
    echo "错误：后端没有启动成功，请查看 $DATA_DIR/server.log" >&2
    exit 1
  fi
fi

if [[ "$(uname -s)" == "Darwin" ]]; then
  open "$URL"
elif command -v xdg-open >/dev/null 2>&1; then
  xdg-open "$URL" >/dev/null 2>&1 &
else
  echo "Phynoma 已启动：$URL"
fi
