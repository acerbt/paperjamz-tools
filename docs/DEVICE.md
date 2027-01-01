# Device protocol (host side)

Source: the Mac 1.8.0 plugin (`PaperJamzPlugin`, i386), which keeps most of its C++ symbol names, read with a disassembler,
cross-checked against strings in the Windows 1.8 `PaperJamzPro.exe`. **[verified]** = read in the code, **[inferred]** = my
reading of constants and names, **[unknown]** = not yet traced. Nothing here has been tested against hardware.

## Transport **[verified]**
* Windows: WinUSB. Mac: IOKit (`USBDeviceOSX`). Vendor id `0x1A88`; product ids `0x000A` (microphone), `0x000B` (guitar),
  `0x000C` (drums). Those are the same letters as the device codes in the `.pjf` header.
* **Textbook USB DFU 1.1.** `USBClassDFU` builds these control requests, interface 0, at most 4096 bytes per transfer:

  | call | bmRequestType | bRequest | wValue | wLength |
  |---|---|---|---|---|
  | `dnload`   | 0x21 | 1 DFU_DNLOAD   | block number | length |
  | `upload`   | 0xA1 | 2 DFU_UPLOAD   | block number | length |
  | `getstatus`| 0xA1 | 3 DFU_GETSTATUS | 0 | 6 (status, 24-bit poll timeout, state, string index) |

* The host moves the device between the application and DFU modes (`enter_dfu_mode`, `enter_runtime_mode`, waiting for
  `appIDLE` or `dfuIDLE`). **[verified]**

## Mode changes **[verified]** (`Device::changeMode_`)
Target is appIDLE (0) or dfuIDLE (2). Loop: re-find the device by its saved path, GETSTATE (`0xA1`/5, wValue 0, wIndex 0,
wLength 1), then by state, sleeping 100 ms between rounds and giving up after 5000 ms
("Timeout waiting for device to get to dfuIDLE/appIDLE"):

| state | action |
|---|---|
| 0 appIDLE | done if that is the target, else DFU_DETACH (`0x21`/0, no data) |
| 2 dfuIDLE | done if that is the target, else DFU_DETACH (the unit resets) |
| 3, 5, 6, 7, 9 | DFU_ABORT (`0x21`/6) |
| 10 dfuERROR | DFU_CLRSTATUS (`0x21`/4) |
| 1, 4, 8 | wait |

A transfer that fails because the unit reset itself after DETACH is expected and swallowed. The app's GETSTATUS parser
assembles the 3-byte poll timeout big endian, where the DFU spec says little endian. Whether the unit keeps the same
VID/PID in DFU mode is **[unknown]**; the app looks the device up again by saved path, and the probe by VID/PID.

## Windows enumeration **[verified on the user's guitar]**
Device Manager shows the guitar as device type "Paper Jamz Pro", manufacturer WowWee, hardware IDs
`USB\VID_1A88&PID_000B&REV_0000` and `USB\VID_1A88&PID_000B`, i.e. the installed vendor driver is bound and the
product id matches the `.pjf` device code B.

## Windows driver **[verified: pjprodfu.inf from the installer, and the user's driver listing]**
The installed driver is `pjprodfu.inf` (WowWee, 2010-09-10, version 1.0.1.0, signed), class `PaperJamzClass`
({17a50c61-bd31-11df-b708-0017f2d956ef}, shown as "Paper Jamz Pro"). It is a stock **WinUSB** install (`Include=winusb.inf`,
service "Paper Jamz Pro Firmware") for `VID_1A88` PIDs 000A, 000B and 000C, with device interface GUID
{C79EE065-10A4-48fd-BE40-2D1617CDDBBF}. So libusb/pyusb can talk to it with no driver swap. WinUSB gives one program
at a time access to the interface, so "access denied" on the interface claim most likely means something else has it open.

## First real descriptors **[verified on the user's guitar, runtime mode]**
Manufacturer string "WowWee Group Ltd.", product "Paper Jamz Pro Guitar", bcdDevice 0000, one configuration with one
interface: class 0xFE, subclass 1, protocol 1 (DFU *runtime*; DFU mode would be protocol 2), no endpoints besides
control. DFU functional descriptor: attributes 0x0F (can download, can upload, manifestation tolerant, **will detach**),
detach timeout 60000 ms, transfer size 4096, DFU version 1.10. So the 4096-byte transfers in the app are the device's
advertised size. The first class request (GETSTATE) from libusb/pyusb was refused with "Access denied"; cause not yet
known (another process holding the device, or a driver other than WinUSB).

## First real status reply **[verified on the user's guitar]**
GETSTATE returned 0 (appIDLE); GETSTATUS returned `00 00 03 e8 00 00`: status OK, poll timeout bytes `00 03 e8`, state 0,
string index 0. The poll timeout is **big endian** (1000 ms), not little endian as the DFU spec says, which matches the
original app's parser. Passive reads work through pyusb/libusb with the stock WinUSB driver once only one handle is open.

