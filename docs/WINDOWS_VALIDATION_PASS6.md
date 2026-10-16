# v1.2.1 Alpha - Pass 6 Windows validation

Pass 6 is the native acceptance and corrective-hardening pass for the five-pass media-workflow redesign. It is not complete until the automated Windows run and the manual checks below have actually been performed on Windows 10 or Windows 11.

## Automated Windows gate

Run `BUILD_AND_TEST_WINDOWS.bat` on a 64-bit Windows development machine. For validation only, `yt-dlp`, `gallery-dl`, `deno`, `ffmpeg`, and `ffprobe` must be available on `PATH`; the script fails rather than silently skipping the real local-media test when any fixture is missing. These developer fixtures are not bundled into the application.

The automated gate must complete all of the following without a skipped required suite:

- PySide6 GUI runtime regression.
- Profile update worker regression.
- Isolated real local-media inspection, Video download, Audio extraction, stream verification, staging/publication, and Preview proxy regression.
- Complete source regression suite.
- Source integrity validation.
- PyInstaller folder build.
- Packaged executable `--smoke-test` launch.
- Release-contents verification proving no media profile/runtime executable is bundled.
- Version-correct ZIP, SHA-256 checksum, release manifest, and JSON validation reports.

## Fresh-install and sandbox acceptance

- Remove or temporarily rename the Ghostblood application-data directory and launch the packaged application with no Ghostblood profiles or runtime tools present.
- Confirm Home is not constructed before startup/bootstrap storage preflight succeeds.
- Complete Initial Setup and confirm yt-dlp, gallery-dl, Deno, FFmpeg, and FFprobe are installed only under Ghostblood's application-data runtime sandbox.
- Confirm none of those executables appear under the packaged application folder.
- Put unrelated or outdated copies of the tools earlier on system `PATH` and confirm Ghostblood still resolves only its application-data sandbox.
- Launch the same source tree with `python main.py` against the same application data and confirm it resolves the same sandbox state as the packaged executable.
- Verify startup recovery behavior with a valid interrupted transaction and with a deliberately corrupt/unrestorable active transaction.

## Media contract and capability acceptance

Use representative current sources for yt-dlp, gallery-dl, direct media, HLS/DASH, and embedded-media fallback where available.

- Request Video from a source conclusively identified as audio-only. Confirm the request stops before quality/folder setup and no downloader starts.
- Request Audio from a source conclusively identified as video-only. Confirm the same early mismatch behavior.
- Use a source whose capability inspection remains unknown. Confirm the UI requires explicit consent before attempting the download and defaults to No.
- If an unknown source is attempted, confirm final completion is impossible unless the published file passes the requested Audio/Video stream contract.
- Confirm attached cover art and standalone still images never satisfy the Video contract.
- Confirm Video without an audio stream is accepted, consistent with the current product contract.

## Execution plan, queue, and refresh acceptance

- Download a normal single item and confirm the selected mode, quality, destination, headers/cookies where needed, and exact resolver-selected item survive through execution.
- Download a grouped yt-dlp source and confirm each media item is a separate queue item.
- Download a multi-file gallery source and confirm each exposed file is a separate queue item and the downloader never falls back to downloading the whole collection for one selected item.
- Exercise a temporary/signed gallery item whose token changes on refresh. Confirm Ghostblood reacquires the same item identity.
- Exercise a source whose item identity changes or becomes ambiguous on refresh. Confirm Ghostblood stops rather than silently switching media.
- Confirm normal download, queue, Quick Redownload, and Custom Redownload all use the same execution-planning rules.

## Staging, verification, and publication acceptance

- During an active download, confirm fragments and intermediate media exist only in the item's private Ghostblood temporary workspace, not in the user's final destination.
- Confirm the final destination receives no file until output reconciliation and ffprobe verification succeed.
- Confirm a wrong-media, unreadable, or otherwise unverified result is not published and is not reported as completed.
- Confirm two plausible unreported media files in one staging workspace fail as ambiguous instead of being ranked or guessed.
- Confirm publication preserves the intended relative folder/naming structure.
- Download a file whose intended destination name already exists and confirm Ghostblood creates a unique non-overwriting name.
- Where practical, publish to a destination on another filesystem/volume and confirm the cross-filesystem handoff completes without exposing a partial final file.
- Confirm the private item staging workspace is removed after success, failure, and cancellation.

