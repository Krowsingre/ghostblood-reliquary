# Pass 10 - handler-backed source fallback

Pass 10 refines the per-item execution rule without weakening collection safety.

A gallery-origin item normally requires a direct per-file URL and retains the Pass 3 exact-item yt-dlp plan. If gallery-dl cannot expose direct URLs, Ghostblood now performs a no-download enumeration limited to the first two prepared files. Exactly one enumerated item is marked handler-backed and may execute through gallery-dl against the original source URL. Two enumerated items are enough to establish ambiguity, so no queue item or execution plan is created for the collection.

Handler-backed items do not receive a direct-media item key. Refresh and redownload therefore re-resolve the original source and proceed only when it again resolves to one handler-backed item. Final stream verification and isolated staging remain mandatory.

Pre-setup source and planning failures use the existing Home radio-status display. `Target not found.` remains visible until the user presses `Okay`; the URL and media selection remain intact, and the same function bar then returns to the normal Audio/Video plus Download state.

Native Windows validation is still required for the rendered radio-message hold state and a real handler-backed remote source.

Update (Jan 2027, Bunkr): the `--simulate` check also runs when `--resolve-json` exits 0 with no file records. gallery-dl's Bunkr file extractor catches its own error and still exits 0 in data mode, while `--simulate` and the real download exit 4 with that error. See `docs/plans/2026-12-29-bunkr-download-failure-plan.md`.
