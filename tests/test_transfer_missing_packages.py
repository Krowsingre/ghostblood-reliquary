from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class MissingTransferPackageTests(unittest.TestCase):
    def test_app_still_starts_when_a_transfer_package_is_missing(self) -> None:
        """A machine that has not installed the newer requirements must still open Ghostblood."""
        code = textwrap.dedent(
            """
            import sys, tempfile, json
            from pathlib import Path
            sys.modules["cryptography"] = None  # makes "import cryptography" fail
            from PySide6.QtCore import QSettings
            from PySide6.QtWidgets import QApplication
            from ghostblood.paths import AppPaths
            from ghostblood import window as w
            from ghostblood.unlocks import ALL_UNLOCK_BITS
            assert w.TransferController is None and w.TRANSFER_IMPORT_ERROR
            app = QApplication([])
            root = Path(tempfile.mkdtemp())
            for n in ("settings", "history", "profiles", "temporary", "logs", "site-sessions"):
                (root / n).mkdir()
            (root / "history" / "download-history.json").write_text(json.dumps({"completed": [], "cancelled": [], "failed": []}))
            data = Path(sys.argv[1]) / "data"
            paths = AppPaths(app_data=root, settings=root / "settings", history=root / "history",
                profiles=root / "profiles", temporary=root / "temporary", logs=root / "logs",
                site_sessions=root / "site-sessions", runtime=root / "runtime",
                runtime_profiles=root / "runtime" / "profiles", runtime_tools=root / "runtime" / "tools",
                packaged_data=data, packaged_ost=data / "ost")
            settings = QSettings(str(root / "settings" / "g.ini"), QSettings.Format.IniFormat)
            settings.setValue("secrets/unlock_mask", ALL_UNLOCK_BITS)
            win = w.GhostbloodWindow(paths, settings)
            win.show()
            home = win.pages["home"]
            home.set_mode("transfer")
            assert "pip install -r requirements.txt" in home.transfer_panel.status.text()
            assert win.transfer is None and win.servers is None
            assert not win._transfer_available()
            win._handle_download_complete_action("send", str(root))  # must not raise
            print("OK")
            os._exit(0)
            """
        )
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
        result = subprocess.run(
            [sys.executable, "-c", code, str(PROJECT_ROOT)],
            cwd=PROJECT_ROOT, env=env, capture_output=True, text=True, timeout=120,
        )
        self.assertIn("OK", result.stdout, result.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
