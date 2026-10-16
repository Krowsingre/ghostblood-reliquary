# Pass 2: Dynamic Media Discovery

## Purpose

Pass 2 extends the source-neutral resolver so pages that create media only after JavaScript runs can be inspected without adding website-specific routing.

The existing resolver remains authoritative. yt-dlp, gallery-dl, direct media, HLS, DASH, static HTML media, and recursive iframe handling still run first. Dynamic observation is a bounded final discovery stage only after those paths fail to expose downloadable media.

## Runtime flow

1. `SourceResolver` tries the normal enabled handlers.
2. Static embedded-media resolution follows media tags, source tags, metadata, scripts, and iframes.
3. If an HTML player still exposes no downloadable source, `dynamic_discover_callback` is invoked for that unresolved page.
4. `DynamicMediaDiscoveryBroker` runs Qt WebEngine on the GUI thread while the resolver worker waits on a bounded request.
5. The private off-the-record browser observes runtime HTTP/HTTPS requests and DOM/performance media candidates.
6. Candidate URLs are ranked generically by media characteristics. Known segment-only requests are not promoted as complete media.
7. Runtime candidates are returned to `SourceResolver` for normal media classification.
8. `SourceResolver` performs its normal HTTP classification and DRM/authentication checks. Only a candidate that resolves as direct media, HLS, or DASH is accepted.
9. The existing execution planner chooses the actual downloader. WebEngine never becomes a transfer executor.

## Boundaries

- No source domain, creator, player brand, or website has a production rule.
- `dynamic-media` is a diagnostic discovery label, not a member of `RESOLUTION_METHODS` and not an executor.
- Browser discovery is limited to two unresolved HTML pages per resolution and a 12-second observation window per page.
- The WebEngine profile is off-the-record, uses memory cache only, suppresses popup windows, and requires no persistent browser profile.
- JavaScript playback is permitted only to allow an existing media element to issue the requests it normally needs. The browser is muted and has no visible UI.
- Existing DRM detection remains authoritative. No DRM bypass or decryption path is introduced.
- Static and handler-backed sources never invoke WebEngine after they have already resolved successfully.

## Integration

Normal Download source inspection, source refresh, and Preview all pass the same lazy dynamic discovery callback into `SourceResolver`. The Qt WebEngine module is imported lazily so ordinary module loading and non-dynamic sources do not initialize Chromium.

PyInstaller explicitly includes `PySide6.QtWebEngineCore` so the Windows folder build can package the browser engine and its required resources.

## Validation

Deterministic resolver tests verify that:

- a JavaScript-only embedded player can return a runtime-observed HLS manifest to the existing resolver;
- the original source URL remains the durable source identity;
- runtime candidate referer context is preserved;
- existing static embedded media does not invoke dynamic discovery;
- non-media runtime requests remain unsupported rather than being treated as downloads;
- Audiochan/gallery-dl executor authority and the existing resolver-method contract remain unchanged.

Focused regression run: 118 tests passed.

Source validation passes after generated-file cleanup.

Native Qt WebEngine execution and the real third-party failing URL still require Windows runtime acceptance. This source pass does not claim that live acceptance has occurred.
