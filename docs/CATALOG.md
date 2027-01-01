# The Paper Jamz Pro song catalog

Everything under `catalogs/` is **compatibility metadata**: song titles, artists, instrument flags and links. It contains no
recordings, and no chart zips. This page says what the catalog was, what is established about it, how the files here were made,
and what is still unknown. It is not legal advice.

## What the original system did

The Windows and Mac apps asked a web service for a list of "certified compatible" songs: `http://api.paperjamzpro.com/<lang>/songs/all`
(`js/pj-namespace.js`, `js/plugin.js` in the app). The answer was loaded as a script, so it is JSON wrapped in a call such as
`jsonp1370211545142({"status":"ok","now":...,"count":965,"results":[{"Song":{...}}, ...]})`. The app also added ten songs of its own.
A song in that list is one the app could build a `.pjs` for from a file the user already owned.

The user's own music file was matched to the list **in the app**, by a fuzzy hash of title and artist (lower-case, no spaces, no "the",
bracketed text dropped, everything after `&`, `-`, "feat" or "and" dropped, vowels dropped; `_hashSong` in `plugin.js`). That hash is
computed locally and is not in the catalog.

On a match the app downloaded the record's `data_link`, a zip (`getAsset(pathMetadata, ...)`), unzipped it, and called
`convertFileToPJS(<the user's file>, <files from the zip>)`. So the zip held the chart for the song, and the audio came from the user.
This is read from the app's code; no zip has been opened here, so **the contents and format of the zips are not yet known.**

## What a record holds (18 fields, all kept exactly)

`id`, `verify` (two different UUIDs per song, both unique), `title`, `artist`, `duration` (milliseconds), `duration_human`,
`duration_human_full`, `explicit`, `lang`, `data_link`, `lyrics_link`, `itunes_link`, `amazon_link`, `works_guitar`, `works_drums`,
`works_mic`, `created`, `modified`. The catalog holds no checksums. What `verify` is for is **not established**.

## The chart zip links (established, and not)

For 964 of 965 songs the file name is `<verify with underscores>_<YYYYMMDD>_<HHMMSS>z.zip` under `cdn.paperjamzpro.com/songs/`.
The name uses `verify`, never `id`. The date and time do not match `created` or `modified` (the difference varies), so the name cannot
be rebuilt from the other fields; the `data_link` has to be read as given. A guess that it is the zip's build time is unverified.
"Nothin' On You (feat. Bruno Mars)" is an exception: `4e38646c-c188-40d2-8561-2ee1d10fe8b5.zip`, with hyphens, no timestamp, and a
middle group that differs from its own `id`; it may be a typo in the data. The old CDN name pointed at the S3 bucket
`wowwee.pjp.assets.s3.amazonaws.com` with the same paths; `chart-zips.json` records that address next to the original.

`chart-zips.json` says nothing about whether a file exists unless a recorded check says so (`probes/*.jsonl`, written by
`catalog ... --check --log`). The bucket answers 403 for both "missing" and "not allowed", so only a 200 counts.

## Where the data came from

Six raw captures from the Internet Archive of `api.paperjamzpro.com/en/songs/all` (four from June 2013, two from 26 December 2014),
listed with their SHA-256 in `catalogs/sources.json`. When they were collected, the archive's index reported no captures for 2011 and
2012 (some requests failed with HTTP 503 and were retried). The web interface also listed 379 captures of the same address, the first
50 seen being dated 2017 to 2026 and labelled `text/html`; those were not examined. The six were saved as raw responses (`.../web/<timestamp>id_/...`) and checked: no archive rewriting, no text added. Their contents are
**identical**: 965 songs, no field differs between any two, only the server clock (`now`) and the script's callback name change. Two
of the six are byte-identical. Only the first is stored; the other five are listed in `catalogs/redundant-captures.md`. So the merged catalog has no variants. Original addresses and the archive's digests are recorded when
the fetch report is supplied (`catalogs ingest --captures-report`); where not, the manifest holds null, never a guess.

Only the English endpoint was looked at. Whether `/ja`, `/fr` and other endpoints list other songs is not known; the English list
already contains songs tagged `ja`, `fr` and `nl`.

## How the merged catalog is made

`python -m paperjamz.cli catalogs ingest|build|verify|status|failure`.

- `ingest` copies each capture byte for byte into `catalogs/raw/<year>/<timestamp>-<lang>.jsonp` and records size, SHA-256, status,
  warnings and origin in `sources.json`. It refuses to replace a recorded capture with different bytes unless told to.
- **Only distinct content is kept.** After ingest, a capture whose song list is exactly that of an earlier capture (same language) is
  still recorded in `sources.json`, with its timestamp, size and SHA-256 and `duplicate_of`, but its bytes are dropped. The merge still
  counts it as a capture that saw those songs, so `first_seen`, `last_seen` and `seen_in` are the same as if it were stored.
  `catalogs/redundant-captures.md` lists every such capture and what differs (only the server clock and the callback name, so far).
  `ingest --keep-all` keeps every capture's bytes; `catalogs dedupe` applies the rule to an existing store. Trade-off: the dropped
  bytes can only be recovered by fetching the capture from the Internet Archive again and matching the recorded SHA-256.
