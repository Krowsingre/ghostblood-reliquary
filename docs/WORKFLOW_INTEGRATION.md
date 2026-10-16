# Pass 5 - Workflow Integration

Pass 5 closes the five-pass media workflow redesign without changing the Pass 4 staging/publication boundary.

## Requested versus produced output

Every final media verification performs one ffprobe inspection. The same probe that enforces the OutputContract now returns a sanitized produced-media summary. The summary is intentionally path-free and request-context-free: it can contain media type, stream presence, codecs, container or extension, dimensions, channels/sample rate, duration, bitrate, and verified file size, but it does not contain staging paths, direct signed URLs, cookies, or headers.

History retains the existing mode/quality and output_contract fields for compatibility and adds explicit requested_output and produced_output objects. A failed contract check can therefore say, for example, that Video was requested while the staged output was actually Audio. A successful completion records output_verified together with the produced description.

## UI and queue integration

The compact Downloads history table continues to show one row per outcome. New verified completions are labeled Verified. Requested-versus-produced details are exposed as row detail tooltips, and recorded verification size is preferred over a live filesystem stat so the historical size remains useful if the output is later moved. Older history records without produced metadata remain readable.

Queue history now preserves the normalized item origin rather than rewriting all non-live items as queue. Pre-worker destination and execution-planning failures are written to failed history, and unstarted cancellations keep item title and resolver-profile context. Normal downloads, group items, gallery items, redownloads, and live captures still share the same queue/execution-plan machinery established in Pass 3.

## Progress and live stopping

DownloadWorker owns the completion-percentage contract. Any transfer, merge, extraction, finalization, verification, or publication stage is capped below 100 percent. The only 100 percent event is Completed, which occurs after stream verification and successful publication. This applies consistently to yt-dlp, gallery-dl compatibility paths, acceleration, extraction, and live finalization.

A live Stop request remains different from Cancel. If the active live downloader can finalize a nonempty recording, the file proceeds through reconciliation, verification, and publication. The successful result records live_stopped=true. Cancellation continues to remove the private staging workspace and does not publish an incomplete result.

## Validation

The available source suite discovers 191 tests: 188 pass and 3 PySide6-dependent modules are skipped in this environment. Pass 5 adds coverage for produced-media summaries, wrong-media evidence, requested-versus-produced history, graceful live-stop history, global pre-completion progress clamping, queue-origin preservation, and real ffmpeg/ffprobe produced-audio history. Source validation passes.

This is not the native Windows validation pass. Packaged-tool website downloads, remote gallery behavior, manual playback, native folder actions, real cancellation, and real live-source stopping still require validation on Windows.