## Progress, cancellation, and live recording acceptance

- Confirm no transfer, merge, extraction, finalization, verification, or publication state displays 100 percent before successful publication. Only Completed may display 100 percent.
- Cancel an ordinary download during transfer. Confirm only that item's private staging state is cleaned and pre-existing destination files are untouched.
- Cancel during post-processing where reproducible and confirm the same destination-safe behavior.
- Stop an active live recording through the normal Stop action. Confirm Ghostblood finalizes the recording, verifies it, publishes it, and records a successful graceful live stop rather than a cancellation.
- Force a live finalization or verification failure and confirm no false successful completion is recorded.

## History and completion acceptance

- Confirm completed history records both the requested contract and the sanitized produced-media description.
- Confirm produced-media history contains no staging path, signed resolved URL, cookie, or request header.
- Confirm a wrong-media failure records enough produced-media evidence to explain the mismatch.
- Confirm pre-worker failures such as invalid execution planning or destination creation appear in failed history rather than disappearing.
- Confirm unstarted queue cancellations retain useful item title and resolver context.
- Confirm completion actions operate on the published destination path only.
- Confirm Unknown-artist rename/organization updates the published path and matching history record without overwriting an existing file.

## Playback and native GUI acceptance

- Open verified Audio and Video results internally and externally.
- Confirm H.264/MP4 video visibly renders through the Windows `QGraphicsVideoItem` path.
- Confirm embedded, Mini Player, and full-screen transitions retain the same playback session and position.
- Confirm full-screen Escape/F11 restoration, detached Mini Player navigation, opacity, dragging, and Always on Top behavior.
- Confirm Download Complete, progress, folder, confirmation, and error states use the intended radio-derived extender and remain centered at supported interface scales.
- Confirm Escape from non-Home returns Home, Escape from Home quits, and Shift+Escape restarts, including while a child control has focus.

## Real-site failure acceptance

- Exercise an authentication-required source and confirm it is classified as authentication rather than a generic download error.
- Exercise an unavailable/unsupported source and confirm the resolver's failure classification reaches the UI.
- Force a yt-dlp/FFmpeg/Deno runtime failure and confirm Ghostblood does not reinterpret it as permission to switch to another handler/source path.
- Exercise an expired temporary source and confirm exactly one appropriate refresh is attempted while filesystem and post-processing failures do not trigger source refresh.
- Confirm no test or failure path bypasses DRM/protection boundaries.

## Pass 27 original-failure regression

In addition to the broad acceptance above, complete `docs\PASS27_WORKFLOW_RUNTIME_ACCEPTANCE.md`. This focused gate specifically verifies that the controller-driven normal download path cannot bypass the location state, that native Explorer appears from that real workflow, that an incompatible existing gallery-dl is repaired before use, and that the original Audiochan `KeyError: 'created_at'` failure no longer occurs with a contract-compliant private runtime.

For the resolver/executor regression, also complete `docs\PASS35_MEDIA_WORKFLOW_ACCEPTANCE.md`. The deterministic Windows gate writes `windows-native-validation\pass35-media-regression.json`; while the original Audiochan source remains available, run the included live non-publishing probe before the manual full-download acceptance.

## Pass 29 native Explorer visible-rendering regression

Complete `docs\PASS29_QWINDOW_EXPLORER_HOST.md`. This focused gate verifies that the native Shell view is owned by the dedicated QWindow host, remains inside the actual frameless/translucent `GhostbloodWindow`, and changes visible pixels during controlled navigation. A valid COM object, HWND, or `IFolderView2` without visible Explorer rendering is a failure.

## Completion record

Record the Windows version, Python version, PySide6 version, display scaling used, Ghostblood ZIP SHA-256, automated report paths, sites/media exercised, and every corrective change required by native testing. If any correction is made, rerun the complete automated gate and all acceptance checks affected by that correction before marking Pass 6 complete.
