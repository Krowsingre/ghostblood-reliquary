# v1.2.2 Alpha - Pass 3 dynamic target qualification

Pass 3 extends the generic JavaScript media-discovery foundation from v1.2.2 Pass 2. Runtime observation now qualifies all bounded downloadable candidates instead of returning the first valid request, records distinct logical targets with duration/title/thumbnail/resolution metadata where available, and groups conservative quality variants without changing executor authority. The established Ghostblood status flow is preserved with the approved wording updates: `Delving beyond the veil`, `Preparing ritual`, `Summoning target`, and `Binding the ghostblood`. Target-selection UI is intentionally reserved for Pass 4. See `docs/PASS3_DYNAMIC_TARGET_QUALIFICATION.md`.

# v1.2.2 Alpha - Pass 2 generic dynamic media discovery

Pass 2 added the source-neutral page observation fallback (now run in a hidden Edge or Chrome, not an embedded engine) for media exposed only after JavaScript executes. Existing yt-dlp, gallery-dl, direct media, HLS/DASH, static HTML, and recursive iframe paths remain ahead of that fallback. See `docs/PASS2_DYNAMIC_MEDIA_DISCOVERY.md`.

# v1.2.1 Alpha - Pass 38 final Explorer acceptance and cleanup

Pass 38 freezes the opaque owned-viewport architecture proven by the native Windows Pass 36 diagnostic and made permanent in Pass 37. The Course Builder Explorer bridge/host remain unchanged; no alternate Explorer host is reintroduced. The Windows gate now uses one canonical final report, adds real top-level-window movement to native acceptance, and statically rejects the superseded raw-HWND, `WA_DontCreateNativeAncestors`, `QWindow/createWindowContainer`, direct-mode-switch architectures from production. See `docs/PASS38_FINAL_EXPLORER_ACCEPTANCE.md`.

# v1.2.1 Alpha - Pass 37 opaque Explorer viewport integration

Pass 36's Windows A/B diagnostic confirmed that the unchanged Course Builder Explorer host renders correctly when it is moved out of Ghostblood's translucent top-level child-composition path. Pass 37 makes that confirmed arrangement the only production Windows browser path: the function bar keeps a normal Qt placeholder, while a frameless opaque owned viewport is aligned over it and contains the unchanged Course Builder native host. The diagnostic direct-child mode and launchers are removed. See `docs/PASS37_OPAQUE_EXPLORER_INTEGRATION.md`.

# v1.2.1 Alpha - Pass 36 opaque Explorer viewport diagnostic

Pass 36 isolates the remaining blank Windows Explorer problem without changing the Course Builder host/bridge again. Normal launch now uses a frameless opaque owned viewport for Explorer while `GHOSTBLOOD_EXPLORER_HOST_MODE=direct` reproduces the prior translucent-child arrangement. The purpose is to prove or reject the top-level composition hypothesis on native Windows before full integration. See `docs/PASS36_OPAQUE_EXPLORER_VIEWPORT_DIAGNOSTIC.md`.

# v1.2.1 Alpha - Pass 35 media workflow regression acceptance

Pass 35 verifies the Pass 33 stable-item identity and Pass 34 executor-authority corrections against an Audiochan-shaped regression fixture using the original failing URL. A changing direct media URL must keep the same logical `item_key`; gallery-dl-owned media must execute through gallery-dl against the durable source URL with an exact `--range` selector; and Audio/Video compatibility remains a separate media contract. A live non-publishing probe is included at `tools/verify_pass35_media_source.py` for native/current-network acceptance. No Audiochan-specific production routing was added, and the unresolved blank Windows Explorer/function-bar issue is intentionally untouched. See `docs/PASS35_MEDIA_WORKFLOW_ACCEPTANCE.md`.

# v1.2.1 Alpha - Pass 34 executor authority recovery

Pass 34 restores the approved resolver/executor boundary. gallery-dl results stay gallery-dl-owned by default instead of being automatically handed to yt-dlp. Exact per-item safety is preserved by carrying the current 1-based gallery file index into the execution plan and invoking gallery-dl with `--range` against the handler-owned source URL. The stable `item_key`, transient direct URL, and current collection position remain separate, so refresh can change a direct URL or reorder a collection without changing which logical media item was selected. Embedded gallery sources also preserve the actual frame/source URL that gallery-dl recognized. The old gallery-dl segmented-direct acceleration path is removed because it bypassed the same handler authority after resolution. Audio/Video validation, staging, final stream verification, and publication remain unchanged. No Audiochan-specific production branch is present, and the blank Windows Explorer issue is intentionally untouched. See `docs/PASS34_EXECUTOR_AUTHORITY.md`.

