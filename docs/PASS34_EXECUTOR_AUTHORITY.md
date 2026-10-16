# Pass 34: executor authority recovery

Pass 34 restores the approved separation between source resolution, media identity, and execution authority.

## Canonical rule

A resolver may expose a direct media URL without transferring ownership of that item to another downloader. For gallery-dl results, Ghostblood now treats gallery-dl as the execution authority by default. The direct URL remains transient resolver state and is useful for capability inspection and identity evidence, but it is not automatically promoted to a yt-dlp execution target.

A gallery-origin item may use another executor only when the normalized descriptor explicitly identifies that executor and marks the direct target as independently executable. Merely having a direct URL is not sufficient proof.

## Exact per-item gallery execution

The original Pass 3 gallery-to-yt-dlp handoff existed to guarantee that one queue item could not silently download an entire collection. Pass 34 preserves that safety without changing handler authority.

During gallery-dl resolution, each file record receives its 1-based `handler_item_index` in the extractor's prepared-file order. The queue item keeps its stable `item_key`, current transient `resolved_url`, handler-owned `handler_source_url`, and that current index.

The execution plan then runs gallery-dl against the handler source with:

```text
gallery-dl --range <current item index> <handler source URL>
```

If a source refresh changes collection ordering, Ghostblood first reselects the item by stable `item_key`, then rebuilds a fresh execution plan using that item's new index. The range is intentionally not stored in download history.

## Embedded sources

For a gallery-dl source discovered inside an embedded frame, Ghostblood keeps two different URLs:

- the original user URL, used for durable refresh and history identity;
- the handler source URL that gallery-dl actually recognized, used only for execution.

This prevents a later execution plan from incorrectly asking gallery-dl to process an outer page that it never recognized.

## Acceleration boundary

The former gallery-dl segmented-acceleration path was removed from `DownloadWorker`. That path resolved a direct URL with gallery-dl and then downloaded the direct URL outside gallery-dl, recreating the same handler-authority problem as the gallery-dl-to-yt-dlp handoff.

yt-dlp keeps its native concurrent-fragment behavior for compatible sources. gallery-dl-owned execution now remains inside gallery-dl unless the resolver explicitly proves and plans an independent executor.

## Media contract

Audio and Video validation remains independent of executor selection. A gallery-dl execution plan does not bypass source capability validation or final ffprobe verification. One queue item still maps to one selected logical media item, staging remains isolated, and publication still occurs only after the finished output satisfies the requested media contract.

## Scope

No Audiochan hostname, extractor name, `created_at`, `stream_url`, or other site-specific rule was added to Ghostblood production code. The blank Windows Explorer/function-bar issue is intentionally untouched in this media-workflow pass.
