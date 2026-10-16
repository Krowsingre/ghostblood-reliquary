# Pass 4 - isolated staging and verified publication

## Boundary

Each `DownloadWorker` owns one staging directory for one queue item. In the normal application path it is created below Ghostblood's application-data `temporary` directory. The user-selected destination is a publication target, not a working directory.

## Flow

1. Build or refresh the Pass 3 execution plan.
2. Create the item's private staging workspace.
3. Run the selected handler and all post-processing inside staging.
4. Track the handler's exact final output path when it reports one.
5. If no exact path is available, accept a staging fallback only when exactly one plausible media file exists.
6. Verify that staged file against the Pass 1 Audio or Video contract.
7. Publish the verified file into the requested destination, preserving its relative staged folder layout and choosing a unique filename if necessary.
8. Remove the staging workspace.

## Failure and cancellation

A failed transfer, ambiguous final output, failed stream verification, or failed publication never becomes a completed result. Rejected staged files are removed with the workspace. Cancellation terminates the active transfer and removes only that private workspace; it no longer scans the user's destination or removes files based on a before/after snapshot.

A graceful live Stop remains different from cancellation. The live handler is allowed to finalize the capture in staging, after which the same verification and publication boundary applies.

## Publication

Same-filesystem publication uses `os.replace` to move the verified staged file. If the destination is on another filesystem, Ghostblood copies the verified file to a uniquely named temporary sibling in the final directory, then replaces that sibling into the final path and removes the staged source. Existing destination files are not overwritten.

## Validation scope

Pass 4 tests cover exact reported-output selection, ambiguous-workspace refusal, publication collision handling, destination-safe cancellation cleanup, failed-verification non-publication, and a real ffmpeg/ffprobe staged-audio publication. Native Windows GUI execution, real remote-site acceptance downloads, manual playback, and real live-recording stop/finalization remain for the validation pass.

Validation result in this environment: 184 tests discovered, 181 passed, and 3 PySide6-dependent tests skipped. The focused staging/reliability suite passed 20 tests, including a real ffmpeg/ffprobe staged-audio publication. Source validation passed.
