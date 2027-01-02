## Unreleased - Late players and failed gallery-dl sources

- A page whose player a script builds after the page has loaded is now watched until the player appears, not for a fixed 2.5 seconds. The hidden browser looks again every second, starts new players as they appear, and stops once nothing new has turned up for a few seconds. The page's own look may take up to 30 seconds when the 45-second search has room, and always leaves time to check what it found. An early advertisement no longer ends the look before the main player.
- When a page can't be searched fully, the failure says why: the page failed to load, the time limit was reached before the page asked for any media, or no browser was available, instead of always "no downloadable media request".
- A link gallery-dl recognises but can't get (for example a Bunkr file whose signed link the site refused) now fails when the link is checked, with gallery-dl's own error, instead of showing "1 item(s) ready" and failing only at download. Ghostblood then still looks at the page itself.

## v1.2.14 Alpha - Pages with several media files

- A link to a page with several videos (players in frames, video tags, links in scripts, files a player loads, advertisements) now offers every one of them in the picker. Before, Ghostblood stopped at the first file it could play, which was often an advertisement, and never reached the real players. Nothing is filtered out; embedded players are shown first.
- yt-dlp's generic page extractor no longer ends the search: its answer is one of the choices. A site yt-dlp or gallery-dl recognises is still downloaded directly.
- Each choice keeps its own engine, files, headers and cookies, so picking the second file never borrows the first one's. Choosing a gallery queues all of its files.
- The file you choose stays the file that downloads, through retries, source refreshes, restarts and history. If Ghostblood can't be sure it found that same file again, it asks you to choose again instead of guessing.
- A player that needs sign-in or is DRM protected no longer hides the rest of the page; the picker names it in a short line. "Some players could not be checked." appears when the search stopped at a limit.
- Searching a page has separate limits for page fetches, engine runs, inspected files and browser looks, and 45 seconds overall, with time kept for the page's own player. Cancel stops it within about a second.
- Picker preview plays players and galleries through their own engine.
- The hidden browser now looks inside embedded players, including players from another site and players a page adds with a script. Each player's videos are kept apart, so two players never merge into one choice.
- When a player on another site needs a sign-in, its line in the picker has a **Sign in** link. The card names that player's site, and the sign-in is kept for that site only. Cancel goes back to the same picker. After signing in, only that player is checked again and its files are added to the picker; nothing already offered is lost. DRM-protected players never offer a sign-in.
- The same file found both in a player and as a video tag is offered once, so Download all no longer downloads it twice.
- Checking the files after the search also stays inside the 45 seconds, so a page with slow servers still opens the picker in time.
- See docs/MULTI_SOURCE_DISCOVERY.md.

## v1.2.13 Alpha - Sign-ins, Audio Format, acceleration and resizable window

### Sign-ins, Audio Format and acceleration

- The sign-in card has a third, smaller choice: **Use a cookies file…**. Pick a cookies.txt exported from your browser. Only the cookies for the site that asked are kept (the card says how many others were ignored), in memory for this run; your file is never copied or changed. If the file is wrong, has nothing for the site, or has only expired cookies, the card says so in one sentence.
- Settings › Maintenance has a **Sign-ins** row: it lists the sites with a sign-in this run, and **Clear Sign-ins** forgets all of them at once (cookies, the browser chosen per site, and the short-lived files the engines read). Downloads already running keep their access until they finish.
- Typing your details needs Edge or Chrome (or Brave, Vivaldi, Chromium). On a computer without one, the card no longer asks for a password it cannot use; it points to your browser's sign-in or a cookies file. Typed sign-in now uses the browser picked in the card when it can.
- The hidden sign-in browser talks to Ghostblood over its own pipes instead of a local network port, so no other program can connect to it while you type. Sign-in files for the engines are reused per site instead of a new file each time. Opera installed in the usual per-user folder, and Chromium on Windows, are now found.
- Settings › General › **Audio Format**: Original (default, no re-encoding), MP3, M4A (AAC) or Opus. When the source already is that codec it is copied, not re-encoded. MP3 gets title and artist tags (ID3v2.3). Live audio recordings are converted after Stop; the original is removed only once the converted file exists. With Download Quality on "Ask every time", the quality card also shows Audio Format for that download only. If FFmpeg cannot make the format, the file is saved in its original format and the message log says why.
- **Accelerate Compatible Downloads** is a dropdown: Off, Balanced (default), Fast or Maximum. If you had the switch off, it becomes Off. On Fast or Maximum, a site that refuses with HTTP 429 or connection resets is retried once at Balanced, and the message log says so.
- Four settings that were written on every start but never used are removed from the settings file. Transfer is no longer listed as a future feature internally (nothing visible changes).

### Resizable window

- The window can be resized like any other app: drag any edge or corner. The smallest size is the old default (720 x 450). A Maximize button sits between Minimize and Close, in the same style; it shows a Restore icon while maximized. Double-clicking the title bar also maximizes or restores. A maximized window has square corners.
- Interface Scale is removed. It worked by stretching a screenshot of the window and then redrawing, which is what made the window blur and then snap. Text and controls now stay at their normal size, and a bigger window gives more room. Windows display scaling still applies. The old saved scale is deleted on start.
- Settings fills the window: General and Maintenance rows widen with the window (up to a readable width), the Downloads history table widens with its URL column, and the folder picker and Guide sit in the middle.
- Home keeps its function bar centred, with the version line at the bottom. Preview and the media player fill the window.
- Maximize no longer snaps straight back. Windows reports a maximized frameless window as full screen when the taskbar is set to hide, and Ghostblood used to undo any full-screen state. It now treats that state as maximized.
- Preferences > General has a Check for Updates button beside Update on Startup. It checks now and downloads a newer version, then becomes Restart to Update, which installs it and reopens Ghostblood. It works even with Update on Startup off.
- The app icon is centred. The sigil image it is built from has uneven padding.
- No control is selected when Ghostblood opens. Qt used to give keyboard focus to the first control it found, which on the launch screen was Close. Title bar controls and the launch button now never take focus by themselves; only Tab moves to them. The launch screen itself holds the keyboard, so Enter still unseals.
- Settings has rounded bottom corners again, matching the window. The parchment used to paint a plain rectangle over them.
- Windows installer: each build now also makes `Ghostblood-Reliquary-Setup-<version>.exe` (installs for your user only, no administrator prompt, Start menu entry, optional desktop icon, uninstaller in Installed apps). The build installs it, runs it and uninstalls it as a test. The app has its own icon. Self-update still uses the zip, so copies of 1.2.12 keep updating.
- Not yet converted to fill the window (they keep their design size and stay centred): the Home function bar and its cards, Transfer, and Guide.
- The window opens at the default size each time; it does not yet remember its size and position.

## v1.2.12 Alpha - Settings redesign, Update on Startup and safety fixes

- First version published through the release workflow as a signed update (v1.2.12-alpha with latest.json). Copies from this build onward can update themselves.
- Preferences > General, redesigned:
  - The side menu and Restore Defaults stay in place; only the settings scroll. Nothing overlaps or is cut off at the bottom, and Stricter Task Coordination has a row of its own.
  - No section headings or descriptions. Four groups are separated by a line: Interface Scale and Background Motion; download folder, Download Quality, acceleration and simultaneous downloads; Start in Minimized Mode and Update on Startup; Validate Downloads and Stricter Task Coordination.
  - Download Quality is one dropdown: Ask every time, Highest, High, Medium, Low or Lowest. It replaces Confirm Download Quality and the default quality that appeared when it was off.
  - Interface Scale only offers sizes at which the window fits the screen (Windows display scaling included), and a saved size that no longer fits is reduced.
  - A title too long for its row ends in "…" and shows in full on hover (General and Maintenance).
  - Preview options are gone: Preview is always available, playback stops when Preview closes, and Preview pauses when a download starts (it shares the connection). "Use Download Quality" did nothing and is removed.
- Update on Startup (on by default), modelled on The Bound Vigil's updater: a little after Home opens, Ghostblood reads latest.json from its newest GitHub release, and if that version is newer it downloads the zip, checks its size, SHA-256 and Ed25519 signature, and unpacks it beside the install folder. The next time Ghostblood starts it swaps the folders and opens the new version; if the swap fails the old folder is put back. Only Windows builds made by the release workflow can update (they carry the public key); running from source never updates.
- New workflow `.github/workflows/windows-release.yml` builds the Windows folder app on every pull request and push to main. On main it publishes `v<version>` with the zip and a signed latest.json once the repository variable PUBLISH_UPDATES is true and the secret GHOSTBLOOD_UPDATE_SIGNING_KEY is set (`python tools/release_update.py keygen` makes one). A version that is already released is skipped.
- Safety fixes from the December 2026 review:
  - Send After Download removes your copy only when the other side confirmed that exact file. For a server send, the server's size must also match and the file must be unchanged. It never removes folders, and the log says exactly what was removed or kept.
  - Server downloads check the server's size when it gives one. A mismatch is not saved; the partial is kept. An empty file on the server no longer keeps an old partial. FTP asks for sizes in binary mode.
  - Server uploads go to a temporary name and are then renamed into place. Leftovers from an interrupted upload are listed when the folder opens and are never deleted by Ghostblood. A folder that cannot be listed is a failed item, not an empty one.
  - Compare/Sync treats a missing size or date as unknown, re-checks both sides before copying, leaves a file alone if it changed since the comparison, and stops if part of the local folder cannot be read.
  - Nearby asks before every incoming send. Ghostblood cannot prove which device is sending, so "until I stop receiving" and "always trust" are no longer offered. Receiving stops if the free space checked at Accept runs out. Device names show as plain text.
  - Parallel downloads count as busy for the whole queue, and nothing starts while the tools update. A failed tool update keeps the working yt-dlp.
  - Deno is optional: yt-dlp runs without it. When a site needs a JavaScript runtime, the message says to install Deno.
  - Partials survive network, sign-in, expired-link and storage failures. Only a refused resume restarts from zero.
  - Error messages show the tool's own error, not its last progress line, with tokens and cookies removed.
  - gallery-dl ignores the computer's own gallery-dl config.
  - "Use my browser's sign-in" applies only to the site that asked. Cookies stay off command lines and are not sent to other sites during page scans.
  - Cancelling no longer freezes the window. Closing during a tools update asks first and stops the download at once.
  - The one-time yt-dlp refresh after a first install runs after Home, not before it.
  - Saved state files are written atomically, and unreadable ones are set aside rather than overwritten.
- New in Preferences > General: "Stricter Task Coordination (Experimental)", off by default. When it is on, conflicting tasks (for example clearing the cache during a download) refuse to start. A change takes effect the next time nothing is running.
- Transfer, reliability: Ghostblood now shows a client certificate when sending (LocalSend devices ask for one), reads and sends both `announce` and `announcement`, accepts uploads that arrive in chunks or whose size differs from what was announced, retries the final rename (antivirus can hold a new file briefly) then copies, lets you cancel while waiting for Accept, tells the other device when you do, and announces three times so a missed packet does not hide this computer. The subnet scan first knocks on the port, and adding a device by address tries https then http.
- Preview: a "Demuxing failed" message at the very end of a fully streamed video is treated as the end, not a failure; if the stream really broke early, playback restarts from where it stopped.
- Sign-in: the hidden browser types like a person (small random delays), recognises warning and locked-account pages and says so, shows a notice line explaining what is happening, and also finds Brave and Vivaldi. Firefox still only supplies cookies, not the typed form.
- Downloads are more patient and more robust: yt-dlp ignores any config file on the machine, retries connections and fragments 10 times, and gives up on a stalled connection after 30 seconds, while a long merge or conversion that prints nothing is no longer killed after two minutes (the silence limit is now 15 minutes).
- Transfer now finds LocalSend devices and keeps them. Ghostblood answers a device's announcement (LocalSend's own handshake), stays reachable while the Transfer page is open even when receiving is off (devices can list this computer; files are refused until you turn receiving on), listens on every network adapter instead of only the first, and also asks the addresses on your network directly, which works when a router blocks multicast. A device stays listed until it stops answering (three missed checks) instead of disappearing after 25 seconds. Ghostblood no longer refuses a device because its announced certificate fingerprint differs from the one it presented, and waits up to two minutes for the person on the other device to press Accept. Transfer events (devices found, answers, refusals, send results, errors) are written to the message log.
- The Transfer page was rebuilt: sortable Name/Size/Modified tables with clickable folder paths, a Nearby device / FTP-Server switch on the right, Send and Receive (or Download for a server) between the panes, and a Transfer Queue below with progress, status, a stop/remove button and Clear Completed. Nearby shows only devices to send to (devices are not browsed). Receive tells other devices this one is ready; it is the same switch as "Receive from nearby devices".
- The menu button in the title bar no longer starts out highlighted. Tab still reaches it.
- run.bat installs missing packages itself before starting.
## v1.2.11 Alpha - Preview is core, per-item names and folders, new completion card

- install-dependencies.bat now installs with `python -m pip`, the same Python that run.bat starts (it used `py`, which can be a different Python installation, so packages could land where the app does not look). The Transfer message now names the Python and the missing package.
- If the packages Transfer needs (cryptography, paramiko, keyring) are not installed, Ghostblood now still opens. Transfer shows a message to run install-dependencies.bat and its controls are off; everything else works.
- Functions are now switched from a rail of sigils beside the window instead of tabs. The rail sits just outside the left edge of the window (on the right when the screen has no room), belongs to the same window and has no taskbar entry. The Download sigil is always first; each function you unlock joins below it in the order you unlocked it, and the sigils spread evenly top to bottom (one is centred, two sit at the ends, three put one in the middle, and so on). The rail is hidden every time Ghostblood starts. A small handle on the window's edge, or Ctrl+Shift+R, shows and hides it; the handle only appears once something is unlocked and pulses when a new function unlocks. It is not in Settings.
- Transfer, phase 3: Compare this folder (More menu, while connected to a server) lists what is only on this computer, only on the server, newer on either side, or different in size. Choose rows, or none for all, then Copy to server, Copy to this computer, or Make both match. Files with the same date but different sizes are left for you to decide. Nothing is ever deleted on either side. Dates are kept on copies where the server allows it, and "Compare size only" is there for servers that do not.
- Downloads and sends now share one queue. While a queue downloads, files being sent show in the same progress rows with the same X: Return to queue (send it later) or Remove (stop sending). The heading counts what is sending. Sends run one at a time in order. Recently downloaded files in Transfer show a check mark and where they were sent.
- The download location step has an After button (only once Transfer is unlocked) to keep files here or send them to a nearby device or saved server, and to choose whether your copy is removed once it has arrived. It sets the same rule as Transfer > More > After each download.
- Transfer is now two panes: this computer on the left (browse folders, or "Recently downloaded"), a place on the right (a nearby device or a saved server). The buttons between them move the selection: Send or Upload to the right, Download to the folder shown on the left. Drag items onto the page to send or upload them. A More menu holds Add server, Disconnect, Use an SSH key file, Remove this server, After each download and Trusted devices.
- Download and Transfer work together. The download-complete card has a Send to... button (only once Transfer is unlocked) that lists nearby devices and saved servers. "After each download" can send every finished download automatically (off by default). "Remove my copy once it has arrived" is a separate option, off by default, and only deletes after the other side received every file; a failed send never deletes anything. A queue sends its items in order.
- Receiving: the Accept prompt now also offers "Everything from this device until I stop receiving" and "Always trust this device" (both off unless chosen; trusted devices are stored as a name and certificate fingerprint and can be removed from More > Trusted devices), so a queue of downloads does not need an Accept for each file.
- SFTP can sign in with an SSH key file (Add server, or More > Use an SSH key file). The file stays where it is. A protected key asks for its passphrase, which is only saved if you choose to save it in the Windows credential vault.
- Transfer, phase 2: browse and move files on FTP, FTPS and SFTP servers. The Transfer tab has a place menu (Nearby devices, your saved servers, Add server). A server shows its folders; double-click opens one, Download saves the selected files or folders to your chosen folder, Upload (or dropping files on the page) sends to the folder you are in. A rule decides what happens when a file already exists: keep both, replace, skip, or replace if newer. Stopped downloads keep a partial file and resume. Saved servers keep only the name, type, host, port and user. A password is saved only if you tick the box, in the Windows credential vault. The first time you connect, Ghostblood shows the server's fingerprint and asks you to trust it; if it ever changes, Ghostblood stops and warns you. Plain FTP shows a warning that it is not encrypted.
- Transfer, phase 1: send files and folders to nearby devices running Ghostblood, and receive from them. The Transfer tab shows devices on your network, Send Files / Send Folder (or drop items on the page), a Receive switch that is off until you turn it on with a red "Receiving" badge while it is on, and an Accept / Decline prompt for every incoming transfer. Files only ever go to the folder you chose. Each device has a certificate fingerprint that the sender checks, files are verified after sending, and cancelling removes partial files. It speaks the open LocalSend protocol, so it is meant to work with LocalSend as well; that has not been tested against the real app yet. Windows may ask once to allow Ghostblood through the firewall.
- Preview is a core function. It no longer needs a password, and it is always in the quality step, the Guide and the Tab cycle (the Preferences switch can still hide it). The old Preview password is still accepted and does nothing.
- Home starts with nothing focused. Tab begins from the "none" stop instead of landing in the address bar.
- When several items are queued, the location step has a "< 1 of N >" selector. Each item gets its own folder, artist and file name. An item you have not placed yourself follows the folder of the item you just left. The button reads "Next" until the last item, and nothing downloads until every queued item has been confirmed.
- The download-complete card is now a full-width version of the function bar: a sparkle, a large "Download complete", the file name, and Open in Reliquary, Open Folder and Close. Close returns the function bar to normal. The path line and the Open Externally button are gone from the card.
- A finished queue no longer opens a "Processed N item(s)" dialog. It uses the same function-bar completion card as a single download ("Downloads complete", with the count; "Queue finished" with counts when some failed or were cancelled). Open in Reliquary and Open Folder act on the first finished file. A queue where nothing finished shows its result in the status line.
- Preview controls redesigned like a normal media player. Clicking the picture no longer pauses; only the round Play button or Space/K does. Layout: a full-width scrubber with times, then Previous / Play / Next and volume at the left, and speed, miniplayer, hide-controls and full screen at the right. All icons are drawn, so they no longer depend on image files.
- Preview player functions: double-click is full screen, the mouse wheel is volume, speed 0.5x to 2x (menu, or [ and ]), the miniplayer (floating always-on-top video you can drag; play/pause and a button back to Preview; it keeps playing when you leave Preview), and a collapse button that hides the control bar down to a thin progress line (C, or the arrow at the bottom, brings it back). Keys: Space/K, Left/Right and J/L skip 10 s, Home/End, 0-9 jump to a tenth, Up/Down volume, M, F, I, C, PageUp/PageDown.
- Sound: Preview now follows the system's current audio output (headphones or Bluetooth connected after it opened). If a stream loads with no audio track, the message log records that, with FFmpeg's last lines, so a silent link can be diagnosed.
- The completion card is now the plain function-bar card: no radio node, exactly the function bar's width and place, and the queue bar behind it is hidden.
- Sign in to login-gated sites (Facebook, Instagram and similar). When a link needs a login, the function bar becomes a username and password card. Ghostblood types the values into the site's own login page in a hidden Edge or Chrome (no window, throwaway profile), follows two-step logins (name first, then password), asks for one-time codes, and waits for approve-on-phone. Passkey and fingerprint screens fall back to the password option or stop with a clear message; captchas stop with a clear message. Nothing is stored: the sign-in lives in memory for the run, engines get a short-lived private cookie file that is deleted at quit and purged at the next start. The card first offers the sign-in you already have in an installed browser (your default browser is preselected, and you can pick another: Edge, Chrome, Firefox, Brave, Vivaldi or Opera) and says plainly that this can fail: you must already be signed in there, Chrome and Edge lock or encrypt cookies (close the browser first), Firefox is usually the most reliable, and no browser is guaranteed. "Type my details instead" switches to the hidden-browser username and password form. The borrowed sign-in is for this run only.
- Chromium (Qt WebEngine) is no longer part of the build. The last-resort page scan now uses the same hidden Edge or Chrome and reads its network requests, so the installer is much smaller.
- Simultaneous downloads for queues. Preferences > General has "Simultaneous Downloads" (1, 2 or 3; the default stays 1, and single downloads are unchanged). While a queue runs, the function bar becomes a card with one progress row per active download, each with an X: "Return to queue" keeps what is downloaded and runs the item again later, and "Remove" deletes it. "Cancel all" stops everything and deletes every partial file. Recognised platforms download in parallel; file hosts and scanned pages stay at one transfer per site, a site that answers with 429 or refused connections drops to one for the rest of the queue, and live recordings run alone.
- Returned items continue from their partial file (stable per-item folders). If the source refuses to resume, the item restarts from zero without an error. Quitting still deletes partial files.
- Preferences > Maintenance: a Diagnostics Bundle button (message log, startup report and tool versions, with secrets redacted) and a Tools list showing what is installed, with Install for missing FFmpeg, Deno and gallery-dl and Check for Update for yt-dlp.
- Artist carries over while naming a queue: moving to the next item that has no artist of its own starts with the previous item's artist as editable text. Keep it, change it or clear it.
- Preview works for found media addresses (.mp4 and other plain media files the resolver finds, including page-scan results; HLS and DASH still go through yt-dlp so quality applies). It previews the media address directly with its headers instead of asking yt-dlp to extract it again, and reads the length with ffprobe so the scrubber works.
- Version set to v1.2.11 Alpha.
- Only yt-dlp is required to download. FFmpeg, ffprobe and Deno are optional: without FFmpeg, video uses single-file formats and audio-only says it needs FFmpeg; without ffprobe the output check confirms the file exists and is not empty; without Deno nothing is blocked.
- yt-dlp now ships inside the application (data/bundled, verified by SHA-256 on install), so a first launch works offline. On a first install the app also checks once for a newer yt-dlp and installs it; offline or failed keeps the bundled copy. The Windows build script fetches the current stable yt-dlp.exe before packaging.
- Launch waits only for yt-dlp. After Home appears, the optional tools (FFmpeg, Deno, gallery-dl) are offered with Install / Not now. "Not now" waits a week before asking again.
- Quitting (the X button, Esc twice, Shift+Esc restart) asks first when a download or queue is running, and quitting then deletes the partial file. With nothing running, Esc twice still quits at once. The window now disappears immediately on close.
- Only one Ghostblood can run at a time. Uncaught errors and hard crashes are written to logs/crash-log.txt, and a diagnostics bundle (logs, startup report, tool versions, redacted) can be created from app_health.create_diagnostics_bundle.
- Two downloads finishing together can no longer publish to the same file name or overwrite each other's history records.
- The music player reads its track tags with a small built-in reader, so the GPL mutagen library is no longer shipped. LICENSE.txt (draft), THIRD_PARTY_NOTICES.md and the LGPL/GPL license texts are included in the build.

