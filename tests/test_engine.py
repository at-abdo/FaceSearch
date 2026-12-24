"""Photos, dates, cache, copy and delete - and the two face models on real portraits."""
import common
import os
import pickle
import shutil
import time
import unittest

import cv2
import numpy as np
from PIL import Image

import analysis as A
import engine as E


class Faces(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.e = {n: E.analyze(common.photo(n)) for n in
                 ("rembrandt_1", "rembrandt_2", "rembrandt_3", "mona_lisa", "pearl_earring")}

    def score(self, a, b):
        return float((self.e[a].embs @ self.e[b].embs.T).max())

    def test_one_face_each(self):
        for n, e in self.e.items():
            self.assertEqual(len(e.embs), 1, n)

    def test_same_person_beats_other_people(self):
        same = min(self.score("rembrandt_1", "rembrandt_2"), self.score("rembrandt_1", "rembrandt_3"),
                   self.score("rembrandt_2", "rembrandt_3"))
        other = max(self.score(r, o) for r in ("rembrandt_1", "rembrandt_2", "rembrandt_3")
                    for o in ("mona_lisa", "pearl_earring"))
        self.assertGreater(same, 0.40)          # the app's default setting
        self.assertLess(other, 0.40)


class Files(unittest.TestCase):
    def test_dates(self):
        d = common.folder("dates")
        ex = Image.Exif()
        ex.get_ifd(0x8769)[36867] = "2019:06:15 10:00:00"
        Image.new("RGB", (60, 60)).save(d + "/camera.jpg", exif=ex)
        Image.new("RGB", (60, 60)).save(d + "/IMG-20220310-WA0001.jpg")
        year = lambda n: time.localtime(E.analyze(os.path.join(d, n)).taken)[0]
        self.assertEqual(year("camera.jpg"), 2019)
        self.assertEqual(year("IMG-20220310-WA0001.jpg"), 2022)

    def test_heic(self):
        self.assertTrue(E.HEIC, "pillow-heif is missing")
        p = os.path.join(common.folder("heic"), "iphone.heic")
        Image.open(common.photo("rembrandt_2")).save(p)
        self.assertEqual(len(E.analyze(p).embs), 1)

    def test_video_moments(self):
        p = os.path.join(common.folder("video"), "clip.mp4")
        face = cv2.resize(cv2.imread(common.photo("rembrandt_2")), (360, 420))
        w = cv2.VideoWriter(p, cv2.VideoWriter_fourcc(*"mp4v"), 5, (360, 420))
        self.assertTrue(w.isOpened())
        for i in range(50):                     # the face is there from second 5 to 10
            w.write(face if i >= 25 else np.full_like(face, 40))
        w.release()
        e = E.analyze(p)
        self.assertGreater(len(e.embs), 0)
        self.assertGreaterEqual(min(e.times), 4)

    def test_copy_keeps_both_when_names_clash(self):
        d = common.folder("copy")
        for sub, data in (("a", b"1"), ("b", b"2")):
            os.makedirs(os.path.join(d, sub))
            with open(os.path.join(d, sub, "x.jpg"), "wb") as f:
                f.write(data)
        out = E.make_matched_dir(d)
        self.assertEqual(E.copy_files([d + "/a/x.jpg", d + "/b/x.jpg"], out), 2)
        self.assertTrue(os.path.exists(d + "/a/x.jpg"))
        self.assertEqual(os.path.basename(E.make_matched_dir(d)), "matched1")
        self.assertEqual(len(list(E.list_images(d, True))), 2)      # copies are not searched again

    @unittest.skipUnless(os.environ.get("CI"), "puts a file in the real Recycle Bin: only on GitHub")
    def test_delete_moves_the_file_away(self):
        p = os.path.join(os.path.expanduser("~"), "facesearch-test.jpg")
        shutil.copy(common.photo("mona_lisa"), p)
        self.assertEqual(E.delete_files([p]), {p})
        self.assertFalse(os.path.exists(p))


class Cache(unittest.TestCase):
    def test_round_trip(self):
        d = common.folder("cache")
        shutil.copy(common.photo("mona_lisa"), d)
        e = E.analyze(os.path.join(d, "mona_lisa.jpg"))
        e.sig = (123, 456)                      # size and date, filled in by the search
        E.save_cache(d, {"mona_lisa.jpg": e})
        back = E.load_cache(d)["mona_lisa.jpg"]
        np.testing.assert_allclose(back.embs, e.embs, atol=1e-3)
        self.assertEqual((tuple(back.sig), back.w, back.h), (e.sig, e.w, e.h))

    def test_hostile_cache_is_not_run(self):
        d = common.folder("hostile")
        target = os.path.join(d, "hacked")

        class Bad:
            def __reduce__(self):
                return os.mkdir, (target,)
        with open(os.path.join(d, ".facesearch_cache.pkl"), "wb") as f:
            pickle.dump({"version": 3, "entries": {"a": Bad()}}, f)
        self.assertEqual(E.load_cache(d), {})
        self.assertFalse(os.path.exists(target))

    def test_damaged_cache(self):
        d = common.folder("damaged")
        with open(os.path.join(d, ".facesearch_cache.npz"), "wb") as f:
            f.write(b"PK broken")
        self.assertEqual(E.load_cache(d), {})


class Grouping(unittest.TestCase):
    def test_groups_are_pure(self):
        r = np.random.default_rng(0)
        c = r.normal(size=(20, 128))
        c /= np.linalg.norm(c, axis=1)[:, None]
        who = np.repeat(np.arange(20), 15)
        x = c[who] + r.normal(size=(300, 128)) * .05
        x = (x / np.linalg.norm(x, axis=1)[:, None]).astype(np.float32)
        groups = A.cluster(x)
        self.assertEqual(len(groups), 20)
        self.assertTrue(all(len(set(who[g])) == 1 for g in groups))


if __name__ == "__main__":
    unittest.main()
