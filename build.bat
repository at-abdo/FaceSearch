@echo off
setlocal
rem ======================================================================
rem  Face Search - one-click build.  Double-click it, or run:  build.bat
rem
rem  Makes, in the "dist" folder:
rem    FaceSearch-Setup-X.exe          Windows installer  (needs Inno Setup)
rem    FaceSearch-portable-X.zip       Windows, no install (Face Search.exe + .bat)
rem    FaceSearch-linux-X.tar.gz       Linux
rem  X = the version written in the VERSION file.
rem
rem  Needs: Node.js, Python 3 (python.org), and Inno Setup 6 for the installer.
rem  The Python used to build is copied into the app (override with PY_HOME).
rem ======================================================================
cd /d "%~dp0"
set /p VERSION=<VERSION
set "VERSION=%VERSION: =%"
set "OUT=dist\FaceSearch"

if not defined PY_HOME for /f "delims=" %%i in ('python -c "import sys;print(sys.base_prefix)"') do set "PY_HOME=%%i"
if not exist "%PY_HOME%\pythonw.exe" ( echo Python not found. Install it from python.org ^(tick "Add to PATH"^). & goto :fail )
echo Face Search %VERSION%   ^|   Python: %PY_HOME%

rem ---------------------------------------------------------------- 1
echo.
echo [1/5] Building the interface (Angular)...
pushd frontend
if defined CI ( call npm ci --no-audit --no-fund ) else ( if not exist node_modules call npm install --no-audit --no-fund )
call npx ng build
if errorlevel 1 ( popd & goto :fail )
popd

rem ---------------------------------------------------------------- 2
echo.
echo [2/5] Building the Windows app folder (%OUT%)...
if exist "%OUT%" rmdir /s /q "%OUT%"
robocopy "%PY_HOME%" "%OUT%\app\python" /E /NFL /NDL /NJH /NJS /NP /XD Doc include libs Scripts test idlelib __pycache__ /XF NEWS.txt >nul
if errorlevel 8 goto :fail
"%OUT%\app\python\python.exe" -I -m pip install --quiet --disable-pip-version-check --no-warn-script-location -r requirements.txt
if errorlevel 1 goto :fail
for %%f in (face_search.py engine.py analysis.py report.py updates.py watch.py win_integration.py face_search.ico VERSION LICENSE THIRD-PARTY.md) do copy /y %%f "%OUT%\app\" >nul
xcopy /e /i /y /q models "%OUT%\app\models" >nul
xcopy /e /i /y /q frontend\dist\frontend\browser "%OUT%\app\web" >nul
copy /y "packaging\windows\Install Face Search.bat" "%OUT%\" >nul
copy /y "packaging\windows\LISEZ-MOI - READ ME.txt" "%OUT%\" >nul

rem "Face Search.exe" launcher (C# compiler that comes with Windows)
if not exist build mkdir build
> build\AssemblyInfo.cs echo [assembly: System.Reflection.AssemblyTitle("Face Search")]
>>build\AssemblyInfo.cs echo [assembly: System.Reflection.AssemblyProduct("Face Search")]
>>build\AssemblyInfo.cs echo [assembly: System.Reflection.AssemblyCompany("AT-ABDO")]
>>build\AssemblyInfo.cs echo [assembly: System.Reflection.AssemblyCopyright("AT-ABDO")]
>>build\AssemblyInfo.cs echo [assembly: System.Reflection.AssemblyDescription("Face Search")]
>>build\AssemblyInfo.cs echo [assembly: System.Reflection.AssemblyVersion("%VERSION%.0")]
>>build\AssemblyInfo.cs echo [assembly: System.Reflection.AssemblyFileVersion("%VERSION%.0")]
"%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /win32icon:face_search.ico /out:"%OUT%\Face Search.exe" packaging\windows\FaceSearch.cs build\AssemblyInfo.cs
if errorlevel 1 goto :fail

rem ---------------------------------------------------------------- 3
echo.
echo [3/5] Zipping the portable version...
del /q "dist\FaceSearch-portable-*.zip" 2>nul
"%SystemRoot%\System32\tar.exe" -a -c -f "dist\FaceSearch-portable-%VERSION%.zip" -C dist FaceSearch
if errorlevel 1 goto :fail

rem ---------------------------------------------------------------- 4
echo.
echo [4/5] Building the installer (Inno Setup)...
set "ISCC="
for %%p in ("%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" "%ProgramFiles%\Inno Setup 6\ISCC.exe" "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe") do if exist %%p set "ISCC=%%~p"
if not defined ISCC for /f "delims=" %%i in ('where iscc 2^>nul') do set "ISCC=%%i"
if defined ISCC (
    del /q "dist\FaceSearch-Setup-*.exe" 2>nul
    "%ISCC%" /Q /DAppVersion=%VERSION% packaging\windows\FaceSearch.iss
    if errorlevel 1 goto :fail
) else (
    echo   SKIPPED: Inno Setup is not installed. Install it once with:
    echo       winget install JRSoftware.InnoSetup
    echo   then run build.bat again to get FaceSearch-Setup-%VERSION%.exe
)

rem ---------------------------------------------------------------- 5
echo.
echo [5/5] Building the Linux package...
"%OUT%\app\python\python.exe" -I packaging\build_linux.py
if errorlevel 1 goto :fail

echo.
echo ==================== DONE - files in the "dist" folder ====================
dir /b dist\*.exe dist\*.zip dist\*.tar.gz 2>nul
if not defined CI pause
exit /b 0

:fail
echo.
echo ==================== BUILD FAILED (see the message above) ====================
if not defined CI pause
exit /b 1
