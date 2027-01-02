# Pages with several media files

A link can lead to a page that holds more than one media file: players in
iframes, `<video>` tags, links inside scripts, files a player loads at run time,
and advertisements. Ghostblood offers all of them and lets the user choose.
Nothing is filtered out, advertisements included.

## When discovery runs

1. A pasted direct media link is resolved directly, as before.
2. yt-dlp runs with `--use-extractors all,-generic`, then gallery-dl. A success
   here means a site extractor recognised the address itself. That result is
   used directly (the fast path).
   - A gallery-dl `directlink` (or `generic`) result is not tied to one site.
     It becomes a candidate and discovery continues. The category is read from
     the `--resolve-json` directory and file messages. Checked against
     gallery-dl's real output: both carry `category`.
3. Otherwise Ghostblood searches the page (`SourceResolver._discover_page`).

## What discovery collects

| Order shown | Source | Code |
|---|---|---|
| 1 | Embedded players (iframes, through yt-dlp/gallery-dl, then searched again) | `_collect_frame` |
| 2 | Page tags (`<video>`, `<source>`, `og:video`) | `_collect_page` |
| 3 | Media links in scripts | `_collect_page` |
| 4 | Files the hidden browser sees the page load | `_resolve_dynamic_media` |
| 5 | yt-dlp's generic extractor on the page | `_collect_generic_pass` |

The order only decides which file the picker shows first.

- Duplicates are listed once. Two entries count as one file when they have the
  same media identity (below), or when one is a rendition listed by a master
  manifest that is already offered.
- Renditions of one player are grouped only on direct evidence: the same media
  element reports several sources. A shared poster and duration never group
  files on their own.
- Every candidate is a complete `ResolvedSource`: its own handler, entries,
  headers, cookie file and formats. The picker uses it as it is.

## Limits

These are starting values (`source_resolver.py`), and each one is separate.

| Limit | Value |
|---|---|
| Static page fetches | 10 (`MAX_EMBED_PAGES`) |
| Engine attempts (yt-dlp or gallery-dl on one address) | 12 |
| Raw candidates inspected | 24, of which 12 are kept for the parent page's browser observation |
| Inspections per browser player | 3 |
| Hidden-browser observations | 3, of which 1 is kept for the parent page |
| Files offered | 12, counted after duplicates and renditions are merged |
| Whole search | 45 s; 18 s of it is kept for the parent page's browser observation |
| One browser look | 12 s for an embedded player; up to 30 s for the parent page, always leaving 6 s of the deadline to check what it found |

Every command, fetch and browser step gets the time that's left, at most its
usual limit. When a limit or the deadline stops the search, the files found so
far are offered with "Some players could not be checked."

## Cancel and the deadline

- **Cancel** discards everything and returns control. Blocking fetches and
  browser calls are watched every 0.2 s and abandoned. Engine processes are
  terminated by their worker: `SourceInspector`, `PreviewResolver` (killed
  after 2 s if it ignores terminate) and `DownloadWorker` (process tree).
- **Deadline**: partial results, with the incomplete-discovery line.

## Restricted players

A player that needs sign-in or is DRM protected is recorded with its own site
and does not stop the search. If anything is downloadable, the picker shows
only downloadable files plus information lines:

> 3 videos available
> 1 additional player requires sign-in.
> 1 additional player is DRM protected.
> Some players could not be checked.

If nothing is downloadable, the strongest restriction is returned as before.

### Signing in to a player on another site

When a player refused because it needs a sign-in (not DRM), its line ends in a
**Sign in** link. Nothing happens until the user clicks it.

- The sign-in card names the player's own site, never the page's
  (`_snatch_sign_in`). The player's address comes from
  `ResolvedSource.restricted_players`.
- Every way of signing in is limited to that site: a hidden-browser sign-in
  keeps only the cookies that site would be sent
  (`add_browser_cookies(only_for=...)`), "Use my browser's sign-in" is set for
  that site only, and a cookies file keeps only that site's cookies.
- Cancel returns to the picker with every file and the same one in view. The
  inspection waiting for the choice is untouched.
- After signing in, only that player is checked again
  (`SourceResolver.resolve_player`, run by `PlayerInspector`). Its files are
  added after the ones already offered, keyed exactly as page discovery keys
  them, so a later refresh of the page finds the same file. If the player
  still refuses, the picker says "Signed in, but SITE still would not give
  access."
