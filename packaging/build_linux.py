"""Builds dist/FaceSearch-linux-<version>.tar.gz (build.bat runs it; works on any OS)."""
import io
import os
import tarfile
import time

from PIL import Image

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # project root
LINUX = os.path.join(HERE, "packaging", "linux")
DIST = os.path.join(HERE, "dist")
with open(os.path.join(HERE, "VERSION"), encoding="utf-8") as f:
    VERSION = f.read().strip()
OUT = os.path.join(DIST, f"FaceSearch-linux-{VERSION}.tar.gz")
os.makedirs(DIST, exist_ok=True)

# PNG icon for Linux (taken from the Windows .ico)
png = os.path.join(DIST, "face_search.png")
with Image.open(os.path.join(HERE, "face_search.ico")) as ico:
    ico.size = max(ico.ico.sizes())
    ico.convert("RGBA").save(png)


def add_bytes(tar, name, data, mode=0o644):
    info = tarfile.TarInfo("FaceSearch/" + name)
    info.size, info.mode, info.mtime = len(data), mode, int(time.time())
    tar.addfile(info, io.BytesIO(data))


def text(path):
    # Linux needs LF line endings (a CRLF in a .sh file breaks it)
    with open(path, "rb") as f:
        return f.read().replace(b"\r\n", b"\n")


WEB = os.path.join(HERE, "frontend", "dist", "frontend", "browser")
if not os.path.isfile(os.path.join(WEB, "index.html")):
    raise SystemExit("Build the interface first:  cd frontend && npx ng build")

with tarfile.open(OUT, "w:gz") as tar:
    add_bytes(tar, "face_search.py", text(os.path.join(HERE, "face_search.py")))
    add_bytes(tar, "engine.py", text(os.path.join(HERE, "engine.py")))
    add_bytes(tar, "analysis.py", text(os.path.join(HERE, "analysis.py")))
    for name in ("LICENSE", "THIRD-PARTY.md"):
        add_bytes(tar, name, text(os.path.join(HERE, name)))
    for name in ("report.py", "updates.py", "watch.py"):
        add_bytes(tar, name, text(os.path.join(HERE, name)))
    add_bytes(tar, "VERSION", text(os.path.join(HERE, "VERSION")))
    for root, _, files in os.walk(WEB):
        for fn in files:
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, WEB).replace("\\", "/")
            with open(full, "rb") as f:
                add_bytes(tar, "web/" + rel, f.read())
    add_bytes(tar, "face-search.sh", text(os.path.join(LINUX, "face-search.sh")), 0o755)
    add_bytes(tar, "add-to-menu.sh", text(os.path.join(LINUX, "add-to-menu.sh")), 0o755)
    add_bytes(tar, "LISEZ-MOI - READ ME.txt", text(os.path.join(LINUX, "LISEZ-MOI - READ ME.txt")))
    with open(png, "rb") as f:
        add_bytes(tar, "face_search.png", f.read())
    for m in sorted(os.listdir(os.path.join(HERE, "models"))):
        with open(os.path.join(HERE, "models", m), "rb") as f:
            add_bytes(tar, "models/" + m, f.read())

print(f"Done: {OUT}  ({os.path.getsize(OUT) / 1e6:.0f} MB)")
