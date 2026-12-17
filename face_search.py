"""
Face Search - app entry point.

Starts a small local server (127.0.0.1 only, protected by a random token) that serves
the Angular user interface and a JSON API around the face engine (engine.py), then
opens the interface in its own app window (Microsoft Edge / Chrome "app mode",
falling back to the default browser). The server stops when the window is closed.

Run:  python face_search.py
Dev:  python face_search.py --no-window --port 8765   (prints the URL to open)
"""
import io
import os
import sys
import json
import time
import queue
import shutil
import secrets
import argparse
import threading
import subprocess
import webbrowser
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote

import numpy as np

import engine as E

MIN_SCORE = 0.20            # results below this are never sent (the UI slider starts at 0.25)
IDLE_EXIT_SEC = 180         # no contact from the window for this long -> quit
WEB_DIR = next((d for d in (os.path.join(E.RES_DIR, "web"),
                            os.path.join(E.APP_DIR, "frontend", "dist", "frontend", "browser"))
                if os.path.isfile(os.path.join(d, "index.html"))), None)
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".mjs": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png",
        ".ico": "image/x-icon", ".woff2": "font/woff2", ".woff": "font/woff", ".txt": "text/plain"}


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


# =================================================================== app state
class FaceSearchApp:
    def __init__(self):
        self.lock = threading.RLock()
        self.engine = E.FaceEngine()          # for reference photos (scan uses per-thread engines)
        self.engine_lock = threading.Lock()
        self.refs = []                        # [{id, name, feat, face_jpg}]
        self.folder = ""
        self.recursive = True
        self.items = {}                       # id -> result item (sent to UI)
        self.paths = {}                       # id -> absolute path
        self.path_ids = {}                    # path -> id
        self.next_id = 1
        self.version = 0
        self.scan = {"phase": "idle"}
        self.stop_flag = threading.Event()
        self.scan_thread = None
        self.thumbs = OrderedDict()           # (id, size) -> jpeg bytes
        self.known_dirs = set()               # folders the UI may ask us to open
        self.dialogs = queue.Queue()          # requests for native dialogs (run on main thread)
        self.dialogs_available = True
        self.last_seen = None

    # ---------------------------------------------------------- reference faces
    def add_ref(self, src, name):
        try:
            im = E.open_image(src, E.MAX_SIDE)
        except Exception:
            return None
        with self.engine_lock:
            embs, boxes = self.engine.faces(E.to_bgr(im))
        if not len(embs):
            return None
        areas = boxes[:, 2] * boxes[:, 3]
        i = int(np.argmax(areas))                      # biggest face in the photo
        buf = io.BytesIO()
        E.face_crop(im, boxes[i], 200).save(buf, "JPEG", quality=88)
        ref = {"id": secrets.token_hex(4), "name": name, "feat": embs[i], "face_jpg": buf.getvalue()}
        with self.lock:
            self.refs.append(ref)
        return ref

    def refs_public(self):
        with self.lock:
            return [{"id": r["id"], "name": r["name"]} for r in self.refs]

    # ---------------------------------------------------------- search
    def start_search(self, recursive):
        with self.lock:
            if self.scan_thread and self.scan_thread.is_alive():
                raise ApiError(409, "A search is already running.")
            if not self.refs:
                raise ApiError(400, "Add a photo of the face first.")
            if not self.folder or not os.path.isdir(self.folder):
                raise ApiError(400, "Choose a folder to search.")
            self.recursive = bool(recursive)
            refs = np.stack([r["feat"] for r in self.refs])
            self.items.clear()
            self.version += 1
            self.stop_flag.clear()
            self.scan = {"phase": "listing", "total": 0, "todo": 0, "processed": 0,
                         "rate": 0, "eta": 0, "cached": 0, "stopped": False}
            self.scan_thread = threading.Thread(target=self._scan, args=(self.folder, self.recursive, refs),
                                                daemon=True)
            self.scan_thread.start()

    def _id_for(self, path):
        pid = self.path_ids.get(path)
        if pid is None:
            pid = self.path_ids[path] = self.next_id
            self.paths[pid] = path
            self.next_id += 1
        return pid

    def _add_result(self, folder, path, embs, boxes, refs):
        if not len(embs):
            return
        sims = (embs @ refs.T).max(axis=1)
        i = int(np.argmax(sims))
        score = float(sims[i])
        if score < MIN_SCORE:
            return
        with self.lock:
            pid = self._id_for(path)
            rel = os.path.relpath(path, folder)
            self.items[pid] = {"id": pid, "name": os.path.basename(path),
                               "folder": os.path.dirname(rel).replace("\\", "/"),
                               "score": round(score, 4), "faces": int(len(embs)),
                               "box": [round(float(v), 4) for v in boxes[i]]}
            self.version += 1

    def _scan(self, folder, recursive, refs):
        try:
            paths = list(E.list_images(folder, recursive))
            cache = E.load_cache(folder)
            ready, todo = {}, []
            for p in paths:
                key = os.path.relpath(p, folder)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                sig = (st.st_size, int(st.st_mtime))
                e = cache.get(key)
                if e is not None and e[0] == sig:
                    ready[key] = e
                    self._add_result(folder, p, e[1], e[2], refs)
                else:
                    todo.append((key, p, sig))
            new_cache = dict(ready)
            with self.lock:
                self.scan.update(phase="scanning", total=len(paths), todo=len(todo), cached=len(ready))

            if todo:
                start = time.time()
                ex = ThreadPoolExecutor(E.WORKERS)
                futs = {ex.submit(E.analyze, p): (key, p, sig) for key, p, sig in todo}
                try:
                    for i, fut in enumerate(as_completed(futs), 1):
                        key, p, sig = futs[fut]
                        embs, boxes = fut.result()
                        new_cache[key] = (sig, embs, boxes)
                        self._add_result(folder, p, embs, boxes, refs)
                        rate = i / max(time.time() - start, 1e-6)
                        with self.lock:
                            self.scan.update(processed=i, rate=round(rate, 1),
                                             eta=round((len(todo) - i) / rate))
                        if i % 300 == 0:
                            E.save_cache(folder, {**cache, **new_cache})
                        if self.stop_flag.is_set():
                            break
                finally:
                    ex.shutdown(wait=True, cancel_futures=True)
            stopped = self.stop_flag.is_set()
            E.save_cache(folder, {**cache, **new_cache} if stopped else new_cache)
            with self.lock:
                self.scan.update(phase="done", stopped=stopped, eta=0)
                self.version += 1
        except Exception as e:
            with self.lock:
                self.scan.update(phase="error", error=str(e))
                self.version += 1

    def status(self):
        with self.lock:
            return {**self.scan, "version": self.version}

    def results(self):
        with self.lock:
            items = sorted(self.items.values(), key=lambda it: -it["score"])
            return {"version": self.version, "items": items}

    # ---------------------------------------------------------- images
    def image(self, pid, size):
        key = (pid, size)
        with self.lock:
            if key in self.thumbs:
                self.thumbs.move_to_end(key)
                return self.thumbs[key]
            path = self.paths.get(pid)
        if not path:
            raise ApiError(404, "Unknown photo.")
        side, q = (360, 80) if size == "thumb" else (2400, 90)
        try:
            im = E.open_image(path, side)
        except Exception:
            raise ApiError(404, "Photo could not be read.")
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=q)
        data = buf.getvalue()
        if size == "thumb":
            with self.lock:
                self.thumbs[key] = data
                while len(self.thumbs) > 3000:
                    self.thumbs.popitem(last=False)
        return data

    # ---------------------------------------------------------- actions
    def paths_for(self, ids):
        with self.lock:
            return [(i, self.paths[i]) for i in ids if i in self.paths]

    def delete(self, ids):
        pairs = self.paths_for(ids)
        gone = E.delete_files([p for _, p in pairs])
        deleted = [i for i, p in pairs if p in gone]
        with self.lock:
            for i in deleted:
                self.items.pop(i, None)
                self.thumbs.pop((i, "thumb"), None)
            self.version += 1
        return {"deleted": deleted, "failed": [i for i, p in pairs if p not in gone]}

    def copy(self, ids, target):
        paths = [p for _, p in self.paths_for(ids)]
        if not paths:
            raise ApiError(400, "Nothing to copy.")
        if target == "matched":
            dest = E.make_matched_dir(self.folder)
        else:
            dest = self.ask_dialog("folder", title="Choose where to copy the matching photos")
            if not dest:
                return {"cancelled": True}
        n = E.copy_files(paths, dest)
        with self.lock:
            self.known_dirs.add(os.path.normpath(dest))
        return {"dest": os.path.normpath(dest), "count": n}

    # ---------------------------------------------------------- native dialogs
    def ask_dialog(self, kind, **kw):
        if not self.dialogs_available:
            raise ApiError(501, "File dialogs are not available here. Type or paste the folder path instead.")
        done = threading.Event()
        box = {}
        self.dialogs.put((kind, kw, box, done))
        done.wait()
        return box.get("result")


