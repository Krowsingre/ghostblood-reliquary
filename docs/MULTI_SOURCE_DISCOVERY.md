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
In this update the line has no Sign in action. Signing in to a player on
another site comes in Update 2.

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
