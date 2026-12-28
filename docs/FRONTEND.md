# An accessible front end for Paper Jamz Pro

## Why not patch the original window

`PaperJamzPro.exe` is a small native shell around **CEF 1 / Chrome 7 (2010)** (`libcef.dll`, built May 2011). The whole
interface is local HTML in `html/<lang>/` (`1_splash`, `2_register`, `3_success`, `4_app_main`) plus a browser plug-in
(`application/x-paperjamz`) that the pages reach as `rawPlugin()`. That Chromium has no accessibility tree, so Windows
shows one unnamed "unknown" window. `libcef.dll` does contain a `remote_debugging` setting, but the app decides whether
to turn it on, so it is not available from outside without patching the program. The fixes in `appfix` (registration page)
are a stopgap for getting past onboarding; they do not make the main window readable.

## What a replacement has to do: the plug-in interface

Everything the pages ask of the program (from `html/js/*.js`):

| Area | Calls (JS to plug-in) | Events (plug-in to JS) |
|---|---|---|
| Settings store | `getValue(key)`, `setValue(key, value)`, `getOSLang()`, `testMode()`, `uiReady()` | |
| Library | `library()`, `scanLibrary()`, `importFile()`, `convertFileToPJS()`, `removeSong()`, `hasMetadata()`, `getSongMedia()`, `lyricsLink()`, `bestWith()`, `cancel()` | `libraryUpdated`, `metadataUpdated`, `convertProgress(pct, desc)`, `convertComplete(files)`, `addSongToLib(song)` |
| Device and slots | `deviceInfo()`, `currSyncInfo()`, `dropSong(song, slot)`, `dropInstrument(item, slot)`, `emptySlot()`, `removeTarget()` | `deviceChange`, `syncListChange`, `syncProgress`, `syncComplete` |
| Firmware | `checkFirmware()`, `getFirmwareInfo()`, `setFirmwareInfo()`, `applyUpdate()` | `downloadProgress`, `downloadComplete`, `downloadError`, `onUpdateFail` |
| Assets | `getAsset()`, `unzipFile()`, `openURL()` | |

Stored keys: `registerInfo`, `registerObj`, `languagePref`, `library`, `metadata`, `firmware`, `contentSource`,
`seenProtip`, `skipStartPage`, `allowContext`, `forceCrc`, `converted`.
The device model it works with is the one in `docs/DEVICE.md`: a unit has song slots and an instrument set; "sync" is a
list of slot changes written over DFU.

## Better route: the original pages in a modern browser, with our own plug-in behind them

VoiceOver works with the Mac app, which shows the same HTML pages in WebKit. So the pages are usable by a screen reader;
only the Windows host (Chrome 7, no accessibility tree) is the problem. The pages talk to the program only through
`rawPlugin()` (table above). A **shim** can serve those same pages, taken from the user's own installed copy and never
shipped in this repository, to a current browser or WebView2 on the local machine, with `rawPlugin()` replaced by a
small script that calls our Python code (library scan, conversion, device read, and, when it exists, sync). The original look
and flow stay for sighted users, and a screen reader gets a real accessibility tree. The Ctrl+T "Fake device" mode gives a
model for what a pretend unit has to report. Open questions: what each call returns exactly (the page scripts show it),
and the pages' use of 2011-era browser features, which a modern browser should handle.

## Plan, smallest safe step first

1. **Read-only device manager (possible now).** A wx window with labelled controls (each label created just before its
   control): device found or not, firmware bank versions, instrument set, the songs in each slot, and a "back up the
   whole flash" button. It uses `dfuprobe`, which cannot write.
2. **Library and conversion (mostly there).** Folder scan, import, conversion with progress, the existing manager and
   `compose` for songs, `pji` tools for instruments.
3. **Writing to the guitar.** Not yet understood: how the original builds a sync, where each slot's bytes go, and how
   the unit is told to commit. First read the Mac plug-in's `set_song` and write path (it has symbols), then write a
   fake device that records what would be sent, then a first real write only after a full backup and your go-ahead.
4. **Firmware update** (the unit is older than 1.02). Same order: understand the container and download steps, test
   against the fake device, then the real unit.
5. Editor, Beat This! import and the rest.

Steps 1 and 2 already give a screen-reader-friendly replacement for everything the original window can show; step 3 is
what makes it a replacement for syncing.
