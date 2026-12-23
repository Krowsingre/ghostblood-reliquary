"""Partials survive unrelated failures (plan v9 Phase 4, GB-012 / RP-010).

Each case runs the real worker with a fake download step and then looks at
the staging folder after the worker has fully finished.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from ghostblood.downloader import (
    DownloadRequest, DownloadResult, DownloadWorker, StagingDisposition, resume_incompatible,
)


class DispositionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "profiles").mkdir()

    def worker(self, key: str = "abc123") -> DownloadWorker:
        store = SimpleNamespace(path=self.root / "profiles" / "profiles.json")
        request = DownloadRequest(url="https://a.test/v", mode="video", quality="High",
                                  destination=self.root / "out", partial_key=key)
        return DownloadWorker(store, request)

    def seed(self) -> Path:
        seed = self.worker()
        seed._prepare_staging_workspace()
        folder = seed._staging_root
        (folder / "clip.mp4.part").write_bytes(b"x" * 10)
        seed._cleanup_staging_workspace(keep_partial=True)
        return folder

    def run_with(self, *results: DownloadResult, key: str = "abc123", cancel: bool | None = None):
        worker = self.worker(key)
        queue = list(results)
        calls: list[bool] = []

        def fake_route():
            calls.append(worker._resumed)
            if cancel is not None:
                worker.cancel(keep_partial=cancel)
            return queue.pop(0) if queue else results[-1]

        worker._route_and_download = fake_route  # type: ignore[method-assign]
        worker.run()
        return worker, calls

    def fail(self, error: str, kind: str) -> DownloadResult:
        return DownloadResult(success=False, error=error, failure_kind=kind)

    def test_network_failure_keeps_the_partial_and_does_not_restart(self) -> None:
        folder = self.seed()
        worker, calls = self.run_with(self.fail("Connection reset by peer", "network"))
        self.assertEqual(calls, [True], "no restart from zero after a network failure")
        self.assertEqual(worker.staging_disposition, StagingDisposition.KEEP_FOR_RETRY)
        self.assertTrue((folder / "clip.mp4.part").exists())

    def test_expired_url_and_sign_in_keep_the_partial(self) -> None:
        for error, kind in (("Signature has expired", "session"), ("Sign in to confirm", "authentication"),
                            ("No space left on device", "filesystem")):
            folder = self.seed()
            worker, calls = self.run_with(self.fail(error, kind))
            self.assertEqual(calls, [True], kind)
            self.assertEqual(worker.staging_disposition, StagingDisposition.KEEP_FOR_RETRY, kind)
            self.assertTrue((folder / "clip.mp4.part").exists(), kind)

    def test_resume_incompatible_restarts_once_then_discards(self) -> None:
        folder = self.seed()
        worker, calls = self.run_with(
            self.fail("HTTP Error 416: Range Not Satisfiable", "network"),
            self.fail("HTTP Error 416: Range Not Satisfiable", "network"),
        )
        self.assertEqual(calls, [True, False])
        self.assertEqual(worker.staging_disposition, StagingDisposition.DISCARD_INVALID)
        self.assertFalse(folder.exists())

    def test_unsupported_media_discards(self) -> None:
        folder = self.seed()
        worker, _ = self.run_with(self.fail("Unsupported URL", "source"))
        self.assertEqual(worker.staging_disposition, StagingDisposition.DISCARD_INVALID)
        self.assertFalse(folder.exists())

    def test_cancel_follows_return_to_queue_or_remove(self) -> None:
        folder = self.seed()
        worker, _ = self.run_with(self.fail("stop", "cancelled"), cancel=True)
        self.assertEqual(worker.staging_disposition, StagingDisposition.KEEP_FOR_QUEUE)
        self.assertTrue((folder / "clip.mp4.part").exists())
        worker, _ = self.run_with(self.fail("stop", "cancelled"), cancel=False)
        self.assertEqual(worker.staging_disposition, StagingDisposition.DISCARD_INVALID)
        self.assertFalse(folder.exists())

    def test_without_a_queue_key_nothing_is_kept(self) -> None:
        worker, _ = self.run_with(self.fail("Connection reset by peer", "network"), key="")
        self.assertEqual(worker.staging_disposition, StagingDisposition.DISCARD_INVALID)
        self.assertEqual(list((self.root / "temporary").glob(".media-item-*")), [])

    def test_markers(self) -> None:
        self.assertTrue(resume_incompatible("ERROR: HTTP Error 403: Forbidden"))
        self.assertTrue(resume_incompatible("server does not support resuming"))
        self.assertFalse(resume_incompatible("HTTP Error 404: Not Found"))
        self.assertFalse(resume_incompatible("Connection reset"))


if __name__ == "__main__":
    unittest.main()
