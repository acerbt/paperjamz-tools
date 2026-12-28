"""The song editor's model, without a window: a playhead on a timeline, a list of events, and edits that can be undone.

The document is the builder's ``Session`` (chart and audio).  What can be edited is what the edit file holds: strum cues,
chords and the played stretches.  Saving writes that edit file (``compose.edit_text``) and building runs ``compose make --edit``
with it, so a saved edit file and the command line always give the song the editor showed.

Time is in seconds.  The grid is the tempo map's quarter notes (``Session.beats``).  With snapping on, things placed or moved by
whole steps land on the grid; nudges in milliseconds are always exact.

``COMMANDS`` is the one list of menu items and keys; the window builds its menus and its help from it.
"""
import bisect
import copy

from . import builder, compose

TOL = 0.005                    # two things closer than this are the same place


class EditorError(Exception):
    pass


class Item:
    """One row of the event list.  ``ref`` is where it lives: (kind, index)."""
    __slots__ = ("kind", "t", "index", "text", "end")

    def __init__(self, kind, t, index, text, end=None):
        self.kind, self.t, self.index, self.text, self.end = kind, t, index, text, end

    def __repr__(self):
        return "Item(%s %.3f %s)" % (self.kind, self.t, self.text)


KIND_NAMES = {"cue": "Strum cue", "chord": "Chord", "play": "Played stretch start", "stop": "Played stretch end"}
GRIDS = (("off", None), ("beat", 1.0), ("half beat", 0.5), ("quarter beat", 0.25))


