"""New-version notice: right comparison, and no contact without the user's yes."""
import common  # noqa: F401
import time
import unittest
from unittest import mock

import updates


class Versions(unittest.TestCase):
    def test_order(self):
        self.assertTrue(updates.newer("1.10.0", "1.9.9"))
        self.assertTrue(updates.newer("v1.3", "1.2.9"))
        self.assertFalse(updates.newer("1.2.1", "1.2.1"))
        self.assertFalse(updates.newer("1.2.0", "1.2.1"))

    def test_strange_values(self):
        for bad in (None, "", "latest", "1.2.3-beta", "1.2/../../x", 5):
            self.assertFalse(updates.newer(bad, "1.0.0"), bad)


class Asking(unittest.TestCase):
    def make(self, saved=None):
        return updates.Updates("1.2.1", saved, mock.Mock())

    def test_never_contacts_before_a_yes(self):
        with mock.patch("urllib.request.urlopen") as net:
            for saved in (None, {}, {"auto": False}, {"auto": "yes"}, "broken"):
                self.assertIsNone(self.make(saved).start_if_due())
            net.assert_not_called()

    def test_once_a_day(self):
        with mock.patch("updates.fetch_latest", return_value="1.3.0") as f:
            u = self.make({"auto": True, "checked": time.time() - 3600})
            self.assertIsNone(u.start_if_due())
            u = self.make({"auto": True, "checked": time.time() - 90000})
            u.start_if_due().join(5)
            self.assertEqual(f.call_count, 1)
            self.assertEqual(u.public()["available"], "1.3.0")
            self.assertEqual(u.public()["url"], "https://github.com/at-abdo/FaceSearch/releases/tag/v1.3.0")

    def test_offline_is_silent(self):
        with mock.patch("updates.fetch_latest", side_effect=OSError):
            u = self.make({"auto": True})
            u.start_if_due().join(5)
            self.assertIsNone(u.public()["available"])

    def test_notice_disappears_after_updating(self):
        self.assertIsNone(updates.Updates("1.3.0", {"latest": "1.3.0"}, None).public()["available"])

    def test_request_says_nothing_about_the_user(self):
        answer = mock.MagicMock()
        answer.__enter__.return_value.read.return_value = b'{"tag_name": "v1.3.0"}'
        with mock.patch("urllib.request.urlopen", return_value=answer) as net:
            self.assertEqual(updates.fetch_latest(), "1.3.0")
        req = net.call_args[0][0]
        self.assertEqual(req.full_url, updates.LATEST_URL)
        self.assertIsNone(req.data)
        self.assertEqual(dict(req.header_items()), {"User-agent": "FaceSearch", "Accept": "application/vnd.github+json"})


if __name__ == "__main__":
    unittest.main()
