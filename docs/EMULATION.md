# Virtual unit (`paperjamz/vunit.py`)

A model of a Paper Jamz Pro unit for testing our tools without hardware: `VirtualUnit` is a `dfuprobe.Transport` factory, so
`dfuprobe.Dfu`, `dfuwrite.write_region` and the DFU writer run against it unchanged. Tests: `tests/test_vunit.py`.

## What it models

| Area | Model | Basis |
|---|---|---|
| Flash | 8 MiB NOR, erase unit 0x1000, programming ANDs bits, a block sent twice in one download is rewritten | observed behaviour of our tools; erase size not fully known |
| DFU | appIDLE / dfuIDLE / download sync-busy-idle / manifest / upload / error; DETACH re-enumerates and invalidates old handles; UPLOAD only in DFU mode | DFU 1.1 plus what the app does |
| GETSTATUS | poll timeout big-endian (1000 ms) | observed |
| Single owner | a second `open()` fails while a handle is held | WinUSB behaviour seen with the original app |
| Layouts | guitar, drums (three kits), mic | guitar and drums observed in dumps; **mic inferred only** |
| Boot view | `boot()` classifies each instrument and song slot: song, instrument, blank, interrupted write, wrong device, corrupt, unrecognised | signatures and the placeholder convention; the unit's real rules are not known |
| Unwritten flash | a fixed pattern, not 0xFF, repeating every 128 KiB | observed, but the pattern here is a **synthetic stand-in** |
| Faults | failed block, corrupt block, busy polls, stuck manifest, bad read, missing opens, power cut mid-download | for recovery tests |

## What it is not

It does not run the unit's firmware or CPU (unknown, obfuscated), so it says nothing about audio output, buttons, MIDI, the
microphone, or how the unit picks columns for each action. Playing content goes through the existing engine (`guitar_engine.py`,
`sim.py`). A passing test means our tools agree with our model, not with the unit.

## Keeping it honest

1. Every new hardware observation becomes a test here first (characterisation), with a control that should fail.
2. `PJ_FW_DIR=<folder of your own 8 MiB backups> pytest tests/test_vunit.py` checks the model's boot view against real dumps.
3. Where the model guesses, the comment says so; prefer changing the model over loosening a test.
4. Next: record real-unit control-transfer transcripts and replay them against the virtual unit to find differences; a JS
   counterpart of the boot view; an instrument/drum-kit builder for scenarios.

No WowWee data is stored here. Images it makes are synthetic; load your own dump with `VirtualUnit.from_image` and never commit it.
