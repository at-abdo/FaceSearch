# Lqani: start here

Read this first to understand the project quickly. Claude Code loads this file by itself at the start of a session.
This repository is public: never write anything personal in this file.

Details are in [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) (every file, build, tests, accuracy, Windows and Mac warnings) and [README.md](README.md) (what users see).

## The app in short

- **Lqani** (لقاني, "he found me" in Moroccan Darija) finds every photo of a person in the user's folders, by face.
- Everything stays on the user's computer. It works offline and is free (MIT licence). Developer: AT-ABDO.
- Windows, Linux and Mac (macOS 15 or newer). Interface in English, French and Arabic.
- A web version runs in the browser: https://at-abdo.github.io/Lqani/
- It was called **Face Search** before 1.6.1.
- Code: https://github.com/at-abdo/Lqani. Downloads: https://github.com/at-abdo/Lqani/releases/latest

## How it works

1. `face_search.py` starts a small web server that only this computer can reach (`127.0.0.1`, port 47821, with a secret token) and opens the interface in an Edge/Chrome window.
2. The interface (`frontend/`, Angular) talks to it through `/api/...`.
3. `engine.py` finds the faces (OpenCV: YuNet, then SFace) and keeps the results in a hidden `.facesearch_cache.npz` in each folder, so the next search is fast.
4. `events.py` is a second, separate server for the guests of an event (QR code, selfie, only their photos). Tailscale Funnel makes it public while the event is open. See [docs/EVENT-GUIDE.md](docs/EVENT-GUIDE.md) (how to use it) and [docs/EVENT-SECURITY.md](docs/EVENT-SECURITY.md).
5. `analysis.py` compares faces, groups people and finds duplicates.

The **web version** is the same interface with `frontend/src/web/` in place of Python: same models and rules, all in the visitor's browser. See DEVELOPMENT.md.

The server uses only Python's standard library, plus OpenCV, numpy, Pillow and pillow-heif. Don't add a web framework.

The user's data (people, favorites, settings) is in:

| System | Folder |
|---|---|
| Windows | `%LOCALAPPDATA%\FaceSearch` |
| Mac | `~/Library/Application Support/FaceSearch` |
| Linux | `~/.local/share/facesearch` |

## Where to change what

| To change | Open |
|---|---|
| A screen | `frontend/src/app/app.html`, `app.ts`, or the page's own file (`people-page.ts`, `dups-page.ts`, `privacy-page.ts`…) |
| Colors and style | `frontend/src/styles.css` |
| A text | The English text in the screen, then its translation in `i18n.ts` (French) and `i18n-ar.ts` (Arabic). A test fails if one is missing |
| Calls between the interface and Python | `frontend/src/app/api.ts` and `make_handler` in `face_search.py` |
| The web version | `frontend/src/web/`, and the `api.web` conditions in the screens |
| Event photos for guests | `events.py`, `frontend/public/guest/`, `event-page.ts` |
| How strict the matching is | `analysis.py`, and `frontend/src/web/analysis.ts` with the same rules. Measure the accuracy again first (see DEVELOPMENT.md) |
| Windows installer, Linux or Mac package | `packaging/` |
| Automatic tests, build and release | `.github/workflows/` |

## Rules to keep

- **Private and offline:** never send a photo, a face or a name anywhere. The only request is the update check, and only if the user agreed. The one exception is an event, opened by the photographer: each guest receives only their own photos.
- **Never add anything to the guest server** (`events.py`) without a test in `tests/test_events.py` and a line in `docs/EVENT-SECURITY.md`. Selfies and guests' face data are never written to the disk.
- **Delete means Recycle Bin or Trash**, never for good. The one exception is "Erase all face data", which removes only the app's own face data, after a confirmation.
- **New face data** must also be erased by `erase_faces()`, shown on the Privacy page and tested in `tests/test_privacy.py`.
- **Never tell users to turn off** Smart App Control (Windows) or Gatekeeper (Mac).
- **Keep the old names** `FaceSearch`, `.facesearch_cache.npz`, `face_search.py`, the installer's `AppId` and the Mac bundle id. Changing them would lose users' data or break updates.
- **Never create another GitHub repository called `FaceSearch`** on this account: older versions depend on the redirect.
- **`Formula/lqani.rb` is written by GitHub** at each release. Don't edit it.
- **Public pictures** use public-domain paintings, never photos of private people (see `docs/SOURCES.md`).
- `dist/`, `build/` and `portable/` are not in Git.

## Daily commands (PowerShell, from the project folder)

First time on a computer: install Python, Node.js and Inno Setup (see DEVELOPMENT.md), then:

```powershell
pip install -r requirements.txt
cd frontend; npm install; npx ng build; cd ..
```

| To do | Command |
|---|---|
| Run the app from the code | `python face_search.py` |
| Rebuild the interface after a change | `cd frontend; npx ng build; cd ..` |
| Build the web version | `cd frontend; npm run build:web; cd ..` |
| Run the tests (they never touch your own data) | `python -m unittest discover -s tests` |
| Build the Windows and Linux files into `dist/` | `.\build.bat` |

To try the app without touching your real data, set `$env:LOCALAPPDATA` to an empty folder first, then run `python face_search.py --no-window --port 8805 --token test` and open the address it prints.

## From a change to a release

1. Start from an up-to-date `main`, and create a branch `feature/...`.
2. Change the code, run the tests, commit, push, and open a pull request.
3. GitHub runs 5 checks: interface, Windows, Linux, and two Macs. Merge when they are green.
4. On `main`: `git pull`, change `VERSION`, commit "Version X.Y.Z" and push.
5. Publish: `git tag -a vX.Y.Z -m "Lqani X.Y.Z"`, then `git push origin vX.Y.Z`. GitHub tests and builds everything, publishes 5 files, and updates the Homebrew recipe.
6. `git pull` again, to get the new recipe.

If a job says **cancelled**, GitHub probably had no free Mac: open the run and choose **Re-run failed jobs**. If one says **failed**, read its log first.

## History

| Version | What it added |
|---|---|
| 1.2 | People, videos, duplicates, export, slideshow, Arabic |
| 1.3 | README, licence, automatic tests, update notice |
| 1.4 | Welcome screen, settings, folder watching, "Is this the same person?" |
| 1.5 | Privacy page, "Erase all face data", "Report a problem" |
| 1.6 | Mac version and Homebrew |
| 1.6.1 | New name: Lqani |
| 1.6.2 | Links to the renamed repository (published December 30, 2026) |
| 1.7.0 | Web version, and event photos for guests (December 31, 2026) |

For anything newer, see the [releases](https://github.com/at-abdo/Lqani/releases) or `git log`.

## Not done yet

- Event photos: try with real phones (iPhone and Android) and at a real event, and measure the error rate with real selfies.
- Try the Windows installer's update from Face Search 1.6.0 on a real PC.
- The Windows files are not signed and the Mac app is not notarized: both cost money, so users see a warning the first time.
- Check the name "Lqani" with the trademark offices (OMPIC, WIPO).
