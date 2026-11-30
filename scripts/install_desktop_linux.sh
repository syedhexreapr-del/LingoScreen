#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$HOME/.local/share/applications" "$HOME/.config/autostart"
sed "s|@APP_PATH@|$ROOT|g" "$ROOT/lingoscreen.desktop.in" > "$HOME/.local/share/applications/lingoscreen.desktop"
cat > "$HOME/.config/autostart/lingoscreen.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=LingoScreen Background
Comment=Start the LingoScreen translator in the background
Exec=$ROOT/run.sh --background
Path=$ROOT
Icon=$ROOT/assets/icon.svg
Terminal=false
X-GNOME-Autostart-enabled=true
NoDisplay=true
EOF
chmod +x "$ROOT/run.sh"
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$HOME/.local/share/applications" || true
fi
echo "LingoScreen launcher and background autostart installed for $ROOT"
