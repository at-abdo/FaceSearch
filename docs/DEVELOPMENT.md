# Working on Lqani

## Project layout

| Path | What it is |
|---|---|
| `face_search.py` | App + local web server (Python). Opens the interface in an Edge/Chrome app window |
| `engine.py` | Face detection/recognition (OpenCV YuNet + SFace), videos, dates, cache, copy, Recycle Bin |
| `analysis.py` | Matching several people, grouping faces, duplicates, ZIP/PDF export |
| `updates.py` | "New version available" notice (asks GitHub only if the user agreed) |
| `report.py` | "Report a problem": keeps the last errors, without anything personal, and writes the report |
| `watch.py` | Reads new photos in the background while the app is open |
| `events.py`, `frontend/public/guest/` | Event photos: the separate server for the guests, and their page. Read [EVENT-SECURITY.md](EVENT-SECURITY.md) before you change them |
| `win_integration.py` | Windows Start menu / Desktop shortcuts + Settings › Apps entry (portable version) |
| `mac_integration.py` | Mac: the system's windows to choose files, and the app in `~/Applications` after a Homebrew install |
| `frontend/` | Interface (Angular) |
| `frontend/src/web/`, `frontend/samples/` | The web version, and its sample paintings |
| `models/` | The two face AI models (`.onnx`) |
| `icon.svg`, `face_search.ico` | App icon |
| `packaging/windows/` | `Lqani.exe` launcher source, installer script (Inno Setup), `.bat`, user guide |
| `packaging/linux/` | Linux launcher scripts + guide |
| `packaging/mac/`, `packaging/build_mac.py` | Mac app: launcher, icon, exact library versions, Homebrew recipe, and the checks run on real Macs |
| `Formula/lqani.rb` | Homebrew recipe. GitHub writes it for each release: don't edit it |
| `build.bat` | **Builds everything** into `dist/` |
| `VERSION` | Version number used by the build |
| `CLAUDE.md` | Short summary of the project, to start quickly |
| `tests/` | Automatic tests |
| `docs/` | This page and the README pictures |
| `.github/workflows/tests.yml` | Tests on every pull request, and before every build |
| `.github/workflows/mac.yml` | Builds the Mac app, uses it, and installs it with Homebrew, on real Macs |
| `.github/workflows/build.yml` | Automatic build and release on GitHub |
| `.github/workflows/pages.yml` | Puts the web version online |

`dist/`, `node_modules/` and other generated files are not committed (see `.gitignore`).

## Run while developing

```powershell
pip install -r requirements.txt
cd frontend; npm install; npx ng build; cd ..
python face_search.py
```

`Start Lqani.bat` does the same with a double-click once the interface is built.

## The web version

https://at-abdo.github.io/Lqani/ is the same interface, without Python. `main.web.ts` replaces `Api` with `WebApi`, which does the work in the browser.

| File in `frontend/src/web/` | What it does | Same rules as |
|---|---|---|
| `web-api.ts` | Everything the server does. All in memory: nothing is kept or sent | `face_search.py` |
| `engine.worker.ts` | Finds and reads faces with the same two models (ONNX Runtime Web), in background workers | `engine.py` |
| `analysis.ts` | Matching, groups and duplicates | `analysis.py` |
| `zip.ts` | Downloads | |
| `samples.json` | The sample paintings, and the face searched by "Try it" | |

If you change a matching rule in Python, change it here too. On the sample paintings, both versions give the same scores to within 0.01.

What a web page can't do (delete, videos, watch folders, PDF) is hidden with `api.web` in the screens.

Try it on your computer:

```powershell
cd frontend; npm run build:web; python -m http.server 8808 --bind 127.0.0.1 --directory dist/web
```

Then open http://127.0.0.1:8808. GitHub puts it online when `main` changes in `frontend/` or `models/`. This needs **Settings › Pages › Source: GitHub Actions** in the repository.

## The old name

The app was called "Face Search" until 1.6.0. These keep the old name on purpose, so that an update loses nothing: the data folder (`FaceSearch`), the hidden `.facesearch_cache.npz` files, the installer's `AppId`, the Settings › Apps key, the Mac bundle identifier, and the file `face_search.py` (existing shortcuts open it).

The repository was called `FaceSearch` until 1.6.1. GitHub redirects the old address, and the apps and Homebrew installs up to 1.6.1 depend on it: never create another repository with that name.

With Homebrew, `formula_renames.json` moves `facesearch` to `lqani`. Homebrew's [trust](https://docs.brew.sh/Tap-Trust) doesn't follow a rename, so those users must run `brew trust --formula at-abdo/facesearch/lqani` once (see the README). `check_brew.sh` tests these same steps.

