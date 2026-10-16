## Pass 26 dependency compatibility validation

Pass 26 adds a version-contract layer to the private runtime. Source and automated validation must prove all of the following:

- `dependency_contract.py` is the only production manifest for the five private media dependencies.
- A runnable gallery-dl older than 1.32.10, yt-dlp older than 2026.08.19, or Deno older than 2.3.0 is not execution-ready.
- Download, Preview, and source resolution use the compatibility-aware sandbox lookup rather than the raw management lookup.
- Initial Setup becomes incomplete when a currently installed profile/tool is below its floor and schedules that component for repair.
- Staged profile/runtime binaries are rejected before activation if their version is below the current contract, and active binaries are checked again after activation.
- Last Known Good and `.previous` recovery candidates must satisfy the current contract before they can become active.
- There is no website-specific conditional or error-string interception used to repair an extractor failure.

Final native Windows acceptance must additionally start from an existing installation containing a below-floor gallery-dl and verify that startup/Initial Setup repairs the private profile before Home becomes usable, then run a real gallery-dl-backed download through the complete UI.

## Update 52, Continuous Flavor Ellipsis Cadence

- Static regression scopes `LaunchActionButton.set_flavor_index()` and confirms it no longer resets `_dot_count`.
- The existing 525 ms ellipsis timer remains the sole cadence source while flavor text changes.
- `set_ready()` still clears the dot state and stops the timer when the launch button becomes ready.
- Update 51 footer disintegration/reformation code is intentionally unchanged in this pass.

## Update 51, Immediate Footer Disintegration Handoff

- Static regression verifies `launch.begin_footer_version_morph()` is invoked before `window.reveal_launch_handoff_chrome()` in the Unseal click path.
- Home's `bottom_version` is explicitly hidden during launch ownership and is revealed only at the completed version handoff before Home function-bar expansion begins.
- The footer animation uses linear timing, starts source-fragment destruction at progress zero, ends source destruction before target reformation begins, and contains no legacy overlapping `target_start = 0.30 + ...` path.
- Current source regression discovers 152 tests: 149 pass and 3 PySide6-dependent modules are skipped in this environment.
- Native Windows validation remains required for the subjective particle motion and exact perceived continuity at the final overlay swap.

## Update 50, Shift+Escape Restart Rekey

- Static regression confirms Shift+Escape is the only Ghostblood application restart shortcut and routes directly to `restart_application()` with no confirmation.
- Production `ghostblood/window.py` contains no `Key_R` application binding, so Ctrl+R is not reserved by Ghostblood. Ctrl+X remains unreserved as well.
- Plain Escape retains the existing contract: non-Home destinations return directly Home and Home quits immediately.
- GUI runtime regression verifies Shift+Escape invokes restart and a subsequent Ctrl+R does not invoke restart.

## Update 49, Direct Home Escape and Shortcut Removal

- Static regression confirms Home Escape routes directly to `self.close()` when no application status/notice extender is active. It does not open the close-confirmation extender.
- Non-Home Escape still returns directly to Home, including the player full-screen exit path.
- Historical Update 49 state: production `ghostblood/window.py` removed the `Key_X` application binding. Update 50 supersedes its Ctrl+R restart binding with Shift+Escape.
- The complete source regression suite currently runs 151 tests: 148 pass and 3 PySide6-dependent GUI modules are skipped in this environment.
- Native Windows/Qt verification remains required for actual key delivery and final GUI behavior.

## Update 30, Launch Screen Redesign Pass 2

- Static regression confirms the launch button, not the progress bar, is reparented as the sole transition survivor.
- The launch shell contracts into the stationary button, the button switches to the selected-radio renderer, and its geometry then moves to the exact live Audio center returned by Home.
- Home enters launch-handoff visibility before `window.show()`, so the main background/custom OS bar are the first main-GUI layers revealed while the normal function bar remains withheld.
- The launch transition no longer enables the ordinary six-pixel radio-extender shift. It targets the canonical idle Audio location.
- At handoff, Home reparents the real selected Audio control above a 1 × 1 function-bar shell and animates the actual `download_card` from that Audio center to its already-computed normal geometry. The Audio node stays stationary throughout expansion and is reattached to the completed function bar at the end.
- The non-GUI regression suite discovers 139 tests: 136 pass and 3 PySide6-dependent modules are skipped in this environment.
- Native Windows/Qt verification remains required for animation timing, clipping, translucency, and exact visual continuity.

