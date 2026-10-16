# Pass 23 - Live destination metadata

Pass 23 builds on the Pass 22 browser/path foundation without changing the native Explorer host or launch lifecycle.

## Metadata fields

The artist and filename fields are always part of the download-location function-bar state. A compact disclosure control collapses or restores them as one group. Detected artist metadata is shown directly in the artist field. When no artist is available, the empty field uses `Artist information not found (optional)` as its in-field guidance. The single-item current filename/title is shown directly in the rename field.

## Live path preview

`DestinationPathEdit` now separates the real browsed destination root from preview-only artist and filename components. Editing artist or filename refreshes the displayed destination immediately. The filename remains the reliquary-red final path component while the artist is represented as a normal path subfolder. This does not require the artist folder to exist before Confirm.

## Override preservation

Prefilling metadata must not silently change downloader behavior. The controller compares the submitted values with the detected/default values and creates overrides only when the user actually changes them.

## Quality action order

The quality-selection state now places Cancel to the left of Confirm, with Confirm as the rightmost action.
