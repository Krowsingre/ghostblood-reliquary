# Running the tests

## Install

```
py -m pip install -r requirements-dev.txt
```

`requirements-dev.txt` adds the test-only packages (`pyftpdlib`, `pyOpenSSL`) to the
application requirements. Without `pyftpdlib`, `tests/test_servers.py` and
`tests/test_sync.py` raise `SkipTest` for the whole module and every FTP/SFTP test
silently does not run. Treat that as an incomplete run, not a green one.

Supported: Python 3.11 to 3.13, PySide6 6.8 or later below 7 (as in `requirements.txt`).

## Run

```
set QT_QPA_PLATFORM=offscreen        (Windows)
export QT_QPA_PLATFORM=offscreen     (Linux/macOS)
python -m unittest discover -s tests -t . -v
```

### Linux system libraries

Qt needs `libegl1 libgl1 libxkbcommon0 libfontconfig1 libdbus-1-3`. Without them about
11 modules fail to import.

## Expected skips

| Test | Skipped when |
|---|---|
| `test_local_media_e2e` | not run in its own isolated process |
| `test_startup_speed` slow-extractor test | on Windows (uses POSIX `sleep`) |
| `test_optional_tools` shell-script tests | on Windows (shell script stands in for yt-dlp) |
| `test_optional_tools` launch-path test | the download launch path changed |
| `test_servers` FTPS test | `pyOpenSSL` missing |
| `test_transfer_page` server tests | `pyftpdlib` missing |
| `test_source_resolver_streaming` stream test | FFmpeg/FFprobe not installed |
| Windows shell browser tests | not on Windows |

Other tests depend on Edge/Chrome being installed, multicast on the network, or the OS.

## Baseline

Recorded on 2026-12-23 in a Linux container (Python 3.13.18, PySide6 6.12.1, FFmpeg
present) at commit `a33481b`: 527 tests, 1 failure, 4 skipped, 325 s. The failure was
`test_gui_runtime ... test_a_login_wall_turns_the_function_bar_into_the_sign_in_card`,
which depended on the browsers installed on the machine (GB-017, fixed).