## Update 29, Launch Screen Redesign Pass 1

- Confirm the launch window remains the exact Ghostblood 720 × 450 aspect ratio at every saved scale and preserves transparent rounded corners.
- Confirm the launch body uses `data/launch/v2/ghostblood_launch_background_exact.png` as a cover-fit background without stretching its aspect ratio.
- Confirm the black custom launch OS bar uses the packaged Ghostblood app icon and only the existing minimize and close control styles.
- Confirm the locked title/subtitle/tagline assets render over the supplied background with no additional center icon.
- Confirm the progress bar renders no text or percentage and the separate launch button beneath it carries the three flavor lines, then `UNSEAL THE RELIQUARY` at readiness.
- Confirm the flavor phrase stays fixed while its separate 0-to-3-dot ellipsis animates at the established 525 ms cadence.
- Confirm update/revert controls are absent when no real update/previous-version state exists.
- Pass 2 remains responsible for the new button-to-radio-to-Home-function-bar transition choreography.

## Update 28, Keyboard Navigation and Fixed Guide Layout

- Current static regression confirms Shift+Escape is the exact restart shortcut, Ghostblood contains no Ctrl+R or Ctrl+X application binding, and the legacy Ctrl+Alt+Shift chord is retained only for minimize.
- Escape handling no longer stops at the media-player full-screen boundary. A non-Home Escape exits full-screen if necessary and then returns directly to Home; Home Escape quits immediately when no status/notice extender is active.
- Guide is parented directly to `PreferencesPage`, not to the shared scrolling content widget. The Preferences scroll shell is hidden while Guide is active and its vertical policy is locked off.
- The current non-GUI regression suite discovers 139 tests; 136 pass and 3 PySide6-dependent modules are skipped in this environment. Native Windows/Qt verification remains required for actual key delivery, confirmation animation, and fixed Guide rendering.

## Update 24, Transactional Updates and Last Known Good

Validation additions:

- Update transaction rollback restores overwritten files and removes files that did not exist before the transaction.
- An uncommitted transaction left on disk is restored on startup before the runtime sandbox is published.
- A committed transaction marker prevents a completed update from being incorrectly rolled back if journal cleanup is interrupted.
- Last Known Good files are SHA-256 and size checked before use; a tampered snapshot is rejected.
- A corrupt active profile can recover from Last Known Good when no verified `.previous` executable is available.
- Profile and runtime updater sources both use the shared transaction layer, and profile-registry mutation occurs inside the profile update transaction.
- Transaction targets outside Ghostblood application data are rejected.

## Update 23, Product Boundary and Legacy Cleanup

- Startup uses only the current application-data `runtime` sandbox and does not scan or migrate `handler-updates`, pre-Reliquary application data, or older packaged media-runtime folders.
- Current profile storage accepts only the current schema and supported handler ids; obsolete profile layouts are not inferred into live profiles.
- Interrupted activation recovery remains available for the current sandbox through verified `.previous` executables.
- Packaged application assets are read-only resources. `AppPaths.create()` creates writable folders only below application data and never creates or changes packaged `data/` or OST directories.
- PyInstaller resource lookup uses the collected resource root without changing the single application-data media-runtime model.

## Update 16, One Sandbox Hardening

- Startup recovery restores a verified `.previous` executable when an interrupted activation leaves the active profile/tool missing or invalid.
- Legacy Update 13/14 migration now rejects executable files that fail their version probe and does not migrate their metadata.
- Profile availability is based on a successful version probe rather than path existence, and download preflight uses the same health check for required sandbox programs.
- Profile and runtime installers preflight private-sandbox writeability, retry transient transfers, and reject incomplete known-size downloads.
- Initial Setup profile installation and profile-registry changes are transactional as a group; shared runtime dependencies remain reusable after a profile-stage failure.
- Runtime metadata replacement is atomic.
- Current Linux/source regression discovers 108 tests: 105 pass and 3 skip because PySide6 is unavailable in this environment. The profile-updater module was also run separately with a minimal QtCore stand-in: all 8 updater tests pass, including invalid-sandbox detection, storage preflight, staged rollback, and truncated-transfer retry.
- A separate Initial Setup transaction exercise confirms that when one profile succeeds and a later profile fails, the earlier profile directory and profile registry are restored exactly while shared runtime dependencies remain reusable.

