from __future__ import annotations
import ast
import importlib
import json
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
from pathlib import Path
from ghostblood.download_queue import QueueItem, QueueRun
PROJECT_ROOT = Path(__file__).resolve().parents[1]

class DownloadQueueTests(unittest.TestCase):

    def test_item_quality_is_optional_and_validated(self) -> None:
        self.assertEqual(QueueItem(url='https://example.test/a').quality, '')
        self.assertEqual(QueueItem(url='https://example.test/a', quality='Low').quality, 'Low')
        self.assertEqual(QueueItem(url='https://example.test/a', quality='Bogus').quality, '')
        self.assertEqual(
            QueueItem(url='https://example.test/a', quality='High').to_display_dict()['quality'],
            'High',
        )

    def test_item_destination_overrides_the_queue_destination(self) -> None:
        from pathlib import Path
        from ghostblood.download_queue import QueueRun

        plain = QueueItem(url='https://example.test/a')
        own = QueueItem(url='https://example.test/b', destination=' /other/place ')
        self.assertEqual(own.destination, '/other/place')
        run = QueueRun(items=[plain, own], destination=Path('/base'), name='q',
                       quality='High', media_mode='video')
        self.assertEqual(run.destination_for(plain), Path('/base'))
        self.assertEqual(run.destination_for(own), Path('/other/place'))

    def test_single_download_is_a_one_item_queue(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            destination = Path(temp_name)
            item = QueueItem(url='https://example.test/media', title='Media')
            run = QueueRun(items=[item], destination=destination, name='Download Queue', quality='Highest', media_mode='video')
            self.assertEqual(run.total, 1)
            self.assertIs(run.current, item)
            self.assertEqual(run.destination_for(item), destination)
            self.assertEqual(run.overall_percent(50), 50.0)
            run.mark_current('completed')
            run.advance()
            self.assertTrue(run.finished)
            self.assertEqual(run.counts, {'completed': 1, 'failed': 0, 'cancelled': 0})

    def test_grouped_items_and_single_items_share_one_queue(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            destination = Path(temp_name)
            items = [QueueItem(url='https://example.test/group/1', title='One', source_url='https://example.test/group', source_title='Group', folder_name='Group'), QueueItem(url='https://example.test/group/2', title='Two', source_url='https://example.test/group', source_title='Group', folder_name='Group'), QueueItem(url='https://example.test/single', title='Single')]
            run = QueueRun(items=items, destination=destination, name='Download Queue', quality='High', media_mode='audio')
            self.assertEqual(run.destination_for(items[0]), destination / 'Group')
            self.assertEqual(run.destination_for(items[2]), destination)
            self.assertAlmostEqual(run.overall_percent(50), 100 / 6)
            run.mark_current('completed')
            run.advance()
            self.assertAlmostEqual(run.overall_percent(50), 50.0)

    def test_cancelling_marks_only_unstarted_items(self) -> None:
        items = [QueueItem(url='https://example.test/1', status='completed'), QueueItem(url='https://example.test/2', status='checking'), QueueItem(url='https://example.test/3', status='waiting')]
        run = QueueRun(items=items, destination=Path('downloads'), name='Download Queue', quality='Highest', media_mode='video', index=1, counts={'completed': 1, 'failed': 0, 'cancelled': 0})
        cancelled = run.cancel_remaining()
        self.assertEqual([index for index, _item in cancelled], [1, 2])
        self.assertEqual([item.status for item in items], ['completed', 'cancelled', 'cancelled'])
        self.assertEqual(run.counts, {'completed': 1, 'failed': 0, 'cancelled': 2})
        self.assertTrue(run.finished)

    def test_only_one_download_queue_architecture_remains(self) -> None:
        pages = (PROJECT_ROOT / 'ghostblood' / 'pages.py').read_text(encoding='utf-8')
        window = (PROJECT_ROOT / 'ghostblood' / 'window.py').read_text(encoding='utf-8')
        controller = (PROJECT_ROOT / 'ghostblood' / 'download_controller.py').read_text(encoding='utf-8')
        downloader = (PROJECT_ROOT / 'ghostblood' / 'downloader.py').read_text(encoding='utf-8')
        forbidden = ('BATCH_DOWNLOADS_ENABLED', 'BatchQueueRow', 'batch_url_bar', 'batch_list', 'playlist_url_bar', 'playlist_list', 'PlaylistInspector', 'PlaylistInspectionResult', 'collection_mode', 'collection_items', '_start_solo_download', '_start_batch_download', '_start_or_inspect_playlist', '_begin_collection')
        production = pages + window + controller + downloader
        for name in forbidden:
            self.assertNotIn(name, production)
        self.assertNotIn('class DownloadQueueRow', pages)
        self.assertNotIn('class RecessedMessageBoard', pages)
        self.assertNotIn('DownloadQueueTab', pages)
        self.assertIn('class SourceInspector', downloader)
        self.assertIn('self.queue_run = QueueRun(', controller)
        self.assertIn('def _start_next_queue_item', controller)
        self.assertIn('def _queue_item_source_type', controller)
        self.assertIn('item.source_type', controller)
        self.assertIn('source_type=self._queue_item_source_type(item)', controller)

    def test_source_inspector_uses_one_source_neutral_result(self) -> None:
        qtcore = types.ModuleType('PySide6.QtCore')

        class DummySignal:

            def __init__(self, *_args) -> None:
                pass

            def __get__(self, _instance, _owner):
                return self

            def emit(self, *_args) -> None:
                pass

            def connect(self, *_args) -> None:
                pass

        class DummyThread:

            def __init__(self, _parent=None) -> None:
                pass
        qtcore.QThread = DummyThread
        qtcore.Signal = DummySignal
        pyside = types.ModuleType('PySide6')
        pyside.QtCore = qtcore
        with patch.dict(sys.modules, {'PySide6': pyside, 'PySide6.QtCore': qtcore}):
            downloader = importlib.import_module('ghostblood.downloader')
            profiles = importlib.import_module('ghostblood.profiles')

            class Store:

                def load(self):
                    return [profiles.DownloadProfile('yt-dlp', 'yt-dlp', 'yt-dlp'), profiles.DownloadProfile('gallery-dl', 'gallery-dl', 'gallery-dl')]
            inspector = downloader.SourceInspector(Store(), 'https://example.test/group', 'video')
            payload = {'title': 'Example Group', 'entries': [{'webpage_url': 'https://example.test/1', 'title': 'One'}, {'webpage_url': 'https://example.test/2', 'title': 'Two'}]}
            inspector._run_capture = lambda _args: (0, json.dumps(payload))
            inspector._run_capture_split = lambda _args: (0, json.dumps(payload), "")
            with patch.object(downloader, 'sandbox_which', side_effect=lambda name: name):
                result = inspector._inspect()
            self.assertTrue(result.success)
            self.assertTrue(result.is_grouped)
            self.assertEqual(result.source_title, 'Example Group')
            self.assertEqual([entry['title'] for entry in result.entries], ['One', 'Two'])
            self.assertEqual(result.profile_name, 'yt-dlp')
            self.assertEqual(result.resolution_state, 'downloadable')
            self.assertEqual(result.resolver_method, 'yt-dlp')

    def test_queue_item_preserves_resolver_choice(self) -> None:
        item = QueueItem(
            url='https://example.test/media',
            resolver_profile_id='yt-dlp',
            resolver_profile_name='yt-dlp',
            resolution_state='downloadable',
            resolved_url='https://cdn.example.test/master.m3u8?token=temporary',
            resolver_method='hls',
            request_headers=(('Referer', 'https://example.test/media'),),
            cookie_file='site-sessions/cookies.txt',
            temporary_source=True,
        )
        payload = item.to_display_dict()
        self.assertEqual(payload['resolver_profile_id'], 'yt-dlp')
        self.assertEqual(payload['resolver_profile_name'], 'yt-dlp')
        self.assertEqual(payload['resolution_state'], 'downloadable')
        self.assertEqual(payload['resolved_url'], item.resolved_url)
        self.assertEqual(payload['resolver_method'], 'hls')
        self.assertEqual(payload['request_headers'], item.request_headers)
        self.assertEqual(payload['cookie_file'], item.cookie_file)
        self.assertTrue(payload['temporary_source'])

    def test_production_python_parses(self) -> None:
        for path in sorted((PROJECT_ROOT / 'ghostblood').glob('*.py')):
            ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
if __name__ == '__main__':
    unittest.main()
