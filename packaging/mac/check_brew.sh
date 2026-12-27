#!/bin/bash
# Installs the app that was just built with Homebrew, exactly as a user would, uses it, and removes it.
set -euo pipefail
cd "$(dirname "$0")/../.."
VERSION=$(cat VERSION)
brew --version | head -1
rm -rf "$HOME/Library/Application Support/FaceSearch"

TAP=$(mktemp -d)/tap
python3 packaging/mac/make_formula.py "$VERSION" "file://$PWD/dist" "$TAP/Formula/facesearch.rb" dist/FaceSearch-mac-*.zip
git -C "$TAP" init -q
git -C "$TAP" add .
git -C "$TAP" -c user.name=test -c user.email=test@example.com commit -qm test

brew tap at-abdo/facesearch "$TAP"
brew install at-abdo/facesearch/facesearch
brew test at-abdo/facesearch/facesearch
brew style at-abdo/facesearch/facesearch || echo "(style remarks only)"

APP="$(brew --prefix)/opt/facesearch/Face Search.app"
"$APP/Contents/Resources/python/bin/python3" -B packaging/mac/check_mac.py "$(brew --prefix)/bin/facesearch" "$APP" tests/photos build/pictures/brew

ICON="$HOME/Applications/Face Search.app"
echo "--- the icon in Applications"
test -d "$ICON"
codesign --verify --strict "$ICON"
if xattr -r "$ICON" "$APP/" | grep -q quarantine; then echo "quarantined"; exit 1; fi
open "$ICON" --args --token test
for i in $(seq 60); do curl -sf "http://127.0.0.1:47821/api/state?t=test" > /dev/null && break; sleep 1; done
curl -sf "http://127.0.0.1:47821/api/state?t=test" | head -c 80; echo
sleep 6; screencapture -x build/pictures/brew/4-from-applications.png || true
pkill -f "app=http://127.0.0.1:47821" || true
for i in $(seq 40); do pgrep -f "Resources/app/face_search.py" > /dev/null || break; sleep 1; done
if pgrep -fl "Resources/app/face_search.py"; then echo "still running"; exit 1; fi

facesearch --uninstall
test ! -e "$ICON"
brew uninstall facesearch
test ! -e "$(brew --prefix)/opt/facesearch"
echo "Homebrew: everything works."
