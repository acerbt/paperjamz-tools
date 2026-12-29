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
Our JavaScript writer (core/writer.js) sends the real first block first. It worked on the guitar, but it is less safe on
interruption than the original's order: see the plan below.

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
1. Make `core/writer.js` follow the original's order (placeholder first, real first block last). The placeholder is either
   built by us (a minimal valid song titled "Interrupted write") or read from the user's own installer; the original's 4 KB
   constant is WowWee's data and does not go in the repository.
2. Add a firmware planner against the simulated unit: only banks 3 to 5 (0x10000 to 0x3FFFF), only a `.pjf` whose device
   code matches the unit, section CRCs checked before sending, a full backup first, the original's order and repair rule,
   read-back verification, and a restore plan from the backup.
3. Firmware source: the update feed XML and the zip it points to, or a `.pjf` the user supplies. Section CRCs are verified in
   both cases.
