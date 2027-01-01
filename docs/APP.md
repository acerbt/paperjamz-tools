# The accessible app (replacement for the Paper Jamz Pro desktop program)

Status: started. `app/core` has the read-only device layer and `app/ui` a first page (find the unit, check its state, read
its info block), tested with `cd app && npm test` against a simulated unit. `app/host` has a first .NET host, never compiled.
Nothing here has touched real hardware yet.

## Shape

* **UI and logic are HTML and JavaScript** (plain ES modules, no framework). Everything that can be tested without a
  device is: `cd app && npm test` (Node 20+).
* **A thin native host** per platform shows the page in the system webview (WebView2 on Windows, WKWebView on Mac, both of
  which expose an accessibility tree) and offers "driver calls" to the page. Windows first.
* The host does no thinking. It only does what a page cannot: raw USB control transfers, files and folders, running
  `ffmpeg`, installing the driver, native dialogs.
* **Host: .NET with Photino.NET** (`app/host/PaperJamz.Host`). Photino shows the page in WebView2 on Windows and
  WKWebView on Mac, and passes messages in both directions. Windows talks to the unit through `winusb.dll` directly, the
  way the original does; a Mac backend (IOKit or libusb) goes behind the same `IUsbBackend` interface later.
  **I wrote this host without being able to compile it** (the sandbox I work in has no .NET). The page, the core code and the
  host contract are tested here; the host is the part you build and run.

## Building and running the host (Windows, Command Prompt)

```
cd app\host\PaperJamz.Host
dotnet run
```

Needs the .NET 8 SDK or newer and the WebView2 runtime (already on Windows 11). The unit must be bound to the Paper Jamz
WinUSB driver and the original program must be closed. Things I could not check and expect to maybe need a fix:
the exact Photino method names and versions (`Version="4.*"` is a guess), the page's file server (`StaticServer.cs`, loopback HTTP; a first try with a custom `app://` scheme
showed a blank window and was dropped). Send me the build or run errors.

## The host contract (what the page may call)

| Call | Does |
|---|---|
| `usb.find()`, `usb.open(id)` | list and open units (VID 0x1A88, PID 0x000A/B/C) |
| `transport.controlIn(request, value, length)` | DFU class request, device to host (0xA1, wIndex 0) |
| `transport.controlOut(request, value)` | DFU class request, host to device, no data. The host **refuses 1 (DNLOAD)** as well; the page code also refuses it |
| `usb.download` | DFU DNLOAD, on by default and **refused when the program was started with `--read-only`**; only for the guitar and only blocks 0x50..0x7FF (data) or 0x50..0x800 (the empty closing block). Boot, the unit's ID, the firmware banks and the information block, everything below 0x50000, can never be written through the host |
| `fs.root`, `fs.append`, `fs.list`, `fs.read` | the library folder's path; add bytes to a new file under `Backups/`, `Extracted/`, `Charts/` or `Songs/` (never overwrites); list and read (never change) files in `Songs/`, `Instruments/`, `Extracted/` and `Backups/`, at most 1 MiB per read |
| `ffmpeg.decode(path)` | run `ffmpeg -i path -ac 1 -ar 18750 -f s16le -` and stream the samples |
| `driver.status()`, `driver.install()` | check for the WinUSB driver; install it from the user's own installer (needs admin once) |

Writing to a unit is a separate module and a separate host permission, added only after a full backup flow exists, the
write path is understood (`docs/WRITE_PATH.md`) and you say go.

## Backups

The page can back up the whole flash (read only): it reads 0x000000 to 0x7FFFFF twice, saves only if both reads are
identical, and writes `Backups/backup-<time>.bin` and a `.txt` with the size and SHA-256 in the library folder. The size
of 8 MiB is inferred; if the unit stops answering earlier the file is saved as `-INCOMPLETE` with the address where it
stopped. A backup contains the unit's identification string: keep it out of repositories and out of messages.

## Decisions so far

* **Library folder:** `%USERPROFILE%\Documents\Paper Jamz`, the original's location. If Documents is redirected and the
  folder exists there, that one is used. Same layout the Python tools read (instruments and songs in subfolders).
* **Stock content:** songs and instruments are imported as copies from the original installer (unpacked), an installed
  stock app or an existing library. Duplicates are skipped by SHA-256. Nothing from the original is shipped in this repo.
* **Audio import:** FFmpeg, as the original did. The app looks next to itself, then in settings, then on `PATH`; failing
  that it offers a download pinned by SHA-256. A release may bundle the "shared" LGPL build with its licence text. Licence
  details are to be read from the chosen build; this is not legal advice.
