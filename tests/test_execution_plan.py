from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from ghostblood.download_queue import QueueItem
from ghostblood.execution_plan import (
    PlanningError,
    build_execution_plan,
    media_item_key,
    queue_items_from_source,
    select_source_item,
)
from ghostblood.profiles import default_profiles
from ghostblood.source_resolver import ResolvedSource, ResolutionState


class ExecutionPlanTests(unittest.TestCase):
    def gallery_source(self, *urls: str) -> ResolvedSource:
        items = tuple(
            {
                "url": url,
                "title": f"Item {index}",
                "artist_name": "Artist",
                "direct": True,
                "execution_profile_id": "gallery-dl",
                "handler_source_url": "https://gallery.test/post",
                "handler_item_index": index,
                "has_audio": True,
                "has_video": True,
                "request_headers": (("Referer", "https://gallery.test/post"),),
                "available_formats": ({"format_id": "stream-0", "vcodec": "h264", "acodec": "aac"},),
                "temporary_source": True,
            }
            for index, url in enumerate(urls, 1)
        )
        return ResolvedSource(
            True,
            ResolutionState.DOWNLOADABLE,
            "https://gallery.test/post",
            method="gallery-dl",
            profile_id="gallery-dl",
            profile_name="gallery-dl",
            source_title="Gallery Post",
            media_title="Gallery Post",
            media_items=items,
            has_audio=True,
            has_video=True,
            temporary_source=True,
        )

    def test_media_item_key_ignores_known_expiring_query_values(self) -> None:
        first = media_item_key("https://cdn.test/a.mp4?token=old&variant=main")
        refreshed = media_item_key("https://cdn.test/a.mp4?token=new&variant=main")
        aws_old = media_item_key("https://cdn.test/a.mp4?X-Amz-Signature=old&variant=main")
        aws_new = media_item_key("https://cdn.test/a.mp4?X-Amz-Signature=new&variant=main")
        other = media_item_key("https://cdn.test/b.mp4?token=new&variant=main")
        changed_variant = media_item_key("https://cdn.test/a.mp4?token=new&variant=alt")
        self.assertEqual(first, refreshed)
        self.assertEqual(aws_old, aws_new)
        self.assertNotEqual(first, other)
        self.assertNotEqual(first, changed_variant)

    def test_gallery_source_expands_to_one_queue_item_per_direct_media_url(self) -> None:
        source = self.gallery_source(
            "https://cdn.test/a.mp4?token=old",
            "https://cdn.test/b.mp4?token=old",
        )
        items = queue_items_from_source(source)
        self.assertEqual(len(items), 2)
        self.assertEqual([item.url for item in items], [source.original_url, source.original_url])
        self.assertEqual(
            [item.resolved_url for item in items],
            ["https://cdn.test/a.mp4?token=old", "https://cdn.test/b.mp4?token=old"],
        )
        self.assertEqual([item.folder_name for item in items], ["Gallery Post", "Gallery Post"])
        self.assertTrue(all(item.item_key for item in items))
        self.assertNotEqual(items[0].item_key, items[1].item_key)
        self.assertEqual(items[0].request_headers, (("Referer", "https://gallery.test/post"),))

    def test_gallery_execution_plan_keeps_gallery_handler_and_exact_range(self) -> None:
        item = queue_items_from_source(
            self.gallery_source("https://cdn.test/a.mp4?token=old")
        )[0]
        with tempfile.TemporaryDirectory() as folder:
            plan = build_execution_plan(
                item, "video", "High", Path(folder), default_profiles()
            )
        self.assertEqual(plan.original_url, "https://gallery.test/post")
        self.assertEqual(plan.resolved_url, "https://cdn.test/a.mp4?token=old")
        self.assertEqual(plan.target_url, "https://gallery.test/post")
        self.assertEqual(plan.profile_id, "gallery-dl")
        self.assertEqual(plan.handler, "gallery-dl")
        self.assertEqual(plan.handler_item_index, 1)
        self.assertEqual(plan.item_key, item.item_key)
        self.assertEqual(plan.selector, "bestvideo*+bestaudio/best")
        self.assertEqual(plan.sort, "res:1080,fps,hdr:12")
        self.assertEqual(plan.processing, ("merge_mp4",))
        self.assertEqual(plan.request_headers, item.request_headers)

    def test_gallery_direct_target_can_use_ytdlp_only_when_explicitly_independent(self) -> None:
        source = self.gallery_source("https://cdn.test/a.mp4?token=old")
        descriptor = dict(source.media_items[0])
        descriptor["execution_profile_id"] = "yt-dlp"
        descriptor["independent_target"] = True
        item = queue_items_from_source(replace(source, media_items=(descriptor,)))[0]
        plan = build_execution_plan(
            item, "video", "Highest", Path("downloads"), default_profiles()
        )
        self.assertEqual(plan.profile_id, "yt-dlp")
        self.assertEqual(plan.handler, "yt-dlp")
        self.assertEqual(plan.target_url, item.resolved_url)
        self.assertEqual(plan.handler_item_index, 0)

    def test_gallery_direct_target_cannot_switch_to_ytdlp_without_independence_proof(self) -> None:
        source = self.gallery_source("https://cdn.test/a.mp4?token=old")
        descriptor = dict(source.media_items[0])
        descriptor["execution_profile_id"] = "yt-dlp"
        descriptor["independent_target"] = False
        item = queue_items_from_source(replace(source, media_items=(descriptor,)))[0]
        with self.assertRaisesRegex(PlanningError, "not been proven independently executable"):
            build_execution_plan(
                item, "video", "Highest", Path("downloads"), default_profiles()
            )

    def test_audio_plan_centralizes_selector_sort_and_processing(self) -> None:
        item = QueueItem(
            url="https://example.test/audio",
            resolved_url="https://example.test/audio",
            resolver_profile_id="yt-dlp",
            resolver_method="yt-dlp",
            has_audio=True,
            has_video=False,
            media_items=({"has_audio": True, "has_video": False},),
        )
        plan = build_execution_plan(
            item, "audio", "Lowest", Path("downloads"), default_profiles()
        )
        self.assertEqual(plan.selector, "worstaudio/worst")
        self.assertEqual(plan.sort, "+abr,+asr,+channels")
        self.assertEqual(plan.processing, ("extract_audio",))

    def test_gallery_refresh_selects_same_item_after_token_change(self) -> None:
        old_source = self.gallery_source(
            "https://cdn.test/a.mp4?token=old",
            "https://cdn.test/b.mp4?token=old",
        )
        selected = queue_items_from_source(old_source)[1]
        refreshed = self.gallery_source(
            "https://cdn.test/a.mp4?token=new",
            "https://cdn.test/b.mp4?token=new",
        )
        current = select_source_item(refreshed, selected.item_key)
        self.assertEqual(current.resolved_url, "https://cdn.test/b.mp4?token=new")
        self.assertEqual(current.item_key, selected.item_key)

    def test_gallery_refresh_prefers_extractor_file_identity_over_direct_url(self) -> None:
        def source(target: str, file_id: str) -> ResolvedSource:
            return ResolvedSource(
                True,
                ResolutionState.DOWNLOADABLE,
                "https://gallery.test/item/permanent-slug",
                method="gallery-dl",
                profile_id="gallery-dl",
                profile_name="gallery-dl",
                media_items=(
                    {
                        "url": target,
                        "direct": True,
                        "metadata": {
                            "title": "Example",
                            "audioFile": {"id": file_id},
                        },
                        "has_audio": True,
                        "has_video": False,
                    },
                ),
            )

        selected = queue_items_from_source(
            source("https://old-cdn.test/signed/first.webm?token=old", "media-123")
        )[0]
        refreshed = source(
            "https://new-cdn.test/completely/different/path.webm?token=new",
            "media-123",
        )
        current = select_source_item(refreshed, selected.item_key)
        self.assertEqual(
            current.resolved_url,
            "https://new-cdn.test/completely/different/path.webm?token=new",
        )
        self.assertEqual(current.item_key, selected.item_key)

    def test_gallery_refresh_rejects_changed_extractor_file_identity(self) -> None:
        def source(file_id: str) -> ResolvedSource:
            return ResolvedSource(
                True,
                ResolutionState.DOWNLOADABLE,
                "https://gallery.test/item/permanent-slug",
                method="gallery-dl",
                profile_id="gallery-dl",
                profile_name="gallery-dl",
                media_items=(
                    {
                        "url": "https://cdn.test/same.webm?token=current",
                        "direct": True,
                        "metadata": {"audioFile": {"id": file_id}},
                        "has_audio": True,
                        "has_video": False,
                    },
                ),
            )

        selected = queue_items_from_source(source("media-123"))[0]
        with self.assertRaisesRegex(PlanningError, "no longer identifiable"):
            select_source_item(source("media-999"), selected.item_key)

    def test_gallery_refresh_fails_instead_of_switching_items(self) -> None:
        old = queue_items_from_source(
            self.gallery_source("https://cdn.test/a.mp4?token=old")
        )[0]
        refreshed = self.gallery_source("https://cdn.test/different.mp4?token=new")
        with self.assertRaisesRegex(PlanningError, "no longer identifiable"):
            select_source_item(refreshed, old.item_key)

    def test_legacy_direct_url_item_key_can_rebind_to_new_v2_identity(self) -> None:
        source = ResolvedSource(
            True,
            ResolutionState.DOWNLOADABLE,
            "https://gallery.test/item/permanent-slug",
            method="gallery-dl",
            profile_id="gallery-dl",
            profile_name="gallery-dl",
            media_items=(
                {
                    "url": "https://cdn.test/audio.webm?token=fresh",
                    "direct": True,
                    "metadata": {"audioFile": {"id": "media-123"}},
                    "has_audio": True,
                    "has_video": False,
                },
            ),
        )
        legacy_key = media_item_key("https://cdn.test/audio.webm?token=old")
        current = select_source_item(source, legacy_key)
        self.assertTrue(current.item_key.startswith("v2:"))
        self.assertNotEqual(current.item_key, legacy_key)

    def test_duplicate_gallery_identity_fails_closed(self) -> None:
        source = self.gallery_source(
            "https://cdn.test/a.mp4?token=one",
            "https://cdn.test/a.mp4?token=two",
        )
        with self.assertRaisesRegex(PlanningError, "ambiguous duplicate"):
            queue_items_from_source(source)

    def test_grouped_ytdlp_items_become_independent_queue_sources(self) -> None:
        source = ResolvedSource(
            True,
            ResolutionState.DOWNLOADABLE,
            "https://example.test/playlist",
            method="yt-dlp",
            profile_id="yt-dlp",
            profile_name="yt-dlp",
            source_title="Playlist",
            is_grouped=True,
            media_items=(
                {"url": "https://example.test/one", "title": "One", "has_video": True},
                {"url": "https://example.test/two", "title": "Two", "has_video": True},
            ),
        )
        items = queue_items_from_source(source)
        self.assertEqual([item.url for item in items], ["https://example.test/one", "https://example.test/two"])
        self.assertEqual([item.resolved_url for item in items], ["https://example.test/one", "https://example.test/two"])
        self.assertEqual([item.folder_name for item in items], ["Playlist", "Playlist"])
        self.assertEqual([item.item_key for item in items], ["", ""])

    def test_embedded_gallery_resolution_uses_same_per_item_planning(self) -> None:
        source = replace(
            self.gallery_source("https://cdn.test/a.mp4?token=old"),
            method="embedded-media",
        )
        item = queue_items_from_source(source)[0]
        self.assertEqual(item.url, source.original_url)
        self.assertTrue(item.item_key)
        plan = build_execution_plan(
            item, "video", "Highest", Path("downloads"), default_profiles()
        )
        self.assertEqual(plan.profile_id, "gallery-dl")
        self.assertEqual(plan.target_url, source.resolved_url or source.original_url)
        self.assertEqual(plan.resolved_url, "https://cdn.test/a.mp4?token=old")
        self.assertEqual(plan.handler_item_index, 1)

    def test_gallery_plan_requires_its_resolver_owned_execution_profile(self) -> None:
        profiles = default_profiles()
        for profile in profiles:
            if profile.id == "gallery-dl":
                profile.enabled = False
        item = queue_items_from_source(
            self.gallery_source("https://cdn.test/a.mp4?token=old")
        )[0]
        with self.assertRaisesRegex(PlanningError, "execution profile is unavailable"):
            build_execution_plan(item, "video", "Highest", Path("downloads"), profiles)


