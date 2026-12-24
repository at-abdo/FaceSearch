"""The whole app through its local web server, as the window uses it."""
import common
import json
import os
import shutil
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from unittest import mock

from PIL import Image

import engine as E
import face_search as F

TOKEN = "test"


def fake_trash(paths):
    """Same promise as the Recycle Bin (gone from the folder, still recoverable), without touching yours."""
    bin_dir = common.folder("bin")
    for p in paths:
        shutil.move(p, bin_dir)
    return set(paths)


class AppTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.album = d = common.folder("album")
        for n in ("rembrandt_1", "rembrandt_2", "rembrandt_3", "mona_lisa", "pearl_earring"):
            shutil.copy(common.photo(n), d)
        a, b = Image.open(common.photo("rembrandt_2")), Image.open(common.photo("mona_lisa"))
        b = b.resize((round(b.width * a.height / b.height), a.height))
        both = Image.new("RGB", (a.width + b.width, a.height))
        both.paste(a, (0, 0))
        both.paste(b, (a.width, 0))
        both.save(os.path.join(d, "together.jpg"), quality=92)
        shutil.copy(common.photo("mona_lisa"), os.path.join(d, "mona_copy.jpg"))
        with open(os.path.join(d, "broken.jpg"), "wb") as f:
            f.write(b"not a photo")
        cls.app = F.FaceSearchApp()
        cls.app.dialogs_available = False
        cls.server = F.Server(("127.0.0.1", 0), None)
        cls.port = cls.server.server_address[1]
        cls.server.RequestHandlerClass = F.make_handler(cls.app, TOKEN, cls.port)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.post("folders", {"folder": d})

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    @classmethod
    def call(cls, method, path, body=None, headers=None):
        data = body if isinstance(body, bytes) else json.dumps(body or {}).encode() if method == "POST" else None
        req = urllib.request.Request(f"http://127.0.0.1:{cls.port}/{path}", data,
                                     {"X-Token": TOKEN, **(headers or {})}, method=method)
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read()

    @classmethod
    def post(cls, path, body=None, **kw):
        return json.loads(cls.call("POST", "api/" + path, body, **kw))

    @classmethod
    def get(cls, path):
        return json.loads(cls.call("GET", "api/" + path))

    def refused(self, status, method, path, body=None, headers=None):
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call(method, path, body, headers)
        self.assertEqual(e.exception.code, status)
        e.exception.close()

    def wait(self, job="search"):
        end = time.time() + 60
        while time.time() < end:
            s = self.get("status")
            j = s if job == "search" else s[job]
            if not s["busy"] and j["phase"] in ("done", "error"):
                self.assertEqual(j["phase"], "done", j)
                return j
            time.sleep(.05)
        self.fail("took too long")

    def setUp(self):
        self.post("groups/clear")

    def add_face(self, name, group=""):
        with open(common.photo(name), "rb") as f:
            return self.post("refs/upload?g=" + group, f.read(), headers={"X-Filename": name + ".jpg"})

    def found(self, at_least=0.4):
        self.post("search")
        self.wait()
        return {x["name"] for x in self.get("results")["items"] if x["score"] >= at_least and x["avoid"] < 0.4}

    # ------------------------------------------------------------------
    def test_search_finds_the_person(self):
        self.add_face("rembrandt_1")
        self.assertEqual(self.found(), {"rembrandt_1.jpg", "rembrandt_2.jpg", "rembrandt_3.jpg", "together.jpg"})

    def test_together_and_without(self):
        self.add_face("rembrandt_2")
        g = self.post("groups", {"mode": "with"})["groups"][1]["id"]
        self.add_face("mona_lisa", g)
        self.assertEqual(self.found(), {"together.jpg"})
        self.post(f"groups/{g}/mode", {"mode": "without"})
        got = self.found()
        self.assertIn("rembrandt_2.jpg", got)
        self.assertNotIn("together.jpg", got)

    def test_clear_all_and_undo(self):
        self.add_face("mona_lisa")
        self.assertEqual(self.post("groups/clear")["groups"][0]["refs"], [])
        self.assertEqual(len(self.post("groups/restore")["groups"][0]["refs"]), 1)

    def test_photo_without_a_face(self):
        import io
        b = io.BytesIO()
        Image.new("RGB", (300, 300), "green").save(b, "JPEG")
        r = self.post("refs/upload?g=", b.getvalue(), headers={"X-Filename": "tree.jpg"})
        self.assertEqual(r["noFace"], ["tree.jpg"])

    def test_people(self):
        g = self.add_face("rembrandt_2")["groups"][0]["id"]
        r = self.post("people", {"name": "Rembrandt", "group": g})
        self.assertEqual([p["name"] for p in r["saved"]], ["Rembrandt"])
        self.post("people/scan")
        self.wait("people")
        self.assertTrue(self.get("people")["found"])
        again = F.FaceSearchApp()               # what a restart would load
        self.assertEqual([p["name"] for p in again.people_public()], ["Rembrandt"])
        self.assertEqual(again.folders, self.app.folders)
        self.assertEqual(self.post(f"people/{r['id']}/delete")["saved"], [])

    def test_duplicates_then_delete(self):
        self.post("dups/scan")
        self.wait("dups")
        exact = [g for g in self.get("dups")["groups"] if g["kind"] == "exact"]
        self.assertEqual([{p["name"] for p in g["photos"]} for g in exact], [{"mona_lisa.jpg", "mona_copy.jpg"}])
        copy = next(p for p in exact[0]["photos"] if p["name"] == "mona_copy.jpg")
        path = os.path.join(self.album, "mona_copy.jpg")
        with mock.patch.object(E, "delete_files", side_effect=fake_trash) as trash:
            self.post("delete", {"ids": [copy["id"]]})
        self.assertEqual([os.path.normcase(p) for p in trash.call_args[0][0]], [os.path.normcase(path)])
        self.assertTrue(os.path.exists(os.path.join(self.album, "mona_lisa.jpg")))
        self.assertFalse([g for g in self.get("dups")["groups"] if g["kind"] == "exact"])
        shutil.copy(common.photo("mona_lisa"), path)

    def test_favorites_and_export(self):
        self.add_face("rembrandt_1")
        self.found()
        ids = [x["id"] for x in self.get("results")["items"] if x["score"] >= .4]
        self.post("library/favorite", {"ids": ids, "on": True})
        keys = self.app.library.snapshot()["favorites"]
        self.assertEqual(len(keys), len(ids))
        home = common.folder("home")
        os.makedirs(os.path.join(home, "Downloads"))
        with mock.patch.dict(os.environ, {"USERPROFILE": home, "HOME": home}):
            z = self.app.export(keys, "zip", "Été: 1/2")
            p = self.app.export(keys, "pdf", "Été")
        self.assertTrue(z["dest"].startswith(home), z)
        with zipfile.ZipFile(z["dest"]) as f:
            self.assertEqual(len(f.namelist()), len(ids))
            self.assertIsNone(f.testzip())
        with open(p["dest"], "rb") as f:
            self.assertTrue(f.read(5) == b"%PDF-")

    def test_only_this_window_can_use_it(self):
        self.refused(403, "GET", "api/state", headers={"X-Token": "wrong"})
        self.refused(403, "GET", "api/state", headers={"Host": "evil.example"})

    def test_updates_route(self):
        with mock.patch("updates.fetch_latest", return_value="999.0.0"):
            self.assertEqual(self.post("updates/check")["available"], "999.0.0")
        self.assertEqual(self.get("status")["update"]["available"], "999.0.0")
        with mock.patch("updates.fetch_latest", side_effect=OSError):
            self.refused(502, "POST", "api/updates/check")
        self.assertIs(self.post("updates", {"auto": False})["auto"], False)
        self.assertIs(F.FaceSearchApp().updates.auto, False)        # remembered after a restart


if __name__ == "__main__":
    unittest.main()
