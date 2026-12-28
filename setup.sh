#!/bin/sh
# Adds Nightdeck to your app menu, with its icon. Only for you, without sudo.
# ./setup.sh --remove takes both away again. Run it once more if you move this folder.
set -eu
here=$(dirname "$(readlink -f "$0")")
data=${XDG_DATA_HOME:-$HOME/.local/share}
entry=$data/applications/nightdeck.desktop
icon=$data/icons/hicolor/scalable/apps/nightdeck.svg

case ${1:-} in
--remove)
    rm -f "$entry" "$icon"
    echo "Nightdeck is out of your app menu. Your sign-ins and queues are still here."
    exit ;;
"") ;;
*)  echo "Use: setup.sh [--remove]" >&2; exit 2 ;;
esac

case $here in
*[\"\`\$\\%]*) echo "Move this folder to a path without \" \` \$ \\ or %, then try again." >&2; exit 1 ;;
esac

# The dock finds the icon by the window's name, which starts with the browser's.
browser=$(env -u NIGHTDECK_BROWSER /usr/bin/python3 -I -B -c '
import sys
sys.path.insert(0, sys.argv[1])
import nightdeck
print(" ".join(nightdeck.Browser().cmd or []))' "$here/src") || {
    echo "First install what Nightdeck needs: sudo apt install python3-gi xvfb pulseaudio-utils" >&2; exit 1; }
case $browser in
"")         echo "Install Microsoft Edge, Google Chrome or Brave first, then run this again." >&2; exit 1 ;;
*[Bb]rave*) name=brave ;;
*vivaldi*)  name=vivaldi ;;
*[Ee]dge*)  name=msedge ;;
*)          name=chrome ;;
esac

mkdir -p "$(dirname "$entry")" "$(dirname "$icon")"
cp "$here/src/nightdeck.svg" "$icon"
chmod 644 "$icon"
touch "$data/icons/hicolor"
cat > "$entry" <<END
[Desktop Entry]
Type=Application
Name=Nightdeck
Comment=Apple Music, Spotify and more in one player
Exec="$here/run.sh"
Icon=nightdeck
Terminal=false
Categories=AudioVideo;Audio;Player;
Keywords=music;apple;spotify;player;
StartupWMClass=$name-127.0.0.1__nightdeck-Default
END
echo "Nightdeck is in your app menu now."
