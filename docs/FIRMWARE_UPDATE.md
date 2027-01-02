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

## Round 2: attacking the transform (scripts in `tools/fw/`, all read-only)

`tools/fw/fwload.py` loads the three `.pjf` files and the flash banks from a folder (`PJ_FW_DIR`); `t1_lsb.py`, `t2_key.py`,
`t3_gen.py` reproduce every number below. Nothing is written to a unit and no image is stored in the repo.

### Bank roles **[measured]**
* A `.pjf` section's `bank` field maps to flash as `(bank - 2) * 0x10000`: bank 3 = 0x10000, bank 4 = 0x20000, bank 5 = 0x30000.
  In every `.pjf` seen, banks 4 and 5 are the **same image** (identical statistics), so there are two app copies and one
  different image at bank 3 (the guitar only; the drum and microphone files have banks 4 and 5 only).
* Guitar bank 3 (v1.02 `.pjf`) against the unit's bank at 0x10000: 4417 of 16384 words differ, in 55 runs, all below word
  5123 (0x4FEC) except the last 5 words (the CRC). Pages 5 to 15 are 99.5 to 100% identical. So the image is about 21 KiB of content followed by a tail that does not
  change between versions. Differing runs at words 4853, 4981 and 5109 (stride 128 words, 14 words each) look like
  records of a table. The differing words show no small XOR or subtraction differences (mean popcount of the XOR 15.9 of 32).

