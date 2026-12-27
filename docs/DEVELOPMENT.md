# Working on Face Search

## Project layout

| Path | What it is |
|---|---|
| `face_search.py` | App + local web server (Python). Opens the interface in an Edge/Chrome app window |
| `engine.py` | Face detection/recognition (OpenCV YuNet + SFace), videos, dates, cache, copy, Recycle Bin |
| `analysis.py` | Matching several people, grouping faces, duplicates, ZIP/PDF export |
| `updates.py` | "New version available" notice (asks GitHub only if the user agreed) |
| `report.py` | "Report a problem": keeps the last errors, without anything personal, and writes the report |
| `watch.py` | Reads new photos in the background while the app is open |
| `win_integration.py` | Windows Start menu / Desktop shortcuts + Settings › Apps entry (portable version) |
| `frontend/` | Interface (Angular) |
| `models/` | The two face AI models (`.onnx`) |
| `icon.svg`, `face_search.ico` | App icon |
| `packaging/windows/` | `Face Search.exe` launcher source, installer script (Inno Setup), `.bat`, user guide |
| `packaging/linux/` | Linux launcher scripts + guide |
| `build.bat` | **Builds everything** into `dist/` |
| `VERSION` | Version number used by the build |
| `tests/` | Automatic tests |
| `docs/` | This page and the README pictures |
| `.github/workflows/tests.yml` | Tests on every pull request, and before every build |
| `.github/workflows/build.yml` | Automatic build and release on GitHub |

`dist/`, `node_modules/` and other generated files are not committed (see `.gitignore`).

## Run while developing

```powershell
pip install -r requirements.txt
cd frontend; npm install; npx ng build; cd ..
python face_search.py
```

`Start Face Search.bat` does the same with a double-click once the interface is built.

## Tests

```powershell
python -m unittest discover -s tests
```

It takes a few seconds and uses a temporary folder: your own Face Search data and Recycle Bin are not touched. GitHub runs the same tests on Windows and Linux for every pull request. If one fails, nothing is built or released.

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
| `FaceSearch-Setup-1.0.1.exe` | **Installer**: Next › Install, adds Start menu / Desktop icons and an uninstaller |
| `FaceSearch-portable-1.0.1.zip` | No install: unzip, double-click `Face Search.exe` (or `Install Face Search.bat`) |
| `FaceSearch-linux-1.0.1.tar.gz` | Linux |

### Or let GitHub build it

After you push, GitHub builds everything automatically. See `.github/workflows/build.yml`.

- **Every push** to `main`: open the **Actions** tab, click the run, and download **FaceSearch** under *Artifacts*.
- **A release with download links:**

  ```powershell
  git tag v1.0.1
  git push origin v1.0.1
  ```

  The Setup.exe, zip and Linux package then appear under **Releases**. The tag sets the version, so you don't need to edit `VERSION` for this.

## Windows security warnings

The `.exe` files are not digitally signed. A certificate costs money; for example, Azure Trusted Signing is about $10/month.

| Windows | What users see | What to do |
|---|---|---|
| Windows 10 / 11 (normal) | "Windows protected your PC" (SmartScreen) | Click **More info** › **Run anyway**. This is needed only once. |
| Windows 11 with **Smart App Control** on | "An Application Control policy has blocked this file" | Use the portable zip and double-click **`Install Face Search.bat`**. It runs the signed Python inside the app, so it is not blocked. |

Don't tell users to turn off Smart App Control. Once it is off, Windows can't turn it back on without a reset. The `.bat` avoids the problem.

With a code-signing certificate, sign `Face Search.exe` and the Setup.exe (`signtool sign …`). Smart App Control then accepts them. SmartScreen can still warn for a while, until enough people have downloaded the app.