class Editor:
    def __init__(self, session):
        self.session = session
        self.play = [list(p) for p in (session.play or [])]
        self.pos = 0.0
        self.grid = 1                                  # index into GRIDS: snapping on, to the beat
        self.dirty = False
        self._undo, self._redo = [], []
        self._beats = None
        self._sync()

    # ------------------------------------------------------------ basics
    @property
    def score(self):
        return self.session.score

    @property
    def is_guitar(self):
        return self.score.role == "guitar"

    def end(self):
        return self.session.end(self.session.opts.audio_offset)

    def _sync(self):
        """After any change: keep things sorted and rebuild the events the previews play."""
        sc = self.score
        sc.chords.sort(key=lambda c: c.t)
        sc.cues = sorted(sc.cues)
        self.play.sort()
        self.session.play = [tuple(p) for p in self.play]
        self.session.events = compose.events_from_score(sc)
        self.session.problems = compose.verify_events(self.session.events, sc)
        self._beats = None

    def _snapshot(self):
        return copy.deepcopy((self.score.chords, self.score.cues, self.play, self.score.end))

    def _restore(self, snap):
        self.score.chords, self.score.cues, self.play, self.score.end = copy.deepcopy(snap)
        self._sync()

    def _edit(self, fn):
        before = self._snapshot()
        try:
            r = fn()
        except Exception:
            self._restore(before)
            raise
        self._undo.append(before)
        self._redo.clear()
        self.dirty = True
        self._sync()
        return r

    def undo(self):
        if not self._undo:
            raise EditorError("nothing to undo")
        self._redo.append(self._snapshot())
        self._restore(self._undo.pop())
        self.dirty = True

    def redo(self):
        if not self._redo:
            raise EditorError("nothing to redo")
        self._undo.append(self._snapshot())
        self._restore(self._redo.pop())
        self.dirty = True

    # ------------------------------------------------------------ the grid
    def beat_list(self):
        if self._beats is None:
            self._beats = self.session.beats()
        return self._beats

    def bar_beat(self, t):
        """-> (bar, beat, seconds after that beat), counting from bar 1 beat 1; bars use the first time signature."""
        b = self.beat_list()
        if not b:
            return 1, 1, t
        per = int(self.score.sigs[0][1]) if self.score.sigs else 4
        i = max(bisect.bisect_right([x[0] for x in b], t + 1e-9) - 1, 0)
        return i // per + 1, i % per + 1, t - b[i][0]

    def where(self, t):
        bar, beat, after = self.bar_beat(t)
        ms = round(after * 1000)
        near = "on the beat" if abs(ms) <= 2 else "%d ms after the beat" % ms
        b = self.beat_list()
        if b and abs(ms) > 2:
            i = bisect.bisect_right([x[0] for x in b], t)
            if i < len(b) and b[i][0] - t < after:
                near = "%d ms before beat %d" % (round((b[i][0] - t) * 1000), (beat % (int(self.score.sigs[0][1]) if self.score.sigs else 4)) + 1)
        return "bar %d beat %d, %s" % (bar, beat, near)

    def snap(self, t):
        """The nearest grid time at the current grid size (t unchanged when snapping is off)."""
        step = GRIDS[self.grid][1]
        b = self.beat_list()
        if step is None or not b:
            return t
        times = [x[0] for x in b]
        cands = []
        for i in (bisect.bisect_left(times, t) - 1, bisect.bisect_left(times, t)):
            if 0 <= i < len(times):
                a = times[i]
                nxt = times[i + 1] if i + 1 < len(times) else a + (times[i] - times[i - 1] if i else 0.5)
                n = int(round(1 / step))
                cands += [a + (nxt - a) * k / n for k in range(n + 1)]
        return min(cands, key=lambda c: abs(c - t)) if cands else t

    def grid_step(self, t, d):
        """The grid time just after (d > 0) or just before (d < 0) t, at the current grid size (a beat when snapping is off)."""
        step = GRIDS[self.grid][1] or 1.0
        times = [x[0] for x in self.beat_list()]
        n = int(round(1 / step))
        pts = []
        for a, b in zip(times, times[1:]):
            pts += [a + (b - a) * k / n for k in range(n)]
        pts += times[-1:]
        if d > 0:
            return next((p for p in pts if p > t + TOL), t)
        return next((p for p in reversed(pts) if p < t - TOL), t)

    def grid_name(self):
        return GRIDS[self.grid][0]

    def cycle_grid(self):
        self.grid = (self.grid + 1) % len(GRIDS)
        return self.grid_name()

    # ------------------------------------------------------------ moving the playhead
    def goto(self, t):
        self.pos = min(max(float(t), 0.0), max(self.end(), 0.0))
        return self.pos

    def move_by(self, seconds):
        return self.goto(self.pos + seconds)

    def move_beats(self, n):
        """Playhead to the nth beat from here (the next one, when it is between beats and n is 1)."""
        times = [x[0] for x in self.beat_list()]
        if not times:
            return self.move_by(n)
        if n > 0:
            i = bisect.bisect_right(times, self.pos + TOL) - 1 + n
        else:
            i = bisect.bisect_left(times, self.pos - TOL) + n
        i = min(max(i, 0), len(times) - 1)
        return self.goto(times[i])

    def move_bars(self, n):
        per = int(self.score.sigs[0][1]) if self.score.sigs else 4
        return self.move_beats(n * per)

    def next_item(self, direction=1):
        """Playhead to the next (or previous) event; None when there is none."""
        its = self.items()
        if direction > 0:
            for it in its:
                if it.t > self.pos + TOL:
                    self.goto(it.t)
                    return it
        else:
            for it in reversed(its):
                if it.t < self.pos - TOL:
                    self.goto(it.t)
                    return it
        return None

    def describe_position(self):
        nxt = next((i for i in self.items() if i.t > self.pos + TOL), None)
        s = "%s, %s" % (self.clock(self.pos), self.where(self.pos))
        here = [i for i in self.items() if abs(i.t - self.pos) <= TOL]
        if here:
            s += "; here: " + ", ".join("%s %s" % (KIND_NAMES[i.kind].lower(), i.text) for i in here)
        if nxt:
            s += "; next: %s at %s" % (KIND_NAMES[nxt.kind].lower() + (" " + nxt.text if nxt.text else ""), self.clock(nxt.t))
        return s

    @staticmethod
    def clock(t):
        m, s = divmod(max(t, 0.0), 60.0)
        return "%d:%06.3f" % (int(m), s)

    # ------------------------------------------------------------ the list
    def items(self):
        """Every editable event in time order: strum cues, chords, played stretches.  Beats are the grid, not items."""
        out = []
        for i, c in enumerate(self.score.chords):
            out.append(Item("chord", c.t, i, c.name))
        for i, t in enumerate(self.score.cues):
            out.append(Item("cue", t, i, ""))
        for i, (a, b) in enumerate(self.play):
            out.append(Item("play", a, i, "to %s" % self.clock(b), end=b))
            out.append(Item("stop", b, i, "from %s" % self.clock(a)))
        order = {"chord": 0, "play": 1, "cue": 2, "stop": 3}
        return sorted(out, key=lambda it: (round(it.t, 6), order[it.kind]))

    def find(self, kind, t):
        return next((i for i in self.items() if i.kind == kind and abs(i.t - t) <= TOL), None)

    # ------------------------------------------------------------ edits
    def _need_guitar(self, what):
        if not self.is_guitar:
            raise EditorError("%s: this is a drum song, which has no chords or strum cues (the beat grid and the audio offset are what you can adjust)" % what)

    def add_cue(self, t=None, snap=True):
        self._need_guitar("add a strum cue")
        t = self.pos if t is None else t
        t = self.snap(t) if snap else t
        t = min(max(t, 0.0), self.score.end or t)
        if any(abs(c - t) <= TOL for c in self.score.cues):
            raise EditorError("there is already a strum cue at %s" % self.clock(t))
        self._edit(lambda: self.score.cues.append(t))
        return self.find("cue", t)

    def add_chord(self, name, t=None):
        self._need_guitar("add a chord")
        pc, q, ap = compose.parse_chord_symbol(name)
        t = self.snap(self.pos if t is None else t)
        t = 0.0 if t < TOL else t

        def go():
            self.score.chords[:] = [c for c in self.score.chords if abs(c.t - t) > TOL]
            self.score.chords.append(compose.Chord(t, pc, q, ap, name))
        if not self.score.chords and t > 0:
            raise EditorError("a song starts on a chord: add the first chord at 0:00")
        self._edit(go)
        return self.find("chord", t)

    def rename_chord(self, item, name):
        if item.kind != "chord":
            raise EditorError("select a chord to rename")
        pc, q, ap = compose.parse_chord_symbol(name)

        def go():
            c = self.score.chords[item.index]
            c.root_pc, c.quality, c.approx, c.label = pc, q, ap, name
        self._edit(go)
        return self.find("chord", item.t)

    def delete(self, item):
        if item.kind == "chord":
            if item.index == 0:
                raise EditorError("the first chord stays: a song starts on a chord (rename it instead)")
            self._edit(lambda: self.score.chords.pop(item.index))
        elif item.kind == "cue":
            self._edit(lambda: self.score.cues.pop(item.index))
        else:
            self._edit(lambda: self.play.pop(item.index))
        self.goto(min(item.t, self.pos))

    def move(self, item, dt=None, to=None, snapped=False):
        """Move one event by dt seconds (exact), or to a time (snapped to the grid when ``snapped``).  -> the moved Item."""
        t = to if to is not None else item.t + dt
        if snapped:
            t = self.snap(t)
        t = max(t, 0.0)
        if item.kind == "chord":
            if item.index == 0:
                raise EditorError("the first chord stays at 0:00")
            if t < TOL:
                raise EditorError("only the first chord can be at 0:00")
            self._edit(lambda: setattr(self.score.chords[item.index], "t", t))
        elif item.kind == "cue":
            if any(abs(c - t) <= TOL for i, c in enumerate(self.score.cues) if i != item.index):
                raise EditorError("there is already a strum cue at %s" % self.clock(t))
            self._edit(lambda: self.score.cues.__setitem__(item.index, t))
        else:
            k = 0 if item.kind == "play" else 1
            lo, hi = self.play[item.index]
            if (k == 0 and t >= hi - TOL) or (k == 1 and t <= lo + TOL):
                raise EditorError("a played stretch must end after it starts")
            self._edit(lambda: self.play[item.index].__setitem__(k, t))
        self.goto(t)
        return self.find(item.kind, t)

    def ripple(self, dt, from_t=None):
        """Move every cue, chord (not the first) and played stretch from ``from_t`` (default the playhead) on, by dt."""
        f = (self.pos if from_t is None else from_t) - TOL
        n = [0]

        def go():
            for c in self.score.chords[1:]:
                if c.t >= f:
                    c.t = max(c.t + dt, TOL); n[0] += 1
            for i, t in enumerate(self.score.cues):
                if t >= f:
                    self.score.cues[i] = max(t + dt, 0.0); n[0] += 1
            for p in self.play:
                for k in (0, 1):
                    if p[k] >= f:
                        p[k] = max(p[k] + dt, 0.0); n[0] += 1
        self._edit(go)
        return n[0]

    def quantize(self, items=None):
        """Snap strum cues (all, or the given items) to the current grid.  -> how many moved."""
        if GRIDS[self.grid][1] is None:
            raise EditorError("snapping is off: choose a grid first (View, Grid)")
        which = {i.index for i in (items or self.items()) if i.kind == "cue"}
        n = [0]

        def go():
            new = list(self.score.cues)
            for i in which:
                s = self.snap(new[i])
                if abs(s - new[i]) > TOL / 5:
                    n[0] += 1
                new[i] = s
            self.score.cues = sorted(set(round(x, 6) for x in new))
        self._edit(go)
        return n[0]

    def add_play(self, a, b):
        if b <= a:
            raise EditorError("a played stretch must end after it starts")
        for x, y in self.play:
            if a < y and b > x:
                raise EditorError("that overlaps the stretch %s to %s" % (self.clock(x), self.clock(y)))
        self._edit(lambda: self.play.append([a, b]))

    # ------------------------------------------------------------ audio offset (belongs to the build, not the chart)
    def set_audio_offset(self, v):
        self.session.opts.audio_offset = round(float(v), 3)
        return self.session.opts.audio_offset

    def nudge_audio(self, dt):
        return self.set_audio_offset(self.session.opts.audio_offset + dt)

    # ------------------------------------------------------------ saving and building
    def text(self):
        return compose.edit_text(self.score, [tuple(p) for p in self.play])

    def save(self, path):
        with open(path, "w", encoding="utf-8") as f:
            f.write(self.text())
        self.dirty = False

    def build(self, out, edit_path):
        """Write the edit file and run ``compose make`` with it.  -> (exit code, text)."""
        self.save(edit_path)
        o = builder.copy(self.session.opts, edit=edit_path, out=out)
        return builder.build(o)


