# Architecture

## Download flow

1. The user submits one or more URLs.
2. Every normal GUI URL enters the shared `SourceResolver` before quality or location confirmation.
3. `SourceResolver` evaluates enabled resolver profiles and source-neutral direct or embedded media strategies, then returns one normalized `ResolvedSource` result with per-item capability evidence.
4. `queue_items_from_source()` expands every normalized media descriptor into exactly one `QueueItem`. A single source is therefore a one-item queue, while playlists and multi-file gallery sources use the same queue structure.
5. Gallery items retain the original collection URL for future refresh and a replaceable current retrieval target. Their logical `item_key` prefers stable extractor/source metadata such as item/file IDs or hashes; a normalized direct-URL hash is only a fail-closed fallback when no stronger identity exists.
6. After quality selection, normal GUI downloads create one `DownloadLocationPlan`. The location function-bar state owns that object while it is open. Browser navigation, artist edits, filename edits, and the displayed output preview all derive from the same state, and Confirm returns one plan snapshot.
7. The controller validates that location snapshot against the pending source, media mode, and queue size, creates the selected destination, and commits only intentional naming overrides. It does not reconstruct destination or naming state from separate UI strings.
8. After mode, quality, naming, and destination are known, `build_execution_plan()` combines one queue item with the requested output contract. The plan owns the exact target, handler, request context, live state, format selector/sort policy, processing steps, destination, and naming overrides.
9. `QueueRun` owns sequencing, destination resolution, progress aggregation, cancellation state, and queue counts. Normal single downloads use the same path as multi-item queues.
10. `DownloadWorker` receives the completed plan through `DownloadRequest`. gallery-dl can resolve gallery structure, but the canonical plan executes one exposed gallery target at a time through yt-dlp so one queue item cannot silently download an entire collection.
11. Non-preflight worker callers are normalized through `SourceResolver` and the same planning layer before execution.
12. If a previously resolved source becomes stale, the worker resolves the original URL again. A gallery refresh must rediscover exactly the same stable item identity; otherwise it fails closed. A successful refresh rebuilds the plan while preserving the original mode and quality contract.
13. Runtime, filesystem, merge, conversion, and other post-resolution failures do not trigger source refresh.
14. Each worker creates one private per-item staging workspace under Ghostblood application data. Transfer inputs, fragments, merged media, extracted audio, and other processing outputs stay there until finalization.
15. The downloader's exact final-path report is authoritative. If a handler cannot report a final path, the staging fallback succeeds only when exactly one plausible media file exists. Ghostblood never scans the user destination to guess the current output.
16. Pass 1 final stream verification runs against that staged final file. Only a verified file is published into the user destination; failed verification, failed publication, and cancellation remove the private workspace instead of deleting inferred destination files.
17. Download History stores the original user URL and stable gallery item identity, never a signed direct target or request headers. Quick and Custom Redownload resolve the original URL and rebuild the intended item plan before execution.
18. The workflow records completion, failure, or cancellation in Download History.

## Writable data boundary

Ghostblood has one writable application-data root and never treats the installation directory as user storage. Persistent application state is separated into `settings`, `history`, `profiles`, `logs`, and `site-sessions`. Replaceable or ephemeral state lives under `temporary` and `runtime`. Download destinations chosen by the user remain external media destinations rather than application resources.

Packaged `data` and OST content are immutable application resources. Source builds read them from the project resource tree; PyInstaller releases read them from the collected resource root. Runtime code does not create, hide, migrate, cache into, or otherwise mutate packaged assets.

## One private runtime boundary

Ghostblood has one media runtime model regardless of how the application is launched. Running `python main.py`, a development build, and the packaged Windows executable all resolve media components from the same Ghostblood-owned application-data sandbox.

The sandbox layout is:

- `runtime/profiles/yt-dlp/`
- `runtime/profiles/gallery-dl/`
- `runtime/tools/deno.exe`
- `runtime/tools/ffmpeg.exe`
- `runtime/tools/ffprobe.exe`

The two installed resolver profiles are `yt-dlp` and `gallery-dl`. FFmpeg and FFprobe are media-processing dependencies, and Deno is the private JavaScript runtime required by yt-dlp for current YouTube challenge solving. Direct media, HLS, DASH, and embedded-media discovery remain source-neutral resolver strategies rather than separate profiles. In the canonical Pass 3 execution path, gallery-dl discovers gallery structure and yt-dlp transfers one selected direct gallery item at a time.

Ghostblood never searches the operating-system PATH for these media components. `sandbox_which()` is the raw sandbox-management lookup, while `sandbox_ready_which()` is the execution lookup and returns a program only when its version probe satisfies `dependency_contract.py`. yt-dlp is explicitly given Ghostblood's compatibility-checked private Deno and FFmpeg locations. A missing or incompatible dependency is therefore a Ghostblood sandbox-health problem, not permission to silently use a machine-global program.