class WorkerPlanRefreshTests(unittest.TestCase):
    def setUp(self) -> None:
        from tests.test_download_pipeline_reliability import _downloader_module
        downloader = _downloader_module()

        self.downloader = downloader
        self.DownloadRequest = downloader.DownloadRequest
        self.DownloadWorker = downloader.DownloadWorker

        class Store:
            def load(self):
                return default_profiles()

        self.store = Store()

    def gallery_source(self, *urls: str) -> ResolvedSource:
        return ExecutionPlanTests().gallery_source(*urls)

    def test_worker_refresh_rebuilds_plan_for_same_gallery_item(self) -> None:
        old_source = self.gallery_source(
            "https://cdn.test/a.mp4?token=old",
            "https://cdn.test/b.mp4?token=old",
        )
        selected = queue_items_from_source(old_source)[0]
        plan = build_execution_plan(
            selected, "video", "Highest", Path("downloads"), default_profiles()
        )
        request = self.DownloadRequest(
            url=plan.original_url,
            mode="video",
            quality="Highest",
            destination=Path("downloads"),
            preferred_profile_id=plan.profile_id,
            preflight_resolved=True,
            resolved_url=plan.target_url,
            resolver_method=selected.resolver_method,
            request_headers=plan.request_headers,
            temporary_source=True,
            has_audio=selected.has_audio,
            has_video=selected.has_video,
            media_items=selected.media_items,
            item_key=selected.item_key,
            available_formats=selected.available_formats,
            execution_plan=plan,
        )
        worker = self.DownloadWorker(self.store, request)
        refreshed = self.gallery_source(
            "https://cdn.test/a.mp4?token=fresh",
            "https://cdn.test/b.mp4?token=fresh",
        )
        worker._apply_resolved_source(refreshed)
        self.assertEqual(worker.request.item_key, selected.item_key)
        self.assertEqual(worker.request.resolved_url, "https://cdn.test/a.mp4?token=fresh")
        self.assertEqual(worker.request.resolved_url, "https://cdn.test/a.mp4?token=fresh")
        self.assertEqual(worker.request.execution_plan.resolved_url, "https://cdn.test/a.mp4?token=fresh")
        self.assertEqual(worker.request.execution_plan.target_url, "https://gallery.test/post")
        self.assertEqual(worker.request.execution_plan.handler_item_index, 1)
        self.assertEqual(worker.request.preferred_profile_id, "gallery-dl")

    def test_worker_refresh_refuses_different_gallery_item(self) -> None:
        old = queue_items_from_source(
            self.gallery_source("https://cdn.test/a.mp4?token=old")
        )[0]
        plan = build_execution_plan(old, "video", "Highest", Path("downloads"), default_profiles())
        request = self.DownloadRequest(
            url=plan.original_url,
            mode="video",
            quality="Highest",
            destination=Path("downloads"),
            preferred_profile_id=plan.profile_id,
            preflight_resolved=True,
            resolved_url=plan.target_url,
            resolver_method=old.resolver_method,
            has_audio=True,
            has_video=True,
            media_items=old.media_items,
            item_key=old.item_key,
            execution_plan=plan,
        )
        worker = self.DownloadWorker(self.store, request)
        with self.assertRaisesRegex(PlanningError, "no longer identifiable"):
            worker._apply_resolved_source(
                self.gallery_source("https://cdn.test/other.mp4?token=fresh")
            )

    def test_gallery_plan_executes_only_selected_handler_range(self) -> None:
        from unittest.mock import patch

        selected = queue_items_from_source(
            self.gallery_source(
                "https://cdn.test/a.mp4?token=old",
                "https://cdn.test/b.mp4?token=old",
            )
        )[1]
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder)
            plan = build_execution_plan(
                selected, "video", "High", destination, default_profiles()
            )
            request = self.DownloadRequest(
                url=plan.original_url,
                mode="video",
                quality="High",
                destination=destination,
                preferred_profile_id=plan.profile_id,
                preflight_resolved=True,
                resolved_url=plan.resolved_url,
                resolver_method=selected.resolver_method,
                request_headers=plan.request_headers,
                has_audio=True,
                has_video=True,
                media_items=selected.media_items,
                item_key=selected.item_key,
                execution_plan=plan,
                acceleration_enabled=False,
            )
            worker = self.DownloadWorker(self.store, request)
            captured = []
            worker._run_process = lambda args, **kwargs: (captured.append(args) or (1, ["expected test stop"]))
            profile = next(profile for profile in default_profiles() if profile.id == "gallery-dl")
            with patch.object(self.downloader, "sandbox_which", return_value="gallery-dl"):
                result = worker._download_gallery_dl_standard(profile)
        self.assertFalse(result.success)
        self.assertEqual(len(captured), 1)
        args = captured[0]
        self.assertEqual(args[-1], "https://gallery.test/post")
        self.assertIn("--range", args)
        self.assertEqual(args[args.index("--range") + 1], "2")
        self.assertNotIn("https://cdn.test/b.mp4?token=old", args)

    def test_audiochan_regression_executes_original_url_with_gallery_range(self) -> None:
        from unittest.mock import patch

        original = "https://audiochan.com/a/0sAmEvNbTxiBiNYjgi"
        direct = "https://media.audiochan.test/audio/123.webm?token=temporary"
        source = ResolvedSource(
            True,
            ResolutionState.DOWNLOADABLE,
            original,
            resolved_url=original,
            method="gallery-dl",
            profile_id="gallery-dl",
            profile_name="gallery-dl",
            media_items=(
                {
                    "url": direct,
                    "direct": True,
                    "execution_profile_id": "gallery-dl",
                    "handler_source_url": original,
                    "handler_item_index": 1,
                    "metadata": {
                        "audioFile": {
                            "id": "audio-file-123",
                            "filename": "regression.webm",
                            "url": direct,
                            "stream_url": direct,
                            "created_at": "2026-08-01T00:00:00Z",
                            "updated_at": "2026-08-01T00:00:00Z",
                        }
                    },
                    "has_audio": True,
                    "has_video": False,
                },
            ),
            has_audio=True,
            has_video=False,
        )
        selected = queue_items_from_source(source)[0]
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder)
            plan = build_execution_plan(
                selected, "audio", "Highest", destination, default_profiles()
            )
            request = self.DownloadRequest(
                url=plan.original_url,
                mode="audio",
                quality="Highest",
                destination=destination,
                preferred_profile_id=plan.profile_id,
                preflight_resolved=True,
                resolved_url=plan.resolved_url,
                resolver_method=selected.resolver_method,
                request_headers=plan.request_headers,
                has_audio=True,
                has_video=False,
                media_items=selected.media_items,
                item_key=selected.item_key,
                execution_plan=plan,
                acceleration_enabled=True,
            )
            worker = self.DownloadWorker(self.store, request)
            captured = []
            worker._run_process = lambda args, **kwargs: (
                captured.append(args) or (1, ["expected test stop"])
            )
            profile = next(
                profile for profile in default_profiles() if profile.id == "gallery-dl"
            )
            with patch.object(self.downloader, "sandbox_which", return_value="gallery-dl"):
                result = worker._download_gallery_dl_standard(profile)

        self.assertFalse(result.success)
        self.assertEqual(len(captured), 1)
        args = captured[0]
        self.assertEqual(args[-1], original)
        self.assertIn("--range", args)
        self.assertEqual(args[args.index("--range") + 1], "1")
        self.assertNotIn(direct, args)
        self.assertEqual(plan.handler, "gallery-dl")
        self.assertEqual(plan.profile_id, "gallery-dl")

    def test_gallery_execution_does_not_bypass_handler_with_segmented_direct_download(self) -> None:
        from unittest.mock import patch

        selected = queue_items_from_source(
            self.gallery_source(
                "https://cdn.test/a.mp4?token=old",
                "https://cdn.test/b.mp4?token=old",
            )
        )[1]
        plan = build_execution_plan(
            selected, "video", "High", Path("downloads"), default_profiles()
        )
        request = self.DownloadRequest(
            url=plan.original_url,
            mode="video",
            quality="High",
            destination=Path("downloads"),
            preferred_profile_id=plan.profile_id,
            preflight_resolved=True,
            resolved_url=plan.resolved_url,
            resolver_method=selected.resolver_method,
            has_audio=True,
            has_video=True,
            media_items=selected.media_items,
            item_key=selected.item_key,
            execution_plan=plan,
            acceleration_enabled=True,
            acceleration_connections=8,
        )
        worker = self.DownloadWorker(self.store, request)
        profile = next(profile for profile in default_profiles() if profile.id == "gallery-dl")
        expected = self.downloader.DownloadResult(success=False, error="fixture")
        with patch.object(worker, "_download_gallery_dl_standard", return_value=expected) as standard:
            result = worker._download_gallery_dl(profile)
        self.assertIs(result, expected)
        standard.assert_called_once_with(profile)
        source = Path(self.downloader.__file__).read_text(encoding="utf-8")
        self.assertNotIn("_download_gallery_dl_accelerated", source)
        self.assertNotIn("SegmentedDownloader", source)

    def test_refresh_rebuilds_gallery_range_after_collection_reordering(self) -> None:
        def source(order: tuple[str, ...]) -> ResolvedSource:
            descriptors = tuple(
                {
                    "url": f"https://cdn.test/{file_id}.webm?token=current",
                    "direct": True,
                    "execution_profile_id": "gallery-dl",
                    "handler_source_url": "https://gallery.test/post",
                    "handler_item_index": index,
                    "metadata": {"audioFile": {"id": file_id}},
                    "has_audio": True,
                    "has_video": False,
                }
                for index, file_id in enumerate(order, 1)
            )
            return ResolvedSource(
                True,
                ResolutionState.DOWNLOADABLE,
                "https://gallery.test/post",
                resolved_url="https://gallery.test/post",
                method="gallery-dl",
                profile_id="gallery-dl",
                profile_name="gallery-dl",
                media_items=descriptors,
                is_grouped=True,
            )

        old = queue_items_from_source(source(("a", "b")))[1]
        old_plan = build_execution_plan(old, "audio", "Highest", Path("downloads"), default_profiles())
        self.assertEqual(old_plan.handler_item_index, 2)
        refreshed_item = select_source_item(source(("b", "a")), old.item_key)
        refreshed_plan = build_execution_plan(
            refreshed_item, "audio", "Highest", Path("downloads"), default_profiles()
        )
        self.assertEqual(refreshed_plan.handler_item_index, 1)
        self.assertEqual(refreshed_plan.item_key, old.item_key)

    def test_history_records_item_identity_and_execution_plan(self) -> None:
        DownloadResult = self.downloader.DownloadResult
        history_record = self.downloader.history_record

        item = queue_items_from_source(
            self.gallery_source("https://cdn.test/a.mp4?token=old")
        )[0]
        plan = build_execution_plan(item, "video", "Highest", Path("downloads"), default_profiles())
        request = self.DownloadRequest(
            url=plan.original_url,
            mode="video",
            quality="Highest",
            destination=Path("downloads"),
            preferred_profile_id=plan.profile_id,
            preflight_resolved=True,
            resolved_url=plan.target_url,
            resolver_method=item.resolver_method,
            has_audio=True,
            has_video=True,
            media_items=item.media_items,
            item_key=item.item_key,
            execution_plan=plan,
        )
        record = history_record(
            request,
            DownloadResult(True, profile_id="gallery-dl", profile_name="gallery-dl", output_path="out.mp4", output_verified=True),
        )
        self.assertEqual(record["url"], "https://gallery.test/post")
        self.assertEqual(record["item_key"], item.item_key)
        self.assertNotIn("target_url", record["execution_plan"])
        self.assertEqual(record["execution_plan"]["handler"], "gallery-dl")


