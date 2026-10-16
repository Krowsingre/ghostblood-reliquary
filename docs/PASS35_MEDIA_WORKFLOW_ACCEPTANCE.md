# Pass 35 - media workflow regression acceptance

Pass 35 is the verification and hardening pass for the resolver identity and executor-authority corrections introduced in Passes 33 and 34. It does not alter the unresolved Windows Explorer/function-bar rendering work.

## Approved workflow under test

Every URL must continue through one shared source-resolution and media-contract path. A gallery-dl-recognized source is normalized into stable logical media items, but gallery-dl remains the executor for gallery-dl-owned items. The current direct media URL is transient retrieval state, not the durable item identity and not automatic proof that yt-dlp should execute it.

For one selected gallery item, execution must therefore retain:

- the user's durable original/source URL for refresh and history;
- a stable `item_key` derived from extractor identity when available;
- a replaceable current direct/resolved URL;
- the current 1-based handler item index;
- gallery-dl as execution authority unless the resolver explicitly proves an independent executor target.

The gallery transfer command must use `--range <current index>` against the handler-owned source URL. A refresh first reselects the logical item by `item_key`, then rebuilds the current range.

## Exact Audiochan regression fixture

The automated suite contains a fixture shaped after gallery-dl's Audiochan extractor and uses the original regression URL:

`https://audiochan.com/a/0sAmEvNbTxiBiNYjgi`

The fixture keeps the file identity at `audioFile[id]`, matching gallery-dl's extractor archive identity, while replacing the emitted direct media URL between two source resolutions. The test requires all of the following:

- both resolutions produce the same stable `v2:` item key;
- the refreshed direct media URL can change host, path, and signing token;
- the execution plan remains gallery-dl-owned;
- the execution target remains the original Audiochan source URL;
- exact selection remains `--range 1` for the single selected item;
- Video is rejected when stream inspection proves the item is audio-only;
- the direct media URL is not passed to gallery-dl as the execution source.

No Audiochan hostname or extractor-specific rule exists in production routing. The hostname appears only in regression/acceptance material.

## Live source probe

A developer with current network access and gallery-dl/ffprobe on PATH can run:

```text
py tools\verify_pass35_media_source.py --report windows-native-validation\pass35-live-media-source.json
```

The probe does not publish or retain media. It uses Ghostblood's real resolver and execution-plan code, confirms that the active gallery-dl satisfies the product dependency contract, resolves the current Audiochan source, requires one stable audio item, requires a gallery-dl execution plan against the durable source URL, and runs gallery-dl `--simulate --range 1` as an exact-item handler check.

This live probe is intentionally not a hard release-build dependency because a third-party URL or network service can disappear independently of Ghostblood. It is the focused real-source acceptance tool for reproducing this regression while the source remains available.

## Manual full-download acceptance

On native Windows, after the live probe succeeds, start the exact URL through Ghostblood's normal Home workflow and choose Audio. Confirm:

- source validation identifies an audio-capable item;
- the selected item does not change if Ghostblood refreshes the source;
- downloader execution remains gallery-dl-owned;
- only the selected item is downloaded;
- the staging output contains exactly one plausible media file;
- audio extraction/final verification succeeds;
- the verified output is published to the confirmed destination;
- no `The selected media item is no longer identifiable in this source` error appears solely because a direct URL changed;
- no `KeyError: 'created_at'` appears with a gallery-dl version satisfying the current compatibility contract.

The unresolved blank Windows Explorer/function-bar rendering issue is outside Pass 35 and should be evaluated separately.
