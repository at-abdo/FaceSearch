"""Every text of the interface exists in French and in Arabic."""
import common
import os
import re
import unittest

APP = os.path.join(common.ROOT, "frontend", "src", "app")
STRING = r"'((?:[^'\\\n]|\\.)*)'|\"((?:[^\"\\\n]|\\.)*)\""


def read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


def strings(text):
    return {(a or b).replace("\\'", "'") for a, b in re.findall(STRING, text)}


def used():
    keys = set()
    for name in os.listdir(APP):
        if name.startswith("i18n") or not name.endswith((".ts", ".html")):
            continue
        src = read(APP, name)
        for m in re.finditer(r"\bt\(", src):
            depth, i = 1, m.end()
            while depth and i < len(src):
                depth += {"(": 1, ")": -1}.get(src[i], 0)
                i += 1
            keys |= strings(src[m.end():i - 1])
    keys |= set(re.findall(r'ApiError\(\d+, "([^"]+)"', read(common.ROOT, "face_search.py")))
    keys |= set(re.findall(r'ValueError\("([^"]+)"', read(common.ROOT, "events.py")))
    web = os.path.join(APP, "..", "web")                       # errors of the web version
    for name in os.listdir(web):
        keys |= set(re.findall(r"new Error\('([^']+)'", read(web, name)))
    keys -= {"1.0.0", ", "}
    # one lowercase word is a code value ('search', 'pdf'), not a text
    return {k for k in keys if len(k) > 1 and not re.fullmatch(r"[a-z]+[A-Za-z]*", k)}


class Translations(unittest.TestCase):
    def check(self, file, name):
        block = re.search(r"const " + name + r"\b.*?\n};", read(APP, file), re.S).group(0)
        have = {(a or b).replace("\\'", "'") for a, b in re.findall(r"^\s*(?:" + STRING + r")\s*:", block, re.M)}
        self.assertGreater(len(have), 100)
        self.assertEqual(sorted(used() - have), [])

    def test_french(self):
        self.check("i18n.ts", "FR")

    def test_arabic(self):
        self.check("i18n-ar.ts", "AR")


if __name__ == "__main__":
    unittest.main()
