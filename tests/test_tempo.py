"""A song that slows down partway through (tempo.py): where the tempo eases, how long things last then, what the set's
tempo lane says, and that the next song follows from the slower tempo."""
import math
import re

import pytest

from bridgework import als, app, arrange, editor_arrangements, service, tempo
from bridgework import song_import as si
from tests import test_full_service as made_up
from tests.test_landing import _song, landing

FULL = ["Verse 1", {"name": "Chorus", "slow": {"by": 2, "bars": 2}}, "Ending"]


def parts(*rows):
    """Placements from (name, beats, slow)."""
    out, t = [], 0.0
    for name, beats, slow in rows:
        out.append(si.Placement(name, t, t + beats, t, slow=slow))
        t += beats
    return out


def counted(steps, ramps, a, b, n=200000):
    """The same time added up beat by beat, without the formula."""
    d = (b - a) / n
    return sum(60 / tempo.at(steps, ramps, a + (i + .5) * d) * d for i in range(n))


def test_it_eases_into_the_section_and_stays():
    p = parts(("Count In", 8, None), ("Verse", 32, None), ("Down Chorus", 32, {"by": 2, "bars": 2}), ("Ending", 4, None))
    steps, ramps = tempo.of_song(p, 72, 4)
    assert (steps, ramps) == ([(32.0, 72), (40.0, 70)], [32.0])
    lane = [(0.0, 72)] + steps
    assert [tempo.at(lane, ramps, b) for b in (0, 32, 36, 40, 70)] == [72, 72, 71, 70, 70]
    assert tempo.seconds(lane, ramps, 0, 32) == pytest.approx(32 * 60 / 72)
    assert tempo.seconds(lane, ramps, 40, 72) == pytest.approx(32 * 60 / 70)
    assert tempo.seconds(lane, ramps, 10, 60) == pytest.approx(counted(lane, ramps, 10, 60), rel=1e-7)


def test_each_change_counts_from_the_one_before():
    p = parts(("Verse", 16, None), ("Bridge", 16, {"by": 4, "bars": 1}), ("Chorus", 16, {"by": -4, "bars": 0}))
    assert tempo.of_song(p, 80, 4) == ([(12.0, 80), (16.0, 76), (32.0, 80)], [12.0])


def test_it_never_eases_through_the_count_in_or_another_change():
    p = parts(("Count In", 8, None), ("Verse", 4, {"by": 9, "bars": 1}), ("Chorus", 4, {"by": 2, "bars": 8}), ("Tag", 4, {"by": 2, "bars": 8}))
    assert tempo.of_song(p, 72, 4) == ([(8.0, 72), (12.0, 70), (16.0, 68)], [8.0, 12.0])


def test_it_can_land_off_the_sections_start():
    p = parts(("Verse", 32, None), ("Chorus", 16, {"by": 2, "bars": 1, "at": -3}), ("Tag", 16, {"by": 1, "bars": 1, "at": 4}))
    assert tempo.of_song(p, 72, 4) == ([(25.0, 72), (29.0, 70), (48.0, 70), (52.0, 69)], [25.0, 48.0])


@pytest.mark.parametrize("raw, want", [({"by": 2, "bars": 1, "at": -3}, {"by": 2, "bars": 1, "at": -3}), ({"by": 2, "at": 0}, {"by": 2, "bars": 2}),
                                       ({"by": 2, "bars": 2}, {"by": 2, "bars": 2}), ({"by": 2}, {"by": 2, "bars": 2}), ({"by": 1.5, "bars": 99}, {"by": 1.5, "bars": 32}),
                                       ({"by": 0, "bars": 2}, None), ({"by": "2"}, None), ({"by": True}, None), ({"by": math.nan}, None), (2, None), (None, None)])
def test_what_is_kept(raw, want):
    assert tempo.clean(raw) == want
    got = editor_arrangements.clean_arrangements([{"name": "Down", "sequence": ["Verse", {"name": "Chorus", "slow": raw}]}])[0]["sequence"][1]
    assert got == ({"name": "Chorus", "slow": want} if want else "Chorus")


