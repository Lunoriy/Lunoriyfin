#!/bin/sh
# Installs Lunoriyfin for the current user. --remove takes it away again; the library data (covers, what was watched) stays.
set -eu
cd "$(dirname "$0")"
id=io.github.lunoriy.Lunoriyfin
data="${XDG_DATA_HOME:-$HOME/.local/share}"; app="$data/lunoriyfin/app"; bin="$HOME/.local/bin/lunoriyfin"; desktop="$data/applications/$id.desktop"; icon="$data/icons/hicolor/scalable/apps/$id.svg"
glass="$data/icons/GlasIcons/scalable/apps/$id.svg"
unit="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/lunoriyfin.service"
if [ "${1:-}" = "--remove" ]; then systemctl --user disable --now lunoriyfin.service 2>/dev/null || true; rm -f "$unit"; rm -rf "${app:?}"; rm -f "$bin" "$desktop" "$icon" "$glass"; echo "Removed."; exit 0; fi
python3 -c 'import numpy, gi; [gi.require_version(*x) for x in (("Adw","1"),("WebKit","6.0"))]; from gi.repository import Adw, WebKit' && command -v ffmpeg ffprobe >/dev/null && ldconfig -p | grep -q libmpv.so.2 ||
  { echo "Missing packages: sudo pacman -S python-gobject python-numpy libadwaita webkitgtk-6.0 mpv ffmpeg"; exit 1; }
mkdir -p "$app" "$(dirname "$bin")" "$(dirname "$desktop")" "$(dirname "$icon")"
rm -rf "${app:?}/lunoriyfin"; cp -r lunoriyfin "$app/"; rm -rf "$app/lunoriyfin/__pycache__"; python3 -m compileall -q "$app/lunoriyfin"
cp lunoriyfin/icon.svg "$icon"; [ -d "$(dirname "$glass")" ] && cp lunoriyfin/icon.svg "$glass"
printf '#!/bin/sh\nPYTHONPATH="%s" exec python3 -m lunoriyfin "$@"\n' "$app" > "$bin"; chmod +x "$bin"
mkdir -p "$(dirname "$unit")" "$data/lunoriyfin" "$HOME/.cache/lunoriyfin"
cat > "$unit" <<END
[Unit]
Description=Lunoriyfin for the network (switched on in the dashboard of the app)

[Service]
Environment=PYTHONPATH=$app MALLOC_ARENA_MAX=2 PYTHONDONTWRITEBYTECODE=1
ExecStart=/usr/bin/python3 -m lunoriyfin.server
Restart=on-failure
RestartSec=5
RestartPreventExitStatus=3
Nice=5
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=read-only
ReadWritePaths=$data/lunoriyfin $HOME/.cache/lunoriyfin

[Install]
WantedBy=default.target
END
systemctl --user daemon-reload 2>/dev/null || true; systemctl --user try-restart lunoriyfin.service 2>/dev/null || true
cat > "$desktop" <<END
[Desktop Entry]
Type=Application
Name=Lunoriyfin
GenericName=Media library
Comment=Your anime, music and books
Exec=$bin
Icon=$id
Categories=AudioVideo;Video;Player;
Keywords=Anime;Movies;Series;Music;Books;Player;
StartupNotify=true
END
update-desktop-database "$data/applications" 2>/dev/null || true
for t in hicolor GlasIcons; do gtk-update-icon-cache -qtf "$data/icons/$t" 2>/dev/null || true; done
echo "Done. Start it from the app menu or with: lunoriyfin"
