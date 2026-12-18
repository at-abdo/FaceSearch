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
import hashlib
import re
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


PREFERRED_PORT = 47821


class Server(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR would let two programs share one port: never use it there.
    allow_reuse_address = not E.IS_WIN
    daemon_threads = True


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


# =================================================================== recent faces
class RecentFaces:
    """Faces used before, kept on this computer (app data folder) so they can be picked again."""
    MAX = 24
    SAME = 0.97                       # cosine above this = the same photo again, not a new entry
    ID = re.compile(r"^[0-9a-f]{12}$")

    def __init__(self, folder):
        self.dir = folder
        self.lock = threading.Lock()
        self.items = None             # [{id, name, time}] newest first

    def _file(self, rid, ext):
        if not self.ID.match(rid or ""):
            raise ApiError(404, "Unknown face.")
        return os.path.join(self.dir, rid + ext)

    def _load(self):
        if self.items is None:
            try:
                with open(os.path.join(self.dir, "index.json"), encoding="utf-8") as f:
                    self.items = [x for x in json.load(f)
                                  if self.ID.match(str(x.get("id"))) and os.path.isfile(self._file(x["id"], ".npy"))]
            except (OSError, ValueError, AttributeError):
                self.items = []
        return self.items

    def _save(self):
        os.makedirs(self.dir, exist_ok=True)
        tmp = os.path.join(self.dir, "index.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.items, f)
        os.replace(tmp, os.path.join(self.dir, "index.json"))

    def remember(self, name, feat, face_jpg):
        """Store a face (or refresh it if this exact face is already stored). Returns its id."""
        with self.lock:
            items = self._load()
            for it in items:
                try:
                    old = np.load(self._file(it["id"], ".npy"))
                except (OSError, ValueError):
                    continue
                if float(old @ feat) >= self.SAME:
                    items.remove(it)
                    it.update(name=name, time=time.time())
                    items.insert(0, it)
                    self._save()
                    return it["id"]
            rid = secrets.token_hex(6)
            os.makedirs(self.dir, exist_ok=True)
            np.save(self._file(rid, ".npy"), feat.astype(np.float32))
            with open(self._file(rid, ".jpg"), "wb") as f:
                f.write(face_jpg)
            items.insert(0, {"id": rid, "name": name, "time": time.time()})
            for old in items[self.MAX:]:
                self._delete_files(old["id"])
            del items[self.MAX:]
            self._save()
            return rid

    def _delete_files(self, rid):
        for ext in (".npy", ".jpg"):
            try:
                os.remove(self._file(rid, ext))
            except OSError:
                pass

    def list(self):
        with self.lock:
            return [dict(x) for x in self._load()]

    def face(self, rid):
        with open(self._file(rid, ".jpg"), "rb") as f:
            return f.read()

    def get(self, rid):
        with self.lock:
            it = next((x for x in self._load() if x["id"] == rid), None)
            if not it:
                raise ApiError(404, "This face is no longer in the recent list.")
            feat = np.load(self._file(rid, ".npy"))
            it["time"] = time.time()
            self.items.remove(it)
            self.items.insert(0, it)
            self._save()
        return it["name"], feat, self.face(rid)

    def forget(self, rid=None):
        """Forget one face, or all of them (rid=None)."""
        with self.lock:
            items = self._load()
            for it in [x for x in items if rid is None or x["id"] == rid]:
                self._delete_files(it["id"])
                items.remove(it)
            self._save()


# =================================================================== favorites & categories
def lib_key(path):
    """Stable id of a photo file (same file = same key, across runs)."""
    return hashlib.sha1(os.path.normcase(os.path.abspath(path)).encode("utf-8")).hexdigest()[:16]


class Library:
    """Favorite photos and categories (albums), saved in the app data folder. Photos stay where they are:
    only their paths are remembered."""
    CAT_ID = re.compile(r"^[0-9a-f]{8}$")

    def __init__(self, file):
        self.file = file
        self.lock = threading.RLock()
        self.data = None

    def _load(self):
        if self.data is None:
            try:
                with open(self.file, encoding="utf-8") as f:
                    d = json.load(f)
                self.data = {"items": dict(d.get("items") or {}), "favorites": list(d.get("favorites") or []),
                             "categories": list(d.get("categories") or [])}
            except (OSError, ValueError, AttributeError, TypeError):
                self.data = {"items": {}, "favorites": [], "categories": []}
        return self.data

    def _save(self):
        d = self.data
        used = set(d["favorites"]) | {k for c in d["categories"] for k in c["keys"]}
        d["items"] = {k: v for k, v in d["items"].items() if k in used}       # forget unused photos
        os.makedirs(os.path.dirname(self.file), exist_ok=True)
        tmp = self.file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(tmp, self.file)

    def _remember(self, entries):
        """entries: [(path, box)] -> keys"""
        d, keys = self._load(), []
        for path, box in entries:
            k = lib_key(path)
            it = d["items"].setdefault(k, {"path": os.path.abspath(path), "added": time.time()})
            if box:
                it["box"] = box
            keys.append(k)
        return keys

    def _cat(self, cid):
        c = next((c for c in self._load()["categories"] if c["id"] == cid), None) if self.CAT_ID.match(cid or "") else None
        if not c:
            raise ApiError(404, "This category no longer exists.")
        return c

    def snapshot(self):
        with self.lock:
            return json.loads(json.dumps(self._load()))

    def favorite(self, entries, keys, on):
        with self.lock:
            d = self._load()
            if on:
                keys = [k for k in dict.fromkeys(list(keys) + self._remember(entries))
                        if k in d["items"] and k not in d["favorites"]]
                d["favorites"] = keys + d["favorites"]                       # newest first
            else:
                gone = set(keys) | {lib_key(p) for p, _ in entries}
                d["favorites"] = [k for k in d["favorites"] if k not in gone]
            self._save()

    def create_category(self, name):
        name = (name or "").strip()[:60]
        if not name:
            raise ApiError(400, "Give the category a name.")
        with self.lock:
            d = self._load()
            if any(c["name"].lower() == name.lower() for c in d["categories"]):
                raise ApiError(400, "A category with this name already exists.")
            cid = secrets.token_hex(4)
            d["categories"].append({"id": cid, "name": name, "created": time.time(), "keys": []})
            self._save()
            return cid

    def rename_category(self, cid, name):
        name = (name or "").strip()[:60]
        if not name:
            raise ApiError(400, "Give the category a name.")
        with self.lock:
            c = self._cat(cid)
            if any(o["name"].lower() == name.lower() and o is not c for o in self.data["categories"]):
                raise ApiError(400, "A category with this name already exists.")
            c["name"] = name
            self._save()

    def delete_category(self, cid):
        with self.lock:
            c = self._cat(cid)
            self.data["categories"].remove(c)
            self._save()

    def add_to_category(self, cid, entries, keys):
        with self.lock:
            c = self._cat(cid)
            new = [k for k in list(keys) + self._remember(entries) if k in self.data["items"] and k not in c["keys"]]
            new = list(dict.fromkeys(new))
            c["keys"] = new + c["keys"]
            self._save()
            return len(new)

    def remove_from_category(self, cid, keys):
        with self.lock:
            c = self._cat(cid)
            gone = set(keys)
            c["keys"] = [k for k in c["keys"] if k not in gone]
            self._save()

    def forget_paths(self, paths):
        """Photos moved to the Recycle Bin: take them out of favorites and categories."""
        gone = {lib_key(p) for p in paths}
        with self.lock:
            d = self._load()
            if not gone & set(d["items"]):
                return
            d["favorites"] = [k for k in d["favorites"] if k not in gone]
            for c in d["categories"]:
                c["keys"] = [k for k in c["keys"] if k not in gone]
            self._save()


# =================================================================== app state
class FaceSearchApp:
    def __init__(self):
        self.lock = threading.RLock()
        self.engine = E.FaceEngine()          # for reference photos (scan uses per-thread engines)
        self.engine_lock = threading.Lock()
        self.refs = []                        # [{id, name, feat, face_jpg, rid}]
        self.recent = RecentFaces(os.path.join(app_data_dir(), "recent"))
        self.library = Library(os.path.join(app_data_dir(), "library.json"))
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
        ref = {"id": secrets.token_hex(4), "name": name, "feat": embs[i], "face_jpg": buf.getvalue(), "rid": None}
        try:
            ref["rid"] = self.recent.remember(name, ref["feat"], ref["face_jpg"])
        except Exception:
            pass                                       # "recent" is a convenience; never block adding a face
        with self.lock:
            if ref["rid"] and any(r["rid"] == ref["rid"] for r in self.refs):
                return next(r for r in self.refs if r["rid"] == ref["rid"])   # same photo twice
            self.refs.append(ref)
        return ref

    def use_recent(self, rid):
        with self.lock:
            if any(r["rid"] == rid for r in self.refs):
                return
        name, feat, face_jpg = self.recent.get(rid)
        with self.lock:
            self.refs.append({"id": secrets.token_hex(4), "name": name, "feat": feat, "face_jpg": face_jpg, "rid": rid})

    def recent_public(self):
        with self.lock:
            used = {r["rid"] for r in self.refs}
        return [dict(x, used=x["id"] in used) for x in self.recent.list()]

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
            self.items[pid] = {"id": pid, "key": lib_key(path), "name": os.path.basename(path),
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
        try:
            self.library.forget_paths(gone)
        except Exception:
            pass
        with self.lock:
            for i in deleted:
                self.items.pop(i, None)
                self.thumbs.pop((i, "thumb"), None)
            self.version += 1
        return {"deleted": deleted, "failed": [i for i, p in pairs if p not in gone]}

    # ---------------------------------------------------------- favorites & categories
    def lib_entries(self, ids):
        """Result ids -> [(path, face box)] for the library."""
        with self.lock:
            return [(self.paths[i], self.items.get(i, {}).get("box")) for i in ids if i in self.paths]

    def library_public(self):
        d = self.library.snapshot()
        items = {}
        with self.lock:
            for k, it in d["items"].items():
                path = it["path"]
                pid = self._id_for(path)
                self.known_dirs.add(os.path.dirname(path))
                items[k] = {"key": k, "id": pid, "name": os.path.basename(path), "folder": os.path.dirname(path),
                            "box": it.get("box") or [0.25, 0.25, 0.5, 0.5], "added": it.get("added", 0),
                            "exists": os.path.isfile(path)}
        cats = [{"id": c["id"], "name": c["name"], "created": c.get("created", 0), "keys": c["keys"]}
                for c in d["categories"]]
        return {"items": items, "favorites": d["favorites"], "categories": cats}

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
                                   "platform": sys.platform, "appVersion": app_version(),
                                   "dataDir": app_data_dir(), **app.status()})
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

            # --- recent faces (used before, stored on this computer)
            if parts[0] == "recent":
                if method == "GET" and len(parts) == 1:
                    return self._json({"recent": app.recent_public()})
                if method == "GET" and len(parts) == 3 and parts[2] == "face":
                    try:
                        data = app.recent.face(parts[1])
                    except OSError:
                        raise ApiError(404, "Unknown face.")
                    return self._send(200, data, "image/jpeg", {"Cache-Control": "private, max-age=86400"})
                if method == "POST" and len(parts) == 3 and parts[2] == "use":
                    app.use_recent(parts[1])
                    return self._json({"refs": app.refs_public(), "recent": app.recent_public()})
                if method == "POST" and len(parts) == 3 and parts[2] == "delete":
                    app.recent.forget(parts[1])
                    return self._json({"recent": app.recent_public()})
                if method == "POST" and parts[1:] == ["clear"]:
                    app.recent.forget()
                    return self._json({"recent": app.recent_public()})

            # --- favorites & categories
            if parts[0] == "library":
                if method == "GET" and len(parts) == 1:
                    return self._json(app.library_public())
                b = self._json_body() if method == "POST" else {}
                entries = app.lib_entries([int(i) for i in b.get("ids", [])])
                keys = [str(k) for k in b.get("keys", [])]
                out = {}
                if method == "POST" and parts[1:] == ["favorite"]:
                    app.library.favorite(entries, keys, bool(b.get("on", True)))
                elif method == "POST" and parts[1:] == ["categories"]:
                    out["id"] = app.library.create_category(b.get("name"))
                    if entries or keys:
                        out["added"] = app.library.add_to_category(out["id"], entries, keys)
                elif method == "POST" and len(parts) == 4 and parts[1] == "categories":
                    cid, action = parts[2], parts[3]
                    if action == "rename":
                        app.library.rename_category(cid, b.get("name"))
                    elif action == "delete":
                        app.library.delete_category(cid)
                    elif action == "add":
                        out["added"] = app.library.add_to_category(cid, entries, keys)
                    elif action == "remove":
                        app.library.remove_from_category(cid, keys)
                    else:
                        raise ApiError(404, "Unknown request.")
                else:
                    raise ApiError(404, "Unknown request.")
                return self._json({**app.library_public(), **out})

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
def app_version():
    try:
        with open(os.path.join(E.APP_DIR, "VERSION"), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return "1.0.0"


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
    ap.add_argument("--port", type=int, default=None)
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
    # A fixed port keeps the same web address, so the window remembers settings such as the
    # camera permission. If it's taken (e.g. a second copy is open), any free port is used.
    server = None
    for port_try in ([args.port] if args.port is not None else [PREFERRED_PORT, 0]):
        try:
            server = Server(("127.0.0.1", port_try), None)
            break
        except OSError:
            if port_try == (args.port if args.port is not None else 0):
                raise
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
