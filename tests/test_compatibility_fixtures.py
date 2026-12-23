"""RP-023: data written by a33481b must still load after each format change."""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "compat_a33481b"


class CompatibilityFixtureTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _copy(self, name: str) -> Path:
        source = FIXTURES / name
        target = self.root / name
        if source.is_dir():
            shutil.copytree(source, target)
        else:
            shutil.copy2(source, target)
        return target

    def test_saved_sites_load(self) -> None:
        from ghostblood.servers.sites import SiteStore

        sites = {s.id: s for s in SiteStore(self._copy("sites.json")).list()}
        self.assertEqual(sites["site-1"].host, "box.example.test")
        self.assertEqual(sites["site-1"].protocol, "sftp")
        self.assertEqual(sites["site-2"].port, 21)

    def test_known_server_fingerprints_load(self) -> None:
        from ghostblood.servers.trust import TrustStore

        TrustStore(self._copy("known-servers.json")).check("box.example.test", 22, "ssh-ed25519", "ab" * 32)

    def test_download_history_loads(self) -> None:
        from ghostblood.downloader import read_history

        history = read_history(self._copy("download-history.json"))
        self.assertEqual(history["completed"][0]["output_path"], "C:/Users/me/Downloads/Clip.mp4")

    def test_legacy_recovery_journal_without_transaction_id_restores(self) -> None:
        from ghostblood.update_transaction import RecoveryOutcome, active_update_root, recover_interrupted_update

        app_data = self.root / "app-data"
        active = active_update_root(app_data)
        active.parent.mkdir(parents=True)
        shutil.copytree(FIXTURES / "recovery-journal", active)
        target = app_data / "runtime" / "tools" / "deno.exe"
        target.parent.mkdir(parents=True)
        target.write_bytes(b"half-written new deno")
        self.assertIs(recover_interrupted_update(app_data), RecoveryOutcome.ROLLBACK_COMPLETED)
        self.assertEqual(target.read_bytes(), b"older-deno")

    def test_legacy_partial_resumes_from_its_size(self) -> None:
        from tests.test_transfer_safety import _sftp_session

        partial = self._copy("partial.mp4.ghostblood-part")
        _sftp_session(b"0123456789ABCDEF", 16).download("/partial.mp4", partial)
        self.assertEqual(partial.read_bytes(), b"0123456789ABCDEF")


if __name__ == "__main__":
    unittest.main()
