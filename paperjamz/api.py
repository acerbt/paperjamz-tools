"""High-level helpers shared by the CLI and the GUI (pure Python)."""
import os
import re
import struct

from . import adpcm, flac, pjs, pji, wavio

GM_DRUMS = {35: "Acoustic Bass Drum", 36: "Bass Drum 1", 37: "Side Stick", 38: "Acoustic Snare", 39: "Hand Clap",
            40: "Electric Snare", 41: "Low Floor Tom", 42: "Closed Hi-Hat", 43: "High Floor Tom",
            44: "Pedal Hi-Hat", 45: "Low Tom", 46: "Open Hi-Hat", 47: "Low-Mid Tom", 48: "Hi-Mid Tom",
            49: "Crash Cymbal 1", 50: "High Tom", 51: "Ride Cymbal 1", 52: "Chinese Cymbal", 53: "Ride Bell",
            54: "Tambourine", 55: "Splash Cymbal", 56: "Cowbell", 57: "Crash Cymbal 2"}
# The kits map the 23 General MIDI percussion notes onto fewer samples, in the same way in all nine kits: what plays is
# not what the GM name says. Keyed by the set of notes that share one sample.
KIT_GROUP_NAMES = {(35, 36): ("Kick", (35, 36)),
                   (37, 38, 39, 40): ("Snare", (38, 40)),   # side stick (37) and hand clap (39) play the snare too [ears]
                   (41, 43): ("Floor tom", (41, 43)),
                   (54, 56): ("Tambourine", (54,)),         # 56 is GM cowbell; [inferred from the spectrum] it is the tambourine sample
                   (55, 57): ("Crash 2", (57,))}            # splash (55) is the kit's second crash [ears]
# Guitar-type .pji: 12 columns per note = 3 groups x 4 (layout confirmed by an owner of the hardware;
# strum 1 is the UP strum and strum 2 the DOWN strum [ears: the user, by the stock sounds in garage]).
GUITAR_GROUPS = ["note", "major chord", "minor chord"]
GUITAR_ARTIC = ["strum 1 (up)", "strum 2 (down)", "palm mute 1", "palm mute 2"]
SIGS = ("PJSG", "PJSM", "PJSD", "PJIG", "PJID")


def kit_labels(ins):
    """Drum kit: ({note: display name}, {stream index: sample name}). A note that shares its sample with others is named
    for what plays, with the GM key it sits on in brackets, e.g. 'Snare (GM Side Stick key)'."""
    from . import pji
    groups = {}
    for n in range(ins["lo"], ins["hi"] + 1):
        groups.setdefault(pji.entry(ins, n, 0)[0], []).append(n)
    notes, streams = {}, {}
    for si, ns in groups.items():
        key = tuple(sorted(ns))
        if key in KIT_GROUP_NAMES:
            name, plain = KIT_GROUP_NAMES[key]
        elif len(ns) == 1:
            name, plain = GM_DRUMS.get(ns[0], "Note %d" % ns[0]), tuple(ns)
        else:
            name, plain = " / ".join(GM_DRUMS.get(n, str(n)) for n in key), tuple(key)
        streams[si] = name
        for n in ns:
            notes[n] = name if n in plain else "%s (GM %s key)" % (name, GM_DRUMS.get(n, "note %d" % n))
    return notes, streams


def kind(data):
    sig = bytes(data[:4]).decode("ascii", "replace")
    if sig not in SIGS:
        raise ValueError("not a Paper Jamz file (signature %r)" % sig)
    return sig


def rebuild(data):
    """Parse then rebuild; byte-identical for every shipped file."""
    k = kind(data)
    if k.startswith("PJS"):
        return pjs.build(pjs.parse(data))
    if k == "PJIG":
        return pji.build_pjig(pji.pjig_model(data))
    return pji.build_pjid(pji.pjid_model(data))


def verify(data):
    return rebuild(data) == data


