# Release Process

## Windows folder build

Run `build-windows-folder.bat` from the project root.

The script:

1. Removes generated caches and previous build output.
2. Installs application and build requirements.
3. Validates the source tree.
4. Runs the current feature-based regression suite with Qt offscreen.
5. Builds the Ghostblood Reliquary GUI with PyInstaller.
6. Verifies the top-level release structure.
7. Rejects development files, caches, source tests, backup files, and any bundled media profile/runtime directories.
8. Confirms required visual and OST assets are present.
9. Writes a SHA-256 release manifest beside the release folder.

The release intentionally does not contain yt-dlp, gallery-dl, Deno, FFmpeg, or FFprobe. Initial Setup installs the selected profiles and required media dependencies into Ghostblood's application-data `runtime` sandbox. The same sandbox is used by source launches and packaged launches.


## Strict Pass 6 Windows gate

For v1.2.1 Alpha acceptance, run `BUILD_AND_TEST_WINDOWS.bat`, not only `build-windows-folder.bat`. The strict gate derives the distributable filename from `ghostblood/version.py`, requires PySide6, and refuses to pass if the required GUI/profile or isolated local-media end-to-end suites are skipped. The local-media fixture requires developer copies of yt-dlp, gallery-dl, Deno, FFmpeg, and FFprobe on `PATH`; those fixtures are used only by validation and are never bundled into the release.

Successful automated validation writes JSON reports under `windows-native-validation/`, then builds and smoke-tests the packaged executable. Automated success must still be followed by the real setup, real-site, playback, cancellation, live-recording, and GUI checks in `docs/WINDOWS_VALIDATION_PASS6.md`.

## Required Windows acceptance checks

- Launch the packaged application on Windows without Python or media tools installed globally.
- Confirm a genuinely fresh application-data directory begins with zero configured profiles.
- Run the Initial Setup/bootstrap path and confirm private Deno, FFmpeg, FFprobe, yt-dlp, and gallery-dl are installed under Ghostblood's application-data runtime sandbox rather than the application folder.
- Before Initial Setup, verify a clean zero-profile/zero-tool install reaches the launch-ready state, produces `logs/startup-last.json`, and does not require system media tools. Verify an intentionally corrupt active update journal blocks Home until recovery is resolved.
- Launch with system copies of those programs absent, outdated, or placed earlier on PATH and confirm Ghostblood still uses only its sandbox copies.
- Run `python main.py` against the same application data and confirm it resolves the same sandbox components as the packaged executable.
- Confirm startup ignores any obsolete `handler-updates` or older packaged media-runtime folders and only resolves executables from the current application-data `runtime` sandbox.
- Enter the `update` action password and verify yt-dlp Stable/Nightly/Master and gallery-dl Stable/Dev-Nightly choices show installed and newest available versions.
- Confirm the exact currently installed newest channel build is disabled/greyed while alternative or newer builds remain selectable.
- Confirm missing runtime dependencies are repaired before profile update selection.
- Confirm yt-dlp reports Ghostblood's private Deno as its active JavaScript runtime during a YouTube resolution/download.
- Confirm profile updater panels remain mathematically centered horizontally and real progress reflects actual transferred bytes.
- Confirm Escape returns Preferences, Downloads, Guide, Preview, and the embedded/full-screen player directly to Home; from Home, Escape quits immediately with no close confirmation. Confirm Shift+Escape restarts immediately from focused child controls, while Ctrl+R and Ctrl+X remain available to native/focused controls rather than being intercepted as application shortcuts.
- Confirm Guide shows no vertical scrollbar, cannot retain a Preferences scroll offset, and preserves the full three-panel composition inside the standard 720 x 450 window at supported interface scales.
- Cancel a download and confirm completion text stays in the existing download-progress panel.
- Trigger a deliberately stalled handler and confirm the UI changes to `Waiting for media response` before the real no-output timeout ends the attempt.
- Test one download through each installed handler, Audio and Video, multiple-item queues, grouped sources, cancellation, Preview, Download History, and completed-file validation.
- Confirm partial-file cleanup and staged update rollback.
- Confirm current Ghostblood assets and OST playback load.

A Windows executable must still be built and exercised on Windows. Linux/source regression validates architecture and deterministic logic but does not replace native Windows acceptance of downloads, process handling, or setup networking.
