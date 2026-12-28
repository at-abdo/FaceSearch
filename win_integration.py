"""
Windows integration for the portable Lqani folder (no installer .exe needed):
  * Start menu + Desktop shortcuts with the Lqani icon
  * an entry in Settings > Apps (with Uninstall)
Shortcuts point to the bundled, signed pythonw.exe, so Smart App Control / SmartScreen accept them.
"""
import os
import sys
import json
import shutil
import ctypes
import subprocess

APP_NAME = "Lqani"
OLD_NAME = "Face Search"         # the name before 1.6.1. Data folder and REG_KEY keep it, so nothing is lost or listed twice
REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\FaceSearch"


def _version(app_dir):
    try:
        with open(os.path.join(app_dir, "VERSION"), encoding="utf-8") as f:
            return f.read().strip() or "1.0.0"
    except OSError:
        return "1.0.0"


def _folder(csidl):
    buf = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf)
    return buf.value


def _paths(app_dir):
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    data = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "FaceSearch")
    return {
        "root": os.path.dirname(app_dir),
        "pythonw": pyw,
        "script": os.path.join(app_dir, "face_search.py"),
        "icon": os.path.join(app_dir, "face_search.ico"),
        "start_lnk": os.path.join(_folder(0x02), APP_NAME + ".lnk"),        # CSIDL_PROGRAMS
        "desktop_lnk": os.path.join(_folder(0x10), APP_NAME + ".lnk"),      # CSIDL_DESKTOPDIRECTORY
        "old_start_lnk": os.path.join(_folder(0x02), OLD_NAME + ".lnk"),
        "old_desktop_lnk": os.path.join(_folder(0x10), OLD_NAME + ".lnk"),
        "data": data,
        "state": os.path.join(data, "install.json"),
    }


def is_portable_bundle(app_dir):
    """True when running from the portable folder (python lives in app\\python).
    False when installed by Lqani-Setup.exe: that installer makes its own shortcuts + uninstaller."""
    if os.path.exists(os.path.join(os.path.dirname(app_dir), "unins000.exe")):
        return False
    return (sys.platform == "win32" and
            os.path.normcase(os.path.dirname(sys.executable)) == os.path.normcase(os.path.join(app_dir, "python")))


def _make_shortcuts(links, p):
    ps = (
        "$w = New-Object -ComObject WScript.Shell;"
        "foreach ($l in $env:FS_LNKS.Split('|')) {"
        " $s = $w.CreateShortcut($l); $s.TargetPath = $env:FS_TARGET; $s.Arguments = $env:FS_ARGS;"
        " $s.WorkingDirectory = $env:FS_WD; $s.IconLocation = $env:FS_ICON + ',0';"
        " $s.Description = 'Find every photo of someone'; $s.Save() }"
    )
    env = dict(os.environ, FS_LNKS="|".join(links), FS_TARGET=p["pythonw"],
               FS_ARGS=f'-E -s "{p["script"]}"', FS_WD=os.path.dirname(p["script"]), FS_ICON=p["icon"])
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps],
                   env=env, capture_output=True, timeout=60, creationflags=0x08000000)  # CREATE_NO_WINDOW


def _remove_old_shortcuts(links):
    """Shortcuts with the old name, only if the portable version made them (the installer looks after its own)."""
    ps = (
        "$w = New-Object -ComObject WScript.Shell;"
        "foreach ($l in $env:FS_LNKS.Split('|')) {"
        " $s = $w.CreateShortcut($l);"
        " if ($s.TargetPath -like '*\\app\\python\\pythonw.exe' -and $s.Arguments -like '*\\app\\face_search.py*')"
        " { Remove-Item -LiteralPath $l } }"
    )
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps],
                   env=dict(os.environ, FS_LNKS="|".join(links)), capture_output=True, timeout=60, creationflags=0x08000000)


def _register(p):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_KEY) as k:
        values = {
            "DisplayName": APP_NAME,
            "DisplayIcon": p["icon"],
            "DisplayVersion": _version(os.path.dirname(p["script"])),
            "Publisher": "AT-ABDO",
            "InstallLocation": p["root"],
            "UninstallString": f'"{p["pythonw"]}" -E -s "{p["script"]}" --uninstall',
        }
        for name, val in values.items():
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, val)
        winreg.SetValueEx(k, "NoModify", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(k, "NoRepair", 0, winreg.REG_DWORD, 1)


def ensure_installed(app_dir):
    """Create shortcuts + Apps entry on first start, or after the folder was moved. Never raises."""
    try:
        if not is_portable_bundle(app_dir):
            return
        p = _paths(app_dir)
        try:
            with open(p["state"], encoding="utf-8") as f:
                state = json.load(f)
        except (OSError, ValueError):
            state = {}
        moved = os.path.normcase(state.get("root", "")) != os.path.normcase(p["root"])
        links = []
        if moved or not os.path.exists(p["start_lnk"]):
            links.append(p["start_lnk"])
        old = [p[k] for k in ("old_start_lnk", "old_desktop_lnk") if os.path.exists(p[k])]
        if moved or p["old_desktop_lnk"] in old and not os.path.exists(p["desktop_lnk"]) and links:
            links.append(p["desktop_lnk"])          # desktop icon only on install, after a move or for the new name,
                                                    # so it isn't forced back if the user deleted it
        if not links and not moved:
            return
        _make_shortcuts(links, p)
        if old and all(os.path.exists(x) for x in links):
            _remove_old_shortcuts(old)
        _register(p)
        os.makedirs(p["data"], exist_ok=True)
        with open(p["state"], "w", encoding="utf-8") as f:
            json.dump({"root": p["root"], "version": _version(app_dir)}, f)
    except Exception:
        pass


def uninstall(app_dir):
    """Called from Settings > Apps > Uninstall."""
    import tkinter as tk
    from tkinter import messagebox
    import winreg

    p = _paths(app_dir)
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    if not messagebox.askyesno(
            APP_NAME, "Remove Lqani from this computer?\n\n"
                      "Supprimer Lqani de cet ordinateur ?", parent=root):
        return
    for lnk in (p["start_lnk"], p["desktop_lnk"]):
        try:
            os.remove(lnk)
        except OSError:
            pass
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, REG_KEY)
    except OSError:
        pass
    shutil.rmtree(p["data"], ignore_errors=True)

    folder = p["root"]
    ours = os.path.isfile(os.path.join(folder, "app", "face_search.py"))
    if ours and messagebox.askyesno(
            APP_NAME, f"Also delete the program folder?\n{folder}\n\n"
                      f"Supprimer aussi le dossier du programme ?", parent=root):
        # wait until this process has exited, then remove the folder
        subprocess.Popen(f'cmd /c timeout /t 2 /nobreak >nul & rmdir /s /q "{folder}"',
                         creationflags=0x08000000, cwd=os.path.dirname(folder))
    messagebox.showinfo(APP_NAME, "Lqani has been removed.\nLqani a été supprimé.", parent=root)
