# Pass 2 — v1.2.1 Alpha

All SourceResolver success paths now converge on normalization. Resolver-specific code gathers evidence; media_capabilities.py interprets stream inventories and codec metadata. Missing codec fields remain unknown. Separate audio/video format alternatives are combined only within one media item. Collections retain each item's capability, preventing a video-bearing sibling from authorizing an audio-only item as Video.

Unknown direct media is probed with ffprobe; unresolved page metadata is inspected through yt-dlp without flat-playlist mode. Existing capture timeouts bound the subprocess and cancellation is checked between items and after probing. Direct probes include request headers and applicable session cookies. Filenames and MIME values are retained as hints and do not establish capabilities. Probe failures remain explicit unknown states. DRM/authentication resolution behavior is preserved; no protection bypass was added.

The GUI stops known mode mismatches before quality/folder setup. Unknown requested capability requires an explicit Yes to attempt downloading; No is the default. Normal downloads, cached queues and both redownload paths use this gate. Worker calls and refreshed sources independently reject known mismatches. Non-GUI unknown sources remain conditional attempts subject to mandatory final verification.

Prepared-queue storage now preserves full records instead of stripping resolution metadata. This small prerequisite was brought forward from Pass 3 so capability state survives cached retries. Broader queue and execution-plan consolidation remains deferred. Multi-file gallery descriptors are normalized individually, but the existing gallery execution still uses one queue item and representative output until Pass 3.

Final verification additionally rejects standalone still-image containers as Video and consistently excludes attached artwork. This is stream inspection, not a full-file decoding guarantee. Pass 1's quality-preference and source-dependent-container policies remain unchanged. No silent mode switching is performed.

Tests cover resolver routes, mixed collections, missing evidence, failed/cancelled probes, headers, real ffprobe inspection of locally served audio, worker guards and refresh, UI choice behavior, redownload blocking and prepared-cache preservation. No remote-site download or manual playback validation was performed.

Validation: full suite 203 tests, 202 passed and 1 skipped. Focused resolver/worker suite after format-description refinements: 36 passed. Source validation passed.
