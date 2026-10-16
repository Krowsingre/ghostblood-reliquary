# Pass 33 - Resolver identity recovery

Pass 33 is the first pass of the approved resolver/executor correction. It changes item identity only. Executor selection is intentionally deferred to Pass 34 so the Audiochan regression and the blank Windows Explorer issue remain isolated.

## Restored contract

Ghostblood now treats these as separate concepts:

1. `original_url` is the durable user/source URL used for refresh.
2. `item_key` is the durable logical identity of one media item.
3. `resolved_url` is the current retrieval target and may be replaced when the original source is resolved again.

A direct CDN URL is therefore no longer the primary identity of a gallery item merely because gallery-dl exposed it.

## Stable extractor identity

`ghostblood/media_identity.py` owns the shared identity rules. Gallery items prefer conservative extractor-provided identifiers such as top-level item IDs/hashes or IDs inside media/file containers. This supports nested file metadata such as `audioFile.id` without adding any website-specific rule. Arbitrary nested IDs such as tag/user IDs are not included because unrelated metadata edits must not change media identity.

If no stable extractor identity exists, Ghostblood keeps the previous normalized-direct-URL hash only as a fail-closed compatibility fallback. Recognized signing parameters are ignored, but a changed host/path still counts as a different item when the extractor gives Ghostblood no stronger identity.

New extractor/source identities are versioned with a `v2:` prefix. Old history records containing the earlier unversioned direct-URL hash can still match a refreshed direct URL when its stable URL portion remains the same; after a successful match, the refreshed queue item carries the new v2 identity.

Raw extractor metadata is used only while deriving identity and is not retained in normalized queue descriptors, avoiding a new metadata/privacy/storage surface.

## Resolver behavior

`SourceResolver.resolve()` derives a gallery item key after capability inspection while extractor metadata is still available. `queue_items_from_source()` uses that resolver-provided key and independently applies the same shared helper for synthetic/direct callers that bypass the normal resolver object.

`select_source_item()` matches the v2 logical identity on refresh. The current `resolved_url` may change completely while the logical item remains the same. A changed extractor item ID still fails closed instead of silently switching media.

## Executor audit, intentionally not changed in this pass

The automatic direct-gallery-to-yt-dlp rule remains in `build_execution_plan()` for Pass 33. The audit found the production conversion point in `ghostblood/execution_plan.py`: direct gallery items are assigned the yt-dlp profile, while explicit `handler_backed` gallery items retain gallery-dl. `preview_stream.py` also has resolver-method handler selection for preview, but it does not create the normal download execution plan.

Pass 34 will change executor selection under the approved universal resolver workflow. No Audiochan domain check, extractor-name exception, or website-specific handler override is present in Pass 33.

## Validation contract

Focused tests prove:

- known expiring URL query changes still preserve the legacy URL fallback identity;
- a nested extractor file ID survives a completely different CDN host/path on refresh;
- a changed extractor file ID fails closed even when the direct URL is unchanged;
- SourceResolver stamps gallery descriptors with a logical item key;
- raw extractor metadata is not retained after normalization;
- legacy unversioned history keys can rebind to a new v2 identity when safely matchable;
- the current executor rule remains unchanged for Pass 33.