## Tests

```powershell
python -m unittest discover -s tests
```

It takes a few seconds and uses a temporary folder: your own Lqani data and Recycle Bin are not touched. GitHub runs the same tests on Windows and Linux for every pull request. If one fails, nothing is built or released.

## How accurate is it?

Measured in December 2026 on [Labeled Faces in the Wild](https://vis-www.cs.umass.edu/lfw/): 13,233 photos of 5,749 public figures (not included here). Each search looks through all 13,233 photos, at the normal strictness (0.40):

| Photos of the person added | Photos of them found | Wrong photos per search |
|---|---|---|
| 1 | 98.5% | 5.5 |
| 3 | 99.6% | 4.3 |
| 12 | 99.6% | 1.6 |

Grouping everyone put 0.7% of the grouped faces with the wrong person, and missed 4.6% of the people who were in two photos or more.

These are press photos, mostly of adults facing the camera, and the face model may have seen some of these people during its training. Expect more mistakes with children, close relatives, profiles, and photos taken many years apart.

The numbers behind these results are `MORE_REFS`, `EDGE`, `ASK` and `ASK_ONE` in `analysis.py`. Measure again before you change them.

## When you store something new

- **Face data** (pictures of faces, numbers that describe them, names): delete it in `erase_faces()` in `face_search.py`, show it on the Privacy page, and add it to `tests/test_privacy.py`.
- **Errors:** unexpected ones are saved for "Report a problem" after `clean()` in `report.py` removes paths, file names and quoted text. Don't put a person's name in an error message without quotes.

## Build the exe / installer after changing the code

**One-time setup** on your PC: install [Node.js](https://nodejs.org), [Python](https://www.python.org/downloads/) (tick *Add to PATH*) and Inno Setup:

```powershell
winget install JRSoftware.InnoSetup
```

**Every time you change something:**

1. Change the number in `VERSION` (for example `1.0.1`).
2. Double-click `build.bat` (about 1 minute).
3. Get the files from the `dist` folder:

| File | For |
|---|---|
| `Lqani-Setup-1.0.1.exe` | **Installer**: Next › Install, adds Start menu / Desktop icons and an uninstaller |
| `Lqani-portable-1.0.1.zip` | No install: unzip, double-click `Lqani.exe` (or `Install Lqani.bat`) |
| `Lqani-linux-1.0.1.tar.gz` | Linux |

### Or let GitHub build it

After you push, GitHub builds everything automatically. See `.github/workflows/build.yml`.

- **Every push** to `main`: open the **Actions** tab, click the run, and download **Lqani** under *Artifacts*.
- **A release with download links:**

  ```powershell
  git tag v1.0.1
  git push origin v1.0.1
  ```

  The Setup.exe, zip, Linux package and Mac apps then appear under **Releases**. The tag sets the version, so you don't need to edit `VERSION` for this.

## Mac

The Mac app can only be built on a Mac. GitHub does it, so you don't need one. On a Mac: build the interface, `pip install pillow`, then `python packaging/build_mac.py`.

After a release, GitHub updates `Formula/lqani.rb` on `main`, so `brew upgrade` finds the new version. Pull before you continue working.

Sometimes GitHub has no free Mac and a "mac" job is cancelled. Nothing is published then: open the run and choose **Re-run failed jobs**.

- **Why our own Homebrew recipe:** Homebrew's official list needs apps that pass Apple's Gatekeeper check, which means Apple's paid developer program ($99 a year). A recipe in this repository is free. The user has to name it in full, which is also how Homebrew asks them to trust it.
- **The zip** has a free signature without a name ("ad hoc"). Macs block it until the user clicks **Open Anyway**. Don't tell users to turn off Gatekeeper.
- **macOS 15 or newer**, because of OpenCV. To update a library, change its version in `packaging/mac/requirements.txt`.

## Windows security warnings

The `.exe` files are not digitally signed. A certificate costs money; for example, Azure Trusted Signing is about $10/month.

| Windows | What users see | What to do |
|---|---|---|
| Windows 10 / 11 (normal) | "Windows protected your PC" (SmartScreen) | Click **More info** › **Run anyway**. This is needed only once. |
| Windows 11 with **Smart App Control** on | "An Application Control policy has blocked this file" | Use the portable zip and double-click **`Install Lqani.bat`**. It runs the signed Python inside the app, so it is not blocked. |

Don't tell users to turn off Smart App Control. Once it is off, Windows can't turn it back on without a reset. The `.bat` avoids the problem.

With a code-signing certificate, sign `Lqani.exe` and the Setup.exe (`signtool sign …`). Smart App Control then accepts them. SmartScreen can still warn for a while, until enough people have downloaded the app.
