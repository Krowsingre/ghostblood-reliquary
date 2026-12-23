"""GB-001: a failed runtime update must never remove a working executable."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from ghostblood import profile_updates
    from ghostblood import update_transaction
except ModuleNotFoundError as exc:  # pragma: no cover - environment guard
    if exc.name and exc.name.startswith("PySide6"):
        raise unittest.SkipTest("PySide6 is required for profile update tests") from exc
    raise

GOOD_VERSION = "2026.09.01"
NEW_VERSION = "2026.10.01"
OLD_BYTES = b"working-yt-dlp" * 8000  # > 64 KiB like a real executable
NEW_BYTES = b"n" * (70 * 1024)
NEW_SHA = hashlib.sha256(NEW_BYTES).hexdigest()


def _release(**overrides) -> profile_updates.ProfileRelease:
    values = dict(
        handler="yt-dlp",
        channel="stable",
        channel_label="Stable",
        version=NEW_VERSION,
        tag=NEW_VERSION,
        download_url="https://example.invalid/yt-dlp.exe",
        sha256=NEW_SHA,
    )
    values.update(overrides)
    return profile_updates.ProfileRelease(**values)


def _good_download(_url: str, destination: Path, **_kwargs) -> str:
    destination.write_bytes(NEW_BYTES)
    return NEW_SHA


class RuntimeUpdatePreservesWorkingExecutable(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.app_data = Path(self._tmp.name)
        self.executable = profile_updates.profile_executable_path(self.app_data, "yt-dlp")
        self.metadata = profile_updates.profile_metadata_path(self.app_data, "yt-dlp")

    # helpers -----------------------------------------------------------
    def _install_existing(self) -> str:
        self.executable.parent.mkdir(parents=True, exist_ok=True)
        self.executable.write_bytes(OLD_BYTES)
        self.metadata.write_text(
            json.dumps({"handler": "yt-dlp", "program_version": GOOD_VERSION}),
            encoding="utf-8",
        )
        return hashlib.sha256(OLD_BYTES).hexdigest()

    def _assert_old_intact(self, digest: str) -> None:
        self.assertTrue(self.executable.is_file(), "working executable was removed")
        self.assertEqual(hashlib.sha256(self.executable.read_bytes()).hexdigest(), digest)
        meta = json.loads(self.metadata.read_text(encoding="utf-8"))
        self.assertEqual(meta.get("program_version"), GOOD_VERSION)

    def _run(self, release=None, *, download=_good_download, probe=(NEW_VERSION, NEW_VERSION)):
        probe_patch = (
            patch.object(profile_updates, "probe_profile_executable", side_effect=list(probe))
            if isinstance(probe, (list, tuple))
            else patch.object(profile_updates, "probe_profile_executable", side_effect=probe)
        )
        with patch.object(profile_updates, "_download_file", side_effect=download), probe_patch:
            return profile_updates.install_profile_release(self.app_data, release or _release())

    # pre-activation failures ------------------------------------------
    def test_download_failure_keeps_existing_executable(self) -> None:
        digest = self._install_existing()

        def offline(*_a, **_k):
            raise OSError("connection refused")

        result = self._run(download=offline)
        self.assertFalse(result.success)
        self._assert_old_intact(digest)

    def test_checksum_mismatch_keeps_existing_executable(self) -> None:
        digest = self._install_existing()
        result = self._run(_release(sha256="f" * 64))
        self.assertFalse(result.success)
        self.assertIn("SHA-256", result.message)
        self._assert_old_intact(digest)

    def test_missing_checksum_keeps_existing_executable(self) -> None:
        digest = self._install_existing()
        result = self._run(_release(sha256=""))
        self.assertFalse(result.success)
        self._assert_old_intact(digest)

    def test_unexpected_download_size_keeps_existing_executable(self) -> None:
        digest = self._install_existing()

        def truncated(*_a, **_k):
            raise RuntimeError("The download ended early: 10 of 70000 bytes.")

        result = self._run(download=truncated)
        self.assertFalse(result.success)
        self._assert_old_intact(digest)

    def test_tiny_download_keeps_existing_executable(self) -> None:
        digest = self._install_existing()

        def tiny(_url, destination: Path, **_k):
            destination.write_bytes(b"x")
            return NEW_SHA

        result = self._run(download=tiny)
        self.assertFalse(result.success)
        self._assert_old_intact(digest)

    def test_version_probe_failure_keeps_existing_executable(self) -> None:
        digest = self._install_existing()
        result = self._run(probe=("",))
        self.assertFalse(result.success)
        self._assert_old_intact(digest)

    def test_incompatible_version_keeps_existing_executable(self) -> None:
        digest = self._install_existing()
        result = self._run(probe=("2020.01.01",))
        self.assertFalse(result.success)
        self._assert_old_intact(digest)

    def test_staging_failure_keeps_existing_executable(self) -> None:
        digest = self._install_existing()
        with patch.object(profile_updates.tempfile, "mkstemp", side_effect=OSError("disk full")):
            result = self._run()
        self.assertFalse(result.success)
        self._assert_old_intact(digest)

    def test_backup_creation_failure_keeps_existing_executable(self) -> None:
        digest = self._install_existing()
        real_replace = os.replace

        def failing_replace(src, dst):
            if Path(dst).name.startswith("yt-dlp.previous"):
                raise PermissionError("file in use")
            return real_replace(src, dst)

        with patch.object(profile_updates.os, "replace", side_effect=failing_replace):
            result = self._run()
        self.assertFalse(result.success)
        self._assert_old_intact(digest)

    def test_activation_move_failure_restores_existing_executable(self) -> None:
        digest = self._install_existing()
        real_replace = os.replace

        def failing_replace(src, dst):
            if Path(src).name.startswith(".yt-dlp-") and Path(dst) == self.executable:
                raise PermissionError("cannot activate")
            return real_replace(src, dst)

        with patch.object(profile_updates.os, "replace", side_effect=failing_replace):
            result = self._run()
        self.assertFalse(result.success)
        self._assert_old_intact(digest)

    # post-activation failures -----------------------------------------
    def test_activation_check_failure_restores_existing_executable(self) -> None:
        digest = self._install_existing()
        result = self._run(probe=(NEW_VERSION, ""))
        self.assertFalse(result.success)
        self._assert_old_intact(digest)

    def test_metadata_write_failure_restores_existing_executable(self) -> None:
        digest = self._install_existing()
        with patch.object(profile_updates, "_write_metadata", side_effect=OSError("read only")):
            result = self._run()
        self.assertFalse(result.success)
        self._assert_old_intact(digest)

    def test_successful_installation_replaces_executable_and_metadata(self) -> None:
        self._install_existing()
        result = self._run()
        self.assertTrue(result.success, result.message)
        self.assertEqual(self.executable.read_bytes(), NEW_BYTES)
        meta = json.loads(self.metadata.read_text(encoding="utf-8"))
        self.assertEqual(meta["program_version"], NEW_VERSION)

    def test_failed_first_install_leaves_no_half_installed_executable(self) -> None:
        result = self._run(probe=(NEW_VERSION, ""))
        self.assertFalse(result.success)
        self.assertFalse(self.executable.exists())

    def test_failed_first_install_before_activation_creates_nothing(self) -> None:
        def offline(*_a, **_k):
            raise OSError("offline")

        result = self._run(download=offline)
        self.assertFalse(result.success)
        self.assertFalse(self.executable.exists())
        leftovers = [p.name for p in self.executable.parent.iterdir() if p.name.startswith(".yt-dlp-")]
        self.assertEqual(leftovers, [])


class TransactionalRefreshTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.app_data = Path(self._tmp.name)
        self.executable = profile_updates.profile_executable_path(self.app_data, "yt-dlp")
        self.metadata = profile_updates.profile_metadata_path(self.app_data, "yt-dlp")
        self.executable.parent.mkdir(parents=True, exist_ok=True)
        self.executable.write_bytes(OLD_BYTES)
        self.metadata.write_text(
            json.dumps(
                {
                    "handler": "yt-dlp",
                    "program_version": GOOD_VERSION,
                    "download_url": "bundled:/somewhere/yt-dlp.exe",
                }
            ),
            encoding="utf-8",
        )
        self.digest = hashlib.sha256(OLD_BYTES).hexdigest()

    def _refresh(self, *, download, probe):
        state = profile_updates.InstalledProfileState  # noqa: F841 - import check
        with patch.object(
            profile_updates, "latest_profile_release", return_value=_release()
        ), patch.object(
            profile_updates, "_download_file", side_effect=download
        ), patch.object(
            profile_updates, "probe_profile_executable", side_effect=probe
        ), patch.object(
            profile_updates, "_remote_content_length", return_value=0
        ):
            return profile_updates.refresh_bundled_profile(self.app_data)

    def test_offline_refresh_keeps_bundled_executable(self) -> None:
        def offline(*_a, **_k):
            raise OSError("offline")

        result = self._refresh(download=offline, probe=lambda *_a, **_k: GOOD_VERSION)
        self.assertIsNotNone(result)
        self.assertFalse(result.success)
        self.assertEqual(hashlib.sha256(self.executable.read_bytes()).hexdigest(), self.digest)
        # No journal is left behind for the next start to trip over.
        self.assertFalse(update_transaction.active_update_root(self.app_data).exists())

    def test_refresh_uses_the_transactional_installer(self) -> None:
        with patch.object(
            profile_updates, "install_profile_set", wraps=profile_updates.install_profile_set
        ) as wrapped, patch.object(
            profile_updates, "install_profile_release", wraps=profile_updates.install_profile_release
        ):
            def offline(*_a, **_k):
                raise OSError("offline")

            self._refresh(download=offline, probe=lambda *_a, **_k: GOOD_VERSION)
        wrapped.assert_called_once()

    def test_refresh_rollback_after_activation_failure(self) -> None:
        versions = iter([GOOD_VERSION, GOOD_VERSION, NEW_VERSION, ""])

        def probe(*_a, **_k):
            return next(versions, GOOD_VERSION)

        result = self._refresh(download=_good_download, probe=probe)
        self.assertFalse(result.success)
        self.assertEqual(hashlib.sha256(self.executable.read_bytes()).hexdigest(), self.digest)


class InterruptedUpdateRecoveryTests(unittest.TestCase):
    def test_interrupted_activation_is_recovered_and_recovery_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            app_data = Path(temporary)
            executable = profile_updates.profile_executable_path(app_data, "yt-dlp")
            executable.parent.mkdir(parents=True, exist_ok=True)
            executable.write_bytes(OLD_BYTES)
            transaction = update_transaction.UpdateTransaction(
                app_data, [executable], label="test"
            )
            transaction.begin()
            # Simulate a crash between moving the old file aside and activation.
            os.replace(executable, executable.with_name("yt-dlp.previous"))
            self.assertFalse(executable.exists())

            self.assertIs(update_transaction.recover_interrupted_update(app_data),
                          update_transaction.RecoveryOutcome.ROLLBACK_COMPLETED)
            self.assertEqual(executable.read_bytes(), OLD_BYTES)
            # A second pass (another restart) changes nothing.
            self.assertIs(update_transaction.recover_interrupted_update(app_data),
                          update_transaction.RecoveryOutcome.NO_RECOVERY_REQUIRED)
            self.assertEqual(executable.read_bytes(), OLD_BYTES)


if __name__ == "__main__":
    unittest.main()
