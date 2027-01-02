"""Tools > Match song loudness: how loud each song's group is as the set plays it, and turning the songs to match."""
import json
import math
import re
import shutil
import struct
import subprocess
import wave
from pathlib import Path

import pytest

from bridgework import als, app, match_loudness as ml, tools

FLOOR = "0.0003162277571"


def _mixer(fader, target, on=True, sends=()):
    held = "".join(f'<TrackSendHolder Id="{i}"><Send><LomId Value="0" /><Manual Value="{s}" /></Send><EnabledByUser Value="true" />'
                   f'</TrackSendHolder>' for i, s in enumerate(sends))
    return (f'<Mixer><Sends>{held}</Sends><Speaker><LomId Value="0" /><Manual Value="{"true" if on else "false"}" /></Speaker>'
            f'<Volume><LomId Value="0" /><Manual Value="{fader}" /><AutomationTarget Id="{target}" /></Volume></Mixer>')


def _track(tid, name, parent=-1, kind="AudioTrack", out="AudioOut/GroupTrack", clips="", fader=1, on=True, sends=(FLOOR,), auto=()):
    env = "".join(f'<FloatEvent Id="{i}" Time="{t}" Value="{v}" />' for i, (t, v) in enumerate(auto))
    env = (f'<Envelopes><AutomationEnvelope Id="0"><EnvelopeTarget><PointeeId Value="{tid}00" /></EnvelopeTarget><Automation>'
           f'<Events>{env}</Events></Automation></AutomationEnvelope></Envelopes>') if auto else "<Envelopes />"
    return (f'<{kind} Id="{tid}"><Name><EffectiveName Value="{name}" /></Name><AutomationEnvelopes>{env}</AutomationEnvelopes>'
            f'<TrackGroupId Value="{parent}" /><DeviceChain><AudioOutputRouting><Target Value="{out}" /></AudioOutputRouting>'
            f'{_mixer(fader, f"{tid}00", on, sends)}<MainSequencer><Sample><ArrangerAutomation><Events>{clips}</Events>'
            f'</ArrangerAutomation></Sample></MainSequencer></DeviceChain></{kind}>')


def _clip(a, b, file, gain=1, extra=""):
    return (f'<AudioClip Id="0" Time="{a}"><CurrentStart Value="{a}" /><CurrentEnd Value="{b}" /><Loop><LoopStart Value="0" />{extra}</Loop>'
            f'<IsWarped Value="true" /><SampleVolume Value="{gain}" /><WarpMarkers><WarpMarker Id="0" SecTime="0" BeatTime="0" />'
            f'<WarpMarker Id="1" SecTime="60" BeatTime="120" /></WarpMarkers><SampleRef><FileRef><RelativePath Value="{file}" />'
            f'</FileRef></SampleRef></AudioClip>')


def _set(folder: Path, *tracks) -> str:
    """A set at 120 BPM with one Aux Return that goes out; the audio is silent stand-ins, measured by `_hear`."""
    xml = (f'<Ableton><LiveSet><Tracks>{"".join(tracks)}{_track(90, "A-Keys", kind="ReturnTrack", out="AudioOut/External/S0")}</Tracks>'
           '<MainTrack><DeviceChain><Mixer><Tempo><Manual Value="120" /></Tempo></Mixer></DeviceChain></MainTrack></LiveSet></Ableton>')
    for f in set(re.findall(r'<RelativePath Value="([^"]+)"', xml)):
        with wave.open(str(folder / f), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(1000), w.writeframes(b"\0\0" * 1000)
    als.write_als(folder / "s.als", xml)
    return str(folder / "s.als")


@pytest.fixture(autouse=True)
def _home(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path_factory.mktemp("home")))          # what was measured is kept there
    monkeypatch.setattr(ml, "_HEARD", {})