# v1.2.1 Alpha - Pass 33 resolver identity recovery

Pass 33 restores the approved distinction between the original source URL, the logical identity of a media item, and the current resolved retrieval URL. Gallery items now prefer stable extractor-provided IDs/hashes for `item_key`; the direct CDN URL is replaceable refresh state rather than the item's primary identity. New identities use a `v2:` prefix, while older unversioned history keys retain a bounded compatibility match. Executor selection is intentionally unchanged until Pass 34, and no Audiochan-specific production branch is present. The blank Windows Explorer issue is also untouched in this pass. See `docs/PASS33_RESOLVER_IDENTITY_RECOVERY.md`.

# v1.2.1 Alpha - Pass 32 Course Builder Explorer acceptance candidate

Pass 32 keeps the Course Builder v1.2.2 Explorer host introduced in Pass 30 and the Ghostblood lifecycle integration from Pass 31. It does not redesign the native host. The Windows-only acceptance gate now captures the actual desktop pixels inside the Explorer rectangle, validates the direct Win32 hierarchy and visibility of the host and `SHELLDLL_DefView`, proves the native host remains outside Ghostblood's graphics-effect subtrees, and writes `windows-native-validation\pass32-explorer-acceptance.json`. This source can be regression-verified cross-platform, but visible Explorer rendering is accepted only after that strict suite runs on an interactive Windows desktop. See `docs/PASS32_COURSE_BUILDER_EXPLORER_ACCEPTANCE.md`.

# v1.2.1 Alpha - Pass 31 Ghostblood Explorer lifecycle integration

Pass 31 keeps the known-good Course Builder v1.2.2 Explorer bridge and Pass 30 host unchanged and completes the Ghostblood-specific integration around them. The native host remains a direct child of `GhostbloodWindow`, while the function-bar browser widget remains a normal Qt placeholder. Ghostblood now watches the full ancestor chain so card recentering, scaling, show/hide transitions, and browser collapse/expand continuously remap that top-level native host to the placeholder rectangle. A genuine native initialization failure is terminal for that location-state instance, preventing later layout events from resurrecting an empty native host over the fallback.

Native Shell folder selection now updates the canonical download-location plan and live path preview, navigation button state tracks Back/Forward/Up availability, `This PC` remains a transient Shell surface rather than becoming a download destination, and native path-focus/Escape handling is returned to Ghostblood, including Shift+Escape restart. Pass 32 remains the native Windows acceptance and cleanup pass. See `docs/PASS31_GHOSTBLOOD_EXPLORER_INTEGRATION.md`.

# v1.2.1 Alpha - Pass 30 Course Builder Explorer host transplant

Pass 30 stops redesigning Ghostblood's Explorer host and ports the working LMS Course Builder v1.2.2 implementation instead. The Course Builder `WindowsExplorerBrowserBridge` is copied unchanged, including OLE initialization, Shell pane visibility, native client-rectangle sizing, selection synchronization, and cleanup. Its native `WindowsExplorerBrowserHost` is also ported with only Ghostblood import/naming adaptation and retains the known-good `WA_NativeWindow` QWidget host model.

Ghostblood's browser rectangle is now only a normal Qt placeholder. When the download-location state opens on Windows, that placeholder creates the Course Builder host as a direct child of the top-level Ghostblood window and maps it over the browser rectangle. Explorer is therefore no longer hosted beneath `download_card` or `frame`, both of which use `QGraphicsDropShadowEffect`. Pass 29's `QWindow` / `createWindowContainer()` architecture is removed. This is adaptation pass 1 of 3: the core host transplant is complete, while Pass 31 will finish Ghostblood-specific navigation and geometry/lifecycle integration and the following pass will perform native Windows acceptance. See `docs/PASS30_COURSE_BUILDER_EXPLORER_PORT.md`.

# v1.2.1 Alpha - Pass 29 dedicated QWindow Explorer host

Pass 29 discards Pass 28's mixed native/non-native QWidget hosting model. `WindowsShellFolderBrowser` remains an ordinary QWidget, while a dedicated `QWindow` is embedded inside it with `QWidget.createWindowContainer()`. `IExplorerBrowser` is initialized against that QWindow's HWND only. Ghostblood no longer forces the browser QWidget native, prevents ancestor promotion, or rewrites Qt ancestor window styles. Qt owns the native-container boundary, while Explorer uses local client coordinates inside the dedicated QWindow.

