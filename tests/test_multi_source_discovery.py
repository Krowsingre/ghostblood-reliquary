"""Pages with several media sources: discovery, selection identity, limits.

These are the acceptance tests for Update 1 of the multi-source plan
(docs/MULTI_SOURCE_DISCOVERY.md). Every engine, fetch and browser is faked, so
no network is used.
"""
from __future__ import annotations

import json
import sys
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

from ghostblood.download_controller import (
    snatch_needs_confirmation,
    snatch_notes,
    snatch_variants,
)
from ghostblood.download_queue import QueueItem
from ghostblood.execution_plan import PlanningError, queue_items_from_source, select_source_item
from ghostblood.profiles import default_profiles
from ghostblood.selection_identity import (
    media_evidence_key,
    parse_item_key,
)
from ghostblood.source_resolver import (
    DynamicMediaCandidate,
    FetchResponse,
    MAX_ENGINE_ATTEMPTS,
    MAX_EMBED_PAGES,
    ResolutionState,
    ResolvedSource,
    SourceResolver,
    _gallery_category,
    _gallery_item_records,
)

PAGE = "https://page.test/watch"
# A process that hangs until it is stopped, on every platform.
HANG = [sys.executable, "-c", "import time; time.sleep(30)"]
AD = "https://ads.test/creative/ad.mp4"


def html(url: str, body: str) -> FetchResponse:
    return FetchResponse(url=url, status=200, content_type="text/html", body=body.encode(), headers=(("Content-Type", "text/html"),))


def media(url: str, content_type: str = "video/mp4", body: str = "media") -> FetchResponse:
    return FetchResponse(url=url, status=200, content_type=content_type, body=body.encode(), headers=(("Content-Type", content_type),))


def video_payload(extractor: str, media_id: str, url: str, *, title: str = "", duration: float = 600.0) -> dict:
    return {
        "_type": "video",
        "extractor_key": extractor,
        "id": media_id,
        "title": title or media_id,
        "url": url,
        "vcodec": "avc1",
        "acodec": "mp4a",
        "duration": duration,
    }


class FakeEngines:
    """yt-dlp, gallery-dl and ffprobe, answering by the address they get."""

    def __init__(self) -> None:
        self.ytdlp: dict[str, Any] = {}       # url -> payload dict | ("error", text)
        self.generic: dict[str, Any] = {}     # page url -> payload for the generic pass
        self.gallery: dict[str, Any] = {}     # url -> resolve-json list
        self.ffprobe: dict[str, float] = {}   # url -> duration
        self.calls: list[list[str]] = []
        self.on_call: Callable[[list[str]], None] | None = None
        # Simulated slowness: (clock list, seconds for a given call). A call that
        # takes longer than the timeout it was given is killed, as the real
        # workers do, and spends only its timeout.
        self.clock: list[float] | None = None
        self.delay: Callable[[list[str]], float] = lambda _args: 0.0

    def __call__(self, args: list[str], timeout: float | None = None):
        self.calls.append(list(args))
        if self.on_call is not None:
            self.on_call(list(args))
        delay = self.delay(args)
        if self.clock is not None and delay:
            if timeout is not None and delay > timeout:
                self.clock[0] += timeout
                return 124, "", "timed out"
            self.clock[0] += delay
        program, url = args[0], args[-1]
        if program == "ffprobe":
            duration = self.ffprobe.get(url)
            if duration is None:
                return 1, "", "no probe"
            return 0, json.dumps({
                "format": {"duration": duration},
                "streams": [
                    {"codec_type": "video", "codec_name": "h264", "width": 1280, "height": 720},
                    {"codec_type": "audio", "codec_name": "aac"},
                ],
            }), ""
        if program == "gallery-dl":
            payload = self.gallery.get(url)
            if payload is None:
                return 64, "", f"[gallery-dl][error] Unsupported URL '{url}'"
            return 0, json.dumps(payload), ""
        if program == "yt-dlp":
            if "--use-extractors" in args:
                payload = self.ytdlp.get(("site", url))
            elif "--no-playlist" in args:
                payload = self.ytdlp.get(url) or self.generic.get(url)
            else:
                payload = self.ytdlp.get(url) or self.generic.get(url)
            if payload is None:
                return 1, "", f"ERROR: Unsupported URL: {url}"
            if isinstance(payload, tuple):
                return 1, "", payload[1]
            return 0, json.dumps(payload), ""
        raise AssertionError(args)

    def engine_attempts(self) -> set[tuple[str, str]]:
        """Distinct (engine, address) pairs tried during page discovery."""
        return {
            (call[0], call[-1]) for call in self.calls
            if call[0] in {"yt-dlp", "gallery-dl"} and "--use-extractors" not in call
            and "--no-playlist" not in call and call[-1] != PAGE
        } | {
            (call[0], call[-1]) for call in self.calls
            if call[0] == "yt-dlp" and call[-1] == PAGE and "--use-extractors" not in call
        }


class FakeWeb:
    def __init__(self, pages: dict[str, FetchResponse]) -> None:
        self.pages = dict(pages)
        self.requests: list[str] = []

    def __call__(self, url: str, _headers: dict[str, str], _limit: int) -> FetchResponse:
        self.requests.append(url)
        if url in self.pages:
            response = self.pages[url]
            if isinstance(response, Exception):
                raise response
            return response
        raise OSError(f"unreachable {url}")


def resolver(web: FakeWeb, engines: FakeEngines, **kwargs) -> SourceResolver:
    return SourceResolver(
        run_capture=lambda args: engines(args)[:2],
        run_capture_split=engines,
        which_executable=lambda name: name,
        fetch_callback=web,
        **kwargs,
    )


def two_players_and_an_ad() -> tuple[FakeWeb, FakeEngines]:
    web = FakeWeb({
        PAGE: html(PAGE, (
            f'<html><script>var creative = "{AD}";</script>'
            '<iframe src="https://p1.test/embed/1"></iframe>'
            '<iframe src="https://p2.test/embed/2"></iframe></html>'
        )),
        AD: media(AD),
    })
    engines = FakeEngines()
    engines.ytdlp["https://p1.test/embed/1"] = video_payload("Vidhost", "v1", "https://cdn.p1.test/v1.mp4", title="Video one")
    engines.ytdlp["https://p2.test/embed/2"] = video_payload("Vidhost", "v2", "https://cdn.p2.test/v2.mp4", title="Video two")
    # yt-dlp's generic extractor on the page finds the ad (the reported bug).
    engines.generic[PAGE] = video_payload("Generic", "watch", AD, title="Page title", duration=15)
    engines.ffprobe[AD] = 15.0
    return web, engines