def _hear(path: str, **lufs):
    """What the page would say about each file: the same loudness all through, for 30 seconds."""
    for i, f in enumerate(tools.loud_read({"path": path})["files"]):
        db = lufs[f["name"].split(".")[0]]
        tools.loud_heard({"path": path, "file": i, "power": [10 ** ((db + 0.691) / 10)] * 300, "peak": [0.5] * 300})


def _plan(path, **more):
    ids = [s["id"] for s in tools.loud_read({"path": path})["songs"]]
    return tools.loud_plan(dict({"path": path, "songs": ids}, **more))


def _faders(path):
    return {t.name: [float(x) for x in re.findall(r'<Volume>.*?<Manual Value="([^"]*)"|<FloatEvent [^>]*Value="([^"]*)"', t.body(x)) for x in x if x]
            for x in [als.read_als(path)] for t in als.tracks(x)}


def _sends_set(tmp_path):
    """As Bridgework builds a service: groups on Sends Only, each track to its Aux Return."""
    return _set(tmp_path,
                _track(1, "One", kind="GroupTrack", out="AudioOut/None"),
                _track(2, "Keys", 1, clips=_clip(0, 40, "a.wav"), sends=(1,)),
                _track(3, "Drums", 1, clips=_clip(0, 40, "loud.wav")),                          # no send: nobody hears it
                _track(4, "Muted", 1, clips=_clip(0, 40, "loud.wav"), sends=(1,), on=False, fader=0.5),
                _track(5, "Two", kind="GroupTrack", out="AudioOut/None"),
                _track(6, "Keys", 5, clips=_clip(40, 80, "b.wav", gain=0.5), sends=(1,), auto=((-63072000, 1), (60, 1))),
                _track(7, "Pad", 5, clips="", sends=(1,)))


def test_with_sends_only_every_fader_in_the_song_moves_and_the_groups_does_not(tmp_path):
    path = _sends_set(tmp_path)
    _hear(path, a=-20, b=-20, loud=-5)
    d = tools.loud_read({"path": path})
    assert [(s["name"], s["tracks"], s["on"], s["by_group"]) for s in d["songs"]] == [("One", ["Keys"], True, False), ("Two", ["Keys"], True, False)]
    assert "Drums" in d["songs"][0]["notes"][0] and len(d["files"]) == 3
    p = _plan(path)
    half = 20 * math.log10(0.5)
    assert p["to"] == "5" and [round(s["lufs"], 2) for s in p["songs"]] == [-20.0, round(-20 + half, 2)]
    assert [s["db"] for s in p["songs"]] == [round(half, 2), 0.0]                          # the quietest is the one they match
    out = tools.loud_write({"path": path, "songs": ["1", "5"]})["wrote"]
    got = _faders(out)
    assert out.endswith("s + matched loudness.als") and got["One"] == [1.0] and got["Two"] == [1.0]
    assert got["Drums"] == pytest.approx([0.5], abs=1e-3) and got["Muted"] == pytest.approx([0.25], abs=1e-3)      # its balance stays
    assert all(abs(s["db"]) < 0.01 for s in _plan(out)["songs"])                          # the copy matches, heard the same way


def test_turning_up_moves_the_automation_and_stops_at_the_top_of_the_fader(tmp_path):
    path = _sends_set(tmp_path)
    _hear(path, a=-10, b=-7, loud=-5)
    p = _plan(path, to="1")
    assert p["songs"][1]["db"] == pytest.approx(3.02, abs=0.01) and not p["songs"][1]["warn"]
    two = [t for t in als.tracks(als.read_als(tools.loud_write({"path": path, "songs": ["1", "5"], "to": "1"})["wrote"])) if t.name == "Keys"][1]
    xml = als.read_als(tmp_path / "s + matched loudness.als")
    assert re.findall(r'<(?:Manual|FloatEvent)[^>]*? Value="(1\.4\d*)"', two.body(xml)) == ["1.41579378"] * 3
    _hear(path, a=-10, b=-20, loud=-5)
    far = _plan(path, to="1")["songs"][1]
    assert far["db"] == 6.0 and "Needs +16.0 dB, but the Keys fader only has 6.0" in far["warn"]
    with pytest.raises(ValueError, match="already match"):
        tools.loud_write({"path": path, "songs": ["1"]})