The Windows-native acceptance suite now verifies HWND ownership, requires a `SHELLDLL_DefView` descendant beneath the QWindow host, confirms that host is embedded beneath the real frameless/translucent `GhostbloodWindow`, and retains visible-pixel navigation checks. This environment cannot execute the native Windows assertions, so Pass 29 is source-verified here but still requires Windows runtime acceptance. See `docs/PASS29_QWINDOW_EXPLORER_HOST.md`.

# v1.2.1 Alpha - Pass 28 Qt-owned Explorer viewport and visible-rendering validation

Pass 28 removes the raw Win32 Explorer overlay introduced in Pass 21. The Windows Shell view is now initialized directly inside the lazy `WindowsShellFolderBrowser` QWidget's own native HWND, with `WA_DontCreateNativeAncestors` preventing intentional native promotion of the surrounding function-bar hierarchy. Explorer uses local client coordinates only, while Qt owns host visibility, movement, resize, and destruction. The host and its actual Win32 parent receive child-clipping styles so the Shell child view and Ghostblood's translucent composition do not paint over one another.

The Windows-native acceptance test now uses the real frameless, translucent `GhostbloodWindow` and the real controller path rather than a generic `QWidget` plus a controller harness. It also captures the browser region before and after a controlled folder navigation and requires the visible pixels to change. COM initialization, a valid HWND, and an available `IFolderView2` are no longer sufficient by themselves. This environment cannot execute that native Windows rendering assertion, so the final Windows gate is still required before the viewport is called runtime-verified.

# v1.2.1 Alpha - Pass 27 workflow/runtime failure-path acceptance gate

Pass 27 closes the verification gap that allowed the location browser and dependency repair architecture to be tested in isolation rather than through the failure path that exposed the bug. The Windows-native gate now drives the real download workflow into location selection, requires the native Explorer host, changes the canonical artist/filename plan, confirms that same plan back into the controller, and separately proves that an incompatible gallery-dl is selectively repaired by Initial Setup. A focused Windows checklist covers the original Audiochan `KeyError: 'created_at'` case. This pass adds verification and cleanup only; it does not add an Audiochan-specific workaround or a second download path.

Native Windows acceptance still has to be executed on Windows 10/11 before the issue can be called runtime-verified.

# v1.2.1 Alpha - Pass 26 dependency compatibility contract

Pass 26 replaces existence-only runtime health with one product-owned dependency compatibility contract for Ghostblood's private media stack. `ghostblood/dependency_contract.py` now defines the accepted floors for yt-dlp, gallery-dl, and Deno while keeping FFmpeg/FFprobe on successful probe validation. A runnable executable that is below this build's compatibility floor is no longer execution-ready. Startup and Initial Setup therefore repair an incompatible private runtime before Home can use it, the profile updater and runtime installer validate the same contract before and after activation, and Last Known Good recovery refuses copies that no longer satisfy the current build. Execution paths use compatibility-aware sandbox resolution, so an outdated binary cannot be selected merely because it exists. This is a product-wide dependency fix, not a site-specific extractor workaround.

Current minimum accepted versions for this source checkpoint are gallery-dl 1.32.10, yt-dlp 2026.08.19, and Deno 2.3.0. Native Windows startup/update acceptance remains part of the final validation pass.

# v1.2.1 Alpha - Pass 25 canonical download-location plan

Pass 25 makes the location function-bar state own one structured `DownloadLocationPlan`. Source identity, media mode, resolved artist/title metadata, original and edited naming values, destination directory, and the path preview now travel together. Browser navigation and metadata edits update that same state, and Confirm submits one snapshot to the controller. The controller validates that snapshot against the still-pending queue before launch instead of receiving and reconstructing three separate location strings. Windows-safe path normalization is shared by preview and naming logic. Native Explorer hosting and dependency management are unchanged.

# v1.2.1 Alpha - Pass 24 canonical download-location workflow

Pass 24 removes the legacy branch that allowed a normal download to skip the location function-bar state and launch directly into the stored/default folder. After quality selection, every normal download now enters the same location state, with the configured default folder used only as its starting location. The obsolete `Confirm Download Folder` switch is removed from runtime behavior; Preferences keeps the folder chooser as `Default Download Folder`. This pass does not change the native Explorer implementation or the gallery-dl runtime/dependency layer.

# v1.2.1 Alpha - Pass 22 Explorer viewport and destination-path foundation