class DiscoveryCollectsEverySourceTests(unittest.TestCase):
    def test_ad_in_a_script_and_two_players_are_all_offered_players_first(self) -> None:
        web, engines = two_players_and_an_ad()
        result = resolver(web, engines).resolve(default_profiles(), PAGE, "video")
        self.assertTrue(result.success, result.error)
        self.assertTrue(result.requires_target_selection)
        self.assertEqual(
            [item.media_title for item in result.candidates],
            ["Video one", "Video two", ""],
        )
        self.assertEqual(result.candidates[2].resolved_url, AD)
        self.assertTrue(snatch_needs_confirmation(result))

    def test_generic_extractor_finding_only_the_ad_does_not_end_discovery(self) -> None:
        web = FakeWeb({PAGE: html(PAGE, '<iframe src="https://p1.test/embed/1"></iframe>')})
        engines = FakeEngines()
        engines.generic[PAGE] = video_payload("HTML5MediaEmbed", "watch-1", AD, title="Page (1)")
        engines.ytdlp["https://p1.test/embed/1"] = video_payload("Vidhost", "v1", "https://cdn.p1.test/v1.mp4", title="Video one")
        result = resolver(web, engines).resolve(default_profiles(), PAGE, "video")
        self.assertTrue(result.success, result.error)
        self.assertEqual(len(result.candidates), 2)
        self.assertEqual(result.candidates[0].media_title, "Video one")
        self.assertFalse(result.candidates[1].authoritative)

    def test_a_site_extractor_keeps_the_fast_path(self) -> None:
        web = FakeWeb({})
        engines = FakeEngines()
        engines.ytdlp[("site", PAGE)] = video_payload("Youtube", "abc", "https://cdn.test/abc.mp4")
        result = resolver(web, engines).resolve(default_profiles(), PAGE, "video")
        self.assertTrue(result.success, result.error)
        self.assertEqual(result.candidates, ())
        self.assertEqual(web.requests, [])
        site_call = next(call for call in engines.calls if call[0] == "yt-dlp")
        self.assertIn("--use-extractors", site_call)
        self.assertIn("all,-generic", site_call)

    def test_the_same_file_from_two_stages_is_listed_once(self) -> None:
        web = FakeWeb({PAGE: html(PAGE, f'<video src="{AD}"></video>'), AD: media(AD)})
        engines = FakeEngines()
        engines.generic[PAGE] = video_payload("Generic", "watch", AD)

        def discover(url, _headers, _timeout_ms):
            return (DynamicMediaCandidate(AD, referer=url, source="dom-media", group_key="media-0"),)

        result = resolver(web, engines, dynamic_discover_callback=discover).resolve(
            default_profiles(), PAGE, "video"
        )
        self.assertTrue(result.success, result.error)
        self.assertEqual(len(result.candidates), 1)
        self.assertFalse(result.requires_target_selection)

    def test_one_file_on_an_unrecognised_page_keeps_the_single_confirm(self) -> None:
        clip = "https://cdn.test/clip.mp4"
        web = FakeWeb({PAGE: html(PAGE, f'<video src="{clip}"></video>'), clip: media(clip)})
        result = resolver(web, FakeEngines()).resolve(default_profiles(), PAGE, "video")
        self.assertTrue(result.success, result.error)
        self.assertEqual(len(result.candidates), 1)
        self.assertEqual(result.method, "direct-media")
        self.assertTrue(snatch_needs_confirmation(result))
        self.assertEqual(len(snatch_variants(result)), 1)


class GroupingTests(unittest.TestCase):
    def test_unrelated_videos_sharing_a_thumbnail_and_duration_stay_separate(self) -> None:
        a, b = "https://cdn.test/a.mp4", "https://cdn.test/b.mp4"
        web = FakeWeb({PAGE: html(PAGE, "<html>player</html>"), a: media(a), b: media(b)})
        common = dict(referer=PAGE, source="network:Media", thumbnail="https://img.test/site.jpg", duration_seconds=60.0, width=1280, height=720)

        def discover(_url, _headers, _timeout_ms):
            return (DynamicMediaCandidate(a, **common), DynamicMediaCandidate(b, **common))

        result = resolver(web, FakeEngines(), dynamic_discover_callback=discover).resolve(default_profiles(), PAGE, "video")
        self.assertTrue(result.success, result.error)
        self.assertEqual(sorted(item.resolved_url for item in result.candidates), [a, b])

    def test_twelve_renditions_of_one_video_do_not_hide_another_video(self) -> None:
        renditions = [f"https://cdn.test/a-{index}.mp4" for index in range(12)]
        other = "https://cdn.test/b.mp4"
        pages: dict[str, FetchResponse] = {PAGE: html(PAGE, "<html>player</html>"), other: media(other)}
        pages.update({url: media(url) for url in renditions})
        web = FakeWeb(pages)

        def discover(_url, _headers, _timeout_ms):
            found = [
                DynamicMediaCandidate(url, referer=PAGE, source="dom-source", group_key="media-0", width=640 + index, height=360)
                for index, url in enumerate(renditions)
            ]
            found.append(DynamicMediaCandidate(other, referer=PAGE, source="dom-media", group_key="media-1"))
            return tuple(found)

        result = resolver(web, FakeEngines(), dynamic_discover_callback=discover).resolve(default_profiles(), PAGE, "video")
        self.assertTrue(result.success, result.error)
        self.assertEqual(len(result.candidates), 2)
        self.assertIn(other, [item.resolved_url for item in result.candidates])

    def test_renditions_listed_by_a_master_manifest_are_one_file(self) -> None:
        master = "https://cdn.test/master.m3u8"
        rendition = "https://cdn.test/720/index.m3u8"
        web = FakeWeb({
            PAGE: html(PAGE, f'<video src="{master}"></video>'),
            master: media(master, "application/vnd.apple.mpegurl", "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\n720/index.m3u8\n"),
            rendition: media(rendition, "application/vnd.apple.mpegurl", "#EXTM3U\n#EXT-X-TARGETDURATION:6\n"),
        })

        def discover(_url, _headers, _timeout_ms):
            return (DynamicMediaCandidate(rendition, referer=PAGE, source="network:Media"),)

        result = resolver(web, FakeEngines(), dynamic_discover_callback=discover).resolve(default_profiles(), PAGE, "video")
        self.assertTrue(result.success, result.error)
        self.assertEqual([item.resolved_url for item in result.candidates], [master])


class CandidateIndependenceTests(unittest.TestCase):
    def test_a_gallery_candidate_keeps_its_handler_and_every_entry(self) -> None:
        gallery = "https://gallery.test/album/9"
        web = FakeWeb({
            PAGE: html(PAGE, f'<video src="{AD}"></video><iframe src="{gallery}"></iframe>'),
            AD: media(AD),
        })
        engines = FakeEngines()
        engines.gallery[gallery] = [
            [2, {"category": "imagesite", "subcategory": "album", "album_id": "9"}],
            [3, "https://img.gallery.test/1.mp4", {"id": 101, "filename": "one", "extension": "mp4"}],
            [3, "https://img.gallery.test/2.mp4", {"id": 102, "filename": "two", "extension": "mp4"}],
        ]
        first = resolver(web, engines).resolve(default_profiles(), PAGE, "video")
        self.assertTrue(first.success, first.error)
        variants = snatch_variants(first)
        self.assertEqual(len(variants), 2)
        gallery_title, gallery_source = variants[0]
        self.assertIn("(2 files)", gallery_title)
        self.assertEqual(gallery_source.profile_id, "gallery-dl")
        self.assertEqual(len(gallery_source.media_items), 2)
        items = queue_items_from_source(gallery_source)
        self.assertEqual(len(items), 2)
        self.assertEqual(len({item.item_key for item in items}), 2)
        for item in items:
            self.assertEqual(parse_item_key(item.item_key).kind, "verified")
            self.assertTrue(parse_item_key(item.item_key).inner.startswith("v2:"))

        refreshed = resolver(web, engines).resolve(default_profiles(), PAGE, "video")
        again = select_source_item(refreshed, items[1].item_key)
        self.assertEqual(again.resolved_url, "https://img.gallery.test/2.mp4")

    def test_a_candidate_never_inherits_another_candidates_request_context(self) -> None:
        def source(url: str, headers, cookie_file: str) -> ResolvedSource:
            return ResolvedSource(
                success=True, state=ResolutionState.DOWNLOADABLE, original_url=PAGE,
                resolved_url=url, method="direct-media", profile_id="yt-dlp",
                media_items=({"url": url, "direct": True, "metadata": {}},),
                request_headers=headers, cookie_file=cookie_file,
            )

        first = source("https://cdn.test/a.mp4", (("Referer", "https://a.test/"),), "/tmp/a.cookies")
        second = source("https://cdn.test/b.mp4", (), "")
        result = replace(first, candidates=(first, second), requires_target_selection=True)
        _title, chosen = snatch_variants(result)[1]
        self.assertEqual(chosen.request_headers, ())
        self.assertEqual(chosen.cookie_file, "")
        item = queue_items_from_source(chosen)[0]
        self.assertEqual(item.request_headers, ())
        self.assertEqual(item.cookie_file, "")

    def test_download_all_queues_each_distinct_file_exactly_once(self) -> None:
        web, engines = two_players_and_an_ad()
        result = resolver(web, engines).resolve(default_profiles(), PAGE, "video")
        items = [item for _title, variant in snatch_variants(result) for item in queue_items_from_source(variant)]
        self.assertEqual(len(items), 3)
        self.assertEqual(len({item.item_key for item in items}), 3)
        self.assertEqual(len({item.resolved_url for item in items}), 3)


