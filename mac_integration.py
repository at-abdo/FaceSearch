"""
macOS integration (used on Mac only):
  * the system's own windows to choose photos and folders (osascript, part of macOS)
  * after an installation with Homebrew: "Lqani" in the user's Applications folder, so it opens
    like any other app. It is a tiny app that starts the real one, and it never needs the administrator password.
"""
import json
import os
import plistlib
import re
import shutil
import subprocess

NAME = "Lqani.app"
OLD_NAME = "Face Search.app"    # before 1.6.1
BREW = re.compile(r"^(/.+)/Cellar/([^/]+)/[^/]+/(Lqani\.app)/")
DIALOGS = {
    "files": """on run argv
activate
set out to ""
repeat with f in (choose file with prompt (item 1 of argv) of type {"public.image"} with multiple selections allowed)
set out to out & POSIX path of f & linefeed
end repeat
return out
end run""",
    "folder": """on run argv
activate
return POSIX path of (choose folder with prompt (item 1 of argv))
end run""",
    "save": """on run argv
activate
return POSIX path of (choose file name with prompt (item 1 of argv) default name (item 2 of argv))
end run""",
    "error": """on run argv
activate
display alert (item 1 of argv) message (item 2 of argv) as critical
end run""",
}


def _ask(kind, *args):
    """What the user chose, or "" if they cancelled. The texts are given as arguments, never as code."""
    r = subprocess.run(["/usr/bin/osascript", "-e", DIALOGS[kind], *args], capture_output=True, encoding="utf-8")
    return r.stdout.rstrip("\n") if r.returncode == 0 else ""


def dialog(kind, title, name="", ext=""):
    """Same answers as the Windows and Linux dialogs."""
    if kind == "files":
        return [os.path.normpath(p) for p in _ask("files", title).split("\n") if p]
    if kind == "save":
        path = _ask("save", title, name + ext if not name.endswith(ext) else name)
        return None if not path else os.path.normpath(path if path.lower().endswith(ext) else path + ext)
    path = _ask("folder", title)
    return os.path.normpath(path) if path else None


def show_error(title, text):
    _ask("error", title, text)


def brew_app(app_dir):
    """Installed by Homebrew: path of the app that stays the same after an update. Otherwise None."""
    m = BREW.match(os.path.realpath(app_dir) + "/")
    return f"{m[1]}/opt/{m[2]}/{m[3]}" if m else None


def _target(shortcut):
    try:
        with open(os.path.join(shortcut, "Contents", "Resources", "target"), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def shortcut_path(name=NAME):
    return os.path.join(os.path.expanduser("~/Applications"), name)


def _remove_old():
    """The app with the old name in ~/Applications, only if we made it."""
    old = shortcut_path(OLD_NAME)
    if _target(old) is not None:
        shutil.rmtree(old, ignore_errors=True)


def ensure_installed(app_dir, data_dir):
    """Create the app in ~/Applications once. If the user deletes it, it is not forced back."""
    try:
        target, shortcut = brew_app(app_dir), shortcut_path()
        state = os.path.join(data_dir, "mac_shortcut.json")
        if not target or os.path.exists(os.path.join("/Applications", NAME)):
            return
        try:
            with open(state, encoding="utf-8") as f:
                done = json.load(f).get("target")
        except (OSError, ValueError, AttributeError):
            done = None
        if done == target or (os.path.exists(shortcut) and _target(shortcut) is None):
            return                                     # already done, or another app with this name: not ours
        make_shortcut(target, shortcut)
        _remove_old()
        os.makedirs(data_dir, exist_ok=True)
        with open(state, "w", encoding="utf-8") as f:
            json.dump({"target": target}, f)
    except Exception:
        pass                                           # a convenience: never a reason not to start


def make_shortcut(target, shortcut):
    src = os.path.join(target, "Contents")
    with open(os.path.join(src, "Info.plist"), "rb") as f:
        info = plistlib.load(f)
    info["CFBundleIdentifier"] += ".shortcut"
    tmp = shortcut + ".new"
    shutil.rmtree(tmp, ignore_errors=True)
    for d in ("MacOS", "Resources"):
        os.makedirs(os.path.join(tmp, "Contents", d))
    with open(os.path.join(tmp, "Contents", "Info.plist"), "wb") as f:
        plistlib.dump(info, f)
    shutil.copy2(os.path.join(src, "MacOS", "Lqani"), os.path.join(tmp, "Contents", "MacOS"))
    shutil.copy2(os.path.join(src, "Resources", "icon.icns"), os.path.join(tmp, "Contents", "Resources"))
    with open(os.path.join(tmp, "Contents", "Resources", "target"), "w", encoding="utf-8") as f:
        f.write(target)
    subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", tmp], check=True, capture_output=True)
    shutil.rmtree(shortcut, ignore_errors=True)
    os.rename(tmp, shortcut)


def uninstall(data_dir):
    """Remove the app from ~/Applications (only ours). Saved people and favorites stay."""
    shortcut = shortcut_path()
    if _target(shortcut) is not None:
        shutil.rmtree(shortcut, ignore_errors=True)
    _remove_old()
    try:
        os.remove(os.path.join(data_dir, "mac_shortcut.json"))
    except OSError:
        pass
