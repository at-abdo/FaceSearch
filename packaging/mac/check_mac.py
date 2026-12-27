"""Uses the finished Mac app like a person would (GitHub runs it on real Macs).
usage: check_mac.py COMMAND BUNDLE PHOTOS PICTURES_OUT      COMMAND: what starts the app"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

command, bundle, photos, out = sys.argv[1:]
BASE = "http://127.0.0.1:47821/api/"
os.makedirs(out, exist_ok=True)
data = os.path.expanduser("~/Library/Application Support/FaceSearch")
failed = []


def check(name, ok, info=""):
    print(("ok      " if ok else "FAILED  ") + name, info, flush=True)
    if not ok:
        failed.append(name)


def call(path, body=None, raw=None, headers=None):
    req = urllib.request.Request(BASE + path, raw if raw is not None else None if body is None else json.dumps(body).encode(),
                                 {"X-Token": "test", **(headers or {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def wait(what, seconds):
    end = time.time() + seconds
    while time.time() < end:
        try:
            v = what()
            if v:
                return v
        except OSError:
            pass
        time.sleep(.3)
    return None


def picture(name):
    subprocess.run(["screencapture", "-x", os.path.join(out, name + ".png")], capture_output=True)


def processes(text):
    r = subprocess.run(["pgrep", "-fl", text], capture_output=True, text=True).stdout
    return [x for x in r.splitlines() if "check_mac.py" not in x]


v = subprocess.run([command, "--version"], capture_output=True, text=True)
check("version", v.stdout.startswith("Face Search "), v.stdout.strip() + v.stderr[-300:])

album = os.path.join(tempfile.mkdtemp(), "Album été")
shutil.copytree(photos, album)
p = subprocess.Popen([command, "--token", "test"])
start = time.time()
state = wait(lambda: call("state"), 60)
check("starts", bool(state), f"{time.time() - start:.1f} s")
if not state:
    sys.exit(1)
check("system windows available, HEIC photos", state["dialogs"] and state["heic"], state["platform"])
window = wait(lambda: processes("app=http://127.0.0.1:47821"), 20)
check("opens in its own window", bool(window), (window or [""])[0][:70])

call("options", {"welcomed": True, "watch": False})
call("updates", {"auto": False})
call("folders", {"folder": album})
with open(os.path.join(album, "rembrandt_1.jpg"), "rb") as f:
    call("refs/upload", raw=f.read(), headers={"X-Filename": "r.jpg"})
call("people", {"name": "Rembrandt"})
call("search", {})
wait(lambda: call("status")["phase"] == "done", 60)
found = call("results")["items"]
best = [x["name"] for x in found if x["score"] >= .4]
check("search", {"rembrandt_1.jpg", "rembrandt_2.jpg", "rembrandt_3.jpg"} <= set(best) and "mona_lisa.jpg" not in best, best)
try:
    call("updates/check", {})
    check("secure internet connection (update check)", True)
except urllib.error.HTTPError as e:
    try:                                               # what does GitHub really answer?
        urllib.request.urlopen("https://api.github.com/repos/at-abdo/FaceSearch/releases/latest", timeout=20).close()
        code = 200
    except urllib.error.HTTPError as g:
        code = g.code
    # 403 / 429: too many questions from this shared computer's address. The secure connection itself works.
    check("secure internet connection (update check)", code in (403, 429), f"GitHub answered {code}")
print(call("report")["text"], flush=True)
time.sleep(12)
picture("1-window")

victim = next(x for x in found if x["name"] == "mona_lisa.jpg")
r = call("delete", {"ids": [victim["id"]]})
check("delete", r["deleted"] == [victim["id"]] and not os.path.exists(os.path.join(album, "mona_lisa.jpg")), r)
try:
    check("... to the Trash", any(n.startswith("mona_lisa") for n in os.listdir(os.path.expanduser("~/.Trash"))))
except PermissionError:
    print("skipped   ... to the Trash (this Mac doesn't let the test look in it)")

answer = []
t = threading.Thread(target=lambda: answer.append(call("folders/pick", {})))
t.start()
dialog = wait(lambda: processes("choose folder"), 10)
time.sleep(4)
picture("2-choose-folder")
subprocess.run(["pkill", "-f", "choose folder"])
t.join(20)
check("window to choose a folder", bool(dialog) and bool(answer) and answer[0]["folders"] == [album], answer)

kept = [d for d in (data + "/window/Default/Cache", os.path.expanduser("~/Library/Caches/FaceSearch/window/Default/Cache")) if os.path.isdir(d)]
print("the browser keeps its pictures in", kept)
check("erase all face data", call("privacy/erase", {}) == {"left": []} and call("privacy")["people"] == 0)

# close the window with Command-W, like a person; if this Mac doesn't allow it, the browser is closed instead
pid = window[0].split()[0] if window else ""
r = subprocess.run(["osascript", "-e", f'tell application "System Events" to set frontmost of (first process whose unix id is {pid}) to true',
                    "-e", "delay 1", "-e", 'tell application "System Events" to keystroke "w" using command down'],
                   capture_output=True, text=True, timeout=60)
print("closing the window:", r.returncode, r.stderr.strip())
time.sleep(3)
picture("3-closed")
try:
    p.wait(45)
    check("stops when its window is closed", True)
except subprocess.TimeoutExpired:
    check("stops when its window is closed", False)
    subprocess.run(["pkill", "-f", "app=http://127.0.0.1:47821"])
    try:
        p.wait(30)
    except subprocess.TimeoutExpired:
        p.kill()
check("nothing keeps running", not wait(lambda: not processes("FaceSearch/window"), 10) is None and not processes("Resources/app/face_search.py"),
      processes("FaceSearch/window")[:2])
check("the pictures kept by the window are erased", bool(kept) and not any(os.path.exists(d) for d in kept), kept)
r = subprocess.run(["codesign", "--verify", "--deep", "--strict", bundle], capture_output=True, text=True)
check("the app is unchanged after use", r.returncode == 0, r.stderr[-400:])
print("FAILED: " + ", ".join(failed) if failed else "Everything works.")
sys.exit(bool(failed))
