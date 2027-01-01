"""
Lqani engine: image loading, face detection/recognition, per-folder cache,
and file helpers (copy, move to Recycle Bin/Trash, reveal in file manager).
No UI code here - the UI is the Angular app served by face_search.py.
"""
import os
import re
import sys
import json
import time
import shutil
import pickle
import threading
import subprocess
import ctypes
from datetime import datetime

import numpy as np
import cv2
from PIL import Image, ImageOps

# We run one image per CPU core ourselves, so each OpenCV call stays single-threaded.
cv2.setNumThreads(1)

try:                                    # iPhone photos (.heic)
    import pillow_heif
    pillow_heif.register_heif_opener()
    HEIC = True
except Exception:
    HEIC = False

if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(sys.executable)
    RES_DIR = getattr(sys, "_MEIPASS", APP_DIR)
else:
    APP_DIR = RES_DIR = os.path.dirname(os.path.abspath(__file__))

DET_MODEL = os.path.join(RES_DIR, "models", "face_detection_yunet_2023mar.onnx")
REC_MODEL = os.path.join(RES_DIR, "models", "face_recognition_sface_2021dec.onnx")
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff", ".jfif"}
if HEIC:
    IMAGE_EXT |= {".heic", ".heif"}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm", ".3gp", ".wmv", ".mpg", ".mpeg"}
VIDEO_STEP = 1.0                        # look at one video frame per second...
VIDEO_MAX_FRAMES = 240                  # ...but never more than this many frames per video
VIDEO_SIDE = 960
CACHE_NAME = ".facesearch_cache.npz"    # plain arrays + JSON: safe to read, even from someone else's disk
OLD_CACHE_NAME = ".facesearch_cache.pkl"
CACHE_VERSION = 4                       # v4: also stores dates, look-alike hashes and video times
OUTPUT_MARKER = ".facesearch_output"    # marks our "matched" folders so they're never re-scanned
MAX_SIDE = 1280                         # photos are shrunk to this before face detection
WORKERS = max(2, min(8, os.cpu_count() or 2))
IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
TRASH_NAME = "Recycle Bin" if IS_WIN else "Trash"
EMPTY_EMB = np.zeros((0, 128), np.float32)
EMPTY_BOX = np.zeros((0, 4), np.float32)
EMPTY_T = np.zeros(0, np.float32)


def is_video(path):
    return os.path.splitext(path)[1].lower() in VIDEO_EXT


class Entry:
    """What we know about one photo or video."""
    __slots__ = ("sig", "embs", "boxes", "times", "taken", "hash", "w", "h", "dur", "full")

    def __init__(self, sig=None, embs=EMPTY_EMB, boxes=EMPTY_BOX, times=EMPTY_T, taken=0, hash="", w=0, h=0,
                 dur=0.0, full=True):
        self.sig, self.embs, self.boxes, self.times = sig, embs, boxes, times
        self.taken, self.hash, self.w, self.h, self.dur = taken, hash, w, h, dur
        self.full = full                # False: from an old cache, the date and hash are still missing


# ----------------------------------------------------------------- images
def open_image(src, max_side):
    """Open an image (path or file object) fast, shrunk to max_side, EXIF rotation applied."""
    with Image.open(src) as im0:
        try:
            im0.draft("RGB", (max_side, max_side))   # JPEG: decode at reduced size (much faster)
        except Exception:
            pass
        im = ImageOps.exif_transpose(im0)
        if im.mode != "RGB":
            im = im.convert("RGB")
        else:
            im.load()
    if max(im.size) > max_side:
        im.thumbnail((max_side, max_side), Image.BILINEAR)
    return im


def to_bgr(im):
    return cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)


