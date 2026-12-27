""""Is this the same person?": what is asked, and what the answers change."""
import common
import os
import unittest
from unittest import mock

import numpy as np

import analysis as A
import engine as E
import face_search as F

BOX = np.array([[.3, .3, .4, .4]], np.float32)


def unit(v):
    return (v / np.linalg.norm(v)).astype(np.float32)


def person(seed):
    return unit(np.random.default_rng(seed).normal(size=128))


def like(a, seed, cos):
    """A face whose likeness with `a` is exactly `cos`."""
    b = person(seed)
    return unit(cos * a + (1 - cos ** 2) ** .5 * unit(b - (a @ b) * a))


class Questions(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {k: common.folder("data") for k in ("LOCALAPPDATA", "XDG_DATA_HOME", "HOME")})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.young = person(1)
        self.old = like(self.young, 2, .49)                      # the same person, years later
        self.photos = {"young1": self.young, "young2": like(self.young, 3, .97),
                       "old1": self.old, "old2": like(self.old, 4, .97),
                       "stranger1": person(5), "stranger2": like(person(5), 6, .97)}
        self.app = self.start()

    def start(self):
        app = F.FaceSearchApp()
        app.folders = [common.TMP]

        def index(job, folders, videos, on_entry, **kw):
            for name, feat in self.photos.items():
                on_entry(common.TMP, os.path.join(common.TMP, name + ".jpg"), E.Entry((1, 1), feat[None], BOX))
        app._index = index
        app._samples = lambda c, n: [(f[2], b"jpg") for f in app._best_faces(c, n)]
        app.start_people()
        app.scan_thread.join()
        self.assertEqual(app.jobs["people"]["phase"], "done", app.jobs["people"])
        return app

    def group(self, name, app=None):
        app = app or self.app
        return next(c for c in app.clusters if any(os.path.basename(f[0]) == name + ".jpg" for f in c["faces"]))

    def ask(self, app=None):
        return (app or self.app).questions_public()

    def answer(self, said):
        q = self.ask()["items"][0]
        self.app.answer(q["a"], q["b"], said)

    def counts(self, app=None):
        return sorted(x["count"] for x in (app or self.app).clusters_public())

    def test_only_the_doubtful_pair_is_asked(self):
        q = self.ask()
        self.assertEqual(q["total"], 1)
        self.assertEqual({q["items"][0]["a"], q["items"][0]["b"]}, {self.group("young1")["id"], self.group("old1")["id"]})

    def test_yes_joins_the_groups_and_is_remembered(self):
        self.answer("yes")
        self.assertEqual((self.counts(), self.ask()["total"]), ([2, 4], 0))
        again = self.start()
        self.assertEqual((self.counts(again), self.ask(again)["total"]), ([2, 4], 0))

    def test_no_is_not_asked_again(self):
        self.answer("no")
        again = self.start()
        self.assertEqual((self.counts(again), self.ask(again)["total"]), ([2, 2, 2], 0))

    def test_not_sure_waits_for_the_next_time(self):
        self.answer("skip")
        self.assertEqual(self.ask()["total"], 0)
        self.assertEqual(self.ask(self.start())["total"], 1)

    def test_undo(self):
        for said in ("yes", "no", "skip"):
            self.answer(said)
            self.app.undo_answer()
            self.assertEqual((self.counts(), self.ask()["total"], self.app.answers.list()), ([2, 2, 2], 1, []), said)

    def test_yes_teaches_a_saved_person(self):
        pid, _ = self.app.save_person("Ahmed", cid=self.group("young1")["id"])
        q = self.ask()["items"][0]
        self.assertEqual((q["person"]["name"], q["b"]), ("Ahmed", self.group("old1")["id"]))
        before = len(self.app.people.get(pid)["samples"])
        self.answer("yes")
        self.assertGreater(len(self.app.people.get(pid)["samples"]), before)
        self.assertEqual(self.counts(), [2, 4])
        self.app.undo_answer()
        self.assertEqual((len(self.app.people.get(pid)["samples"]), self.counts()), (before, [2, 2, 2]))

    def test_no_teaches_a_saved_person(self):
        pid, _ = self.app.save_person("Ahmed", cid=self.group("young1")["id"])
        self.answer("no")
        no = self.app.answers.rejected(pid)
        refs = np.stack([self.app.people.feats[s] for s in self.app.people.get(pid)["samples"]])

        def score(name, rejected):
            return A.match(E.Entry((1, 1), self.photos[name][None], BOX), [refs], [], [rejected])["score"]
        self.assertGreater(score("old1", None), .4)              # found by mistake before the answer...
        self.assertEqual(score("old1", no), 0)                   # ...not after
        self.assertGreater(score("young2", no), .9)
        self.assertEqual(self.ask(self.start())["total"], 0)
        self.app.forget_person(pid)
        self.assertEqual(self.app.answers.list(), [])

    def test_damaged_answers_file(self):
        os.makedirs(os.path.dirname(self.app.answers.file), exist_ok=True)
        with open(self.app.answers.file, "wb") as f:
            f.write(b"PK broken")
        self.assertEqual(self.ask(self.start())["total"], 1)

    def test_more_photos_do_not_bring_strangers(self):
        refs = np.stack([like(self.young, s, .8) for s in range(20, 32)])
        faces = np.stack([person(s) for s in range(100, 3100)])
        plain = (faces @ refs.T).max(axis=1)
        self.assertLess((A.likeness(faces, refs) > .25).sum(), (plain > .25).sum())
        self.assertAlmostEqual(float(A.likeness(refs[:1], refs[:1])[0]), 1, places=5)


if __name__ == "__main__":
    unittest.main()
