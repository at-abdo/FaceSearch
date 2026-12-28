#!/usr/bin/env bash
# Adds "Lqani" to the applications menu (for this user only).
# Run it again if you move the Lqani folder.
DIR="$(dirname "$(readlink -f "$0")")"
chmod +x "$DIR/lqani.sh"
mkdir -p "$HOME/.local/share/applications"
rm -f "$HOME/.local/share/applications/face-search.desktop"     # the name before 1.6.1
cat > "$HOME/.local/share/applications/lqani.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Lqani
Comment=Find photos by face
Exec="$DIR/lqani.sh"
Path=$DIR
Icon=$DIR/face_search.png
Terminal=false
Categories=Graphics;Photography;
EOF
chmod +x "$HOME/.local/share/applications/lqani.desktop"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1
echo "Done: 'Lqani' is now in your applications menu."
