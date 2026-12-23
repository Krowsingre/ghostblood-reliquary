"""State files are written atomically and coordinated (plan v9 Phase 6, GB-027)."""
from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from ghostblood import atomic_write
from ghostblood.atomic_write import write_text_atomic
from ghostblood.downloader import append_history_record, read_history
from ghostblood.profiles import DownloadProfile, ProfileStore
from ghostblood.servers.sites import SavedSite, SiteStore
from ghostblood.servers.trust import TrustStore


class AtomicWriteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_interrupted_write_keeps_the_old_file_and_no_temp(self) -> None:
        target = self.root / "state.json"
        target.write_text("old")
        with mock.patch.object(atomic_write.os, "replace", side_effect=OSError("power cut")):
            with self.assertRaises(OSError):
                write_text_atomic(target, "new")
        self.assertEqual(target.read_text(), "old")
        self.assertEqual([p.name for p in self.root.iterdir()], ["state.json"])

    def test_write_fsyncs(self) -> None:
        target = self.root / "state.json"
        with mock.patch.object(atomic_write.os, "fsync", wraps=os.fsync) as fsync:
            write_text_atomic(target, "x")
        self.assertGreaterEqual(fsync.call_count, 1)
        self.assertEqual(target.read_text(), "x")

    def test_trust_store_sets_aside_a_malformed_file(self) -> None:
        path = self.root / "known-servers.json"
        path.write_text("{not json")
        store = TrustStore(path)
        store.trust("h.test", 22, "ssh", "fp")
        self.assertEqual(json.loads(path.read_text()), {"ssh|h.test|22": "fp"})
        kept = list(self.root.glob("known-servers.corrupt-*.json"))
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0].read_text(), "{not json")

    def test_site_store_sets_aside_a_malformed_file(self) -> None:
        path = self.root / "sites.json"
        path.write_text("[broken")
        store = SiteStore(path)
        store.save(SavedSite("A", "sftp", "a.test", 22, "u"))
        self.assertEqual([s.name for s in store.list()], ["A"])
        self.assertEqual(len(list(self.root.glob("sites.corrupt-*.json"))), 1)

    def test_concurrent_site_saves_keep_every_site(self) -> None:
        store = SiteStore(self.root / "sites.json")
        threads = [threading.Thread(target=store.save, args=(SavedSite(f"S{n}", "sftp", "a.test", 22, "u"),))
                   for n in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(store.list()), 20)

    def test_concurrent_history_updates_keep_every_record(self) -> None:
        history = self.root / "download-history.json"
        threads = [threading.Thread(target=append_history_record, args=(history, "completed", {"n": n}))
                   for n in range(30)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(read_history(history)["completed"]), 30)

    def test_concurrent_profile_changes_from_two_stores(self) -> None:
        path = self.root / "profiles" / "profiles.json"
        a, b = ProfileStore(path), ProfileStore(path)
        errors: list[Exception] = []

        def add(store, handler):
            try:
                store.ensure_handler(handler)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        t1 = threading.Thread(target=add, args=(a, "yt-dlp"))
        t2 = threading.Thread(target=add, args=(b, "gallery-dl"))
        t1.start(); t2.start(); t1.join(); t2.join()
        self.assertEqual(errors, [])
        self.assertEqual({p.handler for p in a.load()}, {"yt-dlp", "gallery-dl"} | {p.handler for p in a.load()})
        self.assertIn("gallery-dl", {p.handler for p in a.load()})
        self.assertIn("yt-dlp", {p.handler for p in a.load()})
        self.assertFalse(list(path.parent.glob("*.tmp")))


if __name__ == "__main__":
    unittest.main()