## v1.2.10 Alpha - Page links, confirmation of found files, and a real diagnostic log

- Fixed: a web page whose address ends in `.mp4` (for example a Bunkr file page) was treated as direct media only because of the file extension. It skipped yt-dlp and gallery-dl, and yt-dlp was later handed the page and answered "Unsupported URL". Ghostblood now trusts what the server actually returns: the extension counts only when the response is not a web page. Pages now go on to yt-dlp, gallery-dl and the page scan as designed, and the failure notes say what each method found, including "the address returned a web page, not media".
- When Ghostblood finds media on a page you did not give it directly (not a recognised site, not a pasted media link), it now opens Preview, even if Preview is not unlocked, shows the found file, and asks you to confirm it is the one you want. Download takes it. Back or Esc declines with its own message ("That was not the file you wanted.") and nothing is downloaded.
- When a page holds several files, Previous/Next (or PageUp/PageDown) scroll through them with "N of M" in the title. Download takes the file you are on. The "Download all" toggle makes Download take every file found.
- The message log (`logs/message-log.txt`) is now a real diagnostic record. Each download gets an id and logs the version, system, mode and address, then every method tried with its outcome and the final state, then the failure kind and the last downloader output. Query strings, cookies and authorization values are redacted. The log rotates at 1 MB (the previous file is kept as `message-log.1.txt`). The Download Failed dialog now names the log file.
- Version set to v1.2.10 Alpha.

## v1.2.9 Alpha - Preview rework

- Preview's Download button works. It returns to Home and confirms the open quality step, or starts the download on Home when there is no step. Before, it did nothing from the quality step and otherwise began a hidden inspection while Preview stayed up. Back returns to the previous page.
- Preview uses the local player's look: controls fade out after 2.5 seconds of stillness and return with the pointer. Play/pause, a scrubber with elapsed and total time, volume with mute, full screen, and click on the picture to pause. Space or K pauses, Left/Right skip 10 seconds, Up/Down change volume, M mutes, F is full screen, Esc leaves full screen first. Controls stay up while paused, buffering or on an error.
- "Preparing" or "Buffering" with its animated dots now sits at the bottom left of the video with equal left and bottom padding, instead of inside a disabled Preview button. Errors show on the video itself, and audio Preview shows the title instead of a blank surface.
- The scrubber works. The duration comes from the source's metadata and a seek restarts the preview stream at the new time. Live streams show LIVE and no scrubber.
- H.264 sources are passed straight through instead of always being re-encoded, so the picture is the real quality of the chosen format, with less CPU and a faster start. Other codecs are still converted.
- A stream's natural end (or a live stream stopping) is shown as finished with Play to start over, not as a "Demuxing failed" error.
- Queued videos: Previous/Next (or PageUp/PageDown) in Preview cycle through the queue, one stream at a time. The title shows "2 of 3 - title".
- Quality can be changed per video in Preview (Quality menu). The stream restarts at the same position. Each video opens at the queue-wide quality; switching videos resets the shown quality to it. A video's own change is kept for the download.
- Pressing Download in Preview confirms the whole queue. If any video's quality was changed, a dialog lists those videos and qualities first. Back discards the changes.
- A queue item can carry its own quality, used in place of the queue's.
- Version set to v1.2.9 Alpha.

## v1.2.8 Alpha - Queue display, Tab and launch fixes

- The download queue is visible. When anything is queued with the + button (or a run has several items), the bar under the function bar, the music bar's place, becomes the queue display. Previous and Next browse the items, the title scrolls `2 of 3 - title - status` and follows the item being downloaded, and pressing the title removes the shown item while it is still waiting. The music player is not shown while the queue is up (it keeps playing) and comes back when the queue empties. The queue shows even if music is locked.
- A run that does not fully succeed keeps only the items that did not finish, visible in the bar with their last status. Finished items no longer download again with the next press of Download, and no hidden leftovers join a new download.
- Adding a URL that is already queued now says "Already in the queue".
- The boundary box around the menu, minimize and close icons when Tab selects them is gone. Keyboard focus is now shown only by colour and a heavier stroke, and the colour is stronger than hover.
- Tab has a "none" stop: after the last stop (menu on Home, the close icon or Unseal button on the launch screen) one more Tab leaves nothing focused, and the next one starts the cycle again. Shift+Tab mirrors it.
- On the launch screen, the "Press Esc again to quit" warning now replaces the flavour text on the launch button while it is live, then the flavour text returns.
- Windows reserved names (CON, NUL, COM1...) are avoided in file names, folder names and typed names alike. Previously only one of three name cleaners handled them.
- ffprobe's JSON is read from standard output only, so a warning on standard error can no longer make a good download fail verification.
- Protocol-relative and root-relative media addresses found in pages no longer produce bogus candidates (each cost a network probe).
- Queue progress cannot exceed 100%, and capability aggregation compares values with `==` instead of `is`.
- Version set to v1.2.8 Alpha.

## v1.2.7 Alpha - First-run setup can no longer stop the app

- Initial Setup is no longer all-or-nothing and no longer ends on the launch-failure screen. yt-dlp installs first (it is the only tool downloading cannot work without), then gallery-dl, FFmpeg with FFprobe, and Deno are each installed on their own, each in its own rollback transaction. Being offline, a GitHub rate limit, a missing checksum or one bad download costs only that tool.
- Home always opens after startup. If anything was not installed, a notice appears once Home is up that says what is missing and what that means: "Downloads are ready. Not installed: ..." or, if yt-dlp itself failed, "downloads are unavailable until setup succeeds". Retry installs only the missing tools with a progress display; Continue dismisses the notice.
- If yt-dlp is missing when a download starts, the error now says to restart Ghostblood to retry setup.
- A tool that was not installed is retried at the next launch.
- Version set to v1.2.7 Alpha.

## v1.2.6 Alpha - Verified installs, optional Preview, keyboard flow and recorder stop

