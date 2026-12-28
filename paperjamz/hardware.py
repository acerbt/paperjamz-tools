"""paperjamz.hardware - which songs a Paper Jamz Pro unit comes with.

The songs belong to the *hardware*, not to the sound: choosing another instrument (a .pji) does not change what is
loaded in the slots. [ears]

    Garage guitar and drums     Check It Out, Kung Fu Yu
    Jamcaster drums             The Best Is Yet To Come, When Down Comes Tumbling Down
    Jamcaster guitar            assumed to be the same two as the Jamcaster drums (not stated)
"""

# product -> (display name, song names as in the songs folder, in slot order)
HARDWARE = {
    "garage": ("Garage", ("CheckItOut", "KungFuYu")),
    "jamcaster": ("Jamcaster", ("BestIsYetToCome", "WhenDownComes")),
}


def names():
    return list(HARDWARE)


def display(key):
    return HARDWARE[key][0]


def default_songs(key):
    """Song names for slots 1, 2, ... of this hardware."""
    return HARDWARE[key][1]


def lookup(text):
    """'garage', 'Garage', 'jam caster' ... -> key, or raises ValueError listing the choices."""
    k = "".join(c for c in text.lower() if c.isalnum())
    if k in HARDWARE:
        return k
    raise ValueError("Unknown hardware %r. Choose one of: %s" % (text, ", ".join(HARDWARE)))
