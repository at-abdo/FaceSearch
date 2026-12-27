# Written by packaging/mac/make_formula.py for each release: don't edit.
class Facesearch < Formula
  desc "Find every photo of someone in your folders, privately on your Mac"
  homepage "https://github.com/at-abdo/FaceSearch"
  version "1.6.0"
  license "MIT"

  depends_on macos: :sequoia

  on_arm do
    url "https://github.com/at-abdo/FaceSearch/releases/download/v1.6.0/FaceSearch-mac-AppleSilicon-1.6.0.zip"
    sha256 "b96bbf50903db30b38522d26a2062bbc2288fa955c42e79a4a044a62bc3b0a2a"
  end

  on_intel do
    url "https://github.com/at-abdo/FaceSearch/releases/download/v1.6.0/FaceSearch-mac-Intel-1.6.0.zip"
    sha256 "219d8aca0174b5099474482642e070a5caae47508d1e307df030b4aedc4f0db5"
  end

  # the app stays exactly as it was built and tested
  skip_clean "Face Search.app"
  preserve_rpath

  def install
    # Homebrew may already have entered the only folder of the zip: "Face Search.app"
    (prefix/"Face Search.app").install Dir[File.directory?("Contents") ? "*" : "Face Search.app/*"]
    (bin/"facesearch").write <<~SH
      #!/bin/bash
      exec "#{opt_prefix}/Face Search.app/Contents/MacOS/Face Search" "$@"
    SH
  end

  def caveats
    <<~TEXT
      Start it with:  facesearch
      The first start also adds "Face Search" to the Applications folder of your
      home folder, so next time you can open it from Spotlight.

      Before you uninstall, run:  facesearch --uninstall
    TEXT
  end

  test do
    assert_match version.to_s, shell_output("#{bin}/facesearch --version")
  end
end
