# Written by packaging/mac/make_formula.py for each release: don't edit.
class Lqani < Formula
  desc "Find every photo of someone in your folders, privately on your Mac"
  homepage "https://github.com/at-abdo/FaceSearch"
  version "1.6.1"
  license "MIT"

  depends_on macos: :sequoia

  on_arm do
    url "https://github.com/at-abdo/FaceSearch/releases/download/v1.6.1/Lqani-mac-AppleSilicon-1.6.1.zip"
    sha256 "0ee035ac1beba23db250a3c80064e9ac3469a3620afef11e2d0c1fb04e1a42c8"
  end

  on_intel do
    url "https://github.com/at-abdo/FaceSearch/releases/download/v1.6.1/Lqani-mac-Intel-1.6.1.zip"
    sha256 "55a80da7df5176eadb11ee780541049a2ffb136b9c5e52d1b6173b2fe7734c65"
  end

  # the app stays exactly as it was built and tested
  skip_clean "Lqani.app"
  preserve_rpath

  def install
    # Homebrew may already have entered the only folder of the zip: "Lqani.app"
    (prefix/"Lqani.app").install Dir[File.directory?("Contents") ? "*" : "Lqani.app/*"]
    (bin/"lqani").write <<~SH
      #!/bin/bash
      exec "#{opt_prefix}/Lqani.app/Contents/MacOS/Lqani" "$@"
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
    assert_match version.to_s, shell_output("#{bin}/lqani --version")
  end
end