* **Driver:** the original is a stock WinUSB package (`pjprodfu.inf`). The app takes it from your own installer and installs
  it with `pnputil`, once, as administrator. Whether current Windows accepts its 2010 catalog without a prompt is untested.
* **Portable:** one folder; settings in `settings.json` beside the program.
* **Accessibility rules for the UI:** real buttons and headings, a label created immediately before each control, a live
  region for progress and results, everything reachable by keyboard.

## Order

1. Skeleton and read-only device layer (done: `app/core/dfu.js`, `info.js`, `fake-unit.js`, `fake-host.js`).
2. Host with USB (written, unbuilt), then driver check and install; the device page (first version done).
3. Library: import from stock, scan, convert (port of `pjs`, `pji`, `adpcm`; Python output as the test reference).
4. Write path analysis, then sync against a fake unit, then (after a backup and your go-ahead) a real unit.
5. Firmware update, catalog downloads, editor.

## Writing songs and the instrument (confirmed on one guitar)

`core/writer.js` plans and performs writes; `core/layout.js` holds the observed layout. **Confirmed on one guitar on 2026-12-29:**
an instrument write (a block-for-block comparison of two backups showed exactly its 284 blocks changed, the rest of the flash
identical, and the guitar played the new sounds) and a stock song write into a song slot, both read back identical and playing.
One unit, one firmware (older than 1.02, blank information block); other units may differ. The tests run it against a simulated
NOR-flash unit (erase to 0xFF, program clears bits).

* Writing is on by default, with no typed phrase: like the original, you line songs and sounds up and press Sync. Start the
  program with `dotnet run -- --read-only` to make the host refuse every write for a session. What stays regardless: the
  host only writes to the guitar, only inside the instrument and song areas, the first Sync of a session makes a backup of
  the whole flash, every block is read back, and drums and the microphone are refused until their layouts are confirmed.
* Targets are named regions only: song slots 1 to 3 (0x170000, 0x3A0000, 0x5D0000) and the instrument (0x50000, up to
  0x120000 bytes). The flash is 8 MiB.
* A complete 8 MiB backup is required; the region it holds must look as expected (a `PJSG` or `PJIG` header), and just before
  writing the unit is read again and must still match the backup in every block about to be replaced.
* The write follows the original's order: a placeholder song ("Interrupted write", our own minimal one) goes into the slot's first
  block, then the other 4096-byte blocks (last padded with 0xFF), then the real first block last as the commit, then an empty
  closing block; status is read after each send. It then reads everything back and compares. (The order change is tested in the
  simulator only; the instrument and song writes confirmed on hardware used the older order, real first block first.) A failure stops at once and offers to put the old blocks back from the backup.
