"""What a build says, sorted into what will go wrong, what's worth a look and plain information (build_notes.py),
and the picture of the set those are marked on."""
import json
import re
import wave

import pytest

from bridgework import als, app, build_notes, libcache, lyric_text, songcache
from bridgework import song_import as si
from test_full_service import _tracks_folder


def _grouped(kind, n, name):
    return (f'<{kind} Id="{n}"><Name><EffectiveName Value="{name}" /><UserName Value="{name}" /></Name>'
            f'<Color Value="1" /><TrackGroupId Value="40" /><DeviceChain><MainSequencer><ClipTimeable>'
            f'<ArrangerAutomation><Events /></ArrangerAutomation></ClipTimeable></MainSequencer></DeviceChain></{kind}>')


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(libcache, "_mem", None)
    monkeypatch.setattr(songcache, "_facts", None)
    root = _tracks_folder(tmp_path / "Tracks")
    f = root / "Config" / "Template" / "Template.als"
    group = ('<GroupTrack Id="40"><Name><EffectiveName Value="Productions" /><UserName Value="Productions" /></Name>'
             '<Color Value="1" /><TrackGroupId Value="-1" /></GroupTrack>')
    als.write_als(f, als.read_als(f).replace("<Tracks>", "<Tracks>" + group + _grouped("MidiTrack", 41, "Pad Clouds")
                                             + _grouped("AudioTrack", 42, "LTC"), 1))
    with_file = root / "Config" / "Production"
    with_file.mkdir(parents=True, exist_ok=True)
    with wave.open(str(with_file / "Short LTC.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(1000)
        w.writeframes(b"\0\0" * 40 * 1000)                       # 40 seconds
    return root


def _build(root, plan, **state):
    items = [{"id": i, "position": n, "kind": k, "title": t, "key": key, "length": 60, **more}
             for n, (i, k, t, key, more) in enumerate(plan, 1)]
    folder = root / "Services" / "Sunday" / "2026-11-22 Sunday - Example"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "service.json").write_text(json.dumps(
        {"plan": {"id": "made-up", "local": True, "service_type": "Sunday", "title": "Example", "date": "2026-11-22"},
         "plan_items": items, **state}))
    return app.build_service(root, "1", "made-up", 1.0, "Default")


PLAN = [("w", "item", "Welcome", "", {}), ("a", "song", "Quiet Harbor", "E", {}), ("b", "song", "Morning Road", "C", {})]


def _untime(root, title):
    folder = next((root / "Library").glob(f"{title}*"))
    song = si.read_multitracks(folder)
    text = lyric_text.load(song)
    text.timing = {}
    lyric_text.save(song, text)


def _sorted(out, level):
    return [(n["title"], n["item"] or n["join"]) for n in out["notes"] if n["level"] == level]


def test_a_clean_build_has_nothing_to_fix_or_check(root):
    out = _build(root, PLAN)
    assert not _sorted(out, "fix") and not _sorted(out, "check")
    pic = out["picture"]
    assert [(x["title"], x["song"]) for x in pic["items"]] == [("Welcome", False), ("Quiet Harbor", True), ("Morning Road", True)]
    starts = [x["start"] for x in pic["items"]]
    assert starts == sorted(starts)
    assert [a for a, _ in pic["lanes"]["lyrics"]] == starts[1:] and "ltc" in pic["lanes"] and "pads" not in pic["lanes"]
    json.dumps(out)


def test_what_will_go_wrong_comes_first_and_knows_its_place(root):
    _untime(root, "Morning Road")
    plan = [PLAN[0], ("a", "song", "Quiet Harbor", "E", {"sequence": ["Verse 1", "Tag", "Chorus", "Ending"]}), PLAN[2]]
    out = _build(root, plan, production={"ltc": {"file": "Short LTC.wav"}})
    assert sorted(_sorted(out, "fix")) == [("Slides won't change by themselves", "b"), ("Timecode runs out here", "")]
    assert _sorted(out, "check") == [("A section was left out", "a")]
    levels = [n["level"] for n in out["notes"]]
    assert levels == sorted(levels, key=["fix", "check", "info"].index)
    by = {n["title"]: n for n in out["notes"]}
    road = next(x for x in out["picture"]["items"] if x["id"] == "b")
    untimed = by["Slides won't change by themselves"]
    assert (untimed["from"], untimed["to"], untimed["fix"]) == (road["start"], road["end"], "song:lyrics")
    ltc = by["Timecode runs out here"]
    (start, stop), = out["picture"]["lanes"]["ltc"]                 # it plays up to where the note starts
    assert start < stop == pytest.approx(ltc["from"])
    assert ltc["to"] > ltc["from"]
    assert "Tag" in by["A section was left out"]["line"]
    assert [a for a, _ in out["picture"]["lanes"]["lyrics"]] == [x["start"] for x in out["picture"]["items"] if x["id"] == "a"]


def test_lyrics_turned_off_for_the_whole_song_arent_a_problem(root):
    _untime(root, "Morning Road")
    out = _build(root, PLAN, production={"lyrics_off": {"b": ["Count Off", "Verse 1", "Chorus", "Ending"]}})
    song = [n for n in out["notes"] if n["item"] == "b" and n["lane"] == "lyrics"]
    assert not song, song


def test_the_set_and_propresenter_count_the_same_slides_when_lyrics_are_off_or_held(root):
    from bridgework import pro_playlist
    from bridgework.propresenter import parse_presentation
    _build(root, PLAN, production={"lyrics_off": {"a": ["Verse 1#1"]}, "lyrics_hold": {"b": {"Chorus#1": 0}}})
    built = next((root / "Services").rglob("*.proplaylist"))
    shown = [t for i in pro_playlist.items(built)[1:] for t in
             [s.text.strip() for s in parse_presentation(i.pro).slides_by_uuid(i.arrangement_uuid)]]
    xml = als.read_als(built.with_suffix(".als"))
    track = als.find_track(xml, "Lyrics Default +LYRICS").body(xml)
    said = [c.strip() for c in re.findall(r'<MidiClip .*?<Name Value="([^"]*)" />', track, re.S)]
    assert said == shown == ["", "quiet harbor", "", "", "down the road", "past the mill", "morning comes", ""]


def test_a_pad_with_no_key_will_go_wrong(root):
    out = _build(root, [("w", "item", "Welcome", "", {})], item_pads={"w": {"in": 0, "len": 8}})
    pad = next(n for n in out["notes"] if n["lane"] == "pads")
    assert (pad["level"], pad["title"], pad["fix"]) == ("fix", "No pad here", "item")


def test_too_many_slides_for_the_cues(root, monkeypatch):
    from bridgework import song_lyrics
    monkeypatch.setattr(song_lyrics, "VELOCITY_LIMIT", 2)
    out = _build(root, PLAN)
    assert _sorted(out, "fix") == [("Too many slides to cue", "a"), ("Too many slides to cue", "b")]


def test_a_song_set_missing_audio_is_said_only_for_what_plays():
    assert build_notes.song_kind("[Old set] 2 audio file(s) the set uses weren't found: a, b") == "audio"
    assert build_notes.song_kind("couldn't read Bass.wav: gone") == "audio"
    assert build_notes.song_kind("something nobody sorted") == "other"          # shown as worth a look, never hidden
    assert build_notes.KINDS["other"][0] == build_notes.CHECK


def test_every_note_a_song_can_carry_is_sorted():
    """A new song.notes.append in the code needs a row in SONG_NOTES (or it shows as "worth a look")."""
    here = app.PAGE_FILE.parent
    src = "".join((here / f).read_text(encoding="utf-8") for f in ("song_import.py", "made.py"))
    said = re.findall(r'song\.notes\.append\(f?"((?:[^"\\]|\\.)*)"', src)
    src = (here / "setaudio.py").read_text(encoding="utf-8")
    said += re.findall(r'sa\.notes\.append\(f?"((?:[^"\\]|\\.)*)"', src)
    assert len(said) > 12
    for text in said:
        shown = re.sub(r"\{[^{}]*\}", "x", text)
        assert build_notes.song_kind(shown) != "other", shown


def test_the_same_note_twice_is_shown_once():
    from types import SimpleNamespace as NS
    seg = NS(item=NS(id="a", title="A"), song=None, start=0.0, end=16.0)
    n = build_notes.song_note("A", "couldn't read Bass.wav: gone", "a")
    got = build_notes.describe([n, n, "plain text"], NS(segments=[seg]))
    assert [(x["level"], x["from"], x["to"]) for x in got] == [("fix", 0.0, 16.0), ("check", 0.0, 16.0)]
    assert got[0]["key"] != got[1]["key"]
