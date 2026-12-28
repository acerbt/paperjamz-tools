"""Export .pji instruments as SFZ instruments plus decoded WAV samples (pure Python).

Guitar-type instruments get one key-switched SFZ (keys 24-33, below the playable range 40-99); drum kits get a
General MIDI percussion map with the hi-hat choke group. Every pitch is taken from the file's own mapping table.
"""
import math
import os
import re

from . import api, pjs, wavio

# key switch layout for guitar instruments: key -> (label, group index or None, articulation)
# group index: 0 note, 1 major chord, 2 minor chord. articulation: "strum1", "strum2", "alt", "palm"
KEYSWITCHES = [
    (24, "Notes", 0, "strum1"),
    (25, "Notes palm-muted", 0, "palm"),
    (26, "Major chords - alternate strum", 1, "alt"),
    (27, "Major chords - strum 1 (down?)", 1, "strum1"),
    (28, "Major chords - strum 2 (up?)", 1, "strum2"),
    (29, "Major chords - palm-muted", 1, "palm"),
    (30, "Minor chords - alternate strum", 2, "alt"),
    (31, "Minor chords - strum 1 (down?)", 2, "strum1"),
    (32, "Minor chords - strum 2 (up?)", 2, "strum2"),
    (33, "Minor chords - palm-muted", 2, "palm"),
]
MUTE_KEY = 34      # trigger key (not a key switch): cuts everything that is ringing, like a palm mute over the whole group
# Notes ("fretboard" mode): the lower the velocity, the later in the recording the sound starts, as when the real
# guitar hammers on or slides to a new note. (lovel, hivel, start offset in seconds). Only a strum starts at 0.
NOTE_LAYERS = [(1, 20, 2.0), (21, 45, 1.2), (46, 70, 0.7), (71, 95, 0.35), (96, 120, 0.12), (121, 127, 0.0)]
MAX_OFFSET_FRACTION = 0.5     # never start past half of a recording
MAX_MAKEUP_DB = 18.0
COLUMN = {"strum1": 0, "strum2": 1, "palm": 2}   # offset inside a group's 4 columns (palm 2 and 3 are the same sample)
MUTE_ENV = "ampeg_attack=0 ampeg_decay=0.15 ampeg_sustain=0 ampeg_release=0.03"   # a guess, used only where no recording exists
NOTE_NAMES = ["C", "Cs", "D", "Ds", "E", "F", "Fs", "G", "Gs", "A", "As", "B"]


