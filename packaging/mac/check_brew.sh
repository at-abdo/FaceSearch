#!/bin/bash
# Installs the app that was just built with Homebrew, exactly as a user would, uses it, and removes it.
set -euo pipefail
cd "$(dirname "$0")/../.."
VERSION=$(cat VERSION)
brew --version | head -1
rm -rf "$HOME/Library/Application Support/FaceSearch"

TAP=$(mktemp -d)/tap
python3 packaging/mac/make_formula.py "$VERSION" "file://$PWD/dist" "$TAP/Formula/lqani.rb" dist/Lqani-mac-*.zip
git -C "$TAP" init -q
git -C "$TAP" add .
git -C "$TAP" -c user.name=test -c user.email=test@example.com commit -qm test

brew tap at-abdo/lqani "$TAP"
brew install at-abdo/lqani/lqani
brew test at-abdo/lqani/lqani

APP="$(brew --prefix)/opt/lqani/Lqani.app"
"$APP/Contents/Resources/python/bin/python3" -B packaging/mac/check_mac.py "$(brew --prefix)/bin/lqani" "$APP" tests/photos build/pictures/brew

ICON="$HOME/Applications/Lqani.app"
echo "--- the icon in Applications"
test -d "$ICON"
codesign --verify --strict "$ICON"
if xattr -r "$ICON" "$APP/" | grep -q quarantine; then echo "quarantined"; exit 1; fi
open "$ICON" --args --token test
for i in $(seq 60); do curl -sf "http://127.0.0.1:47821/api/state?t=test" > /dev/null && break; sleep 1; done
curl -sf "http://127.0.0.1:47821/api/state?t=test" | head -c 80; echo
sleep 12; screencapture -x build/pictures/brew/4-from-applications.png || true
pkill -f "app=http://127.0.0.1:47821" || true
for i in $(seq 40); do pgrep -f "Resources/app/face_search.py" > /dev/null || break; sleep 1; done
if pgrep -fl "Resources/app/face_search.py"; then echo "still running"; exit 1; fi

lqani --uninstall
test ! -e "$ICON"
brew uninstall lqani
test ! -e "$(brew --prefix)/opt/lqani"

echo "--- update from Face Search 1.6.0 (the name before 1.6.1)"
brew untap at-abdo/lqani
OLD=$(mktemp -d)/tap
mkdir -p "$OLD/Formula"
curl -fsSL -o "$OLD/Formula/facesearch.rb" https://raw.githubusercontent.com/at-abdo/FaceSearch/79ece93/Formula/facesearch.rb
git -C "$OLD" init -q
git -C "$OLD" add .
git -C "$OLD" -c user.name=test -c user.email=test@example.com commit -qm old
brew tap at-abdo/facesearch "$OLD"
brew install at-abdo/facesearch/facesearch
python3 packaging/mac/make_formula.py "$VERSION" "file://$PWD/dist" "$OLD/Formula/lqani.rb" dist/Lqani-mac-*.zip
git -C "$OLD" add -A
git -C "$OLD" -c user.name=test -c user.email=test@example.com commit -qm new
git -C "$(brew --repository at-abdo/facesearch)" pull -q
brew trust --formula at-abdo/facesearch/lqani      # as in the README: trust doesn't follow a rename
brew upgrade facesearch
lqani --version | grep -F "$VERSION"
facesearch --version | grep -F "$VERSION"
test -x "$(brew --prefix)/opt/facesearch/Face Search.app/Contents/MacOS/Lqani"      # what the old icon opens
brew uninstall lqani
echo "Homebrew: everything works."
