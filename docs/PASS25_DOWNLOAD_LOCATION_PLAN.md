# Pass 25 - Canonical Download Location Plan

## Scope

Pass 25 centralizes the pre-download location state introduced by Passes 22 through 24. It does not redesign the Windows Explorer host and it does not change dependency management.

## One location-state object

Normal downloads now create one immutable `DownloadLocationPlan` after quality selection. That object carries the source URL, media mode, queue identity, resolved title and artist metadata, original filename, editable artist and filename values, destination directory, resolver identity, item count, and the derived output preview path.

The Home location state receives that plan as one object. Browser navigation replaces only its destination field. Artist and filename edits replace only the corresponding metadata fields. The path bar is rendered from the same current plan. Confirm emits one plan snapshot instead of three independent strings.

## Controller boundary

`_download_location_selected()` now accepts only a `DownloadLocationPlan`. It validates that the queue count, media mode, and source URL still match the pending queue before it can launch anything. Destination creation uses the plan's destination directly. Artist and filename override decisions use the plan's resolved/original metadata instead of reconstructing those values from UI strings after Confirm.

The old `_pending_unknown_artist_items()` helper is removed because missing-artist state is now a property of the structured location plan.

## Path consistency

Windows-safe artist and filename normalization is shared by the location preview and the controller. This prevents the path bar and the eventual naming override logic from disagreeing about characters that Windows cannot use in one path component.

Multi-item plans explicitly disable one-file renaming and cannot retain a single filename value.

## Verification boundary

Pure plan tests verify metadata edits, destination edits, multi-item filename behavior, and Windows-safe preview normalization. Source-level tests verify that the Home signal and controller boundary carry one plan object. Native Windows validation is still required to prove the embedded Explorer view renders and navigates correctly in the packaged application.
