# v1.2.2 Alpha - Pass 3: Dynamic Target Qualification

## Purpose

Pass 3 keeps dynamic discovery source-neutral while fixing the first-valid-request failure mode. Browser observation may expose advertisements, previews, short auxiliary clips, alternate qualities, manifests, and the intended media in the same session. Ghostblood must therefore qualify the candidate set before treating one request as the target.

## Status continuity

The existing status flow is preserved. Only the explicitly approved wording changes in this pass:

- `Tracing dynamic media` becomes `Delving beyond the veil`.
- `Preparing download` becomes `Preparing ritual`.
- `Summoning target` is emitted when the actual transfer begins.
- `Verifying output` becomes `Binding the ghostblood`.

`Probing beyond the veil`, `Tracing essence resonance`, `Host signature confirmed`, target found/not-found states, quality selection, locating/connecting/downloading substates, extraction, merge, finalization, publication, and completion remain available.

## Candidate qualification

Dynamic discovery remains a sensor only. Every observed URL must still resolve through Ghostblood's normal direct-media, HLS, or DASH boundary before it becomes a target candidate. Pass 3 then records metadata that can identify the target before download when available:

- title;
- duration;
- exposed poster/thumbnail;
- audio/video capability;
- width, height, and display resolution;
- available formats and protocol;
- request headers/cookies required for the resolved source;
- browser discovery source and technical score.

Qt WebEngine contributes DOM duration, dimensions, title, and poster data when the player exposes them. Ghostblood also uses its existing ffprobe/metadata inspection path where the browser does not expose enough information. No source-specific extractor is introduced.

## Distinct targets versus variants

Pass 3 records all distinct logical targets in `ResolvedSource.target_candidates`. Alternate representations from the same DOM media element are grouped as variants. A same-page candidate pair with effectively identical duration and the same exposed poster can also be grouped conservatively. Exact transient signing parameters do not create a new identity by themselves.

The existing execution item is deliberately kept separate from this candidate set. Pass 4 will present `target_candidates` to the user and allow one, multiple, or all targets to be chosen. Until that UI exists, Pass 3 keeps the legacy single-target execution path and selects a compatibility primary only after qualification, preferring a known longer-duration target over a tiny auxiliary clip.

## Boundaries

- No ASMRFree, AbyssPlayer, FastestPlay, creator, or other source receives a production rule.
- Dynamic discovery is not an executor.
- DRM/authentication/session protection boundaries remain unchanged.
- Candidate observation remains page-count and time bounded.
- Quality variants do not become independent downloads solely because the browser requested multiple representations.