- Tool downloads are verified. Deno, FFmpeg, yt-dlp and gallery-dl must each match a SHA-256 checksum their publisher released (the release's own digest, a `.sha256` file beside the download, or a `SHA2-256SUMS` list). A tool with no published checksum is refused with a plain message and nothing on disk is changed, and a download that does not match is discarded. gallery-dl's stable build from Codeberg publishes no checksum, so installing it is refused until one exists; the dev channel is verified through its digest.
- When a page holds several videos, a message now says how many were found and which one will download (title and length) before the quality step. A "choose which video" step is still to come.
- Stop on a live recording sends a real Ctrl+C to the recorder. On Windows a recorder now gets its own hidden console (previously it had none, so Stop could only kill it and could lose the end of the file). If Ghostblood is started from a terminal it keeps sharing that console and uses Ctrl+Break as before. This needs a Windows check.
- Preview is now an optional step of the normal download flow instead of a hidden feature. The quality step has a Preview button that plays the item at the chosen quality and returns to the step to Confirm. Preview itself stays behind its unlock; once unlocked it is controlled by Allow Preview in Preferences and never opens its own quality dialog.
- Tab order on Home follows what is on screen: address bar, Audio/Video, Download (or Preview, Cancel and Confirm during the quality step), the mini player when it is shown, and the menu button last. Shift+Tab goes backward. The menu button is only highlighted; Enter or Space opens it, Tab walks its items, and Escape closes it. The address bar has focus when Home opens. Other pages use Qt's normal focus order.
- The update backup manifest no longer fails on an unexpected file, and its temporary files use unique names.
- Version set to v1.2.6 Alpha.

## v1.2.5 Alpha - Download reliability, key handling, shutdown and startup speed

- Fixed yt-dlp downloads being killed after 120 seconds. `--print` silences yt-dlp's progress output unless `--progress` is explicit, so the idle timeout saw a silent process. `--progress` now precedes `--progress-template`; every transfer reports progress and long downloads and live recordings run to completion.
- Application key shortcuts no longer reach dialogs, message boxes, file pickers or menus. Escape inside a dialog no longer closes the main window, and Tab inside a dialog moves between its own fields.
- Escape on Home now needs a second press within 1.5 seconds. The first press shows `Press Esc again to quit` in Home's existing message area without disturbing a running operation. Any other key cancels the pending quit.
- The second Escape is a force quit: every worker is stopped, its processes are ended, temporary and partial files are removed, and the application closes. A 10-second watchdog ends the process if a thread does not stop. Escape is still ignored while tools are being installed or updated.
- Closing the application now stops workers before it deletes temporary files, waits for each worker for up to 4 seconds, and ignores results that arrive during shutdown. Previously temporary files were deleted while the download was still writing them.
- Tool version checks are remembered while the executable is unchanged (path, size, timestamps and inode), so a launch runs 5 checks instead of 25 and a playlist no longer re-checks tools for every entry. The five checks at startup run side by side. `runtime_setup` and `profile_updates` share the same cached probe.
- Playlist entries without codec data are inspected four at a time instead of one after another. `SourceInspector` tracks every live process so Cancel reaches all of them, and an inspector timeout ends only that command instead of marking the whole inspection cancelled.
- The launch progress bar catches up to real startup progress much faster. It previously needed at least 5.8 seconds even when no work remained; it now takes about 2 seconds, still follows the real stage and never runs ahead of it.
- gallery-dl item selection now counts every file record, as gallery-dl's `--range` does, instead of only plain http(s) URLs. Galleries that mix `ytdl:` or `text:` entries no longer select the wrong file.
- Removed the unused `SegmentedDownloader` (about 300 lines). `acceleration.py` keeps only `ACCELERATION_LEVELS`, which feeds yt-dlp's `--concurrent-fragments`. Merged duplicated progress and stage-name code in `downloader.py`.
- A name typed for a download is now applied once, when the finished file is published, so gallery-dl video downloads honor it like every other route.
- gallery-dl progress now reads sizes written with an uppercase `K` (for example `32.78K`), so bytes and speed show for small files.
- gallery-dl header values that arrive as `b'...'` text are decoded in the resolver, so Referer and similar headers work for ffprobe and yt-dlp.
- A damaged download history is renamed to `download-history.corrupt-<time>.json` and a new history is started, instead of being silently replaced.
- A download is classified as cancelled only when the whole message is Ghostblood's own cancel notice, and a missing tool is recognised only when its name is directly followed by "not found" or "missing". Site errors that merely contain those words keep their real category.
- If the destination or staging folder cannot be created, the download now reports a failure instead of leaving Home locked. A history write error can no longer block the screen from unlocking.
- A prepared queue is discarded after any run that was not fully successful and after 15 minutes, so a retry resolves fresh targets, headers and cookies.
- Cookies are no longer placed on yt-dlp or gallery-dl command lines. They are handed over as a private cookie file (`--cookies`) that is deleted with the item workspace. ffprobe checks of direct media still pass the header.
- Preview now selects the item the resolver chose for gallery-dl sources and its FFmpeg error no longer mentions PATH.
- Windows build: UPX compression is off, which avoids antivirus false positives on the Qt build.
- The footer text on the launch screen now stays in the version font after it reforms. Before, the label fell back to the interface font as soon as the particle effect ended and changed again when Home's own label appeared. The particle text is also rendered at the display's pixel ratio so it is sharp on scaled screens.
- Version set to v1.2.5 Alpha.

## v1.2.2 Alpha - Pass 3: dynamic target qualification and continuity

- Preserved Ghostblood's established status sequence while applying the approved wording surgically: `Tracing dynamic media` is now `Delving beyond the veil`; `Preparing download` is now `Preparing ritual`; `Summoning target` is emitted when the actual transfer begins; and `Verifying output` is now `Binding the ghostblood`. Existing probe, essence, host-signature, locating, connecting, downloading, extraction, merge, finalization, publication, and completion states remain intact.
- Dynamic observation no longer returns immediately on the first technically downloadable request. The resolver now evaluates all bounded runtime candidates, resolves each candidate through the existing direct/HLS/DASH safety boundary, and records distinct logical targets separately from executor selection.
- Added pre-download target metadata for Pass 4 selection: title, duration when determinable, thumbnail/poster when exposed, audio/video capability, dimensions/resolution, protocol, formats, request context, discovery evidence, and variant information.
- Added conservative quality-variant grouping. DOM sources from the same media element are one logical target; identical-duration targets sharing an exposed poster can also collapse as variants. Distinct targets remain separate.
- Added `ResolvedSource.target_candidates` and `requires_target_selection` as discovery data only. The existing execution item remains separate so Pass 3 cannot accidentally turn every observed request into a download. Pass 4 will consume this candidate set for one/multiple/all user selection.
- Until Pass 4 supplies that selector, the existing single-target workflow uses a compatibility primary chosen only after all dynamic candidates are qualified. Known duration outranks tiny auxiliary clips, addressing the observed 5-second-versus-18-minute failure without adding any site/player-specific production rule.
- Corrected release continuity to v1.2.2 Alpha and recorded the prior dynamic-discovery work as Pass 2.

## v1.2.2 Alpha - Pass 2: generic dynamic media discovery

- Added a source-neutral dynamic media discovery fallback for HTML players that expose media only after JavaScript executes. No player, creator, or website receives a production routing rule.
- Kept yt-dlp, gallery-dl, direct media, HLS, DASH, static media parsing, and recursive iframe resolution ahead of the new fallback. Static or handler-resolved sources do not start WebEngine.
- Added `DynamicMediaDiscoveryBroker`, which runs an off-the-record Qt WebEngine observer on the GUI thread while resolver workers wait through a bounded request. Popup creation is suppressed, media playback is muted, cache is memory-only, and observation is time/page bounded.
- Runtime-observed URLs are returned to the existing `SourceResolver` and must independently classify as direct media, HLS, or DASH before they are accepted. WebEngine discovers candidates only and never becomes a download executor.
- Preserved the executor-authority boundary from Passes 34-35. `dynamic-media` is diagnostic evidence only and was deliberately not added to `RESOLUTION_METHODS`.
- Wired the same lazy dynamic discovery callback into normal source inspection, source refresh, Download, and Preview.
- Added PyInstaller inclusion for `PySide6.QtWebEngineCore` and documented the architecture in `docs/PASS2_DYNAMIC_MEDIA_DISCOVERY.md`.
- Added deterministic regression coverage for runtime-generated HLS discovery, referer preservation, static-source bypass, bounded non-media failure, and absence of source-specific production rules. Focused media/routing regression: 118 tests passed. Source validation passed.
- Native Qt WebEngine execution and the real third-party acceptance URL still require Windows runtime validation; this source pass does not claim live acceptance.

## v1.2.1 Alpha - Pass 38: final Explorer acceptance and cleanup

- Froze the Pass 37 opaque owned-viewport architecture as the only production Windows Explorer path. No Explorer bridge/host redesign was introduced.
- Replaced stale Pass 32/37 Explorer validation report aliases with the canonical `windows-native-validation\pass38-final-explorer-acceptance.json` report plus the stable `native-explorer-browser.json` feature alias.
- Hardened native acceptance so moving the actual frameless/translucent `GhostbloodWindow` must move the opaque viewport without recreating either the viewport or Course Builder Shell host.
- Added static cleanup guards rejecting the superseded raw `CreateWindowExW`, `WA_DontCreateNativeAncestors`, `QWindow/createWindowContainer`, and `GHOSTBLOOD_EXPLORER_HOST_MODE` production paths.
- Removed pass-number-specific assumptions from active Explorer test names/comments while retaining historical documentation for auditability.
- Added `docs/PASS38_FINAL_EXPLORER_ACCEPTANCE.md` as the canonical description and Windows acceptance checklist for the final browser architecture.

## v1.2.1 Alpha - Pass 37: opaque Explorer viewport production integration

- Promoted the Pass 36 Windows-proven opaque owned Explorer viewport from A/B diagnostic to the only production Windows Explorer hosting path.
- Removed the `GHOSTBLOOD_EXPLORER_HOST_MODE` switch and the old direct-child path into Ghostblood's translucent top-level composition tree.
- Kept the LMS Course Builder `WindowsExplorerBrowserHost` and COM bridge unchanged; Ghostblood adaptation remains outside those known-good components.
- The function-bar browser placeholder remains a normal Qt widget and is the authoritative geometry source for the opaque frameless `Qt.Tool` viewport.
- The owned viewport follows function-bar movement, scaling, collapse/reopen, top-level movement, minimize/restore, and location-state disposal while preserving the same Explorer host instance.
- Added `WA_QuitOnClose=False` to the owned viewport so its lifecycle cannot terminate the application independently of Ghostblood.
- Removed the Pass 36 diagnostic launchers and updated Windows-native validation to require the permanent owned-viewport hierarchy and visible desktop rendering.
- Download, resolver, gallery-dl, and Audiochan workflow code is unchanged from Pass 35.

## v1.2.1 Alpha - Pass 36: opaque owned Explorer viewport A/B diagnostic

- Added a narrow Windows A/B diagnostic for the unresolved blank Explorer viewport without changing the Course Builder `WindowsExplorerBrowserHost` or COM bridge.
- The default `owned` mode places the unchanged Course Builder host inside a frameless opaque `Qt.Tool` viewport owned by `GhostbloodWindow`, moving the Shell view out of the translucent top-level child-composition tree.
- Retained the Pass 35 direct-child arrangement behind `GHOSTBLOOD_EXPLORER_HOST_MODE=direct` so the same source can compare the two composition boundaries without changing any download workflow code.
- The opaque viewport uses the existing function-bar browser rectangle only as a geometry reference; the candidate viewport is positioned in global screen coordinates and the Explorer host fills its local client rectangle.
- Native validation now checks the viewport owner HWND, the Explorer host parent HWND, and the Shell view root HWND so an apparently initialized COM object cannot be mistaken for the intended hierarchy.
- Added `run-explorer-owned-diagnostic.bat`, `run-explorer-direct-diagnostic.bat`, and `docs/PASS36_OPAQUE_EXPLORER_VIEWPORT_DIAGNOSTIC.md` for the required Windows comparison.
- Pass 36 is diagnostic only until the owned mode visibly renders Explorer on a real Windows desktop. Full lifecycle integration remains the already-approved next pass only if that result confirms the hypothesis.

## v1.2.1 Alpha - Pass 35: media workflow regression acceptance

- Added an exact Audiochan-shaped regression fixture using the original failing URL. The fixture mirrors gallery-dl's `audioFile[id]` identity contract while changing the direct media URL across refresh, and requires the stable item identity to survive that change.
- Added end-to-end resolver-to-plan assertions that audio-only capability validation remains independent of executor selection, gallery-dl remains execution authority, the durable source URL remains the transfer target, and exact one-item execution uses the current `--range` selector.
- Added worker-level command regression coverage proving the transient Audiochan media URL is not handed to gallery-dl as the source target and is not used to replace the handler-owned URL.
- Added `tools/verify_pass35_media_source.py` as a live, non-publishing source probe. With gallery-dl and ffprobe on PATH, it exercises Ghostblood's real resolver and execution-plan code against the current URL and validates gallery-dl `--simulate --range 1`.
- Added `pass35-media-regression.json` to the Windows validation gate for the deterministic resolver/identity/executor suites. The live third-party source probe remains manual so a future network or source outage cannot invalidate an otherwise healthy build.
- Reconfirmed that gallery-dl 1.32.10 remains the correct minimum product floor for this regression line because that upstream release contains the original Audiochan `created_at` and 404 fixes. No site-specific production branch was added.
- The blank Windows Explorer/function-bar issue remains intentionally untouched in this media-workflow pass.

## v1.2.1 Alpha - Pass 34: executor authority recovery

- Restored resolver-owned execution authority. A direct URL exposed by gallery-dl is no longer automatically handed to yt-dlp. gallery-dl remains the executor for gallery-dl-owned items unless a normalized descriptor explicitly proves another executor owns an independently usable target.
- Preserved the one-queue-item/one-media-item contract without the old universal yt-dlp handoff. gallery-dl direct records now carry a 1-based `handler_item_index`, and execution constrains the handler with `--range <index>` against the handler-owned source URL.
- Kept stable `item_key` identity separate from both the transient direct URL and the transient collection position. After refresh, Ghostblood reselects by `item_key` and rebuilds the current handler range, so collection reordering does not redirect the selected item.
- Added a distinct `resolved_url` to `ExecutionPlan`; `target_url` now means the URL the selected executor must actually receive. For gallery-dl this can be the recognized source page while the current direct media URL remains resolver state.
- Preserved the actual gallery-dl-recognized handler URL when gallery-dl is reached through an embedded frame, while the user's original URL remains the durable refresh/history source.
- Removed the gallery-dl segmented-direct acceleration bypass from `DownloadWorker`. That path also stepped outside gallery-dl's request/extractor context after resolution and therefore violated the same authority boundary. yt-dlp native fragment concurrency remains unchanged.
- Added regression coverage for exact gallery ranges, refresh-time collection reordering, explicit independent-target opt-in, embedded handler-source preservation, handler-profile availability, and removal of the segmented gallery bypass.
- No Audiochan-specific production rule was added. The blank Windows Explorer/function-bar issue remains intentionally untouched in this media-workflow pass.

## v1.2.1 Alpha - Pass 33: resolver identity recovery

- Restored the approved separation between durable source URL, durable media-item identity, and replaceable resolved/download URL.
- Added `ghostblood/media_identity.py` as the shared identity layer. Gallery items now prefer conservative extractor-provided IDs/hashes, including IDs inside media/file containers, instead of treating a direct CDN URL as their primary identity.
- New logical gallery identities are versioned with a `v2:` prefix. The prior signed-URL hash remains only as a fail-closed fallback when no stronger extractor identity exists.
- Source refresh can now replace the entire direct CDN host/path while retaining the same selected item when stable extractor metadata proves the item is unchanged. A changed extractor item ID still fails closed.
- Added bounded compatibility for old history records that stored the previous unversioned direct-URL key; a safe legacy match rebinds to the current v2 identity.
- Raw extractor metadata is not retained in normalized queue descriptors after identity derivation.
- Audited the direct-gallery-to-yt-dlp conversion point without changing executor selection in this pass. Pass 34 owns executor authority. No Audiochan-specific production rule was added.
- The blank Windows Explorer/function-bar issue is intentionally untouched in this media-workflow pass.

## v1.2.1 Alpha - Pass 32: Course Builder Explorer native acceptance gate

- Kept the Pass 30 Course Builder Explorer bridge and host architecture unchanged; Pass 32 does not introduce another native-host design.
- Changed visible-rendering validation to capture the actual Windows desktop pixels at the mapped browser rectangle instead of capturing the Ghostblood window surface, so the gate tests what the user physically sees when native child composition succeeds or fails.
- Strengthened native HWND validation: the Course Builder host must be a direct Win32 child of the intended top-level window, `SHELLDLL_DefView` must remain inside that host with the same Win32 root, and both HWNDs must be reported visible.
- Added production hierarchy assertions proving the native Explorer host remains outside Ghostblood's `frame` and `download_card` `QGraphicsEffect` subtrees without forcing those Qt widgets to acquire HWNDs during the test.
- Locked the transplanted Course Builder v1.2.2 Explorer bridge by SHA-256 and the host by a normalized SHA-256 that permits only the approved Ghostblood import/naming adaptation, so integration cleanup cannot silently drift the known-good implementation.
- Added `pass32-explorer-acceptance.json` as the canonical strict Windows Explorer report while retaining a compatibility copy at the older `native-explorer-browser.json` name.
- Added `docs/PASS32_COURSE_BUILDER_EXPLORER_ACCEPTANCE.md` with the exact automated and manual completion criteria.
- Native Windows runtime acceptance still requires execution on an interactive Windows desktop; source validation alone does not mark visible Explorer rendering verified.

## v1.2.1 Alpha - Pass 31: Ghostblood Explorer lifecycle integration

- Kept the Course Builder v1.2.2 Explorer COM bridge byte-for-byte unchanged and kept the Pass 30 Course Builder host unchanged. Pass 31 adapts only the surrounding Ghostblood lifecycle.
- Added ancestor-chain geometry watching so the top-level native Explorer host follows download-card recentering, scaling, layout changes, page visibility, and window-state changes even when the browser placeholder itself does not move locally.
- Added immediate plus deferred host synchronization after browser activation, function-bar layout, collapse/expand, and Home recentering.
- Made native initialization failure terminal for the active location-state instance so a failed native host cannot be recreated over the Qt fallback by later geometry events.
- Wired native Shell folder selection into the canonical `DownloadLocationPlan` and live destination preview. Back, Forward, and Up enabled states now track browser history and filesystem position.
- Treated `This PC` as a transient Shell-only location: it can be browsed for drives, Back returns to the current filesystem destination, and the virtual parsing name is never stored as the download destination.
- Bridged native path-focus and Escape handling back into Ghostblood while preserving Shift+Escape restart, without modifying the Course Builder host.
- Hardened shutdown by removing ancestor event filters and invalidating queued geometry synchronization before the native host is disposed.
- Expanded the Windows-only native regression to move an ancestor without moving the placeholder locally and to collapse/re-expand the browser while requiring the same top-level Explorer host to track the mapped viewport.
- Native Windows composition remains intentionally unclaimed in this environment; Pass 32 is the dedicated Windows acceptance and cleanup pass.

## v1.2.1 Alpha - Pass 30: Course Builder Explorer host transplant

- Retired Pass 29's `QWindow` / `QWidget.createWindowContainer()` Explorer host rather than attempting another composition adjustment.
- Ported LMS Course Builder v1.2.2's working `WindowsExplorerBrowserBridge` into `ghostblood/windows_explorer_browser.py` unchanged, including `OleInitialize`, the pane-visibility site, native `GetClientRect` sizing, Shell snapshot/selection handling, and synchronous COM cleanup.
- Ported Course Builder's `WindowsExplorerBrowserHost` into `ghostblood/windows_explorer_browser_host.py` with only Ghostblood import/naming adaptation. The host uses the same `WA_NativeWindow` QWidget architecture as Course Builder and does not use `WA_DontCreateNativeAncestors`.
- Rebuilt `WindowsShellFolderBrowser` as a normal Qt placeholder/fallback. On Windows it creates the Course Builder host as a direct child of the top-level window and maps that host over the placeholder rectangle, keeping Explorer outside Ghostblood's `download_card` and `frame` `QGraphicsEffect` subtrees.
- Preserved the lazy location-state lifecycle: no Explorer host is created during startup or the launch-to-Home handoff, and the top-level host is synchronously disposed when location selection closes.
- Kept the existing Ghostblood location-plan, metadata, filename/path preview, browser collapse, and Confirm/Cancel contracts intact.
- Replaced Pass 29 source-level architecture assertions with Pass 30 assertions for the Course Builder host, top-level parentage, and removal of `QWindow`/`createWindowContainer`.
- Native Windows composition is not claimed verified in this environment. Pass 31 will complete Ghostblood-specific navigation/geometry lifecycle integration, followed by the dedicated native Windows acceptance pass.

## v1.2.1 Alpha - Pass 29: dedicated QWindow Explorer host

- Replaced Pass 28's mixed native/non-native QWidget host with a dedicated `QWindow` embedded by `QWidget.createWindowContainer()`. `WindowsShellFolderBrowser` remains a normal QWidget and the dedicated QWindow's HWND is the only handle passed to `IExplorerBrowser.Initialize()`.
- Removed `WA_NativeWindow`, `WA_DontCreateNativeAncestors`, Qt-ancestor `GWL_STYLE` rewriting, and all assumptions that the browser QWidget itself must be Explorer's native host.
- Kept Explorer geometry local to its dedicated host and retained the lazy location-state lifecycle so no Shell host exists during startup or launch handoff.
- Kept native Explorer and the Qt fallback mutually exclusive: successful Shell initialization shows the QWindow container and hides the fallback; failure hides the native container and shows the fallback.
- Strengthened Windows-native validation around the real frameless/translucent `GhostbloodWindow`: the host HWND must equal the dedicated QWindow HWND, `SHELLDLL_DefView` must be a descendant of that host, the host must be embedded beneath the production window, and controlled navigation must visibly change the browser region.
- Removed a test-side `browser.winId()` probe that would itself force the ordinary browser QWidget native and contaminate the architecture under test.
- Preserved Passes 24-27 unchanged: canonical location workflow, canonical download-location plan, dependency compatibility/repair, and failure-path acceptance.
- Native Windows rendering still requires execution of the strict Windows gate before this pass can be called runtime-verified.

## v1.2.1 Alpha - Pass 28: Qt-owned native Explorer viewport and visible-rendering gate

- Replaced the Pass 21 raw `CreateWindowExW` Explorer overlay with one Qt-owned native `WindowsShellFolderBrowser` HWND. The lazy browser still does not exist during startup or launch handoff.
- `WA_DontCreateNativeAncestors` is applied before `WA_NativeWindow`, so the Explorer viewport receives its own HWND without intentionally promoting `download_card` or the surrounding function-bar hierarchy.
- `IExplorerBrowser` now initializes directly against `WindowsShellFolderBrowser.winId()` and uses only local client coordinates. The raw top-level coordinate mapping, device-pixel overlay positioning, `SetWindowPos`, `ShowWindow`, and `DestroyWindow` ownership path is removed.
- Applied `WS_CLIPCHILDREN` to the Qt-owned Explorer host and its actual Win32 parent, with `WS_CLIPSIBLINGS` on the host, so the Shell child view and the translucent Ghostblood ancestor do not paint over one another. Qt remains the sole owner of host visibility, movement, resize, and destruction.
- Replaced the native workflow acceptance harness with a real `GhostbloodWindow` using the production frameless and translucent composition. The final network-launch boundary alone is intercepted.
- Added a Windows-only visible-rendering assertion that captures the actual browser region before and after navigation between a populated folder and an empty folder. A valid COM object, HWND, and `IFolderView2` no longer count as success when the viewport pixels remain unchanged.
- Preserved the Pass 20 lazy lifecycle, Pass 22 `SetRect` ABI fix and Explorer chrome, Pass 23 metadata/path behavior, Pass 24 canonical location workflow, Pass 25 location plan, and Pass 26 dependency contract.
- Native Windows rendering still requires execution of the strict Windows gate before this pass can be called runtime-verified.

## v1.2.1 Alpha - Pass 27: workflow/runtime failure-path acceptance gate

- Added a strict Windows-native regression that enters download setup through `DownloadWorkflowMixin._continue_queue_setup()` instead of directly opening the location widget, then requires the real `IExplorerBrowser` host, edits artist/filename state, confirms the location plan, and verifies the controller receives that exact plan.
- Added Initial Setup regression coverage proving an installed-but-incompatible gallery-dl is selectively repaired rather than accepted, ignored, or forcing unrelated compatible profiles to reinstall.
- Added `pass27-workflow-runtime.json` to the Windows-native build gate so the canonical location workflow, dependency contract, and Initial Setup repair tests run with strict no-skip/no-failure enforcement before packaging.
- Added a focused Pass 27 Windows acceptance checklist for the original Audiochan `KeyError: 'created_at'` failure and the missing Explorer/location-state regression.
- Reconciled the older Pass 19 Explorer checklist with the current Pass 23-25 UI contract: artist and filename fields are always present as one collapsible set, and missing-artist status lives inside the artist field rather than in the navigation row.
- No site-specific Audiochan branch, `created_at` exception handler, alternate download path, or production downloader workaround was added.

## v1.2.1 Alpha - Pass 26: dependency compatibility contract

- Added `ghostblood/dependency_contract.py` as the single compatibility manifest for yt-dlp, gallery-dl, Deno, FFmpeg, and FFprobe.
- Set this build's accepted floors to gallery-dl 1.32.10, yt-dlp 2026.08.19, and Deno 2.3.0. FFmpeg and FFprobe remain probe-gated without a numeric floor.
- Changed sandbox readiness from executable-exists/runs to executable-satisfies-current-contract. `sandbox_ready_which()` is now the execution lookup used by Download, Preview, source resolution, private Deno routing, and private FFmpeg routing.
- Initial Setup now treats an installed but below-floor handler or runtime tool as incomplete and repairs it before the application can expose it as ready. Setup state schema 2 records incompatible handlers and runtime tools separately from the broader missing/repair sets.
- Profile and runtime installers validate staged binaries against the central contract before mutation, validate the active binary again after activation, and only preserve compatible preexisting binaries as Last Known Good.
- Interrupted-update recovery now rejects `.previous` and Last Known Good executables that are runnable but incompatible with the current Ghostblood build.
- The manual profile updater uses the same compatibility state, so a below-floor installed profile cannot be marked Current merely because its channel/version metadata exists.
- Added dependency-contract, Initial Setup repair, execution-boundary, and static architecture regression coverage. No website-specific error interception or extractor branch was added.

## v1.2.1 Alpha - Pass 25: canonical download-location plan

- Added one immutable `DownloadLocationPlan` as the authoritative pre-download location state for source identity, media mode, resolved metadata, artist, filename, destination directory, and output-path preview.
- Browser navigation, artist edits, filename edits, and the red-filename path preview now update or render from that same plan instead of maintaining independent controller/UI values.
- Home now emits one location-plan object on Confirm. The controller validates the plan against the pending source, media mode, and queue size before allowing queue launch.
- Removed the obsolete `_pending_unknown_artist_items()` branch helper. Missing-artist state is derived directly from resolved metadata in the location plan.
- Shared Windows-safe output-component normalization between path preview and controller naming logic so preview and execution cannot disagree on invalid or reserved path components.
- Multi-item plans now structurally prohibit one shared filename while still permitting one common artist override.
- Added focused plan tests and updated architecture/regression tests for the single-object location contract.
- Native Explorer hosting and runtime dependency/version management are unchanged in this pass.

## v1.2.1 Alpha - Pass 24: canonical download-location workflow

- Removed the normal-download bypass that launched directly into the configured/default destination when `downloads/ask_each_time` was false.
- Every normal download now enters the download-location function-bar state after quality selection, regardless of whether artist metadata is known. The configured default folder only seeds that state.
- Removed the obsolete `Confirm Download Folder` runtime preference and replaced its General-page row with `Default Download Folder`, preserving the existing folder-selection control without exposing a switch that could imply the location stage is optional.
- Added regression coverage that rejects any reintroduction of `downloads/ask_each_time` into the runtime path and verifies `_download_quality_selected()` cannot directly create a destination or complete setup.
- Native Explorer hosting, metadata/path synchronization, execution planning, downloader behavior, dependency management, and gallery-dl version handling are unchanged in this pass.

## v1.2.1 Alpha - Pass 23: live destination metadata and canonical action order

- Artist and filename controls are now always available in the download-location function-bar state and collapse together through a dedicated disclosure control.
- When artist metadata is available, the artist field is prefilled. When it is unavailable, the artist field shows `Artist information not found (optional)` inside the field instead of using a separate warning label.
- The rename field is prefilled with the current single-item filename/title. Multi-item location selection keeps the field visible but disables per-file rename rather than applying one name to every item.
- Artist and filename edits update the destination path preview immediately. The artist becomes the preview subfolder and the filename remains the red final path component.
- Confirm only creates artist/filename overrides when the user changes the detected/default values, preserving the existing downloader naming behavior when prefilled values are left untouched.
- Quality selection now follows the canonical action order: Cancel on the left, Confirm as the rightmost action.
- Native Explorer hosting, launch isolation, resolver/source normalization, execution planning, staging, verification, publication, and history behavior are unchanged.

## v1.2.1 Alpha - Pass 22: Explorer viewport and destination-path foundation

- Corrected the native Explorer viewport resize ABI: `IExplorerBrowser::SetRect` now receives its `RECT` by value as required instead of through the malformed pointer signature used in Pass 21.
- Corrected the Shell folder view mode constant to the Windows `FVM_DETAILS` value (`4`) and require the native Windows gate to observe an actual current Shell view, not merely a successfully created host HWND.
- Replaced Home / Up / Roots stone buttons in the download-location function bar with the approved compact Explorer-style Back, Forward, Locations, and Up navigation glyphs. Home and This PC remain available from the Locations control.
- Moved the compact navigation strip onto the same row as Ghostblood's existing path field and expanded/recentered the location function bar horizontally so the path field is not sacrificed to fit the new controls.
- Added a destination-path field foundation that previews the single-item filename as part of the full save path and paints the filename component in reliquary red while retaining the existing editable folder-path behavior.
- The location controller now supplies the single-item current filename/title for path preview even when artist metadata is already known. Artist/rename field population, live synchronization, and grouped collapse remain the next implementation pass.
- Launch, resolver, source normalization, execution planning, staging, verification, publication, and history behavior are unchanged.

## v1.2.1 Alpha - Pass 20: launch-safe Explorer lifecycle correction

- Corrected the Pass 17 regression where Home constructed a native-capable Explorer child beneath `download_card` before the launch handoff. The launch screen and launch animation code are unchanged.
- `DownloadLocationBar` now starts with no `WindowsShellFolderBrowser` instance. The Explorer host is created only after the location-selection function-bar state has been laid out and shown.
- The Explorer host is released again when Confirm or Cancel closes the location state, keeping the ordinary Home function bar Qt-only outside that workflow.
- `WindowsShellFolderBrowser` now sets `WA_DontCreateNativeAncestors` and acquires `WA_NativeWindow` only immediately before native `IExplorerBrowser` initialization, preventing its HWND from promoting the surrounding function-bar hierarchy.
- Added a required Windows integration test that exercises Home's launch-to-function-bar expansion with no Explorer host present, then opens the location state, requires native Explorer to initialize, and verifies the host is released afterward.
- Resolver, downloader, queue, staging, output verification, publication, history, `launch.py`, `app.py`, and `window.py` are unchanged.

## v1.2.1 Alpha - Pass 19: native Explorer validation hardening

- Added a strict Windows-only IExplorerBrowser runtime test to the native release gate. A Qt fallback no longer counts as successful Windows Explorer validation.
- Added native Shell initialization diagnostics for COM creation, browser initialization/options/events, and navigation failures.
- Made failed SetOptions, Advise, and initial navigation reject the native host instead of leaving a partially functional Explorer surface active.
- Added a dedicated Pass 19 native Explorer acceptance checklist. No approved Pass 18 browser layout or media workflow behavior was redesigned in this pass.

## v1.2.1 Alpha - Pass 18 function-bar browser UI integration

- Kept Pass 17's native Windows IExplorerBrowser host and integrated the approved browser-visible and browser-hidden states into the same Home function bar.
- Removed the redundant current-folder label from the navigation row. That space is now blank when artist metadata is known and shows `Artist information not found` only when the artist-identification state is triggered.
- Improved Home, Up, and Roots as larger Ghostblood navigation controls with dedicated browser glyphs while preserving their existing navigation behavior.
- Added `Hide folder browser` / `Browse folders` states. The visible state uses an upward caret to collapse the browser; the hidden state uses a downward caret to reveal it.
- Collapsing the browser hides only the native Shell view, preserves the path and optional artist/rename fields, and shrinks/recenters the same function bar. Reopening the browser restores the expanded centered state.
- Added roomier, code-aligned padding around the path, navigation, metadata, browser, and footer controls without changing the native Explorer content itself.
- Confirm and Cancel behavior, folder/artist/filename data flow, resolver, downloader, staging, verification, publication, and history are unchanged.

## v1.2.1 Alpha - Pass 17 function-bar Windows Shell browser architecture

- Replaced Home's radio-derived download-location picker with a true function-bar state. The canonical `download_card` now enlarges and owns the folder-selection controls instead of hiding while a separate panel grows from the media radio node.
- Added a Windows-only `IExplorerBrowser` host parented directly into the function bar. The Windows product path therefore uses the native Explorer Shell view inside Ghostblood rather than opening a system dialog or reconstructing the file list.
- Enabled native Explorer frames, including the Navigation pane, while removing the Shell border so the browser remains contained by Ghostblood's function-bar frame.
- Preserved folder selection, Home/Up/Roots navigation, artist override, optional rename, Confirm, and Cancel data flow. Confirm can use the single folder selected in the native Shell view, or the current browsed folder when nothing is selected.
- The old `FolderPickerExtender` remains only for the separate Preferences default-folder picker and other non-Home reuse. Home no longer instantiates it.
- A QFileSystemModel fallback remains available only for non-Windows development environments or native Shell initialization failure.
- Folder selection no longer participates in the radio-indicator mirrored-centering contract.
- This pass is architecture-only. Approved browser padding, artist-message placement, improved navigation controls, and visible/hidden browser presentation remain Pass 18 UI integration work.

## v1.2.1 Alpha - Pass 16 quality-tab centering and target wording

- Changed the unknown-type capability message to `Target found, type unknown.`
- When the integrated quality options tab opens, the entire function bar shifts downward so the combined tab + function-bar composition is vertically centered as one unit.
- The visible quality tab remains 146 logical pixels tall; the centered open state therefore offsets the function bar by exactly 73 logical pixels at 100% scale, scaling with the UI.
- Closing the quality tab immediately restores the function bar to its ordinary centered position.
- The approved tab width, 488-logical-pixel path alignment, selection highlight, layering, and all other quality controls remain unchanged.
- No resolver, downloader, staging, execution-plan, history, or URL-attempt behavior changed in this pass.

## v1.2.1 Alpha - Pass 15 integrated quality tab

- Replaced the native QComboBox popup with an in-window quality options tab that rises behind the full top section of the existing function bar.
- The options tab and selected-quality field both use the canonical Home path geometry; `PATH_BAR_WIDTH` is exactly 488 logical pixels.
- Runtime positioning derives the tab's actual rendered width and horizontal edges directly from the selected field, preventing scale-rounding drift.
- The selected field remains inside the function bar while the options tab extends upward behind it, preserving the full dark top section as the visual separator.
- The approved restrained rose selection highlight is retained, and the path-field arrow flips upward while the tab is open.
- No resolver, downloader, staging, execution-plan, history, or URL-attempt behavior changed in this pass.

## v1.2.1 Alpha - Pass 14 quality-field morph and URL attempt history

- Quality selection now reforms the URL/path field itself into the quality selector. The separate lower-row selector/label arrangement is removed.
- `Choose download quality` is rendered through the canonical radio-indicator message surface with the same typography and mirrored centering contract as other radio-derived status messages.
- Confirm and Cancel remain inside the existing function bar, while the stone shell stays fixed and centered.
- Fixed the quality-step interaction lock by no longer making the parent function bar transparent to mouse events while its child selector/buttons are active.
- Added URL attempt-history navigation beside the path field: lower-half-X Up above the existing plus, upper-half-X Down below it, with symmetric spacing and matching glyph treatment.
- URL history records only URLs present when Download/Record is actually invoked. Typing, editing, pasting, deleting, or using the plus control alone does not add history.
- Up walks backward through attempted URLs; Down walks forward to the present blank path field. History controls are disabled during progress/setup states.
- Resolver, gallery-dl handler fallback, execution planning, staging, verification, publication, and download history are unchanged.

## v1.2.1 Alpha - Pass 13 function-bar state correction

- The Home primary action now keeps one bold action typography across Download, Continue, Cancel, Stop, Record, and Preview states. Continue no longer loses the established button weight.
- The shared download-validation refresh now explicitly excludes active or transitioning quality-selection states from Audio/Video visibility. A validation refresh can no longer resurrect the media radio controls over the quality selector.
- Quality selection remains a morph of the existing centered function bar: URL above, quality label/selector plus Confirm/Cancel below, with no second function bar.
- Resolver, handler-backed gallery execution, staging, output verification, publication, and history behavior are unchanged.

## v1.2.1 Alpha - Pass 12 handler-authority recovery and source-state polish

- Source-resolution and terminal Target not found states now keep the entered URL visibly in the existing function bar. The blank progress track is reserved for transfer-stage progress.
- The locked Target not found action remains Cancel and now uses the same cancel-state button styling as active source probing.
- gallery-dl pre-enumeration is no longer treated as stronger evidence than the handler itself. If --resolve-json cannot expose a direct URL but gallery-dl can successfully --simulate the source, Ghostblood preserves one handler-backed source using the original URL.
- The Pass 10/11 --dump-json item-count gate is removed. Direct gallery records still use exact per-item planning; opaque handler-backed execution is contained by private staging and final ffprobe verification.
- Handler-backed gallery video no longer selects an arbitrary newest output. Shared staging reconciliation must find exactly one plausible final media file. Handler-backed Audio likewise refuses multiple downloaded media files instead of choosing the largest.
- Output contracts, quality planning, private staging, publication, and history remain unchanged.

## v1.2.1 Alpha - Pass 11 gallery resolver repair

- Resolver subprocesses can now preserve stdout and stderr separately. gallery-dl JSON is parsed only from structured stdout; warnings and diagnostics no longer contaminate the JSON parser.
- Removed Pass 10's synthetic `--print __GHOSTBLOOD_MEDIA_ITEM__` probe.
- Opaque single-item detection now uses gallery-dl `--dump-json` with JSON Lines output and a bounded `--range 1-2`, then counts real file-message records.
- Exactly one opaque item may build the existing handler-backed gallery-dl execution plan. Two items remain ambiguous and fail closed. Direct gallery items continue to use exact per-item targets.
- The terminal `Target not found.` radio-status state now labels the primary action `Cancel` instead of `Okay`; Cancel restores the normal function bar and preserves the entered URL.
- Output contracts, private staging, final ffprobe verification, publication, and history remain unchanged.

## v1.2.1 Alpha - Pass 10 handler-backed source fallback and inline target failure

- Source-resolution and pre-setup planning failures no longer open the Download Plan Unavailable or Nothing to Download popup path. The existing radio-status display locks on Target not found. and the primary button becomes Okay until the user acknowledges it.
- Clicking Okay returns the same function bar to its normal Audio/Video plus Download state and preserves the entered URL.
- Opaque gallery-dl sources are no longer rejected solely because they do not expose a direct intermediary media URL. Ghostblood now performs a bounded no-download enumeration probe for at most two prepared files.
- Exactly one enumerated opaque item becomes an explicit handler-backed queue item and executes through the original gallery-dl handler against the original source URL.
- Two or more opaque items remain ambiguous and fail closed rather than allowing the handler to download an unplanned collection. Direct gallery items continue to use the existing exact-item yt-dlp execution plan and stable item identity.
- Handler-backed refresh/redownload re-resolves the original source and must still return exactly one safe item. Output-contract verification, private staging, publication, and produced-output history remain mandatory and unchanged.

## v1.2.1 Alpha - Pass 9 function-bar quality morph

- Quality confirmation no longer creates a second dark decision bar beneath Home.
- The quality label, selector, Confirm, and Cancel controls now live inside the existing function bar and replace the Audio/Video controls plus Download button for that setup state.
- The URL field remains in place while the lower row reforms.
- The function-bar shell is not moved or resized by the quality step; only the embedded lower-row controls animate.
- Cancelling or completing the quality step reforms the same lower row back to its normal controls before the workflow continues.
- Folder selection remains a separate later workflow stage; downloader, resolver, capability, staging, verification, and publication behavior are unchanged.

## v1.2.1 Alpha - Pass 8 inline capability state

- Media-capability uncertainty no longer opens the separate radio-extender confirmation panel. The decision remains inside the same progress/radio message display used by Probing beyond the veil, Tracing essence resonance, and Host signature confirmed.
- When source resolution succeeds but neither audio nor video can be identified, the exact status is: Source confirmed, type unknown.
- While a capability decision is waiting, the existing Download button becomes Continue. Pressing Continue resumes the normal quality/location flow; final ffprobe verification remains mandatory.
- Partial capability warnings use the same inline status surface and no longer duplicate Continue? inside the message because the primary button carries that action.
- Confirmed requested-type absence is displayed in the same progress/radio status area as a terminal notice instead of opening a capability panel.
- Normal downloads and history redownloads use the same inline capability gate. Obsolete radio-confirm callback/extender plumbing introduced for Pass 7 was removed.
- The resolver, execution-plan, staging, verification, publication, and history architecture are otherwise unchanged.

## v1.2.1 Alpha - Pass 7 radio-status integration

- Source-resolution status is now user-facing fiction rather than backend profile disclosure: Probing beyond the veil, Tracing essence resonance, then Host signature confirmed.
- Internal yt-dlp and gallery-dl profile names remain backend resolver information and are no longer emitted through resolver progress status.
- Audio/video capability uncertainty and confirmed absence now use the canonical radio-indicator extender instead of modal QMessageBox capability dialogs.
- Capability wording is concise and explicit: Audio signature, Video signature, or Audio and video signatures, with Continue/Cancel only when the workflow can legally attempt the source.
- Confirmed Video with absent or unconfirmed Audio now warns before quality/location setup so silent-video downloads require explicit consent.
- Confirmed absence of the requested output type remains terminal; unknown capability remains an explicit conditional attempt and final ffprobe verification is unchanged.
- The final Host signature confirmed status is held briefly before quality/location setup so the three-stage progression is visible rather than immediately overwritten.

## v1.2.1 Alpha - Pass 6 validation gate hardening

- Windows release ZIP naming now comes from ghostblood.version.RELEASE_SLUG instead of the stale hard-coded v1.1.0 filename.
- Added a strict unittest runner that fails required validation when any selected suite errors, fails, is skipped, is expected-failed, or runs zero tests; optional JSON reports preserve the reason.
- BUILD_AND_TEST_WINDOWS.bat now requires developer-only yt-dlp, gallery-dl, Deno, FFmpeg, and FFprobe fixtures on PATH, then runs GUI/profile regression and local-media end-to-end regression in isolated strict processes before the complete suite.
- Added the Pass 6 native acceptance checklist covering fresh setup/sandbox behavior, media capability contracts, per-item execution plans and refresh identity, staging/publication, progress, cancellation, live stopping, history, playback, and representative real-site failures.
- This hardening prepares the native validation gate but does not claim that Windows acceptance has been performed in the current non-Windows environment.

## v1.2.1 Alpha - Pass 5: workflow integration and produced-output history

- Final ffprobe verification now returns a sanitized produced-media description as well as the pass/fail decision, so Ghostblood records what was actually created without persisting staging paths, signed URLs, cookies, or headers.
- History explicitly stores requested output and produced output separately. Completed records retain verified media type, container/extension, codecs, dimensions, duration/bitrate when available, and recorded file size. Failed contract checks can retain the produced-media evidence that explains the mismatch.
- The Downloads history UI marks newly verified completions as Verified and exposes requested-versus-produced details through the existing compact rows. Recorded size remains visible from verification metadata even if the file is later moved or removed.
- Gracefully stopped live recordings are distinguished from cancellation. A successfully finalized stopped recording remains a verified completion and history records that the live stop was user-requested.
- Progress now has one worker-wide completion rule: handler transfer and post-processing stages cannot publish 100 percent. Only the final Completed event after verification and publication may report 100 percent.
- Queue history preserves each item origin (download, grouped item, gallery item, or live) instead of collapsing every non-live item to a generic queue label. Queue failures that occur before a worker starts, including destination and execution-plan failures, are now recorded in failed history; unstarted queue cancellations retain item title/profile context.
- Pass 5 completes the five coding passes of the workflow redesign. Native Windows validation, real remote-site acceptance downloads, manual playback, and live-source validation remain the separate validation pass.

## v1.2.1 Alpha - Pass 4: isolated staging and verified publication

- Every DownloadWorker now creates one private per-item staging workspace under Ghostblood application data when running with the normal ProfileStore.
- Downloader and post-processing outputs stay inside that workspace until one exact final media file has been identified and verified against the Pass 1 output contract.
- yt-dlp after-move output records are authoritative. Handlers without an exact final-path report may use the private workspace fallback only when exactly one plausible media file exists; ambiguous workspaces fail closed.
- Final verification happens before publication. Only a verified file is moved into the user destination and returned as a successful output path.
- Publication preserves the staged relative folder layout, avoids overwriting existing files, and uses a temporary destination-side handoff only when a cross-filesystem move requires it.
- Cancellation cleanup now removes only the private staging workspace. It no longer scans the user destination and guesses which newly created files are safe to delete.
- Failed verification and failed publication do not leave stale staging paths in worker results. Rejected or incomplete staged artifacts are removed with the workspace.
- Live recordings use the same staging boundary and are published only after graceful stop/finalization and stream verification. Native live-source validation remains deferred to the Windows validation pass.
- UI/history integration and complete multi-handler acceptance coverage remain Pass 5.

## v1.2.1 Alpha - Pass 3: execution planning and per-item queues

- Added one immutable execution plan shared by normal downloads, queue items, redownloads, and stale-source refresh.
- Every normalized media descriptor now becomes its own queue item. Multi-file gallery sources no longer execute as one opaque collection download.
- gallery-dl is used to discover gallery structure and direct media targets; each selected gallery item is executed individually through yt-dlp against only that target.
- Gallery items receive stable hashed identities that ignore recognized expiring signature parameters. Refresh must rediscover exactly the same item or fail closed instead of switching files.
- Mode, quality, selector/sort policy, processing steps, destination, request context, live state, and naming overrides are preserved in the execution plan.
- Prepared queues retain item identity and available formats. Quick and Custom Redownload preserve the item key and re-resolve the original source before rebuilding the same item plan.
- Worker refresh rebuilds the plan from fresh source data while preserving the original output contract. History uses the worker's refreshed request and stores the stable item identity without persisting signed direct URLs or request headers.
- Quality remains a preference, not an exact output guarantee. Mandatory Pass 1 final stream verification remains unchanged.
- Isolated per-item staging and removal of destination-wide final-file reconciliation remain Pass 4.

## v1.2.1 Alpha — Pass 2: normalized source capabilities

- Every successful resolver result now passes one shared capability normalization stage, including direct, HLS, DASH, embedded, yt-dlp and gallery-dl sources.
- Preserves per-item URLs, format/codec information, capability state and evidence. Gallery JSON no longer discards resolved URLs.
- Unknown capabilities trigger bounded stream/metadata inspection with request context; inconclusive inspection remains unknown rather than becoming permission to claim compatibility.
- Known mismatches stop before setup; unknown source types require explicit GUI consent to attempt a download subject to mandatory final verification.
- Redownload, prepared queues and worker refresh carry the same capability state. Prepared queue caching now preserves its complete records.
- Static image containers and attached artwork do not establish video capability.
- Execution planning and per-file queue expansion remain Pass 3; staging remains Pass 4.

## v1.2.1 Alpha — Pass 1: output contract

- Mandatory ffprobe stream verification after output reconciliation for every handler.
- Audio requires readable audio and excludes moving video; attached cover art is allowed.
- Video requires readable video; sound is optional. Quality remains a preference and container remains source-dependent.
- Unverified outputs cannot reach successful UI completion, even with optional file validation disabled.
- History records verification status and the requested contract.
- Verification inspects stream metadata, not full-file decoding. Rejected files remain on disk pending isolated staging in Pass 4.
- Resolver capability normalization, planning, and queue consolidation remain future passes.

## v1.1.1 Alpha

### Update 52, Continuous Flavor Ellipsis Cadence

- Kept the mirrored launch-button ellipsis animation on one uninterrupted 525 ms cadence across all three flavor-text changes.
- Changing from `Invoking the Covenant` to `Exalting the Sacrifice` to `Consecrating the Ghostblood` now swaps only the phrase; it no longer resets `_dot_count` to zero or restarts the visible dot cycle.
- Readiness still intentionally stops and clears the ellipsis when the button becomes `UNSEAL THE RELIQUARY`.
- Left the Update 51 footer disintegration/reformation choreography unchanged for now.
- Added regression coverage preventing flavor changes from resetting the ellipsis state.

## v1.1.1 Alpha

### Update 51, Immediate Footer Disintegration Handoff

- Moved the footer morph start to the exact `UNSEAL THE RELIQUARY` activation boundary, before Home chrome is revealed or Qt is allowed to paint the underlying Home page.
- Explicitly hides Home's real `BottomVersionLabel` throughout launch ownership so `v1.1.1 alpha` cannot appear beneath `unseal. retrieve. preserve.` before or during disintegration.
- Reworked the particle timing into two strict phases: the launch inscription disintegrates first, reaches a fully broken state, and only then does the version information begin reforming. The old overlapping source/target interval is removed.
- Replaced the former `InOutCubic` morph clock with linear animation timing so destruction starts on the first animation tick instead of visually holding the source text intact for roughly a quarter-second.
- Reduced fragment size and increased fragment travel to read as text disintegration rather than large rectangular mosaic tiles.
- Reveals the live Home version only on the completed handoff frame, directly beneath an already-complete identical launch version, then removes the launch overlay.
- Added regression coverage for click-boundary ordering, strict destruction/reformation phase ordering, Home-version suppression, and exact handoff reveal ordering.
- Current source regression discovers 152 tests: 149 pass and 3 PySide6-dependent modules are skipped in this environment.

## v1.1.1 Alpha

### Update 50, Shift+Escape Restart Rekey

- Rekeyed Ghostblood's immediate restart command from Ctrl+R to Shift+Escape. Shift+Escape now calls the existing restart path directly from the global event filter with no confirmation step.
- Removed Ctrl+R entirely as a Ghostblood application shortcut. Production `ghostblood/window.py` no longer contains a `Key_R` restart binding.
- Preserved the rest of the keyboard contract: plain Escape from Home quits immediately, plain Escape from non-Home destinations returns directly Home, and Ctrl+X remains unreserved.
- Updated regression and release documentation. The deferred restart animation on the tertiary task list now targets the Shift+Escape restart flow.

## v1.1.1 Alpha

### Update 49, Direct Home Escape and Ctrl+X Removal

- Changed Escape from Home to invoke the normal quit path immediately when no application status/notice extender is active. The close-confirmation extender is no longer opened by Home Escape.
- Removed Ghostblood's Ctrl+X application shortcut from `GhostbloodWindow.eventFilter()`. Ctrl+X is no longer reserved by the application, so focused native text controls can use their standard cut behavior.
- Kept Ctrl+R as the immediate application restart shortcut with no confirmation.
- Updated keyboard regression coverage and release/architecture documentation for the simplified contract. The deferred quit animation now applies to the direct Home-Escape quit flow rather than to a Ctrl+X command.

## v1.1.1 Alpha

### Update 48, Progress Clipping, Immediate Shortcuts, and Footer Reformation

- Clipped the Home-style pale URL/path filter to the measured outer capsule of the launch progress frame. The filter remains the bottom-most progress layer, but it can no longer extend beyond the ornamental frame as a larger pale halo. The frame itself remains the only visible progress border.
- Changed Ctrl+R to invoke the existing restart path immediately without an application confirmation extender. The close behavior described in this historical pass was superseded by Update 49.
- Replaced the staged word-substitution footer handoff with a continuous glyph-fragment transition. `unseal. retrieve. preserve.` disintegrates into small staggered fragments while `v1.1.1 alpha` begins reforming in the same exact Home footer rectangle before the source is fully gone, preventing the awkward intermediate hybrid strings and blank/blink frames.
- Deferred three motion-polish items to the tertiary task list: dedicated quit animation, dedicated restart animation, and an animation for the `UNSEAL THE RELIQUARY` text/button state. These animations are not part of Update 48.
- Updated regression coverage for filter clipping, footer disintegration/reformation, and immediate restart routing.

## v1.1.1 Alpha

### Update 47, Footer Morph and Progress Filter

- Kept `unseal. retrieve. preserve.` continuously visible during launch retraction and transformed it in place into the live `v1.1.1 alpha` footer information at the exact shared Home footer rectangle. The launch footer is reparented out of the collapsing launch shell, never receives the shell fade, and is replaced by the identical Home version text at the same pixels during handoff.
- Added a staged text morph for the launch footer so the inscription changes into the version information without a blank frame, blink, or opacity fade.
- Added Home's pale URL/path-field filter as the bottom-most visual layer beneath the launch progress artwork. The filter uses the same top/bottom RGBA values and Reliquary red border as `QLineEdit#UrlBar`, then the empty track, fill, and ornamental frame are composited above it.
- Added regression coverage for continuous footer handoff and progress-filter layer order.

## v1.1.1 Alpha

### Update 46, Launch Footer, Ellipsis, and Button Rendering

- Moved `unseal. retrieve. preserve.` to the exact live Home footer rectangle used by `v1.1.1 alpha`. The launch layout now maps the actual Home `BottomVersionLabel` geometry at runtime instead of approximating the location with a launch-only Y coordinate.
- Preserved the launch tagline as small caps while giving it the same footer anchoring and available rectangle as the main-GUI version information.
- Mirrored the animated flavor-text ellipsis on the left side of the fixed centered phrase. Both dot groups grow outward symmetrically without changing the flavor text's center.
- Removed raster scaling from the visible launch-button surface. The simple locked red capsule and its concentric border rings are now drawn as antialiased native geometry at the live device resolution, eliminating the stair-stepped edge caused by the cleaned PNG's four-level alpha mask.
- Kept hover/pressed feedback clipped to the same native capsule path, preserving the rounded hover treatment without a rectangular artifact.

## v1.1.1 Alpha

### Update 45, Single-Window Launch and Fidelity Corrections

- Re-embedded the normal launch surface as a child of the already-live `GhostbloodWindow` instead of a second top-level transparent window. The Home `BodySurface` and all launch content now occupy one native application window, eliminating the second Windows taskbar thumbnail/application instance while retaining the same live-background handoff architecture.
- Updated launch dragging for the child-overlay architecture so dragging the launch surface moves the host window rather than moving the overlay away from its parent coordinates.
- Added `subtitle_mask_v4.png`, removing the extracted central-staff contamination above/through the RELIQUARY Q while preserving the actual Q letterform and tail.
- Replaced the rectangular launch-button hover fill with an alpha-clipped tint derived from the button artwork, so hover/pressed feedback follows the rounded button silhouette with no surrounding rectangle.
- Moved `unseal. retrieve. preserve.` out of the Home-footer position and back into the launch composition above the progress bar, with Reliquary small-caps typography. The progress bar and launch button move down together to preserve clear spacing.

## v1.1.1 Alpha

### Update 44, Launch Overlay Coordinate Restoration

- Replaced the broken child-widget launch embedding with a transparent top-level launch overlay aligned exactly to the already-visible main window. This restores the launch screen's stable 720x450 logical coordinate system while keeping the real Home `BodySurface` as the only visible background instance.
- Launch no longer inherits `BodySurface` child coordinates, which caused GHOSTBLOOD/RELIQUARY to clip and drift while the button remained centered.
- Startup now keeps launch as the active top-level window after it is shown, preventing the underlying main window from being raised above the transparent launch controls.
- Dragging the launch surface moves both the transparent launch window and the underlying main window together so the shared live background cannot become misaligned.
- The launch-to-Audio handoff continues to convert the live global Audio-radio target into launch-window coordinates before the temporary launch indicator moves into place.

### Update 43, Launch Overlay Coordinate Recovery

- Corrected the Update 42 launch-layout regression by parenting the launch overlay directly to the live Home `BodySurface` instead of the outer `GhostbloodWindow.frame`. The launch controls and the background now occupy the same coordinate surface.
- Added an explicit post-show `sync_to_host()` pass so the launch overlay adopts the native, finalized Home body rectangle before it becomes visible.
- Preserved the single-background architecture: the real Home `BodySurface` remains the only background instance from startup through the launch-to-Home handoff.
- Rebuilt the GHOSTBLOOD mask as `main_title_mask_v5.png`, removing the residual central staff contamination above the T while preserving the ten-letter title geometry.
- Preserved the mirrored RELIQUARY flanks, corrected subtitle spacing, exact Home footer-label placement for `unseal. retrieve. preserve.`, simplified progress/button surfaces, and shared main-GUI close control introduced in the preceding passes.

## v1.1.1 Alpha

### Update 42, Shared Launch Background and Alignment Correction

- Reworked normal startup so the main `GhostbloodWindow` is built once before launch is shown. The launch UI is now a transparent child overlay on the live main window, so `GhostbloodWindow.body` is the one and only Home background instance from the first launch frame through the final function-bar handoff.
- Added launch-overlay lifecycle methods that hide Home chrome/pages while leaving the real BodySurface continuously visible, then reveal Home chrome beneath the retracting launch overlay without replacing, fading, or duplicating the background.
- Kept a private launch BodySurface only for the exceptional storage-failure path where the main window cannot be constructed.
- Cleaned the GHOSTBLOOD title alpha mask by retaining only the ten actual letter components, removing the residual staff/extraction fragments between T and B.
- Rebuilt the RELIQUARY side ornaments from one centered source and a mathematically mirrored copy, eliminating asymmetric content offsets.
- Increased the GHOSTBLOOD-to-RELIQUARY spacing while preserving the common horizontal centerline.
- Bound `unseal. retrieve. preserve.` to the exact `BottomVersionLabel` stylesheet contract and Home footer frame-relative geometry instead of applying a separate launch-only font size/color.
- Launch close continues to use the exact main-GUI `TitleControlButton(CLOSE)` renderer and matching top-right geometry.

### Update 41, Launch Runtime Type Fix

- Fixed the launch footer font-weight assignment to use `QFont.Weight.Normal`, the enum type required by current PySide6, instead of the invalid raw integer `400`.
- Added the corresponding `QFont` import and audited the launch module for any remaining raw-integer `setWeight(...)` calls.
- Re-ran syntax compilation and static launch-source validation after the correction.

## v1.1.1 Alpha

### Update 39, Launch Asset and Progress Geometry Rebuild

- Replaced the contaminated progress-frame and launch-button rasters with clean alpha assets that contain no opaque black backing outside their intended silhouettes.
- Rebuilt progress presentation around one native 741x102 coordinate system. Empty track, red fill, and ornamental frame now share the same geometry, are composited at native resolution, and the finished bar is scaled only once.
- Added an exact channel-mask asset and made the 100% state draw the complete masked fill, preventing both underfill and overfill.
- Derived live progress width from the locked concept's measured frame-to-button ratio (1.43) while keeping the approved launch-button width unchanged and centering the bar from the live window width.
- Switched Launch to the same `BodySurface` renderer and `ghostblood-home-background.png` asset used by Home instead of maintaining a separate launch-background painter.
- Converted the launch title/subtitle/flank/footer artwork to tintable alpha masks and applied darker copper-brown colors for legibility on the light Home background without changing their shapes.
- Preserved the frameless launch shell with only the top-right close control and preserved the existing launch-button-to-Audio transition choreography.

## v1.1.1 Alpha

### Update 38, Launch Background Alignment

- Swapped the launch-screen body background from the dark launch-specific asset to the same `ghostblood-home-background.png` marble artwork used by the main GUI.
- Retained the launch screen as a frameless rounded surface with only the top-right close `X`, keeping the rest of the launch OS bar absent.
- Rebalanced the close-button color for the lighter launch background so the `X` remains readable and still responds with warm Reliquary hover/pressed states.
- Changed the launch-shell base fill from near-black to a light parchment/marble-compatible tone so uncovered antialiasing edges do not darken the shared main-GUI background treatment.

## v1.1.1 Alpha

### Update 37, Launch Screen Strict Fidelity Correction

- Removed the visible launch OS/title bar entirely. The launch background now fills the full rounded window, with only a close `X` control retained in the top-right corner.
- Recentered and tightened the progress assembly to a 416px base width while preserving the frame's native 741x102 aspect ratio.
- Restored the progress channel to the true transparent interior of the frame so the right cap stays visibly above the fill and the ready state fills the channel without overrunning it.
- Shifted the GHOSTBLOOD/RELIQUARY lockup lower and enlarged it slightly to better match the locked concept proportions while preserving the shared 360px centerline.
- Kept the launch button width unchanged.
- Kept `unseal. retrieve. preserve.` in the bottom footer position, with the old veil/version text absent.
- Preserved the existing launch-button-to-selected-radio-to-Audio-to-Home-function-bar transition choreography.

### Update 36, Locked Launch Composition Correction

- Integrated the launch OS bar into the single rounded launch-window surface instead of painting it as a separate layered panel.
- Reduced and recentered the launch progress frame while preserving its native aspect ratio.
- Rebuilt the progress frame as a truly hollow overlay through the right cap so the red fill remains beneath the frame and can fill the complete interior channel.
- Removed the lower veil line and moved `unseal. retrieve. preserve.` into the footer position.
- Preserved the launch button width and existing launch-to-Audio transition choreography.

### Update 34, Hollow-Frame Progress Integration Correction

- Removed the separately painted empty progress-track layer. The red progress material now renders directly behind the genuinely transparent center opening of the locked ornamental frame.
- Changed the frame to a width-driven uniform scale that preserves its native 741x102 aspect ratio instead of stretching it independently in width and height.
- Derived the live progress channel from the same exact source-frame pixel geometry, keeping the fill centered in the frame and allowing 100% to reach the full transparent opening.
- Increased the live progress widget height to contain the width-scaled frame without clipping while keeping the full assembly horizontally centered in the 720px launch window.
- Removed the contaminated stray `Y` artifact from the right RELIQUARY flank extraction.
- Removed version information from the launch screen.

### Update 33, Launch Progress-Bar Construction Correction

- Rebuilt the live launch progress track so the unfilled state uses a dark exact-derived material texture instead of an opaque black gradient block, removing the visible mask-layer appearance.
- Extended the active channel to the actual locked frame interior and use a full-width illuminated texture, so the ready state reaches the complete inner right boundary instead of stopping short.
- Restored the complete right-end ornament with a larger exact-derived edge extraction and added transparent breathing room around both ends to prevent antialiased frame clipping.
- Kept the outer frame stationary while progress reveals the red texture through the same interior contour from 0 to 100 percent.
- Preserved the Update 31/32 launch-to-Audio transition choreography and the v1.1.1 alpha footer.

### Update 32, Launch Visual Fidelity Correction

- Replaced the reconstructed launch OS bar with the exact locked black OS-bar treatment from the approved concept while preserving real minimize/close hit targets and drag behavior.
- Restored the left and right line/diamond ornaments flanking `RELIQUARY`.
- Rebuilt the progress fill from a clean exact-derived interior channel instead of the earlier crop that contained its own nested frame, eliminating the visible mask-over-bar effect. The ready state now fills the complete intended channel.
- Removed the ornamental line/diamond between the launch button and `the veil is thin. the time is now.` while keeping that motto as live centered text.
- Restored the live footer version and iterated the application version to `v1.1.1 alpha`.
- Preserved the Update 31 launch-button-to-radio-to-Audio transition architecture without intentionally changing its choreography.

### Update 31, Launch Screen Redesign Pass 3 Hardening

- Hardened the launch-to-Home choreography around the actual native geometry used at runtime. The hidden main window now adopts the launch window's exact rectangle instead of merely sharing its center, removing a source of platform-specific handoff drift.
- Re-measure Home's function-bar and Audio-radio targets after the main window's first native show and again immediately before expansion, so Windows layout finalization cannot leave the launch indicator targeting stale pre-show coordinates.
- Unified the temporary launch indicator and Home Audio/Video controls on one canonical media-choice radio painter and one shared indicator-metrics contract. The selected launch dot is therefore rendered by the same geometry/colors as the selected Audio node it becomes.
- Reworked the first collapse so the supplied launch background is no longer resized toward the button. The full-size launch shell fades in place while title, subtitle, tagline, progress bar, motto, version, and OS bar collapse geometrically into the stationary launch button.
- Kept the launch button visually intact during its contraction and switch to the selected radio renderer only after it has reached radio-sized geometry, removing the abrupt full-width button-to-dot swap from Pass 2.
- Added dedicated transition-hardening regression coverage for exact window coincidence, post-show target measurement, shared radio rendering, true component-to-button collapse, and button-to-radio sequencing.

### Update 30, Launch Screen Redesign Pass 2

- Replaced the old progress-bar-survivor transition with the approved launch-button choreography. The expanded launch shell now collapses into the separate launch button while the main GUI background and custom OS bar are already visible underneath.
- Made the launch button the only surviving launch control. During the first collapse it reads `Unsealing the Reliquary`, then contracts into a deliberately selected radio indicator at the button's center.
- Because the centered launch button does not horizontally align with Home Audio, the selected launch indicator now moves to the exact live Audio-radio center computed from the already-laid-out Home page rather than targeting duplicated or estimated geometry.
- Added a true handoff frame where the temporary launch indicator and the real selected Home Audio indicator occupy the same pixel position before the launch window disappears.
- Added a Home launch-handoff state that reveals the main background and custom OS bar immediately but withholds the Home function bar until the indicator handoff is complete.
- The real Home function-bar shell now expands outward from the stationary live Audio indicator to its already-computed normal `download_card` geometry, then restores the normal Home controls.
- Launch no longer activates the ordinary external-radio-extender offset during this choreography; the transition targets the canonical idle Audio position itself.

### Update 29, Launch Screen Redesign Pass 1

- Rebuilt the live launch surface around the exact user-supplied black-marble/circular-geometry background while preserving Ghostblood's real 720 Ã— 450 application aspect ratio and rounded transparent window silhouette.
- Added a black launch variant of the main GUI custom OS bar using Ghostblood's real packaged app icon and the existing minimize/close control renderer. The launch OS bar intentionally has no menu or maximize control.
- Replaced the old launch composition with the locked v2 title, subtitle, tagline, progress, button, motto, and version assets. The flattened concept screenshot is not rendered by the application.
- Split progress presentation from flavor/status presentation. The progress bar now shows progress only and never renders a percentage; the separate launch button beneath it owns Invoking the Covenant, Exalting the Sacrifice, and Consecrating the Ghostblood while loading, then becomes UNSEAL THE RELIQUARY when startup reaches completion.
- Kept the flavor phrase fixed while a separate 0-to-3-dot ellipsis animates beside it, preventing dot animation from recentering the phrase.
- Removed unconditional Update/Restore footer controls from the launch surface. Update/revert UI remains deferred until real update availability and previous-version state exist.
- Added release-integrity coverage for the new locked v2 launch assets. The existing launch-to-Home transition remains intentionally unchanged in this pass and is reserved for Launch Redesign Pass 2.

### Update 28, Keyboard Navigation and Fixed Guide Layout

- Made Escape an application-level navigation contract: from every non-Home destination it returns directly to Home, including an active full-screen player; from Home it opens the existing close confirmation, while Escape on an open confirmation dismisses it.
- Restored Control-only application shortcut handling in that historical pass. The close shortcut from that pass was later removed; Ctrl+R remains the restart command. The older Ctrl+Alt+Shift+Z developer chord remains only for minimize.
- Moved Guide out of the shared Preferences scroll content and into its own fixed sibling viewport. The Guide composition now remains locked to the standard Reliquary body and cannot inherit General-page scroll ranges or wheel position.
- Added regression coverage for the global Escape/shortcut contract and for Guide being a true no-scroll destination.

### Update 27, Download Pipeline Reliability

- Added runtime-first failure classification across source resolution and downloading. Missing or crashed private runtime components now terminate as runtime failures instead of being reinterpreted as media-unavailable, authentication, or fallback/challenge cases.
- Tightened stale-source retry rules so filesystem, runtime, merge, conversion, and other post-resolution failures never trigger a second source-resolution pass. Temporary signed sources still refresh once when their session/token genuinely expires.
- Added yt-dlp progress coalescing to reduce chunk-level signal flooding. Transfer updates are limited to a responsive cadence or meaningful percentage changes, while 100 percent remains reserved for verified final output rather than the end of an intermediate stream.
- Expanded yt-dlp post-processing visibility for merge, audio extraction, audio/video conversion, fixup, metadata, move, and finalization stages so the Home progress surface remains active after transfer bytes finish.
- Rebuilt completed-output reconciliation around both downloader-reported paths and the pre-download filesystem snapshot. Ghostblood now prefers the final media output over yt-dlp component files such as `.f137` streams, ignores sidecars and incomplete files, and converts a process-level success into a real failure when no valid final media file exists.
- Added persisted failure kinds to failed download history and regression coverage for runtime priority, source-refresh boundaries, yt-dlp event coalescing, post-processing stages, and final-output selection.

### Update 26, Initial Setup

- Connected the existing private-sandbox installers to a real first-run Initial Setup workflow. A normal fresh launch now installs missing Ghostblood-owned Deno, FFmpeg, FFprobe, Stable yt-dlp, and Stable gallery-dl before Home is exposed.
- Made setup completion component-derived. Ghostblood verifies the actual runtime tools, profile executables, and profile registry instead of trusting a one-time flag, so partial or interrupted setups resume only the components still missing.
- Added durable `setup/initial-setup.json` state recording running, failed, and complete setup outcomes for retry and diagnosis. If setup fails, Home remains closed and the launch surface reports the failure plus the setup-state location.
- Made the Initial Setup profile set transactional with the same durable recovery layer used by updates. Profile executables, metadata, and the registry commit together; interruption or failure restores the exact pre-setup profile state. Successfully verified shared runtime dependencies may remain so a profile-network retry does not redownload large runtime archives unnecessarily.
- Seeded first verified setup profiles into Last Known Good storage after a successful transaction, so later corruption has a verified recovery source from the first installation onward.
- Reserved startup progress 72-94 for Initial Setup and moved main-window construction to 94-99. Automated smoke and screenshot modes bypass first-run network installation while still exercising the same application shell and launch path.
- Added Initial Setup regression coverage for component-derived completion, durable completion/failure state, and all-or-nothing profile transaction behavior.

### Update 25, Startup and Bootstrap Reliability

- Added one startup-bootstrap coordinator that preflights Ghostblood-owned writable storage, cleans stale application-owned temporary/staging remnants, publishes the private runtime, validates current profile readiness, and records the resulting state before Home is constructed.
- Made interrupted-update recovery startup-strict. If an uncommitted update journal cannot be restored safely, Ghostblood preserves the journal and refuses to publish a potentially mixed runtime instead of continuing into Home.
- Added persistent `logs/startup-last.json` diagnostics for both successful and failed bootstrap attempts, including recovered-update state, stale cleanup results, ready handlers, and available private runtime tools.
- Added stale startup cleanup with a 24-hour safety threshold. Fresh temporary files are preserved, active update journals are never deleted by cleanup, and only Ghostblood-owned temporary/setup remnants are eligible.
- Added application-data, temporary-data, log, and runtime write preflights before startup state is exposed. Early application-data creation failures now remain on the packaged launch surface instead of terminating invisibly before the GUI appears.
- Made first-time history/profile seed-file creation atomic and added explicit directory-shape validation to the application-data boundary.
- Split startup progress into storage, cleanup, runtime, profile, and dependency stages while preserving the existing launch progress contract. A zero-profile, zero-runtime-tool state remains valid until Initial Setup is completed.
- Added regression coverage for empty fresh startup, valid interrupted-update recovery, corrupt-journal blocking, stale-vs-fresh cleanup, persisted failure diagnostics, and the strict startup integration contract.

### Update 24, Transactional Updates and Last Known Good

- Added one durable update transaction layer under Ghostblood application data. Profile and runtime activation now snapshot every protected target before mutation and publish a commit marker only after activation and metadata verification succeed.
- Made multi-profile updates all-or-nothing. If any selected profile fails to download, verify, activate, or register, every selected profile executable, metadata file, and the profile registry are restored to their exact pre-update state.
- Added persistent component-level Last Known Good copies with SHA-256 and size verification. Verified active profiles and runtime tools are preserved before replacement and can recover a missing or corrupt active executable when no valid `.previous` copy is available.
- Added startup recovery for interrupted update transactions. An uncommitted transaction is rolled back before the private sandbox is published, while a transaction with a durable commit marker preserves the committed state and only cleans its stale journal.
- Wrapped runtime dependency activation and metadata replacement in the same transaction model so a failed Deno, FFmpeg, or FFprobe activation cannot leave a mixed runtime.
- Moved profile-registry mutation inside the update worker transaction instead of changing it later in the window completion callback.
- Added regression coverage for commit, rollback, interrupted-startup recovery, Last Known Good restoration, snapshot tamper rejection, application-data boundary enforcement, and updater integration.

### Update 23, Product Boundary and Legacy Cleanup

- Removed the remaining pre-Reliquary application-data copy path and the startup migration scans for Update-era `handler-updates` and old packaged media-runtime folders. The current product now starts only from its own application-data state and one private `runtime` sandbox.
- Removed obsolete profile-schema inference. Current profile storage accepts only the current schema and supported `yt-dlp` / `gallery-dl` handlers; Initial Setup or the current bootstrap/update workflow owns profile installation.
- Preserved verified `.previous` executable recovery because it is part of the current transactional runtime, while removing migration-specific staging compatibility.
- Made the packaged application/resource boundary read-only. Ghostblood no longer creates the packaged OST directory or changes packaged-data attributes at runtime; all writable state is created under application data.
- Corrected frozen resource discovery to use PyInstaller's collected resource root while keeping media executable discovery exclusively in the application-data sandbox.
- Added source/regression guards so obsolete migration functions, handler-update scanning, legacy app-name compatibility, writable packaged-resource behavior, and profile inference cannot silently return.

### Update 21, Locked Reference Correction

- Replaced Update 20's independently tuned launch layout values with one canonical 1586 Ã— 992 coordinate system taken directly from the approved locked launch reference. The central ornament, title lockup, divider, progress bar, footer controls, version, frame corners, and top-center detail now scale together from their reference coordinates.
- Rebuilt the live progress control around exact-derived assets from the supplied completed-bar crop. The runtime uses the approved bar silhouette, border, side ornaments, center ornament, red material, and percentage-divider proportions while keeping the fill and text dynamic. The full launch reference remains development-only and is never rendered as the interface.
- Replaced host-font-dependent launch status rendering with packaged raster inscriptions tuned against the supplied bar close-up. Flavor phrases, ready text, Unsealing text, animated ellipsis frames, and 0 through 100 percent labels now render consistently across Windows machines without redistributing a font file.
- Preserved the fixed flavor-phrase center and kept the animated ellipsis as a separate trailing raster element, so the 0-to-3-dot cycle cannot alter or recenter the phrase.
- Broadened the guarded startup ranges around the longest runtime-preparation work so the visible progress bar has more room to advance continuously without falsely crossing a real stage boundary.
- Corrected the Unseal transition coordinate model. The live progress bar is reparented to the fixed launch window before any transition geometry runs, the expanded shell collapses around that stationary bar, and only then does the surviving bar morph directly into the exact live Home function-bar rectangle. After the exact overlay hold it enters the shared radio-extender form and retracts to the real active Home radio-node center.
- Kept Update and Restore as real hoverable, focusable, clickable no-op controls. Their update and recovery behavior remains intentionally deferred.

### Update 20, Launch Fidelity and Radio Handoff

- Reworked the live launch function bar to visually track the locked Reliquary concept much more closely without rendering the flattened reference as the interface. The runtime now uses exact mechanically extracted component art for the title lockup, corner frame details, top-center frame ornament, and central ornament over the coded function-bar surface.
- Darkened the expanded launch surface, added nested frame rails and faint live covenant-circle geometry, and rebuilt the progress control with the reference bar's chamfered silhouette, layered bronze/red borders, red-stone fill, side spurs, center diamonds, and percentage divider.
- Replaced the previous launch status face with a narrower Garamond/Baskerville-oriented live inscription selector while retaining the exact locked title treatment as a reusable component asset.
- Fixed flavor transitions so a pending flavor state cannot repeatedly restart its own fade and strand the label at zero opacity.
- Split the animated ellipsis into its own trailing label. The flavor phrase is centered from its fixed measured width and never moves when the zero-to-three-dot animation advances. The ellipsis is limited to the three startup flavor lines and does not appear during Unseal/Unsealing.
- Increased continuous startup motion inside guarded real-work ranges so the visible fill and integer percentage no longer settle prematurely on sparse milestones such as 18% while a stage remains active.
- Completed the staged Unseal sequence: the expanded launch function bar collapses around the live progress bar, that bar morphs into exact pixel-space superposition over the existing Home function bar, holds briefly at the handoff, compresses into the canonical radio-extender form, then retracts horizontally into the already-visible active Home radio indicator using the same 280 ms InCubic behavior as Home extenders.
- Kept Update and Restore as real hoverable, focusable, clickable no-op controls. Their functional update/recovery behavior remains intentionally deferred.

### Update 19, Launch Function-Bar Architectural Rebuild

- Removed the flattened launch reference from the runtime UI. The approved full reference and exact crops now live under `docs/launch_reference` strictly as visual/fidelity material; the live launch is assembled from coded widgets and a reusable transparent ornament asset.
- Added `FunctionBarSurface` as the shared stone-shell primitive. Home's existing `GhostbloodStonePanel` and the new expanded `LaunchFunctionBar` now derive from the same function-bar surface instead of implementing unrelated splash and Home shells.
- Rebuilt the launch composition as individually positioned ornament, GHOSTBLOOD title, RELIQUARY subtitle, divider, live progress bar, version, Update, and Restore controls. The central ornament/title/divider/progress group is vertically centered as a unit with independent spacing between every element.
- Replaced the Update 18 Georgia launch typography with a dedicated Reliquary inscription-font selector that prefers Cinzel/Trajan when installed and falls back through Windows classical serif faces without bundling a font file.
- Rebuilt the launch progress control as a coded function-bar variant using Ghostblood's dark and red stone materials. Loading, ready, and transition states now remain the same live control rather than painting the locked completed-bar crop.
- Replaced literal flavor-text ellipses with the same 525 ms, zero-to-three-dot animation contract already used by Home progress messaging.
- Reworked startup progress into real stage windows. The displayed percentage continuously creeps toward each active stage ceiling but cannot cross that ceiling until the corresponding runtime operation actually completes, eliminating the persistent 18% stall without inventing completion.
- Rebuilt the launch window as a genuinely translucent rounded function-bar surface with no opaque reference-image rectangle behind its edges.
- Replaced the one-shot screenshot shrink with a staged live-widget transition. First the expanded launch function bar collapses inward around the anchored progress bar while the surrounding launch controls fade; then that surviving progress bar resizes into the exact live Home function-bar geometry while reading `Unsealing the Reliquary` with the animated ellipsis.
- Kept Update and Restore as real enabled hoverable/focusable buttons whose click callbacks intentionally remain no-ops.
- Reserved the final Home-function-bar-to-radio-indicator handoff for Update 20 so that transition can reuse the canonical radio retraction behavior directly rather than adding another launch-only animation.

### Update 18, Launch Function-Bar Refinement

- Reworked the launch progress control so loading and `UNSEAL THE RELIQUARY / 100%` are the same continuous bar instead of separate visual states. The locked completed-bar crop remains the exact structural frame, while the editable center uses material sampled directly from that locked crop.
- Added 16 ms visual interpolation between real startup milestones so the fill and percentage advance continuously rather than jumping in visible spurts. Progress still cannot reach 100% until runtime preparation and main-window construction have actually completed.
- Corrected the launch-bar geometry to use the completed bar's divider and interior proportions throughout loading. Flavor text and the final Unseal label now occupy the same continuous control without a completion-state asset swap.
- Rounded the launch surface with the same antialiased window language as the main GUI instead of presenting a square rectangular splash.
- Replaced whole-window geometry shrinking with an in-place function-bar retraction. Home is revealed immediately underneath, the completed launch surface is snapshotted as one object, and that object contracts inside the fixed launch window into the exact live Home function-bar rectangle before the handoff.
- Changed launch `UPDATE` and `RESTORE` from disabled placeholders into enabled button hit targets. They intentionally execute no action yet, preserving their future update/recovery scope without making them appear disabled.
- Kept development screenshot and smoke-test modes on the same path, but they now wait for the interpolated display to truly reach 100% before self-unsealing.

### Update 17, Locked Reliquary Launch Screen

- Added the approved locked Ghostblood Reliquary launch screen as a full-window startup surface, using the extracted canonical artwork under `data/launch` rather than regenerating its frame, ornament, title, bar, or footer treatment.
- Added real startup progress tied to private-runtime preparation, profile executable validation, and actual main-interface construction milestones.
- Added the three-stage launch flavor sequence: `Invoking the Covenant...`, `Exalting the Sacrifice...`, and `Consecrating the Ghostblood...`.
- At 100%, the dynamic loading surface resolves to the exact locked `UNSEAL THE RELIQUARY / 100%` bar and becomes the explicit entry control for the main GUI.
- Added the launch-to-Home transition: the main GUI is revealed at the first transition frame while the full launch surface retracts into the Home function-bar geometry.
- Preserved the locked Update and Restore footer controls as visible but intentionally disabled/non-functional placeholders for a later recovery/update implementation.
- Added release-integrity requirements for the locked launch assets and kept automated smoke/screenshot modes on the same launch path before they self-unseal for testing.

### Update 16, One Sandbox Hardening

- Hardened the single application-data sandbox introduced in Update 15 without reintroducing any source-versus-packaged runtime path. Every launch still uses the same `runtime` tree and never falls back to machine-global media tools.
- Added interrupted-activation recovery. On launch Ghostblood restores a verified `.previous` profile or runtime dependency when the active executable is missing or fails its version probe, and removes only known abandoned staging/temp artifacts.
- Hardened Update 13/14 migration so legacy profile and media-tool executables are version-probed before they can enter the active sandbox. Corrupt legacy files and their metadata are ignored rather than copied forward.
- Added a real sandbox writeability probe before runtime or profile installation begins so permission/read-only failures are reported before network transfer or activation work starts.
- Changed profile health checks to require an executable that can actually start and report a version. A corrupt file is now `invalid-sandbox`/Unavailable rather than being treated as an installed profile merely because its path exists. Download preflight uses the same executable-health contract for profiles and required media tools.
- Added bounded retry handling for profile and runtime downloads. Known-size transfers are rejected if the final byte count is incomplete, and failed attempts are discarded before retrying so truncated files cannot be activated.
- Made runtime metadata activation atomic through a temporary file plus replacement, matching the existing atomic profile metadata behavior.
- Made Initial Setup profile installation transactional as a group. Successfully installed runtime dependencies may remain for an efficient retry, but profile executables and the profile registry are restored to their exact pre-setup state if any selected profile download, activation, release lookup, or registry write fails.
- Added regression coverage for verified migration, corrupt migration rejection, interrupted-profile recovery, invalid-sandbox profile detection, storage preflight failure, and the Update 16 hardening contract.

### Update 15, One Sandbox Runtime Realignment

- Removed the source-versus-packaged media-runtime split introduced by the older folder-runtime architecture. Every launch now resolves media components from the same Ghostblood-owned application-data sandbox.
- Added one sandbox layout under `runtime/`: profile executables live under `runtime/profiles/<profile>` and private runtime dependencies live under `runtime/tools`. Ghostblood does not fall back to system-installed yt-dlp, gallery-dl, Deno, FFmpeg, or FFprobe.
- Made a fresh profile store legitimately empty. The application no longer synthesizes yt-dlp and gallery-dl records merely because no profiles have been configured.
- Added a shared Initial Setup/bootstrap installer primitive that installs private Deno, FFmpeg, FFprobe, and selected profile channels into the same sandbox used by normal downloads and later updates. The Windows application package itself no longer contains media profiles or media runtime tools.
- Added one-time migration from Update 13/14 `handler-updates` storage and, when launching an older folder installation, from its packaged handler/media-tool folders into the application-data sandbox. Migrated files are copied into the sandbox and are never executed from their legacy locations.
- Changed source resolution, Preview, downloading, and audio extraction to resolve exact sandbox executables instead of searching the operating-system PATH. yt-dlp receives Ghostblood's private Deno and FFmpeg locations explicitly.
- Extended the `update` password flow to check and repair required sandbox dependencies before profile-channel selection. Runtime repair and profile installation retain staged verification, activation, rollback, and real transferred-byte progress.
- Refined profile-channel selection so every channel shows its newest available version beside the currently installed version. A channel whose newest build is already installed is disabled and visibly marked Current.
- Re-centered the updater panel against the complete Ghostblood frame so the radio connector no longer shifts or clamps its horizontal position.
- Kept completed cancellation messaging inside the existing download-progress panel rather than opening a separate application notice.
- Added a real locating-media watchdog. If a handler is still alive but produces no output, Ghostblood changes the progress message to `Waiting for media response`; after a sustained no-output interval it terminates the stalled locator and reports a real failure instead of displaying `Locating media` indefinitely.
- Simplified the Windows build so PyInstaller packages only Ghostblood and its application assets. Release verification now rejects bundled `handler_runtime` or `media_tools` directories.
- Added regression coverage for a genuinely empty fresh profile store, system-PATH isolation, Update 14 handler-state migration, and identical source/frozen sandbox resolution.

### Update 14, Private JavaScript Runtime and Updater UI Refinement

- Added a private Deno runtime to the Windows folder release so Ghostblood's sandboxed yt-dlp no longer depends on a JavaScript runtime installed elsewhere on the computer.
- Changed the yt-dlp Python dependency to the default extra and explicitly packages `yt_dlp_ejs`, ensuring the bundled baseline handler includes the current JavaScript challenge solver support.
- Explicitly passes Ghostblood's private Deno path to yt-dlp during source resolution, Preview preparation, and media downloads, including application-data yt-dlp profile updates.
- Kept the profile-update extender horizontally centered while preserving its radio-indicator expansion origin.
- Added a real profile-update progress track driven by downloaded bytes and server/release-reported file sizes. Unknown totals leave the track empty rather than simulating progress; verification and activation are reported as stages without invented percentages.
- Routed the completed download-cancellation message through the existing radio-indicator application extender instead of a modal Windows information dialog.
- Updated Windows build and release verification so Deno is located or installed for the build, copied into `_internal/media_tools`, smoke-tested, and required by the release manifest.

### Update 13, Profile Channel Updater

- Added the action password `update`. It exits password entry without changing the secret unlock mask or creating a passcode cooldown, then checks the current download profiles for updates.
- Added channel-aware release discovery for `yt-dlp` Stable, Nightly, and Master, plus `gallery-dl` Stable and Dev / Nightly. The update surface distinguishes the current release, an update on the current track, and alternative development channels.
- Extended the existing application radio-indicator surface so profile update checks, per-profile channel selection, final confirmation, installation status, and completion results remain inside the established Ghostblood extender UI.
- Added staged profile installation under Ghostblood application data. Downloaded handler executables are verified with their version command before activation and an existing updated profile is retained as a rollback copy until the replacement validates.
- Kept the packaged handler runtime as the immutable baseline. Verified application-data profile executables take PATH precedence when present, while an invalid updated executable is ignored on the next launch so the bundled handler remains available.
- Added persistent per-profile channel metadata so future checks know whether an installed update came from Stable, Nightly, Master, or Dev / Nightly.
- Removed the obsolete `yt-dlp -U` and `gallery-dl -U` profile-command constants; Ghostblood now owns profile update selection and activation instead of asking its bundled wrapper executables to self-update.
- Added profile-update regression coverage and expanded source validation to recognize the new feature test module.

### Update 12, Download Progress and UI Corrections

- Replaced standard gallery-dl terminal-progress scraping with a Ghostblood-specific custom output mode that emits newline-delimited machine-readable progress records containing gallery-dl's downloaded bytes, total bytes, percentage, and transfer speed. Standard output/error streams are explicitly line-buffered and write-through so redirected progress reaches Ghostblood during the transfer instead of remaining buffered until completion.
- Kept gallery-dl in resolving/connecting states until an actual progress record reports transferred bytes. The UI now enters `Downloading video` or `Downloading source media` only when media transfer has genuinely begun.
- Added byte-derived percentage fallback for yt-dlp when its formatted percentage field is unavailable but downloaded and total byte counters are present.
- Preserved specific worker stages in the Home progress extender instead of collapsing every download-related status to a generic `Downloading`, keeping resolving, locating, connecting, downloading, extracting, merging, and finalizing visibly distinct.
- Removed the unrequested decorative Ghostblood emblem beneath the Reliquary player timeline and removed that image from the required locked player asset set.
- Extended the Home URL field so its right edge aligns with the Download button, and moved the `+` URL control horizontally outside the complete dark function bar while preserving its established vertical position.
- Added regression coverage for gallery-dl's machine progress contract, byte parsing, truthful transfer-state transition, yt-dlp byte-percentage fallback, player-emblem removal, and corrected Home function-bar geometry.

### Update 11, Player Fidelity Hotfix 1

- Rebuilt embedded and full-screen player geometry directly from the approved 1468x795 video-surface reference instead of multiplying controls by the application's global DPI scale. This keeps the title, control capsule, timeline, time labels, and emblem in the same proportions at every interface scale.
- Moved the media title to the approved upper-left position, enlarged it to the reference typography scale, and enabled natural two-line wrapping for long titles.
- Reduced and lowered the floating control capsule to the exact reference composition and restored the approved relative spacing of volume, previous, play/pause, next, Mini Player, and full-screen controls.
- Reworked the volume and position sliders to the concept's restrained thin-line treatment, including the smaller timeline scrubber and subdued red volume indicator.
- Moved the elapsed time, duration, and Ghostblood emblem into the approved lower timeline relationship.
- Removed Qt standard media-icon fallbacks so the packaged locked Ghostblood player artwork is never silently replaced by generic platform icons.
- Packaged the selected full player reference, the direct control-strip reference crop, and a SHA-256 asset/layout manifest under `data/player` so future player work can use the same locked source instead of regenerating the design.
- Preserved the working QGraphicsVideoItem rendering path and all existing playback, auto-hide, Mini Player, full-screen, opacity, and Always on Top behavior.

### Update 11, Video Rendering and Control Redesign

- Replaced the frame-by-frame custom QVideoSink canvas with Qt's supported `QGraphicsVideoItem` output inside a normal Graphics View composition so Windows video rendering no longer depends on manual `QVideoFrame.paint()` behavior.
- Preserved one active `QMediaPlayer` session while switching only the video output item between embedded, Mini Player, and full-screen surfaces.
- Rebuilt the visible video controls to match the approved concept: title at the upper left, a centered floating dark capsule, a separate full-width cinematic timeline, elapsed and duration readouts at opposite edges, and a small centered Ghostblood emblem.
- Added functional 10-second back/forward controls alongside play/pause, volume/mute, Mini Player, and full-screen controls.
- Extracted and packaged the approved player-control artwork as permanent local assets, including play, pause, previous, next, volume, mute, Mini Player, full-screen, and the player emblem; the application now loads those assets instead of regenerating or substituting them at runtime.
- Retained mouse-motion control reveal, direct-video click pause/play, the 2.5-second inactivity hide cycle, Mini Player opacity/Always on Top behavior, and seamless full-screen host hiding/restoration.

### Update 10, Download Runtime Hotfix 1

- Fixed standard gallery-dl progress handling so ordinary terminal/status lines no longer clear a real percentage that was just reported; the Ghostblood progress fill now remains determinate once gallery-dl begins supplying percentages.
- Explicitly keep gallery-dl terminal progress enabled with immediate percentage reporting for both video downloads and temporary source-media downloads used by audio extraction.
- Added a post-download filesystem reconciliation step before UI validation. If yt-dlp or gallery-dl succeeds but reports an omitted, stale, intermediate, or directory path, Ghostblood now recovers the actual newly-created nonempty output file from the pre-download filesystem snapshot instead of raising a false missing/empty-file validation failure.
- Added regression coverage for both the non-clearing gallery-dl progress parser and completed-output reconciliation.

### Update 10, Cleanup Pass 2

- Split the former monolithic UI/controller files into responsibility-focused modules: Preferences in `preferences.py`, Reliquary playback in `video_player.py`, application chrome/navigation in `chrome.py`, and download orchestration in `download_controller.py`.
- Reduced `pages.py` from 7,523 lines to 4,431 lines and `window.py` from 3,400 lines to 1,389 lines while preserving the extracted UI and chrome class bodies.
- Made `ResolvedSource` the single source-inspection contract and removed the duplicate `SourceInspectionResult` translation layer.
- Removed the immediate second yt-dlp/gallery-dl compatibility probe after successful GUI source resolution. `DownloadWorker` now consumes the successful preflight directly, while direct worker callers resolve once and stale/expired sources re-resolve the original URL only when required.
- Rebuilt refreshed download requests with `dataclasses.replace` so artist/file overrides and unrelated request state survive source refreshes.
- Collapsed the remaining legacy stylesheet layering into one canonical Ghostblood stylesheet, removed exact duplicate selector definitions, and reduced `themes.py` from 1,150 to 981 lines.
- Reduced total production Python from 18,033 lines in Update 9 to 17,845 lines while improving module boundaries rather than pursuing aggressive behavior-changing rewrites.
- Updated regression coverage for the new module boundaries and resolution lifecycle; the cleanup does not intentionally change the approved GUI or later/deferred feature list.

### Update 9, Cleanup Pass 1

- Removed confirmed dead Preferences widgets, history/music helpers, obsolete navigation methods, and an unused datetime import without changing current behavior.
- Consolidated the repeated external radio-node-and-stone painting used by folder selection, Download Complete, and application confirmations into one shared renderer while preserving their existing geometry.
- Removed the unused duplicate Preview rectangle-scaling helper while retaining the active Home/Preferences geometry helper.
- Consolidated repeated completed/cancelled/failed Download History fields behind one shared history-record constructor.
- Removed stylesheet selectors for interfaces and controls that no longer exist, including obsolete dropdown, sidebar, history-card, Preferences apply/cancel, divider, and old native video-surface styles; every remaining literal object-name selector maps to a current production object name.
- Removed 61 unused Preferences asset variants, including the duplicate emblem mask, obsolete header artwork, unused General-row icons, and unused SVG/native/32px variants; release validation now requires the assets the current interface actually loads.
- Hardened source validation against duplicate top-level definitions, duplicate class methods, and byte-identical production Python modules.
- Hardened Windows build validation so PySide6 must import successfully and the complete GUI runtime suite runs explicitly before the general regression suite.
- Reduced production Python by 545 lines and approximately 21 KB from Update 8 while retaining the current feature set.

### Update 8

- Moved the URL add control completely outside the pale URL field so it no longer covers the trailing characters of long URLs.
- Corrected resolver-stage wording so webpage fallback inspection is reported as `Inspecting embedded media` instead of the misleading `Checking profiles` label after yt-dlp/gallery-dl have already been attempted.
- Changed Ghostblood's app-level minimize, close-confirmation, and restart-confirmation shortcuts to Ctrl+Alt+Shift+Z, Ctrl+Alt+Shift+X, and Ctrl+Alt+Shift+R respectively.
- Re-anchored close/restart confirmation geometry to the selected media radio-node position from the Home function bar instead of a separately centered radio location.
- Suppressed the underlying Home function bar while an application confirmation is expanded, leaving only the correctly positioned radio-node extension visible until the confirmation retracts.

### Update 7, Video Rendering Hotfix 2

- Replaced the native `QVideoWidget` playback surfaces with ordinary composited QWidget canvases driven by one shared `QVideoSink`, repairing the black-video and invisible-overlay regression introduced by the Update 6/7 player work.
- Video frames now paint inside the normal Qt widget hierarchy so playback controls and the hover navigation panel can render above the picture instead of competing with a native video surface.
- Preserved direct-video click pause/play, mouse-motion control reveal, the 2.5-second inactivity hide cycle, seek, time, volume, mute, Mini Player, and Full Screen controls.
- Embedded, Mini Player, and Full Screen now read the same active sink without swapping `QMediaPlayer` video outputs, preserving one playback session and allowing paused frames to repaint immediately when presentation mode changes.
- Removed the former player navigation cutout requirement because the composited video canvas no longer needs a protected strip for native-window stacking.
- Added a PySide6 runtime regression test that injects a synthetic video frame into the shared sink and verifies that the frame paints through the player canvas while the control overlay remains a visible child above it.

### Update 7, Startup Hotfix 1

- Fixed a startup crash introduced by the Update 7 player layout: Qt widgets were incorrectly queried with QRect-only `right()` geometry methods during the initial scale pass.
- Replaced those invalid calls across the embedded/full-screen/mini-player control layout with QWidget-safe position-plus-width calculations.
- Added a static regression check so the player layout cannot reintroduce QWidget `right()` calls without failing the test suite.

### Update 7

- Added seamless full-screen playback using a dedicated borderless video surface while preserving the same active `QMediaPlayer` session, playback position, audio state, and controls.
- Full-screen playback hides the main Ghostblood window instead of minimizing it, avoiding taskbar/minimize animation; exiting full screen restores the main GUI and returns the video to the embedded surface.
- Added F11 and Escape handling for the Reliquary player so full screen exits cleanly before global Home/close behavior can run.
- Added a movable frameless Mini Player using the same active media session, with adjustable 35-100% opacity and an optional Always on Top mode.
- Added Return to Reliquary from Mini Player and preserved detached playback when navigating elsewhere in the main Ghostblood GUI.
- Added Mini Player and Full Screen actions to the transient over-video control strip; all three presentation modes share play/pause, seek, time, volume, mute, and the existing 2.5-second auto-hide behavior.
- Full-screen controls and cursor hide during inactivity and reappear on pointer movement; direct clicks on the video continue to toggle pause/play.

### Update 6

- Rebuilt the full-body Reliquary video controls as a transient dark overlay positioned over the lower portion of the video instead of a fixed bar beneath it.
- Added normal playback essentials: play/pause, seek/progress scrubber, current time and duration, volume slider, and mute/unmute.
- Mouse movement over the video now reveals the controls; a direct click on the video toggles pause/play without being treated as a control-reveal gesture.
- Added a 2.5-second inactivity hide cycle, immediate hiding when the pointer truly leaves the video surface, and hold-open behavior while seek or volume controls are being manipulated.
- Parented the playback overlay to the video surface to keep it in the same native stacking hierarchy on Windows.
- Reserve the navigation reveal strip while the hover-only navigation panel is open during video playback so QVideoWidget cannot visually obscure the navigation bar.
- Preserved the hamburger as hover-only with no click action.

### Update 5

- Changed standard gallery-dl downloads to request immediate terminal percentage output so determinate progress can reach the Ghostblood progress path during transfer instead of appearing only at finalization.
- Preserved uploader/artist metadata during source inspection and added best-effort gallery-dl metadata inspection before download setup.
- When a yt-dlp-backed source has no identifiable artist, the download-location step now offers artist naming before the download begins, even when normal folder confirmation is disabled.
- Added optional pre-download file renaming for single Unknown-artist downloads while preserving the final media extension; leaving artist blank retains the existing Unknown fallback and post-download organizer.
- Repaired live Download History refreshes so Preferences â†’ Downloads displays the same rows as opening Downloads directly from navigation.

### Update 4

- Recentered the Download Complete stone panel vertically within Home while keeping its external radio indicator anchored to the same media-control position.
- Made Download Complete action widths follow their rendered text plus explicit horizontal padding so Open in Reliquary, Open Externally, Open Folder, and Close no longer crowd or clip their labels.
- Added an inline Unknown-artist organizer that appears only when a completed file would otherwise remain inside an `Unknown` folder.
- Added artist naming and file renaming directly inside the Download Complete surface, preserving the downloaded media extension and avoiding overwrite collisions.
- Moves an organized file into the named artist folder, removes the old `Unknown` folder when it becomes empty, and updates Download History to the renamed path and title.

### Update 3

- Repaired the custom Preferences toggle control so the complete painted pill is clickable instead of relying on the much smaller native checkbox hit target.
- Restored an explicit light switch knob for enabled controls so red and grey toggles render as actual switches on Windows.
- Hardened intentionally disabled switches against pointer input while preserving a distinct muted disabled state; Check for Updates remains locked off.
- Removed the horizontal Preferences footer divider that visually blocked the bottom of General, Downloads, and Maintenance.
- Preserved Restore Defaults and the centered footer ornament without reserving a separate footer strip.
- Extended the Downloads content container so Quick Redownload and Custom Redownload are no longer clipped at the bottom edge.
- Reduced What's New to the single most recent release entry and expanded its copy area so the current update can be read without older entries cutting it off.

### Update 2

- Added global keyboard navigation: Escape returns any non-Home page directly to Home.
- Escape from Home now opens an in-window close confirmation rather than closing immediately.
- Added Ctrl+Z to minimize Ghostblood from anywhere in the application.
- Added a close shortcut in that historical pass; it was later removed in Update 49.
- Added Ctrl+R to open a matching restart confirmation before relaunching Ghostblood.
- Built close/restart confirmation on the approved external radio-node-and-stem extender geometry instead of a modal Windows dialog.
- Added the exact developer passcode commands `DEVon` and `DEVoff`; the former unlocks all secret slots and the latter locks all secret slots again.
- Kept developer commands immediately reversible by clearing ordinary passcode cooldown state after either command.

### Update 1

- Repaired the active-download function bar so unknown-length preparation stages keep an empty pale track instead of looping a fake progress sweep.
- Kept determinate download progress tied to the downloader's real percentage and filling left-to-right toward 100%.
- Increased active download-status contrast without changing the approved function-bar placement.
- Replaced the modal Download Complete window with an in-window completion surface that expands from the external radio node and stem used by the folder navigator.
- Preserved the existing completion information and actions: Open in Reliquary, Open Externally, Open Folder, and Close.
- Rebuilt Open in Reliquary as a full-body media viewer occupying everything below the custom OS bar.
- Removed the old player scroll/sidebar composition that distorted the GUI.
- Changed the contextual navigation action to Close while the Reliquary player is active; Close unloads media and returns directly to Home.

## v1.0.09 Alpha

- Rebuilt the active-download function bar around the approved compact layout instead of the old generic progress-widget stack.
- Replaced `QProgressBar` with a custom pale Ghostblood progress path whose blood-red fill advances deterministically to 100% when percentage data is available.
- Added a restrained indeterminate sweep for resolving, recording, merging, and other stages where a finite percentage is not available.
- Moved readable download status into the stone extension grown from the selected media radio indicator, matching the existing inline Secrets/validation language.
- Kept the existing Download button position and its current Download, Record, Cancel, and Stop behavior.
- Kept the visible status concise with stage, percent, queue position, live elapsed time, ETA, and acceleration state while moving filename, byte totals, and transfer speed into the tooltip.
- Removed the obsolete standalone progress label, acceleration badge, generic progress-bar stylesheet, and their duplicate visual state.
- Added regression coverage locking the custom progress path, radio-extension status, button geometry, approved pale/red palette, and removal of the old `QProgressBar`.

## v1.0.08 Alpha, Update 3

- Routed Preview through the same `SourceResolver` used by source inspection and download instead of maintaining a separate profile gauntlet.
- Preserved resolver-selected engine, original URL identity, live state, Referer/Origin/User-Agent context, and Ghostblood Site Session cookies through Preview preparation.
- Changed Quick and Custom Redownload to re-resolve the original history URL before downloading instead of forcing the historical engine or reusing any temporary media address.
- Kept temporary HLS/DASH/CDN URLs out of Download History while recording resolver method and temporary-source status for diagnostics.
- Added one-time temporary-source refresh in `DownloadWorker`: an expired signed source is resolved again from the original URL and retried with fresh headers, cookies, and engine selection.
- Preserved embedded-player request headers when yt-dlp resolves an iframe source so Preview and Download receive the same access context.
- Added unified-resolution integration regression coverage for Preview, History, signed-source refresh, and original-URL persistence.
- Kept all source routing domain-neutral with no Bunkr, Facebook, ASMRFree, FastestPlay, or other site-specific branches.

## v1.0.08 Alpha, Update 2

- Added bounded embedded-media discovery for HTML video/audio/source elements, iframe players, Open Graph/Twitter stream metadata, and script-exposed direct media or manifest URLs.
- Added first-class direct media, HLS, and DASH recognition before normal engine fallback, including direct `.m3u8` input.
- Added content-based authentication detection and distinct expired-session handling for signed or tokenized media URLs.
- Added application-local Ghostblood Site Sessions using a private Netscape cookie store that can be shared with yt-dlp without depending on a system browser profile.
- Preserved Referer, Origin, User-Agent, cookie-file, resolver method, and resolved-source context from inspection through the download queue.
- Passed resolved streaming URLs and their request context to yt-dlp while keeping the original user-entered URL as the history/redownload source.
- Added manifest-level DRM detection and a hard stop for protected HLS/DASH sources without adding DRM circumvention.
- Added iframe engine probing so an embedded player can still be handled by yt-dlp or gallery-dl before Ghostblood falls back to raw HTML media discovery.
- Kept source resolution domain-neutral with no Facebook, Bunkr, ASMRFree, FastestPlay, or other site-specific routing branches.
- Added regression coverage for direct HLS, nested iframe HLS discovery, request-context preservation, temporary-source expiration, authentication-required pages, DRM manifests, and private site-session cookie storage.

## v1.0.08 Alpha, Update 1

- Added the unified Ghostblood Source Resolver foundation used by source inspection instead of duplicating handler-selection logic.
- Added normalized source states for downloadable, authentication-required, unavailable, unsupported, resolver-failed, DRM-protected, network-failed, invalid, expired-session, and cancelled results.
- Established one resolver-method contract for yt-dlp, gallery-dl, direct media, HLS, DASH, and embedded media without adding the Update 2 embedded-stream implementation yet.
- Kept every website on the same source-neutral workflow with no domain-specific Bunkr, Facebook, or other site routing.
- Carried the resolver-selected engine through the internal queue as the preferred download engine while retaining automatic fallback.
- Kept source validation ahead of quality and download-location confirmation and renamed the related progress stage to Resolving source.
- Centralized downloader compatibility probing through the same resolver layer.
- Preserved existing download, queue, history, audio-extraction, and interface behavior outside the resolver changes.

## v1.0.07 Alpha, Regression Fix 1

- Restored `HomePage.configure_visual_assets()` after the Preferences implementation accidentally replaced it with Preferences-only widget references.
- Prevented the startup `AttributeError` involving `HomePage.preferences_surface`.
- Added a regression test that verifies Home and Preferences retain separate visual-asset ownership.

## v1.0.07 Alpha

- Rebuilt General to match the approved immediate-apply layout with Display, Downloads, and System groups.
- Merged all user-facing Behavior controls into General and removed Behavior from the Preferences sidebar.
- Removed the Preferences page headings, Cancel button, and Apply button.
- Made General settings take effect and persist immediately when selected.
- Locked Check for Updates off and disabled until a release channel is configured.
- Rebuilt Downloads around a compact status-filtered history table with pagination.
- Added direct URL copying, quick redownload, custom redownload, clear-history, and export-history actions to Downloads.
- Added the approved Quick Redownload URL field and Custom Redownload action.
- Preserved the approved non-Home marble background, custom header, and both Preferences sigil layers from v1.0.06.

## v1.0.06 Alpha

- Replaced the Preferences parchment with the approved Home-matched marble background without the central Home sigil.
- Applied that background to the full Preferences window body so the custom OS header uses the same marble as every Preferences section.
- Preserved the Home screen background exactly as-is.
- Preserved the existing large right and small lower-left Preferences sigil overlays.

## v1.0.05 Alpha

- Rebuilt Preferences around the approved parchment, sigil, minimalist sidebar, row-icon, and ornamental asset system.
- Added General, Downloads, Behavior, and Maintenance destinations inside Preferences.
- Preserved the existing Download History workflow as the new Downloads destination.
- Moved acceleration, interface scale, and unlocked Preview controls into Behavior.
- Moved download-history and cache clearing into Maintenance.
- Added completed-file validation and a functional start-minimized preference.
- Added persistent Restore Defaults, Cancel, and Apply behavior for Preferences.
- Repaired Background Motion so the switch immediately changes the live surface, restarts its timer reliably, persists to disk, and enters the cycle at a visibly readable phase.
- Increased the motion overlays slightly while preserving the approved static marble artwork.

## v1.0.04 Alpha, Regression Fix 1

- Corrected the discovered-secret counter to count all six recognized password slots rather than only the three currently functional secret categories.
- Preserved previously entered passwords, so an existing six-password unlock mask immediately reports six discovered secrets after updating.
- Added a distinct `password already entered` result for recognized passwords that were previously accepted.
- Prevented repeated passwords from replaying the normal received and unlocked confirmation sequence.

## v1.0.04 Alpha

- Preserved `ghostblood-home-background.png` as a completely stationary base image.
- Added a restrained 96-second background-motion cycle made entirely from transparent painted overlays.
- Added a slow resin reflection, near-imperceptible occult linework parallax, an intermittent subsurface blood-red glow, and sparse atmospheric haze and grain.
- Made every cyclic movement return seamlessly to its starting state, with the gloss fully outside the visible surface at the loop boundary.
- Paused background rendering while the application is minimized, hidden, or inactive.
- Added a persistent Background Motion switch to the existing Interface Scale panel, enabled by default.
- Updated source and Windows release naming to v1.0.04 Alpha.

## Regression Fix 11

- Restored the four Getting Started steps and their approved wording: Add a URL, Choose Options, Download, and Enjoy.
- Rebuilt the Guide selector popup with small-caps typography, deliberate row spacing, and a clearly bordered blood-red hover and selected state.
- Applied the Ghostblood small-caps treatment throughout Preferences, Downloads, Guide, and the contextual navigation actions.
- Replaced the disabled Confirm Download Folder icon with a functional default-folder button in the same approved column.
- Reused the custom in-app folder navigator to choose and store the automatic download destination.
- Replaced the disabled Confirm Download Quality icon with a functional default-quality selector in the same approved column.
- Preserved the approved three-column Download Behavior layout and kept the confirmation icons visible when their toggles are enabled.

## Regression Fix 10

- Rebuilt the visible Guide layout instead of changing only its topic data.
- Removed the four circular step icons, their connecting rail, and the bottom tip card from the left panel.
- Reflowed Guide instructions into a spacious text-only numbered layout.
- Increased dropdown row height, typography spacing, and hover contrast with a dedicated scaled item delegate.
- Removed the Latest badge and the inactive View full changelog control.
- Increased spacing between the two visible release entries.
- Replaced the red-washed Quick Link selection with a clean inverted ivory icon state.
- Kept Preferences absent and kept Convert, Transfer, and Search hidden until individually unlocked.

## Regression Fix 9

- Removed Preferences from the Guide topic selector.
- Hidden Convert, Transfer, and Search topics until their corresponding features are unlocked.
- Widened the Guide selector and introduction so the welcome copy uses the full content width beneath the selector.

# Changelog

## v1.0.03 Alpha, Regression Repair 8

- Removed the opaque page-level Guide backdrop so the approved marble Ghostblood GUI background remains visible around and between the three Guide panels.
- Preserved the individual dark stone Guide, Whatâ€™s New, and Quick Links panels.
- Restored the standard 720 Ã— 450 Reliquary window silhouette instead of resizing Guide into a taller window.
- Rebalanced the Guide into even outer margins and gutters, with the left panel and lower-right panel aligned to the same bottom edge.
- Reduced Whatâ€™s New to the latest two updates and removed the third release widget and divider from the code.
- Increased Guide typography legibility while keeping Georgia, the same font family as the Ghostblood title.
- Added a fully styled dark dropdown popup with readable light options, selected-item contrast, and consistent spacing.
- Added runtime and architecture protections for transparent page-level composition, standard window size, panel alignment, two-release content, and dropdown styling.
- Passed 56 current tests, the isolated local-media regression, Ruff analysis, source validation, and offscreen rendering.

## v1.0.03 Alpha, Regression Repair 7

- Rebuilt the Guide page from the supplied reference instead of adapting the previous compact interpretation.
- Added a dedicated taller Guide window composition so the complete two-column layout remains visible without compressing the content.
- Added a full dark stone Guide backdrop, restrained panel corners, the large illustrated step sequence, the bottom tip card, and the right-side changelog timeline.
- Matched the requested left and right panel proportions, dropdown placement, release sections, and Quick Links arrangement.
- Preserved the requested future information-stack behavior and unlock-aware Guide topic rules.
- Restored the standard Home window dimensions automatically after leaving Guide.
- Added runtime protection for the exact Guide geometry, contextual window height, release timeline, and Home-size restoration.
- Passed 56 current tests, Ruff analysis, source validation, and high-DPI offscreen rendering.

## v1.0.03 Alpha, Regression Repair 6

- Replaced the former Guide and Whatâ€™s New subtabs with the approved two-column Guide screen.
- Added a topic walkthrough panel with illustrated steps, contextual tips, and a dynamic Guide dropdown.
- Added a right-side information stack controlled only by Quick Links for Whatâ€™s New, License, Official Website, and Support.
- Made Whatâ€™s New the default active information panel. License and Support currently display prepared in-app placeholders; Official Website remains disabled until a URL is configured and never changes the active internal panel.
- Added planned Convert, Transfer, and Search guides while those features remain unfinished.
- Added unlock-aware visibility for functional peripheral guides: Preview and Media Player are hidden until unlocked, and future features automatically follow the same rule when their contract is marked functional.
- Removed the old visible subtab controls, separate Whatâ€™s New route, obsolete Guide body widget, and their stylesheet rules.
- Added runtime and architecture tests for the new information stack, quick-link behavior, planned-topic visibility, and functional-feature unlock rules.
- Passed 56 current tests including the isolated local-media pipeline, plus Ruff analysis and offscreen Guide rendering.

## v1.0.03 Alpha, Regression Repair 5

- Replaced the former Preferences main screen with three purpose-built full-width stone panels: Interface Scale, Download Behavior, and Performance & Maintenance.
- Removed the old row-based panel wrappers, subsection widgets, dividers, Clear History placement, and obsolete stylesheet rules rather than hiding them.
- Partitioned Download Behavior into three equal columns for folder confirmation, compatible-download acceleration, and quality confirmation.
- Added state-swapping vector artwork above each behavior toggle so enabled and automatic or standard states use different icons.
- Added Clear Temporary Files & Cache beside Clear Download History.
- The cache action reports removable size, disables itself when nothing is present, refuses to run during active work, and preserves completed downloads, settings, history, and the packaged OST.
- Cache cleanup is restricted to Ghostblood-managed temporary and cache directories plus system temporary handler folders that have been stale for at least 24 hours.
- Added architecture and runtime tests for complete old-screen removal, three-column geometry, icon state changes, cache reporting, and safe cache deletion.
- Passed 53 current tests across isolated local-media, Qt runtime, and static regression groups, plus Ruff analysis and source validation.

## v1.0.03 Alpha, Regression Repair 4

- Removed the Preferences sidebar, its section buttons, divider, Close action, widget class, and dedicated styles.
- Expanded Preferences, Downloads, and Guide content across the full application body.
- Moved authorized Preview settings beneath the main Preferences controls so they remain available without a separate sidebar destination.
- Replaced the right-side Media Player navigation action with Home whenever the consolidated Preferences page is active.
- Home returns directly to the Home GUI; Media Player returns in the same position after leaving Preferences.
- Smoothed the song-title progress overlay with a precise 16 ms playback clock and fractional clipping instead of discrete backend notification jumps and rounded clip widths.
- Added runtime and architecture tests for contextual navigation, complete sidebar removal, retained Preview settings, button relayout during navigation animation, and continuous music progress rendering.
- Passed 50 current tests, Ruff analysis, offscreen rendering, and source validation.

## v1.0.03 Alpha, Regression Repair 3

- Replaced continuous one-percent window rebuilding with a staged interface-scale transition.
- The scale slider now previews only its percentage while being dragged and commits after release.
- Scale preset buttons use the same animated transition.
- Added a smooth whole-window snapshot overlay with cubic easing while the live interface remains stable underneath.
- Deferred page geometry, typography, and global stylesheet regeneration until the final animation frame.
- Preserved the current window center where screen bounds allow and applied the final scale only once.
- Added runtime tests proving slider dragging does not resize the window, the final scale animates correctly, and only one expensive scale pass occurs.

## v1.0.03 Alpha, Regression Repair 2

- Replaced the default operating-system folder dialog with a custom Ghostblood folder navigator.
- The navigator expands from the Audio radio indicator and temporarily becomes the complete location-selection surface.
- Added Home, Up, and Roots navigation, an editable path field, a directory tree, Cancel, and Select Folder controls.
- Confirming or cancelling retracts the navigator back into the Audio indicator before the download flow continues or stops.
- Removed the former location mode, path field, system-dialog call, and transition code from the quality confirmation bar.
- Added runtime protections for expansion, selection, retraction, and the absence of a system folder dialog in the Home download flow.
- Passed 46 current source tests, Ruff analysis, source validation, and offscreen visual rendering.

## v1.0.03 Alpha, Regression Repair 1

- Fixed the Preferences Close button callback so it returns to Home without raising an exception.
- Removed the reintroduced Home message and Download Queue tab, panel, row widgets, animations, and styles.
- Kept the unified queue as internal download state rather than a second interface beneath the function bar.
- Restored the download-location button as a real operating-system folder picker.
- Added runtime protections for Preferences closing, folder selection, and the absence of the discarded Home panel.
- Passed 45 current source tests and rendered the Home page with prepared queue data without revealing a queue surface.

## v1.0.03 Alpha, Code Cleanup and Packaged Runtime Regression

### Handler architecture

- Reduced download handlers to `yt-dlp` and `gallery-dl`.
- Removed source-specific routing and website recognition from the application.
- Made every URL pass through the same ordered compatibility gauntlet.
- Added a private packaged handler runtime so the folder release no longer depends on separately installed handler executables.

### Media processing

- Added one shared audio-extraction service.
- Centralized FFprobe codec detection, output selection, FFmpeg stream copying, progress, cancellation, and cleanup.
- Closed Preview remuxer process streams deterministically after completion or cancellation.
- Added private FFmpeg and FFprobe installation to the Windows folder build.

### Download workflow

- Replaced separate download systems with one Download Queue.
- Unified single media, multiple URLs, grouped sources, progress, history, and cancellation.

### Interface

- Preserved the current compact OST player and removed the discarded extended player.
- Made Ghostblood the only visual system.
- Removed hidden compatibility widgets, obsolete aliases, and inactive interface trees.
- Consolidated Preferences, Downloads, Guide, and Whatâ€™s New into one page.
- Restored functional Preview authorization.
- Preserved Convert, Transfer, and Search as unlockable shared future-feature surfaces.

### Development and release separation

- Replaced update-number tests with feature-based tests.
- Centralized version strings in `ghostblood/version.py`.
- Added generated-file cleanup, source validation, runtime verification, and release manifests.
- Made the release verifier reject missing handlers, missing media tools, caches, tests, source files, and development logs.

### Regression

- Passed 43 current source tests.
- Exercised the real Qt interface offscreen across all current pages and multiple scales.
- Completed native PyInstaller builds for the GUI and private handler runtime.
- Launched the packaged GUI with the machine PATH emptied.
- Completed a real local media transfer and validation using only the bundled handler and media-tool runtime.