class Doc:
    """A loaded file: .kind, .title, .streams[{label, rate, nsamples, data}], .info (list of str)."""

    def __init__(self, path):
        self.path = path
        with open(path, "rb") as f:
            self.data = f.read()
        self.kind = kind(self.data)
        self.streams, self.info, self.rows = [], [], []
        (self._load_song if self.kind.startswith("PJS") else self._load_instrument)()

    # -- songs
    def _load_song(self):
        s = self.song = pjs.parse(self.data)
        meta = {mid: v for mid, v in s["meta"]}
        self.title = meta.get(1, b"").decode("latin1")
        self.artist = meta.get(2, b"").decode("latin1")
        role = {"PJSG": "guitar", "PJSM": "microphone", "PJSD": "drums"}[self.kind]
        self.info = ["File type: %s song (%s version)" % (self.kind, role), "Title: %s" % self.title,
                     "Artist: %s" % self.artist, "Size: %d bytes" % len(self.data)]
        bpm = pjs.tempo_bpm(s)
        if bpm:
            self.info.append("Tempo: %.1f BPM" % bpm)
        n = len(s["streams"])
        for i, st in enumerate(s["streams"]):
            if self.kind == "PJSG" and n == 2:
                label = ("backing track (no guitar)", "guitar track")[i]
            elif self.kind == "PJSG":
                label = "guitar mix"
            else:
                label = "full mix"
            self.streams.append(dict(label="Stream %d: %s" % (i, label), rate=st["rate"],
                                     nsamples=st["nsamples"], data=st["data"]))
        recs = s["events"][0][1] if s["events"] else []
        self.info.append("Event records: %d" % len(recs))
        if self.kind == "PJSG":
            chords, cues = pjs.chords_and_cues(s)
            self.info.append("Chord events: %d, strum cues: %d" % (len(chords), len(cues)))
            self.rows = [("%.3f s" % t, "%s %s" % (pjs.note_name(r), q), "") for t, r, q in chords]
        elif self.kind == "PJSM":
            spans = pjs.note_spans(s, 0)
            self.info.append("Melody notes: %d" % len(spans))
            self.rows = [("%.3f s" % a, pjs.note_name(nn), "%.2f s long" % (b - a)) for a, b, nn, v in spans]
        kc = pjs.key_changes(s)
        if kc:
            self.info.append("Key data changes: %d (first: %s)" % (
                len(kc), " ".join(pjs.note_name(x) for x in kc[0][1])))

    # -- instruments
    def _load_instrument(self):
        ins = self.ins = pji.parse(self.data)
        self.title = ins["title"]
        self.info = ["File type: %s %s" % (self.kind, "guitar-type instrument" if self.kind == "PJIG" else "drum kit"),
                     "Title: %s" % self.title, "Size: %d bytes" % len(self.data),
                     "Note range: %d-%d (%d notes x %d columns)" % (ins["lo"], ins["hi"], ins["hi"] - ins["lo"] + 1, ins["ncols"]),
                     "Audio streams: %d" % len(ins["streams"])]
        uses = {}
        kit_notes, kit_streams = (kit_labels(ins) if self.kind == "PJID" else ({}, {}))
        for n in range(ins["lo"], ins["hi"] + 1):
            for c in range(ins["ncols"]):
                si, ratio, fl = pji.entry(ins, n, c)
                uses.setdefault(si, []).append((n, c))
                if self.kind == "PJID" and c == 0:
                    self.rows.append((str(n), kit_notes[n], "stream %d" % si))
                elif self.kind == "PJIG" and c == 0:
                    self.rows.append((str(n), pjs.note_name(n), "stream %d" % si))
        on_i, off_i = ins["clicks"]       # from the click table; the stored stream order differs between kits
        if self.kind == "PJID":
            clicks = {on_i: "ON-style click (longer; unused in drum kits)", off_i: "metronome tick (OFF-style click, the shorter one)"}
        else:
            clicks = {on_i: "toggle ON click", off_i: "toggle OFF click"}
        for i, st in enumerate(ins["streams"]):
            u = uses.get(i, [])
            if i in clicks:
                lab = clicks[i]
            elif self.kind == "PJID" and i in kit_streams:
                lab = "%s (notes %s)" % (kit_streams[i], ", ".join(str(n) for n in sorted({x[0] for x in u})))
            elif u:
                lab = "used by %d note/column slots, e.g. note %d" % (len(u), u[0][0])
            else:
                lab = "unused"
            self.streams.append(dict(label="Stream %d: %s" % (i, lab), rate=st["rate"],
                                     nsamples=st["nsamples"], data=st["data"]))

    # -- audio
    def pcm(self, i):
        st = self.streams[i]
        return adpcm.decode_frames(st["data"], st["nsamples"])

    def wav(self, i):
        return wavio.wav_bytes(self.pcm(i), self.streams[i]["rate"])

    AUDIO_FORMATS = ("wav", "flac")

    def stream_filename(self, i, fmt="wav"):
        """File name for stream i. Songs are named for what the stream is (CheckItOut_guitar_backing_track.flac);
        instruments by stream number (garage_stream07.wav)."""
        base = os.path.splitext(os.path.basename(self.path))[0]
        if self.kind.startswith("PJS"):
            what = self.streams[i]["label"].split(":", 1)[-1].split("(")[0]
            slug = re.sub(r"[^A-Za-z0-9]+", "_", what).strip("_").lower()
            return "%s_%s.%s" % (base, slug or "stream%02d" % i, fmt)
        return "%s_stream%02d.%s" % (base, i, fmt)

    def write_audio(self, i, path, fmt="wav"):
        """Decode stream i and write it as WAV or FLAC (both lossless). FLAC files carry title / artist tags for songs."""
        fmt = fmt.lower()
        if fmt not in self.AUDIO_FORMATS:
            raise ValueError("audio format must be one of %s, not %r" % (", ".join(self.AUDIO_FORMATS), fmt))
        st = self.streams[i]
        if fmt == "wav":
            wavio.write_wav(path, self.pcm(i), st["rate"])
        else:
            tags = {}
            if self.kind.startswith("PJS"):
                tags = dict(title=self.title, artist=self.artist, album="Paper Jamz Pro", comment=st["label"].split(":", 1)[-1].strip(),
                            tracknumber=str(i + 1))
            flac.write_flac(path, self.pcm(i), st["rate"], tags)

    def export_all(self, outdir, fmt="wav"):
        os.makedirs(outdir, exist_ok=True)
        paths = []
        for i in range(len(self.streams)):
            p = os.path.join(outdir, self.stream_filename(i, fmt))
            self.write_audio(i, p, fmt)
            paths.append(p)
        return paths
