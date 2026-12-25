# Partly-built features: plan for audit

A plan only. No application code is changed by this document or its pull request.

**Status, 25 Dec 2026:** all seven items are built on branch `claude/project-thread-2i4mxv` (5b stays not planned). Differences from the text below: the quality card's Audio Format dropdown sits left of its buttons, so the card keeps its height; the sign-in card keeps its opening height when switching views; Formats FFmpeg cannot make are not greyed out in Settings, the download falls back to the original format and the message log says why; 4.2 is documented (the folder is under %LOCALAPPDATA%, which is per-user already) rather than given a new ACL.

Checked against `main` at **96c5ff7** (merge of PR #5, 25 Dec 2026). Line numbers are for that commit.

**Labels**
- **Verified**: I read the code (or ran a small check against the standard library) and it says this.
- **Inferred**: my judgement or a prediction; not run in the app.

Companion plans (separate threads, separate PRs): the *not-built* features plan and the *open work from today* plan. Where an item here overlaps one of those, it says so.

---

## 0. Order at a glance

| # | Item | Size | Depends on | Suggested release |
|---|------|------|-----------|----------|
| 1 | Dead settings removed (four keys written every start, never read) | Small | Nothing | Next patch |
| 2 | Transfer no longer registered as a "future feature" | Small | Nothing | Next patch |
| 3 | Sign-ins: "Use a cookies file" in the sign-in card, and a Sign-ins row with **Clear Sign-ins** in Maintenance | Medium | Nothing hard; easier after the Home cards move to layouts (resize phase 2) | Next minor |
| 4 | Sign-in hardening that the cookie work touches (cookie files, DevTools port, browser detection) | Small to medium | Do with 3 | With 3 |
| 5 | Firefox and the typed sign-in form: honest steering now, optional Firefox driver later | Small (5a), Large (5b) | 5a none; 5b after 4 | 5a with 3; 5b not planned (decided) |
| 6 | Audio format choice (Original, MP3, M4A, Opus) | Medium | Nothing; shares ffmpeg code with Convert (not-built plan) | Next minor |
| 7 | Download acceleration level becomes an Off/Balanced/Fast/Maximum dropdown | Small | Nothing | Next patch |

Why this order (inferred): 1, 2 and 7 are small and remove confusion before anything new is added. 3 and 4 belong together because both change `site_sessions.py` and the sign-in card, and the security fixes in 4 should ship no later than the feature that makes more people use cookies. 5a is just wording plus detection and rides along with 3. 6 is independent and can go in parallel with 3. 5b is the only large item and is optional.

---

## 1. Dead settings written on every start

### What exists now (verified)
- `window.py:177` writes `downloads/ask_overwrite = True` and `window.py:178` writes `downloads/default_type = "Audio"` on every start, with the comment "fixed application behaviors rather than user preferences".
- `preferences.py:1038-1039` writes `history/enabled = True` and `preview/clear_on_close = True` every time Settings is built.
- None of the four keys is read anywhere in `ghostblood/` or `tests/` (searched for each key and for the bare names `ask_overwrite`, `default_type`, `clear_on_close`, `history/enabled`).
- The app already has a pattern for retired keys: `window.py:193-202` removes seven old `preview/*` keys.

### What is missing
They do nothing but they look like settings, so anyone reading the settings file (or the code) thinks there is an overwrite prompt, a default type and a history switch.

### Target behaviour
- The four writes are deleted.
- The four keys are added to the existing "retired" loop so they are removed from people's settings files on next start.
- If you want an overwrite/duplicate prompt, that is a new feature and belongs to the not-built plan ("duplicate warning"); it would get a new, real key then.

### Code that changes
- `ghostblood/window.py` (lines 176-178 and the retired list at 193-202).
- `ghostblood/preferences.py` (lines 1038-1039).

### Tests
- New: start the window with the four keys present in a temporary `QSettings`; after construction none of them exist.
- New: grep-style test that every `settings.setValue("x/y", ...)` key in `ghostblood/` is also read somewhere (a cheap guard against this coming back). Keys that are only written for compatibility can be listed in the test with a reason.

### Acceptance checks you can see
- Open the settings file (registry or `.ini`, wherever `QSettings` writes on Windows) after one start: no `ask_overwrite`, `default_type`, `history/enabled` or `clear_on_close`.
- Nothing in the app looks or behaves differently.

### Edge cases
- Older versions read none of these either, so downgrading is safe (verified for current main; older releases inferred).

**Effort**: under an hour, plus tests.

---

## 2. Transfer still registered as a "future feature"

### What exists now (verified)
- `future_features.py:22-26` lists Convert, **Transfer** and Search as `FutureFeature`, all with `functional=False` ("a feature that is intentionally not implemented yet").
- Transfer is built (its own controller, page and servers). Home works around the registry: `pages.py:7168-7175` builds the text "Transfer is not yet available." and then hides it when `transfer_ready` is true.
- The same registry drives the function modes (`pages.py:4610`, `4690`), the unlock bits (`window.py:100`) and the Guide (`preferences.py:1644-1655`).

### What is missing
One source of truth for "this function exists". Today a new reader, or a test, gets the wrong answer from `FUTURE_FEATURES`.

### Target behaviour
- Rename the registry to something like `FUNCTIONS` with a `functional` flag that is honest: Transfer `True`, Convert and Search `False`.
- The "X is not yet available." line uses `functional`, not a Transfer special case.
- Unlock bits do not change (so saved unlock masks keep working).

### Code that changes
`future_features.py` (keep the old names as aliases for one release so nothing else breaks), `pages.py` around 4610, 4690, 6219, 7168-7175, `preferences.py` 1644-1655, `window.py` 100.

### Tests
- Existing Home mode tests stay green.
- New: for every registry entry with `functional=True`, the "not yet available" label is never shown; for `False` entries it is.

### Acceptance checks you can see
None visible on purpose. Transfer, Convert and Search look exactly as they do now.

**Effort**: 1-2 hours. Ties into the not-built plan: when Convert or Search is built, flipping `functional` is the only registry change.

---

## 3. Cookie file import and Clear Sign-ins

### What exists now (verified)
- `SiteSessionStore.import_cookie_file` (`site_sessions.py:158-172`) loads a Netscape `cookies.txt` into this run's memory. It is only called by a test (`tests/test_source_resolver_streaming.py:361`). **No screen calls it.**
- Sign-ins are memory only. `sign_out()` (`site_sessions.py:128-132`) is called only when the window closes (`window.py:3015`). There is **no Clear Sign-ins button**, and no way to see which sites have a sign-in this run.
- Browser sign-in choices (`_BROWSER_SOURCES`, `site_sessions.py:22`) are per site and also memory only. `sign_out()` does **not** clear them (verified: it clears `_COOKIES` and the run files only).
- The sign-in card (`SignInExtender`, `pages.py:3822`) has two views: "Use my browser's sign-in" (browser dropdown) and "Type my details" (username/password into a hidden browser). It opens only when a site answers "authentication required" (`download_controller.py:776-817`).
- Maintenance has three action rows (`preferences.py:1002-1024`): Clear Download History, Clear Temporary Files & Cache, Diagnostics Bundle, then the Tools rows.

**Behaviour of the existing loader (verified by running Python 3.13's `http.cookiejar` on sample files):**
- A file without the `# Netscape HTTP Cookie File` first line raises `http.cookiejar.LoadError` (an `OSError`), not the `ValueError` the function documents. Some exporters omit that line (inferred).
- Expired cookies are loaded anyway (`ignore_expires=True`).
- `#HttpOnly_` lines load, but the HttpOnly mark is lost, so the file Ghostblood writes for yt-dlp drops it (harmless for downloading; noted for accuracy).
- Windows line endings load fine.

### What is missing
1. A way to choose a cookies file when a site needs a sign-in.
2. A way to forget sign-ins without closing the app.
3. A way to see what is signed in this run.

### Target behaviour

**In the sign-in card (Home, function bar)**
- A third, smaller option under the two existing ones: **"Use a cookies file…"**. It opens the system file picker filtered to `*.txt` (all files allowed).
- On success: the card says "Loaded sign-in for example.com from cookies.txt" for a moment and retries the inspection, the same way the browser choice does today (`_sign_in_use_browser` then `_inspect_download_sources`).
- Only cookies whose domain matches the site that asked (and the other URLs in the same request, the same scope rule GB-016 uses for browsers) are kept. Everything else in the file is discarded straight away and never written anywhere. The card says "Ignored 214 cookies for other sites" so the scoping is visible.
- On failure, a plain sentence in the card's status line:
  - "That file isn't a cookies.txt file." (wrong format)
  - "That file has no cookies for example.com." (nothing in scope)
  - "Every cookie for example.com in that file has expired. Export a fresh one." (all expired)
  - "Ghostblood couldn't read that file." (permissions, locked, too large)
- If the retry is still refused, the existing "Signed in, but … still would not give access" path applies.

**In Settings › Maintenance**
- A new row after "Clear Temporary Files & Cache": **Sign-ins**, status text "None this session" or "3 sites this session: example.com, …" (first three, then "and 2 more"), button **Clear Sign-ins** (disabled when there are none).
- Clear Sign-ins forgets every cookie, every per-site browser choice, and deletes every short-lived cookie file; it cancels a running hidden-browser sign-in first. No confirmation step (decided, section 9). The row then says "Cleared".
- Decided: no Import Cookies File… in this row for now (section 9). If it is added later, the row would get **Import Cookies File…** for importing before a download is attempted. If added, the import there is not scoped to one site (there is no site yet), so it would keep the whole file in memory; scoping then happens when the file is written for an engine (`usable_cookie_file(url)` already filters by host).

**Wording** follows the app's style: title-case row labels, short sentences, no "session"/"profile" jargon in the UI ("sign-in", "this session" only in the status line).

**Privacy rule (from your earlier instruction):** nothing new is stored. Imported cookies live in memory for this run like hidden-browser sign-ins; the original file is never copied or modified; the site names in the Maintenance row are computed on the fly.

### Code that changes
- `ghostblood/site_sessions.py`
  - `import_cookie_file(source, urls=())`: tolerant reader (accept a missing header line; skip malformed lines; cap file size at, say, 5 MB; skip expired cookies; keep the HttpOnly mark), scope to `urls` when given, return a small result (`kept`, `ignored_other_sites`, `expired`) instead of a bare count. Raise one error type with a reason code for the card text.
  - `signed_in_sites() -> list[str]`: hosts that currently have cookies or a browser choice.
  - `sign_out()` also clears `_BROWSER_SOURCES`.
  - Fix the module comment (files are under app data `site-sessions`, not the temporary folder, `paths.py:87`).
- `ghostblood/pages.py` `SignInExtender`: new `cookie_file_requested` signal, third button, `preferred_height` (`pages.py:4023`) grows to fit it, status texts above.
- `ghostblood/download_controller.py`: `_sign_in_use_cookie_file(path)` beside `_sign_in_use_browser` (`download_controller.py:885`): imports, marks the URL as tried, logs "Using a cookies file for example.com" (never the file path's contents), retries.
- `ghostblood/preferences.py`: the Sign-ins `MinimalActionRow`, its geometry in the Maintenance layout (`preferences.py:2143` onward), a signal to the window.
- `ghostblood/window.py`: connect Clear Sign-ins to cancel `_signin_worker`, `site_session_store.sign_out()`, refresh the row. Refresh the row whenever Settings opens.

### Edge cases
- File picked while a download of the same site is already running: the import applies to the next inspection only; running engines keep the file they were given (inferred: they already have it open).
- Clear Sign-ins while a download is running: the running engine keeps its copy until it finishes (its short-lived file is deleted, but yt-dlp has already read it at start; inferred from how `--cookies` works). The status says "Cleared; downloads already running keep their access until they finish." 
- Very large browser exports (tens of thousands of lines): size cap and scoping keep memory small.
- Unicode/BOM at the start of the file: strip a UTF-8 BOM before checking the header (inferred common case).
- A file with only session cookies (expiry 0): keep them; they are valid for this run.
- Two imports for the same site: later cookies replace earlier ones with the same domain/path/name (current key behaviour, verified `site_sessions.py:167`).

### Security considerations
- **Scope:** keep only cookies for the requesting site(s). A full browser export contains bank and email cookies; holding them in memory and offering them to every engine call is unnecessary risk.
- **Never log cookie values or the file's contents**; the Diagnostics Bundle already promises "No cookies or passwords are included" (`preferences.py:1022`), and a test should check the bundle after an import.
- **Short-lived files on disk:** see item 4.
- **The user's file is read once and closed**; Ghostblood never writes to it (yt-dlp would rewrite a file passed with `--cookies`; we only pass our own copy, verified `downloader.py:1039-1053`).
- **Encourage good practice in the card note:** "Export cookies for this site only, and delete the file when you're done." (inferred wording).

### Tests
- `site_sessions`: header missing; BOM; malformed lines skipped; expired dropped; HttpOnly kept; scoping keeps only matching domains and counts the rest; size cap; `sign_out` clears browser choices too; `signed_in_sites` lists hosts.
- `SignInExtender`: third button visible in both views, emits `cookie_file_requested`; error texts per reason; height fits all buttons at 720×450 and at default size.
- Controller: a cookie import marks the URL as tried and retries inspection; a second refusal shows the existing "still would not give access" message.
- Preferences: Sign-ins row shows "None this session", then a site after an import, Clear Sign-ins disables itself and the store is empty.
- Diagnostics bundle after an import contains no cookie names or values.

### Acceptance checks you can see
1. Paste a link from a site that needs sign-in. The sign-in card shows **Use a cookies file…** under the other two choices.
2. Pick a cookies.txt exported for that site. The card says it loaded the sign-in and the download continues.
3. Pick a random text file. The card says it isn't a cookies.txt file, and nothing else happens.
4. Open Settings › Maintenance. The **Sign-ins** row lists that site. Press **Clear Sign-ins**; it says "Cleared" and the button greys out.
5. Paste the same link again: the sign-in card appears again (the sign-in really was forgotten).

**Effort**: about 1-1.5 days including tests. Easier after the Home cards move to layouts (resize phase 2 in the 24 Dec plan), but it fits the current geometry code too, so it does not need to wait.

---

## 4. Sign-in hardening that rides with item 3

These are small fixes in the same files. Each was found while verifying item 3.

| # | Finding | Verified / inferred | Fix |
|---|---------|---------------------|-----|
| 4.1 | `usable_cookie_file` writes a **new** file on every call (`site_sessions.py:134-156`); files are deleted only at sign-out or exit, so a long session accumulates many copies of the same cookies. | Verified | Reuse one file per host per run (keyed by host, rewritten when cookies change); delete it at sign-out/exit as now. |
| 4.2 | The file is created with mode `0o600` (`site_sessions.py:151`). On Windows that mode does not restrict other accounts; the file inherits the folder's permissions. | Mode call verified; Windows effect inferred from how `os.open` maps modes on Windows | Keep the files under the per-user app-data folder (already true), and set an owner-only ACL on the `site-sessions` folder on Windows at start (or document why the default per-user ACL is enough). |
| 4.3 | The hidden browser opens DevTools on a local TCP port (`--remote-debugging-port=0`, `hidden_browser.py:187`). Any program running as the same user can connect while a sign-in is in progress and read the typed password or cookies. | Flag verified; risk inferred | Switch to `--remote-debugging-pipe` (DevTools over the process's own pipes, no port). Needs a small change to the transport in `hidden_browser.py` (the WebSocket client becomes a pipe reader/writer). If the pipe route proves hard on Windows, at least check the `/json/version` browser id matches the process we started before sending anything. |
| 4.4 | `find_browser` (`hidden_browser.py:39`) always picks the first of Edge, Chrome, Brave, Vivaldi, regardless of which browser the person picked in the card. | Verified | Pass the chosen browser through when it is Chromium-based; fall back to the list otherwise. |
| 4.5 | Opera on Windows normally installs per user under `%LOCALAPPDATA%\Programs\Opera\opera.exe`; the detection looks for `Opera\opera.exe` under the three roots (`site_login.py:525`), so a normal Opera install is probably not found. "chromium" is a valid choice (`site_sessions.py:24`) but is never detected on Windows. | Paths verified; Opera install location inferred | Add `Programs/Opera/opera.exe` (and Opera GX) to the Windows table; add Chromium's usual per-user path. |
| 4.6 | `sign_out()` leaves the per-site browser choices in place (item 3). | Verified | Covered in item 3. |

**Tests**: 4.1 one file per host; 4.4 chosen-browser pass-through; 4.5 detection table with fake roots; 4.3 a transport test against a fake pipe, plus a manual Windows check.

**Acceptance checks you can see**: none visible for 4.1-4.4. For 4.5: with Opera installed normally, Opera appears in the sign-in card's browser list.

**Effort**: 0.5 day without 4.3; 4.3 adds about a day (inferred).

---

## 5. Firefox and the typed sign-in form

### What exists now (verified)
- "Use my browser's sign-in" supports Firefox (yt-dlp's `--cookies-from-browser firefox`; Firefox is detected at `site_login.py:522`). The card's own note even says Firefox is "usually the most reliable".
- "Type my details" drives a hidden **Chromium** browser over the Chrome DevTools Protocol (`hidden_browser.py`, `site_login.py`). It only looks for Edge, Chrome, Brave and Vivaldi. If none is installed it fails **after** the person has typed their details, with "Typing your details needs Edge, Chrome, Brave or Vivaldi, and none was found (Firefox cannot be used for this)" (`download_controller.py:875-878`).
- Firefox no longer supports CDP; Mozilla retired its experimental CDP support in favour of WebDriver BiDi ([Mozilla: CDP retirement in Firefox](https://fxdx.dev/cdp-retirement-in-firefox/), [Selenium: Removing CDP support for Firefox](https://www.selenium.dev/blog/2025/remove-cdp-firefox/)). So the current driver cannot simply be pointed at Firefox.

### What is missing
- The card lets a Firefox-only user type a password before telling them it can't work.
- There is no way to type details if only Firefox is installed. (On Windows, Edge is almost always present, so this mostly hits machines where Edge was removed, and Linux; inferred.)

### Target behaviour

**5a (recommended now, small)**
- Decide up front: when no Chromium browser is found, the card hides "Type my details instead" and shows, in its place, one line: "Typing your details needs Edge or Chrome. Use your browser's sign-in or a cookies file instead."
- When the only browser is Firefox, the card opens on the browser view with Firefox preselected (already the default when it is the system default browser, `site_login.py:533-536`).
- The `NO_BROWSER` message stays as a fallback but should never be reached in practice.

**5b (not planned for now: section 9 decided 5a only)**
- A second hidden-browser driver that speaks WebDriver BiDi to Firefox (`firefox --headless --remote-debugging-port` serves BiDi; inferred from Mozilla's docs above, to be confirmed in a spike).
- `SiteLogin` talks to an interface (navigate, evaluate, click at, insert text, press Enter, cookies) with two implementations: CDP (today's) and BiDi (new).
- Throwaway Firefox profile, deleted on close, same as today's Chromium profile.

### Code that changes
- 5a: `pages.py` `SignInExtender.configure` and `_sync_mode` (hide the toggle when typing isn't available; a flag passed from the controller), `download_controller.py:_offer_sign_in` (ask `find_browser()` once and pass `can_type`).
- 5b: new `ghostblood/hidden_firefox.py`, a small driver interface in `hidden_browser.py`, `site_login.py` uses the interface; `find_browser` returns a kind as well as a path.

### Edge cases
- Firefox already running with the user's normal profile: a headless Firefox with a separate `-profile` folder and `-no-remote` must not attach to it (5b; inferred).
- Firefox ESR versions without full BiDi support: detect version, fall back to 5a wording (5b).
- Corporate machines that block remote debugging by policy (both browsers): today's error path ("The sign-in did not finish") applies.

### Security considerations
- Same as 4.3: a BiDi port on localhost has the same exposure as the CDP port. If 5b goes ahead, it must bind to 127.0.0.1 only and verify it is talking to the process it started.
- Nothing typed is kept (current rule, verified `pages.py:3978-3981` empties the fields at once); the BiDi driver must follow the same rule.

### Tests
- 5a: card with no Chromium browser hides the typing option and shows the line; with Firefox only, browser view is selected; `NO_BROWSER` still maps to a message.
- 5b: driver unit tests against a fake BiDi socket; one opt-in integration test that runs only where Firefox is installed (skipped in CI by default).

### Acceptance checks you can see
- 5a: on a computer with only Firefox, the sign-in card never offers to type a password; it points to "Use Firefox" or a cookies file.
- 5b: on that computer, "Type my details instead" appears and works with Firefox.

**Effort**: 5a about 2 hours. 5b about 3-5 days including a spike (inferred; most of it is the second transport and testing real sign-in pages).

---

## 6. Audio format choice

### What exists now (verified)
- Audio mode picks the best audio stream (`execution_plan.py:217-231`: `bestaudio/best`, or `worstaudio/worst` for Lowest).
- yt-dlp downloads run with `-x --audio-format best` (`downloader.py:1853-1854`), which keeps the source codec without re-encoding.
- Other engines (gallery-dl, direct downloads) go through `extract_audio` (`audio_extraction.py:45-120`), which copies the first audio stream (`-c:a copy`, line 104) into a container picked from the codec (`aac`→`.m4a`, `opus`→`.opus`, `vorbis`→`.ogg`, unknown→`.mka`).
- Live recordings in audio mode skip extraction entirely (`downloader.py:1845`, `execution_plan.py:361`) and keep whatever container the stream used.
- There is no setting for the output format: result is `.m4a` from some sites, `.opus` or `.webm`-derived `.opus` from YouTube, `.mka` sometimes. People who need MP3 for a car or old player have no option.

### Target behaviour
- A new Settings › General row **Audio Format** with a dropdown: **Original** (default, today's behaviour, no quality loss), **MP3**, **M4A (AAC)**, **Opus**. Placed directly under the merged Quality row approved on 24 Dec, so the two download-shaping controls sit together. No description text (your General rule: no descriptions/flavour text).
- When not Original:
  - yt-dlp path: `-x --audio-format mp3|m4a|opus` and `--audio-quality` mapped from the chosen quality (Highest/High → `0` VBR best or 256k, Medium → 192k, Low → 128k, Lowest → 96k; exact mapping to confirm).
  - Other engines: `extract_audio` re-encodes with `-c:a libmp3lame` / `aac` / `libopus` at the same bitrates instead of `-c:a copy`.
  - If the source is already in the chosen codec, copy instead of re-encoding (no generation loss).
- Live audio recordings: convert after the recording stops (same ffmpeg call), so a graceful Stop still leaves a playable file first; the original is removed only after the converted file is verified.
- Decided (section 9): when Quality is set to "Ask every time", the quality card also shows an **Audio Format** dropdown for audio downloads, preset to the Settings choice. Changing it there applies to that download only and does not change the setting. When Quality is not "Ask every time", nothing extra is shown and the setting is used.
- The completion card shows the final file name with its real extension (already true; verified the output path comes from the file written).

### Code that changes
- `ghostblood/preferences.py`: row + combo, key `downloads/audio_format` (values `original|mp3|m4a|opus`), reset-to-defaults table (`preferences.py:1370-1380`).
- `ghostblood/download_controller.py` (around 1822, where the request is built): read the setting into the request, or the per-download choice from the quality card when one was made.
- `ghostblood/pages.py`: the quality card (the "Ask every time" step) gets an Audio Format dropdown, shown only in audio mode, preset from the setting; its preferred height grows to fit.
- `ghostblood/downloader.py`: `DownloadRequest` gets `audio_format`; line 1854 uses it; `_extract_downloaded_audio` passes it on.
- `ghostblood/execution_plan.py`: carry `audio_format` in the plan so the output contract knows the final extension.
- `ghostblood/audio_extraction.py`: `extract_audio(..., target="original")` with an encoder table; copy when codec already matches.
- `ghostblood/output_contract.py`: expected extension for validation ("Validate Downloads" must not flag a converted file as wrong).

### Edge cases
- No ffmpeg: today audio mode falls back to no extraction (`downloader.py:1848-1852`). With a non-Original format and no ffmpeg, show "Audio Format needs FFmpeg; saved in the original format" in the completion card rather than failing (inferred wording).
- `libmp3lame`/`libopus` missing from the bundled ffmpeg build: check `ffmpeg -encoders` once at start (cache it) and grey out formats that can't be produced.
- Metadata and cover art: keep `-map_metadata 0`; MP3 needs ID3v2.3 for older players (`-id3v2_version 3`).
- Name clashes: `_unique_audio_path` already adds " (1)" (verified `audio_extraction.py:36-42`).
- Cancel during conversion removes the partial output (already true for the copy path, verified `audio_extraction.py:109-115`).
- Parallel downloads (1-3): conversion is CPU-heavy; three at once on a slow machine may slow downloads (inferred). Acceptable; mention in the PR.

### Security considerations
None beyond today: ffmpeg runs from the private runtime with argument lists, not a shell (verified `run_process` takes a list).

### Tests
- `format_selector`/plan: Original keeps `--audio-format best`; MP3 gives `--audio-format mp3` plus the bitrate.
- `extract_audio`: copy when codec matches target; re-encode argument list per target; unknown encoder greys out.
- Output contract accepts the converted extension.
- Preferences: row exists, saves, survives restart, reset returns to Original.
- Quality card: with "Ask every time" on and audio mode, the Audio Format dropdown shows, preset to the setting; a choice there is used for that download only and the setting is unchanged; with "Ask every time" off, it never shows; in video mode, it never shows.
- Shares the encoder table with Convert (not-built plan) so both use one tested helper.

### Acceptance checks you can see
1. Settings › General has **Audio Format**, set to Original.
2. Download a YouTube video in audio mode with Original: same result as today (usually `.opus`).
3. Switch to MP3 and download again: you get an `.mp3` that plays in Windows Media Player and shows the title and artist.
4. Switch to M4A: you get `.m4a`. If the source was already AAC, it finishes as fast as Original (no re-encode).
5. Record a live stream in audio mode with MP3: after Stop, you get one `.mp3`, no leftover `.ts`.
6. Set Quality to "Ask every time" and start an audio download: the quality card shows Audio Format set to your Settings choice. Pick Opus for this one: you get `.opus`, and Settings still shows your original choice.

**Effort**: about 1 day plus tests (inferred).

---

## 7. Download acceleration level has no picker

### What exists now (verified)
- `acceleration.py` defines Balanced (4), Fast (8) and Maximum (16) parallel fragments.
- `window.py:204-208` validates the saved `downloads/acceleration_level`; `download_controller.py:1822` reads it and passes the count to yt-dlp as `--concurrent-fragments` (`downloader.py:1836-1837`).
- Settings only has the on/off switch "Accelerate Compatible Downloads" (`preferences.py:977-986`). Nothing in the UI sets the level, so it is always Balanced unless someone edits the settings file.

### Target behaviour (decided: Option B, section 9)
- **Option A (not chosen):** drop the level. Keep the switch, fixed at 4 fragments. Remove `ACCELERATION_LEVELS` except Balanced and retire the key. Simplest, and 8-16 fragments is more likely to get throttled (HTTP 429) by some hosts.
- **Option B (chosen):** turn the "Accelerate Compatible Downloads" switch row into a dropdown **Off / Balanced / Fast / Maximum** (one control instead of a switch plus a hidden level), following the same "one dropdown" pattern approved for Quality. Default **Balanced** (today's behaviour).
- Migration: existing `downloads/acceleration_enabled = false` becomes Off; otherwise the saved level is kept (Balanced for nearly everyone). After migration `downloads/acceleration_enabled` is retired and `downloads/acceleration_level` gains the value `Off`.
- If a download on Fast or Maximum fails with HTTP 429 or repeated connection resets, retry that item once at Balanced and note it in the message log ("Site limited parallel pieces; retried at Balanced"), so a strict site does not look like a Ghostblood bug. This matches the per-host back-off idea in the parallel-downloads design.

### Code that changes
`preferences.py:977-992` row becomes a combo; reset table (`preferences.py:1370-1380`) gets `downloads/acceleration_level: Balanced` instead of `acceleration_enabled`; `window.py:204-208` migration; `acceleration.py` adds `Off: 1`; `download_controller.py:1822-1827` reads only the level; `downloader.py` retry-at-Balanced on 429/resets.

### Tests
Each dropdown value gives the right `--concurrent-fragments` (4/8/16); Off gives none; migration from `acceleration_enabled=false` gives Off; a fake 429 on Fast retries once at Balanced and logs it; reset returns to Balanced.

### Acceptance checks you can see
General shows **Accelerate Compatible Downloads** as a dropdown set to Balanced (or Off if you had the switch off). Choosing Fast makes the message log show `--concurrent-fragments 8` for the next download. Choosing Off shows no `--concurrent-fragments` at all.

**Effort**: about half a day including the retry and migration.

---

## 8. Things checked and found complete (not in this plan)

- **Check for Updates**: no longer forced off. Settings has **Update on Startup** plus a **Check for Updates** button (`preferences.py:933-952`). Verified.
- **Interface Scale**: removed by PR #5; the old key is deleted on start (`window.py:278`). Verified.
- **Search and Convert**: placeholders only (`future_features.py`, Guide text `preferences.py:1734`, `1752`). These are *not built*, so they are in the not-built plan, not here.
- **Simultaneous Downloads 1-3**: has a working dropdown and is read by the controller (`preferences.py:876-892`, `download_controller.py:1544`). Verified.

---

## 9. Decisions and open questions

Decided by embre on 25 Dec 2026:

1. **Cookies file import lives in the sign-in card only.** No Import Cookies File… in Maintenance for now. (Item 3.)
2. **Clear Sign-ins clears at once**, with no confirmation step. (Item 3.)
3. **Firefox typing: 5a only.** Firefox-only users are steered to "Use my browser's sign-in" or a cookies file before typing; the Firefox driver (5b) is not built unless people ask. (Item 5.)
4. **Audio format: Settings choice, plus a dropdown on the quality card only when Quality is "Ask every time"**, preset to the Settings choice and applying to that download only. (Item 6.)
5. **Acceleration: Off / Balanced / Fast / Maximum dropdown** (Option B), default Balanced. (Item 7.)
6. **DevTools port hardening (4.3) ships in the same release as cookie import.** (Items 3 and 4.)

No open questions remain.

---

## 10. Verified versus inferred, summary

- Verified in code at 96c5ff7: every "What exists now" section, all line numbers, the four dead keys, the Transfer registry entry, the missing callers of `import_cookie_file`, `sign_out` not clearing browser choices, `--remote-debugging-port=0`, `find_browser` ignoring the chosen browser, `-x --audio-format best` and `-c:a copy`, the acceleration level having no UI.
- Verified by running Python 3.13 `http.cookiejar` on sample files: header-less file raises `LoadError`; expired cookies load; HttpOnly mark is lost; CRLF loads.
- Verified from public sources: Firefox's CDP support is retired in favour of WebDriver BiDi (links in item 5).
- Inferred: all effort estimates, Opera's usual install path, Windows file-mode behaviour, behaviour of running engines after Clear Sign-ins, throttling risk at 8-16 fragments, every proposed wording.
