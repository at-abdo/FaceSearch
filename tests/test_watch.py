"""New photos are read in the background, and never get in the way."""
import common
import os
import re
import shutil
import threading
import time
import unittest
from unittest import mock

import engine as E
import face_search as F
import watch


class Watching(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {k: common.folder("data") for k in ("LOCALAPPDATA", "XDG_DATA_HOME", "HOME")})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.dir = common.folder("watched")
        shutil.copy(common.photo("mona_lisa"), self.dir)
        self.app = F.FaceSearchApp()
        self.app.add_folder(self.dir)

    def look(self):
        """One look; returns the names of the photos that were read."""
        real, read = E.analyze, []

        def spy(path, *a):
            read.append(os.path.basename(path))
            return real(path, *a)
        with mock.patch.object(E, "analyze", side_effect=spy):
            self.app.watch.look()
        return read

    def test_only_new_photos_are_read(self):
        self.assertEqual(self.look(), ["mona_lisa.jpg"])
        self.assertIn("mona_lisa.jpg", E.load_cache(self.dir))
        self.assertEqual(self.look(), [])
        shutil.copy(common.photo("pearl_earring"), self.dir)
        self.assertEqual(self.look(), ["pearl_earring.jpg"])
        self.assertEqual(self.app.status()["phase"], "idle")        # no search was shown to the user

    def test_off(self):
        self.app.set_options({"watch": False})
        self.assertEqual(self.look(), [])
        self.assertFalse(F.FaceSearchApp().watch.on)                # remembered

    def test_read_only_folder_is_left_alone(self):
        with mock.patch.object(E, "can_cache", return_value=False):
            self.assertEqual(self.look(), [])
        self.assertEqual(self.look(), [])

    def test_a_search_goes_first(self):
        for i in range(40):
            shutil.copy(common.photo("mona_lisa"), os.path.join(self.dir, f"{i}.jpg"))
        real, started = E.analyze, threading.Event()

        def slow(*a):
            started.set()
            time.sleep(.05)
            return real(*a)
        with mock.patch.object(E, "analyze", side_effect=slow):
            t = threading.Thread(target=self.app.watch.look)
            t.start()
            self.assertTrue(started.wait(10))
            with self.app.lock:
                self.app._start("dups", lambda job, folders: self.app._index(job, folders, False, lambda *a: None))
            self.app.scan_thread.join(30)
            t.join(30)
        s = self.app.jobs["dups"]
        self.assertEqual((s["phase"], s["total"], s["stopped"]), ("done", 41, False))
        self.assertLess(s["cached"], 41)                            # it did not wait for the background to finish
        self.assertGreater(s["cached"], 0)                          # what the background had read is kept
        self.assertEqual(self.look(), [])

    def test_starts_by_itself_and_closes(self):
        with mock.patch.object(watch, "FIRST_SEC", .05):
            self.app.watch.start()
            end = time.time() + 20
            while not E.load_cache(self.dir) and time.time() < end:
                time.sleep(.05)
            self.app.watch.close()
        self.assertTrue(E.load_cache(self.dir))
        self.assertFalse(self.app.watch.thread.is_alive())


class FirstLaunch(unittest.TestCase):
    def test_welcome_is_for_new_users_only(self):
        data = common.folder("data")
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": data, "XDG_DATA_HOME": data, "HOME": data}):
            app = F.FaceSearchApp()
            self.assertFalse(app.welcomed)
            app.updates.set_auto(False)                             # saving something else doesn't count
            self.assertFalse(F.FaceSearchApp().welcomed)
            app.set_options({"welcomed": True})
            self.assertTrue(F.FaceSearchApp().welcomed)
            F.write_json(app.settings_file, {"folders": [], "recursive": True})     # from version 1.3 or older
            self.assertTrue(F.FaceSearchApp().welcomed)


class Packages(unittest.TestCase):
    def test_every_module_is_in_the_packages(self):
        mods = {n for n in os.listdir(common.ROOT) if n.endswith(".py")}
        only = {"build.bat": {"mac_integration.py"}, "build_linux.py": {"mac_integration.py", "win_integration.py"},
                "build_mac.py": {"win_integration.py"}}         # modules of the other systems
        for script in ("build.bat", os.path.join("packaging", "build_linux.py"), os.path.join("packaging", "build_mac.py")):
            with open(os.path.join(common.ROOT, script), encoding="utf-8", errors="replace") as f:
                have = set(re.findall(r"\w+\.py\b", f.read()))
            need = mods - only[os.path.basename(script)]
            self.assertEqual(need - have, set(), script)


if __name__ == "__main__":
    unittest.main()