# Validation

## Update 15, One Sandbox Runtime Realignment

- The active media runtime is one application-data sandbox for source and frozen launches; media lookup has no system-PATH fallback.
- Fresh profile storage remains empty until setup or explicit installation registers a handler.
- The Windows application release intentionally contains no yt-dlp, gallery-dl, Deno, FFmpeg, or FFprobe runtime. Release verification rejects legacy bundled handler/media-tool directories.
- Update 13/14 handler-update storage can be copied forward into `runtime/profiles` as one-time migration input without remaining an active runtime.
- yt-dlp, gallery-dl, Deno, FFmpeg, and FFprobe resolution now goes through sandbox paths. yt-dlp receives the private Deno and FFmpeg paths explicitly.
- The updater checks private runtime dependencies before channel selection, uses byte-measured transfer progress, shows newest available versions per channel, and disables an exact installed-current choice.
- Download cancellation completion stays in the existing progress message area. Handler locating has a waiting status and a real sustained no-output timeout.
- Current Linux/source regression discovers 104 tests: 101 pass and 3 skip because PySide6 is unavailable in this environment. The skipped modules are GUI runtime, local-media end-to-end, and profile-update worker tests.
- Production Python compiles successfully. Source/release validation is run again after generated cache cleanup before packaging the source checkpoint.

## Update 14, Private Deno and Updater UI Refinement

- Source validation passes with the private Deno/runtime routing, centered profile-update geometry, byte-driven updater progress, and radio-extender cancellation notice in place.
- The Linux regression pass discovers 100 tests: 97 pass and 3 skip because PySide6 is unavailable in the validation environment.
- The profile-updater module is also exercised separately with a minimal Qt stand-in: all 5 updater tests pass, including release-size capture, real overall byte percentage, staged activation, and rollback.
- Release verification now requires `_internal/media_tools/deno.exe` alongside FFmpeg and FFprobe.
- Windows build automation verifies or installs Deno, packages the private executable, and smoke-tests `deno.exe --version` from the completed application folder.
- yt-dlp receives an explicit `--js-runtimes deno:<private path>` argument in source resolution, Preview preparation, and download execution.
- The updater progress track uses measured bytes only. When the remote total is genuinely unavailable it remains unfilled instead of running a cosmetic progress animation.
- Download-cancellation completion messaging now uses the application radio-indicator extender.

## Update 13, Profile Channel Updater

- The `update` action password is handled before ordinary hashed secret lookup and exits password mode without changing the unlock mask or applying the failed-passcode cooldown.
- Release discovery keeps the profile/channel contract explicit: yt-dlp uses Stable, Nightly, and Master; gallery-dl uses Stable and Dev / Nightly.
- ApplicationConfirmationExtender now supports status, channel-choice, confirmation, and notice states while retaining the existing close/restart behavior and shared radio-node surface.
- Profile installation downloads to a staging file, rejects unexpectedly small payloads, verifies a published SHA-256 digest when available, requires a successful `--version` probe before and after activation, and restores the previous application-data profile if activation fails.
- Updated profile executables live outside the packaged application under `handler-updates`. Startup only prepends an updated profile directory after its executable passes a version probe, preserving the bundled handler runtime as the fallback.
- Current Linux source validation discovers 98 tests: 95 pass and 3 are skipped because PySide6 is unavailable in this environment. The skipped modules are GUI runtime, local-media end-to-end, and profile-update worker tests.

## Update 12, Download Progress and UI Corrections

- Standard gallery-dl downloads use a custom newline-delimited progress contract instead of parsing its carriage-return terminal animation. Known-length records carry downloaded bytes, total bytes, percentage, and speed into `ProgressUpdate`; unknown-length records carry transferred bytes and speed without inventing a percentage.
- gallery-dl stdout and stderr are configured for line buffering and write-through so redirected progress records are consumable during transfer.
- gallery-dl reports `Locating media` / `Locating source media`, then `Connecting to media`, and enters a `Downloading ...` state only after its first real transferred-byte progress record.
- yt-dlp derives percentage from downloaded/total byte counters when the formatted percentage field is missing.
- Home's progress-stage canonicalizer preserves distinct resolving, locating, connecting, downloading, extraction, merge, and finalization stages.
- The decorative player emblem beneath the timeline is absent from both runtime layout and the required player asset set.
- The Home URL field extends to the Download button's right edge and the URL `+` control is parented to Home and positioned outside the dark function bar.
- Regression suite result in this environment: 96 tests discovered, 94 passed, 2 skipped because PySide6 is unavailable.

