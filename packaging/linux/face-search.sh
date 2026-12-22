#!/usr/bin/env bash
# Face Search - Linux launcher.
# First run: creates a private Python environment in ".venv" next to this file and
# downloads the libraries (needs internet once, ~100 MB). Next runs start directly.
cd "$(dirname "$(readlink -f "$0")")" || exit 1

say_error() {
    echo "ERROR: $1" >&2
    if command -v zenity >/dev/null 2>&1; then
        zenity --error --title="Face Search" --text="$1" 2>/dev/null
    elif command -v kdialog >/dev/null 2>&1; then
        kdialog --title "Face Search" --error "$1" 2>/dev/null
    fi
}

install_hint() {
    if command -v apt >/dev/null 2>&1; then
        echo "sudo apt install python3 python3-venv python3-tk"
    elif command -v dnf >/dev/null 2>&1; then
        echo "sudo dnf install python3 python3-tkinter"
    elif command -v pacman >/dev/null 2>&1; then
        echo "sudo pacman -S python tk"
    elif command -v zypper >/dev/null 2>&1; then
        echo "sudo zypper install python3 python3-tk"
    else
        echo "install Python 3 with Tkinter and venv from your package manager"
    fi
}

if ! command -v python3 >/dev/null 2>&1; then
    say_error "Python 3 is not installed. Open a terminal and run:
$(install_hint)"
    exit 1
fi
if ! python3 -c "import tkinter" >/dev/null 2>&1; then
    say_error "Tkinter (Python's window library) is missing. Open a terminal and run:
$(install_hint)"
    exit 1
fi

VENV=".venv"
if ! "$VENV/bin/python" -c "import cv2, numpy, PIL, send2trash" >/dev/null 2>&1; then
    echo "First start: preparing Face Search (downloading libraries, please wait)..."
    rm -rf "$VENV"
    if ! python3 -m venv "$VENV"; then
        say_error "Could not create the Python environment (python3-venv missing). Open a terminal and run:
$(install_hint)"
        exit 1
    fi
    if ! "$VENV/bin/python" -m pip install --quiet --upgrade pip ||
       ! "$VENV/bin/python" -m pip install --quiet opencv-python-headless numpy pillow send2trash; then
        say_error "Downloading the libraries failed. Check the internet connection and start Face Search again."
        rm -rf "$VENV"
        exit 1
    fi
fi

# iPhone photos (.heic): optional, tried once - the app works without it.
if [ ! -f "$VENV/.heic-done" ]; then
    "$VENV/bin/python" -m pip install --quiet pillow-heif >/dev/null 2>&1 || echo "Note: iPhone .heic photos can't be read on this system."
    touch "$VENV/.heic-done"
fi

exec "$VENV/bin/python" face_search.py "$@"
