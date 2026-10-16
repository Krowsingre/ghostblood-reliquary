# Pass 28 - Windows Explorer visible-rendering acceptance

Pass 28 corrects the native Explorer ownership model. The location workflow is accepted only when the Shell view is visibly rendered inside the actual frameless, translucent `GhostbloodWindow`. A successfully created COM object or HWND alone is not sufficient.

## Automated Windows gate

Run `BUILD_AND_TEST_WINDOWS.bat` on Windows 10 or Windows 11 with an interactive desktop session. The required `windows-native-validation\native-explorer-browser.json` report must complete with no failure, error, or skip.

The native suite must prove all of the following:

1. `WindowsShellFolderBrowser` is created only after the location state opens.
2. The browser has `WA_DontCreateNativeAncestors` and `WA_NativeWindow`.
3. The HWND passed to `IExplorerBrowser.Initialize` is exactly `WindowsShellFolderBrowser.winId()`.
4. `download_card` is not promoted to a native QWidget by the Explorer viewport.
5. Explorer obtains a current `IFolderView2` and navigates successfully.
6. The test uses the real `GhostbloodWindow` with `FramelessWindowHint` and `WA_TranslucentBackground`.
7. The captured browser region changes when navigating from a populated fixture folder to an empty fixture folder. An unchanged viewport is a failure even if COM and HWND checks pass.
8. Confirm closes and releases the native browser before the accepted `DownloadLocationPlan` reaches the final execution boundary.

## Manual visual check

After the automated gate passes, open Ghostblood normally and start a download that reaches the location state.

Confirm that:

- Windows Explorer folder contents are actually visible in the large browser region.
- The Explorer surface stays inside the intended browser rectangle and does not cover the path, artist, filename, Hide folder browser, Cancel, or Confirm controls.
- Moving or resizing the Ghostblood window does not detach or offset the Explorer surface.
- Changing Windows display scaling does not introduce an offset between the Explorer surface and its Qt browser rectangle.
- Back, Forward, Locations, Up, folder navigation, browser collapse/reopen, Artist, Rename file, Cancel, and Confirm continue to work.
- Closing the location state removes the native Explorer surface completely and the ordinary Home function bar returns to normal.

If the browser region is blank, dark, clipped, duplicated, detached, or painted over, Pass 28 has failed regardless of whether `IExplorerBrowser` initialized successfully.