if __name__ == "__main__":
    unittest.main()

class HandlerBackedPlanningTests(unittest.TestCase):
    @staticmethod
    def single_source() -> ResolvedSource:
        return ResolvedSource(
            True,
            ResolutionState.DOWNLOADABLE,
            "https://opaque.test/post",
            method="gallery-dl",
            profile_id="gallery-dl",
            profile_name="gallery-dl",
            media_items=(
                {
                    "url": "https://opaque.test/post",
                    "direct": False,
                    "handler_backed": True,
                    "has_audio": None,
                    "has_video": None,
                },
            ),
        )

    def test_single_opaque_handler_backed_source_builds_gallery_plan(self) -> None:
        source = self.single_source()
        items = queue_items_from_source(source)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].url, source.original_url)
        self.assertEqual(items[0].resolved_url, source.original_url)
        self.assertEqual(items[0].item_key, "")
        self.assertTrue(items[0].media_items[0]["handler_backed"])

        plan = build_execution_plan(
            items[0], "audio", "Highest", Path("downloads"), default_profiles()
        )
        self.assertEqual(plan.profile_id, "gallery-dl")
        self.assertEqual(plan.handler, "gallery-dl")
        self.assertEqual(plan.original_url, source.original_url)
        self.assertEqual(plan.target_url, source.original_url)

    def test_multiple_opaque_items_still_fail_closed(self) -> None:
        source = replace(
            self.single_source(),
            is_grouped=True,
            media_items=(
                {"url": "https://opaque.test/post", "direct": False, "handler_backed": True},
                {"url": "https://opaque.test/post", "direct": False, "handler_backed": True},
            ),
        )
        with self.assertRaisesRegex(PlanningError, "did not expose individual media URLs"):
            queue_items_from_source(source)

    def test_opaque_gallery_item_requires_explicit_handler_backed_evidence(self) -> None:
        source = replace(
            self.single_source(),
            media_items=({"url": "https://opaque.test/post", "direct": False},),
        )
        with self.assertRaisesRegex(PlanningError, "did not expose individual media URLs"):
            queue_items_from_source(source)

