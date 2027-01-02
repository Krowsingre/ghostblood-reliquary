from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from ghostblood.profiles import default_profiles
from ghostblood.site_sessions import SiteSessionStore
from ghostblood.source_resolver import (
    DynamicMediaCandidate,
    FetchResponse,
    ResolutionState,
    SourceResolver,
)


class StreamingResolverTests(unittest.TestCase):
    @staticmethod
    def _unsupported(_args: list[str]):
        return 1, "ERROR: Unsupported URL"

    @staticmethod
    def _response(url: str, content_type: str, body: str) -> FetchResponse:
        return FetchResponse(
            url=url,
            status=200,
            content_type=content_type,
            body=body.encode("utf-8"),
            headers=(("Content-Type", content_type),),
        )

    def test_direct_hls_is_first_class_media(self) -> None:
        calls: list[tuple[str, dict[str, str]]] = []

        def fetch(url: str, headers: dict[str, str], _limit: int) -> FetchResponse:
            calls.append((url, dict(headers)))
            return self._response(url, "application/vnd.apple.mpegurl", "#EXTM3U\n#EXT-X-VERSION:3\n")

        resolver = SourceResolver(
            run_capture=self._unsupported,
            which_executable=lambda name: name,
            fetch_callback=fetch,
        )
        result = resolver.resolve(default_profiles(), "https://cdn.test/master.m3u8", "video")
        self.assertTrue(result.success, result.error)
        self.assertEqual(result.method, "hls")
        self.assertEqual(result.profile_id, "yt-dlp")
        self.assertEqual(result.protocol, "m3u8")
        self.assertEqual(result.resolved_url, "https://cdn.test/master.m3u8")
        self.assertFalse(result.temporary_source)
        self.assertNotIn("Referer", result.headers)
        self.assertEqual(calls[0][0], result.resolved_url)

    def test_nested_iframe_script_manifest_preserves_request_context(self) -> None:
        page = "https://page.test/watch"
        frame = "https://player.test/embed/123"
        manifest = "https://cdn.test/master.m3u8?token=short-lived"
        requests: list[tuple[str, dict[str, str]]] = []

        def fetch(url: str, headers: dict[str, str], _limit: int) -> FetchResponse:
            requests.append((url, dict(headers)))
            if url == page:
                return self._response(url, "text/html", '<html><iframe src="https://player.test/embed/123"></iframe></html>')
            if url == frame:
                return self._response(url, "text/html", '<script>const stream="https://cdn.test/master.m3u8?token=short-lived";</script>')
            if url == manifest:
                return self._response(url, "application/vnd.apple.mpegurl", "#EXTM3U\n#EXT-X-TARGETDURATION:6\n")
            raise AssertionError(f"unexpected URL {url}")

        resolver = SourceResolver(
            run_capture=self._unsupported,
            which_executable=lambda name: name,
            fetch_callback=fetch,
        )
        result = resolver.resolve(default_profiles(), page, "video")
        self.assertTrue(result.success, result.error)
        self.assertEqual(result.method, "hls")
        self.assertEqual(result.original_url, page)
        self.assertEqual(result.resolved_url, manifest)
        self.assertTrue(result.temporary_source)
        self.assertEqual(result.headers.get("Referer"), frame)
        self.assertEqual(result.headers.get("Origin"), "https://player.test")
        manifest_request = next(headers for url, headers in requests if url == manifest)
        self.assertEqual(manifest_request.get("Referer"), frame)

    def test_dynamic_discovery_resolves_runtime_manifest_after_static_paths_fail(self) -> None:
        page = "https://page.test/watch"
        frame = "https://player.test/embed/123"
        manifest = "https://cdn.test/runtime/master.m3u8?token=short-lived"
        discovery_calls: list[tuple[str, dict[str, str], int]] = []
        requests: list[tuple[str, dict[str, str]]] = []

        def fetch(url: str, headers: dict[str, str], _limit: int) -> FetchResponse:
            requests.append((url, dict(headers)))
            if url == page:
                return self._response(
                    url,
                    "text/html",
                    f'<html><iframe src="{frame}"></iframe></html>',
                )
            if url == frame:
                return self._response(
                    url,
                    "text/html",
                    "<html><script>window.playerBoot = true;</script></html>",
                )
            if url == manifest:
                return self._response(
                    url,
                    "application/vnd.apple.mpegurl",
                    "#EXTM3U\n#EXT-X-TARGETDURATION:6\n",
                )
            raise AssertionError(f"unexpected URL {url}")

        def discover(url: str, headers: dict[str, str], timeout_ms: int):
            discovery_calls.append((url, dict(headers), timeout_ms))
            if url == frame:
                return (
                    DynamicMediaCandidate(
                        manifest,
                        referer=frame,
                        source="network:ResourceTypeMedia",
                    ),
                )
            return ()

        resolver = SourceResolver(
            run_capture=self._unsupported,
            which_executable=lambda name: name,
            fetch_callback=fetch,
            dynamic_discover_callback=discover,
        )
        result = resolver.resolve(default_profiles(), page, "video")
        self.assertTrue(result.success, result.error)
        self.assertEqual(result.method, "hls")
        self.assertEqual(result.original_url, page)
        self.assertEqual(result.resolved_url, manifest)
        self.assertEqual(result.headers.get("Referer"), frame)
        self.assertTrue(any(item.method == "dynamic-media" for item in result.diagnostics))
        self.assertEqual(discovery_calls[0][0], frame)
        manifest_headers = next(headers for url, headers in requests if url == manifest)
        self.assertEqual(manifest_headers.get("Referer"), frame)

    def test_dynamic_discovery_collects_all_distinct_targets_before_choosing_compatibility_primary(self) -> None:
        page = "https://page.test/watch"
        short = "https://cdn.test/short.mp4"
        intended = "https://cdn.test/intended.mp4"
        statuses: list[str] = []

        def fetch(url: str, _headers: dict[str, str], _limit: int) -> FetchResponse:
            if url == page:
                return self._response(url, "text/html", "<html><body>runtime player</body></html>")
            if url in {short, intended}:
                return self._response(url, "video/mp4", "media")
            raise AssertionError(url)

        def discover(_url: str, _headers: dict[str, str], _timeout_ms: int):
            return (
                DynamicMediaCandidate(
                    short,
                    referer=page,
                    source="network:ResourceTypeMedia",
                    score=110,
                    title="Requested video",
                    thumbnail="https://img.test/poster.jpg",
                    duration_seconds=5.0,
                    width=1280,
                    height=720,
                ),
                DynamicMediaCandidate(
                    intended,
                    referer=page,
                    source="network:ResourceTypeMedia",
                    score=100,
                    title="Requested video",
                    thumbnail="https://img.test/poster-long.jpg",
                    duration_seconds=18 * 60.0,
                    width=1920,
                    height=1080,
                ),
            )

        result = SourceResolver(
            run_capture=self._unsupported,
            which_executable=lambda name: name,
            fetch_callback=fetch,
            dynamic_discover_callback=discover,
            status_callback=statuses.append,
        ).resolve(default_profiles(), page, "video")

        self.assertTrue(result.success, result.error)
        self.assertTrue(result.requires_target_selection)
        self.assertEqual(len(result.target_candidates), 2)
        self.assertEqual(
            sorted(item["duration_seconds"] for item in result.target_candidates),
            [5.0, 1080.0],
        )
        self.assertEqual(result.resolved_url, intended)
        self.assertIn("Delving beyond the veil", statuses)

    def test_dynamic_discovery_collapses_quality_variants_of_one_target(self) -> None:
        page = "https://page.test/watch"
        low = "https://cdn.test/video-720.mp4"
        high = "https://cdn.test/video-1080.mp4"

        def fetch(url: str, _headers: dict[str, str], _limit: int) -> FetchResponse:
            if url == page:
                return self._response(url, "text/html", "<html><body>runtime player</body></html>")
            if url in {low, high}:
                return self._response(url, "video/mp4", "media")
            raise AssertionError(url)

        def discover(_url: str, _headers: dict[str, str], _timeout_ms: int):
            common = dict(
                referer=page,
                source="dom-source",
                score=110,
                title="One video",
                thumbnail="https://img.test/one-video.jpg",
                duration_seconds=600.0,
                group_key="media-0",
            )
            return (
                DynamicMediaCandidate(low, width=1280, height=720, **common),
                DynamicMediaCandidate(high, width=1920, height=1080, **common),
            )

        result = SourceResolver(
            run_capture=self._unsupported,
            which_executable=lambda name: name,
            fetch_callback=fetch,
            dynamic_discover_callback=discover,
        ).resolve(default_profiles(), page, "video")

        self.assertTrue(result.success, result.error)
        self.assertFalse(result.requires_target_selection)
        self.assertEqual(len(result.target_candidates), 1)
        target = result.target_candidates[0]
        self.assertEqual(target["url"], high)
        self.assertEqual(target["variant_count"], 2)
        self.assertEqual(target["duration_seconds"], 600.0)
        self.assertEqual(target["thumbnail"], "https://img.test/one-video.jpg")
        self.assertEqual(target["resolution"], "1920x1080")

    def test_static_media_and_dynamic_discovery_both_reach_the_picker(self) -> None:
        # Replaces the old rule that a static hit skips the hidden browser: on a
        # page no site extractor recognises, the browser always looks too, and
        # what each finds is offered.
        page = "https://page.test/watch"
        media = "https://cdn.test/file.mp4"
        runtime = "https://cdn.test/runtime.mp4"
        calls: list[str] = []

        def fetch(url: str, _headers: dict[str, str], _limit: int) -> FetchResponse:
            if url == page:
                return self._response(url, "text/html", f'<video src="{media}"></video>')
            if url in {media, runtime}:
                return self._response(url, "video/mp4", "media")
            raise AssertionError(url)

        def discover(url: str, _headers: dict[str, str], _timeout_ms: int):
            calls.append(url)
            return (DynamicMediaCandidate(runtime, referer=url, source="network:Media"),)

        result = SourceResolver(
            run_capture=self._unsupported,
            which_executable=lambda name: name,
            fetch_callback=fetch,
            dynamic_discover_callback=discover,
        ).resolve(default_profiles(), page, "video")
        self.assertTrue(result.success, result.error)
        self.assertEqual(calls, [page])
        self.assertTrue(result.requires_target_selection)
        self.assertEqual(
            [item.resolved_url for item in result.candidates], [media, runtime]
        )

    def test_dynamic_discovery_is_source_neutral_and_bounded(self) -> None:
        page = "https://page.test/watch"
        seen: list[str] = []

        def fetch(url: str, _headers: dict[str, str], _limit: int) -> FetchResponse:
            return self._response(url, "text/html", "<html><body>dynamic player</body></html>")

        def discover(url: str, _headers: dict[str, str], _timeout_ms: int):
            seen.append(url)
            return (
                DynamicMediaCandidate(
                    "https://api.test/player/bootstrap",
                    referer=url,
                    source="network:ResourceTypeXhr",
                ),
            )

        result = SourceResolver(
            run_capture=self._unsupported,
            which_executable=lambda name: name,
            fetch_callback=fetch,
            dynamic_discover_callback=discover,
        ).resolve(default_profiles(), page, "video")
        self.assertFalse(result.success)
        self.assertEqual(result.state, ResolutionState.UNSUPPORTED)
        self.assertEqual(seen, [page])
        self.assertTrue(any(item.method == "dynamic-media" for item in result.diagnostics))

    def test_drm_manifest_stops_at_protection_boundary(self) -> None:
        manifest = "https://cdn.test/protected.m3u8"

        def fetch(url: str, _headers: dict[str, str], _limit: int) -> FetchResponse:
            return self._response(
                url,
                "application/vnd.apple.mpegurl",
                '#EXTM3U\n#EXT-X-KEY:METHOD=SAMPLE-AES,KEYFORMAT="com.apple.streamingkeydelivery"\n',
            )

        resolver = SourceResolver(
            run_capture=self._unsupported,
            which_executable=lambda name: name,
            fetch_callback=fetch,
        )
        result = resolver.resolve(default_profiles(), manifest, "video")
        self.assertFalse(result.success)
        self.assertEqual(result.state, ResolutionState.DRM_PROTECTED)

    def test_login_page_returns_authentication_required(self) -> None:
        page = "https://private.test/video"

        def fetch(url: str, _headers: dict[str, str], _limit: int) -> FetchResponse:
            return self._response(url, "text/html", "<html><body>Please log in to continue</body></html>")

        resolver = SourceResolver(
            run_capture=self._unsupported,
            which_executable=lambda name: name,
            fetch_callback=fetch,
        )
        result = resolver.resolve(default_profiles(), page, "video")
        self.assertFalse(result.success)
        self.assertEqual(result.state, ResolutionState.AUTHENTICATION_REQUIRED)

    def test_expired_signed_manifest_is_distinct_from_login_required(self) -> None:
        import urllib.error

        manifest = "https://cdn.test/master.m3u8?expires=1&signature=old"

        def fetch(url: str, _headers: dict[str, str], _limit: int) -> FetchResponse:
            raise urllib.error.HTTPError(url, 403, "Forbidden", {}, None)

        resolver = SourceResolver(
            run_capture=self._unsupported,
            which_executable=lambda name: name,
            fetch_callback=fetch,
        )
        result = resolver.resolve(default_profiles(), manifest, "video")
        self.assertFalse(result.success)
        self.assertEqual(result.state, ResolutionState.SESSION_EXPIRED)

    def test_site_session_store_is_application_local_netscape_cookie_storage(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            root = Path(temp_name)
            source = root / "import.txt"
            source.write_text(
                "# Netscape HTTP Cookie File\n"
                ".example.test\tTRUE\t/\tFALSE\t2147483647\tsessionid\tabc123\n",
                encoding="utf-8",
            )
            store = SiteSessionStore(root / "site-sessions")
            self.assertEqual(store.import_cookie_file(source).kept, 1)
            # Cookies live in memory; engines get a short-lived private file.
            self.assertFalse((root / "site-sessions" / "cookies.txt").exists())
            usable = store.usable_cookie_file("https://www.example.test/video")
            self.assertIsNotNone(usable)
            self.assertIn("sessionid\tabc123", usable.read_text(encoding="utf-8"))
            self.assertIsNone(store.usable_cookie_file("https://other.test/video"))
            store.sign_out()
            self.assertFalse(usable.exists())
            self.assertIsNone(store.usable_cookie_file("https://www.example.test/video"))


if __name__ == "__main__":
    unittest.main()

class CapabilityNormalizationTests(unittest.TestCase):
    def test_codec_inventory_preserves_unknown_and_combines_formats(self):
        from ghostblood.media_capabilities import normalize_capabilities
        cases = [({}, (None, None)),
                 ({"ext": "mp3"}, (None, None)),
                 ({"formats": [{"vcodec": "none", "acodec": "aac"}]}, (True, False)),
                 ({"formats": [{"vcodec": "h264", "acodec": "none"}, {"vcodec": "none", "acodec": "aac"}]}, (True, True)),
                 ({"formats": [{"vcodec": "none", "acodec": "aac"}, {}]}, (True, None)),
                 ({"streams": [{"codec_type": "audio"}, {"codec_type": "video", "disposition": {"attached_pic": 1}}]}, (True, False))]
        for metadata, expected in cases:
            with self.subTest(metadata=metadata):
                result = normalize_capabilities(metadata)
                self.assertEqual((result.has_audio, result.has_video), expected)

    def test_every_resolution_route_normalizes_audio_streams(self):
        import json
        for route in ("yt-dlp", "gallery-dl", "direct-media", "hls", "dash", "embedded-media"):
            with self.subTest(route=route):
                suffix = {"hls": "m3u8", "dash": "mpd"}.get(route, "mp3")
                media = "https://cdn.test/file." + suffix
                original = media if route in {"direct-media", "hls", "dash"} else "https://page.test/watch"
                calls = []
                def capture(args):
                    calls.append(args)
                    if args[0] == "ffprobe":
                        return 0, json.dumps({"streams": [{"codec_type": "audio", "codec_name": "mp3"}]})
                    if args[0] == "yt-dlp" and route == "yt-dlp":
                        return 0, json.dumps({"title": "Audio", "formats": [{"vcodec": "none", "acodec": "mp3"}]})
                    if args[0] == "gallery-dl" and route == "gallery-dl":
                        return 0, json.dumps([[3, media, {"title": "Audio", "headers": {"Referer": original}}]])
                    return 1, "Unsupported URL"
                def fetch(url, headers, limit):
                    if url == original and route == "embedded-media":
                        return FetchResponse(url, 200, "text/html", f'<audio src="{media}"></audio>'.encode())
                    content = {"hls": "application/vnd.apple.mpegurl", "dash": "application/dash+xml"}.get(route, "audio/mpeg")
                    return FetchResponse(url, 200, content, b"#EXTM3U\n" if route == "hls" else b"media")
                result = SourceResolver(run_capture=capture, which_executable=lambda n:n, fetch_callback=fetch).resolve(default_profiles(), original, "video")
                self.assertTrue(result.success, result.error)
                self.assertIs(result.has_audio, True)
                self.assertIs(result.has_video, False)
                self.assertTrue(result.capability_evidence)
                if route == "gallery-dl":
                    self.assertEqual(result.media_items[0]["url"], media)
                    self.assertTrue(result.media_items[0]["item_key"])
                    probe = next(args for args in calls if args[0] == "ffprobe")
                    self.assertIn("Referer: " + original, probe[probe.index("-headers") + 1])

    def test_audiochan_regression_keeps_stable_item_and_gallery_execution_authority(self):
        # Regression fixture mirrors gallery-dl's Audiochan extractor contract:
        # archive identity lives at audioFile[id], while the emitted media URL
        # may come from audioFile[url] or audioFile[stream_url] and can change.
        from pathlib import Path
        from ghostblood.execution_plan import (
            PlanningError,
            build_execution_plan,
            queue_items_from_source,
            select_source_item,
        )

        original = "https://audiochan.com/a/0sAmEvNbTxiBiNYjgi"
        current_direct = {
            "value": "https://media.audiochan.test/audio/123.webm?token=first"
        }

        def capture(args):
            if args[0] == "yt-dlp":
                return 1, "Unsupported URL"
            if args[0] == "gallery-dl" and "--resolve-json" in args:
                direct = current_direct["value"]
                metadata = {
                    "id": "post-123",
                    "title": "Regression audio",
                    "audioFile": {
                        "id": "audio-file-123",
                        "filename": "regression.webm",
                        "url": direct,
                        "stream_url": direct,
                        "created_at": "2026-08-01T00:00:00Z",
                        "updated_at": "2026-08-01T00:00:00Z",
                    },
                }
                return 0, json.dumps([[3, direct, metadata]])
            if args[0] == "ffprobe":
                return 0, json.dumps({
                    "streams": [
                        {"codec_type": "audio", "codec_name": "opus"}
                    ]
                })
            return 1, "Unsupported URL"

        resolver = SourceResolver(
            run_capture=capture,
            which_executable=lambda name: name,
            fetch_callback=lambda url, headers, limit: FetchResponse(
                url, 200, "text/html", b"<html></html>"
            ),
        )
        first = resolver.resolve(default_profiles(), original, "audio")
        self.assertTrue(first.success, first.error)
        self.assertEqual(first.method, "gallery-dl")
        self.assertEqual(first.profile_id, "gallery-dl")
        self.assertEqual(len(first.media_items), 1)
        descriptor = first.media_items[0]
        self.assertEqual(descriptor["execution_profile_id"], "gallery-dl")
        self.assertEqual(descriptor["handler_source_url"], original)
        self.assertEqual(descriptor["handler_item_index"], 1)
        self.assertTrue(descriptor["item_key"].startswith("v2:"))
        self.assertIs(descriptor["has_audio"], True)
        self.assertIs(descriptor["has_video"], False)

        selected = queue_items_from_source(first)[0]
        stable_key = selected.item_key
        audio_plan = build_execution_plan(
            selected, "audio", "Highest", Path("downloads"), default_profiles()
        )
        self.assertEqual(audio_plan.handler, "gallery-dl")
        self.assertEqual(audio_plan.profile_id, "gallery-dl")
        self.assertEqual(audio_plan.target_url, original)
        self.assertEqual(audio_plan.handler_item_index, 1)
        self.assertNotEqual(audio_plan.target_url, selected.resolved_url)
        with self.assertRaisesRegex(PlanningError, "no video stream"):
            build_execution_plan(
                selected, "video", "Highest", Path("downloads"), default_profiles()
            )

        current_direct["value"] = (
            "https://different.audiochan-cdn.test/renewed/path/123.webm?token=second"
        )
        refreshed = resolver.resolve(default_profiles(), original, "audio")
        self.assertTrue(refreshed.success, refreshed.error)
        current = select_source_item(refreshed, stable_key)
        self.assertEqual(current.item_key, stable_key)
        self.assertEqual(current.resolved_url, current_direct["value"])
        refreshed_plan = build_execution_plan(
            current, "audio", "Highest", Path("downloads"), default_profiles()
        )
        self.assertEqual(refreshed_plan.handler, "gallery-dl")
        self.assertEqual(refreshed_plan.target_url, original)
        self.assertEqual(refreshed_plan.handler_item_index, 1)

    def test_gallery_collection_shared_metadata_id_falls_back_to_per_file_identity(self):
        original = "https://gallery.test/collection/permanent"
        one = "https://cdn.test/one.webm?token=old"
        two = "https://cdn.test/two.webm?token=old"
        shared = {
            "id": "collection-123",
            "formats": [{"vcodec": "none", "acodec": "opus"}],
        }

        def capture(args):
            if args[0] == "yt-dlp":
                return 1, "Unsupported URL"
            if args[0] == "gallery-dl" and "--resolve-json" in args:
                return 0, json.dumps([[3, one, shared], [3, two, shared]])
            return 1, "Unsupported URL"

        resolver = SourceResolver(
            run_capture=capture,
            which_executable=lambda name: name,
            fetch_callback=lambda url, headers, limit: FetchResponse(
                url, 200, "text/html", b"<html></html>"
            ),
        )
        result = resolver.resolve(default_profiles(), original, "audio")
        self.assertTrue(result.success, result.error)
        keys = [item["item_key"] for item in result.media_items]
        self.assertEqual(len(keys), 2)
        self.assertEqual(len(set(keys)), 2)
        self.assertEqual(
            [item["handler_item_index"] for item in result.media_items],
            [1, 2],
        )
        self.assertTrue(
            all(item["execution_profile_id"] == "gallery-dl" for item in result.media_items)
        )

    def test_embedded_gallery_resolution_preserves_handler_source_separately(self):
        original = "https://page.test/post"
        frame = "https://embed.test/player/42"
        media = "https://cdn.test/audio.webm?token=current"

        def capture(args):
            if args[0] == "ffprobe":
                return 0, json.dumps({"streams": [{"codec_type": "audio", "codec_name": "opus"}]})
            if args[0] == "yt-dlp":
                return 1, "Unsupported URL"
            if args[0] == "gallery-dl" and "--resolve-json" in args:
                target = args[-1]
                if target == frame:
                    return 0, json.dumps([[3, media, {"audioFile": {"id": "media-42"}}]])
                return 1, "Unsupported URL"
            if args[0] == "gallery-dl" and "--simulate" in args:
                return 1, "Unsupported URL"
            return 1, "Unsupported URL"

        def fetch(url, _headers, _limit):
            if url == original:
                return FetchResponse(
                    url,
                    200,
                    "text/html",
                    f'<html><iframe src="{frame}"></iframe></html>'.encode(),
                )
            return FetchResponse(url, 404, "text/html", b"")

        resolver = SourceResolver(
            run_capture=capture,
            which_executable=lambda name: name,
            fetch_callback=fetch,
        )
        result = resolver.resolve(default_profiles(), original, "audio")
        self.assertTrue(result.success, result.error)
        self.assertEqual(result.original_url, original)
        self.assertEqual(result.resolved_url, frame)
        self.assertEqual(result.method, "embedded-media")
        self.assertEqual(result.profile_id, "gallery-dl")
        descriptor = result.media_items[0]
        self.assertEqual(descriptor["url"], media)
        self.assertEqual(descriptor["handler_source_url"], frame)
        self.assertEqual(descriptor["handler_item_index"], 1)
        self.assertEqual(descriptor["execution_profile_id"], "gallery-dl")
        self.assertTrue(descriptor["item_key"])

    def test_gallery_resolver_uses_nested_extractor_file_id_for_identity(self):
        original = "https://gallery.test/item/permanent-slug"
        direct = "https://cdn.test/transient/audio.webm?token=one"
        metadata = {
            "title": "Audio",
            "audioFile": {"id": "media-123"},
            "formats": [{"vcodec": "none", "acodec": "opus"}],
        }

        def capture(args):
            if args[0] == "yt-dlp":
                return 1, "Unsupported URL"
            if args[0] == "gallery-dl" and "--resolve-json" in args:
                return 0, json.dumps([[3, direct, metadata]])
            return 1, "Unsupported URL"

        resolver = SourceResolver(
            run_capture=capture,
            which_executable=lambda name: name,
            fetch_callback=lambda url, headers, limit: FetchResponse(
                url, 200, "text/html", b"<html></html>"
            ),
        )
        result = resolver.resolve(default_profiles(), original, "audio")
        self.assertTrue(result.success, result.error)
        self.assertEqual(result.method, "gallery-dl")
        self.assertTrue(result.media_items[0]["item_key"])
        self.assertNotIn("metadata", result.media_items[0])

    def test_group_capabilities_are_per_item_not_union(self):
        import json
        from ghostblood.media_capabilities import compatibility_error
        payload = {"entries": [
            {"url": "https://page.test/audio", "title": "Audio", "acodec": "aac", "vcodec": "none"},
            {"url": "https://page.test/video", "title": "Video", "acodec": "aac", "vcodec": "h264"}]}
        resolver = SourceResolver(run_capture=lambda args:(0,json.dumps(payload)), which_executable=lambda n:n)
        result = resolver.resolve(default_profiles(), "https://page.test/group", "video")
        self.assertTrue(result.is_grouped)
        self.assertEqual([i["has_video"] for i in result.entries], [False, True])
        self.assertTrue(compatibility_error("video", result.media_items))
        self.assertFalse(compatibility_error("audio", result.media_items))

    def test_unknown_probe_failure_remains_unknown_and_cancellable(self):
        calls = []
        def capture(args):
            calls.append(args)
            return 1, "probe timed out"
        resolver = SourceResolver(run_capture=capture, which_executable=lambda n:n,
            fetch_callback=lambda url,h,l: FetchResponse(url,200,"audio/mpeg",b"media"))
        result = resolver.resolve(default_profiles(), "https://cdn.test/file.mp3", "audio")
        self.assertTrue(result.success)
        self.assertIsNone(result.has_audio)
        self.assertEqual(result.media_items[0]["capability_inspection"], "stream inspection inconclusive")
        self.assertEqual(calls[0][0], "ffprobe")
        resolver._cancel_check = lambda: True
        result = resolver.resolve(default_profiles(), "https://cdn.test/file.mp3", "audio")
        self.assertFalse(result.success)
        self.assertEqual(result.state, ResolutionState.CANCELLED)


    def test_still_image_is_not_a_video_source(self):
        from ghostblood.media_capabilities import normalize_capabilities
        from ghostblood.output_contract import OutputContract
        metadata = {"format": {"format_name": "png_pipe"},
                    "streams": [{"codec_type": "video", "codec_name": "png", "width": 64, "height": 64}]}
        self.assertIs(normalize_capabilities(metadata).has_video, False)
        self.assertTrue(OutputContract("video", "Highest").validate_probe(metadata))

    def test_real_http_audio_probe_before_download(self):
        import functools
        import http.server
        import shutil
        import subprocess
        import threading
        ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
        if not ffmpeg or not ffprobe:
            self.skipTest("ffmpeg and ffprobe unavailable")
        with tempfile.TemporaryDirectory() as folder:
            media = Path(folder) / "sample.wav"
            subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440", "-t", "0.2", str(media)], check=True, capture_output=True)
            class Handler(http.server.SimpleHTTPRequestHandler):
                def log_message(self, *args):
                    pass
            server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=folder))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            def capture(args):
                result = subprocess.run(args, capture_output=True, text=True, timeout=20)
                return result.returncode, result.stdout
            try:
                resolver = SourceResolver(run_capture=capture, which_executable=lambda name: ffprobe if name == "ffprobe" else name)
                result = resolver.resolve(default_profiles(), f"http://127.0.0.1:{server.server_port}/sample.wav", "video")
                self.assertTrue(result.success, result.error)
                self.assertIs(result.has_audio, True)
                self.assertIs(result.has_video, False)
                self.assertEqual(result.media_items[0]["capability_inspection"], "stream inspection completed")
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)


