# Pass 24 - Canonical Download-Location Workflow

## Scope

Pass 24 removes the legacy normal-download branch that could skip the download-location state. It does not redesign the native Explorer host and does not change dependency management.

## Canonical normal-download path

`start_download` -> source inspection -> capability decision -> queue setup -> quality selection -> `begin_download_location_step` -> user Confirm -> `_download_location_selected` -> queue launch.

The configured default folder is now only the initial location shown by the location state. It is never sufficient by itself to launch a normal download.

## Removed branch

The runtime no longer reads `downloads/ask_each_time`. The former false branch that called `_ensure_download_destination(_default_download_destination())` and then `_complete_inline_download_setup(...)` from `_download_quality_selected()` has been deleted.

## Preference migration

The old `Confirm Download Folder` switch is no longer a runtime preference. The same Preferences row is retained as `Default Download Folder` with the existing folder chooser visible directly, so users can still choose the starting destination without creating a second download execution path. Existing stored `downloads/ask_each_time` keys are inert because production code no longer reads them.

## Verification boundary

Static and automated tests can verify that the bypass is gone and that the location state is requested. Native Windows acceptance is still required to prove the actual embedded Explorer surface renders correctly in the packaged application.
