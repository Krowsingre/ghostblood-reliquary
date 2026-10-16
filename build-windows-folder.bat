@echo off
setlocal
cd /d "%~dp0"

if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

echo Cleaning generated source files...
py tools\clean_generated.py
if errorlevel 1 goto :error

echo Installing build requirements...
py -m pip install -r requirements-build.txt
if errorlevel 1 goto :error

echo Validating source tree...
py -c "import PySide6; from PySide6.QtWidgets import QApplication; print('PySide6 runtime available')"
if errorlevel 1 goto :error
py tools\check_source.py
if errorlevel 1 goto :error

echo Running current source regression suite...
set "QT_QPA_PLATFORM=offscreen"
py -m unittest tests.test_gui_runtime -v
if errorlevel 1 goto :error
py -m unittest discover -s tests -v
if errorlevel 1 goto :error
set "QT_QPA_PLATFORM="
py tools\clean_generated.py
if errorlevel 1 goto :error

echo Fetching the yt-dlp copy that ships with the application...
py tools\fetch_bundled_ytdlp.py
if errorlevel 1 goto :error

echo Building Ghostblood Reliquary as a folder-style application...
py -m PyInstaller --noconfirm --clean ghostblood.spec
if errorlevel 1 goto :error

echo Verifying release contents...
py tools\verify_release.py "dist\Ghostblood Reliquary"
if errorlevel 1 goto :error

echo.
echo Build complete:
echo %CD%\dist\Ghostblood Reliquary
echo %CD%\dist\Ghostblood Reliquary.release-manifest.json
echo.
echo Only yt-dlp is bundled. Other media profiles and private runtime tools are
echo intentionally not bundled; setup installs them into Ghostblood's app-data sandbox.
exit /b 0

:error
echo.
echo The Ghostblood Reliquary build failed.
pause
exit /b 1
