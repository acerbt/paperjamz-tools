import pytest

from paperjamz.slots import N_SLOTS, SLOT_SECONDS, SlotBank, SlotError, minutes, slots_needed


def test_sizes():
    assert (N_SLOTS, SLOT_SECONDS) == (3, 240.0)
    assert [slots_needed(x) for x in (1, 239, 240, 240.5, 480, 481, 720)] == [1, 1, 1, 2, 2, 3, 3]
    assert minutes(185) == "3:05"


def test_a_short_song_takes_one_slot_and_a_long_one_takes_the_slot_to_its_right():
    b = SlotBank()
    assert b.place(0, 200, "A") == 1 and b.labels() == ("A (3:20)", "empty", "empty")
    assert b.place(1, 300, "B") == 2
    assert b.labels() == ("A (3:20)", "B (5:00)", "B, continued")
    assert b.filled() == frozenset({0, 1, 2})
    assert b.song_at(2)[:2] == (1, "B")                         # a covered slot picks the song that covers it


def test_it_must_fit_and_must_not_overlap():
    b = SlotBank()
    with pytest.raises(SlotError, match="needs 2 slots: put it in slot 1 or 2"):
        b.place(2, 300, "Long")
    with pytest.raises(SlotError, match="12 minutes in all"):
        b.place(0, 721, "Huge")
    with pytest.raises(SlotError, match="needs 3 slots: put it in slot 1"):
        b.place(1, 500, "Epic")
    b.place(1, 100, "Mid")
    with pytest.raises(SlotError, match="Slot 2 is taken by Mid"):
        b.place(0, 300, "Long")
    assert len(b) == 1                                           # failed placements leave nothing behind


def test_twelve_minutes_in_one_song_fills_every_slot():
    b = SlotBank()
    assert b.place(0, 720, "Epic") == 3
    assert b.filled() == frozenset({0, 1, 2}) and b.first_fit(10) is None


def test_clear_frees_every_slot_the_song_used():
    b = SlotBank()
    b.place(0, 300, "A")
    b.place(2, 100, "B")
    assert b.clear(1) == "A"                                     # clearing the covered half clears the whole song
    assert b.labels() == ("empty", "empty", "B (1:40)")
    assert b.clear(0) is None
    assert b.first_fit(300) == 0 and b.first_fit(100) == 0


def test_first_fit_skips_slots_that_cannot_hold_the_song():
    b = SlotBank()
    b.place(0, 100, "A")
    assert b.first_fit(300) == 1 and b.first_fit(100) == 1
    b.place(1, 100, "B")
    assert b.first_fit(300) is None and b.first_fit(100) == 2