class AccessRestrictionTests(unittest.TestCase):
    def test_a_player_that_needs_sign_in_does_not_hide_the_others(self) -> None:
        web, engines = two_players_and_an_ad()
        web.pages[PAGE] = html(PAGE, (
            f'<script>var creative = "{AD}";</script>'
            '<iframe src="https://p1.test/embed/1"></iframe>'
            '<iframe src="https://locked.test/embed/3"></iframe>'
        ))
        engines.ytdlp["https://locked.test/embed/3"] = ("error", "ERROR: Sign in to confirm you are allowed to watch")
        result = resolver(web, engines).resolve(default_profiles(), PAGE, "video")
        self.assertTrue(result.success, result.error)
        self.assertEqual(len(result.candidates), 2)
        self.assertEqual(result.restrictions, (("authentication_required", "locked.test"),))
        self.assertEqual(
            snatch_notes(result, 2),
            ["2 videos available", "1 additional player requires sign-in."],
        )
        self.assertTrue(snatch_needs_confirmation(result))

    def test_drm_players_are_named_separately(self) -> None:
        result = ResolvedSource(
            success=True, state=ResolutionState.DOWNLOADABLE, original_url=PAGE,
            restrictions=(("drm_protected", "a.test"), ("authentication_required", "b.test"), ("drm_protected", "c.test")),
            discovery_incomplete=True,
        )
        self.assertEqual(
            snatch_notes(result, 3),
            [
                "3 videos available",
                "1 additional player requires sign-in.",
                "2 additional players are DRM protected.",
                "Some players could not be checked.",
            ],
        )

    def test_when_every_player_is_restricted_the_existing_failure_comes_back(self) -> None:
        web = FakeWeb({PAGE: html(PAGE, '<iframe src="https://locked.test/embed/3"></iframe>')})
        engines = FakeEngines()
        engines.ytdlp["https://locked.test/embed/3"] = ("error", "ERROR: Sign in to confirm you are allowed to watch")
        result = resolver(web, engines).resolve(default_profiles(), PAGE, "video")
        self.assertFalse(result.success)
        self.assertEqual(result.state, ResolutionState.AUTHENTICATION_REQUIRED)


class SelectionIdentityTests(unittest.TestCase):
    def _choose(self, result: ResolvedSource, title: str) -> QueueItem:
        variant = next(v for t, v in snatch_variants(result) if v.media_title == title)
        return queue_items_from_source(variant)[0]

    def test_the_chosen_video_survives_a_refresh(self) -> None:
        web, engines = two_players_and_an_ad()
        chosen = self._choose(resolver(web, engines).resolve(default_profiles(), PAGE, "video"), "Video two")
        self.assertEqual(parse_item_key(chosen.item_key).kind, "verified")
        refreshed = resolver(web, engines).resolve(default_profiles(), PAGE, "video")
        again = select_source_item(refreshed, chosen.item_key)
        self.assertEqual(again.resolved_url, "https://cdn.p2.test/v2.mp4")
        self.assertEqual(again.title, "Video two")

    def test_when_the_chosen_video_is_gone_and_only_the_ad_remains_it_asks_again(self) -> None:
        web, engines = two_players_and_an_ad()
        chosen = self._choose(resolver(web, engines).resolve(default_profiles(), PAGE, "video"), "Video two")
        web.pages[PAGE] = html(PAGE, f'<script>var creative = "{AD}";</script>')
        refreshed = resolver(web, engines).resolve(default_profiles(), PAGE, "video")
        self.assertTrue(refreshed.success)
        with self.assertRaises(PlanningError):
            select_source_item(refreshed, chosen.item_key)

    def test_same_player_position_and_address_with_a_different_video_asks_again(self) -> None:
        web, engines = two_players_and_an_ad()
        chosen = self._choose(resolver(web, engines).resolve(default_profiles(), PAGE, "video"), "Video two")
        engines.ytdlp["https://p2.test/embed/2"] = video_payload("Vidhost", "v9", "https://cdn.p2.test/v9.mp4", title="Video two")
        refreshed = resolver(web, engines).resolve(default_profiles(), PAGE, "video")
        with self.assertRaises(PlanningError):
            select_source_item(refreshed, chosen.item_key)

    def test_same_file_address_with_a_contradicting_length_asks_again(self) -> None:
        clip = "https://cdn.test/clip.mp4"
        web = FakeWeb({PAGE: html(PAGE, f'<video src="{clip}"></video><video src="{AD}"></video>'), clip: media(clip), AD: media(AD)})
        engines = FakeEngines()
        engines.ffprobe[clip] = 600.0
        engines.ffprobe[AD] = 15.0
        first = resolver(web, engines).resolve(default_profiles(), PAGE, "video")
        chosen = queue_items_from_source(first.candidates[0])[0]
        self.assertAlmostEqual(parse_item_key(chosen.item_key).duration or 0, 600.0)
        engines.ffprobe[clip] = 30.0
        refreshed = resolver(web, engines).resolve(default_profiles(), PAGE, "video")
        with self.assertRaises(PlanningError):
            select_source_item(refreshed, chosen.item_key)
        engines.ffprobe[clip] = 600.5
        refreshed = resolver(web, engines).resolve(default_profiles(), PAGE, "video")
        self.assertEqual(select_source_item(refreshed, chosen.item_key).resolved_url, clip)

    def test_generic_extractor_ids_are_never_an_identity(self) -> None:
        # yt-dlp's generic extractor names media after the page; two different
        # videos on the same page get the same id, title and length.
        ad = media_evidence_key(
            method="yt-dlp", resolved_url=PAGE, authoritative_extractor=False,
            metadata={"extractor_key": "Generic", "id": "watch", "title": "Page", "duration": 20},
            media_url="https://cdn.test/ad.m3u8",
        )
        other = media_evidence_key(
            method="yt-dlp", resolved_url=PAGE, authoritative_extractor=False,
            metadata={"extractor_key": "Generic", "id": "watch", "title": "Page", "duration": 20},
            media_url="https://cdn.test/other.m3u8",
        )
        self.assertEqual((ad, other), ("", ""))
        file_a = media_evidence_key(
            method="yt-dlp", resolved_url=PAGE, authoritative_extractor=True,
            metadata={"extractor_key": "Generic", "id": "watch"}, media_url="https://cdn.test/a.mp4",
        )
        file_b = media_evidence_key(
            method="yt-dlp", resolved_url=PAGE, authoritative_extractor=True,
            metadata={"extractor_key": "Generic", "id": "watch"}, media_url="https://cdn.test/b.mp4",
        )
        self.assertTrue(file_a.startswith("v3:"))
        self.assertNotEqual(file_a, file_b)

    def test_a_reusable_manifest_is_unverified_and_always_asks_again(self) -> None:
        manifest = "https://cdn.test/live/master.m3u8"
        web = FakeWeb({
            PAGE: html(PAGE, f'<video src="{manifest}"></video><video src="{AD}"></video>'),
            manifest: media(manifest, "application/vnd.apple.mpegurl", "#EXTM3U\n#EXT-X-TARGETDURATION:6\n"),
            AD: media(AD),
        })
        first = resolver(web, FakeEngines()).resolve(default_profiles(), PAGE, "video")
        chosen = queue_items_from_source(first.candidates[0])[0]
        self.assertEqual(parse_item_key(chosen.item_key).kind, "unverified")
        refreshed = resolver(web, FakeEngines()).resolve(default_profiles(), PAGE, "video")
        with self.assertRaises(PlanningError):
            select_source_item(refreshed, chosen.item_key)

    def test_an_unverified_choice_stays_unverified_after_a_restart_and_in_history(self) -> None:
        from ghostblood.downloader import DownloadRequest, DownloadResult, history_record

        manifest = "https://cdn.test/live/master.m3u8"
        web = FakeWeb({
            PAGE: html(PAGE, f'<video src="{manifest}"></video>'),
            manifest: media(manifest, "application/vnd.apple.mpegurl", "#EXTM3U\n#EXT-X-TARGETDURATION:6\n"),
        })
        result = resolver(web, FakeEngines()).resolve(default_profiles(), PAGE, "video")
        item = queue_items_from_source(result)[0]
        # Queue restoration rebuilds items from their saved dictionaries.
        restored = QueueItem(**json.loads(json.dumps(item.to_display_dict())))
        self.assertEqual(restored.item_key, item.item_key)
        request = DownloadRequest(url=restored.url, mode="video", quality="Highest", destination=Path("."), item_key=restored.item_key)
        record = history_record(request, DownloadResult(success=True))
        self.assertTrue(record["item_key"].startswith("v3u:"))
        # Even with exactly one file on the page, it is never guessed.
        with self.assertRaises(PlanningError):
            select_source_item(result, record["item_key"])

    def test_legacy_history_without_identity(self) -> None:
        web, engines = two_players_and_an_ad()
        several = resolver(web, engines).resolve(default_profiles(), PAGE, "video")
        with self.assertRaises(PlanningError):
            select_source_item(several, "")
        clip = "https://cdn.test/clip.mp4"
        single_web = FakeWeb({PAGE: html(PAGE, f'<video src="{clip}"></video>'), clip: media(clip)})
        single = resolver(single_web, FakeEngines()).resolve(default_profiles(), PAGE, "video")
        self.assertEqual(select_source_item(single, "").resolved_url, clip)


