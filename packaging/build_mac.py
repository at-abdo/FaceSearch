"""Builds dist/FaceSearch-mac-<AppleSilicon|Intel>-<version>.zip, with "Face Search.app" inside. Runs on a Mac only
(GitHub does it for every release: .github/workflows/mac.yml). The interface must be built first."""
import glob
import hashlib
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request

from PIL import Image

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAC = os.path.join(HERE, "packaging", "mac")
DIST = os.path.join(HERE, "dist")
WEB = os.path.join(HERE, "frontend", "dist", "frontend", "browser")
with open(os.path.join(HERE, "VERSION"), encoding="utf-8") as f:
    VERSION = f.read().strip()

# A Python that works from any folder: https://github.com/astral-sh/python-build-standalone
PBS = "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.14.11%2B20261215-{}-apple-darwin-install_only_stripped.tar.gz"
PYTHON = {"arm64": ("aarch64", "31560ea435133f1f81691492e56a84471e618ce242a835eb87e24c79c57c993c"),
          "x86_64": ("x86_64", "9e108fdb39f20ebcd1e618c3ece8d34e9b98731429e5f81729c867e94604b191")}
MODULES = ("face_search.py", "engine.py", "analysis.py", "report.py", "updates.py", "watch.py", "mac_integration.py")
KIND = {"arm64": "AppleSilicon", "x86_64": "Intel"}
OLDEST = "15.0"                                        # the oldest macOS that can open the app


def run(*args):
    subprocess.run(args, check=True)


def get_python(arch, dest):
    name, sha = PYTHON[arch]
    with urllib.request.urlopen(PBS.format(name), timeout=120) as r:
        data = r.read()
    if hashlib.sha256(data).hexdigest() != sha:
        raise SystemExit("The downloaded Python is not the expected file.")
    tmp = os.path.join(HERE, "build", "python.tar.gz")
    with open(tmp, "wb") as f:
        f.write(data)
    with tarfile.open(tmp) as tar:
        tar.extractall(dest, filter="tar")             # makes dest/python
    os.remove(tmp)


