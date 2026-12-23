from __future__ import annotations

import tempfile
import unittest
from unittest import mock
from pathlib import Path

from ghostblood.update_transaction import (
    UpdateTransaction,
    active_update_root,
    last_known_good_copy,
    publish_last_known_good,
    RecoveryOutcome,
    recover_interrupted_update,
    restore_last_known_good_file,
)


class UpdateTransactionTests(unittest.TestCase):
    def test_transaction_rollback_restores_existing_and_removes_new_target(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            app_data = Path(temporary)
            existing = app_data / "runtime" / "profiles" / "yt-dlp" / "yt-dlp.exe"
            created = app_data / "runtime" / "profiles" / "gallery-dl" / "gallery-dl.exe"
            existing.parent.mkdir(parents=True, exist_ok=True)
            existing.write_bytes(b"old-good")

            transaction = UpdateTransaction(
                app_data,
                (existing, created),
                label="test-update",
            ).begin()
            existing.write_bytes(b"new-build")
            created.parent.mkdir(parents=True, exist_ok=True)
            created.write_bytes(b"new-profile")

            transaction.rollback()

            self.assertEqual(existing.read_bytes(), b"old-good")
            self.assertFalse(created.exists())
            self.assertFalse(active_update_root(app_data).exists())

    def test_startup_recovery_restores_uncommitted_transaction(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            app_data = Path(temporary)
            target = app_data / "runtime" / "tools" / "deno.exe"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"known-good")

            UpdateTransaction(app_data, (target,), label="interrupted").begin()
            target.write_bytes(b"half-activated")

            self.assertIs(recover_interrupted_update(app_data), RecoveryOutcome.ROLLBACK_COMPLETED)
            self.assertEqual(target.read_bytes(), b"known-good")
            self.assertFalse(active_update_root(app_data).exists())

    def test_commit_keeps_new_state_and_clears_transaction_marker(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            app_data = Path(temporary)
            target = app_data / "runtime" / "tools" / "ffmpeg.exe"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"old")

            transaction = UpdateTransaction(app_data, (target,), label="commit").begin()
            target.write_bytes(b"new")
            transaction.commit()

            self.assertEqual(target.read_bytes(), b"new")
            self.assertFalse(active_update_root(app_data).exists())
            self.assertIs(recover_interrupted_update(app_data), RecoveryOutcome.NO_RECOVERY_REQUIRED)


    def test_committed_marker_prevents_false_startup_rollback_if_cleanup_stalls(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            app_data = Path(temporary)
            target = app_data / "runtime" / "tools" / "deno.exe"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"old")

            transaction = UpdateTransaction(app_data, (target,), label="commit-cleanup")
            transaction.begin()
            target.write_bytes(b"new-good")
            with mock.patch("ghostblood.update_transaction.shutil.rmtree"):
                transaction.commit()

            self.assertTrue((active_update_root(app_data) / "committed.json").is_file())
            self.assertIs(recover_interrupted_update(app_data), RecoveryOutcome.COMMITTED_CLEANUP_COMPLETED)
            self.assertEqual(target.read_bytes(), b"new-good")
            self.assertFalse(active_update_root(app_data).exists())

    def test_last_known_good_copy_is_hashed_and_can_restore_corruption(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            app_data = Path(temporary)
            target = app_data / "runtime" / "profiles" / "yt-dlp" / "yt-dlp.exe"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"verified-good")

            captured = publish_last_known_good(app_data, (target,), label="before-update")
            self.assertEqual(captured, (target,))
            stored = last_known_good_copy(app_data, target)
            self.assertIsNotNone(stored)
            self.assertEqual(stored.read_bytes(), b"verified-good")

            target.write_bytes(b"corrupt")
            self.assertTrue(restore_last_known_good_file(app_data, target))
            self.assertEqual(target.read_bytes(), b"verified-good")

    def test_last_known_good_manifest_rejects_tampered_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            app_data = Path(temporary)
            target = app_data / "runtime" / "tools" / "ffprobe.exe"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"verified")
            publish_last_known_good(app_data, (target,))
            stored = last_known_good_copy(app_data, target)
            self.assertIsNotNone(stored)
            stored.write_bytes(b"tampered")
            self.assertIsNone(last_known_good_copy(app_data, target))


    def test_profile_and_runtime_updaters_use_shared_transaction_layer(self) -> None:
        project_root = Path(__file__).resolve().parents[1]
        profile_source = (project_root / "ghostblood" / "profile_updates.py").read_text(encoding="utf-8")
        runtime_source = (project_root / "ghostblood" / "runtime_setup.py").read_text(encoding="utf-8")
        runtime_tools = (project_root / "ghostblood" / "runtime_tools.py").read_text(encoding="utf-8")
        window_source = (project_root / "ghostblood" / "window.py").read_text(encoding="utf-8")

        self.assertIn('label="profile-update-set"', profile_source)
        self.assertIn("transaction.rollback()", profile_source)
        self.assertIn("ProfileStore(registry)", profile_source)
        self.assertIn('label="runtime-dependency-update"', runtime_source)
        self.assertIn('label="runtime-before-update"', runtime_source)
        self.assertIn("recover_interrupted_update(app_data)", runtime_tools)
        self.assertIn("last_known_good_copy(app_data, final)", runtime_tools)
        completed_segment = window_source.split("def _profile_update_install_completed", 1)[1].split("def ", 1)[0]
        self.assertNotIn("self.profile_store.ensure_handler(handler)", completed_segment)
        self.assertIn("same durable transaction", completed_segment)

    def test_transaction_rejects_targets_outside_application_data(self) -> None:
        with tempfile.TemporaryDirectory() as temporary, tempfile.TemporaryDirectory() as outside:
            app_data = Path(temporary)
            target = Path(outside) / "not-owned.exe"
            target.write_bytes(b"x")
            with self.assertRaises(ValueError):
                UpdateTransaction(app_data, (target,)).begin()


if __name__ == "__main__":
    unittest.main()