class GalleryClassificationTests(unittest.TestCase):
    def test_category_from_a_directory_record_survives_normalisation(self) -> None:
        output = json.dumps([
            [2, {"category": "directlink", "subcategory": "x"}],
            [3, "https://cdn.test/a.mp4", {"filename": "a", "extension": "mp4"}],
        ])
        self.assertEqual(_gallery_category(output), "directlink")
        self.assertEqual(_gallery_item_records(output)[0]["metadata"]["category"], "directlink")

    def test_directlink_results_are_not_authoritative(self) -> None:
        engines = FakeEngines()
        url = "https://files.test/download/a"
        engines.gallery[url] = [
            [2, {"category": "directlink"}],
            [3, "https://cdn.test/a.mp4", {"filename": "a", "extension": "mp4"}],
        ]
        result = SourceResolver(run_capture=lambda a: (1, ""), run_capture_split=engines, which_executable=lambda n: n)._resolve_gallery_dl(
            default_profiles()[1], "gallery-dl", url, (), ()
        )
        self.assertIsInstance(result, ResolvedSource)
        self.assertFalse(result.authoritative)
        engines.gallery[url][0][1]["category"] = "imagesite"
        result = SourceResolver(run_capture=lambda a: (1, ""), run_capture_split=engines, which_executable=lambda n: n)._resolve_gallery_dl(
            default_profiles()[1], "gallery-dl", url, (), ()
        )
        self.assertTrue(result.authoritative)


class LimitsAndDeadlineTests(unittest.TestCase):
    def test_two_unresolved_iframes_do_not_use_the_parent_pages_observation(self) -> None:
        runtime = "https://cdn.test/runtime.mp4"
        web = FakeWeb({
            PAGE: html(PAGE, '<iframe src="https://f1.test/e"></iframe><iframe src="https://f2.test/e"></iframe>'),
            "https://f1.test/e": html("https://f1.test/e", "<html>boot</html>"),
            "https://f2.test/e": html("https://f2.test/e", "<html>boot</html>"),
            runtime: media(runtime),
        })
        observed: list[str] = []

        def discover(url, _headers, _timeout_ms):
            observed.append(url)
            if url == PAGE:
                return (DynamicMediaCandidate(runtime, referer=PAGE, source="network:Media"),)
            return ()

        result = resolver(web, FakeEngines(), dynamic_discover_callback=discover).resolve(default_profiles(), PAGE, "video")
        self.assertTrue(result.success, result.error)
        self.assertIn(PAGE, observed)
        self.assertEqual([item.resolved_url for item in result.candidates], [runtime])

    def test_twenty_iframes_stay_within_every_limit(self) -> None:
        frames = [f"https://f{index}.test/e" for index in range(20)]
        pages = {PAGE: html(PAGE, "".join(f'<iframe src="{frame}"></iframe>' for frame in frames))}
        pages.update({frame: html(frame, "<html>nothing</html>") for frame in frames})
        web = FakeWeb(pages)
        engines = FakeEngines()
        result = resolver(web, engines).resolve(default_profiles(), PAGE, "video")
        self.assertFalse(result.success)
        self.assertLessEqual(len(engines.engine_attempts()), MAX_ENGINE_ATTEMPTS)
        self.assertTrue(result.diagnostics)
        self.assertLessEqual(len(web.requests), MAX_EMBED_PAGES)

    def test_slow_engines_cannot_spend_the_parent_pages_time_and_partial_results_are_kept(self) -> None:
        clock = [1000.0]
        web, engines = two_players_and_an_ad()
        runtime = "https://cdn.test/runtime.mp4"
        web.pages[runtime] = media(runtime)

        engines.clock = clock
        # Each player takes 20 s in yt-dlp.
        engines.delay = lambda args: 20.0 if args[0] == "yt-dlp" and args[-1].startswith(("https://p1.", "https://p2.")) else 0.0
        timeouts: list[int] = []

        def discover(url, _headers, timeout_ms):
            timeouts.append(timeout_ms)
            return (DynamicMediaCandidate(runtime, referer=url, source="network:Media"),)

        result = resolver(
            web, engines, dynamic_discover_callback=discover, clock=lambda: clock[0]
        ).resolve(default_profiles(), PAGE, "video")
        self.assertTrue(result.success, result.error)
        self.assertTrue(result.discovery_incomplete)
        self.assertEqual(len(timeouts), 1)
        self.assertGreaterEqual(timeouts[0], 10_000)
        titles = [item.media_title for item in result.candidates]
        self.assertIn("Video one", titles)
        self.assertNotIn("Video two", titles)
        self.assertIn(runtime, [item.resolved_url for item in result.candidates])
        self.assertIn("Some players could not be checked.", snatch_notes(result, len(result.candidates)))
        self.assertTrue(snatch_needs_confirmation(result))