# ---------------------------------------------------------------- menus and keys: one list for the window and its help
# (name, menu, label, accelerator, help).  Accelerators with no modifier are left to the list itself (arrows, Delete, Insert).
COMMANDS = [
    ("settings", "File", "Song &settings...", "Ctrl+Shift+O", "Choose the music, the audio and the instrument"),
    ("open_edit", "File", "&Open edit file...", "Ctrl+O", "Load chords, cues and played stretches from an edit file"),
    ("save", "File", "&Save edit file", "Ctrl+S", "Write the edit file"),
    ("save_as", "File", "Save edit file &as...", "Ctrl+Shift+S", "Write the edit file somewhere else"),
    ("build", "File", "&Build the song...", "Ctrl+B", "Write the .pjs"),
    ("save_wav", "File", "Save &preview as WAV...", "Ctrl+Shift+W", "Keep what the preview plays"),
    ("quit", "File", "&Quit", "Ctrl+Q", "Close the editor"),

    ("undo", "Edit", "&Undo", "Ctrl+Z", "Undo the last edit"),
    ("redo", "Edit", "&Redo", "Ctrl+Y", "Redo"),
    ("insert_cue", "Edit", "Insert strum &cue at the playhead", "Insert", "Add a strum cue (on the grid when snapping is on)"),
    ("insert_chord", "Edit", "Insert c&hord at the playhead...", "Ctrl+Insert", "Add a chord; type its name"),
    ("rename", "Edit", "Re&name chord...", "F2", "Change the selected chord"),
    ("delete", "Edit", "&Delete the selected event", "Delete", "Remove a cue, chord or played stretch edge"),
    ("nudge_l", "Edit", "Move selected &earlier by 10 ms", "Alt+Left", "Exact nudge"),
    ("nudge_r", "Edit", "Move selected &later by 10 ms", "Alt+Right", "Exact nudge"),
    ("nudge_l100", "Edit", "Move selected earlier by 100 ms", "Alt+Shift+Left", "Exact nudge"),
    ("nudge_r100", "Edit", "Move selected later by 100 ms", "Alt+Shift+Right", "Exact nudge"),
    ("move_l", "Edit", "Move selected to the previous grid step", "Ctrl+Alt+Left", "Move by one grid step"),
    ("move_r", "Edit", "Move selected to the next grid step", "Ctrl+Alt+Right", "Move by one grid step"),
    ("ripple_l", "Edit", "Move everything from the playhead on 10 ms earlier", "Ctrl+Alt+Shift+Left", "Ripple edit"),
    ("ripple_r", "Edit", "Move everything from the playhead on 10 ms later", "Ctrl+Alt+Shift+Right", "Ripple edit"),
    ("quantize", "Edit", "&Quantize strum cues to the grid", "Ctrl+U", "Snap every cue to the grid"),
    ("play_start", "Edit", "Start a played stretch at the playhead", "Ctrl+Shift+B", "For guitar-only audio (Perfect Play): the start"),
    ("play_end", "Edit", "End the played stretch at the playhead", "Ctrl+Shift+E", "The end of the stretch begun with the previous command"),

    ("play", "Play", "&Play or stop from the playhead", "Space", "Hear the audio and the chart's marks from here"),
    ("excerpt", "Play", "Play a short &excerpt around the playhead", "Ctrl+Space", "One second before the playhead, four seconds in all"),
    ("tap", "Play", "&Tap a strum cue while playing", "F8", "Adds a cue where the music is now, less the tap latency"),
    ("tap_latency", "Play", "Tap &latency...", "Ctrl+F8", "How many milliseconds late your taps usually are"),

    ("beat_r", "Go", "Next &beat", "Ctrl+Right", "Playhead one beat on"),
    ("beat_l", "Go", "Previous beat", "Ctrl+Left", "Playhead one beat back"),
    ("bar_r", "Go", "Next &bar", "Ctrl+Shift+Right", "Playhead one bar on"),
    ("bar_l", "Go", "Previous bar", "Ctrl+Shift+Left", "Playhead one bar back"),
    ("ten_r", "Go", "Forward 10 seconds", "Ctrl+PageDown", "Playhead 10 seconds on"),
    ("ten_l", "Go", "Back 10 seconds", "Ctrl+PageUp", "Playhead 10 seconds back"),
    ("item_r", "Go", "Next event", "Ctrl+Down", "Playhead to the next cue, chord or stretch edge"),
    ("item_l", "Go", "Previous event", "Ctrl+Up", "Playhead to the previous one"),
    ("start", "Go", "Song &start", "Ctrl+Home", "Playhead to 0:00"),
    ("finish", "Go", "Song &end", "Ctrl+End", "Playhead to the end"),
    ("goto", "Go", "&Go to time...", "Ctrl+G", "Type a time such as 1:23.5"),
    ("say", "Go", "&Say the position", "Ctrl+P", "Bar, beat, time, what is here and what comes next"),

    ("audio_l10", "Audio", "Audio &earlier by 10 ms", "F3", "Move the audio against the chart"),
    ("audio_r10", "Audio", "Audio &later by 10 ms", "F4", "Move the audio against the chart"),
    ("audio_l100", "Audio", "Audio earlier by 100 ms", "Shift+F3", "Move the audio against the chart"),
    ("audio_r100", "Audio", "Audio later by 100 ms", "Shift+F4", "Move the audio against the chart"),
    ("audio_l1000", "Audio", "Audio earlier by 1 second", "Ctrl+F3", "Move the audio against the chart"),
    ("audio_r1000", "Audio", "Audio later by 1 second", "Ctrl+F4", "Move the audio against the chart"),
    ("audio_set", "Audio", "Set the audio &offset...", "F5", "Type the offset in seconds"),
    ("audio_zero", "Audio", "&Reset the audio offset", "Shift+F5", "Back to zero"),
    ("measure", "Audio", "&Measure the offset against the reference...", "F6", "Choose the recording the chart was made against"),

    ("t_beat", "View", "Hear &beat clicks", "Ctrl+1", "Check item: clicks on the beat"),
    ("t_strum", "View", "Hear &strums", "Ctrl+2", "Check item: a tone at each strum cue"),
    ("t_chord", "View", "Hear &chord changes", "Ctrl+3", "Check item: a low tone at each chord"),
    ("t_split", "View", "Audio in the &left ear, marks in the right", "Ctrl+4", "Check item"),
    ("grid", "View", "Change the &grid (off, beat, half beat, quarter beat)", "F9", "Cycles; snapping applies to inserts, moves and quantize"),

    ("keys", "Help", "&Keys and commands", "F1", "List every command and its key"),
]


def accelerator_problems():
    """Duplicate keys in COMMANDS (empty when fine)."""
    seen, out = {}, []
    for name, _menu, _label, acc, _help in COMMANDS:
        if acc:
            if acc in seen:
                out.append("%s is used by both %s and %s" % (acc, seen[acc], name))
            seen[acc] = name
    return out


def keys_help():
    """The commands as text, grouped by menu, for the Help command."""
    lines, last = [], None
    for _name, menu, label, acc, hlp in COMMANDS:
        if menu != last:
            lines += ["", menu.upper()]
            last = menu
        lines.append("  %-24s %s. %s" % (acc or "(menu only)", label.replace("&", "").rstrip("."), hlp))
    return "\n".join(lines).strip()