- A DRM-protected player never gets a Sign in link.
- A page that itself needs a sign-in uses the existing sign-in card, as before.

## Players that start late

Some players are built by a script well after the page has loaded (issue 15:
the first playlist request came about 11 s after load). So a look is not one
fixed pause (`dynamic_media.py`):

- After the page loads, the browser is looked at every second: new players
  and players given a new source are started (muted, once each) and collected.
- Once media has been seen, the look ends when nothing new (no new file, no
  new player) has turned up for 4 s, so an early advertisement can't end it
  before the main player. Before any media, it ends when the page has made no
  script, data or media requests and added no player for 4 s.
- The time limit above is absolute and never reset. A look cut short by it
  keeps what it found and the picker says "Some players could not be
  checked."
- The look says why it ended (`DiscoveryObservation.reason`): settled, time
  limit, the page failed to load, no browser, or the browser stopped. The
  failure text tells them apart instead of always saying no media was found.
- A settled page ends about 4 s after its media appeared, so it costs little
  more than before.

## Embedded players in the hidden browser

The hidden browser follows players too (`dynamic_media.py`):

- Players from another site run as their own browser targets.
  `Target.setAutoAttach` (flattened) attaches to each, up to 8; its network
  traffic is watched and the play and collect scripts run inside it.
- Players on the same site are walked from the page's document, 3 levels deep.
- Every media element's group key starts with its frame (`top/media-0`,
  `top.f1/media-0`, `t1/media-0`), so the first video of two players never
  merges.
- Every player address the browser saw (including iframes a script added) is
  returned with source `frame` and tried with the engines afterwards, like the
  iframes in the page's HTML, up to 8 per page. Addresses already tried are
  skipped.

## Identity of a chosen file

`selection_identity.py` keeps three states in the existing `item_key`. That
key already travels through queue items, download requests, execution plans,
queue restoration and history.

| State | Key | On refresh, retry or history redownload |
|---|---|---|
| Verified | `v3:<hash>[~d<seconds>][~i<entry key>]` | The same candidate must be found again, and its length must not differ by more than 2 s. Otherwise the user chooses again. |
| Unverified | `v3u:<random>` | Always asks the user to choose again. |
| Legacy | empty, `v2:`, older hashes | Earlier rules. A page that now offers several files asks for a new choice. |

Only media-level evidence makes a key:

- a site extractor's own media id;
- a site gallery's category plus its own address;
- the stable address (signing parameters removed) of a direct media file.

These never make a key:

- yt-dlp's `Generic` / `HTML5MediaEmbed` ids, which come from the page address;
- manifest addresses, which can be reused for different content;
- frame positions, player indexes, posters and titles.

Duration is kept as supporting evidence. A chosen gallery has its own key, and
each of its files keeps its `v2:` key inside it (`~i`).

## Preview in the picker

- Direct files play directly.
- Players and gallery candidates go through `PreviewResolver(source=...)`,
  which uses the candidate's own engine and headers.
- A gallery previews its first file.
- A failed preview affects only that item.

## Measurements (Update 3)

Measured on Linux with the real yt-dlp, gallery-dl, ffprobe and headless
Chrome. The test page is local: an autoplaying advertisement `<video>` and N
iframes, each on another site with one video. Engine runs are counted per
process. The inspection after discovery ran one file at a time here; the app
runs 4 at a time.

| Iframes | Time to the picker | Files offered | yt-dlp runs | gallery-dl runs | ffprobe runs |
|---|---|---|---|---|---|
| 1 | 7.1 s | 2 | 4 | 2 | 3 |
| 5 | 12.7 s | 6 | 12 | 2 | 7 |
| 20 | 21.4 s | 12, with "Some players could not be checked." | 24 | 2 | 10 |

- Each player costs two yt-dlp runs. The first is the discovery attempt, which
  counts towards the limit of 12. The second is the capability inspection that
  every offered file gets after discovery. Those inspections stay inside the
  45 s deadline too: each gets the time that is left, and once the time is gone
  the rest are skipped. A skipped file's capabilities are checked when its
  download starts.
- One file that arrives two ways counts once: a site extractor's answer for a
  player and a tag on the page pointing to the same file address.
- On 20 iframes, the 12-file limit stopped the search well inside the 45 s
  deadline.
- The reported page itself was never loaded here, because its site isn't
  reachable from the build environment. A check on Windows against that page
  is still to be done by hand.
