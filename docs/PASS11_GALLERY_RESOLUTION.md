# Pass 11 - gallery resolver repair

Pass 10 introduced a handler-backed fallback for sources that gallery-dl can download without exposing a direct intermediary media URL. Its item-count probe used `--print __GHOSTBLOOD_MEDIA_ITEM__` and expected that literal token back. gallery-dl interprets a bare print format without spaces or braces as a metadata replacement field, so the probe could report zero items even when the extractor had prepared one.

Pass 11 removes that sentinel entirely. Resolver subprocesses now support separate stdout and stderr capture. Structured gallery-dl JSON is parsed only from stdout; stderr remains diagnostic text and cannot invalidate otherwise valid JSON. If `--resolve-json` does not provide a usable direct media record, Ghostblood asks gallery-dl for bounded `--dump-json` output with `output.jsonl=true` and `--range 1-2`. Real gallery-dl file-message records determine whether the source represents one safe handler-backed item or an ambiguous collection.

Exactly one opaque item can continue through the existing gallery-dl handler-backed execution plan using the original source URL. Two opaque items remain grouped and are rejected by planning rather than silently downloading an unplanned collection. Direct URL records keep the exact per-item planning path introduced in Pass 3. No Audiochan-specific rule was added.

The Home terminal failure state remains `Target not found.` in the existing radio-status display. Its primary action is now `Cancel`; pressing it restores the normal Audio/Video plus Download function-bar state while preserving the entered URL.

Validation covers valid gallery JSON accompanied by stderr warnings, one-item opaque fallback, two-item ambiguity, removal of the synthetic sentinel, handler-backed planning/execution regressions, and the complete available source suite. Native Windows GUI interaction and the reported remote Audiochan URL still require real packaged-runtime validation.

Validation in the current environment: 209 tests discovered, 206 passed, and 3 skipped because PySide6 is unavailable. Source validation passed. The specific remote Audiochan URL was not executed through Ghostblood's packaged Windows runtime in this environment.
