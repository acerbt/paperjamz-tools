"""paperjamz - tools for WowWee Paper Jamz Pro song (.pjs) and instrument (.pji) files.

Reverse-engineered from the official desktop software and its bundled content.
The core modules (adpcm, pjs, pji, wavio) are pure Python; sim needs numpy.
"""
__version__ = "0.1.0"
from . import adpcm, pjs, pji, wavio  # noqa: F401
