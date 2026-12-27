"""Writes Formula/facesearch.rb, which Homebrew reads to install the app.
usage: make_formula.py VERSION URL_BASE OUT ZIP...     (URL_BASE: where the zips can be downloaded)"""
import hashlib
import os
import sys

TEMPLATE = '''# Written by packaging/mac/make_formula.py for each release: don't edit.
class Facesearch < Formula
  desc "Find every photo of someone in your folders, privately on your Mac"
  homepage "https://github.com/at-abdo/FaceSearch"
  version "{version}"
  license "MIT"

{urls}
  depends_on macos: :sequoia

  # the app stays exactly as it was built and tested
  skip_clean "Face Search.app"
  preserve_rpath

  def install
    # Homebrew may already have entered the only folder of the zip: "Face Search.app"
    (prefix/"Face Search.app").install Dir[File.directory?("Contents") ? "*" : "Face Search.app/*"]
    (bin/"facesearch").write <<~SH
      #!/bin/bash
      exec "#{{opt_prefix}}/Face Search.app/Contents/MacOS/Face Search" "$@"
    SH
  end

  def caveats
    <<~TEXT
      Start it with:  facesearch
      The first start also adds "Face Search" to the Applications folder of your
      home folder, so next time you can open it from Spotlight or Launchpad.

      Before you uninstall, run:  facesearch --uninstall
    TEXT
  end

  test do
    assert_match version.to_s, shell_output("#{{bin}}/facesearch --version")
  end
end
'''


def main():
    version, base, out, *zips = sys.argv[1:]
    urls = ""
    for kind, block in (("AppleSilicon", "on_arm"), ("Intel", "on_intel")):
        z = next((z for z in zips if f"-{kind}-" in os.path.basename(z)), None)
        if not z:
            continue
        with open(z, "rb") as f:
            sha = hashlib.sha256(f.read()).hexdigest()
        urls += f'  {block} do\n    url "{base}/{os.path.basename(z)}"\n    sha256 "{sha}"\n  end\n\n'
    if not urls:
        raise SystemExit("No Mac zip given.")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(TEMPLATE.format(version=version, urls=urls))


main()