class CancellationTests(unittest.TestCase):
    def test_cancel_during_discovery_discards_everything(self) -> None:
        web, engines = two_players_and_an_ad()
        cancelled = [False]

        def cancel_on_second_player(args: list[str]) -> None:
            if args[-1] == "https://p2.test/embed/2":
                cancelled[0] = True

        engines.on_call = cancel_on_second_player
        result = resolver(web, engines, cancel_check=lambda: cancelled[0]).resolve(default_profiles(), PAGE, "video")
        self.assertFalse(result.success)
        self.assertEqual(result.state, ResolutionState.CANCELLED)
        self.assertFalse(snatch_needs_confirmation(result))

    def test_cancel_abandons_a_hanging_page_fetch_within_a_second(self) -> None:
        cancelled = [False]

        def hanging(url, _headers, _limit):
            time.sleep(5)
            return html(url, "<html></html>")

        timer = threading.Timer(0.3, lambda: cancelled.__setitem__(0, True))
        timer.start()
        started = time.monotonic()
        result = SourceResolver(
            run_capture=lambda args: (1, "ERROR: Unsupported URL"),
            which_executable=lambda name: name,
            fetch_callback=hanging,
            cancel_check=lambda: cancelled[0],
        ).resolve(default_profiles(), PAGE, "video")
        elapsed = time.monotonic() - started
        timer.cancel()
        self.assertEqual(result.state, ResolutionState.CANCELLED)
        self.assertLess(elapsed, 1.5)

    def test_cancel_stops_a_hanging_engine_in_the_inspector(self) -> None:
        from ghostblood.downloader import SourceInspector

        inspector = SourceInspector(None, PAGE, "video")  # type: ignore[arg-type]
        self._assert_cancel_stops(lambda: inspector._run_capture(HANG, timeout=60, split_stderr=True), inspector.cancel)

    def test_cancel_stops_a_hanging_engine_in_preview(self) -> None:
        from ghostblood.preview_stream import PreviewResolver

        preview = PreviewResolver(None, PAGE, "video", "Highest")  # type: ignore[arg-type]
        self._assert_cancel_stops(lambda: preview._run_capture(HANG, split_stderr=True, timeout=60), preview.cancel)

    def test_cancel_stops_a_hanging_engine_during_a_download_refresh(self) -> None:
        from ghostblood.downloader import DownloadRequest, DownloadWorker

        worker = DownloadWorker(None, DownloadRequest(url=PAGE, mode="video", quality="Highest", destination=Path(".")))  # type: ignore[arg-type]
        self._assert_cancel_stops(lambda: worker._run_resolver_capture(HANG, timeout=60), worker.cancel)

    def _assert_cancel_stops(self, run: Callable[[], Any], cancel: Callable[[], None]) -> None:
        outcome: dict[str, Any] = {}
        thread = threading.Thread(target=lambda: outcome.setdefault("value", run()), daemon=True)
        started = time.monotonic()
        thread.start()
        time.sleep(0.5)
        cancel()
        thread.join(5)
        self.assertFalse(thread.is_alive(), "the process was not stopped")
        self.assertLess(time.monotonic() - started, 3.5)
        self.assertNotEqual(outcome["value"][0], 0)


class PreviewRoutingTests(unittest.TestCase):
    def test_a_player_candidate_previews_through_its_engine_not_as_a_file(self) -> None:
        from ghostblood.preview_stream import PreviewResolver

        frame = "https://p1.test/embed/1"
        candidate = ResolvedSource(
            success=True, state=ResolutionState.DOWNLOADABLE, original_url=PAGE,
            resolved_url=frame, method="embedded-media", profile_id="yt-dlp", profile_name="yt-dlp",
            media_items=({"url": frame, "metadata": {}},),
        )

        class Store:
            def load(self):
                return default_profiles()

        preview = PreviewResolver(Store(), PAGE, "video", "Highest", source=candidate)  # type: ignore[arg-type]
        seen: list[str] = []
        preview._resolve_ytdlp = lambda profile, source, target: seen.append(target) or "ytdlp"  # type: ignore[method-assign]
        preview._resolve_direct = lambda source: seen.append("direct") or "direct"  # type: ignore[method-assign]
        self.assertEqual(preview._resolve(), "ytdlp")
        self.assertEqual(seen, [frame])

    def test_a_gallery_candidate_previews_its_first_file(self) -> None:
        from ghostblood.preview_stream import PreviewResolver

        candidate = ResolvedSource(
            success=True, state=ResolutionState.DOWNLOADABLE, original_url=PAGE,
            resolved_url="https://gallery.test/album/9", method="embedded-media", profile_id="gallery-dl",
            is_grouped=True,
            media_items=(
                {"url": "https://img.test/1.mp4", "direct": True, "request_headers": (("Referer", "https://gallery.test/"),)},
                {"url": "https://img.test/2.mp4", "direct": True},
            ),
        )

        class Store:
            def load(self):
                return default_profiles()

        preview = PreviewResolver(Store(), PAGE, "video", "Highest", source=candidate)  # type: ignore[arg-type]
        seen: list[ResolvedSource] = []
        preview._resolve_direct = lambda source: seen.append(source) or "direct"  # type: ignore[method-assign]
        self.assertEqual(preview._resolve(), "direct")
        self.assertEqual(seen[0].resolved_url, "https://img.test/1.mp4")
        self.assertEqual(seen[0].headers, {"Referer": "https://gallery.test/"})