def key_name(n):
    return "%s%d" % (NOTE_NAMES[n % 12], n // 12 - 1)


def ascii_text(s):
    """Printable ASCII only: SFZ files must be plain text, and one stray control byte makes players reject the file."""
    return "".join(c if 32 <= ord(c) < 127 else "?" for c in s).strip()


def slug(s):
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_").lower()


def ratio_to_pitch(key, ratio):
    """Return (pitch_keycenter, tune_cents) so a player transposing `key` against that centre plays the sample at
    `ratio` times its recorded speed (ratio is the 16.16 value stored in the file)."""
    st = 12.0 * math.log2(ratio)
    whole = round(st)
    cents = round((st - whole) * 100)
    if cents == 100 or cents == -100:
        whole, cents = whole + (cents > 0), 0
    return key - whole, int(cents)


def guitar_labels(ins):
    """stream index -> 'role_notename': first role using it, and the note at which it plays unshifted (ratio 1)."""
    roles, root = {}, {}
    for col in range(ins["ncols"]):
        g, c = divmod(col, 4)
        for note in range(ins["lo"], ins["hi"] + 1):
            si, ratio, fl = api.pji.entry(ins, note, col)
            if si not in roles:
                roles[si] = ["note", "major", "minor"][g] + ("_palm" if c >= 2 else "_strum%d" % (c + 1))
            if abs(ratio - 1.0) < 1e-4 and root.get(si) is None:
                root[si] = note
    return {si: "%s_%s" % (r, key_name(root[si]) if root.get(si) else "x") for si, r in roles.items()}


class _Samples:
    """Decode and write each used stream once, remembering a descriptive file name."""

    def __init__(self, doc, outdir, prefix, labels=None, write=True):
        self.doc, self.dir, self.prefix, self.names, self.labels = doc, outdir, prefix, {}, labels or {}
        self.write = write

    def pcm(self, idx):
        if not hasattr(self, "_pcm"):
            self._pcm = {}
        if idx not in self._pcm:
            self._pcm[idx] = self.doc.pcm(idx)
        return self._pcm[idx]

    def layer(self, idx, seconds):
        """(offset in frames, makeup gain in dB) so starting `seconds` in is as loud as starting at the beginning."""
        x, rate = self.pcm(idx), self.doc.streams[idx]["rate"]
        off = min(int(seconds * rate), int(len(x) * MAX_OFFSET_FRACTION))
        if off <= 0:
            return 0, 0.0

        def rms(a):
            w = x[a:a + int(0.1 * rate)]
            return math.sqrt(sum(v * v for v in w) / max(1, len(w)))
        ref, here = rms(int(0.02 * rate)), rms(off)
        db = 20 * math.log10(ref / here) if ref > 0 and here > 0 else 0.0
        return off, round(max(0.0, min(MAX_MAKEUP_DB, db)), 1)

    def use(self, idx, label):
        if idx not in self.names:
            name = "s%02d_%s.wav" % (idx, slug(self.labels.get(idx, label)))
            self.names[idx] = name
            if self.write:
                wavio.write_wav(os.path.join(self.dir, name), self.doc.pcm(idx), self.doc.streams[idx]["rate"])
        return self.names[idx]


def _region(key, ratio, sample, extra=""):
    kc, cents = ratio_to_pitch(key, ratio)
    s = "<region> key=%d pitch_keycenter=%d" % (key, kc)
    if cents:
        s += " tune=%d" % cents
    s += " sample=%s" % sample
    return s + (" " + extra if extra else "")


def export_guitar(doc, sfz_path, samples, mono=True, release=None, flat_notes=False):
    ins, lines, regions = doc.ins, [], 0
    lines += ["// %s - Paper Jamz guitar-type instrument, exported by paperjamz-tools" % ascii_text(doc.title),
              "// Key switches C1-A1 (MIDI 24-33) choose the articulation; play notes on MIDI 40-99.",
              "// 'down?' / 'up?': strum 1 and strum 2 are probably down and up, which is not verified.",
              "// Alternate strum alternates per key; the hardware alternates globally (SFZ cannot do that).",
              "<control>", "default_path=%s/" % os.path.basename(samples.dir)]
    # key names are carried by sw_label on each articulation (label_keyN is not understood by Sforzando)
    lines = lines[:-2] + ["//"] + ["//   key %d: %s" % (k, lab) for k, lab, _, _ in KEYSWITCHES] + \
        ["//   key %d: Mute everything (trigger key, not a switch)" % MUTE_KEY] + lines[-2:]
    lines += ["", "<global>", "// same loudness at every velocity: velocity only moves the start point of notes", "amp_veltrack=0",
              "sw_lokey=24", "sw_hikey=33", "sw_default=24"]
    if release is None:
        lines += ["// notes and chords ring out until something replaces them or the mute key is played", "loop_mode=one_shot"]
    else:
        lines += ["// notes last while the key is held (sustain pedal CC64 also works), then fade out", "loop_mode=no_loop",
                  "ampeg_release=%g" % release]
    if mono:
        lines += ["// the guitar is monophonic: a new sound cuts the old one", "group=1", "off_by=1", "off_mode=time", "off_time=0.012"]
    for swkey, label, g, art in KEYSWITCHES:
        lines += ["", "<group>", "sw_last=%d" % swkey, "sw_label=%s" % label]
        if art == "alt":
            lines.append("seq_length=2")
        for note in range(ins["lo"], ins["hi"] + 1):
            base = g * 4
            cols = {"alt": [(0, 1), (1, 2)], "strum1": [(0, 1)], "strum2": [(1, 1)], "palm": [(2, 1)]}[art]
            for off, pos in cols:
                col = base + (off if art != "strum2" else 1)
                si, ratio, fl = api.pji.entry(ins, note, col)
                synth = False
                if art == "palm":
                    ref = api.pji.entry(ins, note, base)[0]
                    synth = (si == ref)       # palm column reuses the plain sample: no recording exists
                name = samples.use(si, "stream")
                extra = "seq_position=%d" % pos if art == "alt" else ""
                if synth:
                    extra = (extra + " " if extra else "") + MUTE_ENV
                if g == 0 and art == "strum1" and not flat_notes:
                    for lo, hi, secs in NOTE_LAYERS:
                        off, db = samples.layer(si, secs)
                        e = "lovel=%d hivel=%d" % (lo, hi) + (" offset=%d" % off if off else "") + (" volume=%g" % db if db else "")
                        lines.append(_region(note, ratio, name, e))
                        regions += 1
                    continue
                lines.append(_region(note, ratio, name, extra))
                regions += 1
    if samples.write:
        wavio.write_wav(os.path.join(samples.dir, "mute_all.wav"), [0] * 188, 9375)
    lines += ["", "<group>", "// trigger key, not a key switch: plays silence, which cuts everything in the group",
              "<region> key=%d sample=mute_all.wav loop_mode=one_shot" % MUTE_KEY]
    regions += 1
    _unreferenced(doc, samples)
    with open(sfz_path, "w", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return regions


def export_kit(doc, sfz_path, samples, hat_choke=True):
    ins, lines, regions = doc.ins, [], 0
    note_names, stream_names = api.kit_labels(ins)
    lines += ["// %s - Paper Jamz drum kit, exported by paperjamz-tools (General MIDI percussion map)" % ascii_text(doc.title),
              "<control>", "default_path=%s/" % os.path.basename(samples.dir), "", "<global>", "loop_mode=one_shot"]
    hats = (42, 44, 46)
    order = sorted(range(ins["lo"], ins["hi"] + 1), key=lambda n: (n not in hats or not hat_choke, n))
    in_hats = None
    for note in order:
        choke = hat_choke and note in hats
        if choke != in_hats:
            lines += ["", "<group>"] + (["// closed, pedal and open hi-hat cut each other", "group=1", "off_by=1", "off_mode=fast"] if choke else [])
            in_hats = choke
        si, ratio, fl = api.pji.entry(ins, note, 0)
        name = samples.use(si, stream_names[si])
        lines.append("// %d %s" % (note, note_names[note]))
        lines.append(_region(note, ratio, name))
        regions += 1
    _unreferenced(doc, samples)
    with open(sfz_path, "w", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return regions


def _unreferenced(doc, samples):
    """The two click samples, named from the instrument's click table (the stored stream order differs between kits).
    ON-style is the longer; the shorter OFF-style one is the drum metronome tick."""
    on_i, off_i = doc.ins["clicks"]
    kit = doc.kind == "PJID"
    if on_i not in samples.names:
        samples.use(on_i, "click_on_unused" if kit else "click_on")
    if off_i not in samples.names:
        samples.use(off_i, "click_off_metronome" if kit else "click_off")


def export_sfz(path, outdir, **opts):
    """Write <outdir>/<name>/<name>.sfz and <outdir>/<name>/samples/*.wav. Returns (sfz_path, region_count, sample_count)."""
    doc = api.Doc(path)
    if doc.kind not in ("PJIG", "PJID"):
        raise ValueError("%s is not an instrument (.pji)" % os.path.basename(path))
    base = slug(os.path.splitext(os.path.basename(path))[0])
    folder = os.path.join(outdir, base)               # one folder per instrument: <base>.sfz + samples/
    sdir = os.path.join(folder, "samples")
    os.makedirs(folder, exist_ok=True)
    if opts.get("samples", True):
        os.makedirs(sdir, exist_ok=True)
    samples = _Samples(doc, sdir, base, guitar_labels(doc.ins) if doc.kind == "PJIG" else None, write=opts.get("samples", True))
    sfz_path = os.path.join(folder, base + ".sfz")
    if doc.kind == "PJIG":
        n = export_guitar(doc, sfz_path, samples, mono=opts.get("mono", True), release=opts.get("release"),
                          flat_notes=opts.get("flat_notes", False))
    else:
        n = export_kit(doc, sfz_path, samples, hat_choke=opts.get("hat_choke", True))
    return sfz_path, n, len(samples.names)
