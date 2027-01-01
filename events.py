"""
Event photos: guests scan a QR code, take a selfie, and see only the photos they are in.

A second small server, separate from the app's own one, answers the guests. It knows nothing about the rest
of the app: it can only show its page, compare one selfie, and send the photos matched to that guest.
It runs on this computer only (127.0.0.1). When the photographer chooses "online", Tailscale Funnel gives it a
public https address; the encryption ends on this computer.

What a guest can and can't do is described in docs/EVENT-SECURITY.md and checked by tests/test_events.py.
"""
import io
import json
import math
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections import OrderedDict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import numpy as np
from PIL import Image

import engine as E

PORT = 47831
# How alike a face and the selfie must be. The photographer can change it, between the last two numbers.
# Measure again before you change these numbers, in a big folder too: see docs/EVENT-SECURITY.md.
MATCH, MATCH_MIN, MATCH_MAX = 0.55, 0.45, 0.70
SMALL, HARDER = 0.04, 0.07      # faces under 4% of the photo's width, and faces of videos, are easier to confuse: ask for more
SURE = 0.58                     # such a big face is the guest. A face that looks like two of them is the guest too:
NEAR = 0.58                     # two photos of a party are more alike than a photo and a selfie...
NEAR_SELFIE, BELOW = 0.38, 0.17  # ...but the selfie must not disagree: at least 0.38, and at most 0.17 under the setting
FACES = (0, 0.04, 0.07, 0.12)   # the smallest face that counts, chosen by the photographer: part of the photo's width
MOMENTS, APART = 3, 5           # pictures taken from one video for a guest, and seconds between them
MIN_SELFIE_FACE = 0.15          # the face must fill this part of the selfie's width
OTHER_FACE = 0.35               # a second face this big (compared with the first) -> "one person only"
MAX_SELFIE = 1_500_000          # bytes. The page sends about 100 KB
MAX_PIXELS = 3_000_000          # the page sends 800 pixels at most
MAX_SCANS = 20                  # a JPEG made of thousands of layers would keep the computer busy for minutes
SELFIES_A_MINUTE = 600          # everyone together: at a party, all the phones may share one address
MAX_GUESTS = 5000               # sessions kept in memory
MAX_ROWS = 200                  # guests listed on the photographer's page, the last ones first
READ_SECS = 20                  # to receive a whole request, however slowly it comes
SEND_SECS = 180                 # then to compare the selfie or send the photo
IDLE = 45 * 60                  # a guest who stops looking is forgotten after this
MAX_CONNECTIONS = 150
LOOK_EVERY = 20                 # seconds between two looks for new photos...
LOOK_MAX = 60                   # ...or more in a big folder, up to this
HOURS = (4, 12, 24, 72, 168)
COOKIE = "__Host-lqani"
STATIC = {"/": ("index.html", "text/html; charset=utf-8"), "/guest.js": ("guest.js", "text/javascript; charset=utf-8"),
          "/guest.css": ("guest.css", "text/css; charset=utf-8"), "/icon.svg": ("icon.svg", "image/svg+xml")}
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob:; "
                               "connect-src 'self'; media-src 'self' blob:; base-uri 'none'; form-action 'none'; "
                               "frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin", "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(self), microphone=(), geolocation=()", "X-Robots-Tag": "noindex, nofollow",
    "Strict-Transport-Security": "max-age=86400", "Cache-Control": "no-store",
}


class Refused(Exception):
    """An answer for the guest: a short code that the page translates."""

    def __init__(self, status, code):
        super().__init__(code)
        self.status = status


class Guest:
    __slots__ = ("feat", "photos", "ids", "seen", "n", "came", "face", "table", "result")

    def __init__(self, feat, n):
        self.feat, self.seen = feat, time.time()
        self.n, self.came = n, self.seen    # "Guest 3", for the photographer
        self.face = None                    # (path, box) of the photo that looks the most like them
        self.table = self.result = None     # the last comparison, still right if no photo changed
        self.photos = {}                    # random id -> path. Only these can be opened
        self.ids = {}                       # path -> random id


