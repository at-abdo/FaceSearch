# Written by packaging/mac/make_formula.py for each release: don't edit.
class Lqani < Formula
  desc "Find every photo of someone in your folders, privately on your Mac"
  homepage "https://github.com/at-abdo/Lqani"
  version "1.7.0"
  license "MIT"

  depends_on macos: :sequoia

  on_arm do
    url "https://github.com/at-abdo/Lqani/releases/download/v1.7.0/Lqani-mac-AppleSilicon-1.7.0.zip"
    sha256 "2eaaa69e8d4b8cb7ea47b1b5ee85d4aef237cabc7b15e92db62789a76e2fb649"
  end

  on_intel do
    url "https://github.com/at-abdo/Lqani/releases/download/v1.7.0/Lqani-mac-Intel-1.7.0.zip"
    sha256 "4dc10b2264fbf7ed8c19842bbb8b16e85d3b975d4767326a050ef09a7f7a4898"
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
