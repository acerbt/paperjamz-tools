# How the original updates firmware, and how it writes in general

Read from the symbols and disassembly of the Mac plug-in 1.8 (`Device::checkFirmware`, `updateBlock_`, `writeBlock_`,
`blockValid_`, `getFirmwareVersion`, `UpdateFirmwareOp::run`). **Confirmed by reading code; none of the firmware part has
been run by us.** The song and instrument writes that use the same `writeBlock_` have been run (see WRITE_PATH.md).

## `writeBlock_` order (applies to every write: songs, instruments, firmware banks)  **[read in code]**
1. The first 4 KiB block of the file is **not** sent first. A **placeholder** goes to the first block instead: an empty
   song header (4,067 bytes, then 0xFF) whose title is "Interrupted Sync!" and artist "Unknown", with its first four bytes
   replaced by the device's own file signature (`PJSG` for a guitar).
2. Blocks 1..n are sent in order, status checked after each (non-zero stops with "DFU status is not ok!"), progress per block.
3. Then the stream is rewound and the **real first block is sent last** (the commit), then a zero-length DNLOAD ends it.
   So an interrupted write leaves a slot that holds the "Interrupted Sync!" song (or, for a firmware bank, a bank whose
   CRC-32 fails), never a new header over a half-written body.
Our JavaScript writer (core/writer.js) now follows this order with its own minimal placeholder (core/placeholder.js, title
"Interrupted write"). The hardware-confirmed writes used the earlier order (real first block first); the new order is simulator-tested only.

## `Device::checkFirmware(path, force)`  **[read in code]**
Called by `UpdateFirmwareOp::run` with `<song signature>.pjf` (so `PJSG.pjf` for a guitar) from the firmware folder.
1. Parse the `.pjf`. Put the unit in DFU mode.
2. `getFirmwareInfo`: validity and CRC of the two application banks (app 1 = bank 4 at 0x20000, app 2 = bank 5 at 0x30000),
   each checked by `blockValid_` = read the 64 KiB bank and compare its trailing CRC-32.
3. **Repair:** any application bank (type 4 or 5) the unit reports invalid, and that the file has, is written first.
4. **Decide:** update if `force`, or the unit reports no firmware version, or the file's version text compares greater than
   the unit's (a string comparison).
5. **Update:** write the file's blocks of types 3, 4, 5 in that order (0x10000, 0x20000, 0x30000; type 3 exists only in the
   guitar file), skipping 4 or 5 if step 3 already wrote them.
6. `setFirmwareVersion_`: write the version strings into the **information block at 0x40000** (`PJPU`, 1.0, strings table).
   **[inferred from the code's constants; the end of this function was not read]**
7. Switch the unit back to normal mode. Returns whether anything was written.
No signature check was seen in this path; the DSA signature belongs to the application's own updater. Only CRCs are used.

## What this means for our unit  **[inference]**
* The information block at 0x40000 is blank, so `getFirmwareVersion` fails and the original treats the unit as "needs update"
  whenever it has a `.pjf`. The blank block is a factory state (firmware older than 1.02 never wrote it), not damage.
* The host sends the file's payload bytes as they are (`updateBlock_` hands the payload pointer straight to `writeBlock_`), and
  the unit's flash holds the same scrambled words as the files (57 to 73 percent word-for-word equal to the 1.02 file). So the
  scrambling is **not** done by the host: the unit (or its chip) applies it when it reads the flash.
* The existence of a "repair an invalid application bank" step suggests the unit's DFU mode survives an invalid bank (the
  DFU code is outside 0x10000..0x3FFFF), so a failed write should be recoverable by writing again. Not tested.

## Plan (nothing below touches a unit until you say go)
1. **Done (simulator):** `core/writer.js` follows the original's order. The placeholder is built by us; the original's 4 KB
   constant is WowWee's data and does not go in the repository.