def test_the_groups_fader_is_used_when_the_song_goes_through_it(tmp_path):
    path = _set(tmp_path, _track(1, "One", kind="GroupTrack", out="AudioOut/Main"), _track(2, "Keys", 1, clips=_clip(0, 40, "a.wav")),
                _track(5, "Two", kind="GroupTrack", out="AudioOut/Main", fader=0.5), _track(6, "Keys", 5, clips=_clip(40, 80, "b.wav")),
                _track(8, "Three", kind="GroupTrack", out="AudioOut/Main"), _track(9, "Keys", 8, clips=_clip(80, 120, "b.wav")),
                _track(10, "Click", 8, clips=_clip(80, 120, "click.wav")),
                _track(11, "PRODUCTIONS", kind="GroupTrack", out="AudioOut/Main"), _track(12, "LTC", 11, clips=_clip(0, 120, "ltc.wav")))
    d = tools.loud_read({"path": path})
    assert [s["by_group"] for s in d["songs"][:3]] == [True, True, False] and [s["on"] for s in d["songs"]] == [True, True, True, False]
    assert "click.wav" not in [f["name"] for f in d["files"]]
    _hear(path, a=-20, b=-20, ltc=-3)
    tools.loud_write({"path": path, "songs": ["1", "5", "8"]})
    x = als.read_als(tmp_path / "s + matched loudness.als")
    got = [(t.name, float(re.search(r'<Volume>.*?<Manual Value="([^"]*)"', t.body(x))[1])) for t in als.tracks(x)]
    # One turned down at its group; in Three the click is in the group, so the group stays and the song's track moves
    assert [(n, round(v, 2)) for n, v in got][:7] == [("One", 0.5), ("Keys", 1), ("Two", 0.5), ("Keys", 1), ("Three", 1), ("Keys", 0.5), ("Click", 1)]


def test_quiet_stretches_do_not_count_and_loops_go_round():
    loud, soft = 10 ** ((-20 + 0.691) / 10), 10 ** ((-45 + 0.691) / 10)
    assert ml.integrated([loud] * 100 + [soft] * 400 + [0] * 500) == pytest.approx(-20, abs=0.2)
    assert ml.integrated([0.0] * 50) is None and ml.integrated([]) is None
    c = ml.Clip(10, 30, 0, 1, [(0, 0), (120, 60)], 0, (0, 8))
    assert [ml._second(c, b, 120) for b in (10, 14, 19)] == [0, 2, 0.5]


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_page_measures_as_a_loudness_meter_does():
    """BS.1770's own check: a full scale 997 Hz sine in one channel is -3.01 LUFS, at any sample rate or bit depth."""
    page = (Path(app.__file__).parent / "app_page.html").read_text(encoding="utf-8")
    code = page[page.index("// K-weighting"):page.index("// ---- end of measuring")]

    def heard(rate, pack, width, **more):
        raw = b"".join(pack(math.sin(2 * math.pi * 997 * i / rate)) + bytes(width) for i in range(rate * 2))
        f = dict({"rate": rate, "channels": 2, "width": width, "float": False, "big": False}, **more)
        js = code + f"""const f={json.dumps(f)},b=require("fs").readFileSync(0),m=loudPower(f.rate,2),st=f.width*2*7777;
for(let p=0;p<b.length;p+=st)m.add(loudSamples(new Uint8Array(b.subarray(p,p+st)).buffer,f));console.log(JSON.stringify(m.end()))"""
        r = subprocess.run(["node", "-e", js], input=raw, capture_output=True, timeout=60)
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout)

    for got in (heard(48000, lambda x: struct.pack("<h", round(x * 32767)), 2),
                heard(44100, lambda x: struct.pack("<i", round(x * 8388607))[:3], 3),
                heard(44100, lambda x: struct.pack(">i", round(x * 8388607))[1:], 3, big=True),
                heard(48000, lambda x: struct.pack("<f", x), 4, float=True)):
        assert len(got["power"]) == 20 and max(got["peak"]) == pytest.approx(1, abs=0.001)
        assert ml.integrated(got["power"][2:]) == pytest.approx(-3.01, abs=0.03)


