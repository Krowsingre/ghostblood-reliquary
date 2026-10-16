# Pass 37: opaque Explorer viewport production integration

Pass 36 established the missing native fact on Windows: the unchanged LMS Course Builder Explorer host visibly renders when its Shell HWND hierarchy is placed inside an opaque owned top-level viewport, while Ghostblood's direct translucent-child arrangement does not.

Pass 37 therefore removes the A/B switch and makes the confirmed hierarchy permanent:

```text
GhostbloodWindow
frameless + WA_TranslucentBackground
|
|-- DownloadLocationBar
|   `-- WindowsShellFolderBrowser placeholder
|
`-- owns WindowsExplorerViewportWindow
    opaque + frameless Qt.Tool
    `-- WindowsExplorerBrowserHost
        `-- IExplorerBrowser / SHELLDLL_DefView
```

The placeholder remains the source of truth for position and size. Its rectangle is mapped to global coordinates and applied to the owned viewport. The Course Builder host fills the viewport's local client rectangle and continues to use the original `GetClientRect` synchronization inside the COM bridge.

The production adapter preserves these lifecycle rules:

- Explorer is created lazily only after the download-location state is shown.
- The viewport is hidden when the browser is collapsed or the location state is hidden.
- Movement, resize, scaling, layout changes, and ancestor recentering resynchronize the viewport to the placeholder.
- Minimize/restore keeps the owned relationship and restores the same host rather than creating another Explorer instance.
- Closing the location state synchronously disposes the Explorer host and then the viewport.
- Native initialization failure hides the viewport and makes the Qt fallback authoritative for that location-state instance.
- The viewport is a tool window and is not a separate taskbar application window.
- The viewport cannot quit Ghostblood independently (`WA_QuitOnClose=False`).

There is no remaining production direct-child Explorer path and no environment variable can switch back to it.

The native Windows acceptance suite must verify the owner/parent/root HWND hierarchy, visible desktop pixels, collapse/reopen, minimize/restore, navigation, and the real download-location confirmation workflow.