- Each capture gets a **status**: `ok`, `ok_empty` (a real answer with no songs), `error_response`, `not_catalog`, `partial`, or
  `fetch_failed` (nothing received). Only `ok` captures feed the merge. A failed retrieval is a gap, never an empty catalog, and
  appears under `not_used` in `merged/conflicts.json`.
- `build` merges by song `id` into `merged/certified-compatible-songs.json`: first and last capture seen, whether it is in the latest
  capture, captures where it was absent in between, the latest record **verbatim**, and a `variants` list for any field whose value
  differed, with the captures that had each value. Songs only an older capture listed are kept. Nothing is resolved or dropped:
  disagreements go to `merged/conflicts.json` (a field that changed, one `verify` under two ids, one link under two ids), with
  harmless oddities (the same title and artist under two ids: "Just a Kiss") under `notes`.
- The output is deterministic (sorted, no generation time). `verify` rebuilds in memory and compares byte for byte, and checks each
  raw file against its recorded SHA-256. A fresh clone reads everything offline; the Internet Archive is only needed to add captures.
- `derived/retail-links.json` makes the retail links readable: the address inside the affiliate redirect, the store, storefront
  (935 US, 9 JP, 7 BE, 1 CA, 1 GB) and Apple album/track ids; the originals stay in the merged file. 953 songs have an Apple link,
  11 have none, and for "Welcome to the Black Parade" the `itunes_link` field holds an Amazon link (ASIN recorded). **No `amazon_link`
  is filled in any capture** (238 null, 727 empty), so there are no Amazon links to check beyond that one. `qobuz_search_url` is a
  search address built from artist and title: it does not say the song is on Qobuz, and the locale part is an assumption. Nothing in
  this file has been checked against a live store.

## Regenerating

    python -m paperjamz.cli fetch-catalog --first-year 2013 --last-year 2015 --keep-all --out pj_catalog
    python -m paperjamz.cli catalogs ingest pj_catalog\songs_all_en_*.txt --captures-report pj_catalog\captures_en.json
    python -m paperjamz.cli catalogs build
    python -m paperjamz.cli catalogs verify

## Known gaps

- Whether the zips still exist on the bucket, what is in them, and what `verify` means.
- Whether a catalog older than June 2013 existed with other songs. All 965 songs were created between May and November 2011, so an
  earlier catalog could only have been smaller.
- The 2017-and-later captures listed by the archive were not examined.
- Origin addresses and digests for the six captures until their fetch report is supplied.
- Other language endpoints.
- Retail links are as of 2013 to 2014; none has been checked, and storefronts change.

## For review (unresolved; not legal conclusions)

- The catalog is a compilation made by WowWee. Whether rights in it exist, and under what terms the Internet Archive's copies may be
  reused, has not been established.
- 954 retail links carry WowWee's affiliate tracking ids (GeoRiot grids 411 and 2401). They are kept verbatim as part of the record;
  whether to keep them in a public repository, or offer links without them, is the maintainer's decision.
- `lyrics_link` points to third-party lyric pages; only the addresses are kept.
- The chart zips are timing data derived from commercial songs. They are not audio, and none is stored here, but whether they can be
  shared is open.
- The repository's MIT licence is written for the code. Proposed wording for review: the catalog data is third-party material kept
  for preservation and interoperability, no licence is claimed for it, and it will be removed on a reasonable request.

## Archiving every chart zip

`python tools\download_charts.py [FOLDER]` downloads the chart zip of every catalog song (965) into FOLDER (default `PaperJamzCharts`
in the current folder), one at a time with a short pause, from the same address the app uses. It can be stopped and run again: intact
files are skipped. Each zip must be a valid zip holding exactly one `.pjs` or it is discarded. `manifest.csv` records title, artist, file,
size, SHA-256 and the result for each song, including any the server no longer has. `--limit 5` makes a trial run and `--only "queen"`
picks songs by title or artist. Tested only against a local stand-in server; the real bucket has not been contacted from here. Keep the
folder out of the repository.

`--keep-invalid` keeps a download that fails the checks, byte for byte, in `FOLDER\_rejected` (instead of discarding it) and prints why
(not a zip, with its first bytes; more or fewer than one file inside; damaged entry). The reason is also written to `manifest.csv`. Run
it again on the same folder with `--only "title"` to fetch just the odd one out.

A bare song file served under a `.zip` name (see `docs/CHART_ZIP.md`) is saved by `download_charts.py` with a `.pjs` name instead. A file an earlier run
already saved under the `.zip` name is renamed on the next run, and the manifest lists the new name. (The app itself still keeps such a file under
the name it was served as; it reads either form.)