## First mode switch **[verified on the user's guitar]**
`--enter-dfu` round trip worked: appIDLE -> DFU_DETACH -> (one I/O error, then the unit is absent for about two 100 ms
polls) -> dfuIDLE with the **same VID/PID 1A88:000B**; reading with UPLOAD works; DFU_DETACH from dfuIDLE -> (pipe
errors, absent) -> appIDLE again, about 0.7 s in total. The info block at 0x40000 read back **all 0xFF** on this guitar
(4096 bytes returned, status OK), so either the `PJPU` block lives elsewhere on this firmware, or it is only present
on some units; the read-path itself is fine. Next step is a full read-only dump to see where data actually lives.

## First full read of a guitar (first 4 MiB) **[verified unless marked]**
Read with `--dump` on a guitar that has never been updated by the user. Layout found:

| address | content |
|---|---|
| 0x000000-0x008FFF | scrambled data (entropy 7.6); no readable vector table, so no CPU identification from it |
| 0x008000 | readable tag `PJPI`, then u32 0, 0x100, 0x4000 (meaning unknown) |
| 0x00C000 | 4 KiB with a short ASCII unit id (a serial-like string; not recorded in this repo) |
| 0x010000, 0x020000, 0x030000 | the three firmware banks (64 KiB each); **each ends with a valid CRC-32**, same as the `.pjf` sections |
| 0x040000-0x04FFFF | erased. The `PJPU` info block the app looks for is absent on this unit; **[inferred]** it is written by the updater, so a never-updated unit has none |
| 0x050000 | instrument slot: a `PJIG` file stored **verbatim in `.pji` layout** (title "Superchunk"; our `pji.parse` reads it as is) |
| 0x170000, 0x3A0000 | song slots: `PJSG` files stored verbatim in `.pjs` layout, stride 0x230000 |
| 0x400000+ | not read yet |

* The per-product constants in the app's table are now read as **[inferred, consistent with this dump]**: for the guitar,
  instrument start 0x50000, instrument slot size 0x120000, song start 0x170000, song slot size 0x230000, 1 instrument, 3 songs.
  Drums: instrument size 0x60000, start 0x50000, 3 instruments, same song layout. Three guitar song slots end at
  0x800000 (0x170000 + 3 x 0x230000), so the flash is **8 MiB** **[verified: the full dumps are 8 MiB and the last song slot ends exactly at the end]**.
* 0x230000 bytes is about 4 minutes of 18.75 kHz IMA ADPCM in 256-byte frames, so slot size is the song length limit.
* Firmware: the device banks are word-for-word equal to the 1.02 `.pjf` sections over 57-73% of their words (runs of
  up to 11,000 words) and differ completely elsewhere (XOR of differing words has 7.98 bits/byte entropy). So the
  scrambling acts on each 32-bit word at a fixed position with no chaining, and this unit runs an older firmware.
  Algorithm still unknown.
* Slot B held a shipped song (`WhenDownComes_guitar`) byte for byte as far as read, so songs are written to the device unchanged.
* Nothing on this device area has a per-block CRC trailer at any block size from 256 B to 64 KiB; how songs are checked
  is unknown (maybe not at all).

### A user-converted song on the guitar (slot one) **[verified structure]**
Title/artist metadata only (no GUID, all zero), tables **unaligned** (no 4-byte padding), section order meta, events,
streams (shipped files: meta, streams, events), one event track with **zero events**, one audio stream: rate 18750,
4,506,992 samples (240 s), `nbytes` = samples / 2 exactly (continuous 4-bit data, not 256-byte frames), fifth header
field = samples - 5 (shipped files have 507 there). So user-converted songs carry audio only, which fits the manual's
statement that you can only play along with pre-installed songs. Codec **[verified against the source MP3 supplied by the user]**: the stream is plain mono IMA ADPCM (standard step and
index tables), **low nibble first, starting from predictor 0 / step index 0**, one continuous stream from 20 bytes after
the stream sub-header; decoded it correlates 0.999 with the source MP3 downmixed to mono and resampled to 18,750 Hz,
with SNR 25 dB. Properties of the converter, from this single song: level 0.626 (-4.1 dB) of the plain mono downmix
(close to 5/8; fixed gain or peak normalisation not yet distinguished), a steeper low-pass than ffmpeg's default
resampler (almost nothing above 8 kHz), audio starting 224 samples (12 ms) earlier than ffmpeg's decode, and 6,257
samples (0.33 s) of exact silence appended at the end (total length 4,506,992 = 16 x 281,687). A textbook IMA encoder fed
my own resampled reference reproduces only 39% of the stored nibbles because the input signal differs, so the exact
resampler is still unknown; the stored nibbles are consistent with the standard decoder over the whole stream. Whether
the guitar *plays* such a stream, and in which modes, is untested.
Leftover non-erased bytes follow the file inside the slot, so the app does not wipe the whole slot when writing.

