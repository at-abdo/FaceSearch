"""The Mac version. Most of it is checked on every system; the parts that need a Mac run on GitHub's Macs."""
import common
import json
import os
import plistlib
import shutil
import subprocess
import sys
import time
import unittest
from unittest import mock

import engine as E
import face_search as F
import mac_integration as M

ON_MAC = sys.platform == "darwin"


class PhotosLibrary(unittest.TestCase):
    """The library of Apple's Photos app must never be read or changed: deleting files there would damage it."""

    def setUp(self):
        self.dir = common.folder("pictures")
        self.lib = os.path.join(self.dir, "Photos Library.photoslibrary", "originals")
        os.makedirs(self.lib)
        shutil.copy(common.photo("mona_lisa"), self.lib)
        shutil.copy(common.photo("rembrandt_1"), self.dir)

    def test_never_read(self):
        self.assertEqual([os.path.basename(p) for p in E.list_images(self.dir, True)], ["rembrandt_1.jpg"])
        self.assertEqual(list(E.list_images(self.lib, True)), [])

    def test_cannot_be_chosen(self):
        app = F.FaceSearchApp()
        for d in (self.lib, os.path.dirname(self.lib)):
            with self.assertRaises(F.ApiError):
                app.add_folder(d)


class Dialogs(unittest.TestCase):
    def answer(self, text, code=0):
        return mock.patch.object(M.subprocess, "run", return_value=mock.Mock(stdout=text, returncode=code))

    def test_answers(self):
        n = os.path.normpath
        with self.answer("/Users/x/été/a b.jpg\n/Users/x/c.png\n\n"):
            self.assertEqual(M.dialog("files", "t"), [n("/Users/x/été/a b.jpg"), n("/Users/x/c.png")])
        with self.answer("/Users/x/Photos/\n"):
            self.assertEqual(M.dialog("folder", "t"), n("/Users/x/Photos"))
        with self.answer("/Users/x/album\n"):
            self.assertEqual(M.dialog("save", "t", "album.zip", ".zip"), n("/Users/x/album.zip"))
        with self.answer("", 1):
            self.assertEqual([M.dialog(k, "t", "a.zip", ".zip") for k in ("files", "folder", "save")], [[], None, None])

    def test_names_are_never_code(self):
        with self.answer("") as run:
            M.dialog("save", "t", 'a" & (do shell script "x") & ".zip', ".zip")
        args = run.call_args[0][0]
        self.assertNotIn("do shell script", args[2])
        self.assertIn("do shell script", args[4])