## Update 11, Player Fidelity Hotfix 1

- Embedded and full-screen player geometry is scaled from the locked 1468x795 concept surface, independent of the application DPI scale.
- The locked full-player reference, control-strip crop, and SHA-256 asset manifest are packaged under `data/player` for future visual verification.
- Generic Qt media-icon fallbacks are disabled; the player uses the packaged Ghostblood assets only.

## Update 11, Video Rendering and Control Redesign

- Reliquary playback now uses `QGraphicsVideoItem` as the `QMediaPlayer` video output instead of manually painting frames from a shared `QVideoSink`.
- Embedded, Mini Player, and full-screen surfaces each own a graphics video item; the same active `QMediaPlayer` switches only its video output item when presentation mode changes.
- The approved player concept is represented by a floating dark control capsule, separate lower timeline, left/right time readouts, upper-left media title, and centered Ghostblood emblem.
- The approved player button artwork is packaged under `data/player` and loaded through `MediaPlayerPage.configure_visual_assets`; no runtime image regeneration is used.
- Runtime regression coverage injects a synthetic `QVideoFrame` through `QGraphicsVideoItem.videoSink()` and verifies that the graphics surface remains below the visible control overlay when PySide6 is available.

## Update 10, Download Runtime Hotfix 1

- gallery-dl non-percentage output lines do not reset an already determinate Ghostblood progress fill.
- gallery-dl is explicitly launched with terminal progress enabled and a zero-second progress delay.
- successful worker results are reconciled only inside the current private item staging workspace; an exact reported final path is preferred, and an unreported fallback must be uniquely identifiable before verification and publication.


## v1.1.0 Alpha source validation

- 98 tests were discovered in the current regression suite.
- 95 tests passed in this Linux environment.
- The GUI runtime, local-media end-to-end, and profile-update worker modules were skipped because PySide6 is not installed here.
- All production Python modules pass syntax compilation.
- Source-tree validation passes after generated caches are removed.
- Source inspection, Preview, and Download now share the same `SourceResolver` contract.
- Direct media, HLS, DASH, iframe/embedded discovery, authentication-required pages, expired signed sources, request-context preservation, and DRM boundaries have dedicated regression coverage.
- Preview preserves resolver-selected engine, original URL, headers, and Site Session cookie context before preparing its stream.
- Quick and Custom Redownload re-resolve the original history URL rather than forcing the historical engine.
- Download History never persists a temporary resolved source URL.
- Normal GUI downloads carry the resolver-selected engine and source context into `DownloadWorker` with `preflight_resolved=True`, so the worker does not immediately repeat the former compatibility probe.
- Non-preflight worker callers resolve through the same `SourceResolver` once before download. A stale, expired, unavailable, or otherwise drifted preflight source triggers one fresh original-URL resolution and one retry; processing and filesystem failures do not trigger network re-resolution.
- Queue items preserve the resolver-selected engine and temporary-source state through download setup. Resolver fallback remains available when a genuine source refresh is required.
- Static routing checks confirm there are no Bunkr, Facebook, ASMRFree, FastestPlay, or other domain-specific download branches.
- The version number remains declared only in `ghostblood/version.py` within production Python.
- Update 9 source validation rejects duplicate top-level definitions, duplicate methods within a class, and byte-identical production Python modules.
- Update 9 removes confirmed dead production definitions and centralizes the radio-extender paint path and common Download History record fields while removing the unused duplicate Preview geometry helper.
- Literal stylesheet object-name selectors were audited against current production `setObjectName` values; obsolete unmatched selectors were removed.
- Preferences assets were reduced to the files loaded by the current interface; an all-file SHA-256 scan now finds no byte-identical nonempty files in the source tree.
- Windows build scripts now require a successful PySide6 import and run `tests.test_gui_runtime` explicitly before the full regression suite.
- Update 10 moves Preferences, video playback, application chrome, and download orchestration into responsibility-focused modules while static AST comparison confirms that the extracted UI/chrome class bodies retain their Update 9 method structure.
- `ResolvedSource` is now the sole inspection/resolution result contract; the duplicate `SourceInspectionResult` and `SourceResolver.probe_profile()` paths are absent.
- `pages.py` is reduced from 7,523 to 4,431 lines, `window.py` from 3,400 to 1,389 lines, and `themes.py` from 1,150 to 981 lines. Total production Python is 17,845 lines.
- The stylesheet no longer builds or appends a separate `ghostblood_overrides` layer, and a selector audit finds no exact duplicate selector headers in the canonical stylesheet.
- A rendered stylesheet-cascade comparison against Update 9 at 100% scale finds the same final declarations for active selectors; differences are limited to removed `HistoryDetails` and Preferences-scoped `FieldLabel`/`PageDescription` selectors that have no current widget in those scopes.