Pass 22 implements the first half of the approved download-location redesign. The native Shell bridge now calls `IExplorerBrowser::SetRect` with the correct ABI and uses the real Windows Details view constant; Windows validation must obtain a current Explorer Shell view rather than accepting an empty native host. The location function bar uses compact Explorer-style Back / Forward / Locations / Up navigation beside the existing Ghostblood path field. The bar widens and recenters for this state so the established path field keeps useful width. For a single-item download, the path field now includes the current filename and renders that filename portion in red. Artist/filename boxes and live metadata-to-path synchronization remain Pass 23 work.

# v1.2.1 Alpha - Pass 21 raw Win32 Explorer viewport isolation

Pass 21 corrects the native-window compositing failure exposed by the Windows download-location screenshot. The function bar, `download_card`, `DownloadLocationBar`, and browser placeholder remain ordinary Qt widgets. On Windows only the white Explorer viewport is native: a dedicated raw Win32 child HWND is created beneath Ghostblood's existing top-level HWND after the location state opens, positioned to the Qt placeholder rectangle, and destroyed when the state closes. This removes the `WA_NativeWindow` child that could duplicate or clip the function-bar rendering while preserving the approved Pass 18 layout and the Pass 20 launch-safe lazy lifecycle.

# v1.2.1 Alpha - Pass 19 native Explorer validation candidate

Pass 19 hardens validation for the Pass 17-18 function-bar folder browser without redesigning the approved UI. The Windows release gate now requires a real `IExplorerBrowser` host to initialize and navigate under the normal Windows Qt platform; silently falling back to the development Qt tree fails this required test. Native Shell initialization also exposes stage-specific diagnostics so a Windows failure can be traced instead of hidden by fallback behavior. See `docs/PASS19_WINDOWS_EXPLORER_VALIDATION.md` for the manual acceptance checks.

This source is a validation candidate until those checks run on native Windows.

# v1.2.1 Alpha - Pass 18 function-bar browser UI integration

The Pass 17 native Windows Explorer Shell host now follows the approved Ghostblood function-bar browser states. The current-folder label beside Home/Up/Roots is removed; that area is blank unless artist metadata is missing, when it displays `Artist information not found`. Home, Up, and Roots now use larger browser-style Ghostblood controls with dedicated glyphs. The native folder browser can be hidden with an upward-caret `Hide folder browser` control and restored with a downward-caret `Browse folders` control. Hiding the browser shrinks and recenters the same function bar while preserving the selected path and any artist/rename fields. Confirm and Cancel keep the existing folder-selection data contract.

# v1.2.1 Alpha - Pass 17 function-bar Windows Shell browser architecture

Home's download-location step is a state of the canonical function bar rather than a radio-derived extender. On Windows, Ghostblood embeds the native Explorer `IExplorerBrowser` Shell view directly inside that function bar while preserving folder selection, artist override, optional filename override, Confirm, and Cancel. The older custom picker remains only for separate Preferences reuse and non-Windows fallback testing.

# v1.2.1 Alpha - Pass 16 quality-tab centering

The integrated quality tab keeps its approved 488-logical-pixel width and existing height. When the tab opens, Ghostblood shifts the whole function bar down by half the tab's visible height so the tab + function bar are centered together. Closing the tab restores the ordinary centered function-bar position. The unknown media-type message now reads `Target found, type unknown.`

# v1.2.1 Alpha - Pass 15 integrated quality tab

Quality selection now uses a custom in-window tab instead of the native combo-box popup. The selected quality remains in the same 488-logical-pixel path-field geometry inside the centered function bar, while the options list rises behind the function bar at that exact same width. The full top section of the function bar remains in front, the approved rose selection highlight is preserved, and the field arrow flips upward while the list is open.

# v1.2.1 Alpha - Pass 14 function-bar quality morph and URL attempt history

The quality step now uses the existing function bar as one transforming control: the URL/path field becomes the quality selector, `Choose download quality` appears in the canonical radio-indicator message area, and Confirm/Cancel remain in the lower-right action area. The function-bar shell stays centered. The previous mouse-event lock on the quality controls is removed.

Home also gains session URL-attempt navigation beside the path field. A half-X Up control sits above the plus and a half-X Down control below it at equal spacing. Only URLs actually submitted through Download/Record enter this navigation history; ordinary typing/editing does not. Up moves backward through attempts and Down returns toward the current blank path field.

# v1.2.1 Alpha - Pass 13 function-bar state correction

