"""Shared by all tests: a throw-away data folder (your own Face Search data is never touched)."""
import atexit
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PHOTOS = os.path.join(ROOT, "tests", "photos")
TMP = tempfile.mkdtemp(prefix="facesearch-tests-")
atexit.register(shutil.rmtree, TMP, ignore_errors=True)
os.environ["LOCALAPPDATA"] = os.environ["XDG_DATA_HOME"] = os.path.join(TMP, "data")
if sys.platform == "darwin":            # there, the data folder is always inside the home folder
    os.environ["HOME"] = os.path.join(TMP, "home")
    os.makedirs(os.environ["HOME"])
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def folder(name):
    return tempfile.mkdtemp(prefix=name + "-", dir=TMP)


def photo(name):
    return os.path.join(PHOTOS, name + ".jpg")
