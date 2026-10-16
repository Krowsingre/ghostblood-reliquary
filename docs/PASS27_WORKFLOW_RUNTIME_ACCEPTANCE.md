# Pass 27 - canonical workflow and runtime repair acceptance

Pass 27 closes the exact verification gap exposed by the missing download-location browser and the gallery-dl `KeyError: 'created_at'` failure. It is complete only when the strict automated Windows gate and the focused manual checks below have been executed on a native Windows 10 or Windows 11 machine.

## Automated requirements

Run `BUILD_AND_TEST_WINDOWS.bat`. The run must produce all existing required reports plus `windows-native-validation\pass27-workflow-runtime.json`. No required suite may fail, error, or skip.

The automated gate must prove:

- the normal post-resolution download workflow enters location selection through `DownloadWorkflowMixin._continue_queue_setup()`, not by directly invoking the location widget in the test;
- disabling the optional quality prompt does not bypass location selection;
- the native `IExplorerBrowser` host becomes active and exposes a current Shell view from that controller-driven workflow;
- artist and filename edits change the same `DownloadLocationPlan` used by the path preview;
- Confirm tears down the Explorer host and submits that same plan back to the controller;
- an installed gallery-dl below the build's compatibility floor is classified as incompatible;
- Initial Setup selectively repairs incompatible gallery-dl without reinstalling an already-compatible unrelated profile.

## Existing-install dependency repair

Use a disposable copy of Ghostblood application data or make a complete backup first. Test an existing-install state with a gallery-dl version below the current compatibility floor while leaving yt-dlp and the runtime tools compatible.

- Launch Ghostblood normally.
- Confirm startup/Initial Setup does not expose the stale gallery-dl as ready.
- Confirm Initial Setup repairs gallery-dl before Home becomes usable for that handler.
- Confirm the active private gallery-dl under Ghostblood's application-data runtime reports version 1.32.10 or newer.
- Confirm compatible yt-dlp, Deno, FFmpeg, and FFprobe are not needlessly replaced solely because gallery-dl required repair.
- Confirm the Initial Setup state no longer reports gallery-dl as incompatible after the repair.
- Relaunch Ghostblood and confirm the repaired state is accepted without repeating the repair.

## Original browser regression

Use a normal Audio download with the quality prompt both disabled and enabled.

- After source/media validation and quality handling, confirm the download-location function bar always appears.
- Confirm the Windows Explorer folder view is visibly hosted inside that function bar. A fallback-only result does not count as native acceptance.
- Confirm Cancel is on the left and Confirm is on the right.
- Confirm Artist and Rename File are always present as one collapsible set.
- With known artist/title metadata, confirm both fields are prefilled.
- With missing artist metadata, confirm `Artist information not found (optional)` appears inside the Artist field and there is no separate missing-artist message in the navigation row.
- Change Artist and Rename File and confirm the path field updates immediately, with the filename remaining the red final path component.
- Navigate to another folder in Explorer and confirm only the directory portion changes while artist/filename state is preserved.
- Confirm the download and verify the produced file is published under the path represented by the confirmed plan.

## Original Audiochan failure regression

If the original source is still available, use:

`https://audiochan.com/a/0sAmEvNbTxiBiNYjgi`

Otherwise use a current Audiochan item that resolves through gallery-dl.

- Start the download through the ordinary Home workflow.
- Confirm the location state appears before downloader execution.
- Confirm the private gallery-dl version satisfies the compatibility contract.
- Complete the download and confirm Ghostblood does not report `KeyError: 'created_at'`.
- Confirm no Audiochan-specific handler branch or error interception is required for success.
- Confirm final publication and history use the verified output path rather than a staging path.

## Failure and rollback checks

- Simulate a profile repair download failure and confirm the previous compatible profile state remains intact.
- Simulate an incompatible staged gallery-dl replacement and confirm it is rejected before activation.
- Confirm Last Known Good recovery never restores a gallery-dl version below the current build floor.
- After any forced failure, rerun Initial Setup and confirm it can recover to a complete compatible state.

## Completion record

Record Windows version, display scaling, Python and PySide6 versions, the Pass 27 source ZIP SHA-256, `pass27-workflow-runtime.json`, `native-explorer-browser.json`, the actual private gallery-dl version after repair, the Audiochan URL exercised, and whether the original `created_at` failure reproduced before repair and disappeared after repair. If any corrective code change is required, rerun the complete Windows gate and every manual check affected by that change.