The quality-selection morph now owns the lower function-bar row for its entire active and transition state, so Audio/Video cannot reappear during a shared UI refresh. The Home primary action also keeps the same bold typography when its label changes between Download, Continue, Cancel, Stop, Record, and Preview. Media resolution and download execution behavior are unchanged from Pass 12.

# v1.2.1 Alpha - Pass 12 handler-authority recovery

Ghostblood now keeps the entered URL visible through source probing and terminal Target not found states, with the same Cancel styling throughout. For gallery-dl sources, failure to pre-enumerate a direct media URL no longer means the source is absent: a successful gallery-dl simulation permits handler-backed execution of the original URL inside private staging. Multiple actual media outputs still fail closed, and every published result must pass the existing output contract and ffprobe verification.

# v1.2.1 Alpha - Pass 11 gallery resolver repair

gallery-dl structured resolver output is now read from stdout independently of stderr diagnostics, so warnings cannot invalidate valid JSON media records. The broken synthetic --print sentinel fallback has been removed and replaced with a bounded --dump-json item probe using gallery-dl's own file-message records. Exactly one opaque item may remain handler-backed; multiple opaque items still fail closed. The locked Target not found. state now uses Cancel rather than Okay and returns the same function bar to normal while preserving the URL.

# v1.2.1 Alpha - Pass 10 handler-backed source fallback

When Ghostblood finds a source that gallery-dl can enumerate but cannot expose as a direct media URL, it now distinguishes a single safe handler-backed item from an ambiguous collection. A single item may execute through gallery-dl against the original source URL; multiple opaque items still stop before download. Source/planning failures remain in the existing radio-status display as `Target not found.` with the normal primary button changed to `Okay`, and the function bar returns to its normal state only after acknowledgement.

# v1.2.1 Alpha - Pass 9 function-bar quality morph

Download quality selection now reforms the lower row of the existing centered Home function bar instead of opening a second dark bar below it. The URL field stays in place; Audio/Video and Download are replaced by the quality selector with Confirm and Cancel, then restored when the step ends. The function-bar shell itself is not animated or repositioned by this transition.

# v1.2.1 Alpha - Pass 8 inline capability state

Capability uncertainty now stays inside the same radio-status display used during source resolution. If Ghostblood resolves the source but cannot identify either media stream type, the display reads `Source confirmed, type unknown.` and the existing Download button becomes `Continue`. No separate media-capability confirmation panel is opened. Partial Audio/Video capability warnings use the same inline surface, and final stream verification remains mandatory after any conditional attempt.

# v1.2.1 Alpha - Pass 7 radio-status integration

Source resolution now presents one themed three-stage sequence before quality and location selection: Probing beyond the veil, Tracing essence resonance, and Host signature confirmed. Internal resolver/profile names are not shown in those user-facing statuses. Media capability warnings use the existing radio-indicator extender rather than modal capability popups. Audio, Video, and combined signature messages distinguish confirmed absence from unconfirmed capability, and confirmed silent video requires an explicit Continue before setup proceeds. The output contract, execution planning, private staging, final ffprobe verification, and publication workflow are unchanged.

# v1.2.1 Alpha - Pass 6 Windows validation candidate

The five-pass media workflow redesign is now prepared for its required native Windows acceptance pass. The Windows build gate derives its release filename from the canonical version module, requires the PySide6 GUI/profile suites and isolated real local-media end-to-end suite to run with no skips, and writes machine-readable validation reports. The previously stale v1.1.0 Windows release filename has been removed.

This source is not yet a completed Pass 6 validation result because the current environment is not Windows and cannot install or run PySide6 here. Complete BUILD_AND_TEST_WINDOWS.bat and docs/WINDOWS_VALIDATION_PASS6.md on native Windows before marking Pass 6 complete.

# v1.2.1 Alpha - workflow Pass 5

The media workflow redesign now carries one requested-output contract from resolution through planning, isolated staging, verification, publication, history, queue completion, and redownload. Final verification records a sanitized description of the produced media so history can distinguish what was requested from what was actually created. Handler and post-processing progress stays below 100 percent until the verified file has been published. Gracefully stopped live recordings remain successful preserved outputs rather than cancellations, and queue outcomes that fail before worker startup are no longer omitted from history.

This completes coding Passes 1 through 5. The build remains alpha until the separate native Windows validation pass exercises packaged tools, real remote downloads, playback, folder actions, cancellation, live stopping, and failure handling.

# v1.2.1 Alpha - workflow Pass 4

