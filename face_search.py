"""
Lqani - app entry point.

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
import zipfile
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote

import numpy as np

import analysis as A
import engine as E
import events
import report
import updates
import watch

MIN_SCORE = 0.20            # results below this are never sent (the UI slider starts at 0.25)
IDLE_EXIT_SEC = 180         # no contact from the window for this long -> quit
BYE_SEC = 20                # the window said it closed, and nothing else contacts us (another one would, every 15 s)
WEB_DIR = next((d for d in (os.path.join(E.RES_DIR, "web"),
                            os.path.join(E.APP_DIR, "frontend", "dist", "frontend", "browser"))
                if os.path.isfile(os.path.join(d, "index.html"))), None)
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".mjs": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png",
        ".ico": "image/x-icon", ".woff2": "font/woff2", ".woff": "font/woff", ".txt": "text/plain"}


MEDIA_MIME = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/mp4", ".webm": "video/webm",
              ".mkv": "video/x-matroska", ".3gp": "video/3gpp", ".avi": "video/x-msvideo",
              ".wmv": "video/x-ms-wmv", ".mpg": "video/mpeg", ".mpeg": "video/mpeg"}
MAX_PEOPLE = 4              # people wanted together in one search
KNOWN = 0.50                # a group this similar to a saved person gets their name
SAME_GROUP = 0.85           # a group found again in a later search (its average face moves a little)
MAX_SINGLES = 8000          # faces seen only once that are kept for the questions (the biggest ones)

DIALOG_TITLES = {
    "refs": {"en": "Choose clear photos of the face", "fr": "Choisissez des photos nettes du visage",
             "ar": "اختر صورًا واضحة للوجه"},
    "folder": {"en": "Choose a folder with your photos", "fr": "Choisissez un dossier de photos",
               "ar": "اختر مجلدًا فيه صورك"},
    "copy": {"en": "Choose where to copy the matching photos", "fr": "Choisissez où copier les photos trouvées",
             "ar": "اختر أين تُنسخ الصور المطابقة"},
    "export": {"en": "Save the album", "fr": "Enregistrer l’album", "ar": "حفظ الألبوم"},
}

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

    def erase(self):
        """Delete everything. Returns the files that could not be deleted."""
        with self.lock:
            self.items = None
            return erase_files(self.dir)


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
        """entries: [(path, face box, video moment)] -> keys"""
        d, keys = self._load(), []
        for path, box, t in entries:
            k = lib_key(path)
            it = d["items"].setdefault(k, {"path": os.path.abspath(path), "added": time.time()})
            if box:
                it["box"] = box
            if t:
                it["t"] = t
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
                gone = set(keys) | {lib_key(e[0]) for e in entries}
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

    def forget_faces(self):
        """Keep the lists of photos, but not where the face is in each one."""
        with self.lock:
            items = self._load()["items"].values()
            if any("box" in it or "t" in it for it in items):
                for it in items:
                    it.pop("box", None)
                    it.pop("t", None)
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


# =================================================================== saved people
class People:
    """People saved by name. Each one keeps a few faces ("samples") used to search for them."""
    MAX_SAMPLES = 24
    SAME = 0.97
    ID = re.compile(r"^[0-9a-f]{8}$")
    SID = re.compile(r"^[0-9a-f]{12}$")

    def __init__(self, folder):
        self.dir = folder
        self.lock = threading.RLock()
        self.data = None                       # [{id, name, created, samples: [sid]}]
        self.feats = {}                        # sid -> embedding

    def _file(self, sid, ext):
        if not self.SID.match(sid or ""):
            raise ApiError(404, "Unknown face.")
        return os.path.join(self.dir, sid + ext)

    def _load(self):
        if self.data is None:
            self.data = []
            try:
                with open(os.path.join(self.dir, "people.json"), encoding="utf-8") as f:
                    raw = json.load(f)
                for p in raw:
                    if not self.ID.match(str(p.get("id"))):
                        continue
                    ok = []
                    for sid in p.get("samples", []):
                        try:
                            self.feats[sid] = np.load(self._file(sid, ".npy"), allow_pickle=False)
                            ok.append(sid)
                        except (OSError, ValueError, ApiError):
                            pass
                    if ok:
                        self.data.append({"id": p["id"], "name": str(p.get("name"))[:60],
                                          "created": p.get("created", 0), "samples": ok})
            except (OSError, ValueError, AttributeError, TypeError):
                pass
        return self.data

    def _save(self):
        write_json(os.path.join(self.dir, "people.json"), self.data)

    def erase(self):
        """Delete everybody. Returns the files that could not be deleted."""
        with self.lock:
            self.data, self.feats = None, {}
            return erase_files(self.dir)

    def get(self, pid):
        with self.lock:
            p = next((p for p in self._load() if p["id"] == pid), None)
            if not p:
                raise ApiError(404, "This person is no longer saved.")
            return p

    def list(self):
        with self.lock:
            return sorted((dict(p, samples=list(p["samples"])) for p in self._load()), key=lambda p: p["name"].lower())

    def samples(self, pid):
        """[(sid, embedding, face jpeg)]"""
        with self.lock:
            return [(sid, self.feats[sid], self.face(sid)) for sid in self.get(pid)["samples"]]

    def face(self, sid):
        with open(self._file(sid, ".jpg"), "rb") as f:
            return f.read()

    def save(self, name, samples):
        """Save a person; if the name already exists, add the faces to them. samples: [(embedding, jpeg)].
        Returns (id, True if the person already existed)."""
        name = (name or "").strip()[:60]
        if not name:
            raise ApiError(400, "Give this person a name.")
        if not samples:
            raise ApiError(400, "Add a photo of the face first.")
        with self.lock:
            p = next((p for p in self._load() if p["name"].lower() == name.lower()), None)
            known = p is not None
            if not known:
                p = {"id": secrets.token_hex(4), "name": name, "created": time.time(), "samples": []}
            os.makedirs(self.dir, exist_ok=True)
            for feat, jpg in samples:
                if any(float(self.feats[s] @ feat) >= self.SAME for s in p["samples"]):
                    continue
                if len(p["samples"]) >= self.MAX_SAMPLES:
                    break
                sid = secrets.token_hex(6)
                np.save(self._file(sid, ".npy"), feat.astype(np.float32))
                with open(self._file(sid, ".jpg"), "wb") as f:
                    f.write(jpg)
                self.feats[sid] = feat.astype(np.float32)
                p["samples"].append(sid)
            if not known:
                self.data.append(p)
            self._save()
            return p["id"], known

    def rename(self, pid, name):
        name = (name or "").strip()[:60]
        if not name:
            raise ApiError(400, "Give this person a name.")
        with self.lock:
            p = self.get(pid)
            if any(o["name"].lower() == name.lower() and o is not p for o in self.data):
                raise ApiError(400, "Someone with this name is already saved.")
            p["name"] = name
            self._save()

    def _drop(self, sid):
        self.feats.pop(sid, None)
        for ext in (".npy", ".jpg"):
            try:
                os.remove(self._file(sid, ext))
            except OSError:
                pass

    def delete(self, pid):
        with self.lock:
            p = self.get(pid)
            self.data.remove(p)
            self._save()
            for sid in p["samples"]:
                self._drop(sid)

    def take_back(self, pid, sids):
        """Undo: remove faces that were just added."""
        with self.lock:
            p = self.get(pid)
            gone = [s for s in p["samples"] if s in sids]
            p["samples"] = [s for s in p["samples"] if s not in sids]
            self._save()
            for sid in gone:
                self._drop(sid)

    def delete_sample(self, pid, sid):
        with self.lock:
            p = self.get(pid)
            if sid not in p["samples"]:
                return
            if len(p["samples"]) == 1:
                raise ApiError(400, "This is their only photo. Delete the person instead.")
            p["samples"].remove(sid)
            self._save()
            self._drop(sid)


# =================================================================== "Is this the same person?"
class Answers:
    """What the user answered. Only numbers describing the faces are kept (no photo), on this computer.
    Each answer: a, b (average faces), same (yes / no), person (id of a saved person, or "")."""
    MAX = 2000

    def __init__(self, file):
        self.file = file
        self.lock = threading.RLock()
        self.items = None

    def _load(self):
        if self.items is None:
            try:
                with np.load(self.file, allow_pickle=False) as z:
                    a, b, same, who = z["a"], z["b"], z["same"], z["person"]
                    if a.shape != b.shape or a.shape != (len(same), 128) or len(who) != len(same):
                        raise ValueError("damaged file")
                    self.items = [{"a": a[i], "b": b[i], "same": bool(same[i]), "person": str(who[i])}
                                  for i in range(len(same))]
            except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile):
                self.items = []
        return self.items

    def _save(self):
        os.makedirs(os.path.dirname(self.file), exist_ok=True)
        def vectors(k):
            return np.stack([x[k] for x in self.items]).astype(np.float32) if self.items else E.EMPTY_EMB
        tmp = self.file + ".tmp"
        with open(tmp, "wb") as f:
            np.savez(f, a=vectors("a"),
                     b=vectors("b"),
                     same=np.array([x["same"] for x in self.items], bool),
                     person=np.array([x["person"] for x in self.items], "U8"))
        os.replace(tmp, self.file)

    def list(self):
        with self.lock:
            return list(self._load())

    def add(self, a, b, same, person=""):
        with self.lock:
            item = {"a": a, "b": b, "same": same, "person": person}
            self.items = (self._load() + [item])[-self.MAX:]
            self._save()
            return item

    def remove(self, item):
        with self.lock:
            self.items = [x for x in self._load() if x is not item]
            self._save()

    def forget_person(self, pid):
        with self.lock:
            if any(x["person"] == pid for x in self._load()):
                self.items = [x for x in self.items if x["person"] != pid]
                self._save()

    def rejected(self, pid):
        """Faces that are not this person, or None."""
        no = [x["a"] for x in self.list() if x["person"] == pid and not x["same"]]
        return np.stack(no) if no else None


FACE_FILE = re.compile(r"([0-9a-f]{12}\.(npy|jpg)|(index|people)\.json|answers\.npz)(\.tmp)?")


def erase_files(folder):
    """Delete the app's own files of this folder for good. Returns the ones that could not be deleted."""
    left = []
    for name in os.listdir(folder) if os.path.isdir(folder) else ():
        if FACE_FILE.fullmatch(name):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                left.append(os.path.join(folder, name))
    return left


