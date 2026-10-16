@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "LOG=%CD%\windows-native-build.log"
set "VALIDATION_DIR=%CD%\windows-native-validation"

>"%LOG%" echo Ghostblood Reliquary Windows-native build started %DATE% %TIME%

if exist "%VALIDATION_DIR%" rmdir /s /q "%VALIDATION_DIR%"
mkdir "%VALIDATION_DIR%" >>"%LOG%" 2>&1
if errorlevel 1 goto :failed

echo [1/7] Checking 64-bit Python...
where py >>"%LOG%" 2>&1
if errorlevel 1 goto :missing_python
py -3 -c "import struct,sys; assert struct.calcsize('P')*8 == 64; print(sys.version)" >>"%LOG%" 2>&1
if errorlevel 1 goto :missing_python
for /f "usebackq delims=" %%V in (`py -3 -c "from ghostblood.version import RELEASE_SLUG; print(RELEASE_SLUG)"`) do set "RELEASE_SLUG=%%V"
if not defined RELEASE_SLUG goto :failed
set "FINAL_ZIP=%CD%\Ghostblood_Reliquary_%RELEASE_SLUG%_Windows_x64.zip"
set "CHECKSUM=%FINAL_ZIP%.sha256"

echo [2/7] Installing application and build dependencies...
py -3 -m pip install --upgrade pip >>"%LOG%" 2>&1
if errorlevel 1 goto :failed
py -3 -m pip install -r requirements.txt -r requirements-build.txt >>"%LOG%" 2>&1
if errorlevel 1 goto :failed
py -3 -c "import PySide6; from PySide6.QtWidgets import QApplication; print('PySide6 runtime available', PySide6.__version__)" >>"%LOG%" 2>&1
if errorlevel 1 goto :failed

echo [3/7] Running required Windows-native regression fixtures...
for %%T in (yt-dlp gallery-dl deno ffmpeg ffprobe) do (
    where %%T >>"%LOG%" 2>&1
    if errorlevel 1 goto :missing_fixture
)
set "QT_QPA_PLATFORM=offscreen"
py -3 tools\strict_unittest.py --report "%VALIDATION_DIR%\gui-and-profile-tests.json" tests.test_gui_runtime tests.test_profile_updates >>"%LOG%" 2>&1
if errorlevel 1 goto :failed
py -3 tools\strict_unittest.py --report "%VALIDATION_DIR%\pass27-workflow-runtime.json" tests.test_download_setup_refinement tests.test_dependency_contract tests.test_initial_setup >>"%LOG%" 2>&1
if errorlevel 1 goto :failed
py -3 tools\strict_unittest.py --report "%VALIDATION_DIR%\pass35-media-regression.json" tests.test_source_resolver_streaming tests.test_execution_plan tests.test_media_identity tests.test_dependency_contract >>"%LOG%" 2>&1
if errorlevel 1 goto :failed
set "QT_QPA_PLATFORM="
py -3 tools\strict_unittest.py --report "%VALIDATION_DIR%\pass38-final-explorer-acceptance.json" tests.test_windows_shell_browser_native >>"%LOG%" 2>&1
if errorlevel 1 goto :failed
copy /y "%VALIDATION_DIR%\pass38-final-explorer-acceptance.json" "%VALIDATION_DIR%\native-explorer-browser.json" >>"%LOG%" 2>&1
if errorlevel 1 goto :failed
py -3 tools\strict_unittest.py --report "%VALIDATION_DIR%\local-media-e2e.json" tests.test_local_media_e2e >>"%LOG%" 2>&1
if errorlevel 1 goto :failed

echo [4/7] Running source validation and complete regression suite...
py -3 tools\clean_generated.py >>"%LOG%" 2>&1
if errorlevel 1 goto :failed
py -3 tools\check_source.py >>"%LOG%" 2>&1
if errorlevel 1 goto :failed
set "QT_QPA_PLATFORM=offscreen"
py -3 -m unittest discover -s tests -v >>"%LOG%" 2>&1
if errorlevel 1 goto :failed
set "QT_QPA_PLATFORM="
py -3 tools\clean_generated.py >>"%LOG%" 2>&1
if errorlevel 1 goto :failed

echo [5/7] Building and verifying the Windows folder release...
call build-windows-folder.bat >>"%LOG%" 2>&1
if errorlevel 1 goto :failed
set "APP=%CD%\dist\Ghostblood Reliquary"
set "EXE=%APP%\Ghostblood Reliquary.exe"
if not exist "%EXE%" goto :failed
"%EXE%" --smoke-test >>"%LOG%" 2>&1
if errorlevel 1 goto :failed
py -3 tools\verify_release.py "%APP%" --manifest "%CD%\dist\Ghostblood Reliquary.release-manifest.json" >>"%LOG%" 2>&1
if errorlevel 1 goto :failed
if exist "%APP%\_internal\handler_runtime" goto :bundled_runtime
if exist "%APP%\_internal\media_tools" goto :bundled_runtime

echo [6/7] Creating the final ZIP...
if exist "%FINAL_ZIP%" del /q "%FINAL_ZIP%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "Compress-Archive -Path '%APP%' -DestinationPath '%FINAL_ZIP%' -CompressionLevel Optimal -Force" >>"%LOG%" 2>&1
if errorlevel 1 goto :failed

echo [7/7] Creating SHA-256 checksum...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$h=(Get-FileHash -Algorithm SHA256 -LiteralPath '%FINAL_ZIP%').Hash.ToLower(); Set-Content -Encoding ascii -NoNewline -LiteralPath '%CHECKSUM%' -Value ($h + '  ' + [IO.Path]::GetFileName('%FINAL_ZIP%'))" >>"%LOG%" 2>&1
if errorlevel 1 goto :failed

echo.
echo Automated Windows-native build and regression pass completed.
echo Release: %FINAL_ZIP%
echo Checksum: %CHECKSUM%
echo Manifest: %CD%\dist\Ghostblood Reliquary.release-manifest.json
echo Validation reports: %VALIDATION_DIR%
echo Log: %LOG%
echo.
echo This application package intentionally contains no media profiles or media runtime tools.
echo Initial Setup installs them into Ghostblood's app-data sandbox.
echo Complete the manual acceptance checklist in docs\WINDOWS_VALIDATION_PASS6.md before marking Pass 6 complete.
exit /b 0

:missing_python
echo.
echo A 64-bit Python 3 installation with the py launcher is required.
echo Install Python from python.org, then run this file again.
exit /b 1

:missing_fixture
echo.
echo A required Windows validation fixture is missing from PATH.
echo BUILD_AND_TEST_WINDOWS.bat requires yt-dlp, gallery-dl, Deno, FFmpeg, and FFprobe as developer test fixtures.
echo They are validation fixtures only and are never bundled into the Ghostblood release.
echo Review: %LOG%
exit /b 1

:bundled_runtime
echo.
echo A forbidden bundled media runtime was found in the application release.
echo Ghostblood media profiles and tools must exist only in the app-data runtime sandbox.
exit /b 1

:failed
echo.
echo Windows-native build or verification failed.
echo Review: %LOG%
exit /b 1