class EmbeddedPlayerTests(unittest.TestCase):
    """Update 2: players the hidden browser finds, frame identity, one-player checks."""

    def test_a_player_address_the_browser_saw_is_tried_with_the_engines(self) -> None:
        late = "https://p3.test/embed/3"
        web = FakeWeb({PAGE: html(PAGE, "<html>a player is added by a script</html>")})
        engines = FakeEngines()
        engines.ytdlp[late] = video_payload("Vidhost", "v3", "https://cdn.p3.test/v3.mp4", title="Video three")

        def discover(_url, _headers, _timeout_ms):
            return (DynamicMediaCandidate(late, referer=PAGE, source="frame", group_key="top.f0"),)

        result = resolver(web, engines, dynamic_discover_callback=discover).resolve(default_profiles(), PAGE, "video")
        self.assertTrue(result.success, result.error)
        self.assertEqual(result.media_title, "Video three")
        self.assertEqual(result.original_url, PAGE)
        self.assertEqual(parse_item_key(result.selection_key).kind, "verified")

    def test_a_player_already_tried_from_the_html_is_not_tried_twice(self) -> None:
        web, engines = two_players_and_an_ad()

        def discover(_url, _headers, _timeout_ms):
            return (DynamicMediaCandidate("https://p1.test/embed/1", referer=PAGE, source="frame"),)

        resolver(web, engines, dynamic_discover_callback=discover).resolve(default_profiles(), PAGE, "video")
        tries = [call for call in engines.calls if call[0] == "yt-dlp" and call[-1] == "https://p1.test/embed/1"]
        self.assertEqual(len(tries), 1)

    def test_the_first_video_of_two_different_frames_stays_two_files(self) -> None:
        a, b = "https://cdn.test/a.mp4", "https://cdn.test/b.mp4"
        web = FakeWeb({PAGE: html(PAGE, "<html>players</html>"), a: media(a), b: media(b)})

        def discover(_url, _headers, _timeout_ms):
            return (
                DynamicMediaCandidate(a, referer=PAGE, source="dom-media", group_key="t1/media-0"),
                DynamicMediaCandidate(b, referer=PAGE, source="dom-media", group_key="t2/media-0"),
            )

        result = resolver(web, FakeEngines(), dynamic_discover_callback=discover).resolve(default_profiles(), PAGE, "video")
        self.assertTrue(result.success, result.error)
        self.assertEqual(sorted(item.resolved_url for item in result.candidates), [a, b])

    def test_restricted_players_keep_their_address_for_a_later_sign_in(self) -> None:
        web, engines = two_players_and_an_ad()
        web.pages[PAGE] = html(PAGE, (
            '<iframe src="https://p1.test/embed/1"></iframe>'
            '<iframe src="https://locked.test/embed/3"></iframe>'
        ))
        engines.ytdlp["https://locked.test/embed/3"] = ("error", "ERROR: Sign in to confirm you are allowed to watch")
        result = resolver(web, engines).resolve(default_profiles(), PAGE, "video")
        self.assertEqual(result.restricted_players, (("authentication_required", "https://locked.test/embed/3"),))
        from ghostblood.download_controller import snatch_sign_in_player

        self.assertEqual(snatch_sign_in_player(result), "https://locked.test/embed/3")
        drm = replace(result, restricted_players=(("drm_protected", "https://locked.test/embed/3"),))
        self.assertEqual(snatch_sign_in_player(drm), "")

    def test_checking_one_player_again_gives_page_files_keyed_like_the_page(self) -> None:
        locked = "https://locked.test/embed/3"
        web, engines = two_players_and_an_ad()
        web.pages[PAGE] = html(PAGE, f'<iframe src="https://p1.test/embed/1"></iframe><iframe src="{locked}"></iframe>')
        engines.ytdlp[locked] = video_payload("Vidhost", "v3", "https://cdn.locked.test/v3.mp4", title="Locked video")
        only = resolver(web, engines).resolve_player(default_profiles(), PAGE, locked, "video")
        self.assertTrue(only.success, only.error)
        self.assertEqual(only.original_url, PAGE)
        self.assertEqual(only.media_title, "Locked video")
        # Only the player was asked; the page and its other player were not.
        self.assertNotIn(PAGE, web.requests)
        self.assertFalse([c for c in engines.calls if c[-1] == "https://p1.test/embed/1"])
        # The whole page, checked later (a refresh), keys that file the same way.
        page = resolver(web, engines).resolve(default_profiles(), PAGE, "video")
        keys = {item.selection_key for item in page.candidates}
        self.assertIn(only.selection_key, keys)
        chosen = queue_items_from_source(only)[0]
        self.assertEqual(select_source_item(page, chosen.item_key).url, chosen.url)

    def test_checking_a_player_that_still_refuses_says_so(self) -> None:
        locked = "https://locked.test/embed/3"
        engines = FakeEngines()
        engines.ytdlp[locked] = ("error", "ERROR: Sign in to confirm you are allowed to watch")
        result = resolver(FakeWeb({}), engines).resolve_player(default_profiles(), PAGE, locked, "video")
        self.assertFalse(result.success)
        self.assertEqual(result.state, ResolutionState.AUTHENTICATION_REQUIRED)

    def test_merging_a_players_files_keeps_every_file_and_drops_its_restriction(self) -> None:
        from ghostblood.download_controller import merge_player_files, snatch_notes

        locked = "https://locked.test/embed/3"
        web, engines = two_players_and_an_ad()
        web.pages[PAGE] = html(PAGE, (
            f'<script>var creative = "{AD}";</script>'
            f'<iframe src="https://p1.test/embed/1"></iframe><iframe src="{locked}"></iframe>'
        ))
        engines.ytdlp[locked] = ("error", "ERROR: Sign in to confirm you are allowed to watch")
        saved = resolver(web, engines).resolve(default_profiles(), PAGE, "video")
        engines.ytdlp[locked] = video_payload("Vidhost", "v3", "https://cdn.locked.test/v3.mp4", title="Locked video")
        found = resolver(web, engines).resolve_player(default_profiles(), PAGE, locked, "video")
        merged = merge_player_files(saved, locked, found)
        self.assertEqual(
            [item.resolved_url for item in merged.candidates],
            [*(item.resolved_url for item in saved.candidates), "https://cdn.locked.test/v3.mp4"],
        )
        self.assertEqual(merged.restrictions, ())
        self.assertEqual(merged.restricted_players, ())
        self.assertEqual(snatch_notes(merged, 3), ["3 videos available"])
        # Merging the same player twice adds nothing.
        again = merge_player_files(merged, locked, found)
        self.assertEqual(len(again.candidates), 3)


    def test_a_player_address_ending_in_mp4_is_still_tried_as_a_player(self) -> None:
        player = "https://p4.test/watch/clip.mp4"
        web = FakeWeb({PAGE: html(PAGE, "<html>a player</html>"), player: html(player, "<html>player page</html>")})
        engines = FakeEngines()
        engines.ytdlp[player] = video_payload("Vidhost", "v4", "https://cdn.p4.test/v4.mp4", title="Video four")

        def discover(_url, _headers, _timeout_ms):
            return (
                DynamicMediaCandidate(player, referer=PAGE, source="frame-media", score=110),
                DynamicMediaCandidate(player, referer=PAGE, source="frame", group_key="t1"),
            )

        result = resolver(web, engines, dynamic_discover_callback=discover).resolve(default_profiles(), PAGE, "video")
        self.assertTrue(result.success, result.error)
        self.assertEqual(result.media_title, "Video four")


class PlayerSignInCookieTests(unittest.TestCase):
    def test_a_player_sign_in_keeps_only_that_sites_cookies(self) -> None:
        from ghostblood.site_sessions import SiteSessionStore

        with __import__("tempfile").TemporaryDirectory() as folder:
            store = SiteSessionStore(Path(folder))
            try:
                added = store.add_browser_cookies(
                    [
                        {"name": "sid", "value": "P", "domain": ".locked.test", "path": "/"},
                        {"name": "sso", "value": "X", "domain": "login.other.test", "path": "/"},
                        {"name": "page", "value": "Y", "domain": "page.test", "path": "/"},
                    ],
                    only_for=["https://player.locked.test/embed/3"],
                )
                self.assertEqual(added, 1)
                self.assertTrue(store.has_session_for("https://player.locked.test/embed/3"))
                self.assertFalse(store.has_session_for(PAGE))
                self.assertFalse(store.has_session_for("https://login.other.test/"))
            finally:
                store.sign_out()


