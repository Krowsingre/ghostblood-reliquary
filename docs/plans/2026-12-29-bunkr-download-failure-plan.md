# Plan: Bunkr video download failure (29 Dec 2026)

This is a diagnosis and plan for review.

**Status (2 Jan 2027):** Option 1 is built (without the extra Bunkr wording: the failure shows gallery-dl's own error). The HTTP error itself still depends on gallery-dl (Options 2 and 3).

I checked it against `main` at **7eb2946** (v1.2.13-alpha). Line numbers are for that commit.

**Labels**
- **Verified**: I read the code or the log, or ran the command, and it shows this.
- **Inferred**: my judgement. I did not run or see it.

---

## 1. What happened

On 29 Dec 2026 at 00:12 to 00:14 Eastern, `https://bunkr.cr/f/myDVif5ithBTo` failed to download in v1.2.13-alpha on Windows 11. Bunkr `/f/` links downloaded fine on 15 Oct 2026 in v1.2.11.

### Evidence from the message log (Verified)

The log is `%LOCALAPPDATA%\Krowsingre\Ghostblood Reliquary\logs\message-log.txt`, lines 1227 to 1241:

```
[d2] Download started: mode=video; v1.2.13 Alpha; Windows 11; ... url=https://bunkr.cr/f/myDVif5ithBTo
[d2] Resolution succeeded for https://bunkr.cr/f/myDVif5ithBTo: state=downloadable; method=gallery-dl; checked=yt-dlp, gallery-dl; ...
[d2] yt-dlp: unsupported: Unsupported URL: https://bunkr.cr/f/myDVif5ithBTo
Target found, type unknown.
1 item(s) ready
Preview source could not be resolved.
...
[d2] Download failed: kind=media; checked=gallery-dl; HttpError: '404 Not Found' for 'https://bunkr.sx/sign<redacted>'
```

The gallery-dl in Ghostblood's sandbox is **1.32.23**, the stable release of 22 Dec. Ghostblood updated it on 24 Dec, according to `runtime/profiles/gallery-dl/metadata.json`. The copy it replaced, `gallery-dl.previous.exe`, is dated 9 Sep. That is the copy that downloaded the October Bunkr links.

---

## 2. Cause

There are two layers. The first is the actual break. The second is why Ghostblood reports it badly.

### 2a. gallery-dl's Bunkr extractor can't get a signed link (Verified in code, cause inferred)

In gallery-dl 1.32.23, `gallery_dl/extractor/bunkr.py`:

- `BunkrMediaExtractor.fetch_album` reads the `/f/` page and calls `_extract_file(data_id)`.
- `_extract_file` POSTs to `https://dl.bunkr.cr/api/_001_v2`. It then GETs `https://glb-apisign.cdn.cr/sign?path=...` to get a signed CDN link.
- `BunkrAlbumExtractor.request` overrides HTTP requests. On a 403 or a redirect, it swaps the host for a random Bunkr mirror from `DOMAINS` (which includes `bunkr.sx`) and retries the same path.

The logged URL `https://bunkr.sx/sign...` fits this exactly. The signing host refused (403 or redirect), the extractor retried `/sign` on `bunkr.sx`, and that path doesn't exist there, so it returned 404.

- **Inferred:** Bunkr changed or locked down its signing step after October. Ghostblood's routing didn't change for this path between October and now (see 2c).
- **Verified:** the development code of gallery-dl (master `bunkr.py`, read 29 Dec) no longer has the `/sign` step. It uses a different API host and decodes the link itself. That suggests a fix upstream that isn't in a stable release yet. **Not verified:** that the development build downloads this link.

### 2b. Ghostblood turns a failed source into "ready" (Verified)

`SourceResolver._resolve_gallery_dl` (`ghostblood/source_resolver.py:1362`):

```python
records = _gallery_metadata_records(output) if code == 0 else []
handler_backed = not records
if handler_backed and code != 0:
    # run gallery-dl --simulate as a check
```

If `gallery-dl --resolve-json` exits **0** and lists no files, Ghostblood skips the `--simulate` check. It then returns `DOWNLOADABLE` with one handler-backed item, and the download step is the first thing that fails.

I reproduced gallery-dl's exit codes in the sandbox with 1.32.23. Bunkr is blocked there, so the page request fails, but that takes the same error path inside `fetch_album`:

| Command | Exit code | Output |
|---|---|---|
| `gallery-dl --resolve-json URL` | **0** | One directory message (`BunkrMediaExtractor`), no file messages; `[bunkr][error] HttpError: ...` on stderr |
| `gallery-dl --simulate URL` | **4** | Same error on stderr |
| `gallery-dl -D dir URL` (real download) | **4** | Same error on stderr |

`BunkrMediaExtractor.fetch_album` catches every exception, logs it and returns no files. In data mode (`--resolve-json`) gallery-dl still exits 0. In simulate and download mode it exits 4. So the existing `--simulate` check would have caught this failure, but the `code == 0` shortcut skips it.

What you saw as a result: "1 item(s) ready", Preview failing with no reason, and then a raw `HttpError` line at download time instead of a plain message at inspection time.

### 2c. What did not change (Verified)

- `git log` on `source_resolver.py`, `downloader.py` and `download_controller.py` since October shows no change to Bunkr routing, `_classify_response`, `_kind_from_url` or the gallery-dl resolve path. The only change in `_resolve_gallery_dl` is `--config-ignore` (GB-014, 23 Dec).
- PRs #9 and #10 (26 Dec) touch sign-ins, Audio Format, acceleration and the version number. None of them touch this path.
- The link has no file extension, so `_kind_from_url` returns `""`. Direct-media routing (the October bug) doesn't apply, and the link correctly goes to yt-dlp first and then to gallery-dl.

### 2d. `--config-ignore` (Inferred, low likelihood)

GB-014 added `--config-ignore` on 23 Dec, so Ghostblood no longer reads the user's own gallery-dl config file. If that file had Bunkr settings that made it work (an `endpoint`, cookies or a domain list), they're ignored now. I didn't check whether such a file exists. It wouldn't explain a `/sign` 404, so I rate this as unlikely.

---

## 3. What I could not verify

- Bunkr's live response. `bunkr.cr` is blocked from the sandbox, and running gallery-dl against it from the user's computer was blocked by auto mode. So I don't know why `glb-apisign.cdn.cr` refused: a Cloudflare challenge, an endpoint change, or a block on this connection.
- Whether gallery-dl's development build (`gdl-org/builds`, the Dev / Nightly channel Ghostblood already offers) downloads this link.
- Whether the old 9 Sep gallery-dl still works today. I expect it doesn't (Inferred), because the October success was most likely before Bunkr's change.

---

## 4. Options

### Option 1: run the `--simulate` check even when `--resolve-json` exits 0 with no files (recommended)

In `_resolve_gallery_dl`, change `if handler_backed and code != 0:` so the `--simulate` check also runs when `code == 0` and there are no records.

- The Bunkr case then fails at inspection, with exit 4 and gallery-dl's own error text. It goes through `classify_resolution_failure` like any other gallery-dl failure, so you get "Target not found" with a reason instead of "ready".
- Opaque sources that really work still pass: `--simulate` exits 0, and the result is the same handler-backed item as today.
- Cost: one more gallery-dl run (no download) for sources that list no files. For a working site that's a few seconds, at the time the link is inspected.

Extra part (optional): add a plain message for this case in `_failure_message` / `classify_resolution_failure`, for example "gallery-dl couldn't get this file from Bunkr. Its Bunkr support may need an update (Settings > Maintenance > Check for Update > gallery-dl Dev / Nightly)." The site name comes from the URL host. No site name is hard-coded, which keeps `test_handler_routing`'s rule against site-specific production code.

This does **not** make the Bunkr link download. It makes the failure clear and early. The download itself depends on gallery-dl (Option 2 or 3).

### Option 2: wait for the next gallery-dl stable release

No Ghostblood change. When gallery-dl releases a version with the new Bunkr code, the existing Check for Update flow installs it (`MainWindow._begin_profile_update_check` → `_start_profile_channel_check`, `window.py:1343` and `:1535`). The risk is that the release date isn't known.

### Option 3: use the gallery-dl Dev / Nightly channel now (no code change)

This already exists. In Settings > Maintenance, press **Check for Update** on the yt-dlp row, choose Skip for yt-dlp, then **Dev / Nightly** for gallery-dl (`latest_profile_release` → `_gallery_dev_release`, `profile_updates.py`, repository `gdl-org/builds`). You can switch back to Stable the same way.

The risks are that dev builds can break other sites, and it's not verified that the current dev build fixes Bunkr (section 3).

### Not recommended

- **A Bunkr-specific handler in Ghostblood.** This goes against the product rule that site support belongs to yt-dlp and gallery-dl, and `test_handler_routing` checks that rule. It would also break every time Bunkr changes.
- **Rolling back to `gallery-dl.previous.exe`.** It's older, and it most likely uses the same signing step (Inferred).

### Recommendation

Use **Option 3 now** to see whether the dev build gets this video. Build **Option 1**, with the extra message, when you approve a fix, so the next site break shows up at inspection with a reason. Option 2 happens on its own.

---

## 5. Tests (for Option 1)

In `tests/test_source_resolver_streaming.py`, `GalleryHandlerBackedResolverTests`:

- **Change** `test_gallery_resolve_json_success_without_records_is_handler_backed`. It asserts today that `--simulate` is *not* run. Make it run `--simulate` (fake exit 0) and still return one handler-backed item.
- **Add** `test_gallery_resolve_json_empty_success_then_simulate_failure_is_not_downloadable`: `--resolve-json` returns `0, ""`, and `--simulate` returns `4, "[bunkr][error] HttpError: '404 Not Found' for 'https://bunkr.sx/sign'"`. Expect `success=False`, a state that isn't `DOWNLOADABLE`, and the error text (redacted) in diagnostics.
- **Add** a case where `--resolve-json` returns real file records with exit 0. It must not run `--simulate`, so working galleries pay no extra cost.
- **Keep** `test_gallery_simulation_failure_remains_unavailable` and `test_gallery_simulation_accepts_opaque_handler_backed_source` unchanged and passing.
- If the extra message is built, add a `classify_resolution_failure` / `_failure_message` test for an `HttpError` from gallery-dl with no files.
- Run `tools/check_source.py` and the full suite in CI (Linux and Windows).

Manual check on Windows: paste the Bunkr link and confirm that inspection ends with the new message, not "1 item(s) ready", and that the message log has the gallery-dl error line.

---

## 6. Risks

- **Slower inspection for opaque sources** (Inferred, small): one extra gallery-dl run when no files are listed. It only applies to sources that currently skip the check.
- **False failures** (Inferred): a site where `--resolve-json` works but `--simulate` fails would stop being "ready". In gallery-dl both modes run the same extractor, so I expect this to be rare. The new test with records keeps working galleries off this path.
- **PASS10 / PASS12 handler-authority rules**: the change keeps gallery-dl as the authority for the source. It only restores the check that runs today when the exit code isn't 0. `docs/PASS10_HANDLER_BACKED_SOURCE.md` should get one line noting it.
- **Dev channel** (Option 3): it may break other gallery-dl sites until you switch back to Stable.
