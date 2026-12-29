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
| `fs.root`, `fs.append` | the library folder's path; add bytes to a new file under `Backups/` (never overwrites). More file calls come with the library |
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