class GalleryHandlerBackedResolverTests(unittest.TestCase):
    @staticmethod
    def _html(url, _headers, _limit):
        return FetchResponse(url, 200, "text/html", b"<html></html>")

    def test_gallery_simulation_accepts_opaque_handler_backed_source(self):
        calls = []

        def capture(args):
            calls.append(args)
            if args[0] == "yt-dlp":
                return 1, "Unsupported URL"
            if args[0] == "gallery-dl" and "--resolve-json" in args:
                return 1, "resolved URLs unavailable"
            if args[0] == "gallery-dl" and "--simulate" in args:
                return 0, ""
            return 1, "Unsupported URL"

        resolver = SourceResolver(
            run_capture=capture,
            which_executable=lambda name: name,
            fetch_callback=self._html,
        )
        result = resolver.resolve(default_profiles(), "https://opaque.test/post", "audio")
        self.assertTrue(result.success, result.error)
        self.assertEqual(len(result.media_items), 1)
        self.assertTrue(result.media_items[0]["handler_backed"])
        self.assertFalse(result.media_items[0]["direct"])
        self.assertEqual(result.media_items[0]["url"], "https://opaque.test/post")
        self.assertTrue(any(args[0] == "gallery-dl" and "--simulate" in args for args in calls))
        self.assertFalse(any("--dump-json" in args for args in calls))

    def test_gallery_resolve_json_success_without_records_is_handler_backed(self):
        calls = []

        def capture(args):
            calls.append(args)
            if args[0] == "yt-dlp":
                return 1, "Unsupported URL"
            if args[0] == "gallery-dl" and "--resolve-json" in args:
                return 0, ""
            if args[0] == "gallery-dl" and "--simulate" in args:
                return 0, ""
            return 1, "Unsupported URL"

        resolver = SourceResolver(
            run_capture=capture,
            which_executable=lambda name: name,
            fetch_callback=self._html,
        )
        result = resolver.resolve(default_profiles(), "https://opaque.test/post", "audio")
        self.assertTrue(result.success, result.error)
        self.assertTrue(result.media_items[0]["handler_backed"])
        # An empty but successful --resolve-json is checked with --simulate.
        self.assertTrue(any("--simulate" in args for args in calls))
        self.assertFalse(any("--dump-json" in args for args in calls))

    def test_gallery_resolve_json_empty_success_then_simulate_failure_is_not_ready(self):
        # gallery-dl's Bunkr file extractor catches its own error: --resolve-json
        # exits 0 with no files, while --simulate exits 4 with the real error.
        calls = []
        bunkr_error = "[bunkr][error] HttpError: '404 Not Found' for 'https://bunkr.sx/sign'"

        def capture(args):
            calls.append(args)
            if args[0] == "yt-dlp":
                return 1, "Unsupported URL"
            if args[0] == "gallery-dl" and "--resolve-json" in args:
                return 0, ""
            if args[0] == "gallery-dl" and "--simulate" in args:
                return 4, bunkr_error
            return 1, "Unsupported URL"

        resolver = SourceResolver(
            run_capture=capture,
            which_executable=lambda name: name,
            fetch_callback=self._html,
        )
        result = resolver.resolve(default_profiles(), "https://files.test/f/abc", "video")
        self.assertFalse(result.success)
        self.assertNotEqual(result.state, ResolutionState.DOWNLOADABLE)
        self.assertTrue(any("--simulate" in args for args in calls))
        gallery = [d for d in result.diagnostics if d.method == "gallery-dl"]
        self.assertTrue(gallery)
        self.assertIn("404 Not Found", gallery[0].detail)

    def test_gallery_resolve_json_with_records_skips_simulation(self):
        calls = []
        direct = "https://cdn.gallery.test/file.mp4"

        def capture(args):
            calls.append(args)
            if args[0] == "yt-dlp":
                return 1, "Unsupported URL"
            if args[0] == "gallery-dl" and "--resolve-json" in args:
                return 0, json.dumps([[3, direct, {"filename": "file", "extension": "mp4"}]])
            return 1, "Unsupported URL"

        resolver = SourceResolver(
            run_capture=capture,
            which_executable=lambda name: name,
            fetch_callback=self._html,
        )
        resolver.resolve(default_profiles(), "https://gallery.test/post/1", "video")
        self.assertTrue(any("--resolve-json" in args for args in calls))
        self.assertFalse(any("--simulate" in args for args in calls))

    def test_gallery_simulation_failure_remains_unavailable(self):
        calls = []

        def capture(args):
            calls.append(args)
            if args[0] == "yt-dlp":
                return 1, "Unsupported URL"
            if args[0] == "gallery-dl" and "--resolve-json" in args:
                return 1, "resolved URLs unavailable"
            if args[0] == "gallery-dl" and "--simulate" in args:
                return 1, "Unsupported URL"
            return 1, "Unsupported URL"

        resolver = SourceResolver(
            run_capture=capture,
            which_executable=lambda name: name,
            fetch_callback=self._html,
        )
        result = resolver.resolve(default_profiles(), "https://opaque.test/missing", "video")
        self.assertFalse(result.success)
        self.assertTrue(any(args[0] == "gallery-dl" and "--simulate" in args for args in calls))

    def test_gallery_resolve_json_ignores_stderr_warning(self):
        calls = []
        media = "https://cdn.test/audio.mp3"

        def capture(_args):
            return 1, "legacy capture should not be used when split capture is available"

        def split_capture(args):
            calls.append(args)
            if args[0] == "yt-dlp":
                return 1, "", "Unsupported URL"
            if args[0] == "gallery-dl" and "--resolve-json" in args:
                return 0, json.dumps([[3, media, {"title": "Audio"}]]), "[gallery-dl][warning] harmless warning"
            if args[0] == "ffprobe":
                return 0, json.dumps({"streams": [{"codec_type": "audio", "codec_name": "mp3"}]}), ""
            return 1, "", "Unsupported URL"

        resolver = SourceResolver(
            run_capture=capture,
            run_capture_split=split_capture,
            which_executable=lambda name: name,
            fetch_callback=self._html,
        )
        result = resolver.resolve(default_profiles(), "https://opaque.test/post", "audio")
        self.assertTrue(result.success, result.error)
        self.assertEqual(result.media_items[0]["url"], media)
        self.assertTrue(result.media_items[0]["direct"])
        self.assertEqual(result.media_items[0]["execution_profile_id"], "gallery-dl")
        self.assertEqual(result.media_items[0]["handler_source_url"], "https://opaque.test/post")
        self.assertEqual(result.media_items[0]["handler_item_index"], 1)
        self.assertFalse(result.media_items[0]["independent_target"])
        self.assertFalse(any("--simulate" in args for args in calls))

    def test_synthetic_gallery_item_probes_are_removed(self):
        source = Path(__file__).resolve().parents[1] / "ghostblood" / "source_resolver.py"
        text = source.read_text(encoding="utf-8")
        self.assertNotIn("__GHOSTBLOOD_MEDIA_ITEM__", text)
        self.assertNotIn('"--dump-json"', text)
        self.assertIn('"--simulate"', text)



