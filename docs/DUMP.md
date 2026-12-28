# Dumping originals, and getting the app

## `dump`: the original bytes of each component, nothing converted

```
python -m paperjamz dump "C:\path\to\Paper Jamz" -o pj_dump          (folders, single files or the installer)
python -m paperjamz dump --flash flash.bin -o flash_parts            (a whole-flash image of a unit)
```

For each `.pjs` / `.pji` it writes a folder with the file cut into pieces that **tile the file exactly**: `00_header.bin`,
the metadata and table sections, the events section, and for every audio stream its 20-byte sub-header
(`streamN_header.bin`) and its raw IMA-ADPCM frames (`streamN_adpcm.bin`), plus `manifest.json` with each piece's offset,
length, SHA-256, sample rate and frame count. Joining the pieces in order gives the original file back; the dump checks
that before reporting success (`rawdump.join_back` re-checks later). All 51 shipped files do this. No decoding or
resampling happens, so the pieces are what the unit and the original app actually hold.

`--flash` carves a flash image into `boot_tag`, `firmware_bank0..2` (each ends in a CRC-32, see PJF.md), `device_info`
(0x40000), `instruments` (0x50000..) and the song slots, using the layout observed on one guitar. Empty regions and an
image that ends early are reported in `manifest.json` notes (a 4 MiB image cuts slot 1 short). **The block at
0xC000-0xD000, which holds the unit's own identifier, is never written out.**
The output of `dump` is for your own use; do not commit it (the shipped songs and instruments are WowWee's).

## `fetch-app`: get the original Windows app onto your computer

```
python -m paperjamz fetch-app --out pj_app                            looks for the old update feed and downloads from it
python -m paperjamz fetch-app --from "C:\Downloads\paperjamzpro18_3.exe" --out pj_app     only hash and unpack a copy you have
```

It reads the old update feed (the S3 bucket address the 1.8 app used), checks the HTTP status of each address (only `200`
means "there"; the old bucket answers `403` for both missing and private), downloads to a `.part` file, accepts it only if the
size matches what the feed promises, and prints the SHA-256 so you can compare with a copy you hold. With 7-Zip installed it
unpacks into `pj_app\unpacked` and reports whether `PaperJamzPro.exe` and the shipped songs and instruments are in it.
Note: what the feed points at is the *updater*, which may not contain the songs and instruments; the full installer is the
one that does. Written without access to the live servers, so the download path is tested only against a local fake server.
Nothing it fetches belongs in a repository.

## `probe`: searching the old bucket by name

The old bucket says 403 for a missing file and for a private one, and it will not list its contents, so the only evidence a file
exists is an exact name that answers 200. `python -m paperjamz.cli probe` tries names (HEAD requests only, nothing is downloaded):

    python -m paperjamz.cli probe --tier known             (shows the size, sends nothing)
    python -m paperjamz.cli probe --tier known --go
    python -m paperjamz.cli probe --tier ids --ids 500 --go
    python -m paperjamz.cli probe --tier names --titles titles.txt --go

Tiers: `known` is names the app's own files point at (release notes and updaters for 1.0 to 1.9, the Mac and firmware feeds);
`ids` tries `<folder>/<n>.zip` in case song data was numbered by database id; `names` builds names from a list of song titles you
write, with several spellings and instrument endings. The `ids` and `names` patterns are guesses, nothing confirms them. It is a
dictionary search, so it can only find names it was told to try. It runs at 4 requests a second by default, slows down when the
server asks, stops after repeated unexpected answers, writes every result to `pj_probe.jsonl` and skips those on a rerun.
Not tested against the live bucket. Whatever it finds is for you to look at; it is not part of this project.

## `catalog`: reading a saved copy of the old song list

The old app asked `api.paperjamzpro.com/<lang>/songs/all` for its song list; the answer is JSON wrapped in a call such as
`jQuery123_456({...})`. Each song has a `data_link` (the zip of chart data the app combined with your own audio file). Given a saved
copy of that answer:

    python -m paperjamz.cli catalog songs_all.txt                      (list songs and data links; sends nothing)
    python -m paperjamz.cli catalog songs_all.txt --check              (HEAD each link on the old bucket)
    python -m paperjamz.cli catalog songs_all.txt --save %USERPROFILE%\pj_data    (save the links that answer 200; the folder must be outside the repo)

Links on the dead `cdn.paperjamzpro.com` are pointed at the old S3 bucket, which is what that name served; links that a saved capture
has rewritten to go through web.archive.org are unwrapped first. `--index songs.csv` writes a plain spreadsheet of the whole catalog
and downloads nothing. `--check` tries the first five links alone and stops if none answers 200 (use `--force` to go on), then prints
how many answered and their total size, so you can see what `--save` would take before running it. Tested on a December 2014 capture
(965 songs, every one with a `songs/<uuid>_<date>_<time>z.zip` link); whether the bucket still serves those files is not yet known.

## `fetch-catalog`: pulling the last good capture from the Wayback Machine

    python -m paperjamz.cli fetch-catalog --out pj_catalog
    python -m paperjamz.cli fetch-catalog --out pj_catalog --lang en --lang ja --keep-all

It asks the archive's index for captures of `api.paperjamzpro.com/<lang>/songs/all`, one year at a time (one wide query is what times
out), tries those labelled JSON or JavaScript or large enough to hold a catalog, newest first, fetching each in raw form
(`/web/<timestamp>id_/<address>`), and keeps the newest one that reads as a catalog. It saves `songs_all_<lang>_<timestamp>.txt` and
`captures_<lang>.json` (every capture tried and why it was kept or rejected). A year the index will not answer for is noted and
skipped; requests are spaced out and retried with waits (`--tries`, default 5, because the archive often answers 503 at first). Each year's answer
and each verdict is saved in the output folder as it arrives (`cdx_cache_<lang>.json`, `captures_<lang>.json`), so a stopped or interrupted run
can simply be run again: it skips what is settled and asks again only for years that failed (`--refresh` ignores the saved answers). `--keep-all` saves every distinct good capture, which shows how the catalog
changed. Then run `catalog` on the saved file. Tested only against a local fake archive; not run against the real one.

To compare two saved catalogs (for example two captures from the same year): `python -m paperjamz.cli catalog first.txt --diff second.txt`
lists songs only in one of them and songs whose title, links, instrument flags or language differ, matched by song id.

`catalog` takes several saved catalogs at once, oldest first, and merges them by song id (wildcards are expanded by the program, since cmd
does not do it): `python -m paperjamz.cli catalog pj_catalog\songs_all_en_*.txt --check`. A song that only an older capture lists is kept,
because its file may still be on the bucket; the later copy wins when a song appears in more than one.
