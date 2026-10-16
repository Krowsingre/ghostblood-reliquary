# Pass 31: Ghostblood Explorer lifecycle integration

Pass 31 keeps the LMS Course Builder v1.2.2 Explorer implementation introduced in Pass 30 unchanged and finishes the Ghostblood-specific integration around it. The native `WindowsExplorerBrowserHost` remains a direct child of `GhostbloodWindow`; the function-bar browser widget remains a normal Qt placeholder that defines the viewport rectangle.

## What this pass changes

- Watches the placeholder's entire Qt ancestor chain for move, resize, show/hide, layout, and window-state changes. A download-card recenter or scale pass therefore resynchronizes the top-level native host even when the placeholder's own local geometry did not change.
- Performs both immediate and deferred geometry synchronization after location-state layout, browser activation, collapse/expand, and Home recentering.
- Hides the top-level native host whenever the placeholder is effectively hidden and restores the same host when the browser is expanded again.
- Makes native initialization failure terminal for that location-state instance. Once the Course Builder host reports a genuine error, the Qt fallback remains authoritative and later geometry events cannot recreate an empty native host over it.
- Propagates native Shell folder selection into the canonical `DownloadLocationPlan`, so the live path preview and Confirm destination use the same selected directory.
- Keeps Back, Forward, and Up enabled state synchronized with the browser's navigation history. `This PC` is treated as a transient Shell-only surface so it never replaces the filesystem destination stored in the download plan.
- Bridges the native Shell path-focus and Escape shortcuts back into Ghostblood without modifying the Course Builder host. Shift+Escape retains Ghostblood's restart command.
- Removes installed ancestor event filters and prevents queued geometry callbacks from recreating a native host after the location state has shut down.

## What this pass deliberately does not change

`ghostblood/windows_explorer_browser.py` remains byte-for-byte identical to the working Course Builder v1.2.2 bridge. `ghostblood/windows_explorer_browser_host.py` remains unchanged from Pass 30. Pass 31 does not introduce another HWND, `QWindow`, `createWindowContainer()`, `WA_DontCreateNativeAncestors`, raw Win32 overlay, or alternate Shell host.

## Native Windows acceptance target

The Windows-only regression now exercises ancestor-only movement and browser collapse/re-expand while the Explorer host is active. The required runtime hierarchy remains:

```text
SHELLDLL_DefView
    -> WindowsExplorerBrowserHost HWND
        -> GhostbloodWindow HWND
```

The host must follow the mapped placeholder rectangle after an ancestor moves even when the placeholder's local geometry is unchanged. Collapsing the browser must hide the native host; expanding it must restore the same host at the new mapped rectangle.

This Linux source-validation environment cannot execute that native Windows composition path. Pass 32 remains the dedicated native Windows acceptance and cleanup pass before visible Explorer rendering is called verified.
