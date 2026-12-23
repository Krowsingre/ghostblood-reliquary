"""RP-009, V2A-013..015: explicit runtime recovery outcomes and commit markers."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ghostblood import runtime_tools, update_transaction
from ghostblood.update_transaction import (
    RecoveryOutcome,
    UpdateTransaction,
    active_update_root,
    recover_interrupted_update,
)


class RecoveryOutcomeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.app_data = Path(self._tmp.name)
        self.target = self.app_data / "runtime" / "tools" / "deno.exe"
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b"old")
        self.addCleanup(setattr, runtime_tools, "_LAST_RECOVERY", RecoveryOutcome.NO_RECOVERY_REQUIRED)

    @property
    def active(self) -> Path:
        return active_update_root(self.app_data)

    def _committed_but_not_cleaned(self) -> UpdateTransaction:
        transaction = UpdateTransaction(self.app_data, (self.target,), label="t").begin()
        self.target.write_bytes(b"new-good")
        with mock.patch("ghostblood.update_transaction.shutil.rmtree"):
            transaction.commit()
        return transaction

    def test_outcomes_have_no_truth_value(self) -> None:
        with self.assertRaises(TypeError):
            bool(RecoveryOutcome.ROLLBACK_COMPLETED)

    def test_nothing_to_recover(self) -> None:
        self.assertIs(recover_interrupted_update(self.app_data), RecoveryOutcome.NO_RECOVERY_REQUIRED)

    def test_transaction_id_is_in_manifest_and_marker(self) -> None:
        transaction = self._committed_but_not_cleaned()
        manifest = json.loads((self.active / "manifest.json").read_text())
        marker = json.loads((self.active / "committed.json").read_text())
        self.assertEqual(len(transaction.transaction_id), 32)
        self.assertEqual(manifest["transaction_id"], transaction.transaction_id)
        self.assertEqual(marker["transaction_id"], transaction.transaction_id)

    def _bad_marker(self, content: str) -> None:
        self._committed_but_not_cleaned()
        (self.active / "committed.json").write_text(content, encoding="utf-8")
        outcome = recover_interrupted_update(self.app_data)
        self.assertIs(outcome, RecoveryOutcome.MANUAL_INTERVENTION_REQUIRED)
        self.assertTrue(self.active.is_dir())  # recovery material kept
        self.assertEqual(self.target.read_bytes(), b"new-good")  # nothing rolled back or removed
        self.assertFalse(outcome.runtime_usable)

    def test_empty_marker_is_not_trusted(self) -> None:
        self._bad_marker("")

    def test_truncated_marker_is_not_trusted(self) -> None:
        self._bad_marker('{"schema_version": 1, "transac')

    def test_wrong_version_marker_is_not_trusted(self) -> None:
        tid = json.loads((self.active / "manifest.json").read_text())["transaction_id"] if self.active.exists() else ""
        self._bad_marker(json.dumps({"schema_version": 99, "transaction_id": tid}))

    def test_marker_from_another_transaction_is_not_trusted(self) -> None:
        self._bad_marker(json.dumps({"schema_version": 1, "transaction_id": "someone-else"}))

    def test_valid_marker_with_failed_cleanup_keeps_the_good_install(self) -> None:
        self._committed_but_not_cleaned()
        with mock.patch("ghostblood.update_transaction.shutil.rmtree"):
            outcome = recover_interrupted_update(self.app_data)
        self.assertIs(outcome, RecoveryOutcome.COMMITTED_CLEANUP_PENDING)
        self.assertTrue(outcome.runtime_usable)
        self.assertFalse(outcome.allows_mutation)
        self.assertEqual(self.target.read_bytes(), b"new-good")
        # Repeated starts: once cleanup works, it completes.
        self.assertIs(recover_interrupted_update(self.app_data), RecoveryOutcome.COMMITTED_CLEANUP_COMPLETED)
        self.assertIs(recover_interrupted_update(self.app_data), RecoveryOutcome.NO_RECOVERY_REQUIRED)
        self.assertEqual(self.target.read_bytes(), b"new-good")

    def test_pending_cleanup_publishes_the_runtime_but_blocks_new_updates(self) -> None:
        self._committed_but_not_cleaned()
        with mock.patch("ghostblood.update_transaction.shutil.rmtree"):
            runtime_tools.configure_sandbox_runtime(self.app_data)  # does not raise
        self.assertIs(runtime_tools.last_recovery_outcome(), RecoveryOutcome.COMMITTED_CLEANUP_PENDING)
        self.assertTrue(runtime_tools.runtime_mutation_blocked(self.app_data))
        with mock.patch("ghostblood.update_transaction.shutil.rmtree"), self.assertRaises(RuntimeError):
            UpdateTransaction(self.app_data, (self.target,)).begin()
        self.assertEqual(self.target.read_bytes(), b"new-good")

    def test_legacy_marker_without_ids_is_accepted(self) -> None:
        # Written by builds before transaction ids (RP-023 compatibility).
        self.active.mkdir(parents=True)
        (self.active / "manifest.json").write_text(json.dumps(
            {"schema_version": 1, "label": "x", "entries": [{"path": "runtime/tools/deno.exe", "existed": True}]}))
        (self.active / "files" / "runtime" / "tools").mkdir(parents=True)
        (self.active / "files" / "runtime" / "tools" / "deno.exe").write_bytes(b"older")
        (self.active / "committed.json").write_text(json.dumps({"schema_version": 1, "label": "x"}))
        self.assertIs(recover_interrupted_update(self.app_data), RecoveryOutcome.COMMITTED_CLEANUP_COMPLETED)
        self.assertEqual(self.target.read_bytes(), b"old")

    def test_unreadable_manifest_is_kept(self) -> None:
        self.active.mkdir(parents=True)
        (self.active / "manifest.json").write_text("not json")
        outcome = recover_interrupted_update(self.app_data)
        self.assertIs(outcome, RecoveryOutcome.JOURNAL_INVALID)
        self.assertTrue(self.active.is_dir())
        with self.assertRaisesRegex(RuntimeError, "journal-invalid"):
            runtime_tools.configure_sandbox_runtime(self.app_data)
        self.assertTrue(runtime_tools.runtime_mutation_blocked(self.app_data))

    def test_missing_snapshot_needs_a_person(self) -> None:
        UpdateTransaction(self.app_data, (self.target,)).begin()
        self.target.write_bytes(b"half")
        for snapshot in (self.active / "files").rglob("deno.exe"):
            snapshot.unlink()
        self.assertIs(recover_interrupted_update(self.app_data), RecoveryOutcome.MANUAL_INTERVENTION_REQUIRED)
        self.assertTrue(self.active.is_dir())
        self.assertEqual(self.target.read_bytes(), b"half")

    def test_untouched_targets_just_drop_the_journal(self) -> None:
        UpdateTransaction(self.app_data, (self.target,)).begin()
        self.assertIs(recover_interrupted_update(self.app_data), RecoveryOutcome.ROLLBACK_COMPLETED)
        self.assertFalse(self.active.exists())
        self.assertEqual(self.target.read_bytes(), b"old")

    def test_failed_restore_keeps_everything_and_can_be_repeated(self) -> None:
        UpdateTransaction(self.app_data, (self.target,)).begin()
        self.target.write_bytes(b"half")
        with mock.patch("ghostblood.update_transaction._copy_file_atomic", side_effect=OSError("disk")):
            self.assertIs(recover_interrupted_update(self.app_data), RecoveryOutcome.RECOVERY_FAILED)
        self.assertTrue(self.active.is_dir())
        self.assertIs(recover_interrupted_update(self.app_data), RecoveryOutcome.ROLLBACK_COMPLETED)
        self.assertEqual(self.target.read_bytes(), b"old")

    def test_restore_that_does_not_take_is_not_reported_as_success(self) -> None:
        UpdateTransaction(self.app_data, (self.target,)).begin()
        self.target.write_bytes(b"half")
        with mock.patch("ghostblood.update_transaction._copy_file_atomic"):  # silently does nothing
            self.assertIs(recover_interrupted_update(self.app_data), RecoveryOutcome.RECOVERY_FAILED)
        self.assertTrue(self.active.is_dir())

    def test_begin_after_a_cleaned_committed_journal_proceeds(self) -> None:
        # V2A-015: begin() used to raise after recovery had cleaned up a committed journal.
        self._committed_but_not_cleaned()
        transaction = UpdateTransaction(self.app_data, (self.target,)).begin()
        self.assertTrue(transaction.active)
        transaction.commit()

    def test_startup_records_the_outcome(self) -> None:
        from ghostblood.startup_bootstrap import perform_startup_bootstrap

        class Paths:
            pass

        paths = Paths()
        paths.app_data = self.app_data
        paths.temporary = self.app_data / "tmp"
        paths.logs = self.app_data / "logs"
        paths.runtime = self.app_data / "runtime"
        paths.runtime_profiles = paths.runtime / "profiles"
        paths.runtime_tools = paths.runtime / "tools"
        UpdateTransaction(self.app_data, (self.target,)).begin()
        self.target.write_bytes(b"half")
        result = perform_startup_bootstrap(paths)
        self.assertTrue(result.recovered_update)
        self.assertEqual(result.recovery_outcome, "rollback-completed")
        payload = json.loads(result.diagnostic_file.read_text(encoding="utf-8"))
        self.assertEqual(payload["recovery_outcome"], "rollback-completed")


if __name__ == "__main__":
    unittest.main()
