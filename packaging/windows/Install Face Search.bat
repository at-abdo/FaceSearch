@echo off
rem Face Search - first start. Adds "Face Search" to the Start menu and the Desktop
rem (and to Settings > Apps), then opens the app. Afterwards, just use those icons.
rem Nothing is installed elsewhere: the app runs from this folder. No admin rights needed.
cd /d "%~dp0app"
if not exist "python\pythonw.exe" (
    echo The "app" folder is missing. Copy the WHOLE FaceSearch folder, not only this file.
    pause
    exit /b 1
)
rem -E -s: ignore any other Python settings on this PC, use only the bundled one
start "" "python\pythonw.exe" -E -s "face_search.py"
