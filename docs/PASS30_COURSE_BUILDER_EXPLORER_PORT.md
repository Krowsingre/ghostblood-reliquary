# Pass 30: Course Builder Explorer Host Port

Pass 30 is the first of three passes adapting the working LMS Course Builder v1.2.2 Windows Explorer implementation to Ghostblood Reliquary.

## Architecture

The location bar keeps a normal Qt `WindowsShellFolderBrowser` placeholder inside `download_card`. The native `WindowsExplorerBrowserHost` is not parented to that placeholder. On Windows it is created lazily as a direct child of the top-level Ghostblood window and positioned over the placeholder rectangle. This keeps the native Shell surface outside the `download_card` and `frame` graphics-effect subtrees.

The native bridge in `ghostblood/windows_explorer_browser.py` is the Course Builder v1.2.2 bridge copied unchanged. The Qt host in `ghostblood/windows_explorer_browser_host.py` keeps Course Builder's `WA_NativeWindow` architecture and `GetClientRect` synchronization. Pass 29's `QWindow` and `createWindowContainer()` path is removed.

## Pass 30 acceptance

- Source validation passes.
- Full cross-platform regression suite passes.
- The Course Builder bridge source matches the v1.2.2 source byte-for-byte.
- No `QWindow`, `createWindowContainer`, `WA_DontCreateNativeAncestors`, raw `CreateWindowExW`, or manual `SetWindowPos` Explorer host remains in the active Ghostblood browser adapter.
- Location-state construction remains lazy and release remains scoped to that state.

Native Windows visible rendering is intentionally not marked accepted by this pass. Pass 31 completes Ghostblood-specific integration and the third pass is the native Windows acceptance gate.
