#!/usr/bin/env bash
# Adds "Face Search" to the applications menu (for this user only).
# Run it again if you move the FaceSearch folder.
DIR="$(dirname "$(readlink -f "$0")")"
chmod +x "$DIR/face-search.sh"
mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/face-search.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Face Search
Comment=Find photos by face
Exec="$DIR/face-search.sh"
Path=$DIR
Icon=$DIR/face_search.png
Terminal=false
Categories=Graphics;Photography;
EOF
chmod +x "$HOME/.local/share/applications/face-search.desktop"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1
echo "Done: 'Face Search' is now in your applications menu."
