# Code Cleanup Report

## Completed removal phases

1. Handler normalization
2. Shared audio extraction
3. Unified Download Queue
4. Current music player and permanent Ghostblood appearance
5. Compatibility and placeholder cleanup
6. Development and release separation

## Completed source regression pass

The first full regression pass used the actual Qt runtime and found three issues that syntax and mocked tests did not expose:

1. Preview authorization was excluded from the functional authorization mask.
2. Three obsolete standalone pages were still instantiated behind the consolidated Preferences interface.
3. Convert, Transfer, and Search retained data contracts but had lost their promised unlockable controls.

All three were corrected. The pass also found and fixed a Preview proxy pipe cleanup gap.

## Protected behavior

- Ordered handler fallback
- Audio and Video downloads
- Single and multiple URL queues
- Grouped-source inspection
- Sequential progress and cancellation
- Preview authorization and streaming
- Download History
- Compact OST player
- Ghostblood appearance
- Convert, Transfer, and Search contracts

## Removed categories

- Source-specific handler architecture
- Duplicated audio extraction
- Separate download controllers
- Discarded music interface
- Alternate themes
- Hidden compatibility interfaces
- Duplicate standalone informational pages
- Obsolete aliases and stubs
- Update-number regression suite
- Root-level historical development logs
- Generated Python caches

## v1.1.0 Alpha Update 9 safe cleanup pass

The first current cleanup pass was intentionally behavior-preserving. It:

- removed confirmed dead Preferences classes, unused helpers, and obsolete navigation methods
- centralized the repeated radio-node extender paint implementation
- removed the unused duplicate Preview scaled-rectangle helper
- consolidated repeated Download History record fields
- removed stylesheet selectors with no corresponding current production object
- removed 61 unreferenced Preferences asset variants (451,041 bytes), including the only byte-identical asset duplicate in the source tree
- added source validation for duplicate top-level definitions, duplicate class methods, and byte-identical production modules
- made the Windows build require PySide6 and run the GUI runtime suite explicitly before packaging
- reduced production Python from 18,578 to 18,033 lines, a net reduction of 545 lines, without intentionally changing behavior

The remaining large-file and dual-layer stylesheet work belongs to the structural cleanup pass rather than this safe pass.

## v1.1.0 Alpha Update 10 structural cleanup pass

The second current cleanup pass reorganized responsibilities while preserving the approved interface and current feature set. It:

- moved Preferences and its Downloads/Guide surfaces out of `pages.py` into `preferences.py`
- moved the Reliquary embedded, Mini Player, and full-screen player classes into `video_player.py`
- moved title bar, navigation, body-background, and scale-transition chrome out of `window.py` into `chrome.py`
- moved source inspection, download setup, queue execution, Download Complete, history, and redownload orchestration out of `GhostbloodWindow` into `DownloadWorkflowMixin` in `download_controller.py`
- reduced `pages.py` from 7,523 lines to 4,431 lines and `window.py` from 3,400 lines to 1,389 lines while preserving every extracted class and method body structurally
- removed the duplicate `SourceInspectionResult` data shape so `ResolvedSource` is the one source-resolution contract from inspection through queue setup
- removed the second immediate downloader compatibility probe; successful GUI preflight is carried directly into `DownloadWorker`, while stale or invalid resolved sources re-resolve the original URL only when required
- preserved non-preflight `DownloadWorker` callers by resolving them once through the same `SourceResolver` before download
- replaced request reconstruction during source refresh with `dataclasses.replace`, preserving artist and filename overrides and the rest of the active request state
- collapsed the old stylesheet override layering into one canonical `build_stylesheet()` result, removed remaining exact duplicate selector definitions, and reduced `themes.py` from 1,150 lines to 981 lines
- compared the rendered Update 10 stylesheet cascade with Update 9 and preserved final declarations for active selectors while dropping only unused scoped selectors
- reduced total production Python from 18,033 lines in Update 9 to 17,845 lines in Update 10, while most of the structural benefit comes from smaller responsibility-focused modules rather than raw line deletion
- updated regression tests to assert the new module boundaries and single-resolution contract

The intentionally deferred feature list remains outside both cleanup passes.
## Current product-boundary cleanup

- Removed pre-Reliquary application-data copying.
- Removed startup migration from `handler-updates` and older packaged handler/media-tool folders.
- Removed profile-schema inference based on obsolete ids, names, update commands, and required-program lists.
- Retained only current interrupted-activation recovery for verified `.previous` runtime executables.
- Made packaged application resources explicitly read-only at runtime; only application-data folders are created or mutated.
- PyInstaller resource discovery now uses its collected-resource root while the active media runtime remains exclusively in application data.

