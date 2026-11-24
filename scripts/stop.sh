#!/usr/bin/env bash
# 停止后台运行的 Phynoma 后端（Linux / macOS）
# 用法：./scripts/stop.sh [--port 8765]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
PID_FILE="$ROOT/data/server.pid"
PORT="${STUDIO_PORT:-8765}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --port|-p)
      PORT="$2"
      shift 2
      ;;
    *)
      PORT="$1"
      shift
      ;;
  esac
done

PIDS=()
if [[ -f "$PID_FILE" ]]; then
  PID_VAL="$(tr -dc '0-9' < "$PID_FILE" || true)"
  [[ -n "$PID_VAL" ]] && PIDS+=("$PID_VAL")
  rm -f "$PID_FILE"
fi

if command -v lsof >/dev/null 2>&1; then
  while IFS= read -r pid; do
    [[ -n "$pid" ]] && PIDS+=("$pid")
  done < <(lsof -tiTCP:"$PORT" -sTCP:LISTEN 2>/dev/null || true)
elif command -v fuser >/dev/null 2>&1; then
  for pid in $(fuser "$PORT/tcp" 2>/dev/null || true); do
    [[ "$pid" =~ ^[0-9]+$ ]] && PIDS+=("$pid")
  done
elif command -v ss >/dev/null 2>&1; then
  while IFS= read -r pid; do
    [[ -n "$pid" ]] && PIDS+=("$pid")
  done < <(ss -lptn "sport = :$PORT" 2>/dev/null | sed -n 's/.*pid=\([0-9]*\).*/\1/p' || true)
fi

if [[ ${#PIDS[@]} -eq 0 ]]; then
  echo "没有找到正在运行的后端"
  exit 0
fi

# 去重并终止
UNIQUE_PIDS="$(printf '%s\n' "${PIDS[@]}" | sort -u)"
for pid in $UNIQUE_PIDS; do
  if kill -0 "$pid" 2>/dev/null; then
    kill -TERM "$pid" 2>/dev/null || true
    for _ in $(seq 1 10); do
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.1
    done
    kill -KILL "$pid" 2>/dev/null || true
    echo "已停止后端（PID $pid）"
  fi
done
