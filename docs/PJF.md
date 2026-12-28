# Firmware container (.pjf)

Status: the header is read, the payload is not. Findings come from the three images in `firmware-3.zip`
(`pjsd.pjf` drums, `pjsg.pjf` guitar, `pjsm.pjf` microphone). Marked **[verified]** where the three files agree,
**[inferred]** where it is a reading of them, **[unknown]** where we do not know.

```
python -m paperjamz.pjf pjsd.pjf pjsg.pjf pjsm.pjf
```

## Header **[verified]**
Little-endian. `"PJFF"`, version 1, section count, header length (where the payload starts), then one metadata block per
section. Each block has seven fields: size (0x10000), a constant 0x2144DF1C, bank id (3, 4 or 5), device code, firmware
version text, build time, start offset. See the docstring in `paperjamz/pjf.py` for the exact layout.

| file | device code | version | built (UTC, assumed) | banks | start offsets |
|---|---|---|---|---|---|
| drums | C | 1.00 | 2011-04-10 04:51:36 | 4, 5 | 0x20000, 0x30000 |
| microphone | A | 1.00 | 2011-05-06 18:47:59 | 4, 5 | 0x20000, 0x30000 |
| guitar | B | 1.02 | 2011-07-08 23:38:02 | 3, 4, 5 | 0x10000, 0x20000, 0x30000 |

* The payload is exactly (section count) x 64 KiB in every file. **[verified]**
* Start offset = (bank id - 2) x 0x10000 in all seven sections. **[verified]** That they are flash or memory addresses on the device is **[inferred]**.
* The guitar carries one more bank (0x10000) than the drums and microphone. **[verified]**

## Payload
* High entropy in every 4 KiB block (about 7.99 bits per byte) and not zlib data. **[verified]** It is encrypted or otherwise scrambled; the method is **[unknown]**.
* Across devices large parts are identical at the same offsets: drum bank 5 and guitar bank 5 match in 56% of bytes, in long
  4-byte-aligned runs (one of 35,952 bytes from offset 29,548). Guitar banks 3 and 5 are almost the same. **[verified]**
  So the same transform with the same key is most likely applied to shared code in every device. **[inferred]**
* The equal runs are not aligned to 8 or 16 bytes, so this does not look like a block cipher with a larger block, and the
  non-equal parts share no more bytes than chance. Beyond that nothing is known. **[inferred]**
* Whether the device checks a signature or checksum before accepting an image is **[unknown]**. The header has no visible checksum field.

## What the host app does
`firmware-downloader.js` downloads `firmware-<n>.zip`, unzips it, and calls `setFirmwareInfo` and `checkFirmware`; the native
`UpdateFirmwareOp` sends it to the device. Whether the host reads these header fields (to compare the version) or sends the
file untouched is not yet traced. That is the next thing to read in Ghidra, together with a USB capture of a real update.


## Section checksums **[verified, all three shipped files]**
Each 64 KiB payload section ends with a little-endian standard CRC-32 (zlib polynomial) of the 65532 bytes before it:
7 of 7 sections across pjsd, pjsg and pjsm check out (`pjf.section_crcs`). The CRC covers the stored, scrambled bytes,
so it is an integrity check on the container and says nothing about the scrambling. The host app does the same check on
the device's firmware banks (`blockValid_`, 0x10000 bytes). No signature has been found in the container.
