# Third-party notices

Ghostblood Reliquary ships only the components below. Nothing that requires
releasing the Ghostblood source code is included in the application. Tools
with copyleft licenses are never bundled; they are downloaded on the user's
request during setup (see "Optional tools").

## Shipped with the application

| Component | Use | License |
|---|---|---|
| Python runtime (CPython) | Runs the application | PSF License 2.0 |
| PySide6, PySide6 Addons, shiboken6 (Qt for Python 6.x) | User interface, media playback, embedded web engine | LGPL-3.0-only (chosen from the LGPL-3.0 / GPL options Qt offers) |
| Qt 6 libraries inside PySide6 (QtCore, QtGui, QtWidgets, QtMultimedia and others) | Same | LGPL-3.0 |
| cryptography (pyca) | Creates the device certificate used by Transfer between nearby devices | Apache-2.0 OR BSD-3-Clause (used under Apache-2.0) |
| paramiko | SFTP connections to servers (Transfer) | LGPL-2.1-or-later |
| keyring | Optional password storage in the Windows credential vault | MIT |
| bcrypt, PyNaCl, invoke | Used by paramiko | Apache-2.0, Apache-2.0, BSD-2-Clause |
| FFmpeg libraries used by Qt Multimedia | Local audio and video playback | LGPL-2.1-or-later as built by Qt |
| PyInstaller bootloader | Starts the packaged application | GPL-2.0 with the PyInstaller exception, which permits use in any application |

### LGPL notice (Qt and PySide6)

Ghostblood uses the Qt libraries and PySide6 under the GNU Lesser General
Public License version 3. The full license texts are in the `licenses` folder
(`LGPL-3.0.txt`, which also needs `GPL-3.0.txt`). The Qt libraries are
dynamically linked as separate files in the application folder, and you may
replace them with a compatible build of the same Qt version. Qt source code is
available from https://download.qt.io/ and PySide6 source from
https://code.qt.io/cgit/pyside/pyside-setup.git/ . Ghostblood does not modify
Qt or PySide6.

## Optional tools (downloaded on request, not bundled)

| Tool | Author | License | How it is used |
|---|---|---|---|
| yt-dlp | yt-dlp contributors | The Unlicense (public domain) | Downloads media. Installed on first run. |
| Deno | Deno Land Inc. | MIT | JavaScript runtime that some sites need. Offered at setup. |
| FFmpeg and FFprobe | FFmpeg developers (Windows builds by gyan.dev) | GPL-3.0 for the downloaded build | Merges streams and converts audio. Offered at setup. |
| gallery-dl | Mike Fährmann and contributors | GPL-2.0 | Image and gallery sites. Offered at setup. |

These programs run as separate processes and are not linked into Ghostblood.
They are downloaded to the user's computer at the user's request.

## Notes for the release owner (remove before shipping)

- Confirm the final list from the built folder (`pip-licenses` against the
  build environment) before release.
- mutagen (GPL-2.0-or-later) was removed in this version; the music player
  now uses a small in-house ID3 reader.


### LGPL notice (paramiko)

Ghostblood uses paramiko under the GNU Lesser General Public License 2.1 or
later (text in `licenses/LGPL-2.1.txt`). Ghostblood does not modify paramiko.
Its source is available from https://github.com/paramiko/paramiko . Because
paramiko is a separate library in the application folder, you can replace it
with another version of the same library.
