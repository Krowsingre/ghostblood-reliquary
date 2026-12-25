# Plan: features that are not built yet

A plan for review. It changes no app code. Written 25 Dec 2026 against `main` at **96c5ff7** (v1.2.12-alpha, after PR #5 merged). Line numbers are for that commit.

**Labels**
- **Verified**: I read the code on 96c5ff7 and it says this.
- **Inferred**: my judgement or a prediction. I did not run it or see it.

**Rules every item follows** (from the owner's earlier decisions)
- Settings rows have a title and a control only. No descriptions, no flavour text, no section headings in General (groups are split by a thin line). New rows use `MinimalPreferenceRow(title, "")` like every row on main (`preferences.py:831-985`).
- Privacy: store only what a feature needs, keep it local, make it clearable. No tracking or personal data.
- Only yt-dlp is required. A feature that needs FFmpeg, Deno or gallery-dl must say so and leave basic downloading working without it.
- Each feature is its own small PR with its own tests. Nothing merges without the owner trying it.

Partly built features (cookie file import, Firefox sign-in, audio format, clear sign-ins) and today's open work are **not** in this document. They get their own plans next.

---

## 0. Order at a glance

| # | Feature | Size | Needs first | Why here |
|---|---------|------|-------------|----------|
| 1 | Remember window position and size | S | Nothing | PR #5 made the window resizable; reopening at the default size is the most visible gap |
| 2 | Saved, crash-safe download queue | M | Nothing | Data loss today on crash or close |
| 3 | Notifications when downloads finish | S | Nothing | Independent, small |
| 4 | Drag and drop on Home | S | Nothing | Independent, small |
| 5 | Recent folders and Show in folder | S | Nothing | Small; uses the location step |
| 6 | Per-item retry | S–M | 2 (shares the queue model) | |
| 7 | Duplicate-download warning | M | 2 (queue model), history | |
| 8 | Playlist range picker | M | Nothing hard; easier after 6 | |
| 9 | Proxy and rate limit | M | Nothing | Touches every network path |
| 10 | Subtitles, thumbnail and metadata embedding | M | FFmpeg present | |
| 11 | Settings export and portable mode | M | 1, 2 (they add files to export) | Portable mode must work with the updater |
| 12 | Transfer as its own full-size page | L | Nothing; best before 13 and 14 so new pages copy it | First page built with Qt layouts |
| 13 | Convert | L | 12 (page pattern), FFmpeg | Product decision on scope |
| 14 | Search | L | 12 (page pattern) | Product decision on scope |

Inferred reasoning: 1 to 5 are small, independent and fix things you notice every day. 6 to 8 build on the queue work in 2. 9 and 10 change the command line for every download, so they come after the queue is stable. 11 needs the files created by 1 and 2 to exist. 12 to 14 are new pages and need your decisions on scope.

Total effort (inferred): roughly 25 to 35 working days for one developer, about half of it in 12 to 14.

---

## 1. Remember window position and size

**Today (verified)**
- No `saveGeometry`, `restoreGeometry` or window position key anywhere in `ghostblood/`.
- Every start does `setMinimumSize` then `resize` to the minimum size (`window.py:297-298`).
- `_keep_window_on_screen` (`window.py:2354`) already clamps the window into the current screen's available area.
- The window can be maximised (PR #5, `changeEvent`, `window.py:2507`).
- The launch screen animates into Home's exact position (`app.py:245-260`), so the size must be set before the launch screen lines up.
- The sigil rail sits outside the window's left edge, or right edge when there is no room (`sigil_rail.py:1-8`).

**What it does**
The window reopens at the size, position and maximised state it closed with. If that spot is no longer on any screen (monitor unplugged, resolution changed), it opens centred on the primary screen at the default size.

**Where it fits in the UI**: no visible control. No setting (inferred: nobody wants to turn this off; ask if you do).

**Code that changes**
- `window.py`:
  - New `_save_window_geometry()` called from `closeEvent` before `self.hide()` (`window.py:2976`, the `hide()` is at line 3006). Writes `window/geometry` (from `saveGeometry()`, which Qt stores with the normal size even while maximised) and `window/maximized`.
  - New `_restore_window_geometry()` called once in `__init__` after `setMinimumSize` (`window.py:297`), before the launch screen syncs.
  - Validate: if no screen's `availableGeometry()` intersects the restored frame by at least 100×100 px, drop it and use the default.
- `app.py`: if `window/maximized` is true, show maximised in `finish_transition`; otherwise unchanged. With Start in Minimized Mode on, minimise as today, then restore to the saved geometry.
- `sigil_rail.py`: no change expected; it follows the window. Check it picks the right side after a restore near the left screen edge.

**Edge cases**
- Saved size smaller than the current minimum (a later version raised it): clamp up to the minimum.
- Saved on a 4K screen, opened on a 1366×768 laptop: clamp to the available area, keep the top-left on screen.
- Closed while maximised: reopen maximised; un-maximising returns to the last normal size, not the screen size.
- Closed while in Preview or player full screen: save the normal window state, not full screen.
- Smoke-test and screenshot runs (`--smoke-test`, `--screenshot`) must ignore saved geometry so tests are repeatable.
- Two screens with different DPI: Qt handles this in `restoreGeometry`; test on Windows with mixed scaling (inferred risk).

**Tests**
- Unit (offscreen): save, construct a new window with the same `QSettings`, check size and position match.
- Off-screen saved position falls back to the default.
- Saved size below the minimum is clamped up.
- Maximised flag round-trips.
- Smoke-test mode ignores saved geometry.
- Existing launch alignment test still passes.

**Acceptance (what you will see)**
- Resize and move the window, close, reopen: same size and place.
- Maximise, close, reopen: maximised. Restore down: the size you had before maximising.
- Unplug the second monitor the window was on, reopen: it appears on the main screen.

**Dependencies**: none. **Effort**: S, about 1 day.

---

## 2. Saved, crash-safe download queue

**Today (verified)**
- The queue is in memory only. Home keeps the waiting source URLs in `_queued_source_urls` (`pages.py:4844`) and resolved items in `_queue_items`; `QueueItem` (`download_queue.py:16-82`) is a plain dataclass with no save or load.
- After a run, only unfinished sources stay (`keep_unfinished_sources`, `pages.py:6437`).
- Resolved items expire after 15 minutes (`_PREPARED_QUEUE_MAX_AGE`, `pages.py:6382`) because cookies, headers and signed URLs go stale.
- Parallel downloads keep partial files per item through `partial_key` (`parallel_queue.py:39`) so a returned item can continue.
- History is written atomically with `write_text_atomic` (`downloader.py:2460`), and a corrupt history file is set aside, not lost (`downloader.py:2422`). The queue file can reuse both.

**What it does**
- The queue (source URLs and the choices made for them) is written to disk every time it changes.
- On the next start, a non-empty saved queue comes back **paused**: Home shows the queue bar with "N of M · title · Waiting". Nothing downloads until you press Download.
- After a crash, items that were downloading come back as Waiting. Partial files are kept so they resume where the source allows; if the source refuses to resume, the item restarts from zero (the rule you set for parallel downloads).

**Where it fits in the UI**: the existing queue bar on Home. No setting (inferred). One line on the progress area at start: "Queue restored: 5 items". No other text.

**What is saved (privacy check)**: per item, only `source_url`, `title`, `mode`, `quality`, `destination`, `filename_override`, `artist_override`, `status`, `partial_key`. **Not saved**: cookies, request headers, resolved/signed URLs, cookie file paths, sign-in state. Those are fetched again when you press Download, which the 15-minute expiry already requires.

**Code that changes**
- New `ghostblood/queue_store.py`:
  - `QueueSnapshot` (version, saved_at, mode, quality, destination, items).
  - `save_queue(path, snapshot)` via `write_text_atomic`; `load_queue(path)` returns `None` for missing, sets aside a corrupt file as `queue.corrupt-<stamp>.json` and returns `None`.
  - File: `app_data/history/download-queue.json` (next to history, so Clear History can offer to clear it too).
- `pages.py` (HomePage): `_queue_changed` (`pages.py:6491`) emits a new `queue_persist_requested` signal; a 500 ms single-shot timer in the window coalesces bursts so typing does not write on every key.
- `download_controller.py`: on item status change, on run end (`download_controller.py:2187-2200`) and on cancel, persist. On start, `restore_saved_queue()` refills `_queued_source_urls` and the status memo, and does **not** call `start_download`.
- `window.py` `closeEvent`: final synchronous save before `self.hide()`.
- `preferences.py` Clear Download History: also clears the saved queue (one action, no new row).

**Edge cases**
- Queue saved by a newer version (unknown `version`): ignore the file, keep it on disk, start empty.
- Destination folder gone (USB drive removed): item stays, location step asks for a folder when you press Download.
- Item was a live recording: restore as Waiting with `is_live`, never auto-resume a live capture.
- App killed during the write: atomic replace means old or new file, never half a file.
- Very large playlists (2,000+ items): file stays small (no formats saved); load in under 100 ms (inferred; test with 5,000 items).
- Two instances: already prevented by the single-instance lock (`app.py:47`).
- Queue cleared by the user: delete the file, do not write an empty one.

**Tests**
- Round-trip save and load of a 3-item queue with mixed statuses.
- Corrupt file is quarantined and the app starts with an empty queue.
- No cookie, header or resolved URL field appears in the saved JSON (scan the file text for `cookie`, `Authorization`, the resolved URL).
- Restored queue does not start a download (spy on `start_download`).
- Item marked "downloading" when saved comes back as "waiting".
- Clear History also removes the queue file.
- 5,000-item save and load under a time budget.

**Acceptance**
- Add three links, close Ghostblood, reopen: the queue bar shows 1 of 3, Waiting. Nothing starts.
- Start a queue, end the process from Task Manager, reopen: finished items are gone, the rest are Waiting, a half-done item continues from where it was when the site allows.

**Dependencies**: none. **Effort**: M, about 2–3 days.

---

## 3. Notifications when downloads finish

**Today (verified)**: no `QSystemTrayIcon`, no `showMessage`, no Windows toast code. No `AppUserModelID` is set (searched `ghostblood/`). The completion card (`show_download_complete`, `pages.py:5831`) only shows inside the window.

**What it does**
A Windows notification when a single download or a whole queue finishes **and the Ghostblood window is not the active window** (minimised, behind another app, or on another desktop).
- Single: "Download finished" / file name. Clicking it brings Ghostblood forward on the completion card.
- Queue: "Queue finished" / "12 completed, 1 failed".
- Failure of a single download: "Download failed" / file or site name.
- No sound beyond Windows' own setting.

**Where it fits in the UI**: one row in General, in the group with Start in Minimized Mode and Update on Startup: **"Notify When Downloads Finish"**, switch, on by default.

**Code that changes**
- New `ghostblood/notifications.py`: wraps a hidden `QSystemTrayIcon` created on first use with the app icon; `notify(title, body, on_click)`; hides the tray icon again 10 s after the message (inferred: avoids a permanent tray icon; ask if you would like a permanent one).
- `app.py`: on Windows, call `SetCurrentProcessExplicitAppUserModelID("Ghostblood.Reliquary")` via `ctypes` before the window exists, so notifications carry the app name and icon rather than "python" (inferred from Windows behaviour; must be checked on a real Windows build).
- `download_controller.py`: in the run-end summary (`download_controller.py:2170-2215`) call `notify` if the setting is on and `not self.isActiveWindow()`.
- `preferences.py`: the new row, key `notifications/downloads_finished`, added to `general_rows`.

**Edge cases**
- Windows Focus Assist / Do Not Disturb: Windows hides it; that is correct.
- System tray unavailable (`QSystemTrayIcon.isSystemTrayAvailable()` false): do nothing, no error.
- Cancelled runs: no notification (you cancelled it, you know).
- Parallel downloads: one notification for the whole queue, not one per item.
- Live recording stopped: no notification.
- File names with personal content: the notification only goes to the local Windows Action Center; nothing is sent anywhere (meets the privacy rule).

**Tests**
- With a fake notifier: one call for a finished queue, none when the window is active, none when the setting is off, none for cancel.
- The setting row exists, has no description text, defaults to on.

**Acceptance**
- Start a download, switch to another app: when it finishes, a Windows notification appears; clicking it opens Ghostblood on the completion card.
- With Ghostblood in front: no notification.
- Turn the switch off: no notifications.

**Dependencies**: none. **Effort**: S, about 1 day plus a Windows check.

---

## 4. Drag and drop on Home

**Today (verified)**: only the Transfer panel accepts drops (`transfer_page.py:280`, `931-935`). Home's URL bar is a `HiddenPasscodeLineEdit` (`pages.py:91`, used at `pages.py:4701`) that handles paste itself (`pages.py:161-167`) and does not accept drops.

**What it does**
Drop a link (from a browser address bar, a link on a page, or a `.url` / `.txt` file holding links) anywhere on Home's download card.
- One link: it goes into the URL bar as if pasted.
- Several links: each valid one is added to the queue (`_append_download_queue_item`, `pages.py:6397`); duplicates are skipped with the existing "Already in the queue" note.
- It does **not** start the download by itself. You press Download as now (inferred: safer; ask if you want drop-to-start).
- Dropping local media files on Home: ignored on Download. When Transfer or Convert is the active mode, the drop goes to that mode.

**Where it fits in the UI**: while dragging over the card, the card's border glows with the same rose highlight used for selection (`pages.py:1805`). No new text.

**Code that changes**
- `pages.py` HomePage: `setAcceptDrops(True)` on the download card; `dragEnterEvent` accepts `text/uri-list` and `text/plain` holding at least one `is_probable_url` link; `dropEvent` extracts links (also from `.url` files: the `URL=` line), routes by `current_mode`.
- Reject drops while a download is running (`_progress_visible`) or in password mode (`_password_mode`), same guards as `set_mode` (`pages.py:6229`).

**Edge cases**
- Text with many lines and junk: take only lines that pass `is_probable_url`; if none, show the existing invalid URL message.
- `file://` links: not downloads; ignore on Download mode.
- A drop during the location or sign-in step: refuse (card is busy).
- Very long drops (1,000 links): cap at 500 per drop and say "500 added" (inferred cap).

**Tests**
- Simulated `QDropEvent` with one URL fills the bar; with three URLs adds three queue entries; with a duplicate skips it; with plain text and no URL shows the invalid message; while running is refused.
- `.url` file parsing.

**Acceptance**: drag a YouTube link from the browser's address bar onto Home: it appears in the bar. Drag three links selected on a page: the queue bar shows 1 of 3.

**Dependencies**: none. **Effort**: S, about 1 day.

---

## 5. Recent folders and Show in folder

**Today (verified)**
- The completion card's folder action opens the folder but does not select the file (`download_controller.py:402-405`, `QDesktopServices.openUrl` on the parent folder).
- `refresh_recent` in the navigation panel is a no-op (`chrome.py:708-710`); the old recent menu was removed.
- The location step (`DownloadLocationBar`, `pages.py:2697`) has a folder picker and a typed path; no list of folders you used before.
- The Downloads history table rows have Copy URL, Quick redownload and Custom redownload (`preferences.py:659-678`) but no Show in folder.

**What it does**
- **Show in folder**: opens File Explorer with the downloaded file selected. On the completion card (replaces today's open-folder behaviour) and as a new action in each completed Downloads history row.
- **Recent folders**: the location step offers the last 5 folders you downloaded to, as a short drop-down under the path. Picking one fills the path.

**Where it fits in the UI**
- Completion card: the existing folder button, same label and icon.
- History row: one more small action button beside Copy URL, same `HistoryActionButton` style, tooltip "Show in folder". Hidden when the file no longer exists.
- Location step: a chevron at the end of the path field, same as the URL bar's history chevrons (`UrlHistoryChevronButton`, `pages.py:4715`). No label.
- Maintenance: Clear Download History also clears recent folders (no new row).

**Code that changes**
- New helper `reveal_in_explorer(path)` in `ghostblood/paths.py` or a new `ghostblood/shell.py`: on Windows `explorer.exe /select,"<path>"` via `QProcess.startDetached` (arguments as a list; no shell); elsewhere open the parent folder.
- `download_controller.py:402`: call the helper.
- `preferences.py` `HistoryTableRow`: new button, enabled only if `output_path` exists.
- `pages.py` `DownloadLocationBar`: recent-folder chevron and menu.
- Storage: `downloads/recent_folders` in the settings file, max 5, most recent first, only folders (no file names).

**Edge cases**
- File moved or deleted since: Show in folder falls back to the parent folder if it exists, else the button is hidden.
- Folder on a removed drive: shown greyed in the recent list, not offered as a choice.
- Paths with commas, spaces or unicode: pass as one argument; test with `C:\Music, Live\Ä.mp3`.
- Live recording output and gallery folders (output is a folder): select the folder itself.

**Tests**
- `reveal_in_explorer` builds the right argument list (mock `QProcess.startDetached`).
- Recent folders: dedupe, order, cap of 5, missing folders flagged.
- History row button hidden for a missing file.

**Acceptance**: finish a download, press the folder button: Explorer opens with the file highlighted. In Settings › Downloads, press Show in folder on an old row: same. Start a new download: the path chevron lists your last folders.

**Dependencies**: none. **Effort**: S, about 1–1.5 days.

---

## 6. Per-item retry

**Today (verified)**
- After a run with failures, Home keeps only unfinished sources (`keep_unfinished_sources`, `pages.py:6437`) and pressing Download again reruns **all** of them.
- The queue bar can remove the shown item when it is Waiting, Failed or Cancelled and nothing is running (`_queue_remove_shown`, `pages.py:6525`).
- In a parallel run each row has an X with Return to queue / Remove (`pages.py:4149-4250`).
- History rows have Quick redownload, but only for completed items (`preferences.py:670`). Failed rows have only Custom redownload.

**What it does**
- In the queue bar, when the shown item is Failed, a **Retry** action retries only that item, immediately, without re-running the others.
- **Retry failed** retries every failed item in the queue and skips cancelled ones (pressing Download still reruns all unfinished, as today).
- In Settings › Downloads, failed rows get the Quick redownload button too (same ↻ icon), which is a retry with the same choices.
- A retry always resolves the source again (fresh cookies and headers), as the code already requires (`download_controller.py:2190`).

**Where it fits in the UI**
- Queue bar: the existing removable-item control becomes a small menu when the item failed: Retry, Remove. Same style as the parallel row X menu.
- After a run with failures the progress line already says "N completed, N failed"; add a **Retry failed** stone button next to Download only in that state.
- History: show ↻ on failed rows (change `setVisible` at `preferences.py:670`).

**Code that changes**
- `pages.py`: queue bar menu; `retry_requested(source_url)` and `retry_failed_requested()` signals; state for "last run had failures".
- `download_controller.py`: `retry_items(urls)` that builds a run from only those sources through the normal inspection path (`_inspect_next_download_source`).
- `preferences.py:670`: show ↻ for failed rows.
- With item 2: retry state is saved like any queue change.

**Edge cases**
- Retrying while another download runs: allowed only if parallel downloads > 1, else the item is put back to Waiting and runs next.
- Item failed because of sign-in: retry goes through the sign-in card as a new download would.
- Item failed because the file host throttled (`looks_throttled`, `parallel_queue.py:34`): retry waits for the host's back-off, same rule as the parallel scheduler.
- Retry of a partially downloaded item: keeps the partial if the quality is unchanged, else deletes it (your earlier rule).

**Tests**
- After a 3-item run with 1 failure, Retry on that item runs exactly 1 download.
- Retry failed runs only failed items, not cancelled ones.
- History failed row shows ↻ and calls quick redownload.
- Retry forces a fresh resolve (no reused headers).

**Acceptance**: run a queue where one link is bad. The queue bar shows that item as Failed with a Retry choice; Retry runs only that one. Settings › Downloads: failed rows have the ↻ button.

**Dependencies**: best after 2 (same queue state). **Effort**: S–M, about 2 days.

---

## 7. Duplicate-download warning

**Today (verified)**
- No duplicate check before downloading. Searched for "already downloaded", `--download-archive`, `--no-overwrites`: none on the download path.
- yt-dlp's default is to skip a file that already exists at the same output path (yt-dlp behaviour, inferred from its docs: it prints "has already been downloaded"), and the output template includes the video id (`%(title)s [%(id)s].%(ext)s`, `downloader.py:1783-1792`), so a same-folder repeat is silently skipped or treated as done (inferred; not run).
- History records the source URL, `item_key`, quality, mode, destination and `output_path` for each completed download (`downloader.py:2584-2618`).
- The setting `downloads/ask_overwrite` is written as `True` at every start (`window.py:177`) but nothing reads it (searched).

**What it does**
Before the location step, each item is checked against completed history:
- **Match** = same `item_key` (or same normalised source URL when there is no key) **and** same mode (audio/video) **and** the recorded output file still exists.
- Single download with a match: a card "Already downloaded" with the file name and date, and three choices: **Show file**, **Download again**, **Cancel**.
- Queue with matches: one card "3 of 12 already downloaded" with **Skip them** (default), **Download all**, **Cancel**.
- "Download again" writes a new file beside the old one (`name (1).ext`), never overwrites.

**Where it fits in the UI**: a Home card in the function bar, same look as the existing confirmation cards. One General row **"Warn About Duplicates"**, switch, on by default. The dead `downloads/ask_overwrite` key is removed.

**Code that changes**
- New `ghostblood/duplicates.py`: `build_index(history_file)` → dict keyed by `(item_key or normalised_url, mode)` → newest record with existing file; `find_duplicates(items, mode)`.
- `download_controller.py`: after `_finish_source_inspection` (`download_controller.py:944`) and before `_begin_queue_setup`, call `find_duplicates`; show the card if any.
- `pages.py`: the card (reuse the confirmation card pattern).
- `downloader.py`: when "Download again" is chosen, pass `--force-overwrites` **no**; instead pass a unique filename override so yt-dlp writes a new file (`_unique_completion_path`, `download_controller.py:430`, already does this naming).
- `window.py:177`: remove the dead `ask_overwrite` write.

**Edge cases**
- Same video, different quality: still a match (you have it); the card shows the quality you have.
- Audio then video of the same item: not a match (different mode).
- File renamed by the Unknown-folder rename flow: history is updated by `update_completed_history_output` (`download_controller.py:466`), so the match follows the rename.
- History cleared: no warnings (expected; nothing else is stored).
- Live recordings: never a duplicate.
- Gallery items: `item_key` covers per-file identity; if the key is empty, fall back to URL + gallery position.
- 10,000 history records: index built once per run, in memory, under 200 ms (inferred; test).

**Tests**
- Match on `item_key`; match on URL when no key; no match when the file is gone; no match across modes.
- Queue with 3 duplicates of 12 shows one card; Skip leaves 9.
- "Download again" never overwrites: the new path differs from the old.
- Setting off: no card.

**Acceptance**: download a video, paste the same link again: Ghostblood says it is already downloaded and offers to show it. Delete the file and paste again: no warning.

**Dependencies**: history (exists); best after 2. **Effort**: M, about 2–3 days.

---

## 8. Playlist range picker

**Today (verified)**
- A playlist link is inspected with `--flat-playlist --dump-single-json` (`source_resolver.py:1312`). Every entry becomes an item (`source_resolver.py:666-701`, `is_grouped=True`).
- All entries go straight into the queue (`_finish_source_inspection`, `download_controller.py:944-977`). There is no step to choose which ones.
- Each entry is then downloaded by its own URL with `--no-playlist` (`downloader.py:1811`). So the range is best done by **filtering the resolved entries**, not by passing `--playlist-items` (the 24 Dec plan suggested `--playlist-items`; this is a correction).
- Resolved queue items cannot be removed one by one: the queue bar's remove works only on waiting source URLs (`pages.py:6525-6537`).
- gallery-dl galleries also produce grouped items and already select single files with `--range` (`downloader.py:1018-1029`).

**What it does**
When one pasted link resolves to more than one item, a picker card appears before the location step:
- Title: the playlist name and "48 items".
- Choice: **All** (default), **Range** with From / To number fields, or **Choose** which opens a scrollable checklist of titles (with Select all / Select none).
- **Continue** goes on with only the chosen items. **Cancel** stops.
- Items are numbered as the site lists them.

**Where it fits in the UI**: a Home function-bar card, same family as the location step. With a list of 48, the checklist card grows taller like the location step does. No setting (inferred). Skipped for 2–3 items? Ask (open question 3).

**Code that changes**
- `pages.py`: new `PlaylistRangeExtender` card (spin boxes and a `QListWidget` with check boxes, using existing combo/list styles).
- `download_controller.py:944`: if `len(items) > 1` and the source was one URL, show the picker; on confirm, filter `items` and continue to `set_download_queue`.
- `download_queue.py`: no change.

**Edge cases**
- Huge playlists (5,000 entries): flat listing is fast; the checklist must use a model/view, not 5,000 widgets.
- Range typed backwards (10 to 3): swap.
- Range beyond the end: clamp to the last item.
- Mixed queue (two links, one a playlist): picker appears for the playlist only.
- Private or removed entries in the playlist: flat listing still lists them; they fail at download time and show as Failed (works with item 6).
- Live entries inside a playlist: shown with a "Live" tag; excluded from "All" by default (inferred; ask).

**Tests**
- 10-entry fake playlist: All gives 10, Range 3–5 gives 3, Choose 2 gives 2, in site order.
- Backwards and out-of-bounds ranges.
- Single-item source skips the picker.
- 5,000-entry list opens without building 5,000 widgets (count children).

**Acceptance**: paste a playlist link: a card shows its name and item count. Choose Range 3 to 10: the queue bar shows 1 of 8 and only those download.

**Dependencies**: none hard; works well with 6 for failed entries. **Effort**: M, about 2–3 days.

---

## 9. Proxy and rate limit

**Today (verified)**
- No `--proxy`, `--limit-rate` or rate setting anywhere. All yt-dlp calls share `ytdlp_runtime_args()` (`runtime_tools.py:135-149`), which is the single place to add both.
- gallery-dl args are built in `_download_gallery_dl_standard` (`downloader.py:2178-2200`) and in the resolver.
- Other network users: preview stream (ffmpeg + `urllib`, `preview_stream.py:271, 319`), app update (`app_update.py:155`), tool downloads (`profile_updates.py`, `runtime_setup.py`), Transfer (LAN).
- Diagnostics redact `proxy-authorization` headers (`diagnostics.py:21`) but not a proxy URL with a password in it.

**What it does**
- **Proxy**: one address, e.g. `http://host:8080` or `socks5://host:1080`. Used for downloads, source inspection and Preview. Not used for Transfer (local network).
- **Download speed limit**: Off (default), or a number in MB/s. Shared across simultaneous downloads: with 3 at once, each gets a third.

**Where it fits in the UI**: two rows in General, in the downloads group under Simultaneous Downloads:
- **"Proxy"**: a text field with placeholder `none`; validated on leaving the field; a red outline if invalid (no text).
- **"Speed Limit"**: a combo: Off, 1, 2, 5, 10, 20 MB/s, Custom… (Custom opens a number field).

**Code that changes**
- `runtime_tools.py`: `ytdlp_runtime_args()` reads proxy and limit from a small module-level config set by the window at start and on change (it is called from worker threads, so no `QSettings` there). Adds `--proxy <url>` and `--limit-rate <n>M`.
- `downloader.py` gallery-dl args: `--proxy`, `-r <n>M` (gallery-dl's `--limit-rate`).
- `preview_stream.py`: `-http_proxy` for ffmpeg HTTP inputs; a `ProxyHandler` for `urllib`.
- `download_controller.py` parallel start: divide the limit by the number of active workers when each starts (inferred approximation; yt-dlp cannot share one budget across processes).
- `diagnostics.py` and the message log: redact `user:pass@` in any proxy URL.
- App update and tool downloads: **keep using the system proxy** (Python `urllib` already reads the Windows proxy settings), not the app proxy (inferred; open question 4).
- `preferences.py`: two rows.

**Privacy**: a proxy with a password is stored in the settings file. Better: store the password in Windows Credential Manager the way saved servers already do (`servers/sites.py:80-110`, `keyring`), and keep only `scheme://host:port` in the ini.

**Edge cases**
- Proxy unreachable: downloads fail with a clear "The proxy at host:port did not answer" instead of a site error (match yt-dlp's message).
- SOCKS needs no extra package for yt-dlp; for `urllib` Preview it does (inferred). If SOCKS is set, Preview falls back to ffmpeg's proxy only.
- Rate limit with live recordings: do not limit live captures (a limit below the stream bitrate breaks them).
- Changing the setting during a download: applies to the next item.

**Tests**
- `ytdlp_runtime_args()` includes `--proxy` and `--limit-rate` only when set.
- gallery-dl args likewise.
- Transfer code path never receives the proxy.
- Proxy URL password is redacted in the message log and the diagnostics bundle.
- Limit divided correctly for 1, 2, 3 workers; live items unlimited.
- Invalid proxy text is rejected and not saved.

**Acceptance**: set Speed Limit to 1 MB/s and start a download: the speed in the progress line stays near 1 MB/s. Set a proxy: downloads go through it (check in the proxy's log). Transfer to a phone still works with the proxy set.

**Dependencies**: none. **Effort**: M, about 2–3 days.

---

## 10. Subtitles, thumbnail and metadata embedding

**Today (verified)**
- No `--embed-subs`, `--write-subs`, `--embed-thumbnail`, `--embed-metadata` or `--embed-chapters` in the download arguments (`downloader.py:1806-1856`). The progress parser already knows the stage names `[embedthumbnail]` and `[embedsubtitle]` (`downloader.py:1653-1654`), so progress text will work once the options are passed.
- Video downloads merge to MP4 (`--merge-output-format mp4`, `downloader.py:1856`). Audio keeps the source codec (`--audio-format best`, `downloader.py:1854`).
- FFmpeg is optional (`has_ffmpeg`, `downloader.py:1800`); embedding needs it.

**What it does**
Three switches, all off by default except metadata:
- **Embed Metadata** (on): title, artist, date, description, and chapters, written into the file.
- **Embed Thumbnail** (off): the cover image inside the file (MP4, M4A, MP3, Opus, FLAC). For formats that cannot hold one, skip quietly.
- **Embed Subtitles** (off): subtitles in your system language plus English if available, inside the video. Video only. Auto-generated subtitles not included (inferred; ask).

**Where it fits in the UI**: three rows in General, in the downloads group, after Download Quality. Title and switch only. When FFmpeg is not installed, the three switches are shown disabled with the tooltip "Needs FFmpeg" (tooltips are allowed; the rule is about descriptions on the page; confirm, open question 5).

**Code that changes**
- `downloader.py` `_download_ytdlp`: add `--embed-metadata --embed-chapters`, `--embed-thumbnail --convert-thumbnails jpg`, `--embed-subs --sub-langs "<lang>,en" --sub-format "best"` per setting, only when `has_ffmpeg`.
- `execution_plan.py`: record the chosen options in `history_summary()` so Custom redownload repeats them.
- `output_contract.py` / validation: an embedded thumbnail adds a video stream to an audio file (attached picture); the "Validate Downloads" checker must treat an attached-picture stream as not-video (inferred risk; check `output_contract.py` rules).
- `preferences.py`: three rows; keys `downloads/embed_metadata`, `downloads/embed_thumbnail`, `downloads/embed_subtitles`.
- gallery-dl: not applicable (images); options ignored.

**Edge cases**
- WebM/Opus audio with thumbnail: yt-dlp needs `mutagen` for some formats (inferred from yt-dlp docs); the bundled yt-dlp exe includes it. Verify with a real Opus download.
- Subtitles unavailable: no error; download continues.
- Live recordings: no embedding (post-processing a long capture is slow and can fail).
- The Unknown-folder rename flow renames the file after embedding; no conflict.
- Validate Downloads must not mark an audio file with a cover as "contains video".

**Tests**
- Argument tests for each switch, with and without FFmpeg.
- Live requests never get embed options.
- Output validation accepts audio with an attached picture.
- History summary includes the options.

**Acceptance**: turn on Embed Thumbnail, download an audio track: the file shows its cover in Windows Explorer and in your music player. Turn on Embed Subtitles, download a video with subtitles: the player shows a subtitles track.

**Dependencies**: FFmpeg installed. **Effort**: M, about 2 days.

---

## 11. Settings export and portable mode

**Today (verified)**
- All writable data lives under Qt's `AppLocalDataLocation` (`paths.py:73-79`): `settings/ghostblood.ini` (`app.py:111-114`), `history/`, `profiles/`, `site-sessions/` (sign-in cookies), `logs/`, `runtime/` (downloaded tools), `temporary/`.
- Saved server passwords are in Windows Credential Manager, not in files (`servers/sites.py:80-110`).
- The self-updater swaps the **whole install folder** at the next start (`app_update.py` `helper_script`, `move "{install}" "{previous}"` then `move "{staging}" "{install}"`). Anything stored inside the install folder would move to the backup folder on update.
- The settings file also holds hidden-feature unlock state (`secrets/unlock_mask`, `window.py:1218`).
- No export, import or portable switch (searched `portable`).

**What it does**
- **Export Settings**: saves one `.ghostblood-settings.zip` you choose the place for, holding the settings file, saved servers (no passwords), trusted devices, and recent folders. Not included: sign-in cookies, history, logs, tools, the download queue, unlock state (inferred; open question 6).
- **Import Settings**: pick that file; Ghostblood shows what it will replace and restarts to apply.
- **Portable mode**: if a file named `portable.txt` sits next to `Ghostblood Reliquary.exe`, all data goes in a `Ghostblood Data` folder **beside** the app folder (not inside it), so updates never move it. Downloaded tools go there too. Sign-in cookies stay on the machine where you signed in, unless you ask otherwise (open question 7).

**Where it fits in the UI**: Settings › Maintenance, two `MinimalActionRow`s, title and button only (the Maintenance rows on main still have descriptions, `preferences.py:1002-1020`; they follow the same rule and get none): **"Export Settings"** › Export, **"Import Settings"** › Import. Portable mode has no UI (inferred; a file switch is the common pattern and avoids a toggle that moves your data).

**Code that changes**
- `paths.py` `AppPaths.create()`: portable if `portable.txt` is beside the exe **or** `<install parent>/Ghostblood Data/portable.txt` exists (frozen builds); then `app_data = <install parent>/Ghostblood Data`. On first portable start, write that second marker into the data folder, so the choice no longer depends on a file inside the install folder.
- `app.py`: the instance lock and settings path follow `AppPaths` already, so no extra change (verify `claim_instance_and_storage`, `app.py:47`).
- `app_update.py`: the swap replaces the whole install folder with the staged one from the release zip, which has no `portable.txt` (verified: `helper_script` moves `install` away and `staging` in). So the updater must also **carry the marker over**: when staging, copy `portable.txt` from the current install into the staged folder before the swap. Together with the marker in the data folder (above), an update can never drop a portable copy back to `%LOCALAPPDATA%`. Also confirm the swap leaves the sibling data folder alone. (Found by the Codex review on this PR.)
- New `ghostblood/settings_transfer.py`: `export_settings(dest)`, `read_settings_bundle(src)` (validate: version, size limit, only known file names, no path traversal), `apply_settings_bundle()` at next start, with a backup of the current files.
- `preferences.py`: two Maintenance rows; remove descriptions from the existing Maintenance rows to match the rule (needs your yes; open question 8).

**Edge cases**
- Import from a newer version: keys this version does not know are kept but unused.
- Import with a different download folder that does not exist on this PC: keep the setting, the location step asks.
- Malicious zip (`../` paths, huge files): rejected before anything is written.
- Portable on a read-only folder or a CD: fall back to the normal location and show one line at start.
- Portable copy run on two PCs: the single-instance lock is per data folder, so two PCs at once on a shared drive would fight (inferred; document as unsupported).
- Moving from installed to portable: no automatic migration; use Export then Import.
- Updating a portable copy: the release zip has no marker, so without the carry-over step the updated app would quietly use `%LOCALAPPDATA%` and look as if settings and queue were lost. Covered by the two markers above.

**Tests**
- Export contains only the allowed files; no cookie file, no password, no unlock key.
- Import rejects traversal and oversize entries.
- Round trip: export, wipe, import, restart: same settings.
- Portable flag moves every `AppPaths` folder; nothing is written to `%LOCALAPPDATA%`.
- The update swap leaves `Ghostblood Data` untouched, the staged folder contains `portable.txt` when the old install had it, and a relaunched (updated) app still picks the portable data folder, not `%LOCALAPPDATA%`.

**Acceptance**: Maintenance › Export Settings saves a file; on another PC, Import Settings and restart: same folder, quality and servers (passwords asked again). Put `portable.txt` next to the exe: Ghostblood keeps everything in `Ghostblood Data` next to its folder, and an update keeps it.

**Dependencies**: after 1 and 2 (their files are part of the data folder). **Effort**: M, about 3 days.

---

## 12. Transfer as its own full-size page

**Today (verified)**
- Transfer is a fixed `680×356` panel (`transfer_page.py:32-33`) placed inside Home's download card (`pages.py:4818`, geometry at `pages.py:5060`). It does not use the extra space when the window grows (PR #5 did not convert it).
- It has its own drop support (`transfer_page.py:280, 931-935`).
- Two Receive controls: the `← Receive` stone button (`transfer_page.py:346`, text switches to "Stop receiving" at `:684`) and a separate switch with the label "Receive from nearby devices" (`transfer_page.py:356`, `receive_toggle`).
- Dark stone slab texture set from Home (`pages.py:4903`), whatever the page.
- Transfer is reached as a Home mode tab when unlocked (`_mode_available`, `pages.py:6216`).
- Hand-placed geometry, no Qt layouts.

**What it does**
Transfer opens as its own page that fills the window like Settings does:
- **Left**: sources (Nearby devices, saved servers, Recently downloaded, This PC folders).
- **Right**: the files on the chosen side (local or remote) in a sortable table that widens with the window.
- A **splitter** between them that you can drag; its position is remembered.
- A **queue** at the bottom that you can collapse to a one-line summary ("2 sending · 1 waiting") and expand.
- **One Receive control**: a single switch in the page header, "Receive". On means this PC is visible and accepting; off means not. The duplicate stone button goes.
- Looks like the rest of the app: parchment or marble surface from `ThemeTokens` (`themes.py:36`), not the dark slab; device icons per type (phone, computer, server).

**Where it fits in the UI**: a page like Settings, opened from the Transfer mode tab on Home (and the sigil rail). The title bar's right action returns to Home, as Settings does (`chrome.py:728-730`).

**Code that changes**
- `transfer_page.py`: rebuild with `QVBoxLayout`/`QSplitter`; remove `PANEL_WIDTH/HEIGHT`; keep `TransferPanel`'s signals and public methods (`set_recent`, `set_local_dir`, etc.) so `transfer_controller.py`, `server_controller.py` and `send_after_download.py` keep working.
- `window.py`: register `"transfer"` in `self.pages` (`window.py:365`), route the Home Transfer tab to `show_page("transfer")`, give it the body background rule (`_body_background_for_page`, `window.py:2365`).
- `pages.py`: remove the embedded panel from the download card.
- Settings keys: `transfer/splitter`, `transfer/queue_collapsed`.

**Edge cases**
- Transfer running when you leave the page: keeps running; Home shows a small "Sending 2" line; coming back shows the queue.
- Window at the minimum size: the splitter keeps both sides at least 220 px; the queue collapses automatically.
- Leaving the page while Receive is on: no new batches are accepted, the batch already arriving finishes all its files, then Receive turns off (owner approved, question 9).
- Drag files from Explorer onto either side: the left sends, the right is the target folder.
- Remote servers with 3,000+ entries: table uses a model (`MAX_LOCAL_ENTRIES = 3000`, `transfer_page.py:34`, keeps its cap).

**Tests**
- Existing Transfer tests pass against the new page (they use the panel's public API).
- Page fills a 1600×1000 window; nothing overlaps at the minimum size (geometry checks offscreen).
- Only one receive control exists (`findChildren` for the old button returns none).
- Splitter and collapse state persist.

**Acceptance**: open Transfer: it fills the window; drag the window wider: the file table widens. Drag the splitter: it stays where you left it next time. One Receive switch. Collapse the queue to one line and expand it again.

**Dependencies**: none hard. It is the first page built with Qt layouts, so it sets the pattern for Convert and Search. **Effort**: L, about 5–7 days.

---

## 13. Convert

**Today (verified)**
- Placeholder. `FutureFeature("convert", …, functional=False)` (`future_features.py:23`); choosing the tab shows "Convert is not yet available." (`pages.py:7170`).
- The Guide says it is planned (`preferences.py:1734`).
- Unlocked only by a hidden phrase (`CONVERSION_UNLOCK_BIT`, `unlocks.py:8`); not in `_FUNCTIONAL_SECRET_BITS` (`window.py:92`).
- The private FFmpeg is found by `private_ffmpeg_dir()` (`runtime_tools.py:146`). Audio extraction already maps codecs to extensions (`audio_extraction.py:11-20`).

**What it does (proposed scope, needs your yes)**
Turn local audio or video files into another format.
- Add files: button or drag and drop (several at once).
- Pick a target: **MP4 (H.264/AAC)**, **MKV (copy)**, **MP3**, **M4A (AAC)**, **Opus**, **FLAC**, **WAV**, or **Extract audio (no re-encode)**.
- Quality for lossy targets: High / Medium / Small (fixed bitrates; no codec jargon).
- Output: same folder as the source with the new extension (never overwrite; `name (1).ext`), or a chosen folder.
- Progress per file; cancel per file or all.
- **Not in scope**: trimming, resizing, batch renaming, subtitles burn-in (could follow later).

**Where it fits in the UI**: its own page like Transfer (item 12's layout pattern): a file list on the left with status per file, target and quality on the right, Convert button at the bottom. Reached from the Convert mode tab.

**Code that changes**
- New `ghostblood/convert.py`: target table → ffmpeg argument lists; `ConvertWorker(QThread)` reading `-progress pipe:1`; duration from ffprobe for percent.
- New `ghostblood/convert_page.py`.
- `future_features.py`: set `functional=True` for convert; `window.py:92`: add `CONVERSION_UNLOCK_BIT` to `_FUNCTIONAL_SECRET_BITS` so it works for people who have unlocked it. It stays hidden behind its phrase (owner's decision, question 10).
- `operation_registry.py`: register conversions so quitting asks first, like downloads (GB-028 pattern).

**Edge cases**
- No FFmpeg: the page says so with an Install button that goes to Maintenance › Tools.
- Input with no audio for an audio target: that file fails with "No audio in this file".
- Variable frame rate phone videos to MP4: use `-fps_mode passthrough` (inferred).
- Very long files: progress from `out_time_ms`; cancel kills ffmpeg and deletes the partial output.
- Same input and output path: impossible because of the new-extension rule; if the extension is the same (MP4 to MP4), add " (converted)".
- Unicode and long paths on Windows: pass as list arguments; test `\\?\` long paths.

**Tests**
- Argument table for every target and quality.
- Tiny generated test files (1 s tone, 1 s colour bars, made by ffmpeg in the test) converted to each target when ffmpeg exists; skipped otherwise (counted as a skip, not a pass).
- Cancel removes the partial output.
- Never overwrites.

**Acceptance**: drop two videos on Convert, choose MP3 High, press Convert: two MP3s appear next to them, each with progress. Cancel one midway: no half file is left.

**Dependencies**: 12 (page pattern); FFmpeg. Shares code with the audio format choice in the partly-built plan. **Effort**: L, about 5 days.

---

## 14. Search

**Today (verified)**
- Placeholder, same as Convert (`future_features.py:25`, `pages.py:7170`). The Guide calls it "a federated discovery surface for services supported by configured handlers" (`preferences.py:1752`).
- Unlocked by a hidden phrase (`SEARCH_UNLOCK_BIT`, `unlocks.py:10`).
- yt-dlp supports search prefixes such as `ytsearch10:`, `scsearch10:` (SoundCloud) and others (yt-dlp feature; inferred from its docs, not tested here). The resolver already runs `--flat-playlist --dump-single-json` (`source_resolver.py:1312`), which returns search results as entries.

**What it does (proposed scope, needs your yes)**
Type words, get a list of results from one site at a time, pick some, send them to Download.
- Sites: **YouTube** and **SoundCloud** first (both work through yt-dlp search prefixes without sign-in). Others later only if yt-dlp supports a search prefix for them.
- Results list: thumbnail, title, channel, length. 20 per page, More loads 20 more.
- Each result: **Download** (goes to Home with the link in the bar), **Preview** (opens Preview), **Add to queue**. Multi-select to add several.
- Nothing about your searches is stored: no search history (privacy rule). The last search clears when the app closes.

**Where it fits in the UI**: its own page (item 12's pattern): a search field and a site combo at the top, results list filling the page. Reached from the Search mode tab.

**Code that changes**
- New `ghostblood/search.py`: `search(site, query, page)` builds `ytsearch{n}:` style URLs and reuses the resolver's flat inspection; returns `SearchResult` (url, title, uploader, duration, thumbnail url).
- New `ghostblood/search_page.py`; thumbnails loaded lazily with a small in-memory cache, never written to disk.
- `future_features.py` and `window.py:92` as for Convert: functional once unlocked, still hidden behind its phrase.
- Hooks into existing Home queue (`_append_download_queue_item`, `pages.py:6397`) and Preview.

**Edge cases**
- yt-dlp rate limiting or a site change breaks search: show "Search did not answer. Try again later." and keep the page usable.
- Empty query: button disabled.
- Region-blocked or age-gated results: shown; they fail at download as today (and are retryable, item 6).
- Thumbnails over a proxy (item 9): use the same proxy.
- Paging deeper than 100 results: stop at 100 (yt-dlp fetches all n each time; inferred cost).

**Tests**
- With a fake yt-dlp runner: query → correct prefix URL; results parsed; paging requests 40 then 60.
- No search text is written to settings, history or logs (scan files after a search).
- Add to queue puts the URLs in Home's queue.

**Acceptance**: open Search, choose YouTube, type a song name: a list of results with thumbnails. Press Download on one: Home opens with the link ready. Close and reopen Ghostblood: the search is gone.

**Dependencies**: 12 (page pattern); 9 for proxy. **Effort**: L, about 4–5 days.

---

## 15. Cross-cutting work

- **New General rows** from this plan: Notify When Downloads Finish (3), Warn About Duplicates (7), Proxy and Speed Limit (9), Embed Metadata / Thumbnail / Subtitles (10). Seven rows. Proposed groups (thin lines between):
  1. Background Motion
  2. Default Download Folder, Download Quality, Accelerate, Simultaneous Downloads, Speed Limit, Proxy
  3. Embed Metadata, Embed Thumbnail, Embed Subtitles, Warn About Duplicates
  4. Start in Minimized Mode, Notify When Downloads Finish, Update on Startup
  5. Validate Downloads, Stricter Task Coordination
  Decided (question 11): the seven new rows go in a **new sidebar section** instead of General; General keeps its current rows.
- **Tests run on Windows CI** (`windows-release.yml` runs the suite since PR #5). Every PR above adds tests to that run.
- **Version bumps**: each shipped group bumps `version.py` so the self-updater publishes it.
- **CHANGELOG**: one entry per PR, plain words.

---

## 16. Open questions for you

### Answered by the owner on 25 Dec 2026
- **1**: always remember the window; no setting.
- **2**: dropping a link only fills the bar (or the queue); you press Download.
- **3**: show the playlist picker from 5 items up; live entries are left out of "All".
- **4**: app updates and tool downloads use the Windows proxy setting, not the app's proxy.
- **5**: "Needs FFmpeg" tooltip on the disabled switches is fine; auto-generated subtitles are not included.
- **6**: the export file does not carry unlocked hidden features.
- **8**: remove the descriptions from the existing Maintenance rows as well.

### Answered later on 25 Dec 2026
- **7**: approved: sign-ins do not travel with a portable copy. The app is installer-first, so portable mode stays minimal (the `portable.txt` switch, the data folder beside the app, and the updater keeping the marker). No UI for it.
- **9**: approved, as described below.
- **10**: Convert and Search **stay behind their hidden phrases** once built. Do not add them to `_FUNCTIONAL_SECRET_BITS` as "normal" features; they become functional for people who have unlocked them, exactly as Music works today.
- **11**: approved: the 7 new rows go in a new Settings sidebar section, not in General.

### Question 9, approved behaviour
Verified: a batch from one device is one receive session holding every file (`nearby/server.py:27-39`). Each file is moved to its final place as soon as it arrives (`nearby/server.py:58, 417-418`). Turning Receive off today calls `cancel_session()` (`transfer_controller.py:198-201`), which stops the whole batch: files already finished are kept, the one in progress and the rest are dropped. New batches are refused while `accepting` is false (`nearby/server.py:276`).
Recommendation: on leaving the Transfer page, set `accepting = False` at once (no new batches), let the batch already coming in finish **all** its files, then turn Receive off. Home shows "Receiving 3 of 12" while it finishes. Pressing Receive off by hand still cancels at once, as today.

### Original questions

1. Window position (1): any reason to make it a setting, or always remember? (Plan: always.)
2. Drag and drop (4): drop only fills the bar (plan), or drop starts the download straight away?
3. Playlist picker (8): show it for every multi-item link, or only above a size such as 5 items? Exclude live entries from "All"?
4. Proxy (9): should app updates and tool downloads use the app's proxy too, or the Windows proxy (plan)?
5. Embedding (10): is a tooltip "Needs FFmpeg" on a disabled switch acceptable under the no-descriptions rule? Include auto-generated subtitles?
6. Export (11): include unlocked hidden features in the export file, or not (plan: not)?
7. Portable mode (11): should sign-in cookies travel with a portable copy?
8. Maintenance (11): remove the descriptions on the existing Maintenance rows to match the no-descriptions rule?
9. Transfer (12): should Receive turn itself off when you leave the Transfer page?
10. Convert and Search (13, 14): keep them behind the hidden phrases, or make them core features once built? Is the scope above what you want?
11. Settings (15): seven new General rows, or a separate sidebar section for download options?

---

## 17. Verified versus inferred, summary

Verified on 96c5ff7 (read in code): every "Today" paragraph above, except where a line is marked inferred inside it.

Inferred (not run or seen): effort estimates; Windows notification and AppUserModelID behaviour; yt-dlp's skip-if-exists and search-prefix behaviour (from its documentation); SOCKS and `mutagen` needs; performance budgets; the proposed scopes of Convert and Search; all UI placement choices marked "inferred".
