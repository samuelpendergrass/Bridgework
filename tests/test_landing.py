"""From one song into the next: the next song's first downbeat lands on a beat of the song before, whatever
the two tempos, and what still rings keeps its own speed while the set's tempo changes."""
import re
from pathlib import Path
from types import SimpleNamespace as N

import pytest

from bridgework import app, service
from bridgework import song_import as si


def _song(folder):
    """A 2-bar count off, its Ending downbeat at beat 32, ringing on to 40."""
    secs = [si.Section("Count Off", 0), si.Section("Verse 1", 8), si.Section("Ending", 32), si.Section("", 40)]
    return si.Song(Path(folder), str(folder), "C", 70.0, 4, [], secs, length=40)


@pytest.fixture
def lay(monkeypatch):
    monkeypatch.setattr(service.si, "read_multitracks", _song)

    def run(tempos, same_key_gap=0, key_change=None, **second):
        items = [service.PlanItem("song", f"S{i}", key="C", id=str(i), bpm=b) for i, b in enumerate(tempos)]
        for k, v in second.items():
            setattr(items[1], k, v)
        return service.lay_out(items, lambda t: t, same_key_gap=same_key_gap, key_change=key_change)
    return run


def landing(x, k=1):
    """Beats of song k-1, in real time, from its Ending downbeat (where its audio plays it) to song k's downbeat."""
    a, b = x.songs[k - 1], x.songs[k]
    bend = x.bend(a)
    end = bend.to_set(a.end) if bend else a.end
    down = b.start + b.count_in
    return (x.seconds(0, down) - x.seconds(0, end)) * a.bpm / 60


@pytest.mark.parametrize("a, b, beat, bar", [(66, 72, 8, 8), (66, 128, 5, 8), (72, 66, 9, 12), (128, 66, 16, 16), (128, 132, 8, 8),
                                             (66, 66, 8, 8), (100, 100.6, 8, 8), (100.6, 100, 8, 8)])
def test_the_next_song_lands_on_the_beat(lay, a, b, beat, bar):
    for on, want in (("beat", beat), ("bar", bar)):
        x = lay([a, b], land_on=on)
        assert x.joins["0|1"].land == want
        assert landing(x) == pytest.approx(want, abs=1e-6)
        assert x.songs[1].start % 1 == 0
        assert all(20 <= bpm <= 999 for _t, bpm in x.tempo)
        assert x.seconds(x.songs[1].start + 8, x.songs[1].start + 40) == pytest.approx(32 * 60 / b)     # its own tempo from its downbeat


@pytest.mark.parametrize("land", [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 20])
@pytest.mark.parametrize("a, b", [(66, 72), (66, 128), (128, 66), (72, 72), (90, 83)])
def test_a_beat_set_by_hand_is_where_it_lands(lay, a, b, land):
    x = lay([a, b, a], land_before=float(land))
    assert landing(x) == pytest.approx(land, abs=1e-6)
    assert x.joins["0|1"].hand == "land"
    assert landing(x, 2) == pytest.approx(x.joins["1|2"].beat, abs=1e-6)      # and the next one isn't moved by it
    assert all(20 <= bpm <= 999 for _t, bpm in x.tempo)
    assert [t for t, _ in x.tempo] == sorted(t for t, _ in x.tempo)


def test_a_key_change_waits_for_its_pad(lay):
    x = lay([66, 80], key_change=lambda prev, item, song: (3.0, 0.0))
    j = x.joins["0|1"]
    assert (j.land, j.bar) == (10, 12) and j.gap >= 3 - 0.05


def test_a_gap_set_before_stays_where_it_was(lay):
    for a, b in ((66, 72), (72, 72)):
        x = lay([a, b, a], gap_before=0.25)
        assert x.songs[1].start == 33                      # a quarter bar from the Ending to the count-in
        assert x.joins["0|1"].hand == "gap"
        # a part bar used to push the song after it to the next bar line
        assert x.joins["1|2"].land == lay([a, b, a]).joins["1|2"].land
        # a short bar puts each song on one of the set's bar lines
        assert x.meters[:2] == [(32, "1/4"), (33, "4/4")]


def test_the_ring_out_keeps_its_own_speed(lay):
    x = lay([66, 128])
    a, bend = x.songs[0], x.bend(x.songs[0])
    clip = si._audio_clip(_stem(), _with(a.song, 66), 0, si.Placement("x", 0, 40, 0, fade=2.0), 0.0, bend=bend)
    v = lambda tag: float(re.search(rf'<{tag} Value="([^"]*)"', clip).group(1))
    marks = [(float(s), float(b)) for s, b in re.findall(r'SecTime="([^"]*)" BeatTime="([^"]*)"', clip)]
    at = si._between(marks)
    for beat in (0, 10, 31.5, 32.5, 36, 40):               # each moment of the file plays when it would have at 66
        t = bend.to_set(beat)
        assert x.seconds(0, t) == pytest.approx(beat * 60 / 66)
        assert at(t) == pytest.approx(beat * 60 / 66)
    assert v("CurrentEnd") == v("LoopEnd") == pytest.approx(bend.to_set(40))
    assert x.seconds(v("CurrentEnd") - v("FadeOutLength"), v("CurrentEnd")) == pytest.approx(2 * 60 / 66)
    plain = si._audio_clip(_stem(), _with(a.song, 66), 0, si.Placement("x", 0, 30, 0), 0.0)
    assert plain == si._audio_clip(_stem(), _with(a.song, 66), 0, si.Placement("x", 0, 30, 0), 0.0, bend=bend)    # over before it


def _stem():
    return si.Stem(name="Bass", file="bass.wav", frames=48000 * 60, rate=48000, size=1)


def _with(song, bpm):
    song.bpm = bpm
    return song


def test_the_services_edits_say_where_a_song_lands():
    raw = [N(id=i, kind="song", title=i, arrangement="", key="", sequence=[]) for i in "ab"]
    edits = lambda t: app.apply_state(raw, {"transitions": {"a|b": t}})[1]
    assert (edits({"land": 9, "gap": 1}).land_before, edits({"on": "bar"}).land_on, edits({}).land_on) == (9, "bar", "beat")
    assert edits({"gap": 1}).land_before is None and edits({"gap": 1}).gap_before == 1
