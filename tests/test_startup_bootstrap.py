from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ghostblood.runtime_tools import configure_sandbox_runtime
from ghostblood.startup_bootstrap import (
    StartupBootstrapError,
    cleanup_stale_startup_state,
    perform_startup_bootstrap,
)
from ghostblood.update_transaction import UpdateTransaction, active_update_root


class StartupBootstrapTests(unittest.TestCase):
    @staticmethod
    def _paths(root: Path) -> SimpleNamespace:
        app_data = root / "app-data"
        return SimpleNamespace(
            app_data=app_data,
            temporary=app_data / "temporary",
            logs=app_data / "logs",
            runtime=app_data / "runtime",
            runtime_profiles=app_data / "runtime" / "profiles",
            runtime_tools=app_data / "runtime" / "tools",
        )

    def test_empty_current_product_state_is_a_valid_startup(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            paths = self._paths(Path(temporary))
            result = perform_startup_bootstrap(paths)
            self.assertEqual(result.ready_handlers, ())
            self.assertEqual(result.available_runtime_tools, ())
            self.assertFalse(result.recovered_update)
            self.assertIsNotNone(result.diagnostic_file)
            payload = json.loads(result.diagnostic_file.read_text(encoding="utf-8"))
            self.assertEqual(payload["status"], "ready")
            self.assertEqual(payload["ready_handlers"], [])

    def test_startup_recovers_valid_uncommitted_transaction_before_publish(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            paths = self._paths(Path(temporary))
            target = paths.app_data / "runtime" / "profiles" / "yt-dlp" / "metadata.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("old", encoding="utf-8")
            UpdateTransaction(paths.app_data, (target,), label="startup-test").begin()
            target.write_text("partial-new", encoding="utf-8")

            result = perform_startup_bootstrap(paths)
            self.assertTrue(result.recovered_update)
            self.assertEqual(target.read_text(encoding="utf-8"), "old")
            self.assertFalse(active_update_root(paths.app_data).exists())

    def test_corrupt_interrupted_transaction_blocks_runtime_publication(self) -> None:
        with tempfile.TemporaryDirectory() as temporary, patch.dict(os.environ, {}, clear=False):
            app_data = Path(temporary) / "app-data"
            active = active_update_root(app_data)
            active.mkdir(parents=True)
            (active / "manifest.json").write_text("not-json", encoding="utf-8")

            with self.assertRaisesRegex(RuntimeError, "could not safely recover"):
                configure_sandbox_runtime(app_data)
            self.assertTrue(active.is_dir())

    def test_cleanup_removes_only_stale_owned_temporary_state(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            paths = self._paths(Path(temporary))
            paths.temporary.mkdir(parents=True)
            paths.runtime.mkdir(parents=True)
            paths.runtime_tools.mkdir(parents=True)
            stale_file = paths.temporary / "old-preview.tmp"
            fresh_file = paths.temporary / "current-preview.tmp"
            stale_stage = paths.runtime / ".initial-setup-backup-old"
            stale_file.write_bytes(b"old")
            fresh_file.write_bytes(b"new")
            stale_stage.mkdir()
            (stale_stage / "payload.bin").write_bytes(b"x")
            now = time.time()
            old = now - (48 * 60 * 60)
            os.utime(stale_file, (old, old))
            os.utime(stale_stage, (old, old))

            result = cleanup_stale_startup_state(paths, now=now)
            self.assertFalse(stale_file.exists())
            self.assertFalse(stale_stage.exists())
            self.assertTrue(fresh_file.is_file())
            self.assertIn(stale_file, result.removed_paths)
            self.assertIn(stale_stage, result.removed_paths)

    def test_bootstrap_failure_is_persisted_and_home_must_remain_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            paths = self._paths(Path(temporary))
            paths.app_data.mkdir(parents=True)
            paths.temporary.mkdir()
            paths.logs.mkdir()
            paths.runtime.write_text("not-a-directory", encoding="utf-8")

            with self.assertRaises(StartupBootstrapError) as context:
                perform_startup_bootstrap(paths)
            error = context.exception
            self.assertIn("Runtime preparation failed", str(error))
            self.assertIsNotNone(error.diagnostic_file)
            payload = json.loads(error.diagnostic_file.read_text(encoding="utf-8"))
            self.assertEqual(payload["status"], "failed")
            self.assertIn("runtime", payload["detail"].lower())


if __name__ == "__main__":
    unittest.main()
