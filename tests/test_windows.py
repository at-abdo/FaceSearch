"""Windows shortcuts of the portable version, in temporary folders (the real Start menu and Desktop are not touched)."""
import os
import shutil
import sys
import unittest
from unittest import mock

import common
import win_integration as W


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class OldName(unittest.TestCase):
    """The app was called "Face Search" before 1.6.1."""
    def setUp(self):
        self.menu, self.desktop, data = (common.folder(n) for n in ("menu", "desktop", "data"))
        self.app = os.path.join(common.folder("Portable é"), "app")
        os.makedirs(os.path.join(self.app, "python"))
        for p in (mock.patch.object(W, "_folder", side_effect=lambda c: self.menu if c == 0x02 else self.desktop),
                  mock.patch.object(W, "is_portable_bundle", return_value=True), mock.patch.object(W, "_register"),
                  mock.patch.object(sys, "executable", os.path.join(self.app, "python", "python.exe")),
                  mock.patch.dict(os.environ, {"LOCALAPPDATA": data})):
            p.start()
            self.addCleanup(p.stop)

    def old(self, folder, target=None):
        p = W._paths(self.app)
        W._make_shortcuts([os.path.join(folder, "Face Search.lnk")], dict(p, pythonw=target or p["pythonw"]))

    def test_shortcuts_get_the_new_name(self):
        self.old(self.menu)
        self.old(self.desktop)
        W.ensure_installed(self.app)
        self.assertEqual((os.listdir(self.menu), os.listdir(self.desktop)), (["Lqani.lnk"], ["Lqani.lnk"]))

    def test_same_folder_without_a_desktop_icon(self):
        W.ensure_installed(self.app)
        shutil.move(os.path.join(self.menu, "Lqani.lnk"), os.path.join(self.menu, "Face Search.lnk"))
        os.remove(os.path.join(self.desktop, "Lqani.lnk"))
        W.ensure_installed(self.app)
        self.assertEqual((os.listdir(self.menu), os.listdir(self.desktop)), (["Lqani.lnk"], []))

    def test_shortcut_of_the_installer_is_not_touched(self):
        self.old(self.menu, os.path.join(self.app, "Face Search.exe"))
        W.ensure_installed(self.app)
        self.assertEqual(sorted(os.listdir(self.menu)), ["Face Search.lnk", "Lqani.lnk"])


if __name__ == "__main__":
    unittest.main()
