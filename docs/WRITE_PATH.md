# How the original writes to the unit (Mac plug-in 1.8, 32-bit x86)

Read from the symbols and disassembly of `PaperJamzPlugin` (`Device::writeBlock_`, `writeAsset_`, `set_instrument`,
`USBClassDFU::dnload`, `DeviceAttributes::address_for_*`). **Confirmed by reading code; none of it has been run against a
unit by us.**

## Confirmed in the code

* **Transfer:** DFU_DNLOAD, request type `0x21`, request `1`, `wValue` = block number, `wIndex` 0, at most 4096 bytes per
  transfer (it throws "Attempted to send more data than transfer size limit" above that).
* **Block number = address >> 12**, the same convention as UPLOAD. Writes start on a 4096-byte boundary.
* **Padding:** the 4096-byte buffer is filled with `0xFF` before each read from the source file, so a short last block is
  padded with `0xFF`.
* **After every block:** one GETSTATUS; any status other than 0 throws "DFU status is not ok!" and the write stops.
* **After the last block:** a zero-length DNLOAD (the next block number), then one more GETSTATUS.
* **Progress:** a callback after each 4 KiB block.
* **No erase request** exists in the sequence; the unit must erase for itself.
* **Source of the bytes:** `writeAsset_` accepts only an asset that is a file on disk ("Asset not on file system"), opens
  it, and streams it to `writeBlock_`. A song or instrument that is already on the device is not rewritten if its locator
  is unchanged.
* **Where:** `DeviceAttributes::address_for_song(i)` is `base + i * stride` (attribute stride at +0x18) and
  `address_for_instrument(i)` is `base + i * stride` (attribute at +0x20). Out-of-range indexes throw "Attempt to access
  song/instrument position that doesn't exist on device".
* **Instruments** are written the same way by `set_instrument`, which checks the locator is on the device or on the
  file system.
* The attributes come from the unit's `PJPU` info block at 0x40000 (tag, version 1.0). **Our guitar's block is all
  0xFF**, and the code has an "Invalid firmware index!" path, so the original probably falls back to a table keyed by the
  firmware. We do not yet know that table.

## Not yet understood

1. **(Answered, see FIRMWARE_UPDATE.md: it is the "Interrupted Sync!" placeholder, and the real first block is sent last.)** In `writeBlock_` the first block is built differently: after reading it, the code fills a buffer with 0xFF and copies
   a 0xFE3-byte constant that starts with the bytes `PJSD 01 00 01 00 14 00 00 00 68 00 00 00 58 00 00 00`, then patches
   four bytes. It looks like the "empty slot" header, but how it is chosen is unread.
2. `set_song` / `set_songs` and `SyncDeviceOp::run`: the order (all songs, then instruments?), any index or table
   rewritten at the end, whether the unit is switched back to run mode and re-read to verify.
3. The attribute table for units whose info block is blank, and the erase granularity of the flash.
4. Whether GETSTATUS poll timeouts are honoured (the original appears to read status once and not wait).

## Observed in a full backup of one guitar (not read from code)

* The flash is 8 MiB. Instrument at 0x50000 (area 0x120000), song slots at 0x170000, 0x3A0000, 0x5D0000, stride 0x230000;
  everything below 0x50000 is boot data, the unit's ID, three firmware banks and an empty information block.
* Every file is followed by 0xFF up to the next 4 KiB boundary and then by older data, never by a blank slot (one slot still
  holds the tail of a song that was there before). So a write only replaces the blocks it sends: the flash is NOR, the unit
  erases per block (likely 4 KiB, not proven), and the app sends no erase request.
* **Confirmed by running it:** the unit accepts DNLOAD of 4 KiB blocks with an empty closing block and returns to normal mode; status was OK after every block; only the blocks sent changed (a 284-block instrument write changed exactly 284 blocks, the old data after it stayed). Instrument and song writes both played correctly.
* Songs can be longer than a slot (about four minutes): they run on into the next slots. Choosing a covered slot restarts the
  song. Writing into a slot that an earlier song runs into would cut that song, so the app must not.

## What exists in this repo

`app/core/writer.js` (JavaScript, simulated unit only) implements the rules above; see docs/APP.md.

`paperjamz/dfuwrite.py` implements the sequence above against a **fake unit** only. It refuses addresses outside named
regions, needs a whole-flash backup that covers the whole region, and reads every block back to verify.
The real-device path is deliberately not connected: it needs the unread parts above, a full dump, and your go-ahead.
`python -m paperjamz.dfuwrite plan FILE --addr 0x170000` shows what a write would do and touches nothing.
