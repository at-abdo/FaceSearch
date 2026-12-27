""""Erase all face data" leaves nothing behind and touches nothing else, and reports contain nothing personal."""
import common
import json
import os
import shutil
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

import engine as E
import face_search as F
import report


class Base(unittest.TestCase):
    def setUp(self):
        self.data = common.folder("data")
        env = mock.patch.dict(os.environ, {k: self.data for k in ("LOCALAPPDATA", "XDG_DATA_HOME", "HOME")})
        env.start()
        self.addCleanup(env.stop)
        self.app = F.FaceSearchApp()

    def files(self, folder):
        return sorted(os.path.relpath(os.path.join(r, f), folder).replace("\\", "/")
                      for r, _, fs in os.walk(folder) for f in fs)


class Erase(Base):
    def setUp(self):
        super().setUp()
        self.album = common.folder("album")
        self.trip = os.path.join(self.album, "trip")
        os.mkdir(self.trip)
        shutil.copy(common.photo("rembrandt_2"), self.album)
        shutil.copy(common.photo("rembrandt_3"), self.trip)
        self.old = common.folder("old")
        shutil.copy(common.photo("mona_lisa"), self.old)
        self.photos = {d: self.files(d) for d in (self.album, self.old)}

        app = self.app
        app.add_folder(self.trip)                      # searched on its own, by an older version that kept no list
        self.search()
        app.remove_folder(self.trip)
        app.read.remove(self.trip)
        app.add_folder(self.old)                       # searched, then no longer chosen
        self.search()
        app.remove_folder(self.old)
        app.add_folder(self.album)
        self.search()
        app.save_person("Rembrandt")
        app.answers.add(app.groups[0]["refs"][0]["feat"], app.groups[0]["refs"][0]["feat"], False)
        ids = list(app.items)
        app.library.favorite(app.lib_entries(ids), [], True)
        app.library.create_category("Museum")
        app.start_people()
        app.scan_thread.join(60)

    def search(self):
        if not self.app.groups[0]["refs"]:
            self.assertTrue(self.app.add_ref(common.photo("rembrandt_1"), "x"))
        self.app.start_search({})
        self.app.scan_thread.join(60)
        self.assertEqual(self.app.jobs["search"]["phase"], "done")

    def data_dir(self):
        return F.app_data_dir()

    def test_everything_is_erased_and_the_rest_stays(self):
        for d in (self.album, self.trip, self.old):
            self.assertIn(E.CACHE_NAME, os.listdir(d))
        before = self.app.privacy()
        self.assertEqual((before["people"], before["recent"], before["answers"], before["folders"]), (1, 1, 1, 2))
        self.assertTrue(self.app.clusters)
        favorites = self.app.library.snapshot()["favorites"]
        self.assertTrue(favorites)

        self.assertEqual(self.app.erase_faces(), {"left": []})

        for d, photos in self.photos.items():
            self.assertEqual(self.files(d), photos)                 # the photos, and nothing else
        self.assertEqual(self.files(self.data_dir()), ["library.json", "settings.json"])
        with open(os.path.join(self.data_dir(), "library.json"), encoding="utf-8") as f:
            self.assertNotIn('"box"', f.read())
        for app in (self.app, F.FaceSearchApp()):                   # now, and after a restart
            p = app.privacy()
            self.assertEqual((p["people"], p["faces"], p["recent"], p["answers"], p["folders"], p["size"]), (0,) * 6)
            self.assertEqual(p["categories"], 1)
            self.assertEqual(app.library.snapshot()["favorites"], favorites)
            self.assertEqual(app.folders, [self.album])
            self.assertFalse(app.watch.on)                          # or it would read everything again
            self.assertEqual((app.items, app.clusters, app.dups, app.groups_public()[0]["refs"]), ({}, [], [], []))
        self.app.watch.look()
        self.assertNotIn(E.CACHE_NAME, os.listdir(self.album))
        self.search()                                               # and the app still works
        self.assertTrue(self.app.items)

    def test_not_during_a_search(self):
        self.app.busy = "search"
        with self.assertRaises(F.ApiError):
            self.app.erase_faces()
        self.assertEqual(self.app.privacy()["people"], 1)
        self.assertTrue(self.app.watch.on)

    def test_while_new_photos_are_read_in_the_background(self):
        for i in range(30):
            shutil.copy(common.photo("mona_lisa"), os.path.join(self.album, f"new{i}.jpg"))
        real, started = E.analyze, threading.Event()

        def slow(*a):
            started.set()
            time.sleep(.05)
            return real(*a)
        with mock.patch.object(E, "analyze", side_effect=slow):
            t = threading.Thread(target=self.app.watch.look)
            t.start()
            self.assertTrue(started.wait(20))
            self.app.erase_faces()
            t.join(20)
        self.assertNotIn(E.CACHE_NAME, os.listdir(self.album))      # not written again after the erase

    def test_a_disk_that_is_not_connected_is_reported_and_remembered(self):
        away = self.old + "-away"
        os.rename(self.old, away)
        self.assertEqual(self.app.erase_faces(), {"left": [self.old]})
        os.rename(away, self.old)
        app = F.FaceSearchApp()
        self.assertEqual(app.erase_faces(), {"left": []})
        self.assertEqual(self.files(self.old), self.photos[self.old])

    def test_a_file_that_cannot_be_deleted_is_reported(self):
        real, locked = os.remove, os.path.join(self.album, E.CACHE_NAME)

        def remove(p, *a, **k):
            if p == locked:
                raise PermissionError(13, "in use")
            return real(p, *a, **k)
        with mock.patch.object(os, "remove", remove):
            self.assertEqual(self.app.erase_faces(), {"left": [self.album]})
        self.assertEqual(self.app.erase_faces(), {"left": []})

    def test_other_files_in_the_data_folder_stay(self):
        mine = os.path.join(self.data_dir(), "people", "notes.txt")
        with open(mine, "w") as f:
            f.write("mine")
        self.app.erase_faces()
        self.assertTrue(os.path.isfile(mine))

    def test_pictures_kept_by_the_window(self):
        cache = os.path.join(self.data_dir(), "window", "Default", "Cache", "Cache_Data")
        os.makedirs(cache)
        F.clean_window_pictures(self.app)
        self.assertTrue(os.path.isdir(cache))                       # only after an erase
        self.app.erase_faces()
        app = F.FaceSearchApp()                                     # even if the app is closed in between
        F.clean_window_pictures(app)
        self.assertEqual(os.listdir(os.path.join(self.data_dir(), "window", "Default")), [])
        self.assertFalse(F.FaceSearchApp().clean_window)


