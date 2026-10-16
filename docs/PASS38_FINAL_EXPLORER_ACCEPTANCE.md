# Pass 38: Final Windows Explorer acceptance and cleanup

Pass 36 proved on native Windows that the unchanged Course Builder Explorer host renders when it is placed inside an opaque owned viewport rather than inside Ghostblood's translucent top-level composition tree. Pass 37 made that arrangement the sole production browser path. Pass 38 freezes that architecture and removes stale validation aliases from the active release gate.

## Final production hierarchy

```text
GhostbloodWindow (frameless, translucent)
├─ Ghostblood Qt UI
│  └─ WindowsShellFolderBrowser placeholder
└─ owns WindowsExplorerViewportWindow (frameless, opaque Qt.Tool)
   └─ WindowsExplorerBrowserHost (Course Builder host)
      └─ IExplorerBrowser / SHELLDLL_DefView
```

The placeholder remains the geometry authority. The owned viewport follows it in global coordinates. Explorer never becomes a child of Ghostblood's translucent HWND or either graphics-effect subtree.

## Removed active alternatives

Production source and the release gate no longer support or accept the superseded raw `CreateWindowExW`, `WA_DontCreateNativeAncestors`, `QWindow/createWindowContainer`, direct-child, or `GHOSTBLOOD_EXPLORER_HOST_MODE` architectures. Historical changelog/docs may describe those experiments, but they are not active runtime paths.

## Native Windows acceptance gate

`BUILD_AND_TEST_WINDOWS.bat` writes the canonical Explorer report to:

```text
windows-native-validation\pass38-final-explorer-acceptance.json
```

It also writes `native-explorer-browser.json` as the stable feature-named copy. The old Pass 32 and Pass 37 report aliases are no longer created.

The Windows-native suite uses the real frameless/translucent `GhostbloodWindow` and requires all of the following:

- the opaque viewport is owned by Ghostblood's top-level HWND;
- the Course Builder host is a child of the opaque viewport;
- `SHELLDLL_DefView` is rooted in the opaque viewport rather than Ghostblood's translucent window;
- the host and Shell view are visibly reported by Windows;
- the viewport is outside the `frame` and `download_card` graphics-effect subtrees;
- collapse/re-expand preserves the same native host;
- minimize/restore preserves and restores the same viewport and host;
- moving the real Ghostblood window moves the viewport without recreating it;
- desktop pixels inside the Explorer rectangle visibly change after controlled folder navigation;
- the selected folder, Artist, Rename File, path preview, Confirm, and controller boundary all remain one canonical `DownloadLocationPlan`;
- closing the location state disposes the browser.

## Manual visual acceptance

After the strict native suite passes, open a normal download-location state and confirm Explorer visibly occupies the folder-browser rectangle, follows the main window when moved, survives hide/show and minimize/restore, and disappears when Cancel or Confirm closes the location state. No second taskbar entry or independent closeable Explorer window should appear.