def write_json(file, data):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    tmp = file + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, file)


# =================================================================== app state
class FaceSearchApp:
    def __init__(self):
        self.lock = threading.RLock()
        self.engine = E.FaceEngine()          # for reference photos (scan uses per-thread engines)
        self.engine_lock = threading.Lock()
        self.cleared = None                       # what "Clear all" removed, for Undo
        self.groups = [self._new_group("with")]   # people to find: [{id, mode: with|without, person, refs}]
        self.people = People(os.path.join(app_data_dir(), "people"))
        self.answers = Answers(os.path.join(app_data_dir(), "people", "answers.npz"))
        self.recent = RecentFaces(os.path.join(app_data_dir(), "recent"))
        self.library = Library(os.path.join(app_data_dir(), "library.json"))
        self.settings_file = os.path.join(app_data_dir(), "settings.json")
        d = self._load_settings()
        self.folders = d["folders"]
        self.read = d["read"]                     # every folder that may hold face data, even if no longer chosen
        self.clean_window = d["clean_window"]     # empty the pictures kept by the window, once it is closed
        self.problems = report.Problems(problems_file(), app_version())
        self.recursive, self.videos, self.welcomed = d["recursive"], d["videos"], d["welcomed"]
        self.updates = updates.Updates(app_version(), d["updates"], self._save_settings)
        self.watch = watch.Watcher(self, d["watch"])
        self.event = events.Event(self, os.path.join(app_data_dir(), "event.json"), WEB_DIR or "")
        self.index_lock = threading.Lock()        # one reader of the folders at a time (a job, or the watcher)
        self.items = {}                       # id -> result item (sent to UI)
        self.paths = {}                       # id -> absolute path
        self.path_ids = {}                    # path -> id
        self.next_id = secrets.randbelow(10 ** 9) + 1   # never reused, so the window can't show a picture it kept from an earlier run
        self.jobs = {k: {"phase": "idle", "version": 0} for k in ("search", "people", "dups")}
        self.busy = None                      # job running now
        self.clusters = []                    # faces grouped by person: [{id, faces, center, n (photos), person}]
        self.doubts = []                      # [(likeness, group id, group id)] that may be the same person
        self.joined = {}                      # id of a group that was joined -> id of the group it went to
        self.skipped = set()                  # questions answered "Not sure"
        self.undo = None                      # the state before the last answer
        self.dups = []                        # [{kind, ids}]
        self.stop_flag = threading.Event()
        self.scan_thread = None
        self.thumbs = OrderedDict()           # (id, size, video moment) -> jpeg bytes
        self.known_dirs = set(self.folders)   # folders the UI may ask us to open
        self.dialogs = queue.Queue()          # requests for native dialogs (run on main thread)
        self.dialogs_available = True
        self.lang = "en"                      # language of the native dialogs
        self.last_seen = None
        self.bye = None                       # when the window said that it is closing

    # ---------------------------------------------------------- settings
    def _load_settings(self):
        try:
            with open(self.settings_file, encoding="utf-8") as f:
                d = json.load(f)
            folders = [x for x in d.get("folders", []) if isinstance(x, str)]
            read = d["read"] if isinstance(d.get("read"), list) else []
            return {"folders": [x for x in folders if os.path.isdir(x)],
                    "read": list(dict.fromkeys(folders + [x for x in read if isinstance(x, str)])),
                    "clean_window": d.get("clean_window") is True,
                    "recursive": bool(d.get("recursive", True)), "videos": bool(d.get("videos", True)),
                    "watch": bool(d.get("watch", True)),
                    "welcomed": bool(d.get("welcomed", True)),      # settings of an older version: not a new user
                    "updates": d.get("updates")}
        except (OSError, ValueError, AttributeError, TypeError):
            return {"folders": [], "recursive": True, "videos": True, "watch": True, "welcomed": False, "updates": None,
                    "read": [], "clean_window": False}

    def _save_settings(self):
        try:
            with self.lock:
                write_json(self.settings_file, {"folders": self.folders, "recursive": self.recursive,
                                                "videos": self.videos, "watch": self.watch.on,
                                                "welcomed": self.welcomed, "updates": self.updates.to_save(),
                                                "read": self.read, "clean_window": self.clean_window})
        except OSError:
            pass

    def options(self):
        return {"recursive": self.recursive, "videos": self.videos, "watch": self.watch.on, "welcomed": self.welcomed}

    def set_options(self, b):
        with self.lock:
            before = self.options()
            if "recursive" in b:
                self.recursive = bool(b["recursive"])
            if "videos" in b:
                self.videos = bool(b["videos"])
            if "watch" in b:
                self.watch.on = bool(b["watch"])
            if "welcomed" in b:
                self.welcomed = bool(b["welcomed"])
            if self.options() != before:
                self._save_settings()
                self.watch.restart()

    def add_folder(self, d):
        d = os.path.normpath(os.path.abspath(d))
        if E.in_photos_library(d):
            raise ApiError(400, "Lqani can't open the library of the Photos app. Export your photos to a folder first.")
        with self.lock:
            if not any(os.path.normcase(x) == os.path.normcase(d) for x in self.folders):
                self.folders.append(d)
            if d not in self.read:
                self.read.append(d)
            self.known_dirs.add(d)
            self._save_settings()
            self.watch.restart()

    def start_event(self, b):
        """Guests can see their own photos of this folder, until the event ends."""
        folder = b.get("folder") or ""
        if folder and os.path.isdir(folder):
            folder = os.path.normpath(os.path.abspath(folder))
            if E.in_photos_library(folder):
                raise ApiError(400, "Lqani can't open the library of the Photos app. Export your photos to a folder first.")
            with self.lock:
                if folder not in self.read:            # "Erase all face data" must know it
                    self.read.append(folder)
                self.known_dirs.add(folder)
                self._save_settings()
        try:
            self.event.start(b.get("name") or "", folder, b.get("hours"), bool(b.get("online")))
        except ValueError as e:
            raise ApiError(400, str(e))

    def remove_folder(self, d):
        with self.lock:
            self.folders = [x for x in self.folders if x != d]
            self._save_settings()
            self.watch.restart()

    # ---------------------------------------------------------- people to find
    @staticmethod
    def _new_group(mode):
        return {"id": secrets.token_hex(4), "mode": mode, "person": None, "refs": []}

    def group(self, gid=None):
        g = self.groups[0] if not gid else next((g for g in self.groups if g["id"] == gid), None)
        if not g:
            raise ApiError(404, "This person is no longer in the search.")
        return g

    def add_group(self, mode):
        with self.lock:
            if len(self.groups) >= MAX_PEOPLE:
                raise ApiError(400, "You can combine up to 4 people.")
            self.groups.append(self._new_group("without" if mode == "without" else "with"))

    def clear_groups(self):
        with self.lock:
            self.cleared = self.groups
            self.groups = [self._new_group("with")]

    def restore_groups(self):
        with self.lock:
            if self.cleared and not any(g["refs"] for g in self.groups):   # never over faces added since
                self.groups = self.cleared
            self.cleared = None

    def edit_group(self, gid, action, b):
        with self.lock:
            g = self.group(gid)
            if action == "delete":
                if len(self.groups) > 1:
                    self.groups.remove(g)
                    if not any(x["mode"] == "with" for x in self.groups):
                        self.groups[0]["mode"] = "with"
                else:
                    g.update(refs=[], person=None)
            elif action == "mode":
                g["mode"] = "without" if b.get("mode") == "without" else "with"
                if not any(x["mode"] == "with" for x in self.groups):
                    g["mode"] = "with"
                    raise ApiError(400, "At least one person must be in the photo.")
            elif action == "person":
                self._fill(g, str(b.get("person")))
            else:
                raise ApiError(404, "Unknown request.")

    def _fill(self, g, pid):
        p = self.people.get(pid)
        g["refs"] = [{"id": secrets.token_hex(4), "name": p["name"], "feat": feat, "face_jpg": jpg, "rid": None,
                      "sid": sid} for sid, feat, jpg in self.people.samples(pid)]
        g["person"] = {"id": p["id"], "name": p["name"]}

    def only_person(self, pid):
        """Search for one saved person: replaces what was chosen before."""
        with self.lock:
            g = self._new_group("with")
            self._fill(g, pid)
            self.groups = [g]

    def groups_public(self):
        with self.lock:
            return [{"id": g["id"], "mode": g["mode"], "person": g["person"],
                     "refs": [{"id": r["id"], "name": r["name"]} for r in g["refs"]]} for g in self.groups]

    def find_ref(self, ref_id):
        with self.lock:
            return next((r for g in self.groups for r in g["refs"] if r["id"] == ref_id), None)

    def delete_ref(self, ref_id):
        with self.lock:
            for g in self.groups:
                g["refs"] = [r for r in g["refs"] if r["id"] != ref_id]
                if not g["refs"]:
                    g["person"] = None

    def add_ref(self, src, name, gid=None):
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
        ref = {"id": secrets.token_hex(4), "name": name, "feat": embs[i], "face_jpg": face_jpeg(im, boxes[i]), "rid": None}
        try:
            ref["rid"] = self.recent.remember(name, ref["feat"], ref["face_jpg"])
        except Exception:
            pass                                       # "recent" is a convenience; never block adding a face
        with self.lock:
            g = self.group(gid)
            same = next((r for r in g["refs"] if ref["rid"] and r["rid"] == ref["rid"]), None)
            if same:
                return same                            # same photo twice
            g["refs"].append(ref)
        return ref

    def use_recent(self, rid, gid=None):
        with self.lock:
            if any(r["rid"] == rid for r in self.group(gid)["refs"]):
                return
        name, feat, face_jpg = self.recent.get(rid)
        with self.lock:
            self.group(gid)["refs"].append({"id": secrets.token_hex(4), "name": name, "feat": feat,
                                            "face_jpg": face_jpg, "rid": rid})

    def recent_public(self, gid=None):
        with self.lock:
            used = {r["rid"] for r in self.group(gid)["refs"]}
        return [dict(x, used=x["id"] in used) for x in self.recent.list()]

    # ---------------------------------------------------------- saved people
    def people_public(self):
        return [{"id": p["id"], "name": p["name"], "samples": p["samples"]} for p in self.people.list()]

    def save_person(self, name, gid=None, cid=None):
        """Save the faces of a search group, or of a person found automatically."""
        if cid:
            c = self.cluster(cid)
            pid, known = self.people.save(name, self._samples(c, 8))
            with self.lock:
                c["person"] = pid
                self._recognise()
            return pid, known
        with self.lock:
            g = self.group(gid)
            samples = [(r["feat"], r["face_jpg"]) for r in g["refs"]]
        pid, known = self.people.save(name, samples)
        with self.lock:
            g["person"] = {"id": pid, "name": self.people.get(pid)["name"]}
        return pid, known

    def _samples(self, c, n):
        out = []
        for path, box, feat in self._best_faces(c, n):
            try:
                out.append((feat, face_jpeg(E.open_image(path, E.MAX_SIDE), box)))
            except Exception:
                continue
        if not out:
            raise ApiError(400, "The photos of this person could not be read.")
        return out

    def forget_person(self, pid):
        self.people.delete(pid)
        self.answers.forget_person(pid)
        with self.lock:
            self.undo = None

    # ---------------------------------------------------------- privacy
    def privacy(self):
        """What is stored on this computer, for the Privacy page."""
        size, n = 0, 0
        with self.lock:
            read = list(self.read)
        for f in read:
            try:
                size += os.path.getsize(os.path.join(f, E.CACHE_NAME))
                n += 1
            except OSError:
                pass
        people = self.people.list()
        lib = self.library.snapshot()
        return {"recent": len(self.recent.list()), "people": len(people), "faces": sum(len(p["samples"]) for p in people),
                "answers": len(self.answers.list()), "folders": n, "size": size,
                "library": len(lib["items"]), "categories": len(lib["categories"])}

    def erase_faces(self):
        """Delete all face data for good: recent faces, saved people, answers, and what was read in the photos.
        Photos, favorites, categories and settings stay. Returns the places where some may be left."""
        self.event.stop()                              # and forgets the guests
        with self.lock:
            if self.busy:
                raise ApiError(409, "Wait for the current search to finish, or stop it.")
            self.watch.on = False                      # or it would read all the photos again
            self.watch.stop.set()
            self._save_settings()
            read = list(self.read)
        away = [f for f in read if not os.path.isdir(f)]              # a USB disk, a folder that was moved...
        files = [p for f in read for p in E.find_caches(f)]
        with self.index_lock, self.lock:               # the watcher has finished saving
            if self.busy:
                raise ApiError(409, "Wait for the current search to finish, or stop it.")
            left = self.recent.erase() + self.people.erase()
            with self.answers.lock:
                self.answers.items = None              # its file was in the folder of the people
            self.library.forget_faces()
            for p in dict.fromkeys(files + [os.path.join(f, E.CACHE_NAME) for f in read]):
                try:
                    os.remove(p)
                except FileNotFoundError:
                    pass
                except OSError:
                    left.append(p)
            self.groups, self.cleared = [self._new_group("with")], None
            self.clusters, self.doubts, self.joined, self.skipped, self.undo = [], [], {}, set(), None
            self.dups = []
            self.items.clear()
            self.thumbs.clear()
            self.watch.known.clear()
            self.watch.loaded.clear()
            for job in self.jobs.values():
                version = job["version"] + 1
                job.clear()
                job.update(phase="idle", version=version)
            self.read = list(dict.fromkeys(self.folders + away + [f for f in read if any(p.startswith(f) for p in left)]))
            self.clean_window = True
            self._save_settings()
            return {"left": list(dict.fromkeys(away + [os.path.dirname(p) for p in left]))}

    def report(self):
        """Text for "Report a problem". No name, photo or folder."""
        with self.lock:
            on = [k for k, v in self.options().items() if v and k != "welcomed"]
            facts = [("Language", self.lang), ("Folders chosen", len(self.folders)), ("Turned on", ", ".join(on) or "nothing")]
            for kind, job in self.jobs.items():
                if job["phase"] != "idle":
                    facts.append((f"Last job ({kind})", f"{job['phase']}, {job.get('total', 0)} files"))
        return report.text(app_version(), facts, self.problems.list())

    # ---------------------------------------------------------- jobs (search / people / duplicates)
    def _start(self, kind, work):
        """Run one job at a time in the background. Called with the lock held."""
        if self.scan_thread and self.scan_thread.is_alive():
            raise ApiError(409, "A search is already running.")
        folders = [d for d in self.folders if os.path.isdir(d)]
        if not folders:
            raise ApiError(400, "Choose a folder to search.")
        self.stop_flag.clear()
        self.busy = kind
        self.watch.stop.set()                          # reading in the background waits
        job = self.jobs[kind]
        version = job["version"] + 1
        job.clear()
        job.update(phase="listing", total=0, todo=0, processed=0, rate=0, eta=0, cached=0, stopped=False, version=version)

        def run():
            try:
                with self.index_lock:
                    work(job, folders)
                with self.lock:
                    job.update(phase="done", stopped=self.stop_flag.is_set(), eta=0)
            except Exception as e:
                self.problems.add(kind, e)
                with self.lock:
                    job.update(phase="error", error=str(e))
            finally:
                with self.lock:
                    job["version"] += 1
                    self.busy = None
                self.watch.wake.set()

        self.scan_thread = threading.Thread(target=run, daemon=True)
        self.scan_thread.start()

    def _index(self, job, folders, videos, on_entry, stop=None, workers=E.WORKERS, low=False):
        """Analyse every photo/video of the folders (known ones come from the cache) and call
        on_entry(root folder, path, Entry) for each."""
        stop = stop or self.stop_flag
        seen, todo, caches, total = set(), [], {}, 0
        for folder in folders:
            old = E.load_cache(folder)
            new = caches[folder] = {}
            for p in E.list_images(folder, self.recursive, videos):
                if stop.is_set():
                    return
                norm = os.path.normcase(p)
                if norm in seen:                       # a chosen folder inside another one
                    continue
                seen.add(norm)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                total += 1
                key, sig = os.path.relpath(p, folder), (st.st_size, int(st.st_mtime))
                e = old.get(key)
                same = e is not None and tuple(e.sig) == sig
                if same and e.full:
                    new[key] = e
                    on_entry(folder, p, e)
                else:
                    todo.append((folder, key, p, sig, e if same else None))
            caches[folder] = {**{k: e for k, e in old.items() if k not in new}, **new}
        todo.sort(key=lambda x: E.is_video(x[2]))      # photos first, videos take longer
        with self.lock:
            job.update(phase="scanning", total=total, todo=len(todo), cached=total - len(todo))
        if not todo:
            return
        start = saved = time.time()
        touched = set()
        ex = ThreadPoolExecutor(workers, initializer=E.low_priority if low else None)
        futs = {ex.submit(E.analyze, p, old, stop): (folder, key, p, sig) for folder, key, p, sig, old in todo}
        try:
            for i, fut in enumerate(as_completed(futs), 1):
                folder, key, p, sig = futs[fut]
                e = fut.result()
                if e is not None:
                    e.sig = sig
                    caches[folder][key] = e
                    touched.add(folder)
                    on_entry(folder, p, e)
                rate = i / max(time.time() - start, 1e-6)
                with self.lock:
                    job.update(processed=i, rate=round(rate, 1), eta=round((len(todo) - i) / rate))
                if time.time() - saved > 45:           # don't lose much if the PC is turned off
                    for f in touched:
                        E.save_cache(f, caches[f])
                    touched.clear()
                    saved = time.time()
                if stop.is_set():
                    break
        finally:
            ex.shutdown(wait=True, cancel_futures=True)
            for f in touched:
                known = caches[f]
                if not stop.is_set():        # forget files that no longer exist
                    known = {k: e for k, e in known.items() if os.path.exists(os.path.join(f, k))}
                E.save_cache(f, known)

    def start_search(self, options):
        with self.lock:
            if any(not g["refs"] for g in self.groups):
                raise ApiError(400, "Add a photo of the face first." if len(self.groups) == 1
                               else "Add a photo for each person first.")
            wanted = [np.stack([r["feat"] for r in g["refs"]]) for g in self.groups if g["mode"] == "with"]
            unwanted = [np.stack([r["feat"] for r in g["refs"]]) for g in self.groups if g["mode"] == "without"]
            rejected = [self.answers.rejected(g["person"]["id"]) if g["person"] else None
                        for g in self.groups if g["mode"] == "with"]
            if not self.busy:
                self.set_options(options)
            many = len(self.folders) > 1

            def found(folder, path, entry):
                m = A.match(entry, wanted, unwanted, rejected)
                if m and m["score"] >= MIN_SCORE:
                    self._add_result(folder, path, entry, m, many)

            def work(job, folders):
                self._index(job, folders, self.videos, found)

            self._start("search", work)
            self.items.clear()

    def _id_for(self, path):
        pid = self.path_ids.get(path)
        if pid is None:
            pid = self.path_ids[path] = self.next_id
            self.paths[pid] = path
            self.next_id += 1
        return pid

    def _photo(self, path, entry=None, box=None):
        """What the UI needs to show a photo. Called with the lock held."""
        self.known_dirs.add(os.path.dirname(path))
        out = {"id": self._id_for(path), "key": lib_key(path), "name": os.path.basename(path),
               "folder": os.path.dirname(path), "box": box or [0.25, 0.25, 0.5, 0.5], "exists": True,
               "video": E.is_video(path)}
        if entry is not None:
            out.update(taken=entry.taken, w=entry.w, h=entry.h, size=entry.sig[0] if entry.sig else 0,
                       dur=entry.dur)
        return out

    def _add_result(self, folder, path, entry, m, many):
        with self.lock:
            it = self._photo(path, entry, m["boxes"][0])
            rel = os.path.dirname(os.path.relpath(path, folder)).replace("\\", "/")
            if many:                                   # several folders: say which one
                root = os.path.basename(folder.rstrip("\\/")) or folder
                rel = f"{root}/{rel}" if rel else root
            it.update(folder=rel, score=round(m["score"], 4), avoid=round(m["avoid"], 4), boxes=m["boxes"],
                      faces=0 if it["video"] else int(len(entry.embs)))
            if it["video"]:
                it.update(t=m["t"], hits=m["hits"])
            self.items[it["id"]] = it
            self.jobs["search"]["version"] += 1

    def status(self):
        with self.lock:
            return {**self.jobs["search"], "busy": self.busy, "update": self.updates.public(),
                    "watch": self.watch.public(), "event": self.event.on and self.event.online,
                    "people": dict(self.jobs["people"]), "dups": dict(self.jobs["dups"])}

    def results(self):
        with self.lock:
            items = sorted(self.items.values(), key=lambda it: -it["score"])
            return {"version": self.jobs["search"]["version"], "items": items}

    # ---------------------------------------------------------- people found automatically
    def start_people(self):
        def work(job, folders):
            embs, faces = [], []

            def add(folder, path, e):
                for i in np.nonzero(e.boxes[:, 2] >= A.MIN_FACE)[0] if len(e.embs) else ():
                    embs.append(e.embs[i])
                    faces.append((path, e.boxes[i]))

            self._index(job, folders, False, add)
            with self.lock:
                job.update(phase="grouping", progress=0)
            m = np.stack(embs) if embs else E.EMPTY_EMB
            # after a Stop, the photos read so far are still grouped
            groups = A.cluster(m, None, lambda f: job.update(progress=round(f * 0.9, 3)))
            alone = np.ones(len(m), bool)
            for g in groups:
                alone[g] = False
            alone = sorted(np.nonzero(alone)[0].tolist(), key=lambda i: -float(faces[i][1][2]))[:MAX_SINGLES]
            out = [self._new_cluster([(faces[i][0], [round(float(v), 4) for v in faces[i][1]], m[i]) for i in g])
                   for g in groups + [[i] for i in alone]]
            if out:
                self._apply_answers(out)
            doubts = A.doubts(np.stack([c["center"] for c in out]), [len(c["faces"]) for c in out]) if out else []
            with self.lock:
                self.clusters = out
                self.doubts = [(s, out[i]["id"], out[j]["id"]) for s, i, j in doubts]
                self.joined, self.skipped, self.undo = {}, set(), None
                self._recognise()

        with self.lock:
            self._start("people", work)

    @staticmethod
    def _new_cluster(faces):
        c = {"id": secrets.token_hex(4), "faces": faces, "person": None}
        FaceSearchApp._measure(c)
        return c

    @staticmethod
    def _measure(c):
        m = np.stack([f[2] for f in c["faces"]]).sum(axis=0)
        c["center"] = m / (np.linalg.norm(m) + 1e-9)
        c["n"] = len({f[0] for f in c["faces"]})

    def _join(self, clusters, a, b):
        """Put group b into group a."""
        a["faces"] = a["faces"] + b["faces"]
        a["person"] = a["person"] or b["person"]
        self._measure(a)
        clusters.remove(b)
        self.joined[b["id"]] = a["id"]

    def _apply_answers(self, clusters):
        """The user said earlier that two groups are the same person: join them again."""
        for x in self.answers.list():
            if x["same"]:
                m = np.stack([c["center"] for c in clusters])
                sa, sb = m @ x["a"], m @ x["b"]
                i, j = int(np.argmax(sa)), int(np.argmax(sb))
                if i != j and sa[i] >= SAME_GROUP and sb[j] >= SAME_GROUP:
                    self._join(clusters, clusters[i], clusters[j])

    def _recognise(self):
        """Give the names of saved people to the groups, one group per person. Called with the lock held."""
        saved = {p["id"]: np.stack([self.people.feats[s] for s in p["samples"]]) for p in self.people.list()}
        for c in self.clusters:
            if c["person"] not in saved:
                c["person"] = None
        free = [c for c in self.clusters if not c["person"]]
        if saved and free:
            ids, m = list(saved), np.stack([c["center"] for c in free])
            s = np.stack([A.likeness(m, saved[pid]) for pid in ids])
            for k, pid in enumerate(ids):
                no = self.answers.rejected(pid)
                if no is not None:
                    s[k, (m @ no.T).max(axis=1) >= SAME_GROUP] = 0
            for c, k, v in zip(free, s.argmax(axis=0), s.max(axis=0)):
                if v >= KNOWN:
                    c["person"] = ids[k]
        first = {}
        for c in sorted((c for c in self.clusters if c["person"]), key=lambda c: -len(c["faces"])):
            if c["person"] in first:
                self._join(self.clusters, first[c["person"]], c)
            else:
                first[c["person"]] = c
        self.clusters.sort(key=lambda c: -len(c["faces"]))

    # ---------------------------------------------------------- "Is this the same person?"
    def _questions(self):
        """[(value, group or None, group, person id or None)], the most useful first. With the lock held."""
        by_id, answers = {c["id"]: c for c in self.clusters}, self.answers.list()
        no_pairs = [x for x in answers if not x["same"] and not x["person"]]
        rejected, out = {}, {}

        def refused(pid, c):
            if pid not in rejected:
                rejected[pid] = self.answers.rejected(pid)
            no = rejected[pid]
            return no is not None and float((no @ c["center"]).max()) >= SAME_GROUP

        def add(score, a, b, pid):
            key = ("p:" + pid if pid else a["id"], b["id"])
            if key in out or frozenset(key) in self.skipped:
                return
            small = min(a["n"] if a else 9, b["n"])
            out[key] = (score + 0.02 * min(4.0, float(np.log2(small))), a, b, pid)

        for score, i, j in self.doubts:
            while i in self.joined:
                i = self.joined[i]
            while j in self.joined:
                j = self.joined[j]
            a, b = by_id.get(i), by_id.get(j)
            if a is None or b is None or a is b or (a["person"] and b["person"]):
                continue
            if b["person"]:
                a, b = b, a
            if a["person"]:
                if not refused(a["person"], b):
                    add(score, a, b, a["person"])
            elif not any((x["a"] @ a["center"] >= SAME_GROUP and x["b"] @ b["center"] >= SAME_GROUP)
                         or (x["a"] @ b["center"] >= SAME_GROUP and x["b"] @ a["center"] >= SAME_GROUP) for x in no_pairs):
                add(score, a, b, None)
        free = [c for c in self.clusters if not c["person"]]
        if free:                                       # saved people compared with everyone still unknown
            m = np.stack([c["center"] for c in free])
            mine = {c["person"]: c for c in self.clusters if c["person"]}
            for p in self.people.list():
                s = A.likeness(m, np.stack([self.people.feats[x] for x in p["samples"]]))
                for i in np.nonzero(s >= A.ASK)[0]:
                    if not refused(p["id"], free[i]):
                        add(float(s[i]), mine.get(p["id"]), free[i], p["id"])
        return sorted(out.values(), key=lambda q: -q[0])

    def questions_public(self, most=12):
        def side(c):
            return {"count": c["n"], "faces": [{"id": self._id_for(p), "box": b} for p, b, _ in self._best_faces(c, 3)]}

        with self.lock:
            if self.busy == "people":
                return {"items": [], "total": 0, "undo": False}
            qs, out = self._questions(), []
            for _, a, b, pid in qs[:most]:
                who = None
                if pid:
                    p = self.people.get(pid)
                    who = {"id": pid, "name": p["name"], "samples": p["samples"][:3]}
                out.append({"a": "p:" + pid if pid else a["id"], "b": b["id"], "person": who,
                            "left": None if who else side(a), "right": side(b)})
            return {"items": out, "total": len(qs), "undo": self.undo is not None}

    def answer(self, a, b, said):
        """said: "yes", "no" or "skip"."""
        if said not in ("yes", "no", "skip"):
            raise ApiError(400, "Bad request.")
        pid = a[2:] if a.startswith("p:") else None
        c = self.cluster(b)
        other = None if pid else self.cluster(a)
        if pid:
            person = self.people.get(pid)
        if other is c:
            raise ApiError(400, "Bad request.")
        new = self._samples(c, 4) if pid and said == "yes" else []     # reads the photos: before taking the lock
        with self.lock:
            if self.busy == "people":
                raise ApiError(409, "A search is already running.")
            undo = {"clusters": [dict(x) for x in self.clusters], "joined": dict(self.joined),
                    "skipped": set(self.skipped), "item": None, "pid": None, "sids": []}
            if said == "skip":
                self.skipped.add(frozenset((a, b)))
            elif said == "no":
                undo["item"] = self.answers.add(c["center"] if pid else other["center"], c["center"], False, pid or "")
            elif pid:
                before = set(person["samples"])
                self.people.save(person["name"], new)
                undo.update(pid=pid, sids=[s for s in person["samples"] if s not in before])
                c["person"] = pid
                for g in self.groups:                  # also in the search that is being prepared
                    if g["person"] and g["person"]["id"] == pid:
                        g["refs"] += [{"id": secrets.token_hex(4), "name": person["name"], "feat": feat, "face_jpg": jpg,
                                       "rid": None, "sid": sid}
                                      for sid, feat, jpg in self.people.samples(pid) if sid in undo["sids"]]
            else:
                undo["item"] = self.answers.add(other["center"], c["center"], True)
                self._join(self.clusters, other, c)
            self._recognise()
            self.undo = undo

    def undo_answer(self):
        with self.lock:
            u, self.undo = self.undo, None
            if not u or self.busy == "people":
                return
            self.clusters, self.joined, self.skipped = u["clusters"], u["joined"], u["skipped"]
            if u["item"]:
                self.answers.remove(u["item"])
            if u["sids"]:
                self.people.take_back(u["pid"], u["sids"])
                for g in self.groups:
                    g["refs"] = [r for r in g["refs"] if r.get("sid") not in u["sids"]]

    def cluster(self, cid):
        with self.lock:
            c = next((c for c in self.clusters if c["id"] == cid), None)
        if not c:
            raise ApiError(404, "This group no longer exists. Search for people again.")
        return c

    @staticmethod
    def _best_faces(c, n):
        """Big, typical faces, each from a different photo."""
        ranked = sorted(c["faces"], key=lambda f: -float(f[2] @ c["center"]) * min(1.0, (f[1][2] / 0.15)) ** 0.5)
        out, used = [], set()
        for f in ranked:
            if f[0] not in used:
                used.add(f[0])
                out.append(f)
            if len(out) == n:
                break
        return out

    def clusters_public(self):
        with self.lock:
            self._recognise()
            names = {p["id"]: p["name"] for p in self.people.list()}
            return [{"id": c["id"], "count": c["n"],
                     "person": {"id": c["person"], "name": names[c["person"]]} if c["person"] else None,
                     "faces": [{"id": self._id_for(p), "box": b} for p, b, _ in self._best_faces(c, 4)]}
                    for c in self.clusters if c["n"] > 1]      # seen in one photo only: not worth a group

    def cluster_photos(self, cid):
        c = self.cluster(cid)
        with self.lock:
            seen = {}
            for path, box, _ in c["faces"]:
                seen.setdefault(path, box)
            photos = [dict(self._photo(p, None, b), taken=E.name_date(p) or int(_mtime(p))) for p, b in seen.items()]
        return sorted(photos, key=lambda x: -x["taken"])

    def hide_cluster(self, cid):
        with self.lock:
            self.clusters = [c for c in self.clusters if c["id"] != cid]
            self.undo = None

    # ---------------------------------------------------------- duplicates
    def start_dups(self):
        def work(job, folders):
            files = []
            self._index(job, folders, self.videos, lambda folder, path, e: files.append((path, e)))
            if self.stop_flag.is_set():
                return
            with self.lock:
                job.update(phase="grouping", progress=0)
            groups = A.duplicates(files, self.stop_flag, lambda f: job.update(progress=round(f, 3)))
            with self.lock:
                self.dups = [{"kind": kind, "photos": [self._photo(*files[i]) for i in g]} for kind, g in groups]

        with self.lock:
            self._start("dups", work)
            self.dups = []

    def dups_public(self):
        with self.lock:
            return [{"kind": g["kind"], "photos": g["photos"]} for g in self.dups]

    # ---------------------------------------------------------- images
    def image(self, pid, size, at=None):
        key = (pid, size, at)
        with self.lock:
            if key in self.thumbs:
                self.thumbs.move_to_end(key)
                return self.thumbs[key]
            path = self.paths.get(pid)
        if not path:
            raise ApiError(404, "Unknown photo.")
        side, q = (360, 80) if size == "thumb" else (2400, 90)
        try:
            im = E.open_any(path, side, 1.0 if at is None else at)
        except Exception:
            raise ApiError(404, "Photo could not be read.")
        return self._keep(key, im, q, size == "thumb")

    def crop(self, pid, box):
        """A face cut out of a photo."""
        key = (pid, "crop", tuple(box))
        with self.lock:
            if key in self.thumbs:
                self.thumbs.move_to_end(key)
                return self.thumbs[key]
            path = self.paths.get(pid)
        try:
            im = E.face_crop(E.open_image(path, 1000), box, 200)
        except Exception:
            raise ApiError(404, "Photo could not be read.")
        return self._keep(key, im, 88, True)

    def _keep(self, key, im, quality, cache):
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=quality)
        data = buf.getvalue()
        if cache:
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
            dead = set(deleted)
            for i in deleted:
                self.items.pop(i, None)
            for k in [k for k in self.thumbs if k[0] in dead]:
                del self.thumbs[k]
            self.dups = [dict(g, photos=[p for p in g["photos"] if p["id"] not in dead]) for g in self.dups]
            self.dups = [g for g in self.dups if len(g["photos"]) > 1]
            for c in self.clusters:
                left = [f for f in c["faces"] if f[0] not in gone]
                if left and len(left) < len(c["faces"]):
                    c["faces"] = left
                    self._measure(c)
                c["faces"] = left
            self.clusters = [c for c in self.clusters if c["faces"]]
            self.undo = None
            self.jobs["search"]["version"] += 1
        return {"deleted": deleted, "failed": [i for i, p in pairs if p not in gone]}

    # ---------------------------------------------------------- favorites & categories
    def lib_entries(self, ids):
        """Photo ids -> [(path, face box, video moment)] for the library."""
        with self.lock:
            return [(self.paths[i], self.items.get(i, {}).get("box"), self.items.get(i, {}).get("t"))
                    for i in ids if i in self.paths]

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
                            "exists": os.path.isfile(path), "video": E.is_video(path), "t": it.get("t")}
        cats = [{"id": c["id"], "name": c["name"], "created": c.get("created", 0), "keys": c["keys"]}
                for c in d["categories"]]
        return {"items": items, "favorites": d["favorites"], "categories": cats}

    def copy(self, ids, target):
        paths = [p for _, p in self.paths_for(ids)]
        if not paths:
            raise ApiError(400, "Nothing to copy.")
        if target == "matched":
            if not self.folders:
                raise ApiError(400, "Choose a folder to search.")
            dest = E.make_matched_dir(self.folders[0])
        else:
            dest = self.ask_dialog("folder", title="copy")
            if not dest:
                return {"cancelled": True}
        n = E.copy_files(paths, dest)
        with self.lock:
            self.known_dirs.add(os.path.normpath(dest))
        return {"dest": os.path.normpath(dest), "count": n}

    def export(self, keys, fmt, name):
        """Save favorites / a category as a ZIP or a PDF."""
        d = self.library.snapshot()
        paths = [d["items"][k]["path"] for k in keys if k in d["items"]]
        paths = [p for p in paths if os.path.isfile(p)]
        if fmt not in ("zip", "pdf"):
            raise ApiError(400, "Bad request.")
        if fmt == "pdf":
            paths = [p for p in paths if not E.is_video(p)]
        if not paths:
            raise ApiError(400, "Nothing to export.")
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f\s]+', " ", name or "").strip(" .")[:60] or "album"
        if self.dialogs_available:
            target = self.ask_dialog("save", title="export", name=f"{name}.{fmt}", ext="." + fmt)
            if not target:
                return {"cancelled": True}
        else:                                          # no file dialogs: use Downloads, never overwrite
            base = os.path.join(os.path.expanduser("~"), "Downloads")
            base = base if os.path.isdir(base) else os.path.expanduser("~")
            target, k = os.path.join(base, f"{name}.{fmt}"), 1
            while os.path.exists(target):
                target, k = os.path.join(base, f"{name} ({k}).{fmt}"), k + 1
        tmp = target + ".part"
        try:
            n = (A.export_zip if fmt == "zip" else A.export_pdf)(paths, tmp)
            if not n:
                raise ApiError(400, "Nothing to export.")
            os.replace(tmp, target)
        except OSError:
            raise ApiError(400, "The file could not be saved there.")
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        with self.lock:
            self.known_dirs.add(os.path.normpath(os.path.dirname(target)))
        return {"dest": os.path.normpath(target), "dir": os.path.normpath(os.path.dirname(target)),
                "count": n, "skipped": len(keys) - n}

    # ---------------------------------------------------------- native dialogs
    def ask_dialog(self, kind, **kw):
        if not self.dialogs_available:
            raise ApiError(501, "File dialogs are not available here. Type or paste the folder path instead.")
        kw["title"] = DIALOG_TITLES[kw["title"]].get(self.lang, DIALOG_TITLES[kw["title"]]["en"])
        done = threading.Event()
        box = {}
        self.dialogs.put((kind, kw, box, done))
        done.wait()
        return box.get("result")


