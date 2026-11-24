#!/usr/bin/env bash
# 在 macOS 上创建原生 ~/Applications/Phynoma.app（支持 Spotlight / Launchpad / Dock 启动）与 CLI 入口。
# 用法：
#   ./scripts/install_macos_app.sh
#   ./scripts/install_macos_app.sh --system      # 安装到 /Applications/Phynoma.app
#   ./scripts/install_macos_app.sh --uninstall
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
LAUNCH="$SCRIPT_DIR/launch.sh"

APP_ROOT="$HOME/Applications"
UNINSTALL=0
for arg in "$@"; do
  case "$arg" in
    --system) APP_ROOT="/Applications" ;;
    --uninstall) UNINSTALL=1 ;;
  esac
done

APP_BUNDLE="$APP_ROOT/Phynoma.app"
BIN_DIR="$HOME/.local/bin"
BIN_LINK="$BIN_DIR/phynoma"

if [[ "$UNINSTALL" -eq 1 ]]; then
  rm -rf "$APP_BUNDLE"
  rm -f "$BIN_LINK"
  echo "已卸载 $APP_BUNDLE 与 $BIN_LINK"
  exit 0
fi

chmod +x "$LAUNCH" "$SCRIPT_DIR/dev.sh" "$SCRIPT_DIR/stop.sh"

mkdir -p "$APP_BUNDLE/Contents/MacOS" "$APP_BUNDLE/Contents/Resources" "$BIN_DIR"

if [[ -f "$ROOT/desktop/icon.icns" ]]; then
  cp "$ROOT/desktop/icon.icns" "$APP_BUNDLE/Contents/Resources/AppIcon.icns"
fi

cat >"$APP_BUNDLE/Contents/Info.plist" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>zh_CN</string>
  <key>CFBundleDisplayName</key>
  <string>Phynoma</string>
  <key>CFBundleExecutable</key>
  <string>Phynoma</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>CFBundleIdentifier</key>
  <string>dev.phynoma.studio</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>Phynoma</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>0.2.0</string>
  <key>CFBundleVersion</key>
  <string>200</string>
  <key>LSMinimumSystemVersion</key>
  <string>12.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>NSSupportsAutomaticGraphicsSwitching</key>
  <true/>
</dict>
</plist>
EOF

cat >"$APP_BUNDLE/Contents/MacOS/Phynoma" <<EOF
#!/usr/bin/env bash
set -euo pipefail
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:\$HOME/.local/bin:\$HOME/.volta/bin:\$PATH"
exec "$LAUNCH" "\$@"
EOF
chmod +x "$APP_BUNDLE/Contents/MacOS/Phynoma"

cat >"$BIN_LINK" <<EOF
#!/usr/bin/env bash
exec "$LAUNCH" "\$@"
EOF
chmod +x "$BIN_LINK"

echo "已创建 macOS 应用：$APP_BUNDLE"
echo "已安装命令行入口：$BIN_LINK"
echo "现在可以在访达、Spotlight 或 Dock 中直接启动 Phynoma。"
