# Pass 1 — v1.2.1 Alpha

The shared DownloadRequest exposes an immutable OutputContract derived from mode and quality. Every successful handler result passes final-path reconciliation and mandatory ffprobe JSON stream inspection. Only verified results emit Completed. The controller rejects unverified success independently of the optional filesystem validation preference.

Audio requires a known-codec audio stream with channels and no moving video. Attached cover art is permitted. Video requires a known-codec video stream with positive dimensions; audio is optional. Quality remains a preference and container remains source-dependent. No claim of full decoding, exact bitrate/resolution, or recording completeness is made.

Pass 4 now verifies the candidate inside an isolated item workspace. A verification failure does not publish the file and the temporary workspace is removed, so failed results no longer retain a stale staging output path. Missing ffprobe, failed probes, malformed metadata, and mismatched streams still fail closed. Cancellation removes only the private item workspace.

Version remains alpha. Passes 2–5 are not included. The prepared-queue cache issue remains scheduled for Pass 3.

Validation covers audio/video/cover-art combinations, invalid metadata and missing tools, worker completion gating, history contract persistence, generated audio and silent video with real ffmpeg/ffprobe, and the UI preference bypass guard. A pre-existing Qt close-method mock was bound to the window instance to work with the installed PySide version; application shortcut behavior is unchanged.

Validation result: full suite 191 tests, 190 passed and 1 skipped. Focused pipeline suite rerun after the final contract/test refinements: 12 passed. Source validation passed. Full packaged-tool website downloads and manual playback were not performed.
