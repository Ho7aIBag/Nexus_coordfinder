#!/usr/bin/env bash
set -euo pipefail
version="${1:?version required}"
root="$(cd "$(dirname "$0")/.." && pwd)"
stage="$root/build/deb"
mkdir -p "$stage/DEBIAN" "$stage/opt" "$stage/usr/bin" "$stage/usr/share/applications"
cp -a "$root/dist/NEXUS" "$stage/opt/nexus"
cat > "$stage/usr/bin/nexus" <<'EOF'
#!/bin/sh
exec /opt/nexus/NEXUS "$@"
EOF
chmod 755 "$stage/usr/bin/nexus"
cat > "$stage/usr/share/applications/nexus.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=NEXUS Coordinate Finder
Exec=nexus
Icon=applications-science
Terminal=false
Categories=Education;Science;
EOF
cat > "$stage/DEBIAN/control" <<EOF
Package: nexus-coordinate-finder
Version: $version
Architecture: amd64
Maintainer: NEXUS maintainers
Depends: libc6, libgl1, libegl1, libxkbcommon0, libxkbcommon-x11-0, libxcb-cursor0, libxcb-icccm4, libxcb-keysyms1, libxcb-render-util0, libxcb-xkb1, libxcb-xinerama0, libx11-xcb1, libdbus-1-3
Description: NEXUS Coordinate Finder desktop application
 Bundled desktop interface and coordinate analysis engines.
EOF
dpkg-deb --root-owner-group --build "$stage" "$root/dist/NEXUS-$version-linux-amd64.deb"
