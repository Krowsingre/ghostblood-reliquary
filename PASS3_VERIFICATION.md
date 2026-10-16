# Ghostblood Reliquary v1.2.2 Alpha - Pass 3 Verification

## Scope

Pass 3 qualifies dynamic-media candidates before the existing single-target execution path receives one. It does not add the Pass 4 Target selection UI and it does not add any website/player-specific production routing.

## Implemented

- Dynamic observation now continues through all bounded runtime candidates instead of returning the first technically downloadable request.
- Every runtime candidate must still independently resolve as direct media, HLS, or DASH.
- `ResolvedSource.target_candidates` records the distinct logical targets discovered by the dynamic path.
- `ResolvedSource.requires_target_selection` marks when more than one logical target remains after conservative variant grouping.
- Candidate metadata records title, duration when determinable, exposed thumbnail/poster, audio/video capability, dimensions/resolution, available formats, protocol, request context, discovery source, and variant information.
- DOM sources belonging to the same media element are grouped as variants. Same-page candidates with effectively equal duration and the same exposed poster may also group conservatively.
- The existing execution target remains separate from the candidate set. Until Pass 4 presents explicit user choice, compatibility selection happens only after qualification and prefers a known longer-duration target over a tiny auxiliary clip.

## Status continuity

The following established strings remain in production source:

- `Probing beyond the veil`
- `Tracing essence resonance`
- `Host signature confirmed`
- `Target found, type unknown.`
- `Target not found.`
- `Choose download quality`
- `Locating media`
- `Locating source media`
- `Waiting for media response`
- `Connecting to media`
- `Downloading media`
- `Downloading audio`
- `Downloading video`
- `Downloading source media`
- `Extracting audio`
- `Merging files`
- `Finalizing`
- `Publishing output`
- `Completed`

Approved Pass 3 wording:

- `Delving beyond the veil` replaces only the dynamic-media tracing phrase.
- `Preparing ritual` replaces the previous preparation phrase.
- `Summoning target` is emitted immediately before the actual transfer begins; existing locating/connecting/downloading substates remain available afterward.
- `Binding the ghostblood` replaces the final output-verification phrase.

## Deterministic validation

- Full available test suite: 276 passed, 0 failed, 4 skipped, 37 subtests passed.
- Focused resolver/status regression after implementation: passed.
- Source integrity validation: passed.
- Production scan for `abyssplayer`, `asmrfree`, `fastestplay`, `its_bunnii`, and `its-bunnii`: no matches.
- Production scan confirms the superseded user-facing strings `Tracing dynamic media`, `Preparing download`, and `Verifying output` are absent.
- Release version is `1.2.2-alpha`.

## Acceptance still required

This environment does not provide native Windows acceptance for Ghostblood's Qt WebEngine/browser and packaged runtime. The real third-party 5-second-versus-18-minute case therefore still requires Windows runtime validation. Pass 3 should be considered source-verified, not live-source-verified.

Pass 4 remains responsible for the visible **Target selection** interface that lets the user choose one, multiple, or all logical targets. Pass 3 intentionally does not silently convert the complete candidate set into a multi-download queue.
