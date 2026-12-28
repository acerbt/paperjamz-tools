# What changed between app versions

Compared: **1.2** (the earliest installer we have; `PaperJamzPro.exe` is a 128 MB NSIS installer, program built 2011-06-01)
and **1.8.0** (program built 2011-11-28). Facts below come from unpacking both and comparing; nothing was run.

## Identical
* **`libcef.dll`** (CEF 1 / Chrome 7, 2011-05-24) is byte-identical, so the embedded browser, and the missing accessibility
  tree, never changed. `resources/inspector/` (the WebKit DevTools pages) ships in both.
* **The driver package** (`pjprodfu.inf`, WinUSB) is identical.
* **Every shipped song and instrument in 1.2 is byte-identical to the same file in 1.8** (46 of 46), and all 46 rebuild
  byte for byte with our tools. The file formats did not change between these versions.
* The plug-in's operation classes are the same in both (`ScanLibraryOp`, `ConvertFileToPJSOp`, `ScanDevicesOp`,
  `SyncDeviceOp`, `UpdateFirmwareOp`, `AssetDownload`), as is the registration page's set of controls.

## Changed in 1.8
* **Content:** 1.2 ships 27 songs and 19 instruments; 1.8 adds `NeverComingBack_guitar/_microphone` and the instruments
  `all_your_phase_are_belong_to_us`, `nervous_synth`, `robot_revolution`.
* **Languages:** 1.2 has one set of pages (`html/`); 1.8 has `html/<en,de,es,fr,ja,nl>/` and a `getOSLang()` call.
* **Settings store:** 1.2 keeps `registerInfo`, `registerObj` and the other flags in the browser's `localStorage`; 1.8 adds
  `getValue`/`setValue` in the plug-in and migrates the old `localStorage` values the first time it runs
  (`html/js/global.js`). Also new: `removeSong`.
* **Robustness:** 1.8 adds "Interrupted Sync!" recovery and a message when "a PJP device is present but the driver isn't
  working"; 1.2's failure text instead prints device path details.
* The program is only about 11 KB larger; roughly 570 of its strings changed.

## Hidden developer overlay (both versions)
Ctrl+T on the main page toggles `#dev-overlay`: **Fake device** (`testMode()`), Reset flags, Toggle page links, Toggle Force
CRC Display, **Force firmware update**, **Enable context menu** (the page otherwise blocks right-click), and a
Content source choice (Production / Staging / Preview). "Fake device" gives the original app a pretend unit, which is a way
to exercise the app without hardware. What the fake device offers has not been looked at.

## Left in 1.2
`html/todo.txt`: "bulk uploader" and "keep tracks.php json output in line with CakePHP style", i.e. the song service was a
PHP/CakePHP site that returned JSON.

## What we have, and what is missing
* **Windows:** installers for every release from 1.2 to 1.8, the firmware images 1.0 to 1.2, and the update feed XML files.
* **macOS: only the 1.8 update package** (`PaperJamzProUpdateOSX.tar.bz2`). No full Mac installer and no earlier Mac
  release have been found. The update holds the application bundle and its plug-in (with symbol names, which is why the
  write path could be read there, see WRITE_PATH.md), the HTML/JS pages and Sparkle, but **no songs or instruments**
  (none are in the bundle; the shipped ones come from the Windows installer and are identical across versions).
* The Mac program is a 32-bit **i386** Mach-O. macOS dropped 32-bit programs in 10.15 (Catalina), so it cannot run on a
  current Mac, which is the "architecture mismatch" behind a rewrite.
* The Mac app displays its pages with Apple's **WebKit**, not the old embedded Chrome used on Windows. WebKit exposes
  an accessibility tree, and **VoiceOver is known to work with the Mac version** (reported by the project owner, from use).
  The pages and the plug-in interface are otherwise the same as Windows, so the pages themselves can be read by a screen
  reader; what breaks on Windows is only the 2011 browser engine that hosts them.