# =================================================================== the public address
def find_tailscale():
    names = {"win32": [os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Tailscale", "tailscale.exe")],
             "darwin": ["/Applications/Tailscale.app/Contents/MacOS/Tailscale"]}.get(sys.platform, [])
    return shutil.which("tailscale") or next((p for p in names if os.path.isfile(p)), None)


class Tunnel:
    """`tailscale funnel PORT`, for as long as the event is online."""

    def __init__(self, exe, port):
        self.url = self.approve = self.error = None
        self.closing = False
        self.proc = subprocess.Popen([*(exe if isinstance(exe, list) else [exe]), "funnel", str(port)],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     creationflags=0x08000000 if sys.platform == "win32" else 0)      # no black window
        self.job = die_with_us(self.proc)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        last = deque(maxlen=4)
        for raw in self.proc.stdout:
            line = raw.decode("utf-8", "replace").strip()
            if line:
                last.append(line)
            m = re.search(r"https://[a-z0-9.-]+\.ts\.net\b", line)
            if m:
                self.url, self.approve = m[0], None
            m = re.search(r"https://login\.tailscale\.com/[\w./?=&%-]+", line)
            if m and not self.url:
                self.approve = m[0]
        self.proc.wait()
        self.url = None
        if not self.closing:
            self.error = " ".join(last)[-300:] or "Tailscale stopped."

    def close(self):
        self.closing = True
        self.url = None
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()


def die_with_us(proc):
    """Windows closes Tailscale's command even if Lqani crashes. The result must be kept for as long as the command runs."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("flags", wintypes.DWORD), ("c", ctypes.c_size_t),
                    ("d", ctypes.c_size_t), ("e", wintypes.DWORD), ("f", ctypes.c_size_t), ("g", wintypes.DWORD),
                    ("h", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("m", ctypes.c_size_t * 4)]
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = wintypes.HANDLE
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    job, info = k.CreateJobObjectW(None, None), Extended()
    info.basic.flags = 0x2000                               # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
    k.AssignProcessToJobObject(job, int(proc._handle))
    return job


# =================================================================== the event
class Event:
    def __init__(self, app, file, web_dir):
        self.app, self.file, self.web_dir = app, file, web_dir
        self.lock = threading.RLock()
        self.server = self.tunnel = self.engine = None
        self.engine_lock = threading.Lock()
        self.image_slots = threading.Semaphore(6)
        self.selfie_slots = threading.Semaphore(4)
        self.stop_flag = threading.Event()
        self.thumbs = OrderedDict()
        self.online = False
        self.ends = 0
        self.turn = 0                       # changes with each opening, closing and new code
        self._forget()
        d = {}
        try:
            with open(file, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            pass
        d = d if isinstance(d, dict) else {}
        key = d.get("key")
        self.key = key if isinstance(key, str) and len(key) >= 22 else secrets.token_urlsafe(16)
        self.name = d["name"] if isinstance(d.get("name"), str) else ""
        self.folder = d["folder"] if isinstance(d.get("folder"), str) else ""
        self.hours = d["hours"] if d.get("hours") in HOURS else 24
        self.match, self.face = MATCH, FACES[0]
        try:
            self._set(d.get("match", MATCH), d.get("face", FACES[0]))
        except ValueError:
            pass

    def _forget(self):
        self.guests = {}
        self.photos = {}                    # path -> Entry. Videos too
        self.films = {}                     # the videos already read, path -> Entry
        self.films_todo = 0
        self.table = None                   # (all the faces, the photo of each face)
        self.tries = deque()
        self.count = {"guests": 0, "selfies": 0, "downloads": 0}
        self.refused = {}                   # why selfies gave nothing: {"noface": 2}
        self.numbers = {}                   # path -> its number on the photographer's page
        self.job = {}
        self.thumbs.clear()

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self.file), exist_ok=True)
            with open(self.file + ".tmp", "w", encoding="utf-8") as f:
                json.dump({"key": self.key, "name": self.name, "folder": self.folder, "hours": self.hours,
                           "match": self.match, "face": self.face}, f)
            os.replace(self.file + ".tmp", self.file)
        except OSError:
            pass

    def _set(self, match, face):
        if (isinstance(match, bool) or not isinstance(match, (int, float)) or not MATCH_MIN <= match <= MATCH_MAX
                or isinstance(face, bool) or face not in FACES):
            raise ValueError("Bad request.")
        self.match, self.face = round(float(match), 2), face

    def tune(self, match, face):
        """How strict the matching is. Guests who are already here lose or receive photos at once."""
        with self.lock:
            self._set(match, face)
            self.table = None                               # compare everyone again
            self._save()

    @property
    def on(self):
        return self.server is not None

    def public(self):
        """For the photographer's page."""
        with self.lock:
            t = self.tunnel
            base = f"http://127.0.0.1:{self.server.server_address[1]}" if self.on and not self.online else t.url if t else None
            job = self.job
            return {"on": self.on, "online": self.online, "name": self.name, "folder": self.folder, "hours": self.hours,
                    "match": self.match, "face": self.face, "normal": MATCH, "faces": FACES, "ends": self.ends, "link": f"{base}/#{self.key}" if base else None,
                    "approve": t.approve if t else None, "error": t.error if t else None,
                    "tailscale": bool(find_tailscale()), "photos": len(self.photos) - len(self.films),
                    "videos": len(self.films), "videosTodo": self.films_todo,
                    "todo": max(0, job.get("todo", 0) - job.get("processed", 0)), "now": len(self.guests), **self.count}

    def start(self, name, folder, hours, online):
        exe = find_tailscale() if online else None
        with self.lock:
            if self.on:
                raise ValueError("An event is already open.")
            name = " ".join(str(name).split())[:60]
            if not name:
                raise ValueError("Give the event a name.")
            if not folder or not os.path.isdir(folder):
                raise ValueError("Choose the folder of the event.")
            if hours not in HOURS:
                raise ValueError("Bad request.")
            if online and not exe:
                raise ValueError("Tailscale is not installed on this computer.")
            self._forget()
            self.turn += 1
            folder = os.path.normpath(folder)
            if (name, folder) != (self.name, self.folder):
                self.key = secrets.token_urlsafe(16)        # the guests of another event can't come in
            self.name, self.folder, self.hours, self.online = name, folder, hours, bool(online)
            self.ends = time.time() + hours * 3600
            self._save()
            self.engine = self.engine or E.FaceEngine()
            handler = make_guest_handler(self)
            try:
                self.server = GuestServer(("127.0.0.1", PORT), handler)
            except OSError:
                self.server = GuestServer(("127.0.0.1", 0), handler)
            threading.Thread(target=self.server.serve_forever, args=(0.1,), daemon=True).start()
            self.stop_flag = threading.Event()
            threading.Thread(target=self._watch, args=(self.stop_flag,), daemon=True).start()
            threading.Thread(target=self._read_videos, args=(self.stop_flag,), daemon=True).start()
            threading.Thread(target=self._clock, args=(self.stop_flag, self.server), daemon=True).start()
            if online:
                try:
                    self.tunnel = Tunnel(exe, self.server.server_address[1])
                except OSError:
                    self.stop()
                    raise ValueError("Tailscale could not start.")

    def stop(self, only=None):
        """Closes everything at once, and forgets every guest. only: do nothing if another event was opened since."""
        with self.lock:
            if only and self.server is not only:
                return
            server, tunnel, self.server, self.tunnel = self.server, self.tunnel, None, None
            self.stop_flag.set()
            self.turn += 1
            self.online = False
            self._forget()
        if tunnel:
            tunnel.close()
        if server:
            server.shutdown()
            server.server_close()

    def renew(self):
        """A new QR code: the old one stops working, and every guest must scan again."""
        with self.lock:
            self.turn += 1
            self.key = secrets.token_urlsafe(16)
            self.guests = {}
            self._save()

    # ---------------------------------------------------------- photos of the event
    def _clock(self, stop, server):
        """Closes the event on time and forgets idle guests, even while many photos are being read."""
        keep_awake()
        while not stop.wait(1):
            server.drop_slow()
            with self.lock:
                if stop.is_set():
                    break
                late, old = time.time() > self.ends, time.time() - IDLE
                self.guests = {k: g for k, g in self.guests.items() if g.seen > old}
                if late:
                    self.guests = {}
            if late:
                self.stop(server)
        keep_awake(False)

    def _watch(self, stop):
        while not stop.is_set():
            start = time.time()
            if self.app.index_lock.acquire(timeout=1):
                try:
                    self._look(stop)
                except Exception as e:                      # a disk was unplugged...: try again
                    self.app.problems.add("event", e)
                finally:
                    self.app.index_lock.release()
            stop.wait(max(LOOK_EVERY, min(LOOK_MAX, 10 * (time.time() - start))))

    def _look(self, stop):
        seen, job = {}, {}
        self.job = job

        def found(_, path, entry):
            seen[path] = entry
            with self.lock:
                if not stop.is_set() and self.photos.get(path) is not entry:
                    self.photos[path] = entry
                    self.table = None
        self.app._index(job, [self.folder], False, found, stop=stop)
        with self.lock:
            self.films = {p: e for p, e in self.films.items() if os.path.exists(p)}
            seen.update(self.films)
            if not stop.is_set() and self.photos.keys() != seen.keys():
                self.photos, self.table = seen, None

    def _read_videos(self, stop):
        """Videos take minutes: one at a time, and new photos never wait for them."""
        E.low_priority()
        while not stop.is_set():
            try:
                self._look_videos(stop)
            except Exception as e:
                self.app.problems.add("event", e)
            stop.wait(LOOK_EVERY)

    def _look_videos(self, stop):
        folder = self.folder
        todo = [(p, sig) for p in E.list_images(folder, self.app.recursive, True)
                if E.is_video(p) and (sig := file_sig(p)) and (p not in self.films or tuple(self.films[p].sig) != sig)]
        if not todo:
            return
        cache = E.load_cache(folder)
        old = {p: cache.get(os.path.relpath(p, folder)) for p, _ in todo}
        todo.sort(key=lambda x: old[x[0]] is None)          # known ones first
        for n, (p, sig) in enumerate(todo):
            with self.lock:
                if stop.is_set():
                    return
                self.films_todo = len(todo) - n
            e = old[p]
            if e is None or tuple(e.sig) != sig:
                e = E.analyze(p, None, stop)
                if e is None or file_sig(p) != sig:         # closed, or still being copied: later
                    continue
                e.sig = sig
                with self.app.index_lock:
                    if stop.is_set():
                        return
                    if e.w:
                        cache = E.load_cache(folder)
                        cache[os.path.relpath(p, folder)] = e
                        E.save_cache(folder, cache)
            with self.lock:
                if stop.is_set():
                    return
                self.films[p] = self.photos[p] = e
                self.table = None
        with self.lock:
            if not stop.is_set():
                self.films_todo = 0

    def _faces(self):
        """Every face of the event: (numbers, (photo, place in the photo) of each, is it hard to recognize?, is it big enough?)"""
        if self.table is None:
            some = [(p, e) for p, e in self.photos.items() if len(e.embs)]
            self.table = (np.concatenate([e.embs for _, e in some]) if some else E.EMPTY_EMB,
                          [(p, i) for p, e in some for i in range(len(e.embs))],
                          np.concatenate([(e.boxes[:, 2] < SMALL) | bool(len(e.times)) for _, e in some]) if some else np.zeros(0, bool),
                          np.concatenate([e.boxes[:, 2] >= self.face for _, e in some]) if some else np.zeros(0, bool))
        return self.table

    def _match(self, guest):
        """The photos of this guest, and nothing else. Called with the lock held."""
        table = self._faces()
        if guest.table is table:
            return guest.result
        embs, owner, small, counts = table
        score = embs @ guest.feat
        more = np.where(small, HARDER, 0)
        good = score >= self.match + more
        sure = {}                                           # photo -> its face that looks the most like the guest
        for i in np.nonzero((score >= max(SURE, self.match)) & ~small & counts)[0]:
            if owner[i][0] not in sure or score[i] > score[sure[owner[i][0]]]:
                sure[owner[i][0]] = i
        if len(sure) > 1:                                   # one photo is not enough: if it is a mistake, it brings many others
            best = sorted(sure.values(), key=lambda i: -score[i])[:50]
            near = np.sort(embs @ embs[best].T, axis=1)
            also = (near[:, -2] >= max(NEAR, self.match) + more) & (score >= max(NEAR_SELFIE, self.match - BELOW))
            beside = {owner[i][0] for i in best}            # the other people in these photos are not the guest
            others = [i for i, (p, _) in enumerate(owner) if p in beside and score[i] < self.match]
            if others:
                also &= (embs @ embs[others].T).max(axis=1) < near[:, -1]
            good |= also
        good &= counts
        faces = {}                                          # photo -> [(score, place in the photo)], the best first
        for i in np.nonzero(good)[0]:
            faces.setdefault(owner[i][0], []).append((float(score[i]), owner[i][1]))
        mine, top, guest.face = [], 0, None                 # what the guest gets: a photo, or (video, second)
        for p, found in faces.items():
            found.sort(reverse=True)
            times = self.photos[p].times
            if not len(times):
                items = [(p, found[0])]
            else:
                if len({float(times[i]) for _, i in found}) < 2:      # one frame alone may be a mistake
                    continue
                items = []
                for f in found:
                    t = float(times[f[1]])
                    if len(items) < MOMENTS and all(abs(t - x[1]) >= APART for x, _ in items):
                        items.append(((p, t), f))
            for item, (sc, i) in items:
                mine.append(item)
                if sc > top:
                    top, guest.face = sc, (item, self.photos[p].boxes[i])
        guest.ids = {x: guest.ids.get(x) or secrets.token_urlsafe(16) for x in mine}
        guest.photos = {i: x for x, i in guest.ids.items()}
        mine.sort(key=self._order)
        guest.table, guest.result = table, [{"id": guest.ids[x], "w": self.photos[place(x)[0]].w, "h": self.photos[place(x)[0]].h} for x in mine]
        return guest.result

    def _order(self, item):
        path, t = place(item)
        return self.photos[path].taken or 0, path, t

    # ---------------------------------------------------------- what the photographer can see
    # Only through the app's own server (face_search.py), which nobody else can reach. Never through make_guest_handler.
    def results(self):
        """The photos of the event, and what each guest received. There is no selfie here: it no longer exists."""
        with self.lock:
            got, guests, names = {}, [], {}               # got: photo -> number of guests
            for g in sorted(self.guests.values(), key=lambda g: -g.n):
                self._match(g)
                items = [g.photos[r["id"]] for r in g.result]
                mine = [self._number(x) for x in items]
                for p in {place(x)[0] for x in items}:
                    got[p] = got.get(p, 0) + 1
                names.update({i: os.path.basename(place(x)[0]) for i, x in zip(mine, items)})
                if len(guests) < MAX_ROWS:
                    guests.append({"n": g.n, "came": g.came, "face": self._number(g.face[0]) if g.face else None, "photos": mine})
            photos = [{"id": self._number((p, float(e.times[0]) if len(e.times) else 1.0) if E.is_video(p) else p),
                       "name": os.path.basename(p), "faces": len(e.embs), "guests": got.get(p, 0), "video": E.is_video(p)}
                      for p, e in sorted(self.photos.items(), key=lambda x: (x[1].taken or 0, x[0]))]
            names.update({p["id"]: p["name"] for p in photos})
            return {"photos": photos, "guests": guests, "names": names, "refused": dict(self.refused)}

    def _number(self, item):
        return self.numbers.setdefault(item, len(self.numbers))

    def own_picture(self, number, size):
        with self.lock:
            path, t = place(next((x for x, i in self.numbers.items() if i == number), ""))
            if path not in self.photos:
                raise Refused(404, "photo")
            sig = tuple(self.photos[path].sig)
        return self._jpeg(path, sig, size, t)

    def face_of(self, n):
        """The face of a guest, cut out of the photographer's own photo."""
        with self.lock:
            g = next((g for g in self.guests.values() if g.n == n), None)
            (path, t), box = (place(g.face[0]), g.face[1]) if g and g.face else (("", 0), None)
            if path not in self.photos:
                raise Refused(404, "photo")
            sig = tuple(self.photos[path].sig)
        if file_sig(path) != sig:
            raise Refused(404, "photo")
        with self.image_slots:
            try:
                out = io.BytesIO()
                E.face_crop(E.open_any(path, 1600, t), box, 160).save(out, "JPEG", quality=85)
            except Exception:
                raise Refused(404, "photo")
        return out.getvalue()

    # ---------------------------------------------------------- what a guest can ask
    def check_key(self, key):
        """Returns the current turn: after a slow selfie, it tells whether this key is still the right one."""
        with self.lock:
            if not self.on or time.time() > self.ends:
                raise Refused(410, "closed")
            if not secrets.compare_digest(str(key or "").encode(), self.key.encode()):
                raise Refused(403, "key")
            return self.turn

    def guest(self, sid):
        with self.lock:
            g = self.guests.get(sid) if self.on and time.time() <= self.ends else None
            if not g or g.seen < time.time() - IDLE:
                raise Refused(401, "session")
            g.seen = time.time()
            return g

    def selfie(self, data, turn):
        try:
            return self._selfie(data, turn)
        except Refused as e:
            if e.status in (400, 422):
                with self.lock:
                    self.refused[str(e)] = self.refused.get(str(e), 0) + 1
            raise

    def _selfie(self, data, turn):
        """Compare a selfie. The picture is never saved: only 128 numbers stay in memory, until the guest leaves."""
        with self.lock:
            now = time.time()
            while self.tries and self.tries[0] < now - 60:
                self.tries.popleft()
            if len(self.tries) >= SELFIES_A_MINUTE:
                raise Refused(429, "busy")
            self.tries.append(now)
            self.count["selfies"] += 1
        if not self.selfie_slots.acquire(timeout=10):
            raise Refused(429, "busy")
        try:
            try:
                if data.count(b"\xff\xda") > MAX_SCANS:
                    raise ValueError
                with Image.open(io.BytesIO(data), formats=("JPEG",)) as im:
                    if im.width * im.height > MAX_PIXELS:
                        raise ValueError
                im = E.open_image(io.BytesIO(data), 640)
            except Exception:
                raise Refused(400, "picture")
            with self.engine_lock:
                feat = only_face(self.engine, E.to_bgr(im))
        finally:
            self.selfie_slots.release()
        with self.lock:
            if not self.on:
                raise Refused(410, "closed")
            if turn != self.turn:                           # the code was replaced meanwhile
                raise Refused(403, "key")
            if len(self.guests) >= MAX_GUESTS:              # the one who has been idle the longest leaves
                del self.guests[min(self.guests, key=lambda k: self.guests[k].seen)]
            sid = secrets.token_urlsafe(32)
            self.count["guests"] += 1
            g = self.guests[sid] = Guest(feat, self.count["guests"])
            return sid, self._match(g)

    def photos_of(self, sid):
        g = self.guest(sid)
        with self.lock:
            return self._match(g)

    def leave(self, sid):
        with self.lock:
            self.guests.pop(sid, None)

    def picture(self, sid, pid, size):
        """A new JPEG made from the photo: the place, the camera and the other hidden details are not in it."""
        g = self.guest(sid)
        with self.lock:
            path, t = place(g.photos.get(pid))
            if path not in self.photos:
                raise Refused(404, "photo")
            sig = tuple(self.photos[path].sig)              # the file in which this guest was recognized
        return self._jpeg(path, sig, size, t)

    def _jpeg(self, path, sig, size, t):
        if file_sig(path) != sig:
            raise Refused(404, "photo")
        key = (path, sig, size, t)
        with self.lock:
            if key in self.thumbs:
                self.thumbs.move_to_end(key)
                return self.thumbs[key]
        real, root = os.path.realpath(path), os.path.realpath(self.folder)
        if os.path.commonprefix([os.path.normcase(real), os.path.normcase(os.path.join(root, ""))]) != os.path.normcase(os.path.join(root, "")):
            raise Refused(404, "photo")                     # a link to a file outside the event's folder
        side, q = (480, 78) if size == "thumb" else (2560, 90)
        with self.image_slots:
            try:
                im = E.open_any(path, side, t)
            except Exception:
                raise Refused(404, "photo")
            out = io.BytesIO()
            clean = Image.new("RGB", im.size)
            clean.paste(im)                                 # pixels only
            clean.save(out, "JPEG", quality=q)
        if file_sig(path) != sig:                           # replaced by another photo with the same name meanwhile
            raise Refused(404, "photo")
        data = out.getvalue()
        if size == "thumb":
            with self.lock:
                if self.photos.get(path):
                    self.thumbs[key] = data
                    while len(self.thumbs) > 1500:
                        self.thumbs.popitem(last=False)
        return data


def place(item):
    """A photo, or a moment of a video -> (file, second)"""
    return item if isinstance(item, tuple) else (item, 0.0)


def file_sig(path):
    try:
        st = os.stat(path)
        return st.st_size, int(st.st_mtime)
    except OSError:
        return None


def only_face(engine, img):
    """The numbers that describe the one face of a selfie. The other faces, if any, are not read."""
    h, w = img.shape[:2]
    engine.detector.setInputSize((w, h))
    _, dets = engine.detector.detect(img)
    if dets is None or not len(dets):
        raise Refused(422, "noface")
    area = dets[:, 2] * dets[:, 3]
    i = int(np.argmax(area))
    if (area > OTHER_FACE * area[i]).sum() > 1:
        raise Refused(422, "many")
    if dets[i, 2] < MIN_SELFIE_FACE * w:
        raise Refused(422, "small")
    feat = engine.recognizer.feature(engine.recognizer.alignCrop(img, dets[i])).flatten().astype(np.float32)
    return feat / (np.linalg.norm(feat) + 1e-9)


def keep_awake(on=True):
    """Windows would go to sleep in the middle of the party. (Same thread each time.)"""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)


