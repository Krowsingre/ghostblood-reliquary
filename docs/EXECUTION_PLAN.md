# Pass 3 - v1.2.1 Alpha

## Scope

Pass 3 consolidates source-to-download decisions into `ghostblood/execution_plan.py`. It does not implement Pass 4 isolated staging.

## Canonical flow

1. `SourceResolver` returns normalized per-item media descriptors and capability evidence.
2. `queue_items_from_source()` expands every descriptor into exactly one `QueueItem`.
3. After mode, quality, destination, and optional naming are known, `build_execution_plan()` combines one queue item with the output contract.
4. `DownloadRequest` carries that immutable plan into `DownloadWorker`.
5. If a source becomes stale, the worker re-resolves the original source, reselects the same item, and rebuilds the plan under the original mode and quality contract.
6. Pass 1 stream verification still determines whether the finished output may be reported as successful.

## Gallery behavior

`gallery-dl` discovers the collection and its media records. A gallery result with multiple files becomes multiple queue items. Each item keeps the original source URL for durable refresh/history, a stable logical `item_key`, the current direct/resolved media URL, the gallery-dl source URL that actually owns execution, and the current 1-based prepared-file index.

A direct media URL does not automatically transfer executor authority to yt-dlp. gallery-dl remains the executor for gallery-dl-owned items by default. Exact per-item execution is constrained with gallery-dl's `--range` option against the handler-owned source URL, so one queue item cannot silently become the entire collection. A different executor is allowed only when the normalized descriptor explicitly marks the target independently executable and identifies that executor.

Pass 33 identity rules remain in force. Extractor-provided media/file IDs are preferred over direct URL identity, and the direct URL is replaceable transient state. On refresh, Ghostblood first reselects exactly one item by stable `item_key`, then rebuilds its current handler index. The index is not persisted because collection ordering can change. Signed direct URLs, handler ranges, and request headers are not stored in history.

## Centralized decisions

The plan owns the requested output contract, handler/profile, exact transfer target, destination, headers/cookie file, live state, yt-dlp selector, quality sort policy, processing steps, available-format evidence, and naming overrides. yt-dlp execution consumes the selector, sort, and processing fields from this plan rather than recalculating them independently.

Quality remains a preference. The plan does not claim that a requested resolution or bitrate exists. Unknown capability remains an explicit conditional attempt only after the existing Pass 2 consent gate, and the final Pass 1 verification still fails closed if the produced media does not satisfy Audio or Video.

## Deferred to Pass 4

Per-item isolated staging is not part of this pass. The downloader still reconciles final output using the existing destination snapshot and candidate ranking, and a rejected output can remain in the destination. Pass 4 is still responsible for a private workspace per item, exact processing-output tracking, verification before publication, and precise cleanup.

## Validation

Source-level validation passed. The test suite available in the current non-Windows environment passed 178 tests with 3 skipped after Pass 3 integration. Targeted execution-plan, resolver, queue, worker, and refresh tests passed. Native Windows GUI execution, packaged runtime downloads, remote-site acceptance downloads, manual playback, and real live-recording validation were not performed in this environment.

# Pass 4 staging and publication addendum

Pass 4 keeps the Pass 3 plan unchanged and changes where execution is allowed to write. A normal worker derives Ghostblood's application-data root from the ProfileStore and creates one `.media-item-*` workspace under `temporary`. Handler output, fragments, intermediate streams, merge results, and extracted media are confined to that workspace.

Final-output reconciliation no longer scans the user destination or ranks files against a pre-download snapshot. An exact downloader final-path report is used when available. A compatibility scan is limited to the current private workspace and succeeds only if exactly one plausible media file exists. Multiple plausible outputs are an error rather than a guessing problem.

The selected staged output is verified with the existing output contract before publication. Publication preserves its relative staged path below the requested destination and chooses a unique filename rather than overwriting an existing file. Same-filesystem publication uses a move; cross-filesystem publication copies to a temporary sibling and atomically replaces that temporary path into the final name before removing the staged source.

Cancellation and rejected-output cleanup operate only on the staging workspace. Completed history therefore receives only the final published path. Native Windows GUI, real remote-site, and live-recording acceptance remain validation work; Pass 5 still owns final UI/history integration and complete pipeline coverage.