class ReviewFollowUpTests(unittest.TestCase):
    """Findings from the automated review of Update 1."""

    def test_the_same_file_as_a_tag_and_through_a_player_is_offered_once(self) -> None:
        movie = "https://cdn.test/movie.mp4"
        web = FakeWeb({
            PAGE: html(PAGE, f'<video src="{movie}"></video><iframe src="https://p1.test/embed/1"></iframe>'),
            movie: media(movie),
        })
        engines = FakeEngines()
        engines.ytdlp["https://p1.test/embed/1"] = video_payload("Vidhost", "v1", movie, title="Video one")
        result = resolver(web, engines).resolve(default_profiles(), PAGE, "video")
        self.assertTrue(result.success, result.error)
        self.assertEqual(len(result.candidates), 1)
        self.assertEqual(result.candidates[0].media_title, "Video one")

    def test_probes_after_discovery_stay_within_the_deadline(self) -> None:
        clock = [1000.0]
        files = [f"https://cdn.test/f{index}.mp4" for index in range(6)]
        pages: dict[str, FetchResponse] = {PAGE: html(PAGE, "".join(f'<video src="{url}"></video>' for url in files))}
        pages.update({url: media(url) for url in files})
        engines = FakeEngines()
        engines.clock = clock
        # Every probe takes 20 s and finds nothing.
        engines.delay = lambda args: 20.0 if args[0] == "ffprobe" else 0.0
        result = resolver(FakeWeb(pages), engines, clock=lambda: clock[0]).resolve(
            default_profiles(), PAGE, "video"
        )
        self.assertTrue(result.success, result.error)
        self.assertLessEqual(clock[0] - 1000.0, 46.0)
        self.assertTrue(result.discovery_incomplete)
        self.assertGreaterEqual(len(result.candidates), 1)


    def test_probes_during_the_parent_observation_may_use_its_reserved_time(self) -> None:
        clock = [1000.0]
        runtime = "https://cdn.test/runtime.mp4"
        web = FakeWeb({PAGE: html(PAGE, "<html>player</html>"), runtime: media(runtime)})
        engines = FakeEngines()
        engines.ffprobe[runtime] = 300.0

        def discover(url, _headers, _timeout_ms):
            clock[0] += 30.0  # 15 s left: less than the parent page's 18 s reserve
            return (DynamicMediaCandidate(runtime, referer=url, source="network:Media"),)

        result = resolver(web, engines, dynamic_discover_callback=discover, clock=lambda: clock[0]).resolve(
            default_profiles(), PAGE, "video"
        )
        self.assertTrue(result.success, result.error)
        self.assertFalse(result.discovery_incomplete)
        self.assertTrue(any(call[0] == "ffprobe" and call[-1] == runtime for call in engines.calls))


class _TwoSiteHandler:
    """Pages for the real-browser test: a page with players on another site."""

    ports: dict[str, int] = {}

    @classmethod
    def make(cls):
        from http.server import BaseHTTPRequestHandler

        ports = cls.ports

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                from urllib.parse import urlparse

                path = urlparse(self.path).path
                other = ports.get("players", 0)
                pages = {
                    "/page": (
                        "<html><head><title>P</title></head><body>"
                        "<video src='/ad.mp4' autoplay muted></video>"
                        f"<iframe src='http://localhost:{other}/player1'></iframe>"
                        "<script>setTimeout(()=>{const f=document.createElement('iframe');"
                        f"f.src='http://localhost:{other}/player2';document.body.appendChild(f);}},200);</script>"
                        "<iframe src='/same'></iframe></body></html>"
                    ),
                    "/same": "<html><body><video src='/same-clip.mp4'></video></body></html>",
                    "/player1": "<html><body><video src='/movie1.mp4'></video></body></html>",
                    "/player2": "<html><body><video src='/movie2.mp4'></video></body></html>",
                }
                body = pages.get(path, "").encode()
                self.send_response(200 if body else 404)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(body)

        return Handler


def _browser_available() -> bool:
    try:
        from ghostblood.hidden_browser import find_browser

        return bool(find_browser())
    except Exception:
        return False


@unittest.skipUnless(_browser_available(), "needs Edge or Chrome")
class HiddenBrowserFollowsPlayersTests(unittest.TestCase):
    def test_players_on_another_site_and_added_by_scripts_are_seen(self) -> None:
        import os
        from http.server import ThreadingHTTPServer

        from ghostblood.dynamic_media import discover_dynamic_media

        handler = _TwoSiteHandler.make()
        page_server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        player_server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        _TwoSiteHandler.ports["players"] = player_server.server_port
        for server in (page_server, player_server):
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
        os.environ.setdefault("GHOSTBLOOD_BROWSER_NO_SANDBOX", "1")
        found = discover_dynamic_media(f"http://127.0.0.1:{page_server.server_port}/page", {}, 12000)
        by_name = {item.url.rsplit("/", 1)[-1]: item for item in found}
        for name in ("ad.mp4", "same-clip.mp4", "movie1.mp4", "movie2.mp4"):
            self.assertIn(name, by_name)
        # Each player's first video carries its own frame, so none merge.
        keys = [by_name[name].group_key for name in ("ad.mp4", "same-clip.mp4", "movie1.mp4", "movie2.mp4")]
        self.assertEqual(len(set(keys)), 4, keys)
        players = {item.url.rsplit("/", 1)[-1] for item in found if item.source == "frame"}
        self.assertTrue({"player1", "player2", "same"} <= players, players)


# ----- late players (issue 15) ------------------------------------------------


class ObservationTimeTests(unittest.TestCase):
    def test_parent_page_may_look_longer_but_keeps_time_to_check_finds(self) -> None:
        from ghostblood.source_resolver import (
            DYNAMIC_DISCOVERY_TIMEOUT_MS,
            OBSERVATION_VALIDATION_ALLOWANCE_S,
            PARENT_OBSERVATION_CEILING_MS,
            _observation_timeout_ms,
        )

        self.assertEqual(_observation_timeout_ms(45.0, parent=True), PARENT_OBSERVATION_CEILING_MS)
        # Less room: the look ends the allowance before the deadline.
        self.assertEqual(
            _observation_timeout_ms(25.0, parent=True),
            int((25.0 - OBSERVATION_VALIDATION_ALLOWANCE_S) * 1000),
        )
        # No room for an extension: the usual limit, never less.
        self.assertEqual(_observation_timeout_ms(14.0, parent=True), DYNAMIC_DISCOVERY_TIMEOUT_MS)
        # Embedded players keep the short limit.
        self.assertEqual(_observation_timeout_ms(45.0, parent=False), DYNAMIC_DISCOVERY_TIMEOUT_MS)
        self.assertEqual(_observation_timeout_ms(0.2, parent=False), 1_000)

    def test_the_parent_page_gets_the_longer_look(self) -> None:
        from ghostblood.source_resolver import DYNAMIC_DISCOVERY_TIMEOUT_MS

        web = FakeWeb({PAGE: html(PAGE, "<html>player</html>")})
        asked: list[int] = []

        def discover(url, _headers, timeout_ms):
            asked.append(timeout_ms)
            return ()

        resolver(web, FakeEngines(), dynamic_discover_callback=discover).resolve(default_profiles(), PAGE, "video")
        self.assertTrue(asked)
        self.assertGreater(asked[0], DYNAMIC_DISCOVERY_TIMEOUT_MS)

    def test_reasons_an_empty_look_ended_read_differently(self) -> None:
        from ghostblood.source_resolver import _empty_observation_diagnostic

        texts = {
            reason: _empty_observation_diagnostic(reason, "net::ERR_CONNECTION_REFUSED").detail
            for reason in ("settled", "time-limit", "load-failed", "no-browser", "browser-error")
        }
        self.assertEqual(len(set(texts.values())), 5, texts)
        self.assertIn("no downloadable media", texts["settled"])
        self.assertIn("time limit", texts["time-limit"])
        self.assertIn("ERR_CONNECTION_REFUSED", texts["load-failed"])

    def test_a_look_cut_short_keeps_its_finds_and_says_the_search_was_incomplete(self) -> None:
        from ghostblood.dynamic_media import DiscoveryObservation

        clip = "https://cdn.test/movie.mp4"
        web = FakeWeb({PAGE: html(PAGE, "<html>player</html>"), clip: media(clip)})

        def discover(_url, _headers, _timeout_ms):
            return DiscoveryObservation(
                (DynamicMediaCandidate(clip, referer=PAGE, source="network:Media"),), "time-limit"
            )

        result = resolver(web, FakeEngines(), dynamic_discover_callback=discover).resolve(default_profiles(), PAGE, "video")
        self.assertTrue(result.success, result.error)
        self.assertEqual(result.resolved_url, clip)
        self.assertTrue(result.discovery_incomplete)

    def test_a_page_that_failed_to_load_is_not_reported_as_having_no_media(self) -> None:
        from ghostblood.dynamic_media import DiscoveryObservation

        web = FakeWeb({PAGE: html(PAGE, "<html>player</html>")})

        def discover(_url, _headers, _timeout_ms):
            return DiscoveryObservation((), "load-failed", "net::ERR_CONNECTION_RESET")

        result = resolver(web, FakeEngines(), dynamic_discover_callback=discover).resolve(default_profiles(), PAGE, "video")
        self.assertFalse(result.success)
        details = " ".join(d.detail for d in result.diagnostics if d.method == "dynamic-media")
        self.assertIn("failed to load", details)
        self.assertNotIn("no downloadable media", details)


