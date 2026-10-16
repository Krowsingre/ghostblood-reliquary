# Pass 19 - Native Windows Explorer validation

Pass 19 validates and hardens the Pass 17-18 function-bar folder browser. It does not redesign the approved browser UI. The pass is complete only after the automated Windows gate and the manual checks below are run on native Windows 10 or Windows 11.

## Automated native host requirement

`BUILD_AND_TEST_WINDOWS.bat` now runs `tests.test_windows_shell_browser_native` with the normal Windows Qt platform before the local-media end-to-end suite. The test is strict: a skip, fallback-only result, error, or failure makes the Windows gate fail.

The native host test must prove all of the following:

- `IExplorerBrowser` becomes active inside a real Qt native child window.
- The fallback `QTreeView` is not visible once the native host is active.
- A real filesystem folder can be navigated to through the Shell host.
- Resizing the Qt host keeps the native Explorer browser active.
- Navigation to the native `This PC` Shell namespace does not destroy the host.
- Navigation can return from the Shell namespace to a filesystem folder.
- Native shutdown releases the hosted browser cleanly.

The JSON report is written to `windows-native-validation/native-explorer-browser.json`.

## Initialization diagnostics

The Windows Shell bridge now records the native initialization stage when a failure occurs. Validation failures should report a concrete message for failures in:

- COM initialization.
- `CoCreateInstance(IExplorerBrowser)`.
- `IExplorerBrowser.Initialize`.
- `IExplorerBrowser.SetOptions`.
- `IExplorerBrowser.Advise`.
- Initial navigation.
- Later Shell path parsing or navigation.

The ordinary application may retain its fallback for resilience, but a fallback is not accepted as proof that the Windows product path works.

## Manual function-bar browser acceptance

Test both artist-known and artist-missing workflows.

### Browser visible

- Confirm the download-location UI is the main function bar itself, not a radio-indicator extender or separate window.
- Confirm the native Windows Explorer view is visibly hosted inside that function bar.
- Confirm the path field, Home, Up, Roots, browser toggle, Confirm, and Cancel remain Ghostblood controls around the native view.
- Confirm no redundant current-folder or missing-artist status text is shown in the navigation row.
- Confirm Artist and Rename File are always present as one collapsible field set.
- When artist metadata is known, confirm Artist is prefilled and Rename File contains the current single-item filename/title.
- When artist metadata is missing, confirm `Artist information not found (optional)` appears inside the Artist field rather than as a separate navigation-row message.
- Confirm changing Artist and Rename File updates the displayed destination path immediately.
- Confirm selecting a single folder in the native view and pressing Confirm returns that selected folder, even without double-clicking into it.
- Confirm selecting a file does not cause that file to become the download destination.
- Confirm Home navigates to the user's home folder.
- Confirm Up navigates to the parent folder.
- Confirm Roots opens the native This PC/root view.

### Browser hidden

- Confirm `Hide folder browser` uses the approved upward caret while the browser is visible.
- Activate it and confirm only the Explorer region collapses.
- Confirm the same function bar shrinks and recenters rather than spawning another surface.
- Confirm the path, artist/filename fields when applicable, Confirm, and Cancel remain usable.
- Confirm the control changes to `Browse folders` with the approved downward caret.
- Reopen the browser and confirm the previous selected/current folder state is retained.

### Centering and scaling

- Check 100%, 125%, 150%, and 175% Windows display scaling where available.
- Confirm the visible-browser and hidden-browser function-bar states remain centered as complete compositions.
- Confirm the native browser does not draw outside the function-bar frame during resize, hide/show, or navigation.
- Confirm there is no flash of a detached native window while the browser initializes.
- Confirm the browser remains properly clipped while the Ghostblood window is moved or resized.

### Cancel and completion

- Cancel from both visible and hidden browser states. Confirm the location step closes and the existing prepared download state follows the intended controller cancellation behavior.
- Confirm from both visible and hidden states. Confirm the same folder/artist/filename data contract reaches the controller.
- After leaving the location state, re-enter it and confirm there is no orphan Explorer child window or stale native host.
- Close or restart Ghostblood while the browser is visible and confirm shutdown is clean.

## Completion record

Record the Windows version, display scaling, Python version, PySide6 version, Pass 19 ZIP SHA-256, `native-explorer-browser.json` path, and any corrective changes required. If a correction is made, rerun the native Explorer strict test, the complete automated Windows gate, and every manual check affected by that correction.