`dependency_contract.py` is the single product-owned compatibility manifest for all five private media dependencies. This source checkpoint accepts gallery-dl 1.32.10 or newer, yt-dlp 2026.08.19 or newer, and Deno 2.3.0 or newer. FFmpeg and FFprobe currently require a successful version probe without a numeric release floor. The minimums are compatibility floors, not a command to update every compatible install on every launch. Profile/channel update policy remains separate from execution eligibility.

A fresh distribution may contain zero profiles. An empty `ProfileStore` is valid and stays empty until Initial Setup or an explicit bootstrap/update operation installs a profile. The shared setup primitive installs Deno, FFmpeg, FFprobe, and selected profile channels into the same sandbox used afterward for resolving, Preview, downloading, extraction, and updating. Initial Setup treats a below-floor executable the same as any other runtime repair condition, so Home is not given an incompatible handler or tool. The selected profile executables and profile registry remain one transaction: if any profile step fails, the pre-setup profile directories and registry are restored. Successfully installed shared runtime dependencies may remain so the next setup attempt does not need to download them again.

The current product has no runtime migration mode. Startup never scans pre-Reliquary application data, `handler-updates`, older packaged handler/media-tool folders, or neighboring installations. Only the current `runtime` sandbox can supply active media executables. Older profile schemas are not inferred into current profiles; Initial Setup or an explicit current bootstrap/update operation installs the supported profiles.

Before the sandbox root is published for use, Ghostblood first checks `recovery/active-update`. If an update transaction reached the mutation boundary but did not publish its durable commit marker, Ghostblood restores the exact pre-update snapshot before any runtime lookup is exposed. A committed marker preserves the new state and only cleans the stale journal. After that transaction boundary, a missing or invalid active executable is restored from a verified `.previous` copy or, when necessary, from its SHA-256 verified component-level Last Known Good copy under `recovery/last-known-good`. Known current staging directories and metadata temp files are then removed. The active runtime is never recovered from system PATH or an older installation.

## Profile update boundary

The `update` action password checks sandbox health before profile channels. Missing or incompatible private Deno, FFmpeg, or FFprobe components can be repaired into `runtime/tools` through staged download and verification. Runtime activations and selected profile updates use the shared durable `UpdateTransaction` layer. Every protected executable, metadata file, and profile-registry target is snapshotted before mutation. Multi-profile updates are all-or-nothing, and the transaction commits only after all selected executables satisfy the central compatibility contract and the registry is written successfully. Only compatible active components are copied to component-level Last Known Good storage before replacement, and recovery will not reactivate a copy that falls below the current build's floor. Installers first verify that Ghostblood can write to its private runtime folder. Network transfers use bounded retries, and known-size downloads must complete their reported byte count before verification or activation.

Supported profile channels are:

- yt-dlp: Stable, Nightly, Master
- gallery-dl: Stable, Dev / Nightly

The updater presents the installed channel/version and the newest version discovered for every available channel. If the newest build for a channel is the exact build already installed on that channel, its choice is disabled and marked Current. Alternative channels remain explicit choices and are never selected automatically.

Update and runtime downloads use measured transferred bytes. If a remote server does not provide a trustworthy total, the progress track remains indeterminate rather than displaying a fabricated percentage. Verification and activation are named stages rather than invented progress amounts.

## Resolver and handler boundary

Website identity is not part of application routing. No domain is assigned a special top-level workflow. Every URL passes through the same ordered compatibility process.

After handler resolution and static embedded-media traversal are exhausted, unresolved HTML players may enter one bounded dynamic discovery stage. A hidden Edge or Chrome (no window, throwaway profile) observes the requests produced when the page's own JavaScript runs, then returns candidate URLs to `SourceResolver`. The browser does not download media and does not select an executor. Every observed candidate must still pass Ghostblood's normal direct-media, HLS, DASH, authentication, and DRM classification before the execution planner can use it.

Dynamic discovery is source-neutral and lazy. It has no host registry, no website-specific production branches, and does not initialize for sources already resolved by yt-dlp, gallery-dl, direct media, manifests, or static embed parsing. `dynamic-media` is diagnostic evidence rather than a final resolver method.

Handler subprocesses are monitored while they locate media. A live process that produces no output changes the visible stage from `Locating media` to `Waiting for media response`. A sustained no-output stall reaches a real timeout and is terminated, so the GUI does not imply indefinite productive work.

## Application and interface boundaries

