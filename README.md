# Face Search

Find every photo of someone in a folder. Add one or more photos of their face, pick a folder, and the app shows every image that contains that face. Everything runs on the PC. No photo is uploaded.

- **People**: save someone by name and search for them in one click, or let the app group everyone it finds in your photos.
- **Several people**: photos where two people are together ("with"), or without someone ("without").
- **Videos** too, with the moments where the person appears, and iPhone photos (`.heic`).
- **Several folders at once**, results sorted or filtered by date.
- **Duplicates**: exact copies and smaller/recompressed copies (WhatsApp).
- **Favorites and categories** (albums), with a slideshow and export to ZIP or PDF.
- English, French and Arabic.
- **Remove**: takes the photo out of the results only.
- **Delete**: moves the file to the Recycle Bin.
- **Copy to "matched"**: copies the found photos into a new `matched` folder (`matched1`, `matched2`…) inside the searched folder. The originals stay where they are.

## Project layout

| Path | What it is |
|---|---|
| `face_search.py` | App + local web server (Python). Opens the interface in an Edge/Chrome app window |
| `engine.py` | Face detection/recognition (OpenCV YuNet + SFace), videos, dates, cache, copy, Recycle Bin |
| `analysis.py` | Matching several people, grouping faces, duplicates, ZIP/PDF export |
| `win_integration.py` | Windows Start menu / Desktop shortcuts + Settings › Apps entry (portable version) |
| `frontend/` | Interface (Angular) |
| `models/` | The two face AI models (`.onnx`) |
| `icon.svg`, `face_search.ico` | App icon |
| `packaging/windows/` | `Face Search.exe` launcher source, installer script (Inno Setup), `.bat`, user guide |
| `packaging/linux/` | Linux launcher scripts + guide |
| `build.bat` | **Builds everything** into `dist/` |
| `VERSION` | Version number used by the build |
| `.github/workflows/build.yml` | Automatic build on GitHub |

`dist/`, `node_modules/` and other generated files are not committed (see `.gitignore`).

## Run while developing

```powershell
pip install -r requirements.txt
cd frontend; npm install; npx ng build; cd ..
python face_search.py
```

`Start Face Search.bat` does the same with a double-click once the interface is built.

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

With a code-signing certificate, sign `Face Search.exe` and the Setup.exe (`signtool sign …`). After that, no warning appears on any PC.
