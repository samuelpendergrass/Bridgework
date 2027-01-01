"""MIDI and OSC cues kept with a song: where they land, what they send, and the tracks they make (cues.py)."""
import re
import threading
import xml.etree.ElementTree as ET
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from bridgework import als, app, cues, editor, library, libcache, made, midi_ports, song_import as si, songcache
from bridgework.cli import build_song
from tests.test_full_service import _build, _midi_track, _tracks_folder
from tests.test_song_tab import _post

PEDALS = {"id": "d1", "type": "midi", "name": "Helix", "midi_out": "Network (Session 1)", "channel": 12}
KEMPER = {"id": "d2", "type": "midi", "name": "Kemper"}
MA3 = {"id": "d3", "type": "osc", "name": "Lights", "host": "10.0.0.5", "port": 8000}
OUT = ('<MidiOutputRouting>\n<Target Value="MidiOut/External.Dev:{0}/0" />\n<UpperDisplayString Value="{0}" />\n'
       '<LowerDisplayString Value="Ch. 1" />\n</MidiOutputRouting>')


def cue(section, at, device, do, label="", **v):
    return {"section": section, "at": at, "device": device, "do": do, "v": v, "label": label}


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(libcache, "_mem", None)
    monkeypatch.setattr(songcache, "_facts", None)
    return _tracks_folder(tmp_path / "Tracks")


def road(root) -> Path:
    return next(p for p in (root / "Library").iterdir() if p.name.startswith("Morning Road"))


def routed(root, *names):
    """Template.als with the lyrics track going to ProPresenter, and a track for each name going to its own port."""
    t = root / "Config" / "Template" / "Template.als"
    with_out = lambda track, port: track.replace("<DeviceChain>", "<DeviceChain>" + OUT.format(port), 1).replace(
        "</MainSequencer>", "<MidiControllers>" + "".join(f'<ControllerTargets.{n} Id="{1000 + n}"><LockEnvelope Value="0" /></ControllerTargets.{n}>'
                                                          for n in range(131)) + "</MidiControllers></MainSequencer>", 1)
    xml = als.read_als(t)
    lyrics = _midi_track(2, "Lyrics")
    assert lyrics in xml
    als.write_als(t, xml.replace(lyrics, with_out(lyrics, "ProPresenter") + "".join(
        with_out(_midi_track(50 + i, n), f"{n} port") for i, n in enumerate(names))))
    return t


def tracks(path):
    """{track name: (output, [(beat, end, clip name, program, bank, [(note, velocity)])])} for the MIDI tracks."""
    out = {}
    for t in ET.fromstring(als.read_als(path)).find("LiveSet/Tracks"):
        if t.tag != "MidiTrack":
            continue
        name = t.find("Name/EffectiveName").get("Value")
        assert name not in out, f"two tracks called {name}"
        target = t.find(".//MidiOutputRouting/Target")
        out[name] = (target.get("Value") if target is not None else None, [
            (float(c.get("Time")), float(c.find("CurrentEnd").get("Value")), c.find("Name").get("Value"),
             int(c.find("ProgramChange").get("Value")), int(c.find("BankSelectFine").get("Value")),
             [(int(k.find("MidiKey").get("Value")), n.get("Velocity")) for k in c.iter("KeyTrack") for n in k.iter("MidiNoteEvent")])
            for c in t.iter("MidiClip")])
    return out


def test_what_each_device_is_sent():
    devs = {d["type"]: d for d in cues.clean_devices([PEDALS, MA3])}
    say = lambda t, do, **v: cues.message(devs[t], cues.clean([cue(0, 0, "x", do, **v)])[0])
    assert say("midi", "program", n=9) == ("program", None, 9) and say("midi", "program", n=9, bank=2) == ("program", 2, 9)
    assert say("midi", "cc", n=69, value=2) == ("cc", 69, 2)
    assert say("midi", "note", n=12) == ("note", 12, 127)
    assert say("osc", "message", text='/cmd "Go+ Sequence 1"') == ("osc", '/cmd "Go+ Sequence 1"')
    assert say("osc", "message", text="light") is None and say("osc", "message") is None
    assert say("osc", "note", n=1) is None and cues.why_not(None, {}) == "its device was removed"


