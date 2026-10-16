@echo off
cd /d "%~dp0"
rem Use the same Python that run.bat starts, so the packages land where the app looks.
python -m pip install -r requirements.txt
if errorlevel 1 pause
