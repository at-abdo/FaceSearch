"""Event photos: a guest gets their own photos and nothing else. Each test here is one line of docs/EVENT-SECURITY.md."""
import common
import http.client
import io
import json
import os
import re
import shutil
import socket
import sys
import threading
import time
import unittest
from unittest import mock

import cv2
import numpy as np
from PIL import Image

import engine as E
import events
import face_search as F

WEB = os.path.join(common.ROOT, "frontend", "public")
FAKE = """import sys, time
print("Available on the internet:\\n")
print({line!r}, flush=True)
time.sleep({secs})
"""


def data_of(path):
    with open(path, "rb") as f:
        return f.read()


class Events(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """Read the photos and load the models only once: much faster."""
        cls.ready = common.folder("ready")
        for n in ("rembrandt_2", "rembrandt_3", "mona_lisa", "pearl_earring"):
            shutil.copy(common.photo(n), cls.ready)
        entries = {}
        for n in os.listdir(cls.ready):
            st, entry = os.stat(os.path.join(cls.ready, n)), E.analyze(os.path.join(cls.ready, n))
            entry.sig = (st.st_size, int(st.st_mtime))
            entries[n] = entry
        E.save_cache(cls.ready, entries)
        engine, reader, lock = E.FaceEngine(), E.FaceEngine(), threading.Lock()     # one for the selfies, one for the photos
        faces = reader.faces

        def one_at_a_time(img):
            with lock:
                return faces(img)
        reader.faces = one_at_a_time
        cls.enterClassContext(mock.patch.object(E, "FaceEngine", lambda: engine))
        cls.enterClassContext(mock.patch.object(E, "thread_engine", lambda: reader))
        cls.enterClassContext(mock.patch.object(E, "WORKERS", 1))

    def setUp(self):
        self.data = common.folder("data")
        env = mock.patch.dict(os.environ, {k: self.data for k in ("LOCALAPPDATA", "XDG_DATA_HOME", "HOME")})
        env.start()
        self.addCleanup(env.stop)
        look = mock.patch.object(events, "LOOK_EVERY", 0.2)
        look.start()
        self.addCleanup(look.stop)
        port = mock.patch.object(events, "PORT", 0)
        port.start()
        self.addCleanup(port.stop)
        self.app = F.FaceSearchApp()
        self.ev = self.app.event
        self.ev.web_dir = WEB
        self.album = common.folder("wedding")
        shutil.copytree(self.ready, self.album, dirs_exist_ok=True)
        self.addCleanup(self.ev.stop)

    def open(self, **kw):
        self.app.start_event({"name": "Sara & Omar", "folder": self.album, "hours": 4, "online": False, **kw})
        self.until(lambda: len(self.ev.photos) == len(os.listdir(self.album)) - self.hidden() and not self.app.index_lock.locked())

    def hidden(self):
        return sum(n.startswith(".") for n in os.listdir(self.album))

    def until(self, done, secs=20):
        end = time.time() + secs
        while not done():
            self.assertLess(time.time(), end, "took too long")
            time.sleep(0.05)

    def ask(self, method, path, body=None, sid=None, key=True, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.ev.server.server_address[1], timeout=20)
        h = dict(headers or {})
        if key:
            h["X-Event"] = self.ev.key if key is True else key
        if sid:
            h["Cookie"] = f"{events.COOKIE}={sid}"
        try:
            c.request(method, path, body, h)
            r = c.getresponse()
            r.data = r.read()
            return r
        finally:
            c.close()

    def scan(self, name, **kw):
        """A guest takes a selfie. Returns (session, photo ids)."""
        r = self.ask("POST", "/api/selfie", data_of(common.photo(name)), **kw)
        self.assertEqual(r.status, 200, r.data)
        sid = re.match(re.escape(events.COOKIE) + r"=([\w-]+);", r.getheader("Set-Cookie"))[1]
        return sid, [p["id"] for p in json.loads(r.data)["photos"]]

    def names(self, sid):
        return {os.path.basename(p) for p in self.ev.guests[sid].photos.values()}

    # ------------------------------------------------------------ only their own photos
    def test_each_guest_gets_only_their_photos(self):
        self.open()
        lisa, a = self.scan("mona_lisa")
        girl, b = self.scan("pearl_earring")
        self.assertEqual(self.names(lisa), {"mona_lisa.jpg"})
        self.assertEqual(self.names(girl), {"pearl_earring.jpg"})
        self.assertEqual((len(a), len(b)), (1, 1))
        self.assertEqual(self.ask("GET", f"/photo/{a[0]}/full", sid=lisa).status, 200)

    def test_photo_of_another_guest_is_refused(self):
        self.open()
        lisa, a = self.scan("mona_lisa")
        girl, _ = self.scan("pearl_earring")
        for size in ("thumb", "full"):
            self.assertEqual(self.ask("GET", f"/photo/{a[0]}/{size}", sid=lisa).status, 200)       # now in the memory cache
            self.assertEqual(self.ask("GET", f"/photo/{a[0]}/{size}", sid=girl).status, 404)
            self.assertEqual(self.ask("GET", f"/photo/{a[0]}/{size}").status, 401)
            self.assertEqual(self.ask("GET", f"/photo/{a[0]}/{size}", sid="x" * 43).status, 401)

    def test_someone_who_is_in_no_photo_sees_nothing(self):
        os.remove(os.path.join(self.album, "mona_lisa.jpg"))
        self.open()
        self.assertEqual(self.scan("mona_lisa")[1], [])

    def test_answers_say_nothing_about_the_other_photos(self):
        self.open()
        sid, _ = self.scan("mona_lisa")
        for path in ("/api/photos", "/api/event"):
            text = self.ask("GET", path, sid=sid).data.decode()
            for secret in (self.album, "mona_lisa", "rembrandt", "pearl", ".jpg", self.ev.key):
                self.assertNotIn(secret, text)
        self.assertEqual(set(json.loads(self.ask("GET", "/api/photos", sid=sid).data)["photos"][0]), {"id", "w", "h"})

    def test_photo_replaced_by_someone_else(self):
        """Two memory cards can both hold an IMG_0001.jpg."""
        self.open()
        lisa, ids = self.scan("mona_lisa")
        for size in ("thumb", "full"):
            self.assertEqual(self.ask("GET", f"/photo/{ids[0]}/{size}", sid=lisa).status, 200)
        thumb = self.ask("GET", f"/photo/{ids[0]}/thumb", sid=lisa).data
        shutil.copy(common.photo("rembrandt_1"), os.path.join(self.album, "mona_lisa.jpg"))
        for size in ("thumb", "full"):
            self.assertEqual(self.ask("GET", f"/photo/{ids[0]}/{size}", sid=lisa).status, 404)
        man, _ = self.scan("rembrandt_1")
        self.until(lambda: self.ask("GET", "/api/photos", sid=man) and "mona_lisa.jpg" in self.names(man))
        new = next(i for i, p in self.ev.guests[man].photos.items() if p.endswith("mona_lisa.jpg"))
        self.assertNotEqual(self.ask("GET", f"/photo/{new}/thumb", sid=man).data, thumb)
        self.assertEqual(json.loads(self.ask("GET", "/api/photos", sid=lisa).data)["photos"], [])

    def test_new_photo_appears_and_deleted_photo_disappears(self):
        self.open()
        sid, ids = self.scan("mona_lisa")
        shutil.copy(common.photo("mona_lisa"), os.path.join(self.album, "later.jpg"))
        self.until(lambda: len(json.loads(self.ask("GET", "/api/photos", sid=sid).data)["photos"]) == 2)
        os.remove(os.path.join(self.album, "mona_lisa.jpg"))
        self.until(lambda: self.ask("GET", f"/photo/{ids[0]}/thumb", sid=sid).status == 404)

    # ------------------------------------------------------------ getting in
    def test_wrong_or_missing_key(self):
        self.open()
        selfie = data_of(common.photo("mona_lisa"))
        for key in (None, "", "x" * 22, self.ev.key[:-1], self.ev.key + "a", "é"):
            headers = {"X-Event": key.encode("latin-1").decode("latin-1")} if key else {}
            self.assertEqual(self.ask("GET", "/api/event", key=False, headers=headers).status, 403)
            self.assertEqual(self.ask("POST", "/api/selfie", selfie, key=False, headers=headers).status, 403)
        self.assertEqual(self.ev.guests, {})

    def test_secrets_are_long_and_random(self):
        self.open()
        a, b = self.scan("mona_lisa"), self.scan("mona_lisa")
        self.assertGreaterEqual(len(self.ev.key), 22)              # 128 bits
        self.assertGreaterEqual(len(a[0]), 43)                     # 256 bits
        self.assertNotEqual(a[0], b[0])
        self.assertNotEqual(a[1], b[1])                            # the same photo has another address for each guest

    def test_new_qr_code_locks_everyone_out(self):
        self.open()
        old = self.ev.key
        sid, ids = self.scan("mona_lisa")
        self.ev.renew()
        self.assertEqual(self.ask("GET", "/api/event", key=old).status, 403)
        self.assertEqual(self.ask("GET", f"/photo/{ids[0]}/full", sid=sid).status, 401)

    def test_new_qr_code_during_a_selfie(self):
        self.open()
        data = data_of(common.photo("mona_lisa"))
        turn = self.ev.check_key(self.ev.key)                      # the old code was still right when the selfie started
        self.ev.renew()
        with self.assertRaises(events.Refused) as e:
            self.ev.selfie(data, turn)
        self.assertEqual(e.exception.status, 403)
        turn = self.ev.check_key(self.ev.key)
        self.ev.stop()
        self.open()
        with self.assertRaises(events.Refused):
            self.ev.selfie(data, turn)
        self.assertEqual(self.ev.guests, {})

    def test_another_event_has_another_key(self):
        self.open()
        old = self.ev.key
        self.ev.stop()
        self.open()
        self.assertEqual(self.ev.key, old)                         # the same event again
        self.ev.stop()
        self.open(name="Another wedding")
        self.assertNotEqual(self.ev.key, old)

    def test_closes_on_time_while_photos_are_being_read(self):
        def slow(stop):
            stop.wait(30)
        with mock.patch.object(self.ev, "_look", slow):
            self.app.start_event({"name": "x", "folder": self.album, "hours": 4, "online": False})
            self.scan("mona_lisa")
            self.ev.ends = time.time() - 1
            self.until(lambda: not self.ev.on, 4)
        self.assertEqual(self.ev.guests, {})

    def test_event_closes_by_itself(self):
        self.open()
        sid, ids = self.scan("mona_lisa")
        self.ev.ends = time.time() - 1
        try:
            for r in (self.ask("GET", "/api/event"), self.ask("GET", f"/photo/{ids[0]}/full", sid=sid)):
                self.assertIn(r.status, (401, 410))
        except (OSError, AttributeError, http.client.HTTPException):
            pass                                                   # already closed
        self.until(lambda: not self.ev.on)

    def test_close_stops_the_server_and_forgets_the_guests(self):
        self.open()
        self.scan("mona_lisa")
        port = self.ev.server.server_address[1]
        self.ev.stop()
        self.assertEqual((self.ev.guests, self.ev.photos, len(self.ev.thumbs), self.ev.table), ({}, {}, 0, None))
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", port), 2).close()

    def test_never_opens_again_without_the_photographer(self):
        self.open()
        self.ev.stop()
        again = F.FaceSearchApp().event
        self.assertFalse(again.on)
        self.assertEqual(again.key, self.ev.key)                   # a printed QR code still works next time

    def test_guest_who_does_nothing_is_forgotten(self):
        self.open()
        sid, _ = self.scan("mona_lisa")
        self.ev.guests[sid].seen -= events.IDLE + 1
        self.assertEqual(self.ask("GET", "/api/photos", sid=sid).status, 401)
        self.until(lambda: not self.ev.guests)

    # ------------------------------------------------------------ the rest of the computer
    def test_only_this_computer_can_reach_the_server(self):
        self.open()
        self.assertEqual(self.ev.server.server_address[0], "127.0.0.1")

    def test_the_app_and_other_files_are_out_of_reach(self):
        self.open()
        sid, ids = self.scan("mona_lisa")
        with open(os.path.join(self.album, "secret.txt"), "w") as f:
            f.write("secret")
        for path in ("/api/state", "/api/people", "/api/results", "/api/privacy", "/api/event/stop", "/api", "/index.html", "/guest/", "/guest/guest.js",
                     "/secret.txt", "/mona_lisa.jpg", "/../face_search.py", "/..%2f..%2fface_search.py", "//etc/passwd", "/C:/Windows/win.ini",
                     "/guest.js/../../engine.py", "/.facesearch_cache.npz", "/photo/", "/photo/../thumb", f"/photo/{ids[0]}", f"/photo/{ids[0]}/raw",
                     f"/photo/{ids[0]}/full/../../../engine.py", "/photo/" + "A" * 22 + "/full", "/api/photos/" + ids[0]):
            r = self.ask("GET", path, sid=sid)
            self.assertEqual(r.status, 404, path)
            self.assertNotIn(b"secret", r.data)
        for path in ("/api/event/stop", "/api/event/start", "/api/delete", "/api/privacy/erase", "/api/event", "/"):
            self.assertEqual(self.ask("POST", path, b"{}", sid=sid).status, 404, path)
        for method in ("PUT", "DELETE", "PATCH", "OPTIONS", "TRACE"):
            self.assertEqual(self.ask(method, "/api/photos", sid=sid).status, 501, method)
        self.assertTrue(self.ev.on)

    def test_link_to_a_file_outside_the_folder(self):
        outside = os.path.join(common.folder("private"), "x.jpg")
        shutil.copy(common.photo("mona_lisa"), outside)
        self.open()
        sid, ids = self.scan("mona_lisa")
        real = os.path.realpath
        mine = self.ev.guests[sid].photos[ids[0]]
        with mock.patch.object(events.os.path, "realpath", lambda p: real(outside) if p == mine else real(p)):
            self.assertEqual(self.ask("GET", f"/photo/{ids[0]}/full", sid=sid).status, 404)

    # ------------------------------------------------------------ what is sent
    def test_hidden_details_are_removed(self):
        im = Image.open(common.photo("mona_lisa"))
        exif = Image.Exif()
        exif[0x010F], exif[0x0131] = "SecretCamera", "SecretSoftware"
        exif.get_ifd(0x8825)[1] = "N"
        exif.get_ifd(0x8825)[2] = (33.0, 34.0, 12.0)
        im.save(os.path.join(self.album, "gps.jpg"), exif=exif, comment=b"SecretComment", quality=95)
        self.assertIn(b"SecretCamera", data_of(os.path.join(self.album, "gps.jpg")))
        self.open()
        sid, ids = self.scan("mona_lisa")
        self.assertEqual(len(ids), 2)
        for i in ids:
            for size in ("thumb", "full", "full?save"):
                r = self.ask("GET", f"/photo/{i}/{size}", sid=sid)
                self.assertNotIn(b"Secret", r.data)
                out = Image.open(io.BytesIO(r.data))
                self.assertEqual(dict(out.getexif()), {})
                self.assertFalse({"comment", "icc_profile", "exif", "xmp"} & set(out.info))
                self.assertNotIn("gps", r.getheader("Content-Disposition") or "")

    def test_headers(self):
        self.open()
        sid, ids = self.scan("mona_lisa")
        for path in ("/", "/guest.js", "/api/event", f"/photo/{ids[0]}/thumb", "/nothing"):
            r = self.ask("GET", path, sid=sid)
            self.assertEqual(r.getheader("Cache-Control"), "no-store")
            self.assertEqual(r.getheader("X-Content-Type-Options"), "nosniff")
            self.assertEqual(r.getheader("Referrer-Policy"), "no-referrer")
            self.assertIn("frame-ancestors 'none'", r.getheader("Content-Security-Policy"))
            self.assertNotIn("unsafe", r.getheader("Content-Security-Policy"))
            self.assertIsNone(r.getheader("Access-Control-Allow-Origin"))
            self.assertEqual(r.getheader("Server"), "Lqani")       # not the version of Python
        cookie = self.ask("POST", "/api/selfie", data_of(common.photo("mona_lisa"))).getheader("Set-Cookie")
        for word in ("__Host-", "Secure", "HttpOnly", "SameSite=Strict", "Path=/"):
            self.assertIn(word, cookie)

    def test_page_has_no_outside_code(self):
        for name in ("index.html", "guest.js", "guest.css"):
            with open(os.path.join(WEB, "guest", name), encoding="utf-8") as f:
                text = f.read()
            self.assertNotRegex(text, r"https?://|innerHTML|insertAdjacentHTML|eval\(|localStorage|sessionStorage|document\.cookie|<script>|style=\"|onclick=\"")

    # ------------------------------------------------------------ selfies and face data
    def test_selfie_and_face_data_are_never_written(self):
        selfie = data_of(common.photo("rembrandt_1"))              # not one of the event's photos
        self.open()
        sid, _ = self.scan("rembrandt_1")
        feat = self.ev.guests[sid].feat
        self.assertEqual(feat.shape, (128,))
        time.sleep(0.6)
        self.app._save_settings()
        for root in (self.data, self.album):
            for r, _, fs in os.walk(root):
                for n in fs:
                    blob = data_of(os.path.join(r, n))
                    if n.endswith(".npz"):
                        with np.load(os.path.join(r, n)) as z:
                            self.assertFalse(len(z["embs"]) and (z["embs"] @ feat > 0.999).any())
                    self.assertNotIn(selfie[2000:2100], blob, n)
                    self.assertNotIn(feat.tobytes()[:32], blob, n)
        self.assertEqual(self.app.recent.list(), [])

    def test_photographer_sees_the_results_but_no_selfie(self):
        selfie = data_of(common.photo("rembrandt_1"))              # not one of the event's photos
        self.open()
        self.ev.tune(0.45, 0)                                       # two self-portraits are less alike than two photos
        sid, _ = self.scan("rembrandt_1")
        lisa, _ = self.scan("mona_lisa")
        b = io.BytesIO()
        Image.new("RGB", (300, 300)).save(b, "JPEG")
        self.assertEqual(self.ask("POST", "/api/selfie", b.getvalue()).status, 422)
        r = self.ev.results()
        names = {p["id"]: p["name"] for p in r["photos"]}
        self.assertEqual([(g["n"], {names[i] for i in g["photos"]}) for g in r["guests"]],
                         [(2, {"mona_lisa.jpg"}), (1, self.names(sid))])
        self.assertIn(names[r["guests"][1]["face"]], self.names(sid))
        self.assertEqual(r["refused"], {"noface": 1})
        self.assertEqual({p["name"]: p["guests"] for p in r["photos"]}["pearl_earring.jpg"], 0)
        for data in (self.ev.face_of(1), self.ev.own_picture(r["photos"][0]["id"], "thumb")):
            self.assertEqual(data[:2], b"\xff\xd8")
            self.assertNotIn(selfie[2000:2100], data)
        self.assertNotIn(self.album, json.dumps(r))
        self.assertNotIn("feat", json.dumps(r))
        # a new photo changes the result, even if the guest does nothing
        shutil.copy(common.photo("mona_lisa"), os.path.join(self.album, "again.jpg"))
        self.until(lambda: len(self.ev.results()["guests"][0]["photos"]) == 2)
        self.ask("POST", "/api/leave", b"", sid=lisa)
        self.assertEqual([g["n"] for g in self.ev.results()["guests"]], [1])
        with self.assertRaises(events.Refused):
            self.ev.face_of(2)
        self.ev.stop()
        self.assertEqual(self.ev.results(), {"photos": [], "guests": [], "names": {}, "refused": {}})

    def face(self, **like):
        """A made-up face. me: how alike it is to the selfie. Each other letter: a direction of its own."""
        v = np.zeros(128, np.float32)
        for k, x in like.items():
            v[0 if k == "me" else 1 + "abcdefgh".index(k)] = x
        self.faces = getattr(self, "faces", 9) + 1                  # the rest is like no other face
        v[self.faces] = max(0.0, 1 - float(v @ v)) ** 0.5
        return v

    def found(self, photos):
        """The photos that a guest receives. photos: {name: [(face, width)]}"""
        def entry(faces):
            return E.Entry((1, 1), np.stack([f for f, _ in faces]), np.array([[0.1, 0.1, w, w] for _, w in faces], np.float32), w=100, h=100)
        with self.ev.lock:
            self.ev.photos, self.ev.table = {n: entry(f) for n, f in photos.items()}, None
            g = events.Guest(self.face(me=1), 1)
            self.ev._match(g)
            return set(g.ids)

    def test_how_alike_a_face_must_be(self):
        self.open()
        sure = {"one": [(self.face(me=0.62, a=0.78), 0.1)], "two": [(self.face(me=0.62, a=0.77), 0.1)]}
        self.assertEqual(self.found(sure), {"one", "two"})
        for name, v, width, expected in (("clear", self.face(me=0.57), 0.1, True), ("stranger", self.face(me=0.53), 0.1, False),
                                         ("small", self.face(me=0.57), 0.02, False), ("small but sure", self.face(me=0.64), 0.02, True),
                                         ("like the sure photos", self.face(me=0.42, a=0.5), 0.1, True),
                                         ("small, a bit like the sure photos", self.face(me=0.42, a=0.46), 0.02, False),
                                         ("like the sure photos, not like the selfie", self.face(me=0.3, a=0.8), 0.1, False)):
            self.assertEqual("other" in self.found({**sure, "other": [(v, width)]}), expected, name)

    def test_one_mistake_doesnt_bring_all_the_photos_of_someone_else(self):
        """A stranger who looks like the guest in one photo: their other photos must not follow."""
        self.open()
        stranger = {f"s{i}": [(self.face(me=0.42, a=0.9), 0.1)] for i in range(5)}
        self.assertEqual(self.found({"mistake": [(self.face(me=0.6, a=0.79), 0.1)], **stranger}), {"mistake"})

    def test_person_beside_the_guest_is_not_the_guest(self):
        self.open()
        beside = (self.face(me=0.42, a=0.6, b=0.68), 0.1)
        guest = {"one": [(self.face(me=0.62, a=0.78), 0.1), beside], "two": [(self.face(me=0.62, a=0.77), 0.1)]}
        other = {"other": [(self.face(me=0.42, a=0.6, b=0.66), 0.1)]}
        self.assertEqual(self.found({**guest, **other}), {"one", "two"})
        guest["one"].pop()                                          # without that person, it would be accepted
        self.assertEqual(self.found({**guest, **other}), {"one", "two", "other"})

    def test_photographer_chooses_how_strict_it_is(self):
        self.open()
        photos = {"big": [(self.face(me=0.6), 0.1)], "small": [(self.face(me=0.66), 0.03)]}
        for match, face, expected in ((0.55, 0, {"big", "small"}), (0.55, 0.04, {"big"}), (0.65, 0, set()), (0.45, 0.12, set())):
            self.ev.tune(match, face)
            self.assertEqual(self.found(photos), expected, (match, face))
        for bad in ((0.3, 0), (0.9, 0), ("0.5", 0), (None, None), (float("nan"), 0), (0.55, 0.05), (True, 0)):
            self.assertRaises(ValueError, self.ev.tune, *bad)
        self.assertEqual((self.ev.match, self.ev.face), (0.45, 0.12))
        again = events.Event(self.app, self.ev.file, WEB)           # kept for the next event
        self.assertEqual((again.match, again.face), (0.45, 0.12))

    def test_stricter_setting_takes_photos_back_from_guests_already_here(self):
        self.open()
        sid, ids = self.scan("mona_lisa")
        self.assertTrue(ids)
        self.ev.tune(0.55, 0)
        self.assertEqual({p["id"] for p in self.ev.photos_of(sid)}, set(ids))
        with mock.patch.object(events, "MATCH_MAX", 1.1):           # so strict that nothing is alike enough
            self.ev.tune(1.05, 0)
        self.assertEqual(self.ev.photos_of(sid), [])
        self.assertEqual(self.ask("GET", f"/photo/{list(ids)[0]}/full", sid=sid).status, 404)
        self.assertIn(self.ask("POST", "/api/event/tune", b"{}", sid=sid).status, (403, 404, 405))

    def test_videos_give_pictures_of_the_right_person_only(self):
        p = os.path.join(self.album, "clip.mp4")
        lisa, man = (cv2.resize(cv2.imread(common.photo(n)), (360, 420)) for n in ("mona_lisa", "rembrandt_2"))
        w = cv2.VideoWriter(p, cv2.VideoWriter_fourcc(*"mp4v"), 5, (360, 420))
        for i in range(100):                                        # the man, then Lisa from second 10 to 20
            w.write(lisa if i >= 50 else man)
        w.release()
        self.open()
        self.until(lambda: self.ev.films)
        sid, ids = self.scan("mona_lisa")
        moments = {i: x for i, x in self.ev.guests[sid].photos.items() if isinstance(x, tuple)}
        self.assertTrue(1 <= len(moments) <= events.MOMENTS)
        for i, (path, t) in moments.items():
            self.assertEqual(path, p)
            self.assertGreaterEqual(t, 9)
            r = self.ask("GET", f"/photo/{i}/full", sid=sid)
            self.assertEqual((r.status, r.getheader("Content-Type"), r.data[:2]), (200, "image/jpeg", b"\xff\xd8"))
            self.assertLess(np.abs(np.asarray(Image.open(io.BytesIO(r.data)).convert("RGB"), int) - lisa[:, :, ::-1]).mean(), 20)
        other, _ = self.scan("pearl_earring")
        self.assertEqual(self.ask("GET", f"/photo/{next(iter(moments))}/full", sid=other).status, 404)
        info, r = self.ev.public(), self.ev.results()
        self.assertEqual((info["photos"], info["videos"], info["videosTodo"]), (4, 1, 0))
        self.assertEqual([(x["name"], x["guests"]) for x in r["photos"] if x["video"]], [("clip.mp4", 1)])
        self.ev.stop()                                              # it is not read again the next time
        with mock.patch.object(E, "analyze", side_effect=AssertionError):
            self.app.start_event({"name": "x", "folder": self.album, "hours": 4, "online": False})
            self.until(lambda: self.ev.films and len(self.ev.photos) == 5)
        time.sleep(0.5)
        self.assertIn(p, self.ev.photos)
        self.ev.stop()

    def test_guests_cant_see_the_results(self):
        self.open()
        sid, _ = self.scan("mona_lisa")
        self.ev.results()
        for path in ("/api/event/results", "/api/event/photo/0", "/api/event/face/1", "/api/event/photo/0?size=full", "/results"):
            self.assertEqual(self.ask("GET", path, sid=sid).status, 404, path)

    def test_leave_erases_the_guest(self):
        self.open()
        sid, ids = self.scan("mona_lisa")
        r = self.ask("POST", "/api/leave", b"", sid=sid)
        self.assertEqual(r.status, 200)
        self.assertIn("Max-Age=0", r.getheader("Set-Cookie"))
        self.assertEqual(self.ev.guests, {})
        self.assertEqual(self.ask("GET", f"/photo/{ids[0]}/full", sid=sid).status, 401)

    def test_another_website_cant_act_for_a_guest(self):
        self.open()
        sid, _ = self.scan("mona_lisa")
        self.assertEqual(self.ask("POST", "/api/leave", b"", sid=sid, key=False).status, 403)
        self.assertIn(sid, self.ev.guests)
        self.assertEqual(self.ask("POST", "/api/leave", b"", sid=sid, key="x").status, 403)
        self.assertIn(sid, self.ev.guests)

    def test_erase_all_face_data_closes_the_event(self):
        self.open()
        self.scan("mona_lisa")
        self.assertIn(self.album, self.app.read)
        self.app.erase_faces()
        self.assertFalse(self.ev.on)
        self.assertEqual(self.ev.guests, {})
        self.assertFalse(os.path.exists(os.path.join(self.album, E.CACHE_NAME)))

    # ------------------------------------------------------------ bad selfies and attacks
    def test_bad_selfies(self):
        self.open()
        im = Image.open(common.photo("mona_lisa")).convert("RGB")
        two = Image.new("RGB", (im.width * 2, im.height))
        two.paste(im, (0, 0))
        two.paste(im, (im.width, 0))
        far = Image.new("RGB", (im.width * 5, im.height * 5), "gray")
        far.paste(im, (im.width * 2, im.height * 2))
        for picture, code in ((two, "many"), (far, None), (Image.new("RGB", (300, 300), "gray"), "noface")):
            b = io.BytesIO()
            picture.thumbnail((1200, 1200))
            picture.save(b, "JPEG", quality=92)
            r = self.ask("POST", "/api/selfie", b.getvalue())
            self.assertEqual(r.status, 422)
            self.assertIn(json.loads(r.data)["error"], (code,) if code else ("small", "noface"))
        for junk in (b"", b"junk", b"\xff\xd8\xff" + b"0" * 500, b"GIF89a" + b"0" * 99, b"%PDF-1.4"):
            r = self.ask("POST", "/api/selfie", junk)
            self.assertEqual((r.status, json.loads(r.data)["error"]), (400, "picture"))
        self.assertEqual(self.ev.guests, {})

    def test_huge_pictures(self):
        self.open()
        b = io.BytesIO()
        Image.new("L", (9000, 9000)).save(b, "JPEG")               # small file, 81 million pixels
        self.assertLess(len(b.getvalue()), events.MAX_SELFIE)
        self.assertEqual(self.ask("POST", "/api/selfie", b.getvalue()).status, 400)
        s = socket.create_connection(self.ev.server.server_address, 10)
        s.sendall(f"POST /api/selfie HTTP/1.1\r\nHost: x\r\nX-Event: {self.ev.key}\r\nContent-Length: 999999999\r\n\r\n".encode())
        self.assertIn(b" 413 ", s.recv(100))
        s.close()

    def test_strange_requests(self):
        self.open()
        for raw, want in ((b"POST /api/selfie HTTP/1.1\r\nHost: x\r\nX-Event: KEY\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n", b" 411 "),
                          (b"POST /api/selfie HTTP/1.1\r\nHost: x\r\nX-Event: KEY\r\nContent-Length: -5\r\n\r\n", b" 411 "),
                          (b"GET / HTTP/1.1\r\n" + b"X: 1\r\n" * 200 + b"\r\n", b" 431 "),
                          (b"GET /" + b"a" * 70000 + b" HTTP/1.1\r\n\r\n", b" 414 "),
                          (b"rubbish\r\n\r\n", b"error")):
            s = socket.create_connection(self.ev.server.server_address, 10)
            s.sendall(raw.replace(b"KEY", self.ev.key.encode()))
            got = b""
            try:
                while chunk := s.recv(4096):
                    got += chunk
            except ConnectionError:
                pass
            s.close()
            if got:                                                # Windows may drop the answer of a refused request
                self.assertIn(want, got)
            self.assertNotIn(b"Python", got)
        self.assertEqual(self.ask("GET", "/api/event").status, 200)       # still working

    def test_too_many_selfies(self):
        self.open()
        with mock.patch.object(events, "SELFIES_A_MINUTE", 2):
            self.scan("mona_lisa")
            self.scan("mona_lisa")
            r = self.ask("POST", "/api/selfie", data_of(common.photo("mona_lisa")))
            self.assertEqual((r.status, json.loads(r.data)["error"]), (429, "busy"))

    def test_new_guests_can_always_come_in(self):
        self.open()
        with mock.patch.object(events, "MAX_GUESTS", 2):
            first, _ = self.scan("mona_lisa")
            self.scan("mona_lisa")
            last, _ = self.scan("mona_lisa")
        self.assertEqual(len(self.ev.guests), 2)
        self.assertNotIn(first, self.ev.guests)
        self.assertIn(last, self.ev.guests)

    def test_selfie_made_to_block_the_computer(self):
        self.open()
        b = io.BytesIO()
        Image.new("L", (64, 64)).save(b, "JPEG", progressive=True)
        d = b.getvalue()
        i = d.rindex(b"\xff\xda")
        self.assertEqual(self.ask("POST", "/api/selfie", d[:i] + d[i:-2] * 400 + d[-2:]).status, 400)
        im = Image.open(common.photo("mona_lisa")).convert("RGB").resize((80, 120))
        crowd = Image.new("RGB", (800, 720))
        for x in range(10):
            for y in range(6):
                crowd.paste(im, (x * 80, y * 120))
        b = io.BytesIO()
        crowd.save(b, "JPEG", quality=95)
        with mock.patch.object(events, "Guest", side_effect=AssertionError):
            self.assertEqual(self.ask("POST", "/api/selfie", b.getvalue()).status, 422)

    def test_slow_requests_are_cut(self):
        with mock.patch.object(events, "READ_SECS", 0.5):
            self.open()
            s = socket.create_connection(self.ev.server.server_address, 5)
            s.sendall(f"POST /api/selfie HTTP/1.1\r\nHost: x\r\nX-Event: {self.ev.key}\r\nContent-Length: 1000\r\n\r\n".encode())
            start = time.time()
            try:
                while time.time() - start < 6:                     # one byte from time to time
                    s.sendall(b"x")
                    time.sleep(0.2)
            except OSError:
                pass
            s.close()
            self.assertLess(time.time() - start, 5)

    def test_a_request_hidden_in_another(self):
        """Through the public address, one connection may carry several people's requests: an answer must never go to the next one."""
        self.open()
        sid, ids = self.scan("mona_lisa")
        inner = f"GET /photo/{ids[0]}/full HTTP/1.1\r\nHost: x\r\nCookie: {events.COOKIE}={sid}\r\n\r\n"
        for first in (f"GET / HTTP/1.1\r\nHost: x\r\nContent-Length: {len(inner)}\r\n\r\n", "GET /guest.js HTTP/1.1\r\nHost: x\r\n\r\n",
                      "GET / HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n",
                      f"POST /api/leave HTTP/1.1\r\nHost: x\r\nX-Event: {self.ev.key}\r\nContent-Length: {len(inner)}\r\n\r\n"):
            s = socket.create_connection(self.ev.server.server_address, 10)
            s.sendall((first + inner).encode())
            got = b""
            try:
                while chunk := s.recv(65536):
                    got += chunk
            except ConnectionError:
                pass
            s.close()
            self.assertLessEqual(got.count(b"HTTP/1.1 "), 1, first)
            self.assertFalse(b"Content-Type: image/jpeg" in got, first)

    def test_blocking_without_the_key(self):
        self.open()
        for key in (None, "x" * 22):
            head = f"X-Event: {key}\r\n" if key else ""
            for path in ("/api/leave", "/api/selfie", "/other"):
                s = socket.create_connection(self.ev.server.server_address, 5)
                s.sendall(f"POST {path} HTTP/1.1\r\nHost: x\r\n{head}Content-Length: 1000000\r\n\r\n".encode())
                start = time.time()
                self.assertRegex(s.recv(100), rb" (403|404) ")     # at once, without waiting for the rest
                self.assertLess(time.time() - start, 2)
                s.close()

    def test_too_many_connections(self):
        with mock.patch.object(events, "MAX_CONNECTIONS", 5):
            self.open()
        held = [socket.create_connection(self.ev.server.server_address, 5) for _ in range(8)]
        time.sleep(0.3)
        with self.assertRaises((OSError, http.client.HTTPException)):
            self.ask("GET", "/")
        for s in held:
            s.close()
        time.sleep(0.5)
        self.assertEqual(self.ask("GET", "/").status, 200)

    def test_errors_say_nothing(self):
        self.open()
        sid, _ = self.scan("mona_lisa")
        with mock.patch.object(self.ev, "photos_of", side_effect=RuntimeError(self.album)):
            r = self.ask("GET", "/api/photos", sid=sid)
        self.assertEqual((r.status, json.loads(r.data)), (500, {"error": "bad"}))

    # ------------------------------------------------------------ the public address
    def tunnel(self, line, secs=30):
        script = os.path.join(common.folder("fake"), "tailscale.py")
        with open(script, "w", encoding="utf-8") as f:
            f.write(FAKE.format(line=line, secs=secs))
        with mock.patch.object(events, "find_tailscale", lambda: [sys.executable, script]):
            self.app.start_event({"name": "x", "folder": self.album, "hours": 4, "online": True})

    def test_public_address(self):
        self.tunnel("https://studio.tail1234.ts.net/")
        self.until(lambda: self.ev.public()["link"])
        self.assertEqual(self.ev.public()["link"], f"https://studio.tail1234.ts.net/#{self.ev.key}")
        proc = self.ev.tunnel.proc
        if sys.platform == "win32":
            self.assertTrue(self.ev.tunnel.job)
        self.assertTrue(self.app.status()["event"])
        self.ev.stop()
        self.assertIsNotNone(proc.poll())                          # Tailscale stops with the event
        self.assertFalse(self.app.status()["event"])

    def test_agreement_needed(self):
        self.tunnel("Funnel is not enabled. To enable, visit: https://login.tailscale.com/f/funnel?node=abc")
        self.until(lambda: self.ev.public()["approve"])
        self.assertEqual(self.ev.public()["approve"], "https://login.tailscale.com/f/funnel?node=abc")
        self.assertIsNone(self.ev.public()["link"])

    def test_tailscale_fails(self):
        self.tunnel("not logged in", 0)
        self.until(lambda: self.ev.public()["error"])
        self.assertIn("not logged in", self.ev.public()["error"])
        self.assertIsNone(self.ev.public()["link"])

    def test_wrong_choices(self):
        for change in ({"name": " "}, {"folder": ""}, {"folder": self.album + "x"}, {"hours": 9999}):
            with self.assertRaises(F.ApiError):
                self.app.start_event({"name": "x", "folder": self.album, "hours": 4, "online": False, **change})
        with mock.patch.object(events, "find_tailscale", lambda: None), self.assertRaises(F.ApiError):
            self.app.start_event({"name": "x", "folder": self.album, "hours": 4, "online": True})
        self.assertFalse(self.ev.on)


if __name__ == "__main__":
    unittest.main()