def test_devices_are_named_once_and_shared_by_every_song(root):
    got = cues.save_devices(road(root), [PEDALS, dict(PEDALS), {"type": "osc", "name": "Desk +OSC [x]"}, {"type": "nope"}])
    assert [(d["id"], d["name"]) for d in got] == [("d1", "Helix"), ("d2", "Helix 2"), ("d3", "Desk OSC x")]
    other = next(p for p in (root / "Library").iterdir() if p != road(root))
    assert cues.devices(other) == got
    with pytest.raises(ValueError):
        cues.save_devices(road(root), [dict(MA3, host="10.0.0.5] [/x")])
    assert cues.devices(other) == got


def test_cues_land_with_their_sections(root):
    song = si.read_multitracks(road(root))
    secs = si.source_sections(song)
    (_, v0, v1), (_, c0, c1) = secs[1], secs[2]
    got = cues.clean([cue(2, 0, "d1", "program", n=1), cue(2, -1, "d1", "program", n=2), cue(1, 4, "d1", "program", n=3),
                      cue(1, v1 - v0, "d1", "program", n=4), cue(99, 0, "d1", "program", n=5)])
    at = lambda ps: [(t, c["v"]["n"]) for t, c in cues.place(song, ps, got)]
    assert at(si.straight_through(song)) == [(v0 + 4, 3), (c0 - 1, 2), (c0, 1)]          # past its section, or none: silent
    chorus = lambda dst, **k: si.Placement("Chorus", c0, c1, dst, **k)
    assert at([chorus(0), chorus(c1 - c0), si.Placement("Verse 1", v0, v0 + 4, 100)]) == \
        [(0, 2), (0, 1), (c1 - c0 - 1, 2), (c1 - c0, 1)]                                   # each time; a short verse stops before its cue


def test_cues_follow_section_changes():
    old = [("Count In", 0, 8), ("Verse", 8, 40), ("Chorus", 40, 72), ("End", 72, 76)]
    cs = cues.clean([cue(1, 20, "d", "note"), cue(2, 0, "d", "note"), cue(2, -1, "d", "note"), cue(3, 0, "d", "note")])
    at = lambda new, moves, **k: sorted((c["section"], c["at"]) for c in cues.follow(cs, old, new, moves, **k))
    same = [(1, 20), (2, -1), (2, 0), (3, 0)]
    resized = [("Count In", 0, 8), ("Verse", 8, 44), ("Chorus", 44, 72), ("End", 72, 76)]
    assert at(resized, {k: k for k in range(4)}) == same and at(resized, None) == same      # on the corrected downbeat, and back
    assert at([old[0], ("Verse", 8, 72), old[3]], {0: 0, 1: 1, 2: 1, 3: 2}) == [(1, 20), (1, 31), (1, 32), (2, 0)]
    split = [old[0], ("Verse", 8, 24), ("Pre", 24, 40), old[2], old[3]]
    assert at(split, {0: 0, 1: 1, 2: 3, 3: 4}) == [(2, 4), (3, -1), (3, 0), (4, 0)]
    assert at([old[0], ("Chorus", 8, 40), ("End", 40, 44)], {0: 0, 2: 1, 3: 2}, drop=True) == [(1, -1), (1, 0), (2, 0)]


