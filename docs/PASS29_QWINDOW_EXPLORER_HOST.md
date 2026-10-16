# Pass 29: Dedicated QWindow Explorer host

Pass 29 replaces the Pass 28 mixed native/non-native QWidget host after native Windows testing showed Ghostblood's own function-bar surface being composited into the Explorer region.

## Runtime architecture

`WindowsShellFolderBrowser` remains an ordinary QWidget. On Windows it owns a dedicated `QWindow`, embedded with `QWidget.createWindowContainer()`. The HWND passed to `IExplorerBrowser.Initialize()` is the QWindow's `winId()`, not the surrounding QWidget's `winId()` and not Ghostblood's top-level HWND.

Qt therefore owns the boundary between the QWidget backing-store hierarchy and the native Explorer island. Ghostblood no longer sets `WA_NativeWindow`, no longer sets `WA_DontCreateNativeAncestors`, and no longer rewrites `GWL_STYLE`, `WS_CLIPCHILDREN`, or `WS_CLIPSIBLINGS` on Qt ancestors.

Explorer still uses local client coordinates `(0, 0, width, height)`, and the browser remains lazy-created only after the download-location state becomes visible.

## Native acceptance requirements

The Windows-only suite must use the production frameless, translucent `GhostbloodWindow` and verify all of the following:

- the Explorer host HWND is exactly the dedicated QWindow HWND;
- the Explorer host is not the `WindowsShellFolderBrowser` QWidget HWND;
- a `SHELLDLL_DefView` window exists below that host;
- the Shell view HWND is a descendant of the dedicated QWindow host;
- the dedicated host is embedded beneath the real Ghostblood production window;
- the Qt fallback is hidden when native Explorer is active;
- visible browser pixels change after controlled folder navigation;
- Confirm returns the same canonical download-location plan to the controller.

COM/HWND existence alone is not sufficient.

## Scope

Pass 29 changes only native Explorer hosting and its validation. Passes 24 through 27 remain intact: canonical location workflow, canonical location plan, dependency compatibility, and workflow/runtime acceptance behavior are unchanged.
