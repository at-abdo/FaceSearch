# Written by packaging/mac/make_formula.py for each release: don't edit.
class Lqani < Formula
  desc "Find every photo of someone in your folders, privately on your Mac"
  homepage "https://github.com/at-abdo/Lqani"
  version "1.6.2"
  license "MIT"

  depends_on macos: :sequoia

  on_arm do
    url "https://github.com/at-abdo/Lqani/releases/download/v1.6.2/Lqani-mac-AppleSilicon-1.6.2.zip"
    sha256 "67261529ea5d492adc2b3551dbf4baa9a57d017fd810a87d5dbc742fec7a69ce"
  end

  on_intel do
    url "https://github.com/at-abdo/Lqani/releases/download/v1.6.2/Lqani-mac-Intel-1.6.2.zip"
    sha256 "022b6f066f85fca6613d2c004f731e0156475778b9bf9c351ed2b9f42c56832e"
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
