from __future__ import annotations
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from ghostblood.audio_extraction import AUDIO_EXTRACTION_PROGRAMS, audio_extension_for_codec, extract_audio
PROJECT_ROOT = Path(__file__).resolve().parents[1]

class AudioExtractionTests(unittest.TestCase):

    def test_codec_mapping_is_centralized(self) -> None:
        self.assertEqual(AUDIO_EXTRACTION_PROGRAMS, ('ffmpeg', 'ffprobe'))
        self.assertEqual(audio_extension_for_codec('aac'), 'm4a')
        self.assertEqual(audio_extension_for_codec('opus'), 'opus')
        self.assertEqual(audio_extension_for_codec('pcm_s16le'), 'wav')
        self.assertEqual(audio_extension_for_codec('unknown'), 'mka')

    def test_shared_extractor_probes_and_extracts_once(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            root = Path(temp_name)
            source = root / 'source.mp4'
            source.write_bytes(b'source')
            destination = root / 'output'
            commands: list[list[str]] = []
            progress: list[tuple[str, float | None, str]] = []

            def run_process(args: list[str]) -> tuple[int, list[str]]:
                commands.append(args)
                if args[0] == 'ffprobe-path':
                    return (0, ['aac'])
                Path(args[-1]).write_bytes(b'audio')
                return (0, [])
            result = extract_audio(source, destination, run_process=run_process, is_cancelled=lambda: False, progress_callback=lambda stage, percent, filename: progress.append((stage, percent, filename)), tool_lookup=lambda name: f'{name}-path')
            self.assertTrue(result.success)
            self.assertEqual(len(commands), 2)
            self.assertEqual(commands[0].count('stream=codec_name'), 1)
            self.assertEqual(commands[1][commands[1].index('-c:a') + 1], 'copy')
            self.assertEqual(Path(result.output_path).suffix, '.m4a')
            self.assertEqual(progress[0][0], 'Extracting audio')
            self.assertEqual(progress[-1], ('Finalizing', 100.0, Path(result.output_path).name))

    def test_cancelled_extraction_removes_partial_output(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            root = Path(temp_name)
            source = root / 'source.mp4'
            source.write_bytes(b'source')
            destination = root / 'output'
            calls = 0
            cancelled = False

            def run_process(args: list[str]) -> tuple[int, list[str]]:
                nonlocal calls, cancelled
                calls += 1
                if calls == 1:
                    return (0, ['aac'])
                Path(args[-1]).write_bytes(b'partial')
                cancelled = True
                return (130, [])
            result = extract_audio(source, destination, run_process=run_process, is_cancelled=lambda: cancelled, progress_callback=lambda *_args: None, tool_lookup=lambda name: name)
            self.assertTrue(result.cancelled)
            self.assertFalse(any(destination.glob('*')))

    def test_downloader_routes_gallery_audio_through_shared_service_without_direct_bypass(self) -> None:
        downloader = (PROJECT_ROOT / 'ghostblood' / 'downloader.py').read_text(encoding='utf-8')
        extraction = (PROJECT_ROOT / 'ghostblood' / 'audio_extraction.py').read_text(encoding='utf-8')
        self.assertEqual(downloader.count('return self._extract_downloaded_audio('), 1)
        self.assertEqual(downloader.count('def _extract_downloaded_audio('), 1)
        self.assertNotIn('stream=codec_name', downloader)
        self.assertNotIn('_extract_gallery_dl_audio', downloader)
        self.assertNotIn('_download_gallery_dl_accelerated', downloader)
        self.assertNotIn('SegmentedDownloader', downloader)
        self.assertEqual(extraction.count('stream=codec_name'), 1)
        self.assertEqual(extraction.count('"-c:a"'), 1)

    def test_real_ffmpeg_stream_copy_when_tools_are_available(self) -> None:
        if shutil.which('ffmpeg') is None or shutil.which('ffprobe') is None:
            self.skipTest('FFmpeg tools are unavailable')
        with tempfile.TemporaryDirectory() as temp_name:
            root = Path(temp_name)
            source = root / 'source.m4a'
            destination = root / 'output'
            subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=0.15', '-c:a', 'aac', str(source)], check=True)

            def run_process(args: list[str]) -> tuple[int, list[str]]:
                completed = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace', check=False)
                return (completed.returncode, completed.stdout.splitlines())
            result = extract_audio(
                source,
                destination,
                run_process=run_process,
                is_cancelled=lambda: False,
                progress_callback=lambda *_args: None,
                tool_lookup=shutil.which,
            )
            self.assertTrue(result.success, result.error)
            output = Path(result.output_path)
            self.assertTrue(output.is_file())
            self.assertGreater(output.stat().st_size, 0)
if __name__ == '__main__':
    unittest.main()