def test_a_service_is_matched_before_its_set_is_written(tmp_path, monkeypatch):
    from bridgework import libcache, songcache
    from bridgework import song_import as si
    from test_full_service import _build, _midi_track, _tracks_folder, _write_set
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(libcache, "_mem", None)
    monkeypatch.setattr(songcache, "_facts", None)
    monkeypatch.setattr(ml, "_HEARD", {})
    root = _tracks_folder(tmp_path / "Tracks")
    returns = "".join(_track(20 + i, str(i), kind="ReturnTrack", out="AudioOut/External/S0").replace(
        f'<EffectiveName Value="{i}" />', f'<EffectiveName Value="{i}" /><UserName Value="{i}" />') for i in range(len(si.AUXES)))
    _write_set(root / "Config" / "Template" / "Template.als", _midi_track(1, "Sections") + _midi_track(2, "Lyrics") + returns, 100)
    folder = root / "Services" / "Sunday" / "2026-11-22 Sunday - Example"
    plain = _build(root, {"output": "main"})
    was, history = plain.read_bytes(), sorted((folder / "History").rglob("*"))

    def build():
        return app.build_service(root, "1", "made-up", 1.0, "Default")

    state = json.loads((folder / "service.json").read_text())
    state["production"]["match_loudness"] = True
    (folder / "service.json").write_text(json.dumps(state))
    ask = build()["measure"]                                     # nobody has listened yet: nothing is written
    assert plain.read_bytes() == was and sorted((folder / "History").rglob("*")) == history
    assert {ask["files"][i]["name"] for i in ask["todo"]} == {"Bass.wav", "Drums.wav"} and len(ask["todo"]) == 4
    assert tools.loud_audio({"build": ask["build"], "file": str(ask["todo"][0]), "from": "0", "to": "64"}) == bytes(64)
    live = ml.WAITING[ask["build"]]
    for i in ask["todo"]:
        db = -20 if "Quiet Harbor" in str(live.files[i]) else -14
        tools.loud_heard({"build": ask["build"], "file": i, "power": [10 ** ((db + 0.691) / 10)] * 600, "peak": [0.5] * 600})
    out = build()
    said = [n["text"] for n in out["notes"] if n["text"].startswith("Song loudness")]
    assert len(said) == 1 and said[0].count("−6.0 dB") == 2 and "matched to Quiet Harbor" in said[0]
    got = ml.read(plain)
    db = [round(s["db"], 1) for s in ml.plan(got, [s.id for s in got.songs])["songs"]]
    assert len(db) == 4 and all(abs(x) < 0.05 for x in db) and plain.read_bytes() != was
    assert len(sorted((folder / "History").rglob("*"))) > len(history)
    monkeypatch.setattr(ml, "_HEARD", {})                        # another day: it's remembered on this computer
    assert "measure" not in build()
    bass = next(f for f in live.files if "Morning" in str(f) and f.name == "Bass.wav")
    bass.write_bytes(bass.read_bytes() + b"\0\0")                # the file changed: that one only
    again = build()["measure"]
    assert [again["files"][i]["name"] for i in again["todo"]] == ["Bass.wav"]
    tools.loud_heard({"build": again["build"], "file": again["todo"][0], "power": [], "peak": []})      # unreadable: built anyway
    assert any("couldn't read Bass.wav" in n["text"] and n["level"] == "check" for n in build()["notes"])
    with pytest.raises(ValueError, match="no longer waiting"):
        tools.loud_audio({"build": "gone"})