def main():
    if sys.platform != "darwin":
        raise SystemExit("This part can only be built on a Mac.")
    if not os.path.isfile(os.path.join(WEB, "index.html")):
        raise SystemExit("Build the interface first:  cd frontend && npx ng build")
    arch = platform.machine()
    root = os.path.join(HERE, "build", "mac")
    shutil.rmtree(root, ignore_errors=True)
    contents = os.path.join(root, "Face Search.app", "Contents")
    res = os.path.join(contents, "Resources")
    os.makedirs(os.path.join(contents, "MacOS"))
    os.makedirs(DIST, exist_ok=True)

    app = os.path.join(res, "app")
    os.makedirs(app)
    for name in MODULES + ("VERSION", "LICENSE", "THIRD-PARTY.md"):
        shutil.copy(os.path.join(HERE, name), app)
    shutil.copytree(os.path.join(HERE, "models"), os.path.join(app, "models"))
    shutil.copytree(WEB, os.path.join(app, "web"))

    get_python(arch, res)
    py = os.path.join(res, "python", "bin", "python3")
    run(py, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--only-binary", ":all:", "--no-compile",
        "-r", os.path.join(MAC, "requirements.txt"))
    lib = os.path.join(res, "python", "lib")
    std = os.path.join(lib, "python3.14")
    for part in ("idlelib", "tkinter", "turtledemo", "ensurepip", "test", os.path.join("site-packages", "pip")):
        shutil.rmtree(os.path.join(std, part), ignore_errors=True)       # not used by the app
    shutil.rmtree(os.path.join(res, "python", "share"), ignore_errors=True)
    shutil.rmtree(os.path.join(res, "python", "include"), ignore_errors=True)
    # compiled once here: nothing is written inside the signed app later
    run(py, "-m", "compileall", "-q", "--invalidation-mode", "unchecked-hash", app, std)

    run("clang", "-O2", "-Wall", "-Werror", "-arch", arch, "-mmacosx-version-min=" + OLDEST,
        "-o", os.path.join(contents, "MacOS", "Face Search"), os.path.join(MAC, "launcher.c"))
    with Image.open(os.path.join(MAC, "icon.png")) as icon:
        icon.save(os.path.join(res, "icon.icns"))
    why = "Face Search reads the photos of the folders you choose. They never leave this Mac."
    with open(os.path.join(contents, "Info.plist"), "wb") as f:
        plistlib.dump({
            "CFBundleName": "Face Search", "CFBundleDisplayName": "Face Search", "CFBundleExecutable": "Face Search",
            "CFBundleIdentifier": "io.github.at-abdo.facesearch", "CFBundlePackageType": "APPL", "CFBundleIconFile": "icon",
            "CFBundleShortVersionString": VERSION, "CFBundleVersion": VERSION, "CFBundleInfoDictionaryVersion": "6.0",
            "LSMinimumSystemVersion": OLDEST, "LSApplicationCategoryType": "public.app-category.photography",
            "LSUIElement": True,                       # its window belongs to the browser: no second icon in the Dock
            "NSHumanReadableCopyright": "© 2026 AT-ABDO. MIT licence.",
            **{f"NS{x}UsageDescription": why for x in ("DesktopFolder", "DocumentsFolder", "DownloadsFolder",
                                                       "RemovableVolumes", "NetworkVolumes")}}, f)

    # Homebrew changes the name inside each library, which breaks the signature, unless it starts with "@rpath"
    # (see preserve_rpath in make_formula.py). It also deletes the lists written by pip.
    for path in glob.glob(os.path.join(std, "site-packages", "*.dist-info", "*")):
        if os.path.basename(path) in ("RECORD", "INSTALLER", "REQUESTED", "direct_url.json"):
            os.remove(path)
    # Apple Silicon only runs signed programs. "-" is a free signature without a name: Macs still ask before opening.
    bundle = os.path.dirname(contents)
    checked, too_new = 0, []
    for folder, _, files in os.walk(os.path.join(res, "python")):
        for fn in files:
            p = os.path.join(folder, fn)
            if os.path.islink(p):
                continue
            with open(p, "rb") as f:
                magic = f.read(4)
            if magic in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"):
                info = subprocess.run(["otool", "-l", p], check=True, capture_output=True, text=True).stdout
                needs = re.findall(r"^\s*minos (\d+)\.(\d+)", info, re.M)     # absent in files for macOS 10.13 and older
                checked += 1
                if any((int(a), int(b)) > tuple(map(int, OLDEST.split("."))) for a, b in needs):
                    too_new.append(f"{fn} {needs}")
                name = subprocess.run(["otool", "-D", p], check=True, capture_output=True, text=True).stdout.splitlines()[1:]
                if name and not name[-1].startswith("@rpath/"):
                    subprocess.run(["install_name_tool", "-id", "@rpath/" + os.path.basename(name[-1]), p],
                                   check=True, capture_output=True)
                subprocess.run(["codesign", "--force", "--sign", "-", p], check=True, capture_output=True)
    if too_new or not checked:
        raise SystemExit(f"These files need a macOS newer than {OLDEST}: {too_new or 'no library found'}")
    print(f"{checked} libraries and programs work from macOS {OLDEST}")
    run("codesign", "--force", "--sign", "-", bundle)
    run("codesign", "--verify", "--deep", "--strict", bundle)

    out = os.path.join(DIST, f"FaceSearch-mac-{KIND[arch]}-{VERSION}.zip")
    if os.path.exists(out):
        os.remove(out)
    run("ditto", "-c", "-k", "--norsrc", "--noextattr", "--keepParent", bundle, out)
    print(f"Done: {out}  ({os.path.getsize(out) / 1e6:.0f} MB)")


main()