## Probe
`python -m paperjamz.dfuprobe` (needs `pip install pyusb libusb-package`; see `paperjamz/dfuprobe.py`). Stage 1 is
passive (descriptors, GETSTATE, GETSTATUS). `--enter-dfu` performs the mode change above, then `--info`, `--read`, or
`--dump` read with UPLOAD only, and the unit is switched back afterwards. The module has no DNLOAD code and its
transfer layer refuses to send it. **Not yet run on real hardware.**

## Blocks and addresses
* `DFUReader` reads the device as a byte stream at a given offset, in 0x1000-byte pages: **block number = address >> 12** (16-bit wValue), one UPLOAD of 0x1000 bytes per block, each followed by GETSTATUS; any non-zero status is an error ("DFU status is not ok!"). `readBlock_` pre-fills its buffer with 0xFF. **[verified]**
* **Every block ends with a CRC32 of the bytes before it** (`blockValid_`: CRC32 over size-4 bytes, compared with the last 4). **[verified]** The CRC32 class has a table; which polynomial is **[unknown]** (almost certainly the usual one).
* **Info block at 0x40000** starts with the tag `PJPU`, u16 version 1, u16 0, then a strings table (firmware version and so on). **[verified]**
* Firmware banks sit at 0x10000, 0x20000 and 0x30000, matching the start offsets in the `.pjf` files. **[inferred]** (`getFirmwareInfo` reads 0x10000-byte regions and returns two validity/CRC pairs.)
* Per-product layout table (constants as passed to the product description, meaning of each is **[inferred]**):

  | product | tags | song slots | instruments | song area | instrument area |
  |---|---|---|---|---|---|
  | microphone | `PJSM` | 3 | 0 | start 0x50000, 0x290000 per slot? | none |
  | guitar | `PJIG` / `PJSG` | 3 | 1 | start 0x170000, 0x230000 per slot? | 0x120000, size 0x50000 |
  | drums | `PJID` / `PJSD` | 3 | 3 | start 0x170000, 0x230000 per slot? | 0x60000, 0x50000 each |

  The tags are the file signatures of the songs and instruments we already parse. 0x230000 bytes for a 4-minute slot is about
  9.5 kB/s, which fits 4-bit ADPCM at roughly 19 kHz. **[inferred; check against a real device]**

## What the host does
`Device` has `read_song`, `read_instrument`, `set_song(s)`, `set_instrument(s)`, `readBlock_`, `writeBlock_`, `updateBlock_`,
`writeAsset_`, `checkFirmware`, `getFirmwareInfo/Version`, `getProductInfo`. `set_songs` takes whole sets, with errors such as
"Song on device changed location, must specify a song from filesystem instead". Songs and instruments are therefore both
readable from and writable to the device over DFU. **[verified: names and strings]** What the device accepts is **[unknown]**.

## The page <-> plugin interface (for a reimplementation)
The HTML UI talks to a browser plugin through these methods **[verified]**: `convertFileToPJS`, `scanLibrary`,
`checkFirmware`, `syncDevice`, `initApp`, `getOSLang`, `getValue`, `setValue`, `removeFile`, `openURL`, `importFile`,
`hasAsset`, `getFileMetadata`, `getAsset`, `unzipFile`, `makePendingCalls`, plus events `onDeviceChange`, `onLibraryChange`,
`onSyncProgress`, `onSyncComplete`, `onDownloadProgress/Complete/Error`, `convertProgress/Complete`. A replacement plugin that
implements these can run the original pages, or a new accessible interface can call the same functions.

## Mac build facts **[verified]**
32-bit Intel only (i386, built against the 10.5 SDK), a 28 KB application executable plus the plugin; the UI is a WebKit web
view using the system WebKit; Sparkle updates with a DSA key, feed `PaperJamzProAppcast-osx.xml` in the same bucket as the
Windows and firmware feeds. Modern macOS cannot run it.


## Custom songs on the real guitar [user report, 2026-12-27]

The owner reports that the guitar **plays both the shipped songs and the song made by the original app's converter**
(the zero-event, continuous-ADPCM file in slot one). So the unit accepts an arbitrary song file written by the app's
import path, and the stream layout differs from the shipped one (one continuous stream instead of 256-byte frames).
Not yet tested on hardware: songs with events, songs built by `paperjamz compose`, Perfect Play, and any instrument
other than the shipped ones. See docs/COMPOSE.md.

## Getting past the original app's registration page

The app shows local HTML files from its install folder (`html/<lang>/1_splash.html`, `2_register.html`, ...). The
registration page uses a 2000s "custom form elements" script that sets every real `<select>` to `opacity: 0` and draws a
picture over it, so a screen reader or OCR sees no drop-downs. Submitting only checks that gender, country, language, year,
month and day are non-empty, then stores `registerInfo = "registered"` and `registerObj = {the six answers}` through the
plugin and goes to `3_success.html`. Nothing is required from the network (the mailing-list box is optional and the only part
that posts anything).

`python -m paperjamz appfix --language en ...` pre-selects the answers in those pages (and `--unhide` makes the real lists
visible); `--restore` puts the original files back. See `paperjamz/appfix.py`.
Where the plugin keeps these values is not confirmed; the exe contains the key `Software\Wowwee\Paper Jamz Pro`.
