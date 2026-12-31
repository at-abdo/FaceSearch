<div align="center">

<img src="icon.svg" width="110" alt="">

# Lqani

**Find every photo of someone in your folders. Your photos never leave your computer.**

[![Build](https://github.com/at-abdo/Lqani/actions/workflows/build.yml/badge.svg?branch=main)](https://github.com/at-abdo/Lqani/actions/workflows/build.yml)

### [⬇ Download for Windows, Mac or Linux](https://github.com/at-abdo/Lqani/releases/latest) · [▶ Try it in your browser](https://at-abdo.github.io/Lqani/)

Free · Works offline · English, Français, العربية

<img src="docs/demo.gif" width="860" alt="Adding a face, choosing a folder, and seeing every photo of that person">

</div>

## What it does

- **Search by face:** add a photo of someone, choose your folders, and see every photo they are in.
- **People:** save someone by name, or let the app group the faces it finds.
- **Learns from you:** when it isn't sure about a face, it asks "Is this the same person?", and your answers improve the next searches.
- **New photos:** while the app is open, new photos in your folders are read in the background, so searches stay fast. You can turn this off in Settings.
- **Several people:** find photos of two people together, or without someone.
- **Videos and iPhone photos:** see the moments when the person appears. `.heic` photos work too.
- **Duplicates:** find identical photos and smaller copies, such as those from WhatsApp.
- **Albums:** favorites, categories, slideshow, and export to ZIP or PDF.
- **Events:** guests scan a QR code, take a selfie, and see only the photos they are in. The photos stay on the photographer's computer. See [how to use it](docs/EVENT-GUIDE.md) and [how guests are protected](docs/EVENT-SECURITY.md).
- **Your data, your choice:** a Privacy page shows what is stored, with one button to erase all face data.
- **Safe delete:** deleted photos go to the Recycle Bin or the Trash, so you can restore them.

| People | Duplicates |
|---|---|
| ![People saved by name and groups of faces](docs/people.webp) | ![Identical photos side by side](docs/duplicates.webp) |
| **Results** | **Dark theme** |
| ![Photos found for one person](docs/results.webp) | ![The same results in the dark theme](docs/dark.webp) |

## Try it in your browser

Open **[at-abdo.github.io/Lqani](https://at-abdo.github.io/Lqani/)**, on a computer or a phone. You can try it with sample paintings, or choose your own photos.
Your browser does all the work: your photos are not uploaded, and everything is forgotten when you close the page. The first search downloads about 55 MB.

The app you install does more: it is faster, remembers people and favorites, works offline, searches in videos, and can delete photos.

## Install

> **Lqani** (لقاني) is Moroccan Darija for "he found me". Before version 1.6.1, the app was called **Face Search**. Updating keeps your people, favorites and settings.

Get the files from the [latest release](https://github.com/at-abdo/Lqani/releases/latest).

| System | File | How |
|---|---|---|
| **Windows** | `Lqani-Setup-….exe` | Open it and follow the steps |
| **Windows, no install** | `Lqani-portable-….zip` | Unzip, then open `Lqani.exe` |
| **Linux** | `Lqani-linux-….tar.gz` | Extract it, then run `./Lqani/lqani.sh` ([details](packaging/linux/LISEZ-MOI%20-%20READ%20ME.txt)) |
| **Mac** (macOS 15 or newer) | Homebrew, or `Lqani-mac-….zip` | See below |

### Mac

**With Homebrew (recommended).** If you don't have it, install it from [brew.sh](https://brew.sh). Then, in the Terminal app:

```sh
brew tap at-abdo/lqani https://github.com/at-abdo/Lqani
brew install at-abdo/lqani/lqani
lqani
```

The first start adds **Lqani** to the Applications folder of your home folder, so next time you can open it from Spotlight.

- Update: `brew update`, then `brew upgrade lqani`
- Uninstall: `lqani --uninstall`, then `brew uninstall lqani`

**You installed Face Search 1.6.0 with Homebrew?** Homebrew asks you to trust the new name once, because a renamed app needs a new approval:

```sh
brew update
brew trust --formula at-abdo/facesearch/lqani
brew upgrade facesearch
```

**Without Homebrew.** Download `Lqani-mac-AppleSilicon-….zip` (M1 or newer) or `Lqani-mac-Intel-….zip`, open it, and move **Lqani** to Applications.
The app isn't notarized by Apple, so your Mac blocks it the first time: try to open it once, then go to **System Settings › Privacy & Security** and click **Open Anyway** ([Apple's instructions](https://support.apple.com/guide/mac-help/mh40616/mac)). Only do this for a file you got from this page.

The app opens in its own window with Chrome, Edge or Brave. With only Safari, it opens in a tab.
It doesn't open the library of the Photos app: export your photos to a folder first.

**Windows shows a warning?** The app isn't digitally signed yet.

- *"Windows protected your PC"*: click **More info**, then **Run anyway**.
- *"An Application Control policy has blocked this file"*: use the portable zip and open **`Install Lqani.bat`**. Don't turn off Smart App Control.

## Privacy

- Everything runs on your computer. There is no account, and no photo, face or name is uploaded. The one exception is an **event** that you open yourself: guests can then receive the photos they are in, until you close it. It needs a [Tailscale](https://tailscale.com) account.
- The app can tell you when a new version is out. It asks you first, then checks GitHub for the version number once a day. Like any website, GitHub sees your internet address.
- On Linux, the first start downloads the libraries the app needs.
- Search data is kept in a small hidden file inside each folder you search (`.facesearch_cache.npz`). Saved people, your answers about faces, recent faces and favorites are in `%LOCALAPPDATA%\FaceSearch` on Windows, `~/Library/Application Support/FaceSearch` on Mac, and `~/.local/share/facesearch` on Linux.
- To delete all of it except your favorites and settings, open **Settings › Privacy** and choose **Erase all face data**. Do this before you uninstall, because uninstalling doesn't remove the hidden files in your photo folders.
- The web version does everything in your browser and keeps only your language and display choices. GitHub hosts the page, so it sees your internet address.
- **Report a problem** prepares a text without photos, names or folders. The app never sends it: you read it, copy it, and choose who gets it.

Face recognition makes mistakes. Check the results before you delete or share anything, and respect the privacy of the people in your photos.

## For developers

Python and OpenCV for the engine, Angular for the interface. See [how to run, test and build it](docs/DEVELOPMENT.md).

## Licence

[MIT](LICENSE), © 2026 AT-ABDO. The app also uses [other people's work](THIRD-PARTY.md), under their own licences.