- `pages.py` owns Home and the shared visual primitives used by the current interface.
- `preferences.py` owns the Preferences, Downloads History, Maintenance, and Guide surfaces.
- `video_player.py` owns the Reliquary media player, composited video canvas, Mini Player, and full-screen player surfaces.
- `chrome.py` owns the custom title bar, navigation panel, body background surface, title controls, and interface-scale transition overlay.
- `window.py` owns application-level page coordination, global shortcuts, unlock state, Preview coordination, scaling, background selection, application confirmations, and profile/runtime update UI coordination.
- `download_controller.py` supplies `DownloadWorkflowMixin`, which owns source inspection, download setup, queue execution, history/redownload actions, Download Complete actions, and download progress lifecycle.

Global keyboard navigation is coordinated in `GhostbloodWindow.eventFilter()`. Escape is reserved for application navigation: non-Home destinations return directly Home, while Home quits immediately when no application status/notice extender is active. Shift+Escape is the immediate restart shortcut. Ghostblood reserves neither Ctrl+R nor Ctrl+X. F11 remains separate as the media-player full-screen control.

Guide is intentionally not part of the Preferences `QScrollArea` content tree. `PreferencesPage.info_container` is a fixed sibling viewport parented directly to the page, while General, Downloads, and Maintenance remain inside the shared scroll shell. Switching to Guide hides the scroll shell and reveals the fixed Guide viewport, so Guide has no inherited vertical range or wheel position.

The profile-update panel is horizontally centered against the complete Ghostblood frame. Its radio indicator and connector remain the visual expansion origin but do not participate in panel X positioning. Download cancellation completion remains in the active download-progress panel's message area instead of creating a second notice surface.

Convert, Transfer, and Search remain lightweight future-feature contracts until their later implementation begins.

## Styling boundary

Ghostblood has one permanent appearance. `build_stylesheet()` returns one canonical stylesheet rather than constructing a generic layer and appending a separate Ghostblood override block.

## Preview boundary

- `PreviewResolver` uses the same `SourceResolver` as normal source inspection and download.
- After shared resolution, Preview asks the selected internal engine for the requested playable format and passes the resulting streams plus preserved headers/cookies to the proxy.
- `PreviewStreamProxy` remuxes resolved source streams into a temporary local HTTP stream without creating a preview media file.
- Proxy processes and pipes are closed on completion, client disconnect, cancellation, and shutdown.

## Site-session boundary

- `SiteSessionStore` keeps Ghostblood-owned cookies under application-local `site-sessions` storage in Netscape cookie-file format.
- Resolver HTTP requests and yt-dlp can consume the same private session state without requiring a globally configured downloader or browser profile at runtime.
- Authentication-required and expired-session states remain distinct from unsupported or unavailable media.
- DRM-protected manifests stop at the resolver boundary. Ghostblood does not implement DRM circumvention.

## Packaging boundary

The source checkpoint contains application code, current tests, build tools, and documentation. The final PyInstaller folder release contains the Ghostblood application, its Python/Qt runtime dependencies, visual assets, and OST assets. Packaged resources are read-only: runtime code does not create directories, alter attributes, or write caches inside the release. The release intentionally contains no yt-dlp, gallery-dl, Deno, FFmpeg, or FFprobe media runtime. Those components belong to the application-data sandbox and are installed by Initial Setup or explicit sandbox repair/bootstrap.
## Startup/bootstrap contract

Before the main window is constructed, `startup_bootstrap.py` owns the current-product startup sequence. It proves the application-data, temporary-data, log, and private-runtime paths are writable; removes only stale Ghostblood-owned temporary/setup remnants; invokes strict current update recovery; publishes the single runtime root; validates current profile executables; initializes private dependency routing; and records `logs/startup-last.json`. Missing profiles and tools are not a startup error because Initial Setup intentionally owns first installation. An unreadable or unrecoverable active update transaction is startup-fatal and remains intact for recovery rather than allowing Home to use uncertain runtime state.
## Download pipeline reliability

Download execution classifies failures before source-refresh or fallback decisions. Runtime executable failures, destination filesystem errors, merge/conversion failures, and other post-resolution processing errors are terminal download failures and are never converted into authentication, challenge, or media-unavailable states. SourceResolver has a dedicated runtime-failure state and stops trying alternate resolver methods when the private runtime itself is broken.

yt-dlp transfer records are coalesced to a bounded UI cadence. Transfer percentages reserve final completion for the completed media artifact, while normal yt-dlp post-processing output keeps the existing Home progress surface on explicit merge, extraction, conversion, fixup, move, and finalization stages.

A successful downloader exit is reconciled against both explicitly reported output paths and the filesystem delta captured before the download began. Reconciliation excludes incomplete and sidecar files, penalizes yt-dlp component names such as `.f137`, prefers mode-appropriate final media, and returns a real failure if no non-empty final media artifact exists.