class _LatePlayerHandler:
    """Pages whose players a script builds after the page has loaded."""

    @classmethod
    def make(cls):
        from http.server import BaseHTTPRequestHandler

        pages = {
            # Metadata is fetched, then the player appears 6 s after load.
            "/late": (
                "<html><head><title>Late</title></head><body><div id='p'></div><script>"
                "let n=0;const t=setInterval(()=>{fetch('/meta?'+(n++));},1000);"
                "setTimeout(()=>{clearInterval(t);const v=document.createElement('video');"
                "v.muted=true;v.src='/late/master.m3u8';document.getElementById('p').appendChild(v);},6000);"
                "</script></body></html>"
            ),
            # An advertisement plays at once; the main player is built later and
            # only then given its source.
            "/ad-then-player": (
                "<html><body><video src='/ads/ad.mp4' autoplay muted></video><div id='p'></div><script>"
                "setTimeout(()=>{const v=document.createElement('video');v.muted=true;"
                "document.getElementById('p').appendChild(v);"
                "setTimeout(()=>{v.src='/main/movie.mp4';},1500);},3000);"
                "</script></body></html>"
            ),
            # No media at all, but never-ending background traffic.
            "/busy": (
                "<html><body><script>setInterval(()=>{fetch('/beacon?'+Date.now());},300);</script>"
                "</body></html>"
            ),
            "/fast": "<html><body><video src='/fast/clip.mp4' muted></video></body></html>",
            # The advert's element is replaced by the main video's element.
            "/swap": (
                "<html><body><div id='p'><video src='/ads/spot.mp4' muted></video></div><script>"
                "setTimeout(()=>{const p=document.getElementById('p');p.innerHTML='';"
                "const v=document.createElement('video');v.muted=true;v.src='/main/feature.mp4';"
                "p.appendChild(v);},3000);</script></body></html>"
            ),
        }

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                from urllib.parse import urlparse

                path = urlparse(self.path).path
                body = pages.get(path)
                if body is None:
                    # Metadata, beacons and media: small answers, media never plays.
                    self.send_response(200 if path in {"/meta", "/beacon"} else 404)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b"{}")
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(body.encode())

        return Handler


class LatePlayerBrowserTests(unittest.TestCase):
    """Real hidden-browser looks at local pages (no live site)."""

    @classmethod
    def setUpClass(cls) -> None:
        import os
        from http.server import ThreadingHTTPServer

        from ghostblood.hidden_browser import find_browser

        if not find_browser():
            raise unittest.SkipTest("no Chromium-based browser")
        os.environ.setdefault("GHOSTBLOOD_BROWSER_NO_SANDBOX", "1")
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _LatePlayerHandler.make())
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def look(self, path: str, timeout_ms: int):
        from ghostblood.dynamic_media import discover_dynamic_media

        started = time.monotonic()
        found = discover_dynamic_media(f"http://127.0.0.1:{self.server.server_port}{path}", {}, timeout_ms)
        return found, time.monotonic() - started

    def test_a_player_built_after_the_page_loaded_is_found(self) -> None:
        found, _elapsed = self.look("/late", 30_000)
        self.assertIn("master.m3u8", {item.url.rsplit("/", 1)[-1] for item in found})
        self.assertEqual(found.reason, "settled")

    def test_an_early_advertisement_does_not_end_the_look_before_the_main_player(self) -> None:
        found, _elapsed = self.look("/ad-then-player", 30_000)
        names = [item.url.rsplit("/", 1)[-1] for item in found if item.source != "frame"]
        self.assertIn("ad.mp4", names)
        self.assertIn("movie.mp4", names)
        self.assertEqual(len(names), len(set(names)), names)

    def test_a_replaced_player_element_is_never_grouped_with_the_one_before_it(self) -> None:
        found, _elapsed = self.look("/swap", 30_000)
        keys = {
            item.url.rsplit("/", 1)[-1]: item.group_key
            for item in found
            if item.source != "frame"
        }
        self.assertIn("spot.mp4", keys)
        self.assertIn("feature.mp4", keys)
        self.assertNotEqual(keys["spot.mp4"], keys["feature.mp4"])

    def test_background_traffic_cannot_keep_a_page_without_media_open(self) -> None:
        found, elapsed = self.look("/busy", 6_000)
        # Its beacons may be offered (the probe rejects them later); what matters
        # is that the look stops at its limit and says it was cut short.
        self.assertFalse(any(item.url.endswith((".mp4", ".m3u8")) for item in found))
        self.assertEqual(found.reason, "time-limit")
        self.assertLess(elapsed, 6.0 + 8.0)  # the limit, plus browser start and close

    def test_a_settled_page_finishes_well_before_its_limit(self) -> None:
        found, elapsed = self.look("/fast", 30_000)
        self.assertIn("clip.mp4", {item.url.rsplit("/", 1)[-1] for item in found})
        self.assertEqual(found.reason, "settled")
        self.assertLess(elapsed, 20.0)

    def test_a_page_that_cannot_load_says_so(self) -> None:
        import socket

        from ghostblood.dynamic_media import discover_dynamic_media

        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            closed_port = probe.getsockname()[1]
        found = discover_dynamic_media(f"http://127.0.0.1:{closed_port}/", {}, 10_000)
        self.assertEqual(tuple(found), ())
        self.assertEqual(found.reason, "load-failed")
        self.assertTrue(found.detail)


if __name__ == "__main__":
    unittest.main()
