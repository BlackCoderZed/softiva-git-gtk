#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN_DIR="$HOME/.local/bin"
DESKTOP_DIR="$HOME/.local/share/applications"
ICON_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
NAUTILUS_DIR="$HOME/.local/share/nautilus/scripts/Softiva Git"

# Ensure required system packages are installed
PYTHONPATH="$APP_DIR:${PYTHONPATH:-}" python3 -c "
from softiva_git.deps import ensure_dependencies
raise SystemExit(0 if ensure_dependencies(auto_install=True) else 1)
"

mkdir -p "$BIN_DIR" "$DESKTOP_DIR" "$ICON_DIR" "$NAUTILUS_DIR"

# Install scalable SVG application icon
cp "$APP_DIR/integration/icons/dev.softiva.GitGui.svg" "$ICON_DIR/dev.softiva.GitGui.svg"
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true
fi

# Create launcher wrapper in ~/.local/bin/softiva-git
cat > "$BIN_DIR/softiva-git" <<EOF
#!/usr/bin/env bash
export PYTHONPATH="$APP_DIR:\${PYTHONPATH:-}"
exec python3 -m softiva_git.main "\$@"
EOF
chmod +x "$BIN_DIR/softiva-git"

# Install .desktop entry
sed "s|Exec=.*|Exec=$BIN_DIR/softiva-git %F|" "$APP_DIR/integration/dev.softiva.GitGui.desktop" > "$DESKTOP_DIR/dev.softiva.GitGui.desktop"
chmod +x "$DESKTOP_DIR/dev.softiva.GitGui.desktop"
rm -f "$DESKTOP_DIR/softiva-git-gtk.desktop"

# Install Nautilus / file-manager context menu scripts
cp "$APP_DIR/integration/nautilus-scripts/"* "$NAUTILUS_DIR/"
chmod +x "$NAUTILUS_DIR/"*

echo "Installed Softiva Git:"
echo "  CLI launcher: $BIN_DIR/softiva-git"
echo "  Desktop entry: $DESKTOP_DIR/dev.softiva.GitGui.desktop"
echo "  File-manager scripts: $NAUTILUS_DIR"