- The active-download function bar uses the custom pale `DownloadProgressTrack`; the old `QProgressBar` and separate acceleration badge are absent.
- Known download percentages drive the visible progress fill directly through 100%; unknown-duration stages keep the pale track empty instead of looping a fake progress sweep.
- Progress text is rendered in the inline stone extension grown from the media radio indicator instead of inside the progress track, with high-contrast active-download text.
- Download completion now uses the external radio-node-and-stem extender rather than a modal Windows dialog.
- Open in Reliquary now occupies the complete application body below the custom OS bar; the old scroll/sidebar player composition is removed.
- While that player is active, the contextual navigation action is Close and unloads the player before returning Home.
- The existing Download/Record/Cancel/Stop button geometry and behavior remain intact.
- Global Escape handling returns Preferences, Downloads, Guide, Preview, and Player views to Home; Escape on Home opens the close confirmation.
- Ctrl+Alt+Shift+Z minimizes, Ctrl+Alt+Shift+X opens close confirmation, and Ctrl+Alt+Shift+R opens restart confirmation from any focused control; the plain Ctrl variants are not app-level shortcuts.
- Close and restart confirmations use the external radio-node-and-stem extender rather than QMessageBox or another modal system dialog; the extender is aligned to the selected Home media radio-node position while the underlying function bar is suppressed.
- `DEVon` sets the complete secret unlock mask and `DEVoff` clears it, while preserving the normal hashed passcode system for ordinary secrets.
- Preferences switches use their complete painted pill as the click target, with explicit visible knobs for enabled states and hardened inert behavior for intentionally disabled controls.
- Check for Updates remains locked off and non-interactive until a release channel exists.
- The Preferences footer divider is removed while Restore Defaults and the centered ornament remain; Downloads content now fits above the bottom edge without clipping.
- What's New contains only the single most recent release entry and allocates the full information card to that update.
- Download Complete centers its stone body vertically while retaining the existing radio-node anchor position through expansion and retraction.
- Download Complete action buttons derive width from rendered label metrics plus explicit padding instead of fixed narrow widths.
- Completed files inside an `Unknown` artist folder expose an inline Name Artist / Rename workflow; successful organization preserves the media extension, avoids overwriting an existing file, removes an empty `Unknown` folder, and updates the matching completed-history path.
- Standard gallery-dl runs now request immediate machine-readable newline progress records so real byte and percentage updates reach the determinate progress path during transfer when the source reports a total size.
- Source inspection preserves uploader/artist metadata; yt-dlp-backed items with no identifiable artist reopen the location step before download so the artist and optional single-file rename can be supplied in advance.
- Pre-download rename input is normalized as a filename stem so entering a familiar media extension does not produce a doubled extension; the downloader still preserves the actual final extension.
- Live Download History refreshes explicitly show rebuilt rows, keeping Preferences → Downloads consistent with direct Downloads navigation.
- Reliquary video playback supports embedded, Mini Player, and full-screen presentation states while retaining one active `QMediaPlayer` session and switching its supported `QGraphicsVideoItem` output between normal Graphics View surfaces.
- Full-screen playback uses a separate borderless Graphics View surface and hides the main Ghostblood window rather than minimizing it; Escape/F11 returns the same playback session to its prior embedded or Mini Player state.
- Mini Player is movable, provides 35-100% opacity control and optional Always on Top behavior, and can remain active while the main GUI navigates to other pages.
- Mini Player and full-screen playback reuse the same transient play/pause, seek, time, volume, mute, Mini, and full-screen controls, including the 2.5-second inactivity hide cycle.

## Outstanding runtime validation

The complete PySide6 GUI runtime suite still needs to run on a Windows development machine with the project requirements installed. That pass must verify:

