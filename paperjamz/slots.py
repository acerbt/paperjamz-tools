"""paperjamz.slots - the virtual song manager: three slots of four minutes each, twelve minutes in all.

A song that runs past four minutes takes its own slot and the one to its right (and one past eight minutes takes all
three, so it must start in slot 1). Pure Python, no audio: the player keeps the decoded songs and asks this class
where they fit. [ears: the slot sizes and the "slot to its right" rule; assumed: songs may not overlap, and a
covered slot picks the song that covers it]
"""
import math

N_SLOTS = 3
SLOT_SECONDS = 240.0


class SlotError(ValueError):
    """A song does not fit where it was put. The message says why, in a sentence that can be read aloud."""


def slots_needed(seconds):
    return max(1, int(math.ceil(seconds / SLOT_SECONDS - 1e-9)))


def minutes(seconds):
    m, s = divmod(int(round(seconds)), 60)
    return "%d:%02d" % (m, s)


class SlotBank:
    def __init__(self):
        self._owner = [None] * N_SLOTS          # for each slot, the slot where its song starts
        self._items = {}                        # start slot -> (title, seconds, payload)

    def check(self, slot, seconds, title="This song"):
        """Raise SlotError unless a song of `seconds` fits starting in `slot` (0..2)."""
        if not 0 <= slot < N_SLOTS:
            raise SlotError("Slot must be 1 to %d" % N_SLOTS)
        need = slots_needed(seconds)
        if need > N_SLOTS:
            raise SlotError("%s is %s long. The three slots hold %d minutes in all" % (
                title, minutes(seconds), int(N_SLOTS * SLOT_SECONDS // 60)))
        if slot + need > N_SLOTS:
            last = N_SLOTS - need + 1
            raise SlotError("%s is %s long, so it needs %d slots: put it in slot %s" % (
                title, minutes(seconds), need, " or ".join(str(i) for i in range(1, last + 1))))
        for i in range(slot, slot + need):
            o = self._owner[i]
            if o is not None:
                raise SlotError("Slot %d is taken by %s. Clear it first" % (i + 1, self._items[o][0]))
        return need

    def place(self, slot, seconds, title="This song", payload=None):
        need = self.check(slot, seconds, title)
        for i in range(slot, slot + need):
            self._owner[i] = slot
        self._items[slot] = (title, seconds, payload)
        return need

    def first_fit(self, seconds):
        """The first slot (0..2) where a song of `seconds` fits, or None."""
        for slot in range(N_SLOTS):
            try:
                self.check(slot, seconds)
                return slot
            except SlotError:
                continue
        return None

    def clear(self, slot):
        """Remove the song that covers `slot`; returns its title, or None if the slot was empty."""
        o = self._owner[slot] if 0 <= slot < N_SLOTS else None
        if o is None:
            return None
        title = self._items.pop(o)[0]
        self._owner = [None if x == o else x for x in self._owner]
        return title

    def song_at(self, slot):
        """(start slot, title, seconds, payload) of the song covering `slot`, or None."""
        o = self._owner[slot] if 0 <= slot < N_SLOTS else None
        if o is None:
            return None
        title, seconds, payload = self._items[o]
        return o, title, seconds, payload

    def filled(self):
        """Every slot in use, including the right-hand part of a long song."""
        return frozenset(i for i, o in enumerate(self._owner) if o is not None)

    def starts(self):
        """Only the slots where a song begins: the ones that can be selected."""
        return frozenset(i for i, o in enumerate(self._owner) if o == i)

    def labels(self):
        """Three short strings for the menu and the GUI."""
        out = []
        for i, o in enumerate(self._owner):
            if o is None:
                out.append("empty")
            elif o == i:
                title, seconds, _ = self._items[o]
                out.append("%s (%s)" % (title, minutes(seconds)))
            else:
                out.append("%s, continued" % self._items[o][0])
        return tuple(out)

    def used_seconds(self):
        return sum(s for _, s, _ in self._items.values())

    def __len__(self):
        return len(self._items)
