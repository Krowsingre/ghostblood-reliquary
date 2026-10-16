# Ghostblood Reliquary v1.2.2 Alpha - Pass 2 Verification

## Scope

Pass 2 adds generic dynamic media discovery for JavaScript-generated embedded media. No source-specific or player-specific production rule was added.

## Deterministic validation

- Focused resolver, routing, integration, execution-plan, and media-identity suite: 118 passed, 0 failed.
- Full available unittest discovery: 278 passed, 0 failed, 4 skipped because their required native/GUI environment is unavailable here.
- Source validation: passed.
- Production source scan for `abyssplayer`, `asmrfree`, and `fastestplay`: no matches.
- Existing `RESOLUTION_METHODS` contract remains unchanged.

## Acceptance still required on Windows

Qt WebEngine cannot be executed in this validation environment because the native PySide6/Qt WebEngine runtime is unavailable. The new browser observer therefore still requires native Windows acceptance.

Required live checks:

1. Start the packaged application normally and confirm Home/launch behavior is unchanged.
2. Confirm a normal yt-dlp source still resolves without dynamic discovery.
3. Confirm a gallery-dl source, including the existing Audiochan regression source, still preserves gallery-dl execution authority.
4. Confirm a static iframe/HLS source still resolves without invoking the browser observer.
5. Test the previously failing JavaScript-generated embedded-media source. It should progress into `Delving beyond the veil`, discover a runtime candidate, return that candidate to the normal resolver, and then proceed through the existing quality/download workflow.
6. Confirm the working comparison source still resolves normally.
7. If the live source still fails, capture the final Ghostblood diagnostic. The next investigation should inspect what request class WebEngine observed, not add a hostname-specific extractor.

This source package does not claim the live third-party source is fixed until those Windows checks pass.
