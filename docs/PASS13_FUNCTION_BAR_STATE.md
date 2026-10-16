# Pass 13 function-bar state correction

Pass 13 fixes two UI state regressions without changing the media workflow.

- The Home primary button paints with the same bold Georgia action typography for Download, Continue, Cancel, Stop, Record, and Preview.
- `_sync_download_validation()` now treats the quality-step mode and its transition as exclusive lower-row states. Audio and Video remain hidden even if validation refreshes while the quality selector is active.
- Existing `DownloadQualityBar` placement remains inside `download_card`; the function-bar shell remains centered and does not gain a second decision bar.
- Runtime GUI assertions cover the Continue action property and explicitly rerun `_sync_download_validation()` while quality selection is active to catch the previous resurrection bug when PySide6 is available.

Validation in the build environment: static/source validation passed; full available suite passed with PySide6-dependent tests skipped where the runtime is unavailable. Native Windows visual verification remains required for exact rendered typography and animation.