class HandlerBackedWorkerRoutingTests(unittest.TestCase):
    def test_worker_routes_handler_backed_plan_to_gallery_dl(self) -> None:
        from unittest.mock import patch
        from tests.test_download_pipeline_reliability import _downloader_module

        downloader = _downloader_module()
        source = HandlerBackedPlanningTests.single_source()
        item = queue_items_from_source(source)[0]
        plan = build_execution_plan(
            item, "audio", "Highest", Path("downloads"), default_profiles()
        )

        class Store:
            def load(self):
                return default_profiles()

        request = downloader.DownloadRequest(
            url=source.original_url,
            mode="audio",
            quality="Highest",
            destination=Path("downloads"),
            preferred_profile_id=plan.profile_id,
            preflight_resolved=True,
            resolved_url=plan.target_url,
            resolver_method="gallery-dl",
            media_items=item.media_items,
            execution_plan=plan,
        )
        worker = downloader.DownloadWorker(Store(), request)
        expected = downloader.DownloadResult(success=True, output_path="fixture.mp3")
        with patch.object(worker, "_missing_programs", return_value=[]), \
             patch.object(worker, "_download_gallery_dl", return_value=expected) as gallery, \
             patch.object(worker, "_download_ytdlp") as ytdlp:
            result = worker._route_and_download_once()
        self.assertTrue(result.success)
        gallery.assert_called_once()
        ytdlp.assert_not_called()
        self.assertEqual(worker._download_target_url(), source.original_url)