### Both special lanes are a fixed periodic key over a constant tail **[measured]**
* In the shared tail (words 7225 to 16382 of a bank) lane 0 and lane 16 are **exactly** periodic: the share of ones per
  class (word index mod 8) is 0.00 or 1.00 in 8 of 9 images (0.01 and 0.99 in the guitar's v1.02 banks 4 and 5). Lane 0 per
  class 0..7 is 0,0,1,1,1,0,0,1; lane 16 is 1,0,1,1,1,1,0,1. These are the same in guitar, drum and the unit's flash.
* In the code part (words below 7225) the same class pattern appears with a 70/30 bias: the lane values equal the tail pattern
  about 68% of the time (lane 0) and 81% (lane 16) in app images, 43%/51% in the microphone (its plaintext is not skewed that way), and about 79% (lane 0) in bank 3.
  Removing the periodic pattern leaves lanes 0 and 16 mostly 0 (ones share 0.14 to 0.32), so **the model "stored = plain XOR key,
  with a key whose lanes 0 and 16 are periodic with period 8 words" fits all 11 images**. It also explains why only those
  two lanes show bias: the other 30 lanes of the key are not periodic, so they hide the plaintext's skew.
* This **disfavours** the affine model `y = (a*x + b) mod 65536` with odd `a` and even `b` as the *whole* story: that map leaves
  the least significant bit equal to the plaintext's, so the stored LSB would carry the plaintext's own statistics with no
  period-8 key. The observed LSB follows a period-8 key in every image whatever the plaintext. It does not rule out an
  odd `a` with an odd `b` (which flips the LSB), but then `b` would have to be periodic in its lowest bit only.
  The affine coefficients themselves cannot be solved from one ciphertext per position; they need known plaintext. **[inconclusive]**
* **Correction of an earlier statement:** the tail is not a "shared library" that is the same plaintext in every image; lane 0 and 16
  being constant over the whole tail says the plaintext there is constant in those lanes (most likely padding), while the other
  lanes still contain pseudo-random-looking words, so the tail stored words are very probably *the key stream itself*
  (plaintext fill XOR key). That is a **hypothesis**; there are no known values to confirm it.

### The key stream in the tail **[measured; what generates it is unknown]**
* 9158 tail words, 8616 distinct (a random 32-bit stream would give about 9158). Whole-word equalities exist only at lags
  of 512 (82 pairs), 1024 (229, only between pages 8/9, 10/11, 12/13, 14/15), 2048 (56) and 4096 (168, only from pages 8 to 11 to 12 to 15).
  When the high halves are equal the low halves are equal too (P both 5.5% against 0.6% for independent halves), so these are
  whole-word coincidences, not independent half-word ones. That favours real repeated content inside the tail or key
  structure that is shared by page pairs; it cannot be told apart without a crib.
* The key is not affine over GF(2) in the index bits (XOR delta for flipping index bit j has a top-share of 0 to 5%), nor
  additive (same for subtraction), so it is not a sum or XOR of per-bit contributions.
* Not a cheap hash of the index: CRC-32 (LE and BE, index and byte offset), FNV-1a, MurmurHash3 finalizer, Jenkins one-at-a-time,
  Fibonacci hashing and `i*i` all give at most 1 matching word of 9158 against a constant XOR or addition. Not an LCG of the
  common constants (0 of 400 triples), no successor determinism (471 of 8615 distinct values have two different successors),
  and not a Mersenne Twister window for seeds 0 to 4095.

### What the 744-byte common prefix can and cannot do
* All three products share the first 47 words exactly, and most of the next ~80 (mic = guitar = drum equal at 129 of the first 186
  words). Words 47 to ~130 are mostly shared with small gaps. That is a startup block (vector table and runtime setup) built from
  the same library in all three products. With the key unknown, plaintext cannot be read from it, and I did not
  find a vector-table shape to test an ARM or other instruction set against. **[no finding]**

### USB descriptors and the chip
* The repo already reads them (`python -m paperjamz.dfuprobe` is passive; `docs/DEVICE.md` has the first real dump). Nothing in
  it names a chip: manufacturer "WowWee Group Ltd.", DFU 1.10, attributes 0x0F (will detach), detach timeout 60000 ms, transfer
  size 4096, class FE/01/01 in runtime mode. DFU on a chip-on-board part is usually a vendor-written class driver, so the
  descriptors do not identify the silicon. To capture a complete dump on Windows without writing anything: close the Paper Jamz
  app, plug the unit in, and run `python -m paperjamz.dfuprobe` (passive), or use USBView from the Windows SDK and save the text.
  The VID 0x1A88 is not used to infer a vendor.

### What we need before choosing an emulator
* **Required, in order of value:** (1) one firmware image in the clear (from a vendor SDK, an earlier unencrypted release, or the
  original app's updater sources if a version ever shipped them unscrambled), or (2) the chip's part number. Either gives
  a crib or an instruction set. With a known instruction set, the 744-byte prefix and any fixed headers become cribs, and
  the key lanes can be recovered position by position where the plaintext is guessable.
* **Candidate frameworks once the CPU is known:** Unicorn or QEMU for ARM and similar cores; MAME-style cores for 8-bit/16-bit
  micros; Renode if the part is a known Cortex-M or Zynq-style SoC. A memory map would need: boot ROM and flash windows (this
  device maps bank 0 at the boot area, banks 1 to 3 at 0x10000, 0x20000 and 0x30000), RAM size, a USB device controller
  (DFU runtime and DFU mode, VID 0x1A88), SPI or parallel access to the 8 MiB NOR flash (the unit's flash holds the songs and sounds),
  an audio codec or DAC, the strum/fret sensors and the mic ADC. Hardware accesses to intercept: USB endpoint control,
  flash erase/program, timers, GPIO for the buttons and the DFU entry check, and the boot-time checks of the bank CRCs.
  No emulator is chosen until the CPU is known.

### Where this leaves the goal
No decoded bytes yet. The next experiments that can still move things, none of which touch a unit:
1. Check the other CRC: the last word of each section is a CRC-32 of the scrambled bytes. If a bank's *last* sections hold a short
   unscrambled trailer, it is a crib for a few words.
2. If a clear firmware turns up anywhere (an older updater, a different Paper Jamz product, a dump from a similar toy from the same chip family), pair
   it with the scrambled image: one matched pair gives the whole key for those offsets, which would settle XOR against
   additive immediately.
3. Compare more banks per offset: every extra firmware version at the same offset narrows a per-position key once a plaintext model exists.

## Round 3: self-clues (scripts `tools/fw/t4_coupling.py`, `t5_decoders.py`) **[measured]**

1. **Padding.** Guitar bank 3 follows the same exact lane 0/16 class pattern from word 5125 (where its content stops) to the end,
   and is word-identical across versions there, so it is padding in the same position key. In the app banks the pattern starts at
   word 7225. So every bank has content, then constant-in-lanes-0/16 words, and the key at a given offset is the same in every bank, in boot and in
   all three products (**no reset at a bank boundary**; banks 1 and 3 are identical from 0x70E4 and boot equals bank 2 over 0x70E4 to 0x7FFF).
   What the fill value is cannot be told: lanes 0 and 16 are consistent with either 0 or all-ones, and the other 30 lanes
   are indistinguishable from random in all cases. **[padding: strongly supported; value: unknown]**
2. **The two 16-bit halves are not independent.** Between two versions (guitar v1.02 vs old flash, and guitar vs drums), among
   4412, 6825 and 7075 changed words in the code part, **0 words changed in only one half** (independent halves would predict ~1700, ~380
   and ~150). Any change to a word changes both halves. So per-half models (affine y=(a*x+b) mod 65536 per half, or per-half
   XOR/add/rotate) cannot be the whole transform; the word is mixed as a unit (a 32-bit operation, or a Feistel-like step
   that couples the halves). Changed words differ in each of lanes 1..15 and 17..31 about half the time (0.49 to 0.52, full avalanche; popcount mean
   15.9) but lane 0 only 37% to 39% and lane 16 only 46% to 47%: lane 0 is not mixed (stored lane 0 is plain lane 0 XOR the period-8 key bit),
   lane 16 is mostly unmixed. **This rules out plain XOR with any key and plain per-word addition of a key
   if the plaintext is sensibly structured (a changed bit would stay local).**
3. **Padding as a key oracle fails.** At words 5125..7224 the app banks hold content where bank 3 holds padding. Decoding by
   XOR, 32-bit subtraction or per-half subtraction against the padding gives random output (byte entropy 7.97 to 7.98, no lane skewed
   beyond 0.15) for every pairing (v1.02, old and drum against bank 3 v1.02 and old). A bit-by-bit search for a constant odd
   multiplier K^-1 (so that K^-1*(y - pad) has skewed low lanes, 32-bit and per half) scores no better than uniform random words (best 1.21 vs null 1.16 to 1.24 for 32 bits). **So no
   `y = K*x + b_i` or `y = K*(x ^ b_i)` with a position-independent odd K and a position-only b_i.** Position-dependent
   multipliers or nonlinear rounds remain possible.
4. **Page structure.** Stored words repeat across page pairs 8/9, 10/11, 12/13, 14/15 (and 8-11 against 12-15) in 5.5% to 14% of positions
   and never in the odd pairings 9/10, 11/12, 13/14 (XOR of paired words zero-biased only in the former). So the key at an offset very likely
   does not depend on index bit 10 (and bit 12 for pages 8 to 15), while it does depend on the low 9 bits; the repeats are equal plaintext under an equal key.
   That would make the tail contain **real repeated data**, not just fill. **[hypothesis; not separable from fill without plaintext]**

### What can and cannot be identified without known plaintext
* **Identifiable from ciphertext alone** (done): the transform is a fixed function of the offset inside the image (same for every product, unit and bank); words
  are the unit of mixing; lanes 0 and 16 carry plaintext XOR a period-8 key and are not mixed; the padding start
  of each image; which regions of two versions are byte-identical.
* **Not identifiable without a crib:** the key bits of lanes 1 to 15 and 17 to 31 (XOR versus add versus multiply), the plaintext
  fill value, and any code-level meaning. Each extra ciphertext-only comparison between versions only tells us *where* plaintext
  differs, never *what* it is. The one place a guess could become a crib: padding is probably constant 0x00000000 or 0xFFFFFFFF;
  with the tail words being K_i(c), that tests any candidate generator `K_i(c)` directly over 9158 words (already run for the common cheap generators, no hit).
* Consequently the next thing that could work is a **search over structured models** against the padding words, using the facts above (word-mixing, lane 0 and 16
  unmixed, key independent of bank and index bit 10): small Feistel networks with a position-derived round key and lane-0-preserving round
  functions. The search space is large and I have not run it.

## Round 4: the key is a small table indexed by a few address bits (scripts `tools/fw/t6` to `t13`) **[measured unless marked]**

> **CORRECTION (Round 5, below): items 3 and 4 of this round are retracted.** The "recovered relative key table" and the
> "repeated pad word" were artifacts of how the key differences were selected. Items 1 and 2 (the key uses a small set of index
> bits; no mixing within a class) were re-checked and stand, with one fix: the key also depends on absolute word-address bit 14.

**This replaces the Round 3 conclusions that the word is "mixed as a unit" and that Feistel or ARX models are the next step.**
Those conclusions came from comparing two *versions* of code, where the plaintext differs everywhere, so full avalanche there says
nothing about the cipher. Inside one image, the data say the opposite.

1. **Which index bits the key uses** (`t6`, `t8`). Over every pair of word positions in guitar bank 3's tail (words 5125..16379), the 817 equal-word
   pairs and about 2400 pairs within Hamming distance 5 *always* differ only in word-index bits {4, 5, 6, 9, 10, 11, 12}
   and are *never* separated by a flip of bits {0, 1, 2, 3, 7, 8, 13} (zero equal pairs for each of those single flips, in all
   images). So the key at a word depends on index bits **{0,1,2,3,7,8,13} only: 128 classes**. Bit 13 is the highest bit a 64 KiB bank can show;
   bits 14 and above are untested (the boot image is only 36 KiB, and bank-to-bank equality says nothing about them).
2. **The cipher does not mix within a class** (`t9`, `t10`, `t7`). Inside a class there are 591,641 word pairs; 589 of them differ in exactly one
   bit (lanes 5, 6, 11, 12, 21, 22, 23, 26, 27, 28, 29), 460 in two bits and 342 in three, where chance gives 0.02, 0.2 and 2.2.
   Across classes, 0 of 62.7 million pairs differ in one bit. A strong mixing cipher cannot keep near-duplicate plaintext close, so
   **Feistel, TEA/XTEA, ARX and multiplicative models are ruled out for this data** (for words in these classes). What remains is
   `stored = L(plain) XOR K[class]` with L linear (the identity or a bit permutation) and K an arbitrary table.
3. **Key differences between classes are recoverable** (`t13`). If the same plaintext word occurs 2 to 4 times in every class, the XOR of
   stored words from classes a and b repeats n_a x n_b times at the value K[a] XOR K[b]. That is what the data show: the most frequent
   XOR for a class pair repeats 4, 6, 8, 9, 12 or 16 times in 6,592 of 8,128 class pairs (the histogram is the product table of 2, 3 and 4),
   and **40,084 of 223,112 supported triangles close exactly (K[a]^K[b], K[b]^K[c], K[a]^K[c]); chance is about zero**. Taking class 31 as pivot gives
   relative keys for 109 of 128 classes. The decoded tail then has lanes 0 and 16 equal to 1.00 for every word (previously period 8 only), the
   word 0x3e57ae5f 265 times (with one-bit variants 13 times) and every other word looks random. The table is not an affine function of the class bits (no
   repeated K[c]^K[c^bit]).
   The recovered keys are derived key material for a *copy of the user's own unit*; they are **not** in the repo. `t13` regenerates them
   (it writes `/tmp/keytable_pivot.npy`).
4. **What is still undetermined.** (a) The global XOR constant: the keys are known only relative to the pivot, so the decoded words are `plain XOR C`
   with C unknown. If the repeated word is the padding 0x00000000, C = 0x3e57ae5f; if 0xFFFFFFFF, C = 0xC1A851A0. Both fit lanes 0 and 16 (constant 0 or 1).
   (b) The other ~9,400 words of the tail decode to random-looking words, and decoding the code regions with the same table leaves every lane except 0 at 50%.
   So after this layer there is either a second layer (compressed or otherwise coded code) or an unskewed plaintext. **I have not recovered readable code or
   data; the first layer is identified, and the plaintext under it is not.** (c) The 19 classes without support (no repeated word in common) and bit 14 and above.
   (d) Whether L is the identity: lane 27 and the others single-bit leakage suggests few lanes are permuted, but a permutation of lanes inside the same
   groups would not show in these counts.
5. **Why version diffs looked like avalanche:** XOR with the same key cancels, so version differences are plaintext differences; the code plaintext has
   no skewed lanes (all 0.50 except lane 0), so differences are dense, and zero single-half changes means changed words change entirely. That points
   to code that is compressed or already coded, not to a mixing cipher.

### What can and cannot be identified now
* **Done from ciphertext only:** the key's address bits, the number of key states (at most 128 for bits 0 to 13), all relative key differences for 109 classes, the existence of a repeated plaintext word.
* **Needs a crib:** the global constant C (one guess to check: pad is 0x00000000 or 0xFFFFFFFF; a second independent check is the unit's blank 0x40000 block or any plain region
  of the same flash read through the same transform), L (is it the identity), and the 19 missing classes.
* **Next experiment (offline):** decode the *boot area and bank 1/2/3 code* with the table for both C candidates, then check for a vector table or
  a recognisable instruction mix; if the plaintext is compressed, test the decoded stream against LZ-family headers and entropy by region.
  Also extend the recovery to the 19 missing classes by pairing against classes that share a repeated non-pad word.

## Round 5: validation of the key table, which failed **[measured]** (scripts `tools/fw/keytable.py`, `t14_validate.py`, `t15_distinct_support.py`)

* **The Round 4 key table is not real.** It was built by taking, for each class pair, the most frequent XOR between stored words. Every
  pair of repeated words contributes the same count (2 x 2 = 4, 2 x 4 = 8, and so on), so the "mode" was effectively an arbitrary tie, and the
  "pad word occurs 265 times" count was circular (each class's key was chosen so that one of its repeated words became that word).
  The tests that should have caught it: applied to positions that were not used for fitting (5,049 words with matching lanes 0/16,
  38,190 decoded words in all), **0 decode to the supposed pad word** (and the Hamming distance distribution is the binomial one).
* **Why distinct-pair support also fails (`t15`).** 5,454 of 8,128 class pairs have two distinct word pairs with the same XOR, against 173 expected by chance.
  That is not evidence of a key difference: if two classes both contain word pairs with the same internal difference (the same single-bit
  differences recur in 76 classes, e.g. 0x08000000), then (va, vb) and (va ^ d, vb ^ d) give the same XOR for *any* va and vb.
  The structure in the plaintext data creates the agreement. Cross-class key differences are **not identifiable** from these repeats. They would need
  plaintext that is the same in two classes, and the data only repeat at lags that stay inside a class.
* **A correction to earlier claims about banks.** The scrambled tails fall into two families that never agree with each other (0.000
  equal words) and agree inside a family (0.98 to 1.00): family A = the images at 0x10000 and 0x30000 (flash banks 1 and 3, guitar `.pjf` bank 3),
  family B = the boot image, the bank at 0x20000, and the guitar and drum app images (`.pjf` banks 4 and 5). In family A the bank's content is
  different at 0x10000 and 0x30000 and only the tail agrees. So the stored words depend on **absolute word-address bit 14** (byte bit 16),
  and not on bit 15 (0x10000 against 0x30000, and the boot image against 0x20000). The earlier statements that the transform
  "depends only on the offset inside the image and is the same for every bank" are wrong for bit 14. Pooling the two families by offset (as `t14` did) mixes two different
  keys, which is another reason the pooled results are not usable.
* Across the two families at the same offset the XOR of stored words is 0 in lanes 0 and 16 and random in the other 30 lanes (9,105 distinct values in 9,155
  positions), with no per-class pattern. So bit 14 leaves the period-8 lanes alone and changes everything else without a visible structure, if the tail plaintext is the same.
* **Status:** no decoded firmware exists. What stands: (1) stored lanes 0 and 16 are plain XOR a period-8 key (the same in both families); (2) the other 30 lanes are keyed by word-address
  bits {0,1,2,3,7,8,13,14} (256 classes) and are XOR-like inside a class (Hamming-close plaintext stays close); (3) the class keys themselves are **unknown**, and
  the existing images cannot give them without a plaintext crib. Plain bits 0 and 16 of every word can be decoded up to one unknown constant each,
  and nothing else.
* **What would actually validate or produce a key:** an image whose plaintext in some class is known. Candidates: a firmware update that changes one known thing,
  the unit's own boot sequence observed over USB if the boot area is ever exposed, or any plain copy of the first 744 bytes shared by all three products.
  Known-plaintext attack on the class keys then needs only one known word per class and bank-parity family (256 words).

## Round 6: what the bank-to-bank comparison rules out (scripts `tools/fw/t16_keydiff_pure.py`, `t17_lane_graph.py`) **[measured]**

Inputs: the `.pjf` section pairs for bank 4 (0x20000) and bank 5 (0x30000) of the guitar and the drums, and the unit's old
flash at the same two addresses. Banks 4 and 5 hold the same plaintext as far as can be told: the set of positions where guitar
equals drums is the same in both banks (9,140 positions, zero in only one), and bits 0 and 16 of `bank4 XOR bank5` are 0 at all 16,380 words, in code as well
as in the tail.

* **Pure XOR with a position-and-bank key table is rejected as the whole transform.** If `stored = plain XOR K[bank][class]` and the plaintext is the same
  in both banks, `D = bank4 XOR bank5` would equal `K4 XOR K5` and would be identical for the guitar, the drums and the old flash at every
  position. Instead, wherever the guitar and drum plaintext differ (7,240 positions, including 165 in the tail and 72 in the first 200 words),
  `D_guitar == D_drum` at **0** of them, and each of the 30 lanes other than 0 and 16 agrees only 50% of the time (lane by lane,
  three product pairs). Addition (32-bit, per 16-bit half) fails the same test (the equal-share table is identical to XOR's).
  So **no lane other than 0 and 16 is a data-independent keyed lane** across banks.
* **Near-duplicates do not carry across banks.** For 1,596 position pairs in one key class that are within 5 bits of each other in bank 4,
  1,450 have a large difference in bank 5 (popcount about 15), and the same stored difference is never repeated. If the same plaintext were
  XORed with different keys, the stored difference would be the same in both banks. So either the two banks hold different plaintext at those positions
  (while keeping the same equality pattern, lanes 0 and 16, and the shared-prefix), or bank 5 is a nonlinear position-dependent bijection of bank 4's stored words.
  **I cannot yet tell these apart.** The within-bank leakage (Round 4, items 1 and 2) therefore describes the near-duplicate structure of the *plaintext or of one
  stage*, and is not a model of the cipher.
* **Lane participation in near-duplicates (`t17`).** Of 2,247 near pairs (1 to 6 bits), the lanes involved are far from uniform: 26 to 29 (615 to 886
  each), 11 and 12 (427, 527), then 5, 6, 21 to 24, 30 and 31; every other lane about 80 to 120 (the multi-bit background). The common masks
  are 0x08000000, 0x04000000, 0x18000000, 0x20000000, 0x10000000 and 0x0c000000. Whether that is a plaintext field layout or a property of the cipher is not decided.
* **Low-bit stream (lanes 0 and 16).** Stored, identical in both bit-14 families and in every bank pair (`bank4 XOR bank5` is 0 there): by word index mod 8,
  lane 0 = 0,0,1,1,1,0,0,1 and lane 16 = 1,0,1,1,1,1,0,1, starting at word 0 of a bank, in every image. These are the stored values over regions whose plaintext is constant in those
  lanes, so the key stream is this pattern up to one unknown constant bit per lane (a global complement); it does not change between firmware versions
  or products. This part is **solid**.
* **Bit 14.** Bank pairs 0x10000/0x30000 share a tail and 0x20000/boot share a different one. That is consistent with the key (or the bank content) depending on word bit 14; the nonlinear
  relation between the two banks above says the dependence is not a simple XOR of a bank key.

### Identifiability (what ciphertext alone can and cannot give)
* For any model `stored_i = f_i(plain_i)` with a bijection `f_i` per position (a table or an arbitrary function), replacing `f_i` by `f_i o g_i^-1` and the plaintext by `g_i(plain_i)` for any
  position-wise bijection `g_i` reproduces every observation exactly. So from ciphertext alone the only things that are determined are what any such change preserves: **which words
  are equal** across images at the same position, the lanes that pass through unchanged (0 and 16, with a period-8 pattern), and structure that a given
  model class forces (for example "XOR-only" forces `D` to be the same across products, and the data reject it). Without a prior on the plaintext, no key, table or round function can be recovered.
* A prior that would break the ambiguity: the smallest useful one is not a clear image but **any structural expectation about the plaintext that holds in every key class**
  (for instance a lane that is constant or skewed in every class, a word value that is guaranteed to occur, or a relation between neighbouring words). I tested four such priors on
  the existing images (constant lanes 0 and 16 in the tail, a repeated pad word, skewed lanes in code, near-neighbour similarity); only lanes 0 and 16 satisfy one. So with these
  images the answer is: *the 30 non-trivial lanes are not identifiable*, and I have no smaller model than "lanes 0 and 16 are plain XOR a period-8 key; the rest is a position- and bank-dependent
  nonlinear bijection whose in-class near-duplicate structure is not preserved across banks."
* **Indirect cribs:** the `.pjf` container fields (the constant 0x2144DF1C, section size, device code, version and build strings, start offset) are metadata outside the scrambled payload,
  so they are not plaintext of the image. The updater and the Mac plug-in write the payload unchanged. I have not found known bytes inside any of the available artifacts. I did not
  search for public firmware of related products (the chip family is unknown).

## Round 7: package to flash to processor (script `tools/fw/t18_pjf_vs_flash.py`)

Scope: guitar `pjsg.pjf` v1.01 (banks 4 and 5, built 2011-05-17) and v1.02 (banks 3, 4 and 5, built 2011-07-08) against the three
identical 8 MiB backups. The updater and driver are treated as given: they pass the payload through, so the transform is
manufacturing-side or instrument-side. Nothing was written to any device.

**Measured**
* A bank's `start` field is its flash address: bank 3, 4, 5 = 0x10000, 0x20000, 0x30000.
* Bank placement is confirmed by the data. A pjf bank matches the flash slot with its `start` address at 57% of its words and its
  other slot at 0% (bank 4 only with 0x20000; bank 5 with 0x30000 and, through the shared tail, 0x10000).
* The unit holds neither 1.01 nor 1.02 (code words 1024 to 5125 match 0.7%), so there is no exact package-to-flash match. But at
  the 9,332 words per bank that v1.01 and v1.02 share, the flash holds the same stored word (92.3%; 9,493 to 9,565 distinct values, so
  not a few repeated constants). The stored form in the package and in the unit's flash are the same representation.
* The CRC-32 in the last 4 bytes of each bank is valid over the stored bytes, in every pjf bank and every flash bank.
* The tail key depends on flash address bit 16 (0x10000 and 0x30000 vs 0x20000 and 0x0), not on bank number or on the package. The v1.02
  bank 3 and bank 5 tails agree with each other and with the flash 0x10000 tail; bank 4 agrees only with 0x20000.
* The boot region 0..0x7FFF is scrambled the same way (same lane-0/16 period-8 pattern) and agrees with the 0x20000 slot at 965 of 8,192 words, with 0x10000 and 0x30000 at 0.
  So the key ignores address bit 17 and uses bit 16.
* The transform is stateless across words: after the first changed word (66), 10,039 of the 16,314 later words are unchanged between v1.01 and v1.02. No chaining or running state.
* Nothing unscrambled-looking holds code. 0x8000 holds a small plain record (`PJPI`, 0x100, 0x4000 at 0x8000, and one word at 0x8100), then blank
  to 0xBFFF; 0x9000 to 0xBFFF and 0xD000 to 0xFFFF are blank. No CRC-32 of the boot region was found at 0x7FFC. All 192 KiB of banks and 32 KiB of boot have
  entropy 7.93 to 7.96 bits per byte; there is no readable island that could hold a decoder.

**Hypotheses, kept separate**
* H1, manufacturing-time encoding (packages built from pre-keyed images): *required* by the data, since the package already holds the stored form and its CRC is over it.
  It cannot by itself explain why the key follows the destination address, so the encoder knows the address.
* H2, a bootloader or mask ROM decodes before or while executing: supported by nothing and excluded by nothing. A decoder in flash would have to
  be scrambled with the same key, which would need an earlier stage; so a decoder here would sit in internal ROM, which these images cannot show.
* H3, hardware decoding on the instruction path (keyed by address lines): consistent with a stateless, address-keyed, word-local transform that ignores
  address bits 4, 5, 6, 9, 10, 11, 12 and 15 and 17. A software decoder with a table could look the same.
* **Direct write unchanged by the DFU bootloader is not proven.** The evidence is indirect (same stored form, CRC over it). Proof needs a read-back after a real update from a known package. That needs your explicit go and is not requested here.
* What would separate H2 from H3 without plaintext: the instruction-fetch path cannot be seen from flash dumps. It would need the chip identity (internal ROM or flash-controller features) or a timing observation.

## Round 8: a drum unit's flash against `pjsd.pjf` v1.00 (`tools/fw/t19_drum_dump_vs_pjf.py`) **[measured]**

One drum unit, whole 8 MiB backup (read twice, identical): flash banks 0x20000 and 0x30000 are **byte-identical** to the v1.00 package
payloads for banks 4 and 5 (built 2011-04-10). All three firmware banks (0x10000, 0x20000, 0x30000) pass their CRC-32 trailer.
The information block at 0x40000 (blank on the guitar) holds 56 bytes: a `PJPU` record with the version string "1.00" and the build string
"20110410_045136z", i.e. fields that exist only in the `.pjf` section headers, not in the payload. So this unit has been through
the update path, and the stored bank bytes equal the package bytes exactly. That is direct evidence that the update leaves the payload unchanged
(it does not separate the DFU bootloader from the host, and it cannot show how the processor reads the stored form).
Bank 3 (0x10000) is not in the drum package, so it is factory data; it shares 72% of its words with the guitar's bank 3.
The guitar unit, with a blank information block, still holds its factory banks.

## Round 9: the factory fill in unwritten song flash (script `tools/fw/t20_factory_fill.py`) **[measured unless marked]**

Found while looking at the song slots of the user's five full dumps (four guitar reads of two different guitars and one drum read).
This round deliberately uses **controls with a known answer**, because Round 4's table was an artefact of an uncontrolled selection.

1. **Unwritten song flash is not erased (0xFF); it holds a fixed pattern.** In every dump, each song slot's part after the end of its song
   (and all of a never-written slot) is the same high-entropy data (7.92 to 7.95 bits per byte per 4 KiB block). It is **identical in the
   guitars and the drums**, and it is a function of the **absolute flash address modulo 128 KiB**: the last 256 KiB of flash is two equal
   copies of the same 128 KiB, and every slot tail, from the end of the song to the end of the slot, matches that pattern block for
   block (contiguous). The second guitar's third song slot was never written and is the pattern across all 560 blocks (the whole slot).
   Slot A of that guitar, which holds a song the user wrote with the original app, has 0xFF after the song instead of the pattern, so that
   region was erased at some point (**[inferred]** by the app's write); the pattern is what the factory left.
2. **It has the same structure as the firmware images.** Probability that a word equals the word whose index differs in one bit, for
   the 32,768-word pattern: nonzero only for word-index bits 4, 5, 9, 10, 11, 12 (and 6, barely), zero for 0, 1, 2, 3, 7, 8, 13 and 14, and exactly 1.0
   for bit 15 (the repeat). That is the same bit signature found for the firmware banks' tails in Rounds 3 and 4 (bank 3 measured the same way:
   0.015, 0.051, 0.009, 0.032 on bits 9 to 12, against 0.019, 0.067, 0.015, 0.041 here), and the pattern repeats with period 2^15 words, consistent
   with a key that depends on word-index bits 0 to 14 and not above. 30,308 of 65,536 words are distinct, so the pattern is far from random.
3. **Hypothesis H1 (tested, not supported):** the fill is the firmware transform applied to a constant, so `bank XOR fill` (or `bank minus fill`)
   at the right word alignment would cancel the key and leave the bank's plaintext. Test: for every alignment 0..32767, the most frequent
   value among the 16,384 words of bank 1 combined with the fill. **Positive control** (synthetic bank built as known plaintext XOR or plus
   the same fill at offset 777, with 1,500 padding words): found at offset 777 with a count of 1,500, baseline (median over offsets) 1 to 2.
   **Real bank 1:** best count 6 at no meaningful alignment, baseline 2, for both XOR and subtraction; shuffled fill as a control: best 2.
   So, **for word-aligned XOR or plain subtraction against this fill, with any alignment, the banks do not decode.** The test has the
   power to see a padding run of 1,500 words; it says nothing about a different operation, a bit permutation first, or a fill that was not
   made by the same function.
4. **What this does not show.** It does not show the fill is scrambled constant data; it could equally be a fixed pseudo-random or test
   pattern written by the factory programmer, which happens to share the address-bit structure (that part would point at how the
   key is generated, not at the firmware's plaintext). **[hypothesis H2]** The address-dependent structure could instead belong to the flash or its controller path, not to the firmware
   image. Songs and instruments are stored readable (verbatim `.pjs` and `.pji`), so a transform applied to everything at that level is ruled out;
   what remains possible is a transform applied only to factory-programmed areas. Not resolved.
5. **Next controlled tests (all offline, read-only).** (a) Does any per-bit-class relation hold *between* the fill and bank tail words of
   the same class (equal index, class-wise equal-word structure) beyond the shared bit signature, tested with shuffled-within-class controls?
   (b) Fit the smallest generator that reproduces all 32,768 fill words exactly (LFSR, counter through a fixed permutation, CRC-style); the
   fill is ~1 Mbit of ground truth for a generator search, with a held-out half as the test. (c) Check where the banks' own repeated words
   fall in the class structure against the fill's, with positive controls built from the fill. Do not read meaning into repeated differences
   without a shuffled control.

## Round 10: unconventional readings, each with controls (script `tools/fw/t21_weird_decodings.py`, `tools/fw/make_archref.sh`) **[measured unless marked]**

Question: does the stored firmware look like anything familiar when read in a "weird" way: audio frames, text, or a known instruction
set? No key or decoder was assumed beyond what earlier rounds measured. Statistics only. Nothing was written to a unit.

| Test | Positive control | Firmware | Shuffled control | Result |
|---|---|---|---|---|
| A. 256-byte ADPCM frames (share of frames with step-index byte <= 88, best of 256 alignments, our own `adpcm` format) | real stream: 1.00 | 0.42 to 0.50 in every boot image and bank | 0.42 to 0.46 | **not audio frames** |
| B. text in any byte lane under any XOR or add constant (printable share of a 1024-byte window, max over 512 transforms; random is 0.43 to 0.44) | planted text: 1.00 | 0.44 in the boot area and every bank | 0.43 to 0.44 | **no byte-local text anywhere** (a blank area once scored high; the script now skips windows with fewer than 8 distinct values and stops the boot image at 0x8000) |

Reading of B: it only rules out text under a transform that acts on one byte at a time. Earlier rounds already showed the words are mixed as a unit, so readable
strings would not be expected even if they exist. This is not evidence that there are no strings.

**C. The one bit-plane that is not mixed.** Bit 0 of every 32-bit word is plain XOR a period-8 key. The key can be read from the constant tail
(assuming the tail is all zeros; all ones would flip every value below, which does not change a skew measured as max(p, 1-p)).
With the key removed, bit 0 of words 1024 to 4999 of the guitar and drum banks has:

* skew 0.746 (guitar v1.02 banks 4 and 5), 0.763 (drums), 0.572 (microphone). The microphone's plane also differs in its short-lag
  correlation (0.12 to 0.21 against 0.00 to 0.05 for the guitar and drums), so its content is not like theirs in this plane.
* almost no correlation between neighbouring words (|autocorrelation| at lag 1 of 0.003 for the guitar, 0.035 for the drums).

Reference code compiled from the same C source (an LZ4 library, `-Os`, only `.text`; the reference code is built locally and not committed) gives:

| target | skew of bit 0 | lag-1 |autocorr| |
|---|---|---|
| ARM (32-bit) | 0.667 | 0.068 |
| Thumb | 0.558 | 0.071 |
| RISC-V 32 | 0.624 | 0.243 |
| x86-64 | 0.543 | 0.085 |
| AArch64 | 0.507 | 0.020 |

**What this does and does not say.** The Paper Jamz plane is *more* skewed than any of the five reference targets (0.75 against at most 0.67) and the
guitar's lag-1 correlation is lower than all except AArch64. That does not match plain compiled code for these five targets. It does not identify
the chip: (1) the reference is one C library and one compiler, so its spread across code is not measured; (2) the banks may hold tables or data as
well as code; (3) the chip may be none of these (no MIPS, MSP430, 8051 or Sunplus u'nSP reference was built; the toolchain has no u'nSP target at all);
(4) the plane of the microphone bank differs, so even "the same product family" is not uniform. **No architecture is excluded or confirmed.**
A cleaner test would use code for the candidate itself. Without a toolchain for it, that means a compiled or assembled sample in
the right instruction set, or the real part number.

**Still no vector table, no text and no decoder has been seen.** The next controlled steps that do not need a key:
(a) bit 0 of the *first* words of the boot image decoded with the same key, checked for the repeating shape a vector table of branch instructions would give in
that plane (this is a single plane, so only a strong repeat would mean anything; the reference targets' first words need the same look as control);
(b) the same skew and correlation per 256-word window across the guitar bank, to see whether code and data regions separate;
(c) getting a sample of unSP, MIPS or 8051 code (for instance from a public game or toy firmware dump you already have) to compare in the same plane.

### Round 10b: a hidden framing "in plain sight" (script `tools/fw/t22_framing_scan.py`) **[measured]**
The idea: a peculiar container, like the 256-byte ADPCM frames, rather than a cipher. If the stored data had fixed fields at a fixed stride (a header per frame, a length,
a flag byte), some bit of some byte column would be biased at that stride. Scan of every stride that is a multiple of 4 up to 1100 bytes, all 8 bits of
every column, content area of the guitar, drum and microphone banks and the flash bank (words 1024 to about 7000):
* Apart from the known unmixed bit 0 of words (masked), **no column at any stride exceeds the shuffled control** (best z 4.3 to 4.8 against a shuffled maximum of 4.4 to 5.1).
  Before masking, the only hits are bit 0 of the word columns at strides 16, 32, 48, ... (the period-8-word key, z 10 to 18).
* The same scan per word column on the two unmixed planes after key removal (bit 0 and bit 16, strides to 1500 words): nothing above the shuffled
  control for the guitar and drums. A planted fixed field at period 64 was found in every case (positive control, z 5.5 to 11), though only weakly in plane 0.
  The microphone's plane 0 shows a period-8 residue (z 10), meaning its tail-derived key does not fit its code area exactly (unexplained).
**Reading:** there is no frame-style fixed-field structure visible at the bit level. That is what a full per-word mixing (already shown in rounds 2 and 3) would produce
even if a frame format sits underneath, so this leaves a framing underneath the mixing possible and untested; it rules out a framing that is stored in the open.

## Round 11: brute-force groundwork: the structure of the keystream oracles (script `tools/fw/t23_keystream_structure.py`) **[measured unless marked]**

No known plaintext exists, so any brute force needs an oracle: a region whose plaintext is a constant, so that stored words are a pure function of position.
Two are available: the constant tail of a firmware bank (9,152 words) and the factory fill in unwritten song flash (32,768 words, a 128 KiB period). Round 9 showed the fill is not
equal to the firmware transform applied to a constant by XOR or subtraction at any alignment. What follows describes the fill and compares it with the tail; it is a property of the
fill, and **whether it is the same function as the firmware key is not established** (bits 0 agree exactly, bit 16 agrees only up to a one-word shift, the rest cannot be compared).

**Measured, fill**
* **Bits 0 and 16 are tiny polynomials of the three low word-index bits.** With the constant read as zero: bit 0 = b1 ^ b2 ^ b0·b2 (three monomials), bit 16 = b0 ^ b1 ^ b0·b1 ^ b2 ^ b1·b2 (five monomials);
  both have no dependence on any higher index bit. A linear (GF(2) affine) model cannot produce the product terms, so these bits are not the output of a plain LFSR step or XOR of index bits. An arithmetic control (i times a constant) gives 1 and 4 monomials for bits 0 and 5.
* **The other 30 bits look random in form**: algebraic degree 14 to 15 and 16,100 to 16,500 monomials out of 32,768, the same as a random table. So no low-degree polynomial in the index bits produces them.
* **Index bits 9 to 12 act differently from the rest.** Flipping any of bits 0 to 8, 13 or 14 flips every non-special output bit with probability 0.50 and never gives an equal word. Flipping bit 9, 10, 11 or 12 flips them with probability
  0.40 to 0.48 (bit 10 the most: 7 points below half) and gives an equal 32-bit word 1.5%, 6.7%, 1.5% and 4.1% of the time. The low bits 4, 5, 6 give a trace (0.05 to 0.5%). That is 2,460 repeated words among 32,768 (30,308 distinct).
  A plain hash of the index would not do this; the top bits of a "page" number seem to enter the key weakly.
* **Not a sequential generator.** If the words came from a recurrence, equal words would be followed by equal words. They are followed by an equal word only 5.7% of the time (random: 0%).
  So the fill is a function of position (or has a state much smaller than its output).

**Measured, comparison with the tail**: bit 0 pattern over word index mod 8 is identical in fill and bank tail. Bit 16 is the same pattern shifted by one word (fill[p] = tail[p+1]).
**[Hypothesis, untested]** the two halves of the word may be keyed by halfword index, with the odd halfword's key offset by one position between the two areas. That can be tested by the same polynomial fit on a third oracle (for example the drum unit's tail).

**What this gives a brute-force search:** a generator must (a) give those two small polynomials in bits 0 and 16, (b) mix bits 1 to 15 and 17 to 31 into full-degree functions of the index, (c) be almost insensitive to index bits 9 to 12
(partial agreement, 2 to 10 points, occasional equal words) and fully sensitive to bits 13 and 14, and (d) not be a sequential recurrence. Any candidate can be checked against these four in seconds, with the random table as negative control.
A useful first search family: one 16-bit state hashed twice, so that both halves stay non-injective (distinct 16-bit values: about 22,500 per half of 32,768, which is less than a random table's 25,800).

**[Stated by the owner, 2027-01-02]** The original updater does nothing to the payload except install it. Together with Round 8 (flash banks byte-identical to the package payload) this means the stored form is made before
the package exists, and only the unit's own silicon or boot code can undo it. There is no host-side decoder to find, and the search should aim at a fixed, unit-independent function of position and word value,
such as a small hardware scrambler, not at a program.

## Round 12: leads from the fill's structure (script `tools/fw/t24_fill_page_structure.py`) **[measured unless marked]**

Split the 15-bit word index of the 128 KiB fill into x (bits 0 to 8, a 512-word page), y (bits 9 to 12) and z (bits 13 and 14).
1. **The word is not two independent halves.** Equal low halves occur in 15,170 pairs, equal high halves in 13,499; independent halves would give 0.38 pairs equal in both. The fill has 2,794 such pairs
   (shuffling the high halves against the low halves gives 0 to 2). Given equal low halves the high halves are equal 18% of the time (chance 0.003%). So both halves are produced from a shared hidden state (or the word is mixed as a whole), and
   that state takes roughly 2^17.7 values across 32,768 positions (from the 7.5% word collisions, if uniform).
2. **z is a fully independent key component; y is coupled to x in a sharp pattern.** Equal words at the same x never occur between different z (0 in 16 z-pairs times 16 values of y). Between pages of the same z they occur only when y differs in one index bit or a few:
   strongest between y = 1 and 3, 5 and 7, 9 and 11, 13 and 15 (about 10% of positions; the odd y, flipping index bit 10); 3 to 5% for the even partners (0/2, 4/6, 8/10, 12/14), for y differing in bit 12 (0/8, 4/12, ...) and bit 9 for odd y (1/9, 5/13, ...); 1 to 4% for bit 9 and bit 11 flips; near 0 when several y bits differ.
   The positions x where two pages agree look random. A flip of y bit 1 agrees twice as often when y's lowest bit is 1. **[Not explained.]**
3. Page-equality patterns like this are what an **arithmetic carry or gating** would give (an effect that vanishes at some positions), not what a table lookup or a plain hash of the whole index would. A search should therefore include:
   the word as a function of (x, z) plus a gated or carried contribution from y, and the whole word as one state updated by a multiply-add (not two half-word hashes).
4. Nothing here says the tail of the firmware uses the same function; Round 11 showed only that bit 0 agrees exactly and bit 16 agrees up to a one-word shift.

### Round 12b: more on the fill, and what the version-to-version differences say (same script, and an ad hoc check of v1.01 against v1.02) **[measured]**
* For each of the 2,048 (x, z) pairs, the 16 words over y fall into equal-classes: 1,296 groups have at least one equality. Classes: 1,969 of size 2, 71 of size 3, 67 of size 4, 2 of size 5 and 2 of size 6.
  Size-2 classes are almost always y values differing in one bit (XOR 2: 936, XOR 8: 528, XOR 1: 227, XOR 4: 210; everything else under 30). Independent coincidences would give almost no classes of size 3 or 4 and no preference for neighbours.
  So the words behave as a function of a state that is *close* for neighbouring y (single-bit neighbours) and collapses to equality at a fraction of positions, consistent with a quantised or carried quantity. A single linear quantity on a line
  does not fit (neighbour equality is only 2 to 10%, yet classes of four occur); something with several such components is needed.
* Gate per position is excluded: for a fixed (x, z), if a y bit were "masked out" all its 8 single-bit pairs would be equal together. The counts per group are nearly binomial (mild excess of 2 to 4 equal pairs), not 0-or-8.
* Guitar v1.01 against v1.02, bank 4, words 0 to 5124: 4,401 words differ. Every lane except 0 and 16 differs in 49 to 53% of them, independently of the others (largest lane-lane correlation 0.05, about 3 sigma of 496 pairs).
  Lane 0 differs in 36% and lane 16 in 45%, and those two are correlated (0.15; P(lane 16 differs | lane 0 differs) = 0.55 against 0.39). The popcount of the difference is binomial (mean 15.9, sd 2.86). So apart from lanes 0 and 16, a change of the plaintext
  word looks like a fresh random draw on the other 30 lanes. That is the behaviour of a strong per-word mixer (a small cipher or hash) with lanes 0 and 16 bypassing it, not a few gates.
  **[Inference, untested]** such a word-wide cipher must be invertible by the chip, so lanes 0 and 16 (plain XOR key) could act as tweak/parity bits that a decoder reads first.