def face_jpeg(im, box):
    buf = io.BytesIO()
    E.face_crop(im, box, 200).save(buf, "JPEG", quality=88)
    return buf.getvalue()


def _mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0


# =================================================================== HTTP
def make_handler(app, token, port):
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Handler(BaseHTTPRequestHandler):
        server_version = "Lqani"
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
            app.bye = app.last_seen if path == "/api/bye" else None
            if self.headers.get("X-Lang"):
                app.lang = self.headers["X-Lang"]
            try:
                self._api(method, path, q)
            except ConnectionError:                    # the window stopped listening (e.g. skipped a video)
                self.close_connection = True
            except ApiError as e:
                self._json({"error": str(e)}, e.status)
            except Exception as e:
                app.problems.add("/".join(x if x.isalpha() else "…" for x in path.split("/")[2:]), e)      # without the ids
                self._json({"error": f"Unexpected error: {e}"}, 500)

        def _media(self, path):
            """Stream a video, with "Range" support so the player can jump around."""
            size = os.path.getsize(path)
            start, end, status = 0, size - 1, 200
            m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range") or "")
            if m and (m[1] or m[2]):
                status = 206
                if m[1]:
                    start = int(m[1])
                    end = min(int(m[2]), size - 1) if m[2] else size - 1
                else:
                    start = max(0, size - int(m[2]))
                if start > end:
                    return self._send(416, b"", "text/plain", {"Content-Range": f"bytes */{size}"})
            self.send_response(status)
            self.send_header("Content-Type", MEDIA_MIME.get(os.path.splitext(path)[1].lower(), "application/octet-stream"))
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("X-Content-Type-Options", "nosniff")
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if self.command == "HEAD":
                return
            left = end - start + 1
            with open(path, "rb") as f:
                f.seek(start)
                while left > 0:
                    chunk = f.read(min(1 << 18, left))
                    if not chunk:
                        self.close_connection = True
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
                    app.last_seen = time.time()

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
            gid = q.get("g", [""])[0]                       # person (search group) the request is about

            if route == ("GET", "state"):
                return self._json({"groups": app.groups_public(), "folders": app.folders, "recursive": app.recursive,
                                   "videos": app.videos, "heic": E.HEIC, "saved": app.people_public(), "trashName": E.TRASH_NAME, "dialogs": app.dialogs_available,
                                   "platform": sys.platform, "appVersion": app_version(), "welcomed": app.welcomed,
                                   **app.status()})
            # --- privacy, report a problem
            if route == ("GET", "privacy"):
                return self._json(app.privacy())
            if route == ("POST", "privacy") and parts[1:] == ["erase"]:
                out = json.dumps(app.erase_faces()).encode()       # the window also forgets the pictures it kept
                return self._send(200, out, "application/json", {"Cache-Control": "no-store", "Clear-Site-Data": '"cache"'})
            if route == ("POST", "privacy") and parts[1:] == ["open"]:
                os.makedirs(app_data_dir(), exist_ok=True)
                E.open_with_system(app_data_dir())
                return self._json({"ok": True})
            if route == ("GET", "report"):
                return self._json({"text": app.report()})
            if route == ("POST", "report"):                        # an error of the interface
                b = self._json_body()
                app.problems.add_window(b.get("message", ""), b.get("stack", ""))
                return self._json({"ok": True})
            if route in (("POST", "ping"), ("POST", "bye")):
                return self._json({"ok": True})

            # --- event: photos for the guests
            if parts[0] == "event":
                if method == "GET" and len(parts) > 1:
                    try:
                        if parts[1:] == ["results"]:
                            return self._json(app.event.results())
                        if len(parts) == 3 and parts[1] in ("photo", "face") and parts[2].isascii() and parts[2].isdigit():
                            full = q.get("size", [""])[0] == "full"
                            data = (app.event.face_of(int(parts[2])) if parts[1] == "face"
                                    else app.event.own_picture(int(parts[2]), "full" if full else "thumb"))
                            return self._send(200, data, "image/jpeg", {"Cache-Control": "no-store"})
                    except events.Refused:
                        pass
                    raise ApiError(404, "Unknown photo.")
                if method == "POST":
                    if parts[1:] == ["start"]:
                        app.start_event(self._json_body())
                    elif parts[1:] == ["stop"]:
                        app.event.stop()
                    elif parts[1:] == ["renew"]:
                        app.event.renew()
                    elif parts[1:] == ["tune"]:
                        b = self._json_body()
                        try:
                            app.event.tune(b.get("match"), b.get("face"))
                        except ValueError as e:
                            raise ApiError(400, str(e))
                    elif parts[1:] == ["folder"]:
                        return self._json({"folder": app.ask_dialog("folder", title="folder")})
                    else:
                        raise ApiError(404, "Unknown request.")
                return self._json(app.event.public())

            # --- reference faces
            if parts[0] == "refs":
                if method == "GET" and len(parts) == 3 and parts[2] == "face":
                    ref = app.find_ref(parts[1])
                    if not ref:
                        raise ApiError(404, "Unknown face.")
                    return self._send(200, ref["face_jpg"], "image/jpeg", {"Cache-Control": "max-age=86400"})
                if method == "POST" and parts[1:] == ["pick"]:
                    files = app.ask_dialog("files", title="refs") or []
                    return self._json(self._add_refs([(f, os.path.basename(f)) for f in files], gid))
                if method == "POST" and parts[1:] == ["upload"]:
                    name = unquote(self.headers.get("X-Filename") or "photo")
                    data = self._body()
                    if len(data) > 60_000_000:
                        raise ApiError(413, "Photo too large.")
                    return self._json(self._add_refs([(io.BytesIO(data), name)], gid))
                if method == "POST" and len(parts) == 3 and parts[2] == "delete":
                    app.delete_ref(parts[1])
                    return self._json({"groups": app.groups_public()})

            # --- people of the search (with / without)
            if method == "POST" and parts[0] == "groups":
                b = self._json_body()
                if len(parts) == 1:
                    app.add_group(b.get("mode"))
                elif parts[1:] == ["clear"]:
                    app.clear_groups()
                elif parts[1:] == ["restore"]:
                    app.restore_groups()
                elif len(parts) == 3:
                    app.edit_group(parts[1], parts[2], b)
                else:
                    raise ApiError(404, "Unknown request.")
                return self._json({"groups": app.groups_public()})

            # --- saved people, and people found automatically
            if parts[0] == "people":
                if method == "GET":
                    if len(parts) == 1:
                        return self._json({"saved": app.people_public(), "found": app.clusters_public(),
                                           "questions": app.questions_public()})
                    if len(parts) == 3 and parts[1] == "face":
                        try:
                            data = app.people.face(parts[2])
                        except OSError:
                            raise ApiError(404, "Unknown face.")
                        return self._send(200, data, "image/jpeg", {"Cache-Control": "private, max-age=86400"})
                    if len(parts) == 3 and parts[1] == "found":
                        return self._json({"photos": app.cluster_photos(parts[2])})
                    raise ApiError(404, "Unknown request.")
                b = self._json_body()
                out = {}
                if len(parts) == 1:
                    out["id"], out["merged"] = app.save_person(b.get("name"), b.get("group"), b.get("found"))
                elif parts[1:] == ["scan"]:
                    app.start_people()
                    return self._json(app.status())
                elif parts[1:] == ["answer"]:
                    app.answer(str(b.get("a")), str(b.get("b")), b.get("said"))
                elif parts[1:] == ["undo"]:
                    app.undo_answer()
                elif len(parts) == 4 and parts[1] == "found" and parts[3] == "hide":
                    app.hide_cluster(parts[2])
                elif len(parts) == 3 and parts[2] == "rename":
                    app.people.rename(parts[1], b.get("name"))
                elif len(parts) == 3 and parts[2] == "delete":
                    app.forget_person(parts[1])
                elif len(parts) == 3 and parts[2] == "forget":
                    app.people.delete_sample(parts[1], str(b.get("sample")))
                elif len(parts) == 3 and parts[2] == "use":
                    app.only_person(parts[1])
                else:
                    raise ApiError(404, "Unknown request.")
                return self._json({"saved": app.people_public(), "found": app.clusters_public(),
                                   "questions": app.questions_public(), "groups": app.groups_public(), **out})

            # --- duplicates
            if route == ("GET", "dups"):
                return self._json({"groups": app.dups_public()})
            if method == "POST" and parts == ["dups", "scan"]:
                app.start_dups()
                return self._json(app.status())

            # --- recent faces (used before, stored on this computer)
            if parts[0] == "recent":
                if method == "GET" and len(parts) == 1:
                    return self._json({"recent": app.recent_public(gid)})
                if method == "GET" and len(parts) == 3 and parts[2] == "face":
                    try:
                        data = app.recent.face(parts[1])
                    except OSError:
                        raise ApiError(404, "Unknown face.")
                    return self._send(200, data, "image/jpeg", {"Cache-Control": "private, max-age=86400"})
                if method == "POST" and len(parts) == 3 and parts[2] == "use":
                    app.use_recent(parts[1], gid)
                    return self._json({"groups": app.groups_public(), "recent": app.recent_public(gid)})
                if method == "POST" and len(parts) == 3 and parts[2] == "delete":
                    app.recent.forget(parts[1])
                    return self._json({"recent": app.recent_public(gid)})
                if method == "POST" and parts[1:] == ["clear"]:
                    app.recent.forget()
                    return self._json({"recent": app.recent_public(gid)})

            # --- favorites & categories
            if parts[0] == "library":
                if method == "GET" and len(parts) == 1:
                    return self._json(app.library_public())
                b = self._json_body() if method == "POST" else {}
                if method == "POST" and parts[1:] == ["export"]:
                    return self._json(app.export([str(k) for k in b.get("keys", [])], b.get("format"), b.get("name")))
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

            # --- folders
            if route == ("POST", "folders"):
                if parts[1:] == ["pick"]:
                    d = app.ask_dialog("folder", title="folder")
                    if d:
                        app.add_folder(d)
                elif parts[1:] == ["remove"]:
                    app.remove_folder(self._json_body().get("folder"))
                else:
                    d = (self._json_body().get("folder") or "").strip().strip('"')
                    if not os.path.isdir(d):
                        raise ApiError(400, "This folder does not exist.")
                    app.add_folder(d)
                return self._json({"folders": app.folders})
            if route == ("POST", "options"):
                app.set_options(self._json_body())
                return self._json(app.options())

            # --- new version available?
            if route == ("POST", "updates"):
                if parts[1:] == ["check"]:
                    try:
                        app.updates.check()
                    except (OSError, ValueError, AttributeError):
                        raise ApiError(502, "Couldn't check for a new version. Are you connected to the internet?")
                else:
                    app.updates.set_auto(self._json_body().get("auto") is True)
                return self._json(app.updates.public())

            # --- search
            if route == ("POST", "search"):
                if parts[1:] == ["stop"]:
                    app.stop_flag.set()
                    return self._json({"ok": True})
                app.start_search(self._json_body())
                return self._json(app.status())
            if route == ("GET", "status"):
                return self._json(app.status())
            if route == ("GET", "results"):
                return self._json(app.results())
            if route == ("GET", "image") and len(parts) == 2:
                size = q.get("size", ["thumb"])[0]
                at = q.get("at", [None])[0]
                data = app.image(int(parts[1]), "full" if size == "full" else "thumb", None if at is None else float(at))
                return self._send(200, data, "image/jpeg", {"Cache-Control": "private, max-age=3600"})
            if route == ("GET", "crop") and len(parts) == 2:
                box = [float(v) for v in q.get("b", [""])[0].split(",")]
                if len(box) != 4:
                    raise ApiError(400, "Bad request.")
                return self._send(200, app.crop(int(parts[1]), box), "image/jpeg", {"Cache-Control": "private, max-age=3600"})
            if route == ("GET", "media") and len(parts) == 2:
                pairs = app.paths_for([int(parts[1])])
                if not pairs or not E.is_video(pairs[0][1]) or not os.path.isfile(pairs[0][1]):
                    raise ApiError(404, "Unknown video.")
                return self._media(pairs[0][1])

            # --- actions
            if route == ("POST", "delete"):
                return self._json(app.delete([int(i) for i in self._json_body().get("ids", [])]))
            if route == ("POST", "copy"):
                b = self._json_body()
                return self._json(app.copy([int(i) for i in b.get("ids", [])], b.get("target", "matched")))
            if route == ("POST", "play"):                  # open a video in the PC's own player
                pairs = app.paths_for([int(self._json_body().get("id", 0))])
                if pairs and E.is_video(pairs[0][1]) and os.path.isfile(pairs[0][1]):
                    E.open_with_system(pairs[0][1])
                return self._json({"ok": True})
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

        def _add_refs(self, sources, gid):
            added, no_face = [], []
            for src, name in sources:
                (added if app.add_ref(src, name, gid) else no_face).append(name)
            return {"groups": app.groups_public(), "added": added, "noFace": no_face}

    return Handler