@pytest.fixture
def lay(monkeypatch):
    def song(folder):
        s = _song(folder)                       # count off 0, verse 8, chorus 20, Ending 32, ringing to 40
        s.sections.insert(2, si.Section("Chorus", 20))
        return s
    monkeypatch.setattr(service.si, "read_multitracks", song)

    def run(a, b, sequence=FULL, **second):
        items = [service.PlanItem("song", f"S{i}", key="C", id=str(i), bpm=v, sequence=s) for i, (v, s) in enumerate(((a, sequence), (b, [])))]
        for k, v in second.items():
            setattr(items[1], k, v)
        return service.lay_out(items, lambda t: t, same_key_gap=0)
    return run


@pytest.mark.parametrize("b", [70, 72, 128, 60])
def test_the_next_song_follows_the_slower_tempo(lay, b):
    x, plain = lay(72, b), lay(70, b, [])
    a = x.songs[0]
    assert a.end_bpm == 70 and x.joins["0|1"].land == plain.joins["0|1"].land
    bend = x.bend(a)
    end, down = (bend.to_set(a.end) if bend else a.end), x.songs[1].start + x.songs[1].count_in
    assert x.seconds(end, down) * 70 / 60 == pytest.approx(x.joins["0|1"].land, abs=1e-6)       # beats of the slower tempo
    at = bend.to_set if bend else float
    assert x.seconds(at(a.end), at(a.end + 6)) == pytest.approx(6 * 60 / 70)                        # and it rings on at it
    assert x.seconds(down, down + 20) == pytest.approx(20 * 60 / b)
    assert x.seconds(0, 20) == pytest.approx(a.seconds(0, 20)) == pytest.approx(12 * 60 / 72 + 480 / 2 * math.log(72 / 70))


def test_a_song_coming_in_during_the_slowdown_keeps_the_lane_in_order(lay):
    x = lay(72, 90, ["Verse 1", "Chorus", {"name": "Ending", "slow": {"by": 6, "bars": 3}}], land_before=2.0)
    beats = [t for t, _ in x.tempo]
    assert beats == sorted(beats) and all(20 <= v <= 999 for _, v in x.tempo)
    drawn = tempo.points(x.tempo, x.ramps)
    assert [t for t, _ in drawn] == sorted(t for t, _ in drawn)
    assert x.seconds(x.songs[1].start + 8, x.songs[1].start + 20) == pytest.approx(12 * 60 / 90)


def test_the_rehearsal_mixes_stay_at_one_tempo(lay):
    it = service.PlanItem("song", "S", key="C", id="0", sequence=FULL, steady=True)
    x = service.lay_out([it], lambda t: t)
    assert x.tempo == [(0.0, 70.0)] and not x.ramps


def lane(path):
    """The set's tempo lane: [(beat, bpm)] after the starting value."""
    xml = als.read_als(path)
    rows = re.findall(r'<FloatEvent Id="\d+" Time="([^"]*)" Value="([^"]*)" />', xml[si.main_track_at(xml):])
    return [(float(t), float(v)) for t, v in rows]


def test_the_built_service_eases_down(tmp_path, monkeypatch):
    from bridgework import libcache, songcache
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(libcache, "_mem", None)
    monkeypatch.setattr(songcache, "_facts", None)
    root = made_up._tracks_folder(tmp_path / "Tracks")
    real = app.apply_state

    def slowed(raw, state):                     # Morning Road (120), first time through, into its chorus
        items = real(raw, state)
        next(i for i in items if str(i.id) == "b").sequence = FULL
        return items
    monkeypatch.setattr(app, "apply_state", slowed)
    built = made_up._build(root)
    got = lane(built)
    k = next(i for i, (_, v) in enumerate(got) if v == 118)
    assert got[k - 1][1] == 120 and got[k][0] - got[k - 1][0] == 8           # two bars, in a straight line
    assert [t for t, _ in got] == sorted(t for t, _ in got)
    p = app.plan_payload(root, "1", "made-up")
    seg = [s for s in p["preview"]["segments"] if s["kind"] == "song"][1]
    chorus = next(x for x in seg["sections"] if x["name"] == "Chorus")
    assert (chorus["start"] - 1) * 4 == got[k][0]


def test_a_songs_own_set_eases_down_too(tmp_path, monkeypatch):
    from bridgework.cli import build_song
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    root = made_up._tracks_folder(tmp_path / "Tracks")
    f = next(p for p in (root / "Library").iterdir() if p.name.startswith("Morning Road"))
    out = build_song(f, root / "Config" / "Template" / "Template.als", sequence=FULL, arrangement="Down", show_stems=False)
    assert lane(out) == [(-63072000, 120), (16, 120), (24, 118)]
