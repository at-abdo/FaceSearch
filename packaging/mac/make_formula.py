"""Writes Formula/lqani.rb, which Homebrew reads to install the app, and formula_renames.json next to Formula:
the recipe was called "facesearch" before 1.6.1, and "brew upgrade" then moves those users to "lqani".
usage: make_formula.py VERSION URL_BASE OUT ZIP...     (URL_BASE: where the zips can be downloaded)"""
import hashlib
import json
import os
import sys

TEMPLATE = '''# Written by packaging/mac/make_formula.py for each release: don't edit.
class Lqani < Formula
  desc "Find every photo of someone in your folders, privately on your Mac"
  homepage "https://github.com/at-abdo/FaceSearch"
  version "{version}"
  license "MIT"

  depends_on macos: :sequoia

{urls}  # the app stays exactly as it was built and tested
  skip_clean "Lqani.app"
  preserve_rpath

  def install
    # Homebrew may already have entered the only folder of the zip: "Lqani.app"
    (prefix/"Lqani.app").install Dir[File.directory?("Contents") ? "*" : "Lqani.app/*"]
    (bin/"lqani").write <<~SH
      #!/bin/bash
      exec "#{{opt_prefix}}/Lqani.app/Contents/MacOS/Lqani" "$@"
    SH
    # Names before 1.6.1: the old icon and command still work, and the first start replaces the icon.
    prefix.install_symlink "Lqani.app" => "Face Search.app"
    bin.install_symlink "lqani" => "facesearch"
  end

  def caveats
    <<~TEXT
      Start it with:  lqani
      The first start also adds "Lqani" to the Applications folder of your
      home folder, so next time you can open it from Spotlight.

      Before you uninstall, run:  lqani --uninstall
    TEXT
  end

  test do
    assert_match version.to_s, shell_output("#{{bin}}/lqani --version")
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
    folder = os.path.dirname(os.path.abspath(out))
    with open(os.path.join(os.path.dirname(folder), "formula_renames.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"facesearch": "lqani"}, f, indent=2)
        f.write("\n")
    old = os.path.join(folder, "facesearch.rb")
    if os.path.exists(old):
        os.remove(old)


main()
