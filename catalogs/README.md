# Catalogs

Historical song-list data for Paper Jamz Pro: raw captures (`raw/`), where each came from (`sources.json`), the merged list
(`merged/`), what it says about each song's chart zip (`chart-zips.json`) and readable retail links (`derived/`).

Compatibility metadata only: no recordings and no chart zips. Read `docs/CATALOG.md` first; it says what is established, what is not,
how to regenerate everything, and which licensing questions are open. `python -m paperjamz.cli catalogs verify` checks that the files
here are exactly what the raw captures produce.

Captures that repeat an earlier capture's songs are recorded but their bytes are not kept; see `redundant-captures.md`.