Each queue item now downloads and processes inside its own private staging workspace. Ghostblood identifies one exact final staged file, verifies its real streams against the requested Audio or Video contract, and only then publishes that file into the selected destination. Existing destination files are never used to infer the current result, and cancellation cleanup never scans the destination for files to remove.

The staging workspace normally lives under Ghostblood's application-data `temporary` directory, preserving the single sandbox workflow. yt-dlp final-path reports are used directly; a compatibility fallback is allowed only when the private workspace contains exactly one plausible media output. Ambiguous or unverified outputs fail without publication. Pass 5 remains responsible for the final UI, history, and integration-test consolidation. Version remains v1.2.1 Alpha.

# v1.2.1 Alpha - workflow Pass 3

Ghostblood now converts every resolved media item into one execution plan before transfer. Single downloads, queues, redownloads, and source refresh use the same planning layer. gallery-dl may discover a collection, but each exposed media file becomes its own queue item and yt-dlp executes only that chosen direct target. Expiring gallery URLs are rebound only when the refreshed source contains the same stable item identity; otherwise the download stops rather than selecting a different file.

The plan preserves the requested Audio/Video contract, quality preference, destination, request context, live state, format-selection policy, processing steps, and naming overrides. Final stream verification from Pass 1 remains mandatory. Pass 4 staging is not included, so final-output reconciliation still operates against the destination filesystem and rejected outputs may remain on disk.

# v1.2.1 Alpha � workflow Pass 2

Source resolution now reports per-item audio/video capabilities through one common normalization stage. Unknown sources are inspected; known mismatches stop before setup and inconclusive sources require an explicit choice to attempt downloading. Final stream verification remains mandatory. File extensions alone are not treated as proof.

This is the second incremental pass, not the complete workflow redesign. Gallery multi-file execution and execution-plan consolidation remain Pass 3; rejected outputs still remain on disk pending Pass 4 staging. Version remains v1.2.1 Alpha.

# v1.2.1 Alpha � workflow Pass 1

Completed outputs must pass mandatory stream verification before success. Audio permits cover art but no moving video; Video requires video and permits silence. Quality is a preference, not an exact guarantee. Container is source-dependent. This verifies inspectable streams, not complete decoding or source completeness. Rejected files remain on disk. This release retains alpha status.

Launch Update 52 keeps the mirrored flavor-text ellipsis on one continuous animation cadence across phrase changes. The flavor phrase can advance through all three startup lines without resetting the dot phase; the ellipsis is cleared only when startup reaches the final `UNSEAL THE RELIQUARY` ready state. Update 51 footer disintegration remains unchanged in this pass.

# Ghostblood Reliquary

Ghostblood Reliquary is a Windows desktop media utility with one internal download queue, automatic handler fallback, Audio and Video modes, Preview, Download History, and a compact unlockable OST player.

Guide topics for secret or peripheral features appear only after the corresponding feature is unlocked. Preferences is not a Guide topic.

## Current architecture

