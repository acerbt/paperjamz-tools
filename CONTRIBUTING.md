# Contributing

Thanks for helping. A few rules keep this project safe to host and honest to read.

## Never commit game data
No `.pjs` / `.pji` files, no decoded or exported audio (WAV), no installers, no firmware, no screenshots of the vendor's
software with their assets. `.gitignore` blocks the common ones; please check your diff. Tests that need the real files read
them from the folder in the `PJ_DATA` environment variable and are skipped when it is not set, so CI runs without any assets.
Test the file *logic* with small synthetic data instead (see `tests/test_synthetic.py`).

## Say how sure you are
In `docs/FORMAT.md` every claim carries a label: **[verified]** holds for every shipped file and is covered by a test,
**[ears]** was confirmed by listening or by someone who owns the hardware, **[inferred]** fits the data but nothing more,
**[unknown]**. New findings keep the label that is true; please do not upgrade a guess.

## Development
```
pip install -r requirements.txt
python -m pytest -q                              # synthetic tests only
PJ_DATA="path/to/Paper Jamz" python -m pytest -q # plus byte-exact rebuild of every shipped file
```
The wxPython GUI keeps each label created immediately before its control, because that order is how screen readers attach
labels to controls. Please keep it that way and test with a screen reader if you change the layout.

## Hardware
Nothing built by this project has been loaded onto a device. If you try it, open an issue with what happened, including
failures, and take care: a bad song or instrument file could confuse the device's software.
