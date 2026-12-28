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