def test_a_song_set_has_a_track_per_device(root, capsys):
    f = road(root)
    template = routed(root, "Helix")
    cues.save_devices(f, [PEDALS, KEMPER, MA3])
    cues.save(f, [cue(1, 0, "d1", "program", "Clean & bright", n=9), cue(1, 0, "d1", "cc", n=69, value=2), cue(1, 0, "d2", "program", n=11),
                  cue(2, 0, "d3", "message", text='/cmd "Go+ Sequence 1"'), cue(2, 0, "d3", "message", text='/cmd "On Exec 201"'),
                  cue(2, 0, "gone", "note")])
    out = build_song(f, template)
    got = tracks(out)
    secs = si.source_sections(si.read_multitracks(f))
    v, c = secs[1][1], secs[2][1]
    assert got["Helix"][0] == "MidiOut/External.Dev:Network (Session 1)/11"           # the output picked in Settings, channel 12
    [(t, end, name, program, bank, notes)] = got["Helix"][1]
    assert (t, name, program, bank, notes) == (v, "Clean & bright · Program 9 + CC 69 = 2", 9, -1, []) and end >= secs[-1][2]
    assert got["Kemper"][0] == "MidiOut/None" and got["Kemper"][1][0][3:5] == (11, -1)  # not ProPresenter's port
    [track] = [t for t in ET.fromstring(als.read_als(out)).find("LiveSet/Tracks") if t.find("Name/EffectiveName").get("Value") == "Helix"]
    [env] = track.iter("ClipEnvelope")                                               # on the track's own CC 69
    assert env.find("EnvelopeTarget/PointeeId").get("Value") == track.find(".//ControllerTargets.71").get("Id") != "1071"
    assert {e.get("Value") for e in env.iter("FloatEvent")} == {"2"}
    assert [x[:1] + x[2:3] for x in got["Lights +OSC [10.0.0.5:8000]"][1]] == [(c, '/cmd "Go+ Sequence 1"; /cmd "On Exec 201"')]
    assert got["Lyrics Default +LYRICS"][0] == "MidiOut/External.Dev:ProPresenter/0"
    said = capsys.readouterr().out
    assert "The cues for Kemper have no MIDI output" in said and "The cues for Helix have no" not in said and "1 cue left out: its device was removed" in said
    ids = re.findall(r'<(?:Midi|Audio|Group|Return)Track Id="(\d+)"', als.read_als(out))
    assert len(ids) == len(set(ids))


def test_two_presets_and_notes_at_one_spot(root):
    song = si.read_multitracks(road(root))
    devs = cues.clean_devices([{"id": "m", "type": "midi", "name": "Box"}])
    cs = cues.clean([cue(1, 0, "m", "program", n=1), cue(1, 0, "m", "program", n=2), cue(1, 0, "m", "note", n=60), cue(1, 0, "m", "note", n=62, velocity=5)])
    [t] = cues.tracks([{"song": song, "placements": si.straight_through(song), "cues": cs, "start": 100.0, "end": 400.0}], devs)
    v = 100 + si.source_sections(song)[1][1]
    clips = [(float(c.get("Time")), float(c.find("CurrentEnd").get("Value")), c.find("ProgramChange").get("Value"),
              [(k.find("MidiKey").get("Value"), k.find("Notes/MidiNoteEvent").get("Velocity")) for k in c.iter("KeyTrack")])
             for c in map(ET.fromstring, t["clips"])]
    assert clips == [(v, v + 0.25, "1", []), (v + 0.25, 400, "2", [("60", "127"), ("62", "5")])]


def test_a_service_plays_each_songs_cues_where_it_plays(root):
    f = road(root)
    routed(root, "Helix")
    cues.save_devices(f, [dict(PEDALS, midi_out=""), MA3])
    cues.save(f, [cue(1, 0, "d1", "program", n=4), cue(2, 0, "d3", "message", text='/cmd "Go+ Sequence 1"')])
    got = tracks(_build(root))
    sections = [(t, n) for t, _, n, *_ in got["Sections"][1]]
    lights = [t for t, *_ in got["Lights +OSC [10.0.0.5:8000]"][1]]
    helix = [t for t, *_ in got["Helix"][1]]
    assert len(helix) == 2 and set(helix) < {t for t, n in sections if n == "Verse 1"}          # the song is in it twice
    assert len(lights) == 2 and set(lights) < {t for t, n in sections if n == "Chorus"}
    assert helix[0] < lights[0] and lights[1] < helix[1]                                        # the second is turned around
    assert got["Helix"][0] == "MidiOut/External.Dev:Helix port/0"


def test_a_song_without_cues_builds_as_before(root):
    f = road(root)
    cues.save_devices(f, [PEDALS])
    assert not [n for n in tracks(build_song(f, routed(root))) if "Helix" in n]
    cues.save(f, [])
    assert not cues.path_for(f).exists()