class Report(Base):
    def test_nothing_personal(self):
        home = os.path.expanduser("~")
        user = os.path.basename(home)
        secrets = ["Fatima", "Holidays", "beach", "secret", user, "token123"]
        for text in (rf"cannot read C:\Users\{user}\My Holidays\beach day.jpg",
                     f"cannot open {home}/Holidays/beach.png now",
                     "bad person 'Fatima' in \"Holidays\"", "can't open 'Fatima's beach'", "Fatima beach 1.HEIC is damaged",
                     "KeyError: “Fatima”", f"user {user.upper()} not found", "mail Fatima@secret.org",
                     "Failed to fetch http://127.0.0.1:47821/api/people?t=token123"):
            got = report.clean(text)
            for s in secrets:
                self.assertNotIn(s.lower(), got.lower(), text)
        self.assertEqual(report.clean("index 5 is out of bounds for axis 0 with size 5"),
                         "index 5 is out of bounds for axis 0 with size 5")

    def test_errors_are_kept_with_their_place(self):
        folder = common.folder("Holidays Fatima")
        self.app.add_folder(folder)
        self.app.lang = "fr"
        for _ in range(3):
            try:
                open(os.path.join(folder, "beach.jpg"))
            except OSError as e:
                self.app.problems.add("search", e)
        try:
            raise ValueError(f"no face in {folder}/beach.jpg for 'Fatima'")
        except ValueError as e:
            self.app.problems.add("people", e)
        self.app.problems.add_window(f"TypeError: x is undefined ({folder})", "at a.b (http://127.0.0.1:1/main-ABC.js:1:234)")
        text = F.FaceSearchApp().report()                           # still there after a restart
        for s in ("Face Search " + F.app_version(), "Python", "3 times", "FileNotFoundError: 2", "test_privacy.py:", "main-ABC.js:1:234"):
            self.assertIn(s, text)
        self.assertIn("Language: fr", self.app.report())
        for s in ("Holidays", "Fatima", "beach", common.TMP, "127.0.0.1"):
            self.assertNotIn(s, text)

    def test_only_the_last_errors(self):
        for i in range(30):
            self.app.problems.add("x", ValueError(f"number {i}"))
        self.assertEqual(len(self.app.problems.list()), report.Problems.MAX)
        self.assertIn("number 29", self.app.problems.list()[0]["text"])

    def test_through_the_server(self):
        server = F.Server(("127.0.0.1", 0), None)
        port = server.server_address[1]
        server.RequestHandlerClass = F.make_handler(self.app, "t", port)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def call(method, path, body=None):
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/{path}", json.dumps(body or {}).encode() if method == "POST" else None,
                                         {"X-Token": "t"}, method=method)
            try:
                r = urllib.request.urlopen(req, timeout=30)
            except urllib.error.HTTPError as e:
                r = e
            with r:
                return r.status, r.headers, json.loads(r.read())

        with mock.patch.object(self.app, "results", side_effect=RuntimeError("engine stopped")):
            self.assertEqual(call("GET", "results")[0], 500)
        self.assertEqual(call("POST", "report", {"message": "TypeError: oops", "stack": ""})[0], 200)
        text = call("GET", "report")[2]["text"]
        self.assertIn("RuntimeError: engine stopped", text)
        self.assertIn("TypeError: oops", text)
        self.assertEqual(call("GET", "privacy")[2]["people"], 0)
        status, headers, body = call("POST", "privacy/erase")
        self.assertEqual((status, headers["Clear-Site-Data"], body), (200, '"cache"', {"left": []}))


if __name__ == "__main__":
    unittest.main()
