# Desktop software notes (v1.8, Windows)

Notes from the installer and its HTML/JS UI. No firmware image was found in the installer.

* `PaperJamzPro.exe` is a Chromium Embedded Framework host with FFmpeg DLLs; the UI is HTML + YUI3 JavaScript.
  A native browser plugin (`<embed type="application/x-paperjamz">`) provides the device and file functions.
* Native methods called from JS: `getValue/setValue`, `initApp`, `scanLibrary`, `getAsset`, `unzipFile`,
  `removeFile`, `importFile`, `getFileMetadata`, `metadataMatches`, `convertFileToPJS`, `syncDevice(idx, ...)`,
  `checkFirmware`, `applyUpdate(local, dsaSignature)`, `getVersion`, `openURL`, `makePendingCalls` (polled every 250 ms).
  Callbacks: `onDeviceChange`, `onLibraryChange`, `onSyncProgress/Complete`, `onDownloadProgress/Complete/Error`,
  `convertProgress`, `convertComplete`, `onUpdateFail`, `addSongToLib`.
* Path ids: songs 0, instruments 1, updates 2, cache 3, firmware 4, metadata 5.
* Device JSON (see the UI's mock device): product name, serial, product id, `app1Valid/app2Valid` + CRCs (dual application
  images), version, `slotLengthBytes` = 0x200000 (2 MiB per song slot), three song slots, `songSignature`
  (`PJSG/PJSM/PJSD`), `instrumentSignature` (`PJIG/PJID`).
* Imported audio (mp3/m4a) is converted to a `.pjs` by the native code; catalogue songs also pass server-hosted
  chord metadata into the converter.
* USB: WinUSB INF, class "PaperJamzClass"; firmware-upgrade-mode hardware ids `USB\VID_1A88&PID_000A` (mic),
  `000B` (guitar), `000C` (drums). Normal-mode ids are not in the INF. Instruments power on over USB (mini-B) as well as 4 AA.
* Song/firmware services: an app-cast XML for firmware and the app, a songs API, and a lyrics CDN (hostnames are in the
  shipped `pj-namespace.js`). Not all of it is gone: the update feeds and at least some of the files they point to were still
  answering in December 2026 (the old S3 bucket answers 403 for both missing and private files, so only a 200 means a file
  exists). The songs API and lyrics CDN were not checked.
* The encoder lives in `PaperJamzPro.exe` (a decode/encode pair around `0x441B80` / `0x441C90`, driven by a
  song-encode loop at `0x429D90`); the `.pji` validator is near `0x4363B0`.