# ----------------------------------------------------------------- faces
class FaceEngine:
    def __init__(self):
        if not (os.path.exists(DET_MODEL) and os.path.exists(REC_MODEL)):
            raise FileNotFoundError("Model files are missing from the 'models' folder.")
        self.detector = cv2.FaceDetectorYN.create(DET_MODEL, "", (320, 320), 0.8, 0.3, 5000)
        self.recognizer = cv2.FaceRecognizerSF.create(REC_MODEL, "")

    def faces(self, img):
        """Return (embeddings[n,128], boxes[n,4] as fractions x,y,w,h of the image)."""
        h, w = img.shape[:2]
        self.detector.setInputSize((w, h))
        _, dets = self.detector.detect(img)
        if dets is None or len(dets) == 0:
            return EMPTY_EMB, EMPTY_BOX
        embs, boxes = [], []
        for d in dets:
            aligned = self.recognizer.alignCrop(img, d)
            feat = self.recognizer.feature(aligned).flatten().astype(np.float32)
            embs.append(feat / (np.linalg.norm(feat) + 1e-9))
            x, y, bw, bh = (float(v) for v in d[:4])
            x0, y0 = max(0.0, x), max(0.0, y)
            boxes.append([x0 / w, y0 / h, min(bw, w - x0) / w, min(bh, h - y0) / h])
        return np.stack(embs), np.array(boxes, np.float32)


_tls = threading.local()


def thread_engine():
    eng = getattr(_tls, "engine", None)
    if eng is None:
        eng = _tls.engine = FaceEngine()
    return eng


# ----------------------------------------------------------------- photo details (date, look-alike hash)
_NAME_DATE = re.compile(r"(?<!\d)((?:19|20)\d\d)[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])(?!\d{3})")


def name_date(path):
    """Date written in the file name (WhatsApp: IMG-20240131-WA0001.jpg), or 0."""
    m = _NAME_DATE.search(os.path.basename(path))
    if m:
        try:
            d = datetime(int(m[1]), int(m[2]), int(m[3]), 12)
            if 1990 <= d.year and d.timestamp() < time.time() + 86400:
                return int(d.timestamp())
        except (ValueError, OverflowError, OSError):
            pass
    return 0


def exif_date(im):
    try:
        ex = im.getexif()
        raw = ex.get_ifd(0x8769).get(36867) or ex.get_ifd(0x8769).get(36868) or ex.get(306)
        d = datetime.strptime(str(raw).strip("\0 ")[:19], "%Y:%m:%d %H:%M:%S")
        return int(d.timestamp()) if d.year >= 1970 else 0
    except Exception:
        return 0


def date_of(path, im=None):
    """When the photo was taken: camera date, else the date in its name, else the file date."""
    d = (exif_date(im) if im is not None else 0) or name_date(path)
    if not d:
        try:
            d = int(os.path.getmtime(path))
        except OSError:
            d = 0
    return d


def look_hash(im):
    """256-bit "difference hash": nearly equal for resized / recompressed copies of a photo."""
    g = np.asarray(im.convert("L").resize((17, 16), Image.BOX), np.int16)
    if g.std() < 6:                     # almost one flat colour: would look like everything
        return ""
    return np.packbits(g[:, 1:] > g[:, :-1]).tobytes().hex()


def analyze(path, old=None, stop=None):
    """Worker-thread job: everything about one photo or video. `old`: faces already known (old cache).
    Returns None if a video was interrupted (stop)."""
    try:
        if is_video(path):
            return analyze_video(path, stop)
        with Image.open(path) as im0:
            w, h = im0.size
            taken = date_of(path, im0)
        im = open_image(path, 320 if old else MAX_SIDE)
        if (im.size[0] > im.size[1]) != (w > h):        # rotated by its EXIF flag
            w, h = h, w
        if old:
            embs, boxes = old.embs, old.boxes
        else:
            embs, boxes = thread_engine().faces(to_bgr(im))
        return Entry(None, embs, boxes, EMPTY_T, taken, look_hash(im), w, h)
    except Exception:
        return Entry(taken=date_of(path))