* **Songs may be longer than their slot** (a slot is about four minutes; the original has no length check). A long song
  covers the slots after it and destroys what starts there; choosing a covered slot plays the long song again from its
  start. Writing into a slot is refused if an earlier song runs into it, because that would cut the earlier song in half. A
  song must also end before the end of the flash. (Rules from the user's knowledge of the original app, not from our reading.)
* After a write the block just past the file is compared with the backup. Unchanged means the unit erased only the 4 KiB blocks
  it was given; the leftover data seen after every song in the real backup suggests exactly that.
* First real test, when you say go: write song slot 2 or 3 with its own bytes from the backup (the plan says "no change"),
  then a different song.

## The page: slots, sounds, library, Sync

Modelled on the original's staging: choosing something only lines it up ("Changes waiting"), Cancel forgets it, Sync sends it.

* **Library:** `core/library.js` lists `.pjs` and `.pji` files in `Songs`, `Instruments` and `Extracted` of the library folder,
  reading only the first 8 KiB of each for title, artist and kind. The same song in two folders is listed once.
* **Slots and sounds:** one picker per region of the unit's layout (`core/layout.js`): three song slots and, for a guitar, one
  sound; for drums the layout has three kits (**inferred, never read from a drum unit, writes refused**). Each picker is a
  plain select with its label created right before it; a library item can also be dragged onto a slot as a mouse shortcut.
  Each picker offers only files that fit it (song or sound, and the unit's own file type).
* **What is on the unit:** on Find, and after a Sync, the first block of each region is read (a few blocks, not a backup)
  and shown as "Song slot 2: "Title" by Artist", "empty" or "an unfinished write".
* **Staging checks** (`core/stage.js`): file kind and type, sound size against its region, song against the end of the flash, long
  songs over slots that already have a change waiting. **Sync** (`core/sync.js`) plans every change against a working copy of
  the backup, sends nothing if any cannot be planned, then writes them in one firmware-update session.
* If a change fails, the page says which one and what was written before it, and shows "Put the old contents back".

## Getting songs and the instrument out of a backup

`core/extract.js` lists what a whole-flash backup holds and the page saves each song (`.pjs`) and the instrument (`.pji`) into
`Extracted/` in the library, named from the titles inside the files (songs: title and artist; instruments: title; unsafe
characters dropped, equal names numbered). Songs without a recorded size are cut at the end of their last audio stream, rounded
up to 4 bytes. A slot covered by an earlier long song, or an empty one, is listed with the reason and not saved. The files are
copies of what is on the user's unit (stock instrument and songs are WowWee's content): they stay in the user's library and
never go in the repository. Checked on a real backup: the stock instrument "Superchunk" and all three songs come out.

## Drum firmware rewrite (advanced, off by default, hardware-untested)

Start the host with `--allow-firmware-write` (it still honours `--read-only`, which wins). Only then does the page show
a "Firmware" section, and only for a drum unit (PID 0x000C). Put the `.pjf` in the `Firmware` folder of your library.

- The host allows `usb.download` for drums only in blocks 0x20 to 0x3F (banks 4 and 5, 0x20000 to 0x3FFFF) plus the
  empty closing block 0x40. Boot code, the unit-ID page, bank 3 and the info block (0x40000) are unreachable.
- `app/core/firmware.js` checks device code "C", each section's start address and CRC-32 trailer, requires a full
  8 MiB backup that still matches the unit, writes bank 4 (blank first block, rest, real first block, closing block),
  reads it back, then does bank 5. A failure offers "Put the old firmware back" from the backup.
- Writing the package already on the unit (drums v1.00) leaves the flash bytes unchanged: it is a test of the write path.
- Tested only against the simulator (`app/test/firmware.test.js`). Never run on a real unit.

## Song catalog section

`app/ui/catalog.json` is a compact copy of `catalogs/merged/certified-compatible-songs.json` (965 songs: title, artist, length,
which of guitar, drums and mic a song was certified for, language, explicit flag, the old chart-zip address, and whether the
newest capture still listed it). It is made by `python tools/make_app_catalog.py` and holds no audio or charts. The page's
"Song catalog" section (`ui/catalogview.js`, logic in `core/catalog.js`) searches by title and artist (case, accents and
punctuation ignored, every word must match, exact and prefix matches first), filters by instrument (a song must work on every
instrument ticked), and pages through the whole list 25 at a time. It uses no network and no host calls.

## Fetching a chart zip

Each catalog result has a button that fetches that song's chart zip. Only the host touches the network (`net.download`, `host/Net.cs`,
mirrored by `core/fake-host.js`): HTTPS only; only `s3.amazonaws.com` (and regional `s3.<region>.amazonaws.com`) under `/wowwee.pjp.assets/songs/`, plus `cdn.paperjamzpro.com`; only
`/songs/NAME.zip` with no query; redirects are reported and not followed; at most 50 MB; never overwrites a file; the answer must
begin with `PK` or it is not saved. The file goes to the `Charts` folder of the library, never into the repository. The page
(`core/charts.js`) tries the path-style S3 address first (the bucket name has dots, so the `bucket.s3.amazonaws.com` form always fails the certificate check; a regional redirect is followed once) and then the old host over HTTPS,
and **reports every attempt and its outcome**: 403 (this bucket gives 403 for both "gone" and "not shared"), 404, redirects,
connection errors, timeouts. After a successful save it lists the zip's files (`core/zip.js`, central directory only, nothing
unpacked), which will show what the zips contain. `dotnet run -- --offline` turns the call off. Whether any zip still exists on the
server is not known: this was written without being able to reach it, and the C# part has not been compiled here.

Not built yet: MP3/FLAC import with offset correction, and previewing against a chart.

## Making a song from your own music

The section "Make a song from your music" (`ui/makeview.js`, `core/convert.js`, `core/fingerprint.js`) combines a downloaded
chart zip with an MP3 or FLAC you choose, lines them up automatically (or by the offset box), and saves one song for one
instrument in the `Songs` folder as a new file. It does not touch the instrument; the usual Look in my library and Sync do that.
How it works and what has and has not been checked: `docs/CONVERT.md`.


## Chart editor

A section for making or changing a song's chords, scale, tempo and notes, with copy, paste and named sections, a tempo map from a Beat This! list,
and a listening mode. See `docs/CHART_EDITOR.md`. It saves `Charts\*.pjchart.json` (new files only) and builds `Songs\*.pjs` like "Make a song from your music".
