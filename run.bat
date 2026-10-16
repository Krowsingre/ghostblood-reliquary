@echo off
cd /d "%~dp0"
set QT_LOGGING_RULES=qt.multimedia.ffmpeg.info=false
python main.py
if errorlevel 1 pause