- Startup is a real expanded state of Ghostblood's shared function-bar system, not a rendered splash image. Normal startup builds the main `GhostbloodWindow` first and renders launch as a transparent child overlay inside that same native window, so the exact live Home `BodySurface` is the one and only background instance and Windows exposes only one taskbar/application window from the first launch frame through the final handoff. There is no launch OS/title bar; only the same `TitleControlButton(CLOSE)` used by Home remains in the exact Home close-control position. GHOSTBLOOD uses a cleaned ten-letter alpha mask, RELIQUARY uses mathematically mirrored flanking ornaments plus a cleaned subtitle mask with the stray staff above the Q removed, and `unseal. retrieve. preserve.` occupies the exact Home footer/version rectangle in small caps before morphing continuously into the live version information during handoff. The percentage-free progress material and dark empty channel share one native coordinate system with the clean frame, and the completed bar fills its interior without overrunning it. The separate button beneath owns the three loading flavor lines before becoming `UNSEAL THE RELIQUARY`; hover feedback is clipped to the button artwork rather than painting a rectangle around it. On Unseal, only launch widgets collapse away; the live Home background never changes, fades, or gets replaced. The button contracts into a selected radio, the radio moves to the exact live Audio position, becomes the real selected Audio indicator, and the real Home function bar expands outward from it. Update/revert controls remain absent until their real availability conditions exist.
- Every submitted URL enters the same Ghostblood Source Resolver before quality or location confirmation.
- The resolver returns one normalized media-source result and one normalized failure state regardless of which internal engine succeeds.
- The active resolver engines are `yt-dlp` and `gallery-dl`; direct media, HLS/DASH, and embedded-media discovery are source-neutral resolver strategies rather than separate website workflows. The canonical execution plan uses yt-dlp for one exact media item at a time; gallery-dl supplies gallery structure and direct targets rather than authorizing an opaque whole-collection transfer.
- Entering the action password `update` opens the radio-indicator profile updater. It checks `yt-dlp` Stable/Nightly/Master and `gallery-dl` Stable/Dev-Nightly, lets the user choose a channel separately for each profile, and requires confirmation before installing anything.
- Ghostblood has one private application-data runtime sandbox for every launch. Profiles live under `runtime/profiles` and Deno/FFmpeg/FFprobe under `runtime/tools`; source and packaged launches use the same exact locations and never fall back to system media tools. Packaged `data/` and OST resources are read-only application assets and are never created, hidden, migrated, or modified at runtime.
- A fresh distribution contains zero media profiles and zero media runtime tools. On a normal first launch, Initial Setup runs before Home is exposed and installs Ghostblood-owned Deno, FFmpeg, FFprobe, plus Stable yt-dlp and gallery-dl into the same private sandbox. Setup completion is derived from the actual verified components rather than trusting a marker, so an interrupted or partial setup resumes only what is still missing. Runtime components that verified successfully can be retained across a later profile-network failure, while profile executables, metadata, and the profile registry commit as one durable transaction. `setup/initial-setup.json` records the latest running, failed, or complete setup state. Automated smoke/screenshot modes deliberately skip network installation so release validation remains deterministic.
- Startup runs through one bootstrap coordinator before Home is constructed. It preflights Ghostblood-owned writable storage, removes only stale Ghostblood temporary/setup remnants, performs strict interrupted-update recovery, publishes the one private runtime, validates current profile readiness, initializes dependency routing, and writes `logs/startup-last.json`. A corrupt update journal blocks runtime publication instead of exposing mixed state; a fresh zero-profile/zero-tool install remains valid until Initial Setup. Current startup never scans or imports pre-Reliquary app-data, `handler-updates`, or media-runtime files from older application folders.
- The `update` surface shows the installed version and newest available version for each channel, disables a channel when its newest build is already installed, and uses a real byte-driven progress track. Selected profile updates now commit as one transaction, with persistent verified Last Known Good copies retained before replacement.
- The resolver result is carried into the queue with per-item capability, request-context, format, and identity data. A shared execution plan then selects the exact transfer target and handler. For gallery sources, gallery-dl remains the resolver while yt-dlp executes the selected direct item. Preview continues to use the shared resolver result.
- Download failures are classified before fallback logic. Private-runtime, filesystem, merge, conversion, and other post-resolution failures remain terminal download errors, while only genuinely stale or unsupported source conditions can trigger source refresh. Resolver runtime failures also stop the fallback chain immediately.
- yt-dlp chunk progress is coalesced before reaching Qt, and byte-transfer completion is capped below final completion until Ghostblood sees post-processing finish and reconciles a real output file. Merge, extraction, conversion, fixup, move, and finalization stages remain visible through the existing Home progress surface.
- Each download item uses a private staging workspace. Ghostblood accepts an exact downloader-reported final path, or a single unambiguous media fallback inside that workspace, verifies the staged file, and only then publishes it into the selected destination.
- A single URL is a one-item internal queue.
- Multiple URLs and grouped sources use the same inspection, progress, cancellation, history, and cleanup path.
- Queue state is not rendered as a separate tab or panel beneath the Home function bar.
- Launch Redesign Pass 3 hardens the startup handoff around live geometry: the main window is placed on the exact launch rectangle, Home targets are re-measured after first native show, the launch and Home Audio nodes share one canonical radio renderer, and launch components collapse into the stationary button while the supplied background fades without rescaling.
- Ordinary radio-derived Home extensions use one mirrored centering contract: while a message, progress, completion, or application-confirmation extender is attached to the canonical media radio node, that node shifts left by the same six-logical-pixel gap used by the external `+` control on the right. The launch handoff is intentionally separate: its selected temporary radio targets the exact normal Audio position and becomes that live Audio indicator before the Home function bar expands.
- Global navigation uses one keyboard contract: Escape from every non-Home destination returns directly to Home, Escape from Home quits immediately with no confirmation, and Shift+Escape restarts immediately with no confirmation. Ghostblood reserves neither Ctrl+R nor Ctrl+X, leaving those combinations available to focused/native controls. F11 remains the dedicated media-player full-screen toggle.
- Guide is a fixed no-scroll destination outside the shared Preferences scroll content. Its three-panel composition remains locked to the standard Reliquary body at every interface scale and cannot inherit General-page scroll position.
- Confirmed download locations use a function-bar browser state. On Windows the function bar hosts the native Explorer `IExplorerBrowser` Shell view directly inside Ghostblood; folder selection no longer grows from the Audio radio indicator. The native Explorer child is lazy-created only after that location state is active and is destroyed when the state closes, so it cannot participate in the startup launch handoff or remain attached during unrelated function-bar states.
- Interface scale changes preview their percentage while the slider moves, then animate the complete window through one smooth snapshot transition when committed.
- Audio extracted from downloaded media uses one shared FFprobe and FFmpeg service.
- Ghostblood is the permanent visual system.
- The approved marble backgrounds remain fixed while restrained 96-second overlay cycles supply resin sheen, faint occult parallax, intermittent subsurface red illumination, and sparse atmospheric haze. Background Motion controls both the main surface and the Preferences parchment immediately, persists between launches, and pauses while the application is inactive or minimized.
- Convert, Transfer, and Search remain unlockable lightweight future-feature surfaces.
- Preferences uses the approved parchment interface with an internal General, Downloads, and Maintenance sidebar.
- General uses immediate-apply Display, Downloads, and System groups. It contains interface scale, Background Motion, default download folder, quality confirmation, acceleration, completed-file validation, start-minimized behavior, and a locked-off update-check control. Enabled toggle pills are fully clickable, while intentionally disabled controls remain visibly muted and inert.
- Downloads preserves history filtering, export, URL copying, and quick or custom redownload. Redownload always resolves the stored original URL again so temporary streaming addresses are never treated as permanent history.
- Behavior contains compatible-download acceleration, interface scale, and unlocked Preview controls.
- Maintenance can clear history independently or safely remove Ghostblood-created temporary and cached data.
- Guide preserves the standard Reliquary window shape and uses the marble GUI background around three independent dark panels. The Getting Started topic retains the approved Add a URL, Choose Options, Download, and Enjoy steps, while its selector uses small-caps typography and a clearly marked hover state. What's New shows only the single most recent release entry.
- Convert, Transfer, and Search Guide topics remain absent until their corresponding features are unlocked.
- Reliquary video playback uses a composited `QGraphicsVideoItem` surface with the approved floating player capsule, separate cinematic seek line, packaged local control artwork, auto-hide behavior, Mini Player, and seamless full-screen transfer of the same active media session.
- The navigation bar shows Home on the right while that page is active, then restores Media Player on Home.
- The music-title progress overlay advances from a precise playback clock with fractional rendering rather than stepping between backend position reports.

