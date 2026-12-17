@echo off
title Face Search
cd /d "%~dp0"
echo Starting Face Search... (the window can take a few seconds to appear)
where python >nul 2>nul
if errorlevel 1 (
    echo.
    echo ERROR: Python was not found. Install it from https://www.python.org/downloads/
    echo and tick "Add python.exe to PATH" during install.
    pause
    exit /b 1
)
python -c "import cv2, numpy, PIL" 2>nul
if errorlevel 1 (
    echo Installing the required libraries, please wait...
    python -m pip install --user opencv-python numpy pillow
)
python face_search.py
if errorlevel 1 (
    echo.
    echo Face Search stopped with an error - see the message above.
    pause
)