# =================================================================== HTTP
def make_handler(app, token, port):
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Handler(BaseHTTPRequestHandler):
        server_version = "FaceSearch"
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        # ---------- helpers
        def _send(self, status, body, ctype, extra=None):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, obj, status=200):
            self._send(status, json.dumps(obj).encode(), "application/json", {"Cache-Control": "no-store"})

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(n) if n else b""

        def _json_body(self):
            raw = self._body()
            try:
                return json.loads(raw) if raw else {}
            except ValueError:
                raise ApiError(400, "Bad request.")

        # ---------- routing
        def do_GET(self):
            self._handle("GET")

        def do_HEAD(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

        def _handle(self, method):
            if self.headers.get("Host") not in allowed_hosts:      # blocks DNS-rebinding tricks
                return self._send(403, b"Forbidden", "text/plain")
            url = urlparse(self.path)
            path = unquote(url.path)
            if not path.startswith("/api/"):
                return self._static(path)
            q = parse_qs(url.query)
            if not secrets.compare_digest(self.headers.get("X-Token") or q.get("t", [""])[0], token):
                return self._json({"error": "Not allowed."}, 403)
            app.last_seen = time.time()
            try:
                self._api(method, path, q)
            except ApiError as e:
                self._json({"error": str(e)}, e.status)
            except Exception as e:
                self._json({"error": f"Unexpected error: {e}"}, 500)

        def _static(self, path):
            if not WEB_DIR:
                return self._send(500, b"User interface files are missing (web folder).", "text/plain")
            rel = os.path.normpath(path.lstrip("/")) if path not in ("", "/") else "index.html"
            full = os.path.realpath(os.path.join(WEB_DIR, rel))
            if not full.startswith(os.path.realpath(WEB_DIR)) or not os.path.isfile(full):
                full = os.path.join(WEB_DIR, "index.html")
            with open(full, "rb") as f:
                data = f.read()
            ext = os.path.splitext(full)[1].lower()
            cache = "no-cache" if ext == ".html" else "public, max-age=31536000, immutable"
            self._send(200, data, MIME.get(ext, "application/octet-stream"), {"Cache-Control": cache})

        def _api(self, method, path, q):
            parts = path.strip("/").split("/")[1:]          # after "api"
            route = (method, parts[0] if parts else "")

            if route == ("GET", "state"):
                return self._json({"refs": app.refs_public(), "folder": app.folder, "recursive": app.recursive,
                                   "trashName": E.TRASH_NAME, "dialogs": app.dialogs_available,
                                   "platform": sys.platform, **app.status()})
            if route == ("POST", "ping"):
                return self._json({"ok": True})

            # --- reference faces
            if parts[0] == "refs":
                if method == "GET" and len(parts) == 3 and parts[2] == "face":
                    ref = next((r for r in app.refs if r["id"] == parts[1]), None)
                    if not ref:
                        raise ApiError(404, "Unknown face.")
                    return self._send(200, ref["face_jpg"], "image/jpeg", {"Cache-Control": "max-age=86400"})
                if method == "POST" and parts[1:] == ["pick"]:
                    files = app.ask_dialog("files", title="Choose clear photos of the face") or []
                    return self._json(self._add_refs([(f, os.path.basename(f)) for f in files]))
                if method == "POST" and parts[1:] == ["upload"]:
                    name = unquote(self.headers.get("X-Filename") or "photo")
                    data = self._body()
                    if len(data) > 60_000_000:
                        raise ApiError(413, "Photo too large.")
                    return self._json(self._add_refs([(io.BytesIO(data), name)]))
                if method == "POST" and len(parts) == 3 and parts[2] == "delete":
                    with app.lock:
                        app.refs = [r for r in app.refs if r["id"] != parts[1]]
                    return self._json({"refs": app.refs_public()})

            # --- folder
            if route == ("POST", "folder"):
                if parts[1:] == ["pick"]:
                    d = app.ask_dialog("folder", title="Choose the folder with your photos")
                else:
                    d = (self._json_body().get("folder") or "").strip().strip('"')
                    if not os.path.isdir(d):
                        raise ApiError(400, "This folder does not exist.")
                if d:
                    with app.lock:
                        app.folder = os.path.normpath(d)
                        app.known_dirs.add(app.folder)
                return self._json({"folder": app.folder})

            # --- search
            if route == ("POST", "search"):
                if parts[1:] == ["stop"]:
                    app.stop_flag.set()
                    return self._json({"ok": True})
                app.start_search(self._json_body().get("recursive", True))
                return self._json(app.status())
            if route == ("GET", "status"):
                return self._json(app.status())
            if route == ("GET", "results"):
                return self._json(app.results())
            if route == ("GET", "image") and len(parts) == 2:
                size = q.get("size", ["thumb"])[0]
                data = app.image(int(parts[1]), "full" if size == "full" else "thumb")
                return self._send(200, data, "image/jpeg", {"Cache-Control": "private, max-age=3600"})

            # --- actions
            if route == ("POST", "delete"):
                return self._json(app.delete([int(i) for i in self._json_body().get("ids", [])]))
            if route == ("POST", "copy"):
                b = self._json_body()
                return self._json(app.copy([int(i) for i in b.get("ids", [])], b.get("target", "matched")))
            if route == ("POST", "reveal"):
                b = self._json_body()
                if "id" in b:
                    pairs = app.paths_for([int(b["id"])])
                    if pairs:
                        E.reveal(pairs[0][1])
                elif os.path.normpath(b.get("path", "")) in app.known_dirs:
                    E.open_with_system(os.path.normpath(b["path"]))
                return self._json({"ok": True})

            raise ApiError(404, "Unknown request.")

        def _add_refs(self, sources):
            added, no_face = [], []
            for src, name in sources:
                (added if app.add_ref(src, name) else no_face).append(name)
            return {"refs": app.refs_public(), "added": added, "noFace": no_face}

    return Handler


# =================================================================== window
def app_data_dir():
    if E.IS_WIN:
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "FaceSearch")
    if E.IS_MAC:
        return os.path.expanduser("~/Library/Application Support/FaceSearch")
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "facesearch")


