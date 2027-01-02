"""The rehearsal export for a whole service puts its songs and pads where the built Live set has them."""
import json
import re

import pytest

from bridgework import als, app, libcache, songcache
from test_full_service import _clips, _tracks_folder


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(libcache, "_mem", None)
    monkeypatch.setattr(songcache, "_facts", None)
    root = _tracks_folder(tmp_path / "Tracks")
    f = root / "Config" / "Template" / "Template.als"       # the template gets a pad group with two pads
    pad = lambda n, name: (f'<MidiTrack Id="{n}"><Name><EffectiveName Value="{name}" /><UserName Value="{name}" /></Name>'
                           f'<Color Value="1" /><TrackGroupId Value="40" /><DeviceChain><MainSequencer><ClipTimeable>'
                           f'<ArrangerAutomation><Events /></ArrangerAutomation></ClipTimeable></MainSequencer></DeviceChain></MidiTrack>')
    group = ('<GroupTrack Id="40"><Name><EffectiveName Value="Pad Group" /><UserName Value="Pad Group" /></Name>'
             '<Color Value="1" /><TrackGroupId Value="-1" /></GroupTrack>')
    als.write_als(f, als.read_als(f).replace("<Tracks>", "<Tracks>" + group + pad(41, "Pad Clouds") + pad(42, "Pad Warm"), 1))
    return root


def _service(root, plan, **state):
    """plan: (id, title, key) of each item; "Welcome" is a spoken one."""
    items = [{"id": i, "position": n, "kind": "item" if t == "Welcome" else "song", "title": t, "key": k, "length": 60}
             for n, (i, t, k) in enumerate(plan, 1)]
    folder = root / "Services" / "Sunday" / "2026-11-22 Sunday - Example"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "service.json").write_text(json.dumps(
        {"plan": {"id": "made-up", "local": True, "service_type": "Sunday", "title": "Example", "date": "2026-11-22"},
         "plan_items": items, **state}))
    return folder


PAD = {"in": 0, "out": 2, "root": "next"}
# Quiet Harbor is at 60 (a beat is a second), its Ending 28 beats in, ringing to 36; Morning Road at 120, 40 and 48


def test_songs_and_pads_are_where_the_live_set_has_them(root):
    folder = _service(root, [("w", "Welcome", ""), ("a", "Quiet Harbor", "E"), ("b", "Morning Road", "E"),
                             ("c", "Quiet Harbor", "D")],
                      transitions={"a|b": {"gap": 1.25, "pad": dict(PAD, **{"in": -2})},
                                   "b|c": {"pad": dict(PAD, track="Pad Warm")}},
                      item_pads={"w": {"in": 0, "len": 4}, "c": {"in": 1, "len": 2, "root": "self"}})
    got = app.rehearsal_set(root, "1", "made-up", 1.0)
    a, b, c = got["songs"]
    assert not got["notes"]
    # by hand: a's Ending at 28 s, then 5 beats: b starts at 33. b's Ending is 40 beats (20 s) in, c's count-in follows
    assert a["follow"] is None and b["follow"] == 33
    assert a["pads"] == [{"at": 20, "to": 37, "key": "E", "track": "Pad Clouds", "into": True}]    # 2 bars of b are 4 s
    # a key change: 3 s after b's Ending, in c's key
    assert [(p["at"], p["key"], p["track"], p["into"]) for p in b["pads"]] == [(23, "D", "Pad Warm", True)]
    assert c["pads"] == [{"at": 4, "to": 12, "key": "D", "track": "Pad Clouds", "into": False}]
    # and the built set agrees (its first song starts at beat 20, 60 bpm to b, 120 to c, 60 on)
    out = folder / app.build_service(root, "1", "made-up", 1.0, "Default")["file"]
    b_at = [s for s, *_ in _clips(out, "Bass")][1]
    assert b_at == 20 + 33
    warm = _clips(out, "Pad Warm")
    clouds = [x[:3] for x in _clips(out, "Pad Clouds") if x[0] >= 20]
    c_at = b_at + c["follow"] * 2
    assert clouds == [(40, b_at + 8, "E"), (c_at + 4, c_at + 12, "D")]
    assert warm[0][:3] == (b_at + 23 * 2, c_at + 8, "D")
    assert b["pads"][0]["to"] == pytest.approx(c["follow"] + 8)


