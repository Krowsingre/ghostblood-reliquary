@echo off
cd /d "%~dp0"
set QT_LOGGING_RULES=qt.multimedia.ffmpeg.info=false
rem Install any missing packages first (quick when everything is already there).
python -c "import PySide6, cryptography, paramiko, keyring" >/dev/null 2>&1
if errorlevel 1 (
    echo Installing the packages Ghostblood needs. This happens once...
    python -m pip install -r requirements.txt
    if errorlevel 1 (
        echo.
        echo Could not install the packages. Check your internet connection, then run this again.
        pause
        exit /b 1
    )
)
python main.py
if errorlevel 1 pause
