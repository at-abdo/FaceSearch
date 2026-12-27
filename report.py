"""
"Report a problem": keeps the last errors, without anything personal, so the user can choose to send them.
Nothing is sent from here: the interface shows the text, and the user copies it if they want to.

An error is reduced to its kind, a cleaned message, and where it happened in the app's own code.
Photo names, folders, people's names and the Windows user name are never kept.
"""
import json
import os
import platform
import re
import threading
import time
import traceback

import cv2

EXT = "jpe?g|jfif|png|bmp|webp|tiff?|gif|hei[cf]|mp4|m4v|mov|webm|mkv|3gp|avi|wmv|mpe?g|npz|npy|pkl|json|pdf|zip"
SCRIPT = re.compile(r"\b([\w.-]+\.js:\d+:\d+)")
QUOTES = "'\"`“”‘’«»"


def clean(text, most=300):
    """An error message without paths, file names, quoted values or the user's name. Cuts too much rather than too little."""
    text = str(text)
    text = re.sub(f"[{QUOTES}].*[{QUOTES}]", "…", text, flags=re.S)             # from the first quote to the last
    text = re.sub(r"[^\s]*[\\/].*", "…", text)                                  # a path or an address: until the end of the line
    text = re.sub(rf"\S.*\.({EXT})\b", "…", text, flags=re.I)                    # a file name, and what comes before it
    text = re.sub(r"\S+@\S+", "…", text)
    user = os.path.basename(os.path.expanduser("~"))
    if len(user) > 1:
        text = re.sub(re.escape(user), "…", text, flags=re.I)
    return " ".join(text.split())[:most]


def describe(exc):
    kind = type(exc).__name__
    if isinstance(exc, OSError):                       # its message contains the file: keep the reason only
        why = f"{exc.errno} {exc.strerror}" if exc.errno and isinstance(exc.strerror, str) else ""
    else:
        why = getattr(exc, "err", None) or exc         # OpenCV: the check that failed
    where = [f"{os.path.basename(f.filename)}:{f.lineno} {f.name}" for f in traceback.extract_tb(exc.__traceback__)[-8:]]
    return f"{kind}: {clean(why)}".rstrip(": ") + "".join("\n    " + w for w in where)


class Problems:
    MAX = 8

    def __init__(self, file, version):
        self.file = file
        self.version = version
        self.lock = threading.Lock()
        self.items = None                              # [{time, n, version, where, text}] newest first

    def _load(self):
        if self.items is None:
            try:
                with open(self.file, encoding="utf-8") as f:
                    self.items = [{"time": float(x["time"]), "n": int(x["n"]), "version": str(x["version"]),
                                   "where": str(x["where"]), "text": str(x["text"])} for x in json.load(f)][:self.MAX]
            except (OSError, ValueError, KeyError, TypeError):
                self.items = []
        return self.items

    def _add(self, where, text):
        with self.lock:
            items = self._load()
            old = next((x for x in items if (x["where"], x["text"], x["version"]) == (where, text, self.version)), None)
            if old:
                items.remove(old)
            items.insert(0, {"time": time.time(), "n": old["n"] + 1 if old else 1, "version": self.version,
                             "where": where, "text": text})
            del items[self.MAX:]
            try:
                os.makedirs(os.path.dirname(self.file), exist_ok=True)
                with open(self.file + ".tmp", "w", encoding="utf-8") as f:
                    json.dump(items, f, ensure_ascii=False)
                os.replace(self.file + ".tmp", self.file)
            except OSError:
                pass                                   # reporting must never cause another problem

    def add(self, where, exc):
        self._add(where, describe(exc))

    def add_window(self, message, stack):
        """An error of the interface."""
        where = SCRIPT.findall(str(stack)[:5000])[:6]
        self._add("window", clean(str(message)[:2000]) + "".join("\n    " + w for w in where))

    def list(self):
        with self.lock:
            return [dict(x) for x in self._load()]


def system():
    name = platform.system()
    if name == "Linux":
        try:
            name = platform.freedesktop_os_release().get("PRETTY_NAME", name)
        except OSError:
            pass
        return f"{name}, {platform.machine()}"
    if name == "Darwin":
        return f"macOS {platform.mac_ver()[0]}, {platform.machine()}"
    return f"{name} {platform.release()} ({platform.version()}), {platform.machine()}"


def text(version, facts, problems):
    """The report, in English for the developer. facts: [(label, value)]"""
    out = [f"Face Search {version}", f"System: {system()}",
           f"Python {platform.python_version()}, OpenCV {cv2.__version__}, {os.cpu_count()} processor cores"]
    out += [f"{k}: {v}" for k, v in facts]
    out += ["", "Last errors:" if problems else "Last errors: none"]
    for x in problems:
        day = time.strftime("%Y-%m-%d %H:%M", time.localtime(x["time"]))
        out.append(f"- {day}, version {x['version']}, {x['where']}{', ' + str(x['n']) + ' times' if x['n'] > 1 else ''}")
        out.append("  " + x["text"])
    return "\n".join(out)