## Run from source

Install only the application Python requirements, then run. Ghostblood does not use media tools from the development-machine PATH; its media profiles and dependencies belong to the same application-data sandbox used by the packaged build. A normal fresh launch now performs Initial Setup automatically before Home is exposed, installing any missing private runtime components and Stable download profiles. The `update` action continues to repair runtime components or change profile channels after setup.

```powershell
py -m pip install -r requirements.txt
py main.py
```

## Run the current regression suite

Run the real local media pipeline in its own process, then run the remaining suite offscreen:

```powershell
py -m unittest tests.test_local_media_e2e -v
set QT_QPA_PLATFORM=offscreen
py -m unittest discover -s tests -v
```

The local media test runs when both handlers, FFmpeg, and FFprobe are available. During the combined Qt suite, its duplicate pass is skipped intentionally to keep Qt Multimedia process state isolated.

## Build the Windows folder release

```powershell
build-windows-folder.bat
```

The Windows application build contains Ghostblood and its application dependencies/assets, but intentionally contains no media profiles or media runtime tools. Initial Setup/bootstrap installs yt-dlp, gallery-dl, Deno, FFmpeg, and FFprobe into Ghostblood's application-data sandbox. The build fails if the regression suite fails, if development files enter the release, or if any media profile/runtime executable is bundled into the application package.

## Project layout

- `ghostblood/`: application code
- `data/`: current visual and OST assets
- `tests/`: current feature-based regression tests
- `tools/`: source, runtime, and release validation utilities
- `docs/`: architecture, cleanup, validation, and release notes

Historical update-number tests and root-level development logs are intentionally excluded. Earlier cleanup archives remain the rollback record.
