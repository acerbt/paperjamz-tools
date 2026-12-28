"""Batch export: songs -> MIDI (what we understand of the event data), instruments -> SFZ + samples,
drum kits additionally -> their built-in grooves as MIDI."""
import os

from . import api, midi, pji, pjs, sfz

PPQ = 960
EVENT_RATE = pjs.EVENT_RATE
DEFAULT_US = 500000        # 120 BPM, used when a song carries no tempo (all microphone songs)


def _split_meta(recs):
    """Pull tempo (FF 51 03) and time signature (FF 58 04) out of the records; each uses the record after it too."""
    tempos, sigs, used = [], [], set()
    for i, (t, a, b, c, d) in enumerate(recs):
        if i + 1 >= len(recs):
            break
        nx = recs[i + 1]
        if (a, b, c) == (0xFF, 0x51, 0x03):
            tempos.append((t, (d << 16) | (nx[1] << 8) | nx[2]))
            used.update((i, i + 1))
        elif (a, b, c) == (0xFF, 0x58, 0x04):
            sigs.append((t, d, nx[1], nx[2], nx[3]))
            used.update((i, i + 1))
    return tempos, sigs, used


def _ticker(tempos, ppq=PPQ):
    """Event time (1/18750 s) -> MIDI tick, following the song's tempo changes."""
    tempos = sorted(tempos)
    if not tempos or tempos[0][0] > 0:
        tempos = [(0, tempos[0][1] if tempos else DEFAULT_US)] + tempos
    segs, ticks = [], 0.0
    for i, (t, us) in enumerate(tempos):
        segs.append((t, ticks, us))
        if i + 1 < len(tempos):
            ticks += (tempos[i + 1][0] - t) / EVENT_RATE * 1e6 / us * ppq

    def f(t):
        s = segs[0]
        for seg in segs:
            if seg[0] <= t:
                s = seg
        return int(round(s[1] + (t - s[0]) / EVENT_RATE * 1e6 / s[2] * ppq))
    return f


def _title(song, ident):
    return dict(song["meta"]).get(ident, b"").decode("latin1")


def song_to_midi(song):
    """Parsed .pjs dict -> (midi bytes, stats dict). Everything in the event track is kept; nothing is invented."""
    recs = song["events"][0][1] if song["events"] else []
    tempos, sigs, used = _split_meta(recs)
    tick = _ticker(tempos)
    role = {"PJSG": "guitar", "PJSM": "microphone", "PJSD": "drums"}[song["sig"]]
    cond = midi.Track(_title(song, 1) or "song")
    cond.text(0, "Artist: %s" % _title(song, 2))
    cond.text(0, "Paper Jamz Pro %s song, exported by paperjamz-tools" % role)
    if not tempos:
        cond.text(0, "This file holds no tempo; 120 BPM is a placeholder (timing is still correct in seconds)")
        cond.tempo(0, DEFAULT_US)
    for t, us in tempos:
        cond.tempo(tick(t), us)
    for t, nn, dd, cc, bb in sigs:
        cond.time_signature(tick(t), nn, dd, cc, bb)
    names = {"PJSG": {0: "Chords: each group of notes is one chord, root first (3 semitones to the next = minor, 4 = major); CC85 = strum cue",
                      1: "Key data: the pentatonic scale for Perfect Play off"},
             "PJSM": {0: "Melody (channel 0 notes; CC76/82/83/93 meaning unknown)",
                      1: "Key data: the scale"},
             "PJSD": {1: "Key data: the scale"}}[song["sig"]]
    tracks, unknown = {}, 0
    for i, (t, a, b, c, d) in enumerate(recs):
        if i in used:
            continue
        kind, ch = a & 0xF0, a & 0x0F
        if kind not in (0x80, 0x90, 0xB0):
            unknown += 1
            continue
        if ch not in tracks:
            tracks[ch] = midi.Track(names.get(ch, "Channel %d (meaning unknown)" % (ch + 1)))
        tracks[ch].add(tick(t), bytes([a, b, c]))
    chords = []
    if song["sig"] == "PJSG" and 0 in tracks:
        chords, _ = pjs.chords_and_cues(song)
        for t, root, quality in chords:
            tracks[0].text(tick(round(t * EVENT_RATE)), pjs.NOTE_NAMES[root % 12] + ("m" if quality == "minor" else ""))
    order = [cond] + [tracks[k] for k in sorted(tracks)]
    end = tick(max((r[0] for r in recs), default=0))
    stats = dict(records=len(recs), chords=len(chords), unknown=unknown, has_tempo=bool(tempos), end_tick=end)
    return midi.encode(order, PPQ, [end] + [None] * (len(order) - 1)), stats


