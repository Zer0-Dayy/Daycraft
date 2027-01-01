#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
out="${1:-dist}"
mkdir -p "$out"
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
mkdir -p "$root/DEBIAN" "$root/usr/bin" "$root/usr/share/daycraft/daycraft"
cat > "$root/DEBIAN/control" <<'CONTROL'
Package: daycraft
Version: 4.0.0
Architecture: all
Section: utils
Priority: optional
Maintainer: Daycraft <Zer0-Dayy@users.noreply.github.com>
Depends: python3 (>= 3.11), python3-gi, python3-flask (>= 3.1), python3-pil, python3-pyzipper, gir1.2-gtk-4.0, gir1.2-webkit-6.0, gir1.2-secret-1, gnome-keyring, ca-certificates, tzdata
Recommends: libnss-mdns
Description: Daycraft offline planner for Ubuntu
 Manage projects, schedules and habits locally with optional manual sync.
CONTROL
cat > "$root/usr/bin/daycraft" <<'LAUNCH'
#!/bin/sh
cd /usr/share/daycraft
export GSK_RENDERER="${GSK_RENDERER:-cairo}"
exec /usr/bin/python3 -EsB -m daycraft.desktop "$@"
LAUNCH
install -Dm644 packaging/daycraft.desktop "$root/usr/share/applications/io.github.Zer0Dayy.Daycraft.desktop"
install -Dm644 daycraft/static/icon.png "$root/usr/share/pixmaps/io.github.Zer0Dayy.Daycraft.png"
cp -R daycraft/*.py daycraft/static daycraft/templates "$root/usr/share/daycraft/daycraft/"
chmod -R u=rwX,go=rX "$root"
chmod 755 "$root/usr/bin/daycraft" "$root/DEBIAN"
dpkg-deb --root-owner-group -Zxz --build "$root" "$out/daycraft_4.0.0_all.deb"