def test_the_editor_saves_cues_and_moves_them_with_the_sections(root):
    lib = root / "Library"
    f, _ = made.create(lib, root / "Config", {"title": "Plain", "key": "G", "bpm": 72, "sections": [
        {"id": "a", "name": "Verse 1", "bars": 8}, {"id": "b", "name": "Chorus", "bars": 8}]})
    server = ThreadingHTTPServer(("127.0.0.1", 0), editor.make_handler(f))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    try:
        assert _post(port, "/api/cue-devices", {"devices": [PEDALS]})[1]["devices"][0]["name"] == "Helix"
        assert _post(port, "/api/cue-devices", {"devices": [dict(MA3, host="a b")]})[0] == 400
        secs = [n for n, _, _ in si.source_sections(si.read_multitracks(f))]
        k = secs.index("Chorus")
        code, got = _post(port, "/api/cues", {"cues": [cue(k, 2, "d1", "note", n=2)]})
        assert code == 200 and got["cues"][0]["id"] == "c1" and cues.load(f) == got["cues"]
        spec = made.load(f)
        spec["sections"].reverse()
        code, got = _post(port, "/api/made", {"song": spec})
        assert code == 200, got
        song = got["song"]
        assert [(c["section"], c["at"]) for c in song["cues"]] == [(k - 1, 2)] and song["cue_devices"][0]["id"] == "d1"
    finally:
        server.shutdown()


def test_cues_come_along_between_copies(root):
    a, b = sorted((root / "Library").iterdir())
    cues.save(a, [cue(1, 0, "d1", "note", n=2)])
    assert library.bring(root, b, a, ["cues"], snapshot=False) == ["cues"] and cues.load(b) == cues.load(a)


def test_the_editor_says_when_a_cue_has_nowhere_to_go(root):
    f = road(root)
    cues.save_devices(f, [KEMPER])
    cues.save(f, [cue(1, 0, "d2", "program")])
    server = ThreadingHTTPServer(("127.0.0.1", 0), editor.make_handler(f))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        code, got = _post(server.server_address[1], "/api/build", {})
        assert code == 200 and "The cues for Kemper have no MIDI output" in got["message"], got
    finally:
        server.shutdown()


def test_midi_outputs_are_written_as_live_does():
    body = "<MidiTrack><MidiOutputRouting>\n\t<Target Value=\"MidiOut/None\" />\n\t<UpperDisplayString Value=\"None\" />\n\t<LowerDisplayString Value=\"\" />"
    # a track of the owner's set, saved by Live 12.4
    real = body.replace("MidiOut/None", "MidiOut/External.Dev:Network (Session 1)/11").replace('"None"', '"Network (Session 1)"').replace('Value=""', 'Value="Ch. 12"')
    assert cues.set_output(body, "Network (Session 1)", 12) == real and cues.set_output(real, "", 1) == body
    for name in ("Network (Session 1)", 'A & "B" \\1'):
        assert cues.output_of(cues.set_output(body, name, 3)) == name
    assert midi_ports.live_name("Network", "Session 1") == "Network (Session 1)" and midi_ports.live_name("Uno", "Uno") == "Uno"
    assert midi_ports.live_name("", "From Max") == "From Max"


def test_the_service_editor_shows_what_the_build_sends(root):
    f = road(root)
    cues.save_devices(f, [PEDALS, MA3])
    cues.save(f, [cue(1, 0, "d1", "program", "Lead", n=4), cue(2, 0, "d3", "message")])
    got = tracks(_build(root))
    p = app.plan_payload(root, "1", "made-up")
    shown = [c for s in p["preview"]["segments"] for c in s.get("cues") or []]
    lead = [c for c in shown if c["label"] == "Lead"]
    assert [(c["bar"] - 1) * 4 for c in lead] == [t for t, *_ in got["Helix"][1]] and {c["what"] for c in lead} == {"Program 4"}
    assert {(c["device"], c["why"]) for c in shown if c not in lead} == {("Lights", "it's empty")}
    first, turned = [s for s in p["preview"]["segments"] if s.get("cues")]
    within = lambda s, c: next(x["name"] for x in s["sections"] if x["start"] <= c["bar"] < x["end"])
    assert [within(first, c) for c in first["cues"]] == ["Verse 1", "Chorus"] and [within(turned, c) for c in turned["cues"]] == ["Chorus", "Verse 1"]
