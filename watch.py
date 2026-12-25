"""
Folder watching: while the app is open, new photos of the chosen folders are read quietly in the
background, so the next search is instant. A search, or any other job, always goes first.
Nothing is sent anywhere: the result goes to the same hidden cache file as a normal search.
"""
import os
import threading
import time

import engine as E

FIRST_SEC = 4               # first look, after the window has opened
EVERY_SEC = 60              # then once a minute (less often when listing the folders is slow)
WORKERS = max(1, E.WORKERS // 4)


class Watcher:
    def __init__(self, app, on=True):
        self.app = app
        self.on = on
        self.stop = threading.Event()       # give way to a job of the user
        self.wake = threading.Event()       # look again now
        self.closing = False
        self.thread = None
        self.known = {}                     # (folder, relative path) -> (size, date) already read
        self.loaded = set()                 # folders whose cache is in `known`
        self.read_only = set()              # nothing can be saved there: reading in advance is useless
        self.job = {}
        self.active = False

    def public(self):
        return {"on": self.on, "active": self.active, "todo": self.job.get("todo", 0),
                "processed": self.job.get("processed", 0)}

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def restart(self):
        """The folders or the options changed."""
        self.stop.set()
        self.wake.set()

    def close(self):
        self.closing = True
        self.stop.set()
        self.wake.set()
        if self.thread:
            self.thread.join(5)             # lets it save what was read

    def _run(self):
        delay = FIRST_SEC
        while True:
            self.wake.wait(delay)
            self.wake.clear()
            if self.closing:
                return
            took = 0
            try:
                took = self.look()
            except Exception:               # a folder disappeared...: try again next time
                pass
            delay = max(EVERY_SEC, 20 * took)

    def look(self):
        """Read what is new. Returns the seconds spent listing the folders."""
        app = self.app
        with app.lock:
            if not self.on or app.busy or self.closing:
                return 0
            self.stop.clear()
            folders = [f for f in app.folders if os.path.isdir(f) and f not in self.read_only]
            recursive, videos = app.recursive, app.videos
        start = time.time()
        new = self._something_new(folders, recursive, videos)
        took = time.time() - start
        if not new or self.stop.is_set():
            return took
        for f in folders:
            if not E.can_cache(f):
                self.read_only.add(f)
        folders = [f for f in folders if f not in self.read_only]
        if not folders:
            return took
        with app.index_lock:
            if self.stop.is_set():
                return took
            self.job = {}
            self.active = True
            try:
                app._index(self.job, folders, videos, self._read, stop=self.stop, workers=WORKERS, low=True)
            finally:
                self.active = False
        return took

    def _read(self, folder, path, entry):
        self.known[folder, os.path.relpath(path, folder)] = tuple(entry.sig)

    def _something_new(self, folders, recursive, videos):
        seen = set()
        for folder in folders:
            if folder not in self.loaded:
                for k, e in E.load_cache(folder).items():
                    if e.full:
                        self.known[folder, k] = tuple(e.sig)
                self.loaded.add(folder)
            for p in E.list_images(folder, recursive, videos):
                if self.stop.is_set():
                    return False
                norm = os.path.normcase(p)
                if norm in seen:
                    continue
                seen.add(norm)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                if self.known.get((folder, os.path.relpath(p, folder))) != (st.st_size, int(st.st_mtime)):
                    return True
        return False
