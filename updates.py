"""
"New version available" notice.

Nothing is contacted until the user says yes (or clicks "Check now"). A check asks GitHub
for the latest release number and sends nothing about the user: no photo, face, name,
file path, or even the version installed here.
"""
import json
import re
import threading
import time
import urllib.request

REPO = "https://github.com/at-abdo/FaceSearch"
LATEST_URL = "https://api.github.com/repos/at-abdo/FaceSearch/releases/latest"
EVERY_SEC = 24 * 3600


def parse(version):
    """'v1.2.10' -> (1, 2, 10); None if it isn't a plain version number."""
    m = re.fullmatch(r"v?(\d{1,5}(?:\.\d{1,5}){1,3})", version.strip()) if isinstance(version, str) else None
    if not m:
        return None
    nums = [int(x) for x in m.group(1).split(".")]
    return tuple(nums + [0] * (4 - len(nums)))


def newer(latest, current):
    a, b = parse(latest), parse(current)
    return bool(a and b and a > b)


def fetch_latest(timeout=8):
    """Latest released version, like '1.3.0'. Raises OSError / ValueError when it can't be read."""
    req = urllib.request.Request(LATEST_URL, headers={"User-Agent": "FaceSearch", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        tag = json.loads(r.read(1 << 20)).get("tag_name")
    if not parse(tag):
        raise ValueError("no version in the answer")
    return tag.strip().lstrip("v")


class Updates:
    def __init__(self, current, saved, save):
        saved = saved if isinstance(saved, dict) else {}
        self.current = current
        self.save = save                                    # called after every change
        self.auto = saved.get("auto") if isinstance(saved.get("auto"), bool) else None      # None: not asked yet
        self.latest = saved.get("latest") if parse(saved.get("latest")) else None
        self.checked = saved["checked"] if isinstance(saved.get("checked"), (int, float)) else 0
        self.lock = threading.Lock()

    def to_save(self):
        return {"auto": self.auto, "latest": self.latest, "checked": self.checked}

    def public(self):
        new = self.latest if newer(self.latest, self.current) else None
        return {"auto": self.auto, "available": new, "checked": self.checked,
                "url": f"{REPO}/releases/tag/v{new}" if new else None}

    def set_auto(self, on):
        self.auto = bool(on)
        self.save()
        self.start_if_due()

    def check(self):
        with self.lock:
            self.latest = fetch_latest()
            self.checked = time.time()
        self.save()

    def start_if_due(self):
        """Once a day at most, in the background, and only if the user agreed. Being offline is fine."""
        age = time.time() - self.checked
        if self.auto is not True or 0 <= age < EVERY_SEC:
            return None

        def work():
            try:
                self.check()
            except (OSError, ValueError, AttributeError):
                pass
        t = threading.Thread(target=work, daemon=True)
        t.start()
        return t
