# Pass 36: opaque owned Explorer viewport A/B diagnostic

Pass 36 tests one narrow hypothesis without changing the Course Builder Explorer COM bridge or host: Ghostblood's translucent top-level window is the remaining composition boundary that prevents the otherwise healthy Shell view from becoming visible.

## Diagnostic B, default

The normal Pass 36 launch uses `GHOSTBLOOD_EXPLORER_HOST_MODE=owned` by default. The existing browser placeholder remains inside the Ghostblood function bar, but the actual Course Builder `WindowsExplorerBrowserHost` lives inside a frameless, opaque `Qt.Tool` viewport owned by `GhostbloodWindow`. The viewport is positioned over the placeholder using global screen coordinates.

Expected Win32 hierarchy:

```text
GhostbloodWindow HWND                 ExplorerViewportWindow HWND
translucent top-level        owns -> opaque top-level tool window
                                         |
                                         +-- WindowsExplorerBrowserHost HWND
                                               |
                                               +-- IExplorerBrowser / SHELLDLL_DefView
```

If Explorer is visible in this mode while the direct mode remains blank, the translucent-parent composition hypothesis is confirmed.

## Diagnostic A, comparison

To reproduce the Pass 35 direct-child arrangement from the same source tree:

```bat
set GHOSTBLOOD_EXPLORER_HOST_MODE=direct
python main.py
```

To force the candidate owned viewport explicitly:

```bat
set GHOSTBLOOD_EXPLORER_HOST_MODE=owned
python main.py
```

The two modes share the same resolver workflow, function-bar UI, Course Builder host, and Course Builder COM bridge. Only the native top-level composition boundary changes.

## Pass/fail criterion

Pass 36 is not complete from static tests alone. On Windows, open the download-location function bar and record whether the Explorer folder view is visibly rendered in each mode.

- `direct` blank + `owned` visible: hypothesis confirmed, proceed to full integration.
- both blank: hypothesis rejected, do not proceed with the owned-window architecture.
- both visible: the failure is lifecycle/geometry dependent rather than the top-level composition boundary.

The Windows native regression also verifies the owned viewport's HWND owner relationship and that the Shell view's Win32 root is the opaque viewport rather than `GhostbloodWindow`.