class PreviewStreamArgumentTests(unittest.TestCase):
    @staticmethod
    def _args(vcodec: str, *, live: bool = False, start: float = 0.0) -> list[str]:
        from unittest.mock import patch

        from ghostblood import preview_stream as ps

        resolution = ps.PreviewResolution(
            inputs=(ps.PreviewInput("https://example.test/v.mp4", {}, True, True, vcodec, "aac"),),
            mode="video",
            profile_id="p",
            profile_name="P",
            is_live=live,
            duration_s=120.0,
        )
        proxy = ps.PreviewStreamProxy(resolution)
        with patch.object(ps, "sandbox_which", return_value="ffmpeg"), patch.object(
            ps.subprocess, "Popen"
        ) as popen:
            proxy._launch_ffmpeg(start)
        return list(popen.call_args.args[0])

    def test_h264_is_passed_through_and_other_codecs_are_encoded(self) -> None:
        copied = self._args("avc1.640028")
        self.assertIn("copy", copied)
        self.assertNotIn("libx264", copied)
        encoded = self._args("vp9")
        self.assertIn("libx264", encoded)
        self.assertNotIn("copy", encoded)

    def test_seek_restarts_the_stream_at_the_requested_time(self) -> None:
        args = self._args("avc1", start=42.5)
        self.assertIn("-ss", args)
        self.assertEqual(args[args.index("-ss") + 1], "42.500")
        self.assertLess(args.index("-ss"), args.index("-i"))
        self.assertNotIn("-ss", self._args("avc1", start=0.0))
        self.assertNotIn("-ss", self._args("avc1", live=True, start=42.5))