def find_app_browser():
    """A Chromium browser that supports --app (Edge is on every Windows 10/11 PC)."""
    if E.IS_WIN:
        roots = [os.environ.get(v) for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
        rels = [r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe",
                r"BraveSoftware\Brave-Browser\Application\brave.exe"]
        for rel in rels:
            for root in roots:
                if root and os.path.isfile(os.path.join(root, rel)):
                    return os.path.join(root, rel)
        return None
    if E.IS_MAC:
        for p in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                  "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                  "/Applications/Chromium.app/Contents/MacOS/Chromium"):
            if os.path.isfile(p):
                return p
        return None
    for name in ("microsoft-edge", "microsoft-edge-stable", "google-chrome", "google-chrome-stable",
                 "chromium", "chromium-browser", "brave-browser"):
        p = shutil.which(name)
        if p:
            return p
    return None


def open_window(url):
    """Open the UI in an app window. Returns the browser process (or None if we can't track it)."""
    exe = find_app_browser()
    if exe:
        profile = os.path.join(app_data_dir(), "window")
        os.makedirs(profile, exist_ok=True)
        try:
            return subprocess.Popen([exe, f"--app={url}", f"--user-data-dir={profile}", "--no-first-run",
                                     "--no-default-browser-check", "--window-size=1360,900",
                                     "--disable-features=Translate"],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass
    webbrowser.open(url)
    return None


# =================================================================== main
def run_dialog(root, kind, kw):
    from tkinter import filedialog
    # An invisible, topmost owner window makes the dialog open in front of the app window.
    root.attributes("-alpha", 0.0)
    root.attributes("-topmost", True)
    root.geometry("1x1+200+200")
    root.deiconify()
    root.lift()
    root.focus_force()
    root.update()
    try:
        if kind == "files":
            exts = sorted(E.IMAGE_EXT)
            pattern = " ".join("*" + e for e in exts) if E.IS_WIN else " ".join(f"*{e} *{e.upper()}" for e in exts)
            res = filedialog.askopenfilenames(parent=root, title=kw.get("title"),
                                              filetypes=[("Images", pattern), ("All files", "*")])
            return [os.path.normpath(p) for p in res] if res else []
        res = filedialog.askdirectory(parent=root, title=kw.get("title"), mustexist=True)
        return os.path.normpath(res) if res else None
    finally:
        root.withdraw()
        root.update()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-window", action="store_true", help="don't open a window, just print the URL")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--token", default=None)
    ap.add_argument("--uninstall", action="store_true", help="remove shortcuts and the Settings > Apps entry")
    args = ap.parse_args()

    if E.IS_WIN:
        import win_integration
        if args.uninstall:
            win_integration.uninstall(E.APP_DIR)
            return
        # Start menu / Desktop shortcuts + Settings > Apps entry (portable folder only)
        threading.Thread(target=win_integration.ensure_installed, args=(E.APP_DIR,), daemon=True).start()

    app = FaceSearchApp()
    token = args.token or secrets.token_urlsafe(24)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), None)
    port = server.server_address[1]
    server.RequestHandlerClass = make_handler(app, token, port)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}/?t={token}"

    # Native file/folder dialogs need the main thread (Tk). Without a display they're disabled
    # and the UI lets people type the folder path / drop photos instead.
    try:
        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
    except Exception:
        root = None
        app.dialogs_available = False

    started = time.time()
    proc = None
    if args.no_window:
        print("Face Search is running at:", url, flush=True)
    else:
        proc = open_window(url)

    try:
        while True:
            try:
                kind, kw, box, done = app.dialogs.get(timeout=0.3)
                try:
                    box["result"] = run_dialog(root, kind, kw)
                except Exception:
                    box["result"] = None
                finally:
                    done.set()
            except queue.Empty:
                pass
            if root is not None:
                try:
                    root.update()
                except Exception:
                    pass
            if args.no_window:
                continue
            now = time.time()
            # The window we started was closed (if it handed over to an existing browser
            # process right away, we can't track it and rely on the idle timeout instead).
            if proc is not None and proc.poll() is not None:
                if now - started > 8:
                    break
                proc = None
            idle_since = app.last_seen or started
            if now - idle_since > IDLE_EXIT_SEC:
                break
    except KeyboardInterrupt:
        pass
    app.stop_flag.set()
    server.shutdown()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        err = traceback.format_exc()
        for d in (E.APP_DIR, os.environ.get("TEMP") or os.environ.get("TMPDIR") or E.APP_DIR):
            try:
                with open(os.path.join(d, "face_search_error.log"), "w", encoding="utf-8") as f:
                    f.write(err)
                break
            except OSError:
                pass
        if sys.stdout:
            print(err)
        try:
            import tkinter as tk
            from tkinter import messagebox
            r = tk.Tk()
            r.withdraw()
            messagebox.showerror("Face Search - error", err[-1500:])
        except Exception:
            pass
        sys.exit(1)
