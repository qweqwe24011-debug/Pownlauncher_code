#!/usr/bin/env bash
# Собирает .deb с лаунчером (Linux).
# Сначала: .venv/bin/pyinstaller Pownlauncher.spec
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
VERSION="$(grep -m1 'APP_VERSION' "$ROOT/clodmain.py" | sed -E 's/.*"([^"]+)".*/\1/')"
ARCH="amd64"
PKG="pownlauncher"
OUT="$ROOT/dist/${PKG}_${VERSION}_${ARCH}.deb"

[ -e "$ROOT/dist/Pownlauncher" ] || { echo "Сначала соберите dist/Pownlauncher (pyinstaller Pownlauncher.spec)"; exit 1; }

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

install -d "$STAGE/DEBIAN" \
           "$STAGE/opt/pownlauncher" \
           "$STAGE/usr/share/applications" \
           "$STAGE/usr/share/icons/hicolor/256x256/apps"
install -m 0755 "$ROOT/dist/Pownlauncher" "$STAGE/opt/pownlauncher/"
install -m 0644 "$ROOT/icon.png" \
    "$STAGE/usr/share/icons/hicolor/256x256/apps/pownlauncher.png"

cat > "$STAGE/usr/share/applications/pownlauncher.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Pownlauncher
Comment=Minecraft launcher with Modrinth content browser
Exec=/opt/pownlauncher/Pownlauncher
Icon=pownlauncher
Terminal=false
Categories=Game;
EOF

SIZE_KB="$(du -sk "$STAGE" | cut -f1)"

cat > "$STAGE/DEBIAN/control" <<EOF
Package: $PKG
Version: $VERSION
Architecture: $ARCH
Maintainer: Pownlauncher <qweqwe24011@gmail.com>
Installed-Size: $SIZE_KB
Depends: libc6, libgl1, libegl1, libx11-6, libxcb1, libxkbcommon0, libfontconfig1, libdbus-1-3, libnss3, libasound2t64 | libasound2, libxcomposite1, libxdamage1, libxrandr2, libxtst6, libxi6, libcups2, libgbm1, libxcb-cursor0
Section: games
Priority: optional
Description: Pownlauncher - Minecraft launcher
 Launcher for Minecraft (Forge/Fabric/NeoForge/Quilt) with a Modrinth
 content browser for mods, resource packs, shaders, datapacks, maps
 and modpacks.
EOF

dpkg-deb --build --root-owner-group "$STAGE" "$OUT"
echo "Готово: $OUT"
