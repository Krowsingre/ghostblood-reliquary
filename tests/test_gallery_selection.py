from __future__ import annotations

import json
import unittest

from ghostblood.source_resolver import _gallery_item_records, _gallery_metadata_records


def gallery_output(*messages: list) -> str:
    """Shape of ``gallery-dl -j`` output: directory message, then file messages."""
    return json.dumps([[2, {"category": "example"}], *messages])


class GalleryPositionTests(unittest.TestCase):
    def test_position_counts_every_file_record_not_only_http_urls(self) -> None:
        output = gallery_output(
            [3, "ytdl:https://video.example/watch/1", {"id": 1}],
            [3, "https://cdn.example/a.jpg", {"id": 2}],
            [3, "text:a caption that gallery-dl treats as a file", {"id": 3}],
            [3, "https://cdn.example/b.mp4", {"id": 4}],
        )
        records = _gallery_metadata_records(output)
        # gallery-dl's --range counts all four file records, so the two direct
        # URLs sit at positions 2 and 4, not 1 and 2.
        self.assertEqual([record["id"] for record in records], [2, 4])
        self.assertEqual([record["_gallery_position"] for record in records], [2, 4])

    def test_plain_gallery_keeps_simple_positions(self) -> None:
        output = gallery_output(
            [3, "https://cdn.example/1.mp4", {"id": 1}],
            [3, "https://cdn.example/2.mp4", {"id": 2}],
        )
        records = _gallery_metadata_records(output)
        self.assertEqual([record["_gallery_position"] for record in records], [1, 2])

    def test_directory_and_queue_messages_are_not_counted(self) -> None:
        output = json.dumps(
            [
                [2, {"category": "example"}],
                [6, "https://child.example/gallery", {"id": 0}],
                [3, "https://cdn.example/1.mp4", {"id": 1}],
                [2, {"category": "example", "page": 2}],
                [3, "https://cdn.example/2.mp4", {"id": 2}],
            ]
        )
        self.assertEqual(len(_gallery_item_records(output)), 2)
        self.assertEqual(
            [record["_gallery_position"] for record in _gallery_metadata_records(output)],
            [1, 2],
        )


if __name__ == "__main__":
    unittest.main()