def test_a_pause_stops_a_pad_and_a_left_out_song_has_none(root):
    _service(root, [("a", "Quiet Harbor", "E"), ("w", "Welcome", ""), ("b", "Morning Road", "C"), ("x", "Not Here", "C"),
                    ("c", "Quiet Harbor", "E")],
             transitions={"a|w": {"pad": PAD}, "b|x": {"pad": PAD}, "x|c": {"pad": PAD}, "c|": {"pad": PAD}},
             item_pads={"b": {"in": -2, "len": 64, "root": "self"}})
    got = app.rehearsal_set(root, "1", "made-up", 1.0)
    a, b, c = got["songs"]
    assert [s["follow"] for s in (a, b, c)] == [None] * 3 and not got["notes"]
    # the service in order: the songs, the spoken item, and the one that's left out, with why
    assert [(x["title"], x.get("n"), (x.get("out") or {}).get("why")) for x in got["strip"]] == \
        [("Quiet Harbor", 0, None), ("Welcome", None, None), ("Morning Road", 1, None), ("Not Here", None, "missing"),
         ("Quiet Harbor", 2, None)]
    assert [(p["at"], p["to"]) for p in a["pads"]] == [(28, 36)]       # to the pause, once a has rung out
    # it reaches back before b, and a pause ends it: 48 beats of b at 120
    assert [(p["at"], p["to"], p["key"]) for p in b["pads"]] == [(-4, 24, "C")]
    assert [(p["at"], p["to"]) for p in c["pads"]] == [(28, 36)]


def test_the_mixes_own_tempo_times_the_set(root):
    """A song the service plays faster is still mixed at its own tempo, so its pad and the next song are too."""
    _service(root, [("a", "Quiet Harbor", "E"), ("b", "Morning Road", "E")],
             songs={"a": {"bpm": 90}}, transitions={"a|b": {"gap": 1, "pad": PAD}})
    a, b = app.rehearsal_set(root, "1", "made-up", 1.0)["songs"]
    assert b["follow"] == 32 and (a["pads"][0]["at"], a["pads"][0]["to"]) == (28, 36)
    assert (a["bpm"], a["plays_at"], b["plays_at"]) == (60, 90, None)      # the window asks about a's


def test_a_song_with_two_copies_is_left_out_with_the_copies_to_pick_from(root):
    import shutil
    lib = root / "Library"
    src = next(p for p in lib.rglob("*") if p.is_dir() and p.name.startswith("Quiet Harbor"))
    (lib / "Students").mkdir(exist_ok=True)
    shutil.copytree(src, lib / "Students" / src.name)
    _service(root, [("a", "Quiet Harbor", "E"), ("b", "Morning Road", "E")])
    got = app.rehearsal_set(root, "1", "made-up", 1.0)
    out = got["strip"][0]["out"]
    assert out["why"] == "copies" and [s["title"] for s in got["songs"]] == ["Morning Road"]
    assert len(out["copies"]) == 2 and len({c["label"] for c in out["copies"]}) == 2
    _service(root, [("a", "Quiet Harbor", "E")], songs={"a": {"folder": out["copies"][0]["folder"]}})
    got = app.rehearsal_set(root, "1", "made-up", 1.0)
    assert [s["title"] for s in got["songs"]] == ["Quiet Harbor"] and "out" not in got["strip"][0]


