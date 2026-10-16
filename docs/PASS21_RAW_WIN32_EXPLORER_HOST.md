# Pass 21 raw Win32 Explorer host

Pass 21 isolates the Windows Shell view from the Qt function-bar hierarchy.

Required Windows behavior:

1. Startup and launch handoff complete with no Explorer host present.
2. Opening download location creates exactly one raw Win32 child beneath the top-level Ghostblood HWND.
3. `download_card`, `DownloadLocationBar`, and `WindowsShellFolderBrowser` remain non-native Qt widgets.
4. The raw child occupies only the white browser viewport and never duplicates or clips Ghostblood controls.
5. Moving/resizing/recentering the function bar moves the raw child to the same viewport rectangle.
6. OS high-DPI scaling preserves exact viewport alignment.
7. Hide folder browser hides the native child; Browse folders restores it.
8. Confirm and Cancel destroy the native host and return to the normal function bar.
9. Home / Up / Roots, artist-missing fields, and filename override retain the Pass 18 behavior.

The Windows release test validates the host parent, geometry tracking, non-native Qt placeholder, navigation, launch isolation, and destruction. Visual acceptance is still required on a real Windows desktop.