# =================================================================== HTTP for the guests
class GuestServer(ThreadingHTTPServer):
    allow_reuse_address = sys.platform != "win32"
    daemon_threads = True
    request_queue_size = 64

    def __init__(self, *a):
        self.slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        self.deadlines = {}                                 # connection -> when it is cut
        super().__init__(*a)

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            return self.shutdown_request(request)
        self.deadlines[request] = time.time() + READ_SECS
        try:
            super().process_request(request, address)
        except Exception:
            self.deadlines.pop(request, None)
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.deadlines.pop(request, None)
            self.slots.release()

    def drop_slow(self):
        for request, end in list(self.deadlines.items()):
            if time.time() > end:
                try:
                    request.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def handle_error(self, request, address):
        pass


def make_guest_handler(event):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 25                                        # a silent connection is closed

        def version_string(self):
            return "Lqani"

        def log_message(self, *a):
            pass

        def _send(self, status, body, ctype, extra=None):
            self.close_connection = True                    # one request per connection: answers can never be mixed up
            self.send_response(status)
            for k, v in {**HEADERS, "Content-Type": ctype, "Content-Length": str(len(body)), **(extra or {})}.items():
                self.send_header(k, v)
            self.send_header("Connection", "close")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, obj, status=200, extra=None):
            self._send(status, json.dumps(obj).encode(), "application/json", extra)

        def send_error(self, code, message=None, explain=None):       # Python's own error page says too much
            self.close_connection = True
            self._json({"error": "bad"}, code)

        def _sid(self):
            for part in (self.headers.get("Cookie") or "").split(";"):
                k, _, v = part.strip().partition("=")
                if k == COOKIE:
                    return v
            return ""

        def _cookie(self, sid, age):
            return {"Set-Cookie": f"{COOKIE}={sid}; Path=/; Max-Age={age}; Secure; HttpOnly; SameSite=Strict"}

        def _body(self):
            n = self.headers.get("Content-Length") or ""
            if self.headers.get("Transfer-Encoding") or not n.isascii() or not n.isdigit():
                raise Refused(411, "bad")
            if int(n) > MAX_SELFIE:
                raise Refused(413, "picture")
            data = self.rfile.read(int(n))
            if len(data) != int(n):
                raise ConnectionError
            return data

        def _received(self):
            self.server.deadlines[self.connection] = time.time() + SEND_SECS
            self.connection.settimeout(SEND_SECS)           # on Mac and Linux, it limits the whole photo

        def do_GET(self):
            if self.headers.get("Transfer-Encoding") or (self.headers.get("Content-Length") or "0") != "0":
                return self.send_error(400)
            self._received()
            self._run(self._get)

        do_HEAD = do_GET

        def do_POST(self):
            self._run(self._post)

        def _run(self, work):
            try:
                work(urlsplit(self.path))
            except Refused as e:
                self._json({"error": str(e)}, e.status)
            except (ConnectionError, TimeoutError):
                self.close_connection = True
            except Exception as e:
                event.app.problems.add("event", e)
                self._json({"error": "bad"}, 500)           # never the details

        def _get(self, url):
            if url.path in STATIC:
                name, ctype = STATIC[url.path]
                folder = event.web_dir if name == "icon.svg" else os.path.join(event.web_dir, "guest")
                with open(os.path.join(folder, name), "rb") as f:
                    return self._send(200, f.read(), ctype)
            if url.path == "/api/event":
                event.check_key(self.headers.get("X-Event"))
                return self._json({"name": event.name, "ends": round(event.ends)})
            if url.path == "/api/photos":
                return self._json({"photos": event.photos_of(self._sid())})
            m = re.fullmatch(r"/photo/([\w-]{22})/(thumb|full)", url.path)
            if m:
                data = event.picture(self._sid(), m[1], m[2])
                extra = {}
                if url.query == "save":
                    extra["Content-Disposition"] = f'attachment; filename="photo-{m[1][:6]}.jpg"'
                    with event.lock:
                        event.count["downloads"] += 1
                return self._send(200, data, "image/jpeg", extra)
            raise Refused(404, "bad")

        def _post(self, url):
            if url.path == "/api/selfie":
                turn = event.check_key(self.headers.get("X-Event"))       # before reading the picture
                data = self._body()
                self._received()
                sid, photos = event.selfie(data, turn)
                event.leave(self._sid())                            # their earlier selfie
                return self._json({"photos": photos}, 200, self._cookie(sid, max(1, math.ceil(event.ends - time.time()))))
            if url.path == "/api/leave":
                event.check_key(self.headers.get("X-Event"))        # another website doesn't know it
                if (self.headers.get("Content-Length") or "0") != "0" or self.headers.get("Transfer-Encoding"):
                    raise Refused(413, "bad")
                event.leave(self._sid())
                return self._json({"ok": True}, 200, self._cookie("", 0))
            raise Refused(404, "bad")

    return Handler