# =================================================================== window
def app_version():
    try:
        with open(os.path.join(E.APP_DIR, "VERSION"), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return "1.0.0"


def app_data_dir():
    # "FaceSearch" was the app's name before 1.6.1. The folder keeps it, so nobody loses their people or favorites.
    if E.IS_WIN:
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "FaceSearch")
    if E.IS_MAC:
        return os.path.expanduser("~/Library/Application Support/FaceSearch")
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "facesearch")


def problems_file():
    return os.path.join(app_data_dir(), "problems.json")


def clean_window_pictures(app):
    """After "Erase all face data": delete the pictures kept by the closed window. Tried again next time if it fails."""
    if not app.clean_window:
        return
    dirs = [os.path.join(app_data_dir(), "window", "Default", "Cache")]
    if E.IS_MAC:                                       # browsers keep them here instead on a Mac
        dirs.append(os.path.expanduser("~/Library/Caches/FaceSearch/window/Default/Cache"))
    for _ in range(10):                                # the browser may take a moment to let go of its files
        for d in dirs:
            shutil.rmtree(d, ignore_errors=True)
        if not any(os.path.exists(d) for d in dirs):
            app.clean_window = False
            app._save_settings()
            return
        time.sleep(0.2)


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
        for name in ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium"):
            for folder in ("/Applications", os.path.expanduser("~/Applications")):
                p = f"{folder}/{name}.app/Contents/MacOS/{name}"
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
    if E.IS_MAC:
        import mac_integration
        return mac_integration.dialog(kind, kw.get("title") or "", kw.get("name", ""), kw.get("ext", ""))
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
        if kind == "save":
            res = filedialog.asksaveasfilename(parent=root, title=kw.get("title"), initialfile=kw["name"],
                                               defaultextension=kw["ext"],
                                               filetypes=[(kw["ext"][1:].upper(), "*" + kw["ext"])])
            return os.path.normpath(res) if res else None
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
    ap.add_argument("--version", action="version", version="Lqani " + app_version())
    args = ap.parse_args()

    if E.IS_WIN:
        import win_integration
        if args.uninstall:
            win_integration.uninstall(E.APP_DIR)
            return
        # Start menu / Desktop shortcuts + Settings > Apps entry (portable folder only)
        threading.Thread(target=win_integration.ensure_installed, args=(E.APP_DIR,), daemon=True).start()

    if E.IS_MAC:
        import mac_integration
        if args.uninstall:
            mac_integration.uninstall(app_data_dir())
            print("Removed from your Applications folder. To remove the app itself, run:  brew uninstall lqani")
            return
        threading.Thread(target=mac_integration.ensure_installed, args=(E.APP_DIR, app_data_dir()), daemon=True).start()

    app = FaceSearchApp()
    app.updates.start_if_due()
    app.watch.start()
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
    # On a Mac, they are the system's own (mac_integration.py).
    root = None
    if not E.IS_MAC:
        try:
            import tkinter as tk
            root = tk.Tk()
            root.withdraw()
        except Exception:
            app.dialogs_available = False

    started = time.time()
    proc = None
    if args.no_window:
        print("Lqani is running at:", url, flush=True)
    else:
        clean_window_pictures(app)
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
            # A tab, or a Mac (closing the window doesn't quit the browser there): the page tells us.
            if app.bye and (proc is None or E.IS_MAC) and now - app.bye > BYE_SEC:
                break
            idle_since = app.last_seen or started
            if now - idle_since > IDLE_EXIT_SEC:
                break
    except KeyboardInterrupt:
        pass
    app.stop_flag.set()
    app.event.stop()
    app.watch.close()
    server.shutdown()
    if E.IS_MAC and proc is not None and proc.poll() is None:      # our own copy of the browser, now without a window
        proc.terminate()
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            pass
    if not args.no_window:
        clean_window_pictures(app)


if __name__ == "__main__":
    try:
        main()
    except Exception as crash:
        import traceback
        err = traceback.format_exc()
        report.Problems(problems_file(), app_version()).add("start", crash)
        for d in (app_data_dir() if E.IS_MAC else E.APP_DIR, os.environ.get("TEMP") or os.environ.get("TMPDIR") or E.APP_DIR):
            try:
                with open(os.path.join(d, "face_search_error.log"), "w", encoding="utf-8") as f:
                    f.write(err)
                break
            except OSError:
                pass
        if sys.stdout:
            print(err)
        try:
            if E.IS_MAC:
                import mac_integration
                mac_integration.show_error("Lqani - error", err[-1500:])
                sys.exit(1)
            import tkinter as tk
            from tkinter import messagebox
            r = tk.Tk()
            r.withdraw()
            messagebox.showerror("Lqani - error", err[-1500:])
        except Exception:
            pass
        sys.exit(1)