def test_a_template_without_pads_still_times_the_songs(root):
    (root / "Config" / "Template" / "Template.als").unlink()
    _service(root, [("a", "Quiet Harbor", "E"), ("b", "Morning Road", "E")], transitions={"a|b": {"pad": PAD, "gap": 1}})
    a, b = app.rehearsal_set(root, "1", "made-up", 1.0)["songs"]
    assert b["follow"] == 32 and a["pads"] == []


def test_the_page_plays_a_pad_set_on_an_item_when_the_set_does(root):
    """The Service editor works these out itself (they're edited there): the same times and key as the export's."""
    import shutil
    import subprocess
    if not shutil.which("node"):
        pytest.skip("needs node")
    _service(root, [("w", "Welcome", ""), ("a", "Quiet Harbor", "E"), ("c", "Quiet Harbor", "D")],
             item_pads={"w": {"in": 0, "len": 4, "root": "next"}, "c": {"in": 1, "len": 2, "root": "self"}})
    got = app.rehearsal_set(root, "1", "made-up", 1.0)["songs"][-1]["pads"]
    plan = app.plan_payload(root, "1", "made-up", 1.0)
    page = (app.Path(app.__file__).parent / "app_page.html").read_text()
    cut = lambda a, b: page[page.index(a):page.index(b, page.index(a))]
    js = ("const SV={P:%s};const svState=()=>SV.P.state;" % json.dumps(plan, default=str)
          + cut("const keyOf=", "\n") + cut("function itemPadKeys(", "function itemPadBox(")
          + cut("function itemPad(P,i)", "// the countdown's own sound")
          + ";console.log(JSON.stringify([2,0].map(i=>lsOwnPad(i))))")
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert not out.stderr
    song, welcome = json.loads(out.stdout)
    assert [(p["at"], p["to"], p["key"]) for p in song] == [(p["at"], p["to"], p["key"]) for p in got]
    assert [(p["at"], p["to"], p["key"]) for p in welcome] == [(0, 16, "E")]      # 4 bars at 60 bpm, the next song's key


def test_the_transition_pads_are_turned_down_together_and_the_others_stay(root):
    from bridgework import rig
    f = root / "Config" / "Template" / "Template.als"       # Pad Clouds sits at -4 dB, Pad Warm at 0
    xml = als.read_als(f)
    for name, db in (("Pad Clouds", -4), ("Pad Warm", 0)):
        at = xml.index("<DeviceChain>", xml.index(f'<EffectiveName Value="{name}" />')) + len("<DeviceChain>")
        xml = xml[:at] + f'<Mixer><Volume><LomId Value="0" /><Manual Value="{10 ** (db / 20):.10g}" /></Volume></Mixer>' + xml[at:]
    als.write_als(f, xml)
    state = dict(transitions={"a|b": {"pad": PAD}, "b|c": {"pad": dict(PAD, track="Pad Warm")}},
                 item_pads={"c": {"in": 1, "len": 2, "root": "self"}})
    plan = [("a", "Quiet Harbor", "E"), ("b", "Morning Road", "E"), ("c", "Quiet Harbor", "D")]

    def pads(**production):
        folder = _service(root, plan, production=production, **state)
        out = als.read_als(folder / app.build_service(root, "1", "made-up", 1.0, "Default")["file"])
        ids = [re.match(r"<\w+ Id=\"(\d+)\"", t.body(out))[1] for t in als.tracks(out)]
        assert len(ids) == len(set(ids))
        return {t.name: (rig.level_of(t.body(out)), t.body(out).count("<MidiClip ")) for t in als.tracks(out) if t.name.startswith("Pad ") and t.kind == "MidiTrack"}
    assert pads() == {"Pad Clouds": (-4, 2), "Pad Warm": (0, 1)}
    assert pads(pads_db=-8) == {"Pad Clouds": (-12, 1), "Pad Clouds (items)": (-4, 1), "Pad Warm": (-8, 1)}
    a, b, c = app.rehearsal_set(root, "1", "made-up", 1.0)["songs"]
    assert [p.get("db") for s in (a, b, c) for p in s["pads"]] == [-8, -8, None]