2. Add a firmware planner against the simulated unit: only banks 3 to 5 (0x10000 to 0x3FFFF), only a `.pjf` whose device
   code matches the unit, section CRCs checked before sending, a full backup first, the original's order and repair rule,
   read-back verification, and a restore plan from the backup.
3. Firmware source: the update feed XML and the zip it points to, or a `.pjf` the user supplies. Section CRCs are verified in
   both cases.

## What the third backup shows about the scrambling (2026-12-29; analysis only, nothing solved)

The user's guess: the transform is something cheap, since the unit is ready in under a second. Measurements on the firmware
banks (0x10000, 0x20000, 0x30000) and the boot area (0 to 0x8000) of a full backup; **[measured]** unless marked.

* Only **bit 0 and bit 16 of each 32-bit word** have a visible, position-dependent bias, and it repeats with a **period of 8 words**.
  Every other bit is balanced at every position. A strong cipher would leak nothing, so this looks like a cheap per-position
  transform (an addition or XOR with a position-dependent value) applied to data whose least significant bits are skewed.
* **Banks 1 (0x10000) and 3 (0x30000) are word-for-word identical from bank offset 0x70E4 to the end (9152 words)** and different
  before it. **The boot area and bank 2 are identical from 0x70E4 to 0x7FFF** and mostly different before it (12% of words equal).
  The same start offset in both pairs, and the banks being identical at the same offset in different banks, means the
  transform depends on the offset inside the image, not on the absolute address or the bank. **[measured]**
* In the identical region, the stored words of bits 0 and 16 are exactly periodic (period 8 words, linear complexity 6 and 7),
  while the other 30 bits have no short linear recurrence (linear complexity about half the length, full GF(2) rank), no
  constant difference at any lag up to 200 words, and are not an LCG. So it is not a plain LFSR or LCG. Repeated word values in that
  region fall at lags of 512, 1024, 2048 and 4096 words and, at lag 1024, only between page 8 and 9, 10 and 11, 12 and 13, 14 and 15
  of the bank: the key (or the data) is shared across page pairs. **[measured; what it means is not known]**
* Not scrambled: the `PJPI` tag at 0x8000 and the information area at 0xC000.
* Not yet known: the processor, so there is no known plaintext. The most useful single fact would be the chip's part number (it
  fixes the instruction set and the vector table that would give known plaintext), or a dump of the same firmware in the clear.
* Ideas not yet tried: whether the key is shared between the guitar, drum and microphone images (the three `.pjf` files
  would show it); testing additive against XOR keys using the 16-bit halves; matching code structure once an instruction set is guessed.

### Across products and versions (same date) **[measured]**

* The guitar's bank 4 and the drums' bank 4 are word-for-word identical from page 7 (about 0x70E4) to the end (79% of page 7, 100%
  of pages 8 to 15), and so are the guitar's bank 3 and bank 5 against the drums' bank 5. The first 13% of page 0
  (186 words, about 744 bytes) is identical in **all three products**, including the microphone, which otherwise shares
  only those words. So the transform is the same for every product and every unit: no per-device key, and the unit's own
  flash holds the same words the updater's `.pjf` holds (57% to 73% equal against v1.02).
* With ten images under one position key, bits 0 and 16 are the only lanes whose values agree more than chance across images at
  the same offset (majority share 0.74 and 0.71, against 0.625 for chance). The other 30 lanes show no skew at all, which a
  plain XOR with a per-position key would not hide (code has skewed bits). So the transform mixes bits within a word, for
  instance an addition or multiplication by a position-dependent value per 16-bit half, where only the lowest bit of each half
  stays a simple function of the plain bit.
* Differences between v1.02 and the older flash version (5.5% of halfwords equal before 0x70E4) look random under both
  subtraction and XOR: the code moved, so aligned words are not comparable edits.
* Idea that costs nothing: the unit's USB descriptors (device, configuration and the DFU functional descriptor, plus any
  string descriptors) might name the chip family. Windows' USBView or `usbview`-style tools show them without writing.