class PageUrlRoutingTests(unittest.TestCase):
    URL = "https://files.example.test/f/Some-Session-Name.mp4"

    @staticmethod
    def _resolver(fetch, capture):
        from ghostblood.source_resolver import SourceResolver

        return SourceResolver(
            run_capture=capture,
            which_executable=lambda name: "/bin/" + name,
            fetch_callback=fetch,
        )

    @staticmethod
    def _html(url, *_args):
        return FetchResponse(
            url=url,
            status=200,
            content_type="text/html; charset=utf-8",
            body=b"<!doctype html><html><body>file page</body></html>",
            headers=(),
        )

    def test_a_page_url_ending_in_mp4_is_not_assumed_to_be_media(self) -> None:
        calls: list[str] = []

        def capture(args):
            calls.append(args[0].rsplit("/", 1)[-1])
            return 1, "ERROR: Unsupported URL: " + self.URL

        result = self._resolver(self._html, capture).resolve(default_profiles(), self.URL, "video")
        self.assertFalse(result.success)
        self.assertEqual(result.state, ResolutionState.UNSUPPORTED)
        # Both engines were consulted, and the probe said what it saw.
        self.assertIn("yt-dlp", calls)
        self.assertIn("gallery-dl", calls)
        details = {item.method: item.detail for item in result.diagnostics}
        self.assertIn("web page", details["direct-media"])

    def test_b_real_direct_media_still_resolves_without_engines(self) -> None:
        def fetch(url, *_args):
            return FetchResponse(
                url=url, status=200, content_type="video/mp4", body=b"\x00\x00\x00\x18ftypmp42", headers=()
            )

        def capture(args):
            if "ffprobe" in args[0]:
                return 1, ""
            raise AssertionError("an engine was called for a plain direct URL")

        result = self._resolver(fetch, capture).resolve(default_profiles(), self.URL, "video")
        self.assertTrue(result.success)
        self.assertEqual(result.method, "direct-media")
        self.assertEqual(result.diagnostics, ())
        # An octet-stream answer for a .mp4 address is still media.
        def octet(url, *_args):
            return FetchResponse(
                url=url, status=200, content_type="application/octet-stream", body=b"\x00\x01", headers=()
            )

        again = self._resolver(octet, capture).resolve(default_profiles(), self.URL, "video")
        self.assertTrue(again.success)

    def test_c_timeouts_are_not_reported_as_unsupported(self) -> None:
        def fetch(url, *_args):
            raise TimeoutError("timed out")

        def capture(args):
            return 1, "ERROR: Unable to download webpage: The read operation timed out"

        result = self._resolver(fetch, capture).resolve(default_profiles(), self.URL, "video")
        self.assertFalse(result.success)
        self.assertEqual(result.state, ResolutionState.NETWORK_FAILURE)

    def test_d_one_engine_not_recognising_a_url_keeps_the_others_and_their_details(self) -> None:
        def capture(args):
            if args[0].endswith("yt-dlp"):
                return 1, "ERROR: Unsupported URL: " + self.URL
            return 1, "[site][error] HttpError: 503 Service Unavailable"

        result = self._resolver(self._html, capture).resolve(default_profiles(), self.URL, "video")
        methods = [item.method for item in result.diagnostics]
        self.assertIn("yt-dlp", methods)
        self.assertIn("gallery-dl", methods)
        self.assertNotEqual(result.state, ResolutionState.UNSUPPORTED)

    def test_e_log_lines_name_each_attempt_and_hide_secrets(self) -> None:
        from ghostblood.diagnostics import redact_text, resolution_lines

        def capture(args):
            return 1, "ERROR: Unsupported URL: " + self.URL + "?token=SECRET"

        result = self._resolver(self._html, capture).resolve(default_profiles(), self.URL, "video")
        lines = resolution_lines("d7", self.URL + "?token=SECRET", result)
        text = "\n".join(lines)
        self.assertIn("[d7] Resolution failed", lines[0])
        for method in ("direct-media", "yt-dlp", "gallery-dl"):
            self.assertIn(method, text)
        self.assertNotIn("SECRET", text)
        cleaned = redact_text("Cookie: sid=abc; Authorization: Bearer xyz")
        self.assertNotIn("abc", cleaned)
        self.assertNotIn("xyz", cleaned)
        self.assertEqual(redact_text("see https://a.test/p?k=v#f"), "see https://a.test/p?<redacted>")


