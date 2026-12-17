"""
Face Search engine: image loading, face detection/recognition, per-folder cache,
and file helpers (copy, move to Recycle Bin/Trash, reveal in file manager).
No UI code here - the UI is the Angular app served by face_search.py.
"""
import os
import sys
import shutil
import pickle
import threading
import subprocess
import ctypes

import numpy as np
import cv2
from PIL import Image, ImageOps

# We run one image per CPU core ourselves, so each OpenCV call stays single-threaded.
cv2.setNumThreads(1)

if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(sys.executable)
    RES_DIR = getattr(sys, "_MEIPASS", APP_DIR)
else:
    APP_DIR = RES_DIR = os.path.dirname(os.path.abspath(__file__))

DET_MODEL = os.path.join(RES_DIR, "models", "face_detection_yunet_2023mar.onnx")
REC_MODEL = os.path.join(RES_DIR, "models", "face_recognition_sface_2021dec.onnx")
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff", ".jfif"}
CACHE_NAME = ".facesearch_cache.pkl"
CACHE_VERSION = 3                       # v3: also stores face boxes
OUTPUT_MARKER = ".facesearch_output"    # marks our "matched" folders so they're never re-scanned
MAX_SIDE = 1280                         # photos are shrunk to this before face detection
WORKERS = max(2, min(8, os.cpu_count() or 2))
IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
TRASH_NAME = "Recycle Bin" if IS_WIN else "Trash"
EMPTY_EMB = np.zeros((0, 128), np.float32)
EMPTY_BOX = np.zeros((0, 4), np.float32)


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


def analyze(path):
    """Worker-thread job: (embeddings, boxes) of one image."""
    try:
        return thread_engine().faces(to_bgr(open_image(path, MAX_SIDE)))
    except Exception:
        return EMPTY_EMB, EMPTY_BOX


def face_crop(im, box, size=160):
    """Square crop around a face box (fractions), with some margin, as a PIL image."""
    W, H = im.size
    x, y, w, h = box[0] * W, box[1] * H, box[2] * W, box[3] * H
    cx, cy, s = x + w / 2, y + h / 2, max(w, h) * 1.6
    crop = im.crop((int(cx - s / 2), int(cy - s / 2), int(cx + s / 2), int(cy + s / 2)))
    crop.thumbnail((size, size))
    return crop


# ----------------------------------------------------------------- cache
def load_cache(folder):
    try:
        with open(os.path.join(folder, CACHE_NAME), "rb") as f:
            data = pickle.load(f)
        if data.get("version") == CACHE_VERSION:
            return data["entries"]
    except Exception:
        pass
    return {}


def save_cache(folder, entries):
    p = os.path.join(folder, CACHE_NAME)
    try:
        tmp = p + ".tmp"
        with open(tmp, "wb") as f:
            pickle.dump({"version": CACHE_VERSION, "entries": entries}, f)
        os.replace(tmp, p)
        if IS_WIN:
            ctypes.windll.kernel32.SetFileAttributesW(p, 2)  # hidden
    except Exception:
        pass  # read-only folder etc. -- just skip caching


# ----------------------------------------------------------------- files
def list_images(folder, recursive):
    if recursive:
        for root, dirs, files in os.walk(folder):
            dirs[:] = [d for d in dirs if not os.path.exists(os.path.join(root, d, OUTPUT_MARKER))]
            for fn in files:
                if os.path.splitext(fn)[1].lower() in IMAGE_EXT:
                    yield os.path.join(root, fn)
    else:
        for fn in os.listdir(folder):
            p = os.path.join(folder, fn)
            if os.path.isfile(p) and os.path.splitext(fn)[1].lower() in IMAGE_EXT:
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
