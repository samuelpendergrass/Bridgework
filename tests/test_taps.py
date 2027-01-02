"""Each song's tempo tapped into gear over MIDI (taps.py)."""
import re
import xml.etree.ElementTree as ET
from types import SimpleNamespace as NS

from bridgework import als, app, boards, cues, service, taps
from bridgework.cli import build_song
from tests.test_cues import KEMPER, PEDALS, cue, hls, road, root, routed, tracks   # noqa: F401 (root is a fixture)
from tests.test_full_service import _build


def placed(*parts):
    """[(name, beats)] one after another."""
    out, t = [], 0.0
    for name, n in parts:
        out.append(NS(name=name, dst_start=t, dst_end=t + n))
        t += n
    return out


def test_when_a_tempo_is_tapped():
    song = placed(("Count In", 8), ("Verse", 32))
    assert taps.runs(song, 72, [], [], 40) == [(0, 72, 8)]                                  # every beat of the count-in
    assert taps.runs(placed(("Count Off", 4.5), ("Verse", 9)), 72, [], [], 99) == [(0, 72, 5)]
    assert taps.runs(placed(("Verse", 32)), 72, [], [], 99) == [(0, 72, 4)]                 # none: on its first beats
    assert taps.runs(placed(("Count In", 1), ("Verse", 32)), 72, [], [], 99) == [(0, 72, 4)]
    # eased from 24 to 32, then back at once at 36: tapped where it has landed, as far as the next change
    assert taps.runs(song, 72, [(24, 72), (32, 68), (35, 72)], [24], 40) == [(0, 72, 8), (32, 68, 3), (35, 72, 4)]
    assert taps.runs(song, 72, [(38.5, 60)], [], 40) == [(0, 72, 8), (38.5, 60, 2)]
    assert taps.runs(song, 72, [(39, 60)], [], 40) == [(0, 72, 8)]                          # too late for two
    assert taps.runs(song, 72, [(32, 68), (33, 72)], [], 40) == [(0, 72, 8)]                # back before it could be tapped
    assert taps.runs([], 72, [], [], 40) == []


def test_what_is_saved_about_tap_tempo():
    got = cues.clean_devices([dict(PEDALS, tap={"cc": "64", "value": 900}), dict(KEMPER, tap=True), {"type": "osc", "name": "x", "tap": {"cc": 1}}])
    assert [d.get("tap") for d in got] == [{"cc": 64, "value": 127}, None, None]


def envelope(path, track):
    """[(clip start, clip end, controller, [(beat, value)])] of a track."""
    t = next(t for t in ET.fromstring(als.read_als(path)).iter("MidiTrack") if t.find("Name/EffectiveName").get("Value") == track)
    ccs = {x.get("Id"): int(x.tag.split(".")[1]) - 2 for x in t.iter() if re.fullmatch(r"ControllerTargets\.\d+", x.tag)}
    return [(float(c.get("Time")), float(c.find("CurrentEnd").get("Value")), ccs[e.find("EnvelopeTarget/PointeeId").get("Value")],
             [(float(x.get("Time")), int(x.get("Value"))) for x in e.iter("FloatEvent")]) for c in t.iter("MidiClip") for e in c.iter("ClipEnvelope")]


def test_a_service_taps_every_songs_tempo(root):
    f = road(root)
    routed(root, "Helix")
    cues.save_devices(f, [dict(PEDALS, tap={"cc": 64, "value": 127})])
    cues.save(f, [cue(1, -4, "d1", "program", "Clean", n=3)])                       # in the count-in, so on its own track
    _build(root)
    p = app.plan_payload(root, "1", "made-up")
    songs = [s for s in p["preview"]["segments"] if s["kind"] == "song"]
    shown = [[(c["bar"], c["what"], c["taps"], c["off"]) for c in s["cues"] if c.get("taps")] for s in songs]
    assert len(songs) > 1 and all(x and x[0][0] == s["start"] and x[0][1] == f"Tempo {s['bpm']:g}" for x, s in zip(shown, songs))
    out = app.build_service(root, "1", "made-up", 1.0, "Default")
    path = root / "Services" / out["folder"] / out["file"]
    got = tracks(path)
    assert got["Helix tempo"][0] == got["Helix"][0] == "MidiOut/External.Dev:Network (Session 1)/11"
    assert {c[3] for c in got["Helix"][1]} == {3} and {c[3] for c in got["Helix tempo"][1]} == {-1}
    clips = envelope(path, "Helix tempo")
    assert [(a / 4 + 1, b - a) for a, b, *_ in clips] == [(x[0], x[2]) for s in shown for x in s]
    a, b, cc, points = clips[0]
    assert cc == 64 and points[:6] == [(-63072000, 127), (0.5, 127), (0.5, 0), (1, 0), (1, 127), (1.5, 127)] and points[-1] == (b - a - 0.5, 0)
    # one song left alone in this service
    i = songs[0]["row"]
    app.save_state(root, p["folder"], dict(p["state"], production={"tempo_off": {p["items"][i]["id"]: ["d1"]}}), p["state_rev"])
    off = app.plan_payload(root, "1", "made-up")
    assert [c["off"] for s in off["preview"]["segments"] if s["kind"] == "song" for c in s["cues"] if c.get("taps")] == [True] + [False] * (sum(map(len, shown)) - 1)
    out = app.build_service(root, "1", "made-up", 1.0, "Default")
    assert len(envelope(root / "Services" / out["folder"] / out["file"], "Helix tempo")) == len(clips) - 1 and "left out" not in out["log"]


def test_a_song_set_taps_too_and_nothing_changes_without_it(root):
    f = road(root)
    t = routed(root, "Helix")
    cues.save_devices(f, [dict(PEDALS, midi_out="", tap={"cc": 30, "value": 1})])
    out = build_song(f, t)
    [(a, _, cc, points)] = envelope(out, "Helix tempo")
    assert (a, cc, points[0][1]) == (0, 30, 1) and tracks(out)["Helix tempo"][0] == "MidiOut/External.Dev:Helix port/0"   # the template's own output
    cues.save_devices(f, [PEDALS])
    assert "Helix tempo" not in tracks(build_song(f, t))
    assert service.cue_parts(NS(songs=[])) == []


def test_taps_go_with_a_setlist_and_a_services_own_cues(root):
    f = road(root)
    cues.save_devices(f, [dict(PEDALS, tap={"cc": 64, "value": 127})])
    cues.save(f, [cue(1, 0, "d1", "program", "Lead", n=3)])
    _build(root)
    p = app.plan_payload(root, "1", "made-up")
    songs = lambda p: [s for s in p["preview"]["segments"] if s["kind"] == "song"]
    rows = lambda p: [[(c["bar"], c["what"]) for c in s["cues"] if c.get("taps")] for s in songs(p)]
    before, s = rows(p), next(s for s in songs(p) if any(not c.get("taps") for c in s["cues"]))
    app.save_state(root, p["folder"], dict(p["state"], production={
        "boards": {"d1": boards.read(hls(("Road", ["Lead", "Big"])))}, "cue_sets": {"d1": {"mode": "set"}},
        "cues": {p["items"][s["row"]]["id"]: {"d1": [{"key": s["sections"][-2]["key"], "at": 4, "do": "snapshot", "v": {"preset": "Road", "snap": "Big"}}]}}}), p["state_rev"])
    after = app.plan_payload(root, "1", "made-up")
    assert rows(after) == before and all(before)
    assert [c["what"] for c in songs(after)[songs(p).index(s)]["cues"] if not c.get("taps")] == ["Big · 01A Road"]