class DirectPreviewTests(unittest.TestCase):
    """A found media address previews directly; yt-dlp is not asked again."""

    def test_direct_media_source_previews_without_ytdlp(self) -> None:
        from unittest.mock import patch

        from ghostblood.preview_stream import PreviewResolver
        from ghostblood.source_resolver import ResolutionState, ResolvedSource

        source = ResolvedSource(
            success=True,
            state=ResolutionState.DOWNLOADABLE,
            original_url="https://host.example/f/clip.mp4",
            resolved_url="https://cdn.example/clip.mp4?t=1",
            method="direct-media",
            profile_id="yt-dlp",
            profile_name="yt-dlp",
            media_title="Clip",
            request_headers=(("Referer", "https://host.example/"),),
        )

        class Store:
            def load(self):
                return default_profiles()

        resolver = PreviewResolver(Store(), "https://host.example/f/clip.mp4", "video", "High")
        with patch("ghostblood.preview_stream.SourceResolver") as cls, \
                patch.object(PreviewResolver, "_probe_duration", return_value=42.0), \
                patch.object(PreviewResolver, "_resolve_ytdlp") as ytdlp:
            cls.return_value.resolve.return_value = source
            result = resolver._resolve()
        ytdlp.assert_not_called()
        self.assertEqual(result.inputs[0].url, "https://cdn.example/clip.mp4?t=1")
        self.assertEqual(result.inputs[0].headers, {"Referer": "https://host.example/"})
        self.assertEqual(result.duration_s, 42.0)
        self.assertEqual(result.title, "Clip")