# ----------------------------------------------------------------- videos
_video_slots = threading.Semaphore(max(1, WORKERS // 2))     # the video decoder uses several cores by itself


def _shrink(frame, side):
    h, w = frame.shape[:2]
    k = side / max(h, w)
    return cv2.resize(frame, (max(1, int(w * k)), max(1, int(h * k))), interpolation=cv2.INTER_AREA) if k < 1 else frame


def open_video(path):
    """Windows: the graphics card decodes 4K videos about 10 times faster. Without one, the processor does it."""
    if IS_WIN:
        try:
            cap = cv2.VideoCapture(path, cv2.CAP_FFMPEG, [cv2.CAP_PROP_HW_ACCELERATION, cv2.VIDEO_ACCELERATION_ANY])
            if cap.isOpened() and cap.read()[0]:            # it can open a video, then fail to read it
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                return cap
            cap.release()
        except cv2.error:
            pass
    return cv2.VideoCapture(path)


def analyze_video(path, stop=None):
    with _video_slots:
        cap = open_video(path)
        try:
            if not cap.isOpened():
                return Entry(taken=date_of(path))
            fps = cap.get(cv2.CAP_PROP_FPS)
            fps = fps if 1 <= fps <= 1000 else 25.0
            n = cap.get(cv2.CAP_PROP_FRAME_COUNT)
            dur = n / fps if n > 0 else 0.0
            step = max(VIDEO_STEP, dur / VIDEO_MAX_FRAMES)
            seek = dur > 0 and step >= 4             # far apart: jump instead of decoding everything
            embs, boxes, times = [], [], []
            w = h = 0
            t, i, last = 0.0, 0, 0.0
            for _ in range(VIDEO_MAX_FRAMES):
                if stop is not None and stop.is_set():
                    return None
                if seek:
                    if t >= dur:
                        break
                    cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
                    ok, frame = cap.read()
                else:
                    target = int(round(t * fps))
                    ok = True
                    while i < target and ok:
                        ok = cap.grab()
                        i += 1
                    ok, frame = cap.read() if ok else (False, None)
                    i += 1
                if not ok:
                    break
                h, w = frame.shape[:2]
                e, b = thread_engine().faces(_shrink(frame, VIDEO_SIDE))
                if len(e):
                    embs.append(e)
                    boxes.append(b)
                    times.append(np.full(len(e), t, np.float32))
                last = t
                t += step
            return Entry(None, np.concatenate(embs) if embs else EMPTY_EMB,
                         np.concatenate(boxes) if boxes else EMPTY_BOX,
                         np.concatenate(times) if times else EMPTY_T,
                         date_of(path), "", w, h, round(dur or last, 2))
        finally:
            cap.release()


def video_frame(path, t, max_side):
    """One frame of a video as a PIL image."""
    cap = open_video(path)
    try:
        ok, frame = False, None
        for at in dict.fromkeys((max(0.0, t), 0.0)):
            cap.set(cv2.CAP_PROP_POS_MSEC, at * 1000)
            ok, frame = cap.read()
            if ok:
                break
        if not ok:
            raise OSError("The video could not be read.")
        return Image.fromarray(cv2.cvtColor(_shrink(frame, max_side), cv2.COLOR_BGR2RGB))
    finally:
        cap.release()


def open_any(path, max_side, t=0.0):
    return video_frame(path, t, max_side) if is_video(path) else open_image(path, max_side)


def face_crop(im, box, size=160):
    """Square crop around a face box (fractions), with some margin, as a PIL image."""
    W, H = im.size
    x, y, w, h = box[0] * W, box[1] * H, box[2] * W, box[3] * H
    cx, cy, s = x + w / 2, y + h / 2, max(w, h) * 1.6
    crop = im.crop((int(cx - s / 2), int(cy - s / 2), int(cx + s / 2), int(cy + s / 2)))
    crop.thumbnail((size, size))
    return crop


# ----------------------------------------------------------------- cache
class _ArraysOnly(pickle.Unpickler):
    """Reads caches made by older versions, refusing anything that isn't a plain numpy array."""
    OK = {("numpy", "ndarray"), ("numpy", "dtype"), ("_codecs", "encode"),
          ("numpy.core.multiarray", "_reconstruct"), ("numpy._core.multiarray", "_reconstruct"),
          ("numpy.core.numeric", "_frombuffer"), ("numpy._core.numeric", "_frombuffer")}

    def find_class(self, module, name):
        if (module, name) not in self.OK:
            raise pickle.UnpicklingError("not allowed")
        return super().find_class(module, name)


def load_cache(folder):
    """{relative path: Entry}"""
    try:
        with np.load(os.path.join(folder, CACHE_NAME), allow_pickle=False) as z:
            meta = json.loads(z["meta"].tobytes().decode("utf-8"))
            if meta["version"] == CACHE_VERSION:
                embs, boxes, times = z["embs"], z["boxes"], z["times"]
                out, i, k = {}, 0, 0
                for key, size, mtime, n, video, taken, hsh, w, h, dur in meta["files"]:
                    out[key] = Entry((size, mtime), embs[i:i + n], boxes[i:i + n],
                                     times[k:k + n] if video else EMPTY_T, taken, hsh, w, h, dur)
                    i += n
                    k += n if video else 0
                return out
    except Exception:
        pass
    try:
        with open(os.path.join(folder, OLD_CACHE_NAME), "rb") as f:
            data = _ArraysOnly(f).load()
        if data.get("version") == 3:
            return {k: Entry(tuple(e[0]), e[1], e[2], full=False) for k, e in data["entries"].items()}
    except Exception:
        pass
    return {}


def in_photos_library(path):
    """Inside the library of Apple's Photos app? Deleting or adding files there would damage it: it is never opened."""
    return any(part.lower().endswith(".photoslibrary") for part in os.path.abspath(path).split(os.sep))


def find_caches(folder):
    """Files with face data in this folder, and in the folders inside it (they may have been searched on their own)."""
    names = {n + end for n in (CACHE_NAME, OLD_CACHE_NAME) for end in ("", ".tmp")}
    return [os.path.join(root, fn) for root, _, files in os.walk(folder) for fn in files if fn in names]


def can_cache(folder):
    """Can we write in this folder?"""
    p = os.path.join(folder, CACHE_NAME) + ".tmp"
    try:
        open(p, "wb").close()
        os.remove(p)
        return True
    except OSError:
        return False


def low_priority():
    """The calling thread only uses the processor when nothing else needs it."""
    try:
        if IS_WIN:
            k = ctypes.WinDLL("kernel32")
            k.GetCurrentThread.restype = ctypes.c_void_p
            k.SetThreadPriority(ctypes.c_void_p(k.GetCurrentThread()), -2)       # THREAD_PRIORITY_LOWEST
        elif not IS_MAC:
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)
    except (OSError, AttributeError):
        pass


def save_cache(folder, entries):
    p = os.path.join(folder, CACHE_NAME)
    try:
        items = [(k, e) for k, e in entries.items() if e.full]
        meta = {"version": CACHE_VERSION, "files": [
            [k, e.sig[0], e.sig[1], len(e.embs), bool(len(e.times)), e.taken, e.hash, e.w, e.h, e.dur]
            for k, e in items]}
        tmp = p + ".tmp"
        with open(tmp, "wb") as f:
            np.savez(f, meta=np.frombuffer(json.dumps(meta).encode("utf-8"), np.uint8),
                     embs=np.concatenate([EMPTY_EMB] + [e.embs for _, e in items]),
                     boxes=np.concatenate([EMPTY_BOX] + [e.boxes for _, e in items]),
                     times=np.concatenate([EMPTY_T] + [e.times for _, e in items]))
        os.replace(tmp, p)
        if IS_WIN:
            ctypes.windll.kernel32.SetFileAttributesW(p, 2)  # hidden
        old = os.path.join(folder, OLD_CACHE_NAME)      # replaced by the new one
        if os.path.exists(old):
            os.remove(old)
    except Exception:
        pass  # read-only folder etc. -- just skip caching


# ----------------------------------------------------------------- files
def list_images(folder, recursive, videos=False):
    if in_photos_library(folder):
        return
    exts = IMAGE_EXT | VIDEO_EXT if videos else IMAGE_EXT
    if recursive:
        for root, dirs, files in os.walk(folder):
            dirs[:] = [d for d in dirs if not d.lower().endswith(".photoslibrary")
                       and not os.path.exists(os.path.join(root, d, OUTPUT_MARKER))]
            for fn in files:
                if os.path.splitext(fn)[1].lower() in exts:
                    yield os.path.join(root, fn)
    else:
        for fn in os.listdir(folder):
            p = os.path.join(folder, fn)
            if os.path.isfile(p) and os.path.splitext(fn)[1].lower() in exts:
                yield p


def make_matched_dir(folder):
    """Create folder/matched, or matched1, matched2, ... if it already exists."""
    d = os.path.join(folder, "matched")
    k = 1
    while os.path.exists(d):
        d = os.path.join(folder, f"matched{k}")
        k += 1
    os.makedirs(d)
    marker = os.path.join(d, OUTPUT_MARKER)
    open(marker, "w").close()
    if IS_WIN:
        ctypes.windll.kernel32.SetFileAttributesW(marker, 2)  # hidden
    return d


def copy_files(paths, dest):
    n = 0
    for p in paths:
        base, ext = os.path.splitext(os.path.basename(p))
        target = os.path.join(dest, base + ext)
        k = 1
        while os.path.exists(target):
            target = os.path.join(dest, f"{base}_{k}{ext}")
            k += 1
        try:
            shutil.copy2(p, target)
            n += 1
        except OSError:
            pass
    return n


def delete_files(paths):
    """Move files to the Recycle Bin / Trash (restorable). Returns the set of paths that are gone."""
    paths = list(paths)
    if not paths:
        return set()
    if IS_WIN:
        from ctypes import wintypes

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT),
                        ("pFrom", ctypes.c_void_p), ("pTo", ctypes.c_void_p),
                        ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", wintypes.BOOL),
                        ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", ctypes.c_void_p)]

        buf = ctypes.create_unicode_buffer("\0".join(os.path.abspath(p) for p in paths) + "\0")
        op = SHFILEOPSTRUCTW()
        op.wFunc = 3                                   # FO_DELETE
        op.pFrom = ctypes.addressof(buf)
        op.fFlags = 0x40 | 0x10 | 0x04 | 0x400         # ALLOWUNDO(recycle) | NOCONFIRMATION | SILENT | NOERRORUI
        ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    else:
        # Linux / macOS: move to the Trash, never delete permanently.
        try:
            from send2trash import send2trash
        except ImportError:
            send2trash = None
        gio = shutil.which("gio")
        last_error = None
        for p in paths:
            try:
                if send2trash:
                    send2trash(p)
                elif gio:
                    subprocess.run([gio, "trash", p], check=True, capture_output=True)
                else:
                    raise OSError("No way to move files to the Trash (install the 'send2trash' package).")
            except Exception as e:
                last_error = e
        if last_error is not None and all(os.path.exists(p) for p in paths):
            raise last_error
    return {p for p in paths if not os.path.exists(p)}


def open_with_system(path):
    """Open a file or folder with the system's default program."""
    try:
        if IS_WIN:
            os.startfile(path)
        elif IS_MAC:
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception:
        pass


def reveal(path):
    """Show a file selected in the file manager (Windows), or open its folder."""
    if IS_WIN and os.path.isfile(path):
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
    elif IS_MAC and os.path.isfile(path):
        subprocess.Popen(["open", "-R", path])
    else:
        open_with_system(path if os.path.isdir(path) else os.path.dirname(path))