class Brew(unittest.TestCase):
    def test_path_that_survives_an_update(self):
        with mock.patch.object(os.path, "realpath", side_effect=lambda p: p):
            for prefix in ("/opt/homebrew", "/usr/local"):
                self.assertEqual(M.brew_app(prefix + "/Cellar/lqani/1.6.1/Lqani.app/Contents/Resources/app"),
                                 prefix + "/opt/lqani/Lqani.app")
            self.assertIsNone(M.brew_app("/Applications/Lqani.app/Contents/Resources/app"))

    def test_another_app_with_this_name_is_not_touched(self):
        home, data = common.folder("home"), common.folder("data")
        other = os.path.join(home, "Lqani.app")
        os.makedirs(os.path.join(other, "Contents"))
        with mock.patch.object(M, "shortcut_path", return_value=other), \
                mock.patch.object(M, "brew_app", return_value="/opt/x/Lqani.app"), \
                mock.patch.object(M, "make_shortcut") as make:
            M.ensure_installed("x", data)
            M.uninstall(data)
        make.assert_not_called()
        self.assertTrue(os.path.isdir(other))

    def test_not_forced_back(self):
        data, shortcut = common.folder("data"), os.path.join(common.folder("home"), "Lqani.app")
        with mock.patch.object(M, "shortcut_path", return_value=shortcut), \
                mock.patch.object(M, "brew_app", return_value="/opt/x/Lqani.app"), \
                mock.patch.object(M, "make_shortcut") as make:
            M.ensure_installed("x", data)
            M.ensure_installed("x", data)
        make.assert_called_once()

    def test_app_with_the_old_name_is_replaced(self):
        home, data = common.folder("home"), common.folder("data")
        for name, ours in (("Face Search.app", True), ("Another.app", False)):
            os.makedirs(os.path.join(home, "Applications", name, "Contents", "Resources"))
            if ours:
                open(os.path.join(home, "Applications", name, "Contents", "Resources", "target"), "w").close()
        with mock.patch.object(os.path, "expanduser", side_effect=lambda p: p.replace("~", home)), \
                mock.patch.object(M, "brew_app", return_value="/opt/x/Lqani.app"), \
                mock.patch.object(M, "make_shortcut") as make:
            M.ensure_installed("x", data)
        make.assert_called_once()
        self.assertEqual(os.listdir(os.path.join(home, "Applications")), ["Another.app"])

    def test_formula(self):
        d = common.folder("formula")
        for kind in ("AppleSilicon", "Intel"):
            with open(os.path.join(d, f"Lqani-mac-{kind}-9.9.9.zip"), "wb") as f:
                f.write(kind.encode())
        out = os.path.join(d, "Formula", "lqani.rb")
        os.makedirs(os.path.dirname(out))
        open(os.path.join(d, "Formula", "facesearch.rb"), "w").close()                  # the name before 1.6.1
        subprocess.run([sys.executable, os.path.join(common.ROOT, "packaging", "mac", "make_formula.py"), "9.9.9", "https://x/v9.9.9", out,
                        *(os.path.join(d, f) for f in os.listdir(d) if f.endswith(".zip"))], check=True)
        with open(out, encoding="utf-8") as f:
            text = f.read()
        for s in ("on_arm do\n    url \"https://x/v9.9.9/Lqani-mac-AppleSilicon-9.9.9.zip\"", "on_intel do", 'version "9.9.9"', "#{opt_prefix}"):
            self.assertIn(s, text)
        self.assertEqual(os.listdir(os.path.join(d, "Formula")), ["lqani.rb"])
        with open(os.path.join(d, "formula_renames.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"facesearch": "lqani"})


class Closing(unittest.TestCase):
    def test_the_page_says_when_it_closes(self):
        import threading
        import urllib.request
        app = F.FaceSearchApp()
        server = F.Server(("127.0.0.1", 0), None)
        port = server.server_address[1]
        server.RequestHandlerClass = F.make_handler(app, "t", port)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def post(path):
            urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/api/{path}?t=t", b"", method="POST")).close()
        post("bye")
        self.assertLess(time.time() - app.bye, 5)
        post("ping")                                                # another window, or the page was only reloaded
        self.assertIsNone(app.bye)


@unittest.skipUnless(ON_MAC, "needs a Mac")
class OnMac(unittest.TestCase):
    def test_shortcut(self):
        d = common.folder("app")
        real = os.path.join(d, "real", "Lqani.app")
        for p in ("MacOS", "Resources"):
            os.makedirs(os.path.join(real, "Contents", p))
        subprocess.run(["clang", "-o", os.path.join(real, "Contents", "MacOS", "Lqani"),
                        os.path.join(common.ROOT, "packaging", "mac", "launcher.c")], check=True)
        with open(os.path.join(real, "Contents", "Info.plist"), "wb") as f:
            plistlib.dump({"CFBundleIdentifier": "x.y", "CFBundleExecutable": "Lqani", "CFBundlePackageType": "APPL"}, f)
        open(os.path.join(real, "Contents", "Resources", "icon.icns"), "wb").close()
        py = os.path.join(real, "Contents", "Resources", "python", "bin")
        os.makedirs(py)
        with open(os.path.join(py, "python3"), "w") as f:
            f.write('#!/bin/sh\necho "$@"\nexit 7\n')
        os.chmod(os.path.join(py, "python3"), 0o755)
        shortcut = os.path.join(d, "Lqani.app")
        M.make_shortcut(real, shortcut)
        subprocess.run(["codesign", "--verify", "--strict", shortcut], check=True)
        for app in (real, shortcut):
            r = subprocess.run([os.path.join(app, "Contents", "MacOS", "Lqani"), "--token", "a b"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 7)
            self.assertEqual(r.stdout.strip(), f"-EsB {real}/Contents/Resources/app/face_search.py --token a b".replace("/var/", "/private/var/", 1)
                             if app == real and not real.startswith("/private") else f"-EsB {real}/Contents/Resources/app/face_search.py --token a b")


if __name__ == "__main__":
    unittest.main()
