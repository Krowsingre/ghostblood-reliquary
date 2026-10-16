# Pass 32: Course Builder Explorer native Windows acceptance

Pass 32 is the final acceptance gate for the Course Builder v1.2.2 Explorer host adaptation introduced in Passes 30 and 31. It does not introduce another Explorer-host architecture. The production path remains a normal Ghostblood placeholder plus a `WindowsExplorerBrowserHost` mounted directly under `GhostbloodWindow`.

## Automated Windows gate

Run `BUILD_AND_TEST_WINDOWS.bat` from an interactive 64-bit Windows 10 or Windows 11 desktop session. The required Explorer report is:

`windows-native-validation\pass32-explorer-acceptance.json`

The build also copies that report to the historical `native-explorer-browser.json` name for compatibility with older validation notes.

The Explorer suite must complete with no failure, error, or skip. The test enters through the real Ghostblood controller/location workflow and requires all of the following:

- the real frameless `GhostbloodWindow` with `WA_TranslucentBackground` is used;
- the Course Builder native host is a direct Qt and Win32 child of the top-level Ghostblood window;
- `SHELLDLL_DefView` exists beneath that host and has the Ghostblood window as its Win32 root;
- both the host HWND and Shell view HWND are reported visible by Windows;
- the native host remains outside the `frame` and `download_card` `QGraphicsEffect` QObject subtrees;
- the native host geometry follows the mapped function-bar placeholder after ancestor movement and collapse/re-expand;
- the actual Windows desktop pixels inside the browser rectangle are captured before and after controlled Shell navigation, and the visible region must materially change;
- native folder navigation continues to update the canonical `DownloadLocationPlan` and Confirm reaches the controller with the edited artist/filename state;
- no native Explorer host remains after the location state closes.

Desktop capture is intentional. Capturing only a Qt backing store or only a window surface is insufficient for this acceptance gate because the failure being tested is specifically whether the native child is actually visible to the user through Windows composition.

## Manual acceptance

After the automated gate passes, run Ghostblood normally and exercise a real download-location flow. Confirm the Explorer surface is visibly present rather than a dark or duplicated Ghostblood region. Navigate with Back, Forward, Up, This PC, and the path field. Collapse and restore the browser. Resize/recenter the Ghostblood window if the current build permits it. Edit Artist and Rename File and confirm the red filename portion of the live path preview follows those values. Cancel once, then repeat and Confirm once.

For the original Audiochan failure path, also complete `docs/PASS27_WORKFLOW_RUNTIME_ACCEPTANCE.md` so the repaired gallery-dl runtime and the canonical location workflow are verified together.

## Completion rule

Source tests on a non-Windows machine can validate the port, hierarchy contract, and acceptance instrumentation, but they cannot mark this pass runtime-complete. Pass 32 is accepted only after the strict Windows report passes in an interactive desktop session and the visible manual checks above are confirmed.