- the exact Preferences geometry at 75%, 100%, 125%, 150%, and 175%
- immediate visible Background Motion changes on both Home and Preferences
- Immediate-apply settings and Restore Defaults behavior
- the Downloads history workflow with enough records to require scrolling
- start-minimized launch and taskbar restoration
- successful and failed completed-file validation
- Download Complete alignment and button-label padding at 75%, 100%, 125%, 150%, and 175%
- Unknown-artist organization, including pre-download artist/file naming, artist-folder creation, blank-artist fallback, filename changes, collision handling, and history refresh
- live standard gallery-dl byte/percentage updates against representative known-size and unknown-size downloads, confirming that the status changes to Downloading only after transfer begins
- Preferences → Downloads history refresh after navigating from General and Maintenance
- visible decoded video rendering through the `QGraphicsVideoItem` path on Windows, including representative H.264/MP4 media
- the locked player assets at all supported interface scales, including play/pause state swapping and icon sharpness
- pixel-level visual comparison of the embedded player against `data/player/locked_player_reference.png`, especially title placement, capsule size/height, timeline thickness, and time-label spacing, while confirming the unrequested lower emblem is absent
- embedded → full-screen → embedded playback continuity with no source reload or position reset
- embedded → Mini Player → embedded continuity, Mini Player dragging, opacity adjustment, and Always on Top on Windows
- full-screen Escape/F11 behavior, main-window hiding/restoration, transient controls, and cursor auto-hide across multiple-monitor setups
- detached Mini Player playback while navigating Home, Preferences, Downloads, and Guide in the main GUI
- URL add-control placement at all supported interface scales, including long URLs with the cursor at the tail
- resolver status sequencing through yt-dlp, gallery-dl, and embedded-media fallback
- Ctrl+Alt+Shift+Z/X/R behavior from text fields and non-Home pages, with plain Ctrl+Z/X/R left to normal control behavior
- close/restart confirmation alignment to the active media radio node with the Home function bar fully suppressed underneath
- the final PyInstaller folder release with no bundled media profiles/tools, followed by Initial Setup/bootstrap into the application-data sandbox
## Startup/bootstrap reliability

- A clean application-data root with no profiles or private tools completes bootstrap successfully.
- Writable application-data, temporary-data, logs, and runtime storage are preflighted before Home can be constructed.
- A valid uncommitted update transaction is restored before the runtime root is published.
- A corrupt/unrestorable active update journal remains on disk and blocks runtime publication.
- Startup cleanup removes only Ghostblood-owned state older than the safety threshold and preserves fresh temporary files.
- `logs/startup-last.json` records both ready and failed bootstrap attempts without becoming a prerequisite for startup.
- Early application-data initialization failures still show the packaged launch surface instead of exiting without GUI feedback.
## Download pipeline reliability

- Verify an yt-dlp/FFmpeg/Deno runtime failure returns a runtime failure without invoking an alternate source fallback path.
- Verify filesystem and post-processing failures do not trigger stale-source refresh, while an expired temporary signed source still does.
- Feed dense yt-dlp progress records and confirm Qt-facing updates are coalesced while completion is held below 100 percent until final output is verified.
- Exercise merge/extract/move output lines and confirm the Home progress stage remains visible through post-processing.
- Create both an intermediate yt-dlp component file and a final merged media file and confirm reconciliation selects the final file. Confirm a process-level success with only sidecar/incomplete files is converted to failure.


## Launch Redesign Pass 3 hardening

Update 31 adds deterministic transition-hardening coverage for the launch-to-Home handoff. The automated suite verifies exact launch/main window coincidence, post-show recapture of the live Home Audio/function-bar targets, shared selected-radio rendering between launch and Home, component-to-button collapse behavior, and button-to-radio sequencing.

This environment does not include PySide6 and is not Windows, so native frame-by-frame visual timing, compositor transparency, and animation smoothness remain subject to real Windows validation. The build is structurally hardened and source-validated, but native visual verification is not claimed here.
## Windows Explorer final acceptance

The current Windows file-browser architecture is defined by `docs/PASS38_FINAL_EXPLORER_ACCEPTANCE.md`. `BUILD_AND_TEST_WINDOWS.bat` must run `tests.test_windows_shell_browser_native` on an interactive Windows desktop and produce `windows-native-validation\pass38-final-explorer-acceptance.json`. Historical Pass 19/28/29/30/31/32/36/37 browser documents are not alternative active runtime paths.

