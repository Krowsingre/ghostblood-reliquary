# Plan: today's open work (25 Dec 2026)

A plan for audit. No app code is changed by this document or its PR.

Checked against `main` at **96c5ff7** (PR #5 merged; `ghostblood/version.py` still says `1.2.12-alpha`), the release list on GitHub, and the last CI run of PR #5 (commit c09cf47, job 159905092696). Line numbers are for 96c5ff7.

**Labels**
- **Verified**: I read the code, the release, or the CI log, and it says this.
- **Inferred**: my judgement or a prediction. Not run, not seen.

---

## 0. Order at a glance

| # | Work | Size | Depends on | Ships in |
|---|------|------|-----------|----------|
| A | Release 1.2.13: installer entry in `latest.json`, installer-based self-update, move zip users to the installer | Medium | Nothing. Must go first: it is the channel every later fix ships through, and the 1.2.12 → 1.2.13 step happens once | 1.2.13 |
| B | Maximize with an auto-hiding taskbar (check, then fix if needed) | Small | Nothing | 1.2.13 |
| C | Player and Preview black video area: rounded bottom corners | Small | Nothing | 1.2.13 |
| D | PR #5 leftovers: remember window size/position, drag smoothness, red CI, stale comments and releases | Small | Nothing | 1.2.13 |
| E | yt-dlp update dialog rebuilt on Maintenance | Medium | Nothing blocking now that PR #5 is merged | 1.2.14 |
| F | Pages fill the window, one page per PR | Large | E first, so the dialog is built the new way and not converted twice | 1.2.14 onward |

Why this order (inferred): A has a one-shot migration and a real bug (section A, cause 4) that grows with every installed copy that zip-updates. B, C and D are small and can ride along with A. E and F are UI work that touches `window.py` and `pages.py` heavily, so they go after the release work is out of the way.

---

## A. Release 1.2.13 and installer-based self-update

### What is there now

- **Verified.** `windows-release.yml` builds the Inno Setup installer (step "Build the installer"), installs it silently on the runner, runs the installed copy's `--smoke-test`, and uninstalls it. PR #5's last run: "Installer: install, smoke test and uninstall passed."
- **Verified.** "Publish the update" attaches the Setup exe, the zip and `latest.json` to a `v<version>` release, and skips if the tag exists. `version.py` is still `1.2.12`, and `v1.2.12-alpha` exists, so the merge of PR #5 publishes nothing. The live `v1.2.12-alpha` release has only the zip and `latest.json`.
- **Verified.** `tools/release_update.py package` (lines 90-119) writes `latest.json` with one entry, `platforms.windows-x86_64` = the zip. It runs **before** the installer step in the workflow, so the installer cannot be in the manifest without moving or splitting that step.
- **Verified.** The updater (`app_update.py`) only knows zips: `parse_manifest` reads only `platforms["windows-x86_64"]` (line 131) and ignores other keys; `stage_update` downloads to `Ghostblood-<v>.zip` and unpacks it (lines 281-324); at next start `apply_staged_update` (line 392) writes a `cmd` helper that moves `<install>` to `<install>.previous` and `<install>.update` to `<install>` (lines 362-389); `clean_after_update` deletes `.previous` (line 425).
- **Verified.** The signature covers `version | url | size | sha256` of one entry (`signed_message`, line 96), not the platform key. A second entry signed the same way is just as safe because its URL differs.
- **Verified.** Settings and app data live in Qt's `AppLocalDataLocation` (`paths.py:76-79`), the same folder for every copy, whatever folder the exe is in. There is a single-instance lock there (`app_health.py:22-27`), so two copies cannot run at once.
- **Verified.** `installer/ghostblood.iss`: `AppId={AF014856-…}`, unchanged in every commit of PR #2 and on main; `DefaultDirName={localappdata}\Programs\Ghostblood Reliquary`; `PrivilegesRequired=lowest`; `[Run]` opens the app with `nowait postinstall` (no `skipifsilent`); `[InstallDelete]` clears `{app}\_internal`. The header comment is stale: it names `windows-build.yml` and says `app_update.py` runs the installer, which main's updater does not do.
- **Verified.** The old draft release `windows-build-latest` (unsigned zip, 23 Dec) still exists as a draft.

### Causes of today's problems

1. **No installer entry in `latest.json`** (verified, above). Nothing in the app can fetch or run the installer.
2. **Zip copies stay zip copies** (verified): the only update path is the folder swap, so nobody moves to the installer unless they download it by hand.
3. **Why you may have two copies** (inferred, from the code; I could not look at your PC). Not the App ID: it has never changed, so Windows sees one app. The likely causes, most likely first:
   - The folder you unzipped (for example a `ghostblood-reliquary-main` or `Ghostblood-Reliquary-…-Windows-x64` folder in Downloads) is one copy, and the installer put a second one in `%LOCALAPPDATA%\Programs\Ghostblood Reliquary`. The installer never looks for or removes a zip copy, and Windows only lists the installed one under Installed apps. Both share the same settings and history.
   - The folder swap leaves siblings beside the app folder: `Ghostblood Reliquary.update` while an update waits, and `Ghostblood Reliquary.previous` if deleting it failed (`clean_after_update` uses `ignore_errors=True`). Each has a full `Ghostblood Reliquary.exe` in it, so it looks like a second copy.
   - A desktop shortcut (installer option, unchecked by default) plus a Start menu entry plus a pinned zip copy.
4. **New bug found while checking: an installed copy that self-updates loses its uninstaller** (verified by reading the code path, not run). `can_self_update` is true for the installed folder (its parent is writable). The swap moves the whole folder, including `unins000.exe` and `unins000.dat`, into `.previous`, which is then deleted; the zip has no uninstaller in it. After that, Installed apps still shows the old version and Uninstall fails. Any copy installed from a CI artifact of PR #5 or main and left on Update on Startup will hit this at 1.2.13.

### Fix

1. **Manifest (`tools/release_update.py`)**: split `package` into `package-zip` and `manifest`, or let `package` take an optional Setup exe path. The workflow then runs: build zip → build installer → write `latest.json` with both entries:
   - `platforms.windows-x86_64` → the **zip**, signed as today. Every 1.2.12 copy reads only this and updates the way it already knows how. This must never point at the installer while any 1.2.12 copy is out there.
   - `platforms.windows-x86_64-setup` → the **Setup exe**, `{url, size, sha256, signature}`, signed the same way. 1.2.12 ignores it.
2. **Updater (`app_update.py`)**:
   - `parse_manifest(data, platform="windows-x86_64")` takes the key to read; the same checks apply (own-releases URL prefix, size limit, sha256 format, signature present).
   - New `install_kind(folder)`: `"installer"` if `unins000.exe` and `unins000.dat` are in the app folder (and, as a second check, the `HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\{AF014856-…}_is1` key's `InstallLocation` matches); otherwise `"portable"`.
   - **Installed copies**: download `windows-x86_64-setup` to `updates/`, verify size, sha256 and signature, and at next start (same place as `apply_staged_update`, `app.py:129`) run it with `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /DIR="<this folder>"`, then exit. The `[Run]` entry starts the new version (Inno runs `postinstall` entries in silent mode unless `skipifsilent` is set; from Inno's documentation, not tried here).
   - **Installed copies never use the folder swap.** This closes cause 4.
   - **Portable copies**: keep the zip swap as it is.
   - Keep one switch, Update on Startup, and the Preferences Check for Updates button; both use the same choice.
3. **Moving zip users to the installer** (portable 1.2.13+):
   - After a portable copy is on 1.2.13, Preferences shows one line under Update on Startup: "This copy runs from a folder. Install Ghostblood to get Start menu entries and updates." with an Install button. Not a startup pop-up.
   - Install downloads and verifies `windows-x86_64-setup`, runs it **with the normal wizard** (not silent, so you choose and see the folder), and passes `/MIGRATEFROM="<old folder>"` through to the app via a one-off marker file in app data (Inno does not need to know about it).
   - On first start, the installed copy sees the marker and asks once: "Ghostblood is installed. Remove the old copy in <folder>?" Remove / Keep. Remove deletes **only the files the portable zip shipped**: the list of paths in that version's zip, written into the folder as `ghostblood-files.txt` when the zip is built. Anything else in the folder (downloads, notes, other files) is left where it is, and the folder itself is removed only if it is then empty. Nothing is removed if the folder has an `unins000.exe`, or if the file list is missing (older zips): then the prompt only says where the old copy is.
   - Settings and history are not touched: they are in app data, shared by both (verified above). Downloads are **not** always in app data: the default folder is `~/Downloads` and any folder can be chosen (`preferences.py:1502-1504`), so a portable folder can hold downloads. That is why Remove deletes only the shipped files.
4. **Repair for copies already hit by cause 4**: on start, if the Uninstall registry key for this App ID points at this folder but `unins000.exe` is missing, show the same Install line ("Reinstall to fix Installed apps"). Running the Setup exe once over the folder restores the uninstaller.
5. **Workflow**: reorder the steps as in 1; after "Publish", nothing else changes. Update the `.iss` header comment. Delete the `windows-build-latest` draft release: **approved by embre on 25 Dec**. This session is not allowed to delete releases, so embre deletes it on the Releases page.
6. **Bump `version.py` to 1.2.13** in the PR that ships this, so the merge publishes `v1.2.13-alpha`.

### Code touched

`tools/release_update.py`, `.github/workflows/windows-release.yml`, `ghostblood/app_update.py`, `ghostblood/app.py` (startup apply), `ghostblood/window.py` (`check_for_app_update`, `install_staged_app_update`, lines 1111-1140), `ghostblood/preferences.py` (Install line), `installer/ghostblood.iss` (comment only), `ghostblood/version.py`, `CHANGELOG.md`.

### Tests

- `tests/test_app_update.py`: manifest with both entries parses each key; a 1.2.12-style parse of the new manifest still returns the zip; the setup entry fails if its signature is for the zip URL; `install_kind` for a folder with and without `unins000.*`; an installed copy never stages a zip; the helper command line for the installer has the right flags and folder; the migrate prompt only deletes a folder with the exe and no uninstaller.
- CI (`windows-release.yml`, new step after "Test the installer"): install 1.2.13's Setup exe, then run that installed copy's updater against a local `latest.json` that points at a **second installer built with `/DAppVersion=1.2.14-alpha`** (a renamed exe keeps its compiled version, and `parse_version` accepts only `X.Y.Z[-stageN]`), signed with a throwaway test key that the test build embeds instead of the real one, and check `unins000.exe` is still there and the uninstall registry key shows the new version. Then uninstall.
- CI: unzip the portable zip to a temp folder, check the 1.2.12 code path (`parse_manifest` from the `v1.2.12-alpha` tag, imported from a checkout) accepts the new `latest.json`.

### What you will see

- The 1.2.13 release page has `Ghostblood-Reliquary-Setup-1.2.13-alpha.exe`, the zip, and `latest.json`.
- Your 1.2.12 zip copy, with Update on Startup on, updates itself to 1.2.13 and stays where it is.
- That copy's Preferences shows "Install Ghostblood"; pressing it opens the installer; after it finishes you are asked once whether to remove the old folder.
- An installed 1.2.13 updates to 1.2.14 by itself; Installed apps then shows 1.2.14 and Uninstall still works.
- No `windows-build-latest` on GitHub.

### Risks

- **One-shot step** (verified from the code path): whatever `windows-x86_64` points at is what every 1.2.12 copy applies. If it ever points at the Setup exe, those copies fail to unpack it.
- Silent install with `/CLOSEAPPLICATIONS` while Ghostblood is still exiting: the app must exit before the installer reaches the copy step. Starting the installer from a tiny helper that waits for the PID (as the zip helper already does) avoids a race (inferred).
- SmartScreen "unknown publisher" on the Setup exe, because there is no code-signing certificate (inferred; same as today's exe).
- About a minute of extra CI time per build for the extra test (inferred).

**Effort**: about one day of work, one PR. **Order**: first.

---

## B. Maximize with an auto-hiding taskbar

### What is there now

- **Verified.** Maximize calls `showMaximized()` (`chrome.py:863-868`). `fills_screen()` (`window.py:1964-1973`) treats both Maximized and FullScreen as maximized, and `changeEvent` (`window.py:2508-2520`) no longer undoes a FullScreen state. That is the fix for "Maximize snaps back" when the taskbar hides.
- **Verified.** CI's real-window check (`tools/windows_gui_check.py`) passed on PR #5: maximized geometry `0,0 1024×720` on the runner's screen. The runner's taskbar does **not** auto-hide, so the auto-hide case has never been tested anywhere.
- **Verified.** Nothing in the code reads the taskbar's auto-hide state (no `SHAppBarMessage`, `ABM_` or similar).

### What may still be wrong (inferred)

A frameless window that covers the whole monitor is treated by Windows as a full-screen app. With an auto-hiding taskbar, that usually means **the taskbar no longer slides up when you move the mouse to the bottom edge** while Ghostblood is maximized. This is a well-known Windows behaviour for frameless apps, not something I have seen on Ghostblood.

### Fix

1. **Check first**: add an auto-hide pass to `tools/windows_gui_check.py`: turn auto-hide on with `SHAppBarMessage(ABM_SETSTATE, ABS_AUTOHIDE)` through `ctypes`, maximize, record the geometry, check that the window stays maximized for 2 s (no snap back), check that a 1-pixel strip on the taskbar edge is not covered, restore auto-hide to its old state in a `finally`. Screenshot each step.
2. **If the strip is covered** (expected): when maximized and the taskbar on this monitor auto-hides (`ABM_GETSTATE` and `ABM_GETAUTOHIDEBAREX` for the edge), set the window geometry to the screen minus 1 px on that edge. Re-apply on `WM_SETTINGCHANGE` and when the window moves to another monitor. Keep `fills_screen()` true so corners stay square.
3. If the check passes without the fix, add only the check.

### Code touched

`tools/windows_gui_check.py`; if needed, `ghostblood/window.py` (maximize geometry, `changeEvent`, a small `taskbar.py` helper with the `ctypes` calls, Windows only, no-op elsewhere).

### Tests

The CI check above (real Windows). On Linux: a unit test that the helper returns "no auto-hide" and the window geometry is untouched off Windows.

### What you will see

With auto-hide on: Maximize fills the screen, stays maximized, and moving the mouse to the bottom edge slides the taskbar up over Ghostblood. Restore and Maximize keep working.

**Open question for you**: does the taskbar come up for you today when Ghostblood is maximized? One answer tells us whether step 2 is needed.

**Effort**: half a day. **Risk**: low; Windows-only code behind a check.

---

## C. Player and Preview black video area: square bottom corners

### Cause (verified)

- PR #5 fixed Settings only: `window.py:2421-2427` passes the body radius to `PreferencesBackdrop.set_bottom_corner_radius`, and its `paintEvent` clips to a rounded path (`preferences.py:271-283`).
- The player's `video_widget` and Preview's `canvas` are `GraphicsVideoCanvas` (`video_player.py:79-117`) filling the whole page (`video_player.py:1142`, `preview.py:1372-1379`). It paints `#050505` three ways: its own style sheet (`WA_StyledBackground`), the scene background brush, and the view background brush. The page runs to the bottom of the window, so the black reaches both bottom corners, which are square.
- PR #5's description says the same: "The media player and Preview still draw their black video area into the corners."

### Fix

1. Give `GraphicsVideoCanvas` a `set_bottom_corner_radius(r)` like `PreferencesBackdrop`.
2. Make the canvas widget, the `QGraphicsView` and its viewport transparent (no style-sheet background, `NoBrush` view background, `WA_TranslucentBackground` on the viewport), and draw the black fill in the view's `drawBackground` through the same rounded path (bottom corners only).
3. Put the `QGraphicsVideoItem` under a parent path item with `ItemClipsChildrenToShape` set to the same rounded path, so the picture itself does not reach the corners when the video is taller than the area.
4. `window.py` passes the body radius to both canvases where it already does it for Settings, and 0 when maximized. Mini player and full-screen windows keep square corners (they are separate windows).
5. Turn the radius logic into one helper (`rounded_bottom_path(rect, r)`) used by Settings, the player and Preview, so the next page cannot bring the bug back.

**Fallback if step 3 shows jagged edges or costs frame rate** (inferred risk): inset the video item by the radius at the bottom only, so the picture never touches the corners, and keep the rounded black fill.

### Code touched

`ghostblood/video_player.py` (`GraphicsVideoCanvas`), `ghostblood/preview.py` (passes the radius), `ghostblood/window.py:2421-2427`, `ghostblood/preferences.py` (use the shared helper).

### Tests

Extend the Settings corner test (`tests/test_gui_runtime.py:2480-2492`): render the player page and the Preview page off-screen and check that the two bottom corner pixels are transparent when normal and opaque when maximized.

### What you will see

The player and Preview have rounded bottom corners like Home and Settings, square when maximized. Video still plays smoothly and fills the same area.

**Effort**: half a day. **Risk**: low to medium (video composition; fallback above).

---

## D. Other PR #5 leftovers

| Item | Status (verified unless marked) | Fix | You will see |
|---|---|---|---|
| Window size and position not remembered | No `saveGeometry`/`restoreGeometry` or saved size anywhere in `window.py`; opens at 720×450 | Save size, position and maximized state on close (`window/geometry`, `window/maximized`); on start, restore if the saved rectangle is at least half on a connected screen, else centre at 720×450 | Ghostblood opens where and how big you left it |
| Drag smoothness | Background images are scaled once per size with the smooth filter (`preferences.py:290-297`), and every pixel of a drag is a new size | During a drag use the fast filter; 150 ms after the last resize step, redo it smoothly once | No stutter on slower PCs while dragging (inferred; not measured) |
| CI is red on every run | 4 tests in `test_windows_shell_browser_native.py` fail on the runner: "ExplorerBrowser could not navigate to 'C:\Users\runneradmin' (0x80004005)". You accepted this. 758 ran, 4 failed, 11 skipped | Mark those 4 as skipped when the `CI` variable is set (the runner has no interactive Explorer session), so a red run means a real failure again. They still run on your PC through `BUILD_AND_TEST_WINDOWS.bat` | A green check on PRs and main when nothing is broken |
| Node 20 deprecation warning | CI annotation on `checkout@v4`, `setup-python@v5`, `upload-artifact@v4` | Move to the current major versions | Warning gone |
| Stale `.iss` header | See A | Fix the comment | Nothing visible |
| `windows-build-latest` draft release | Still there | Approved; embre deletes it (this session cannot delete releases) | Gone from GitHub |
| Text size | Interface Scale is gone; nothing replaces it | **Decided: add a text-size setting** (Small / Normal / Large) in General. Applies a font-size factor through `build_stylesheet`; layouts from F make room for it | Text gets bigger or smaller without the blur Interface Scale had |

**Effort**: half a day together. These can go in the 1.2.13 PR or a small PR beside it.

---

## E. yt-dlp update dialog on Maintenance

### Cause (verified)

- Maintenance › yt-dlp › Check for Update: `preferences.py:1444` sends `update_tools`; `download_controller.py:2284` calls `_begin_profile_update_check` (`window.py:1335`).
- That flow first checks the private runtime (`runtime-checking`, Deno/FFmpeg/FFprobe), may offer a repair (`runtime-confirm`), then checks **yt-dlp and gallery-dl** together ("Checking yt-dlp and gallery-dl release channels...", `window.py:1530-1536`), then shows one choice card per tool, then a third "Update selected profiles?" card (`window.py:1639-1657`).
- All of it is shown in `ApplicationConfirmationExtender` (`pages.py:4326`), Home's close/restart card: a radio-node surface with a red connector. It is created once with `ghostblood-dark-stone.png` and `ghostblood-red-stone.png` (`window.py:420-423`, again at 2737-2738), whatever page it opens over.
- Its height comes from Home's function radio button (`_application_confirmation_radio_center`, `window.py:2535`, used in 2463, 2548, 2570, 2609), even on Settings. It is centred horizontally only for profile updates (`window.py:2545-2565`) and grows out of that node.
- The text: `"Current: {current}. Newest: Stable: … | Nightly: … | Master: …."` (`window.py:1610-1615`), word-wrapped (`pages.py:4347`), so it breaks mid-list.
- Choices are equal-weight buttons in a row; only the first 4 are kept (`pages.py:4431`). Three channels plus Skip fill it; one more channel drops Skip.
- Nothing dims the page behind the card.
- There is one theme (`themes.py:36 ghostblood_tokens`); no light or dark switch. "Theme-aware" below means the dialog takes its colours from these tokens and a parchment surface, not from the stone PNGs.
- The **same card** also shows: the first-run "tools missing" offer (`offer_setup_retry`, `window.py:1380`), single-tool installs from Maintenance (`_install_single_tool`, `window.py:1414`), runtime repair, and the "Update unavailable" notices.
- Maintenance's gallery-dl row says "Installed" and is disabled once installed (`preferences.py:1433-1440`). Today the **only** way to update gallery-dl is through the yt-dlp button.

### Fix

1. **New widget `ToolUpdateDialog`** in a new file `ghostblood/tool_dialog.py`, built with Qt layouts. Home keeps `ApplicationConfirmationExtender` for close and restart, unchanged.
2. **Dim layer** `DialogScrim`: a child of the window frame, covering everything below the title bar, black at about 45 % opacity, with rounded bottom corners (shared helper from C). Click on it or Esc = Not now (ignored while installing).
3. **Placement**: centred in the frame on both axes, re-centred in `_layout_for_size`. Width `min(560, frame width − 48)`, height from the layout. Fades in (150 ms opacity), no grow-from-node animation.
4. **Look**: parchment from Settings, ink and accent colours from `ThemeTokens`, rounded corners (radius 12), thin border; no radio node, no connector, no stone texture.
5. **Content for yt-dlp**:
   - Title "Update yt-dlp".
   - "Installed: Stable 2026.08.19" on its own line.
   - A three-column list, **Channel | Version | Action**, one row per channel, in this order: Stable, Nightly, Master. The installed channel's row says "Installed" in the Action column. Other rows have a small "Switch" (other channel) or "Update" (same channel, newer) text button.
   - Bottom row: one primary button **"Update to Stable 2026.12.12"** and a secondary **"Not now"**. If Stable is installed and current: "yt-dlp is up to date (2026.12.12)" and one **Close** button.
   - "Some channels could not be checked." as a small note under the list when a channel failed.
   - Any number of rows; no 4-choice cap, and dismissing never depends on a slot.
6. **Flow**: pressing Update or Switch is the confirmation (no third card). Progress replaces the bottom row with a progress bar and the existing status text from `ProfileUpdateInstallWorker`; the installer with rollback is reused as is. Success: "yt-dlp updated to Stable 2026.12.12" + Close. Failure: the error text + Close; the old yt-dlp is kept (existing rollback).
7. **One tool per dialog**: the yt-dlp button checks yt-dlp only. The gallery-dl row gets its own "Check for Update" once installed, which opens the same dialog for gallery-dl.
8. **Runtime check stays in front** (`runtime-checking` / `runtime-confirm`), shown inside the same dialog as a status line and a Repair button, not a separate card.
9. **Other Maintenance flows move too**: single-tool installs and "Update unavailable" notices opened from Settings use the dialog. The first-run "tools missing" offer is shown on Home, so it stays on Home's card (open question 3).
10. **Wording**: "yt-dlp" and "gallery-dl", never "profile".
11. **State**: the `_profile_update_*` state and phases move from `window.py` into a small `ToolUpdateFlow` object the dialog owns. The quit-during-install handling (`window.py:871`, the `"checking"`/`"installing"` phases) keeps working: closing the app during an install still waits for, or keeps alive, the worker as today.

### Code touched

New `ghostblood/tool_dialog.py`; `ghostblood/window.py` (lines 1290-1760 for the flow, 2440-2470 layout, 2535-2640 positioning only for Home's card); `ghostblood/preferences.py` (gallery-dl button, lines 1420-1445); `ghostblood/pages.py` only to remove profile-update code paths from `ApplicationConfirmationExtender` (configure_choices, update progress) once nothing uses them.

### Tests

- New `tests/test_tool_dialog.py`: dialog centred in the frame at 720×450 and at 1400×900, stays centred after a resize; scrim covers the page; Esc and scrim click close it except while installing; the installed version is a separate label; no `|` in any label; list has one row per channel; with 5 channels all rows and Not now are present; primary button text is "Update to Stable <v>"; up-to-date case shows one Close; yt-dlp button never checks gallery-dl; gallery-dl button exists once installed.
- Rewrite the profile-update parts of `tests/test_gui_runtime.py` (8 references to `app_confirmation`/`_profile_update`) and `tests/test_radio_extender_centering.py` to drive the dialog.
- Keep Home's close/restart tests unchanged and green, to prove Home's card is untouched.
- Quit during install: existing tests in `tests/test_tool_download_quit.py` must still pass against the new flow.

### What you will see

- Check for Update on Maintenance dims Settings and opens a parchment dialog in the middle of the window.
- Your installed version is on its own line, then a tidy Channel / Version / Action list. No "|", no run-on line.
- One clear main button, "Update to Stable …".
- Resizing the window keeps it centred.
- gallery-dl has its own Check for Update.
- Home's close and restart card looks and works exactly as before.

**Effort**: one and a half to two days, one PR. **Risks** (inferred): moving the state machine without breaking quit-during-install; test rewrites are most of the work.

---

## F. Pages fill the resizable window

### What is there now (verified)

| Page | State on 96c5ff7 |
|---|---|
| Settings › General, Maintenance | Fills the width, rows widen up to 900 px (PR #5) |
| Settings › Downloads | Table widens through the URL column (PR #5) |
| Settings › Guide (`info`) | Centred at its design size: `CONTENT_WIDTH × BODY_HEIGHT` (`preferences.py:2087-2090`) |
| Home | Function bar and cards centred at design size (`pages.py:4916-4990`): 516×110 card, folder bar up to 660 |
| Transfer | Fixed 680×356 panel (`transfer_page.py:32-33`) inside Home's function-bar card |
| Preview, player | Already fill the window |

Hand placement: about 380 `setGeometry`/`move`/fixed-size calls across `pages.py` (118), `preferences.py` (76), `video_player.py` (41), `transfer_page.py` (33), `preview.py` (33), `launch.py` (20), `chrome.py` (15), `window.py` (11). Earlier counts of about 430 also included scaled-rectangle helpers. Qt layouts are used only in dialogs (`dialogs.py`, `server_dialogs.py`, `send_after_download.py`).

### Fix: one PR per page, in this order

1. **Guide** (small, a good first conversion): text column widens to a readable max (about 760 px), the side panel list stays fixed width, scroll area fills the height. Layouts: `QHBoxLayout` (list | text) in a `QScrollArea`.
2. **Transfer as its own page**: a page in `page_stack`, opened from the function rail like the others. Layout: `QSplitter` (devices | files), a collapsible queue at the bottom, one Receive switch (removing the duplicate button). Uses the full window.
3. **Home**: the hardest. About 10 cards animate their geometry (quality tab, location step, sign-in, completion, queue bar, music bar, folder picker). Plan: keep the centred composition, but let its width grow with the window up to a cap (about 820 px for the folder bar and queue), and change each animation from an absolute rectangle to a height animation inside a `QVBoxLayout`. One card per commit, each with its existing tests passing.
4. **Launch screen alignment** last: it must still line up exactly with Home at any size; the existing alignment test is extended to 1400×900.

### Tests

Per page: renders without overlap or clipping at 720×450, 1024×720 and 1600×1000 (child rectangles inside the page and not overlapping, checked off-screen); uses more space when wider (a list or text column is wider at 1600 than at 720); its animations end at the same layout positions. About 55 test references to fixed geometry are updated page by page.

### What you will see after each PR

That page uses the extra room when the window grows, nothing overlaps or is cut off at the smallest size, and animations slide the same way.

**Effort**: Guide half a day; Transfer two days; Home three to four days; launch half a day. **Risks** (inferred): Home's card animations and the launch/Home alignment.

---

## G. Open questions for you

1. **Text size**: DECIDED, add a text-size setting (see D).
2. **Maximize**: with auto-hide on, does the taskbar come up when Ghostblood is maximized today?
3. **First-run "tools missing" offer**: keep it on Home's card (recommended, it opens on Home) or move it to the new dialog?
4. **Moving to the installer**: an Install line in Preferences (recommended) or a one-time prompt at start?
5. **Two copies**: which two folders do you see? (The Installed apps entry's location, and the folder you unzipped.) That confirms which cause in A applies.
6. **Portable zip after 1.2.13**: DECIDED, keep publishing it until no 1.2.12 copies are left, then installer only.
7. **Nightly and Master rows**: DECIDED, always shown as smaller rows under Stable (as in E).
8. **Delete the `windows-build-latest` draft release**: DECIDED, yes (embre deletes it; see A.5).

## H. Verified vs inferred summary

- Verified in code or on GitHub: everything under "What is there now" and "Cause" in A to F, the CI results quoted, the release assets, the App ID history, and the uninstaller-loss path (by reading, not by running).
- Inferred: why you see two copies (A.3), the auto-hide taskbar behaviour (B), the clip quality on video (C), drag stutter (D), Inno's silent `postinstall` behaviour (from its docs), and all effort estimates.
