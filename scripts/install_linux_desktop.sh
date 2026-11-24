#!/usr/bin/env bash
# 在 Linux 上安装 Phynoma 桌面应用入口（.desktop）、图标与命令行快捷指令 phynoma。
# 用法：
#   ./scripts/install_linux_desktop.sh
#   ./scripts/install_linux_desktop.sh --uninstall
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
LAUNCH="$SCRIPT_DIR/launch.sh"

XDG_DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
APP_DIR="$XDG_DATA_HOME/applications"
DESKTOP_FILE="$APP_DIR/phynoma.desktop"
ICON_PNG_DEST="$XDG_DATA_HOME/icons/hicolor/512x512/apps/phynoma.png"
ICON_SVG_DEST="$XDG_DATA_HOME/icons/hicolor/scalable/apps/phynoma.svg"
BIN_DIR="$HOME/.local/bin"
BIN_LINK="$BIN_DIR/phynoma"

if [[ "${1:-}" == "--uninstall" ]]; then
  rm -f "$DESKTOP_FILE" "$ICON_PNG_DEST" "$ICON_SVG_DEST" "$BIN_LINK"
  command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APP_DIR" 2>/dev/null || true
  echo "已卸载 Phynoma Linux 桌面入口与命令行快捷方式。"
  exit 0
fi

chmod +x "$LAUNCH" "$SCRIPT_DIR/dev.sh" "$SCRIPT_DIR/stop.sh"

mkdir -p "$APP_DIR" "$(dirname "$ICON_PNG_DEST")" "$(dirname "$ICON_SVG_DEST")" "$BIN_DIR"

[[ -f "$ROOT/desktop/icon.png" ]] && cp "$ROOT/desktop/icon.png" "$ICON_PNG_DEST"
[[ -f "$ROOT/desktop/icon.svg" ]] && cp "$ROOT/desktop/icon.svg" "$ICON_SVG_DEST"

cat >"$DESKTOP_FILE" <<EOF
[Desktop Entry]
Type=Application
Name=Phynoma
GenericName=Multi-Agent Studio
Comment=本地优先的多智能体协作工作台
Exec="$LAUNCH"
Icon=phynoma
Terminal=false
Categories=Development;IDE;Utility;
StartupWMClass=Phynoma
StartupNotify=true
EOF

cat >"$BIN_LINK" <<EOF
#!/usr/bin/env bash
exec "$LAUNCH" "\$@"
EOF
chmod +x "$BIN_LINK"

command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APP_DIR" 2>/dev/null || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t "$XDG_DATA_HOME/icons/hicolor" 2>/dev/null || true

echo "已安装 Linux 桌面入口：$DESKTOP_FILE"
echo "已安装命令行入口：$BIN_LINK"
if [[ ":$PATH:" != *":$BIN_DIR:"* ]]; then
  echo "提示：请将 $BIN_DIR 加入 PATH，即可在任意终端直接运行 phynoma。"
fi