def kit_groove_files(model):
    """Parsed drum kit -> [(file name, MIDI bytes)]: the metronome, then each groove and each of its two fills as its own
    format-0 file (960 ticks per quarter, as stored). Tempo is a 120 BPM placeholder: the device syncs grooves to the song."""
    title = model["title"] or "kit"
    note = "%s: 120 BPM placeholder (the device follows the song tempo); 4/4 and 960 per quarter are inferred" % title
    out = []

    def one(fname, name, evs, end):
        t = midi.Track(name)
        t.text(0, note)
        t.tempo(0, DEFAULT_US)
        t.time_signature(0, 4, 2, 24, 8)
        for tt, a, b, c, d in evs:
            if a & 0xF0 in (0x80, 0x90, 0xB0):
                t.add(tt, bytes([a, b, c]))
        out.append((fname, midi.encode([t], PPQ, [max(end, t.end)], fmt=0)))

    one("metronome.mid", title + " metronome (note 2 = accent, note 3 = tick; sound = the kit's shorter, OFF-style click)",
        model["metronome"], model["pat_ticks"])
    for i, p in enumerate(model["patterns"], 1):
        one("groove_%d.mid" % i, "%s groove %d (2 bars, loops)" % (title, i), p["main"], model["pat_ticks"])
        for j, (ticks, evs) in enumerate(p["subs"], 1):
            one("groove_%d_fill_%d.mid" % (i, j),
                "%s groove %d fill %d (1 bar, fill button %d; usually ends with a hit on the next downbeat)" % (title, i, j, j),
                evs, ticks)
    return out


def song_folder(name):
    """CheckItOut_guitar -> CheckItOut: the guitar, microphone and drums parts of one song share a folder."""
    stem, _, role = name.rpartition("_")
    return stem if stem and role in ("guitar", "microphone", "drums") else name


def _find(paths, progress=None):
    from . import source
    return source.resolve(paths, progress=progress).files


README = """Paper Jamz Pro export, made by paperjamz-tools (not affiliated with WowWee).

songs/<song>/           <song>_guitar.mid, _microphone.mid, _drums.mid: tempo, time signature, chords / melody, key data.
                        Drum songs carry only tempo and key data.
songs/<song>/audio/     the songs' recordings, lossless, as .flac (or .wav): backing_track and guitar_track for the guitar
                        part, full_mix for the microphone and drum parts. FLAC files carry title and artist tags.
instruments/<name>/     <name>.sfz and samples/ (the keyswitch map is written at the top of each guitar .sfz).
instruments/<kit>/grooves/   drum kits only: metronome.mid, groove_N.mid and groove_N_fill_1.mid / _fill_2.mid, one file each.
Only the categories you chose are present. The songs' audio is the original owners' material: keep it for your own use.
"""

AUDIO_FORMATS = ("flac", "wav", "none")


def _audio_format(v):
    """Accept 'flac' / 'wav' / 'none' (also None, False, and True meaning wav, for older callers)."""
    if v in (None, False):
        return "none"
    if v is True:
        return "wav"
    v = str(v).lower()
    if v not in AUDIO_FORMATS:
        raise ValueError("song audio must be one of %s, not %r" % (", ".join(AUDIO_FORMATS), v))
    return v


def export_all(paths, outdir, progress=None, samples=True, songs=True, instruments=True, song_midi=True,
               song_audio="flac", **sfz_opts):
    """Export what was chosen from every .pjs / .pji found in `paths` (files, folders, installers).

    instruments  SFZ + samples (and the drum kits' groove MIDI files)       samples  False: write only the .sfz text
    songs        the songs: song_midi -> MIDI files, song_audio -> 'flac' (default) / 'wav' / 'none'
    Returns a list of report lines."""
    say = progress or (lambda s: None)
    song_audio = _audio_format(song_audio)
    want_midi, want_audio = songs and song_midi, songs and song_audio != "none"
    files, report = _find(paths, progress), []
    sdir, idir = os.path.join(outdir, "songs"), os.path.join(outdir, "instruments")
    os.makedirs(outdir, exist_ok=True)
    if want_midi or want_audio:
        os.makedirs(sdir, exist_ok=True)
    if instruments:
        os.makedirs(idir, exist_ok=True)
    for n, path in enumerate(files, 1):
        name = os.path.splitext(os.path.basename(path))[0]
        data = open(path, "rb").read()
        k = api.kind(data)
        if k.startswith("PJS"):
            if not (want_midi or want_audio):
                continue
            say("%d of %d: %s" % (n, len(files), name))
            folder = os.path.join(sdir, song_folder(name))
            if want_midi:
                song = pjs.parse(data)
                if not (song["events"] and song["events"][0][1]):
                    report.append("%s: no event data, no MIDI written" % name)
                else:
                    blob, st = song_to_midi(song)
                    os.makedirs(folder, exist_ok=True)
                    with open(os.path.join(folder, name + ".mid"), "wb") as f:
                        f.write(blob)
                    report.append("%s.mid: %d records%s" % (name, st["records"], "" if st["has_tempo"] else ", no tempo in file"))
            if want_audio:
                say("%d of %d: %s audio (%s)" % (n, len(files), name, song_audio.upper()))
                written = api.Doc(path).export_all(os.path.join(folder, "audio"), song_audio)
                report.append("%s audio: %d %s file%s" % (name, len(written), song_audio.upper(), "" if len(written) == 1 else "s"))
        elif instruments:
            say("%d of %d: %s" % (n, len(files), name))
            sfz_path, regions, ns = sfz.export_sfz(path, idir, samples=samples, **sfz_opts)
            report.append("%s: %d regions, %d samples" % (os.path.basename(sfz_path), regions, ns))
            if k == "PJID":
                gdir = os.path.join(idir, sfz.slug(name), "grooves")
                os.makedirs(gdir, exist_ok=True)
                grooves = kit_groove_files(pji.pjid_model(data))
                for fname, blob in grooves:
                    with open(os.path.join(gdir, fname), "wb") as f:
                        f.write(blob)
                report.append("%s/grooves: %d files" % (sfz.slug(name), len(grooves)))
    with open(os.path.join(outdir, "README.txt"), "w") as f:
        f.write(README)
    return report
