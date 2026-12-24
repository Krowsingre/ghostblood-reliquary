from __future__ import annotations

import base64
import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

from ghostblood import app_update
from ghostblood.app_update import UpdateError, UpdateManifest


def _keys() -> tuple[str, str]:
    key = Ed25519PrivateKey.generate()
    private = base64.b64encode(key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())).decode()
    public = base64.b64encode(key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
    return private, public


def _zip(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


class _Response:
    def __init__(self, data: bytes) -> None:
        self._data = io.BytesIO(data)

    def read(self, size: int = -1) -> bytes:
        return self._data.read(size)

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        return None


def _opener(pages: dict[str, bytes]):
    def open_url(url: str, _timeout: float):
        return _Response(pages[url])

    return open_url


class AppUpdateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.private, self.public = _keys()
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _manifest(self, package: bytes, version: str = "1.2.12-alpha", url: str | None = None) -> UpdateManifest:
        url = url or f"{app_update.DOWNLOAD_PREFIX}v{version}/Ghostblood.zip"
        digest = hashlib.sha256(package).hexdigest()
        signature = app_update.sign_message(
            self.private, app_update.signed_message(version, url, len(package), digest)
        )
        return UpdateManifest(version, url, len(package), digest, signature)

    def test_versions_compare_with_prereleases_before_finals(self) -> None:
        self.assertTrue(app_update.is_newer("1.2.12-alpha", "1.2.11-alpha"))
        self.assertTrue(app_update.is_newer("1.2.11-beta", "1.2.11-alpha"))
        self.assertTrue(app_update.is_newer("1.2.11", "1.2.11-alpha"))
        self.assertTrue(app_update.is_newer("v1.3.0", "1.2.99"))
        self.assertFalse(app_update.is_newer("1.2.11-alpha", "1.2.11-alpha"))
        self.assertFalse(app_update.is_newer("1.2.10", "1.2.11-alpha"))
        self.assertFalse(app_update.is_newer("not a version", "1.2.11-alpha"))

    def test_manifest_must_be_signed_by_the_release_key(self) -> None:
        manifest = self._manifest(b"package")
        self.assertTrue(app_update.verify_manifest(manifest, self.public))
        _other_private, other_public = _keys()
        self.assertFalse(app_update.verify_manifest(manifest, other_public))
        tampered = UpdateManifest(manifest.version, manifest.url, manifest.size + 1, manifest.sha256, manifest.signature)
        self.assertFalse(app_update.verify_manifest(tampered, self.public))
        # A build without a key never trusts any manifest.
        self.assertFalse(app_update.verify_manifest(manifest, ""))

    def test_manifest_parsing_refuses_other_hosts_and_bad_fields(self) -> None:
        manifest = self._manifest(b"package")
        raw = {
            "version": manifest.version,
            "platforms": {"windows-x86_64": {
                "url": manifest.url, "size": manifest.size,
                "sha256": manifest.sha256, "signature": manifest.signature,
            }},
        }
        self.assertEqual(app_update.parse_manifest(json.dumps(raw).encode()), manifest)
        for field, value in (
            ("url", "https://example.com/Ghostblood.zip"),
            ("size", 0),
            ("sha256", "abc"),
            ("signature", ""),
        ):
            bad = json.loads(json.dumps(raw))
            bad["platforms"]["windows-x86_64"][field] = value
            with self.assertRaises(UpdateError):
                app_update.parse_manifest(json.dumps(bad).encode())
        with self.assertRaises(UpdateError):
            app_update.parse_manifest(b"not json")

    def test_download_keeps_only_a_package_that_matches_its_hash(self) -> None:
        package = b"x" * 5000
        manifest = self._manifest(package)
        target = self.root / "pkg.zip"
        app_update.download_package(manifest, target, opener=_opener({manifest.url: package}))
        self.assertEqual(target.read_bytes(), package)

        target.unlink()
        with self.assertRaises(UpdateError):
            app_update.download_package(manifest, target, opener=_opener({manifest.url: b"y" * 5000}))
        with self.assertRaises(UpdateError):
            app_update.download_package(manifest, target, opener=_opener({manifest.url: package + b"extra"}))
        with self.assertRaises(UpdateError):
            app_update.download_package(manifest, target, opener=_opener({manifest.url: package[:10]}))
        self.assertFalse(target.exists())
        self.assertEqual(list(self.root.glob("*.part")), [])

    def test_extract_refuses_paths_outside_the_folder(self) -> None:
        bad = self.root / "bad.zip"
        bad.write_bytes(_zip({"../evil.txt": b"x", app_update.EXECUTABLE_NAME: b"exe"}))
        with self.assertRaises(UpdateError):
            app_update.extract_package(bad, self.root / "out")
        good = self.root / "good.zip"
        good.write_bytes(_zip({f"Ghostblood Reliquary/{app_update.EXECUTABLE_NAME}": b"exe", "Ghostblood Reliquary/data/a": b"a"}))
        folder = app_update.extract_package(good, self.root / "out2")
        self.assertTrue((folder / app_update.EXECUTABLE_NAME).is_file())
        missing = self.root / "missing.zip"
        missing.write_bytes(_zip({"readme.txt": b"x"}))
        with self.assertRaises(UpdateError):
            app_update.extract_package(missing, self.root / "out3")
        with self.assertRaises(UpdateError):
            app_update.extract_package(good, self.root / "out4", cancelled=lambda: True)

    def test_stage_then_find_a_verified_newer_update(self) -> None:
        install = self.root / "Ghostblood Reliquary"
        install.mkdir()
        (install / app_update.EXECUTABLE_NAME).write_bytes(b"old")
        app_data = self.root / "appdata"
        package = _zip({app_update.EXECUTABLE_NAME: b"new", "data/x": b"x"})
        manifest = self._manifest(package)
        staging = app_update.stage_update(
            app_data, install, manifest, opener=_opener({manifest.url: package}), key_b64=self.public
        )
        self.assertEqual(staging, app_update.staged_app_dir(install))
        self.assertEqual((staging / app_update.EXECUTABLE_NAME).read_bytes(), b"new")

        found = app_update.find_staged_update(app_data, install, "1.2.11-alpha", self.public)
        self.assertIsNotNone(found)
        self.assertEqual(found.version, "1.2.12-alpha")
        # Not newer, wrong key, or a changed package: nothing is applied.
        self.assertIsNone(app_update.find_staged_update(app_data, install, "1.2.12-alpha", self.public))
        self.assertIsNone(app_update.find_staged_update(app_data, install, "1.2.11-alpha", _keys()[1]))
        (app_update.updates_root(app_data) / "Ghostblood-1.2.12-alpha.zip").write_bytes(b"changed")
        self.assertIsNone(app_update.find_staged_update(app_data, install, "1.2.11-alpha", self.public))

    def test_unsigned_manifest_is_never_staged(self) -> None:
        install = self.root / "Ghostblood Reliquary"
        install.mkdir()
        package = _zip({app_update.EXECUTABLE_NAME: b"new"})
        manifest = self._manifest(package)
        with self.assertRaises(UpdateError):
            app_update.stage_update(
                self.root / "appdata", install, manifest,
                opener=_opener({manifest.url: package}), key_b64=_keys()[1],
            )
        self.assertFalse(app_update.staged_app_dir(install).exists())

    def test_helper_waits_swaps_with_rollback_and_restarts(self) -> None:
        install = Path(r"C:\Apps\Ghostblood Reliquary")
        script = app_update.helper_script(
            install, app_update.staged_app_dir(install), app_update.previous_app_dir(install),
            Path(r"C:\Data\updates\staged.json"), 4242,
        )
        self.assertIn('tasklist /FI "PID eq 4242"', script)
        self.assertIn(f'move "{install}" "{app_update.previous_app_dir(install)}"', script)
        self.assertIn(f'move "{app_update.previous_app_dir(install)}" "{install}"', script)
        self.assertIn(f'start "" "{install / app_update.EXECUTABLE_NAME}"', script)

    def test_source_runs_never_update_themselves(self) -> None:
        self.assertIsNone(app_update.install_dir())
        self.assertEqual(app_update.check_and_stage(self.root), "")
        self.assertIsNone(app_update.apply_staged_update(self.root))
        self.assertEqual(app_update.public_key(), "")


if __name__ == "__main__":
    unittest.main()
