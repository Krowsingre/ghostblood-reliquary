from __future__ import annotations
import json
import tempfile
import unittest
from unittest import mock
from pathlib import Path
from ghostblood.profiles import PROFILE_SCHEMA_VERSION, SUPPORTED_HANDLERS, ProfileStore, default_profiles
from ghostblood.runtime_tools import (
    configure_sandbox_runtime,
    recover_interrupted_runtime,
    sandbox_profile_executable,
    sandbox_which,
)
from ghostblood.update_transaction import publish_last_known_good
PROJECT_ROOT = Path(__file__).resolve().parents[1]

class HandlerRoutingTests(unittest.TestCase):

    def test_only_real_download_handlers_are_configured(self) -> None:
        self.assertEqual(SUPPORTED_HANDLERS, ('yt-dlp', 'gallery-dl'))
        profiles = default_profiles()
        self.assertEqual([profile.id for profile in profiles], list(SUPPORTED_HANDLERS))
        self.assertEqual([profile.handler for profile in profiles], list(SUPPORTED_HANDLERS))
        self.assertTrue(all((profile.id == profile.name == profile.handler for profile in profiles)))


    def test_fresh_profile_store_stays_empty_until_setup_installs_profiles(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            path = Path(temp_name) / "profiles.json"
            store = ProfileStore(path)
            self.assertEqual(store.load(), [])
            self.assertFalse(store.has_profiles())
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["schema_version"], PROFILE_SCHEMA_VERSION)
            self.assertEqual(saved["profiles"], [])

    def test_sandbox_lookup_never_falls_back_to_system_path(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            root = Path(temp_name)
            app_data = root / "app-data"
            fake_path = root / "system-bin"
            fake_path.mkdir()
            executable = fake_path / "yt-dlp"
            executable.write_text("not a Ghostblood profile", encoding="utf-8")
            configure_sandbox_runtime(app_data)
            with mock.patch.dict("os.environ", {"PATH": str(fake_path)}, clear=False):
                self.assertIsNone(sandbox_which("yt-dlp"))

    def test_obsolete_handler_update_storage_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            app_data = Path(temp_name) / "app-data"
            obsolete = app_data / "handler-updates" / "yt-dlp"
            obsolete.mkdir(parents=True)
            suffix = ".exe" if __import__("os").name == "nt" else ""
            (obsolete / f"yt-dlp{suffix}").write_bytes(b"old-runtime")
            (obsolete / "metadata.json").write_text(
                json.dumps({"channel": "nightly", "release_tag": "old"}),
                encoding="utf-8",
            )

            configure_sandbox_runtime(app_data)

            current = sandbox_profile_executable(app_data, "yt-dlp")
            self.assertFalse(current.exists())
            self.assertFalse((current.parent / "metadata.json").exists())
            self.assertEqual((obsolete / f"yt-dlp{suffix}").read_bytes(), b"old-runtime")


    def test_interrupted_profile_activation_restores_verified_previous_copy(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            app_data = Path(temp_name) / "app-data"
            final = sandbox_profile_executable(app_data, "yt-dlp")
            final.parent.mkdir(parents=True, exist_ok=True)
            previous = final.with_name(f"{final.stem}.previous{final.suffix}")
            final.write_bytes(b"broken-current")
            previous.write_bytes(b"known-good")

            def version_result(path: Path, *_args, **_kwargs) -> bool:
                return Path(path).read_bytes() == b"known-good"

            with mock.patch("ghostblood.runtime_tools._program_compatible", side_effect=version_result):
                recovered = recover_interrupted_runtime(app_data)
            self.assertIn(final, recovered)
            self.assertEqual(final.read_bytes(), b"known-good")
            self.assertFalse(previous.exists())


    def test_corrupt_profile_recovers_from_verified_last_known_good_copy(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            app_data = Path(temp_name) / "app-data"
            final = sandbox_profile_executable(app_data, "yt-dlp")
            final.parent.mkdir(parents=True, exist_ok=True)
            final.write_bytes(b"known-good")
            publish_last_known_good(app_data, (final,), label="test-known-good")
            final.write_bytes(b"broken-current")

            def version_result(path: Path, *_args, **_kwargs) -> bool:
                return Path(path).read_bytes() == b"known-good"

            with mock.patch("ghostblood.runtime_tools._program_compatible", side_effect=version_result):
                recovered = recover_interrupted_runtime(app_data)
            self.assertIn(final, recovered)
            self.assertEqual(final.read_bytes(), b"known-good")

    def test_obsolete_profile_schema_is_not_inferred_or_migrated(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            path = Path(temp_name) / "profiles.json"
            path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "initialized": True,
                        "profiles": [
                            {
                                "id": "legacy-gallery",
                                "name": "Legacy Gallery",
                                "handler": "legacy",
                                "required_programs": ["gallery-dl", "ffmpeg", "ffprobe"],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            profiles = ProfileStore(path).load()
            self.assertEqual(profiles, [])
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["schema_version"], PROFILE_SCHEMA_VERSION)
            self.assertEqual(saved["profiles"], [])

    def test_handler_routing_is_source_neutral(self) -> None:
        downloader = (PROJECT_ROOT / 'ghostblood' / 'downloader.py').read_text(encoding='utf-8')
        profiles = (PROJECT_ROOT / 'ghostblood' / 'profiles.py').read_text(encoding='utf-8')
        resolver = (PROJECT_ROOT / 'ghostblood' / 'source_resolver.py').read_text(encoding='utf-8')
        preview = (PROJECT_ROOT / 'ghostblood' / 'preview_stream.py').read_text(encoding='utf-8')
        production = downloader + profiles + resolver + preview
        self.assertNotIn('pattern_matches', production)
        self.assertNotIn('url_pattern', profiles)
        self.assertNotIn('handler == "custom"', production)
        self.assertNotIn('bunkr.com', production.lower())
        self.assertNotIn('facebook.com', production.lower())
        self.assertIn('class SourceResolver', resolver)
        self.assertIn('RESOLUTION_METHODS', resolver)
        self.assertIn('SourceResolver(', downloader)
        self.assertIn('_download_target_url', downloader)
        self.assertIn('--add-headers', downloader)
        self.assertIn('SiteSessionStore', resolver)
        self.assertIn('SourceResolver(', preview)
        self.assertIn('resolver.resolve(profiles, self.url, self.mode)', preview)
        self.assertIn('session_store=self.session_store', preview)
        self.assertNotIn('for profile in self.profile_store.load()', preview)

    def test_resolver_has_normalized_states_and_future_strategy_contract(self) -> None:
        from ghostblood.source_resolver import RESOLUTION_METHODS, ResolutionState, classify_resolution_failure

        self.assertEqual(
            RESOLUTION_METHODS,
            ('yt-dlp', 'gallery-dl', 'direct-media', 'hls', 'dash', 'embedded-media'),
        )
        self.assertEqual(
            classify_resolution_failure('ERROR: login required to view this content'),
            ResolutionState.AUTHENTICATION_REQUIRED,
        )
        self.assertEqual(
            classify_resolution_failure('ERROR: This video is DRM protected'),
            ResolutionState.DRM_PROTECTED,
        )
        self.assertEqual(
            classify_resolution_failure('ERROR: Unsupported URL'),
            ResolutionState.UNSUPPORTED,
        )
if __name__ == '__main__':
    unittest.main()
