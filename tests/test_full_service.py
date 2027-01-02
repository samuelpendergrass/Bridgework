"""A whole made-up service, built the way the app builds one: two songs with stub audio and tapped lyrics, one
of them played twice, in a template with just the tracks a build needs. Everything is in a temporary folder.
What the built set (and its ProPresenter playlist) should hold is worked out by hand below, in beats."""
import json
import re
import wave
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from bridgework import als, app, arrange, libcache, lyric_text as lt, made, pro_playlist, songcache
from bridgework import song_import as si
from bridgework.propresenter import parse_presentation
from test_engine import msg, uuid

# Morning Road, in C at 120: Count Off 0, Verse 1 8, Chorus 24, Ending 40, stops at 44; the audio rings to 48
# Quiet Harbor, in E at 60:  Count Off 0, Verse 1 4, Chorus 20, Ending 28, stops at 32; the audio rings to 36
ROAD = ("Morning Road", "C", 120, [("Count Off", 0), ("Verse 1", 8), ("Chorus", 24), ("Ending", 40), ("", 44)], 48)
HARBOR = ("Quiet Harbor", "E", 60, [("Count Off", 0), ("Verse 1", 4), ("Chorus", 20), ("Ending", 28), ("", 32)], 36)
STEMS = ("Click", "Guide", "Bass", "Drums")


def _locators(marks) -> str:
    rows = "".join(f'<Locator Id="{i}"><LomId Value="0" /><Time Value="{t}" />\n<Name Value="{n}" /></Locator>'
                   for i, (n, t) in enumerate(marks))
    return f"<Locators>\n<Locators>{rows}</Locators>\n</Locators>\n" if marks else "<Locators><Locators /></Locators>\n"


def _main(bpm) -> str:
    return (f'<MainTrack><AutomationEnvelopes><Envelopes><AutomationEnvelope Id="0"><EnvelopeTarget><PointeeId Value="8" />'
            f'</EnvelopeTarget><Automation><Events><FloatEvent Id="0" Time="-63072000" Value="{bpm}" /></Events></Automation>'
            f'</AutomationEnvelope></Envelopes></AutomationEnvelopes><DeviceChain><Mixer>'
            f'<Tempo><Manual Value="{bpm}" /><AutomationTarget Id="8" /></Tempo>'
            f'<TimeSignature><Manual Value="201" /></TimeSignature></Mixer></DeviceChain></MainTrack>')


def _write_set(path: Path, tracks: str, bpm, marks=()):
    path.parent.mkdir(parents=True, exist_ok=True)
    als.write_als(path, f'<Ableton Creator="Ableton Live 12.0"><LiveSet><NextPointeeId Value="1000" />'
                        f'<Tracks>{tracks}</Tracks>{_main(bpm)}<Transport><MetronomeTickDuration Value="0" />'
                        f'<DrawMode Value="false" /></Transport>{_locators(marks)}</LiveSet></Ableton>')


def _song(lib: Path, title, key, bpm, marks, beats, blocks) -> Path:
    folder = lib / f"{title}-The Examples-{key}-{bpm:.2f}bpm"
    (folder / "MultiTracks").mkdir(parents=True)
    for s in STEMS:
        with wave.open(str(folder / "MultiTracks" / f"{s}.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(1000)
            w.writeframes(b"\0\0" * int(beats * 60 / bpm * 1000))
    _write_set(folder / "MultiTrack.als", "".join(
        f'<AudioTrack Id="{i}"><Name><EffectiveName Value="{s}" /></Name><Color Value="3" />'
        f'<RelativePath Value="MultiTracks/{s}.wav" /></AudioTrack>' for i, s in enumerate(STEMS, 1)), bpm, marks)
    # section 1 is the verse and 2 the chorus; the slides' times are beats after their section starts
    text = lt.LyricText("made up", [lt.Block(n, lines, {"Default": lines}) for n, lines, _ in blocks],
                        {str(i): b[0] for i, b in enumerate(blocks, 1)}, True,
                        {"blocks": {b[0]: {"offsets": b[2], "section": str(i)} for i, b in enumerate(blocks, 1)}})
    lt.save(si.read_multitracks(folder), text)
    return folder


def _midi_track(tid: int, name: str) -> str:
    return (f'<MidiTrack Id="{tid}"><Name><EffectiveName Value="{name}" /><UserName Value="{name}" /></Name>'
            f'<Color Value="1" /><TrackGroupId Value="-1" /><DeviceChain><MainSequencer><ClipTimeable><ArrangerAutomation>'
            f'<Events /></ArrangerAutomation></ClipTimeable></MainSequencer></DeviceChain></MidiTrack>')


def _style(text: str) -> bytes:
    ids = [f"00000000-0000-4000-8000-{n:012d}" for n in range(3)]
    rtf = "{\\rtf1\\ansi\n{\\fonttbl\\f0\\fnil Font;}\n\\pard\\qc\n\n\\f0\\fs110 \\cf2 \n" + text + "}"
    return msg((3, "Style"), (2, uuid(ids[0])), (9, b"\x18\x01"),
               (12, msg((1, msg((1, uuid(ids[1])))), (2, uuid(ids[2])))),
               (13, msg((1, uuid(ids[2])), (5, msg((1, msg((3, rtf))))))))


def _tracks_folder(root: Path) -> Path:
    template = root / "Config" / "Template"
    returns = "".join(f'<ReturnTrack Id="{20 + i}"><Name><EffectiveName Value="{i}" /><UserName Value="{i}" /></Name>'
                      f'</ReturnTrack>' for i in range(len(si.AUXES)))
    _write_set(template / "Template.als", _midi_track(1, "Sections") + _midi_track(2, "Lyrics") + returns, 100)
    (template / "ProPresenter Style (1 Line).pro").write_bytes(_style("one line"))
    (template / "ProPresenter Style (2 Line).pro").write_bytes(_style("line one\\\nline two"))
    _song(root / "Library", *ROAD, [("VERSE 1", ["down the road", "past the mill"], [-1, 8]), ("CHORUS", ["morning comes"], [0])])
    _song(root / "Library", *HARBOR, [("VERSE 1", ["boats at rest", "lamps are low"], [0, 8]), ("CHORUS", ["quiet harbor"], [0])])
    return root


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """The service's set, built once for every test here (they only read it)."""
    tmp = tmp_path_factory.mktemp("service")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("HOME", str(tmp / "home"))            # nothing is read from or kept on this computer
        mp.setattr(libcache, "_mem", None)
        mp.setattr(songcache, "_facts", None)
        yield _build(_tracks_folder(tmp / "Tracks"))


def _build(root: Path, production=None, last=("Chorus", "Verse 1", "Ending")) -> Path:
    items = [{"id": "h", "position": 1, "kind": "header", "title": "Gathering"},
             {"id": "w", "position": 2, "kind": "item", "title": "Welcome", "length": 60},
             {"id": "a", "position": 3, "kind": "song", "title": "Quiet Harbor", "key": "F#"},
             {"id": "b", "position": 4, "kind": "song", "title": "Morning Road", "key": "C"},
             {"id": "c", "position": 5, "kind": "song", "title": "Quiet Harbor", "key": "D"},
             {"id": "d", "position": 6, "kind": "song", "title": "Morning Road", "key": "C"}]
    state = {"plan": {"id": "made-up", "local": True, "service_type": "Sunday", "title": "Example", "date": "2026-11-22"},
             "plan_items": items,
             "songs": {"d": {"key": "Bb", "arrangement": {"name": "Turned", "sequence": list(last)}}},
             "transitions": {"a|b": {"gap": 2}, "c|d": {"gap": 5}}}
    if production is not None:
        state["production"] = production
    folder = root / "Services" / "Sunday" / "2026-11-22 Sunday - Example"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "service.json").write_text(json.dumps(state))
    out = app.build_service(root, "1", "made-up", 1.0, "Default")
    return folder / out["file"]


def _clips(built: Path, track: str) -> list:
    """[(start, end, name, transpose, audio file)] of every track with this name, in the set's order."""
    xml, out = als.read_als(built), []
    for t in als.tracks(xml):
        if t.name != track:
            continue
        for c in re.findall(r"<(?:Midi|Audio)Clip .*?</(?:Midi|Audio)Clip>", t.body(xml), re.S):
            def value(tag):
                m = re.search(rf'<{tag} Value="([^"]*)"', c)
                return m.group(1) if m else ""
            out.append((float(value("CurrentStart")), float(value("CurrentEnd")), value("Name"),
                        int(value("PitchCoarse") or 0), value("RelativePath")))
    return out


def test_songs_land_in_order_with_their_own_spacing(built):
    xml = als.read_als(built)
    at = [(float(t), n) for t, n in re.findall(r'<Time Value="([^"]*)" />\s*<Name Value="([^"]*)"', xml)]
    # Welcome gets four bars and a one-bar pause. A song starts its space after the one before's Ending downbeat:
    #   Morning Road:       20 + 28 + 2 bars (set by hand)  =  56
    #   Quiet Harbor again: 56 + 40 + 1 bar (the usual one) = 100
    #   Morning Road again: 100 + 28 + 5 bars (its own space, not the first play's) = 148
    assert at == [(0, "Welcome [nosong]"), (20, "Quiet Harbor"), (56, "Morning Road"),
                  (100, "Quiet Harbor"), (148, "Morning Road")]
    assert [(s, n) for s, _e, n, *_ in _clips(built, "Sections")] == [
        (20, "Count In"), (24, "Verse 1"), (40, "Chorus"), (48, "Ending"),
        (56, "Count In"), (64, "Verse 1"), (80, "Chorus"), (96, "Ending"),
        (100, "Count In"), (104, "Verse 1"), (120, "Chorus"), (128, "Ending"),
        (148, "Count In"), (156, "Chorus"), (172, "Verse 1"), (188, "Ending"),      # its order for this service
        (16, "Pause +PAUSE"), (196, "Pause +PAUSE")]
    tempo = re.findall(r'<FloatEvent Id="\d+" Time="([^"]*)" Value="([^"]*)"', xml[xml.index("<MainTrack"):])
    assert [(t, v) for t, v in tempo if "." not in t] == [("-63072000", "60"), ("56", "120"), ("100", "60"), ("148", "120")]


def test_songs_play_in_the_services_keys(built):
    groups = [t.name for t in als.tracks(als.read_als(built)) if t.kind == "GroupTrack"]
    assert groups == ["Quiet Harbor F# 60bpm", "Morning Road C 120bpm", "Quiet Harbor D 60bpm",
                      "Morning Road - Turned Bb 120bpm"]
    bass = _clips(built, "Bass")
    # E to F#, C to C, E to D, C to Bb (that one cut into its four parts); drums, click and guide are never transposed
    assert [(s, p) for s, _e, _n, p, _f in bass] == [(20, 2), (56, 0), (100, -2), (148, -2), (156, -2), (172, -2), (188, -2)]
    for track in ("Drums", "Click +CLICK", "Guide +GUIDE"):
        assert _clips(built, track) and {p for *_, p, _f in _clips(built, track)} == {0}
    for track in ("Click +CLICK", "Guide +GUIDE"):          # shared by every song: one clip at a time
        clips = _clips(built, track)
        assert all(a[1] <= b[0] for a, b in zip(clips, clips[1:]))
    for *_, file in bass:
        assert (built.parent / file).is_file()              # where the set looks for its audio


def test_the_click_stops_at_each_songs_end(built):
    """The download's Click counts on through the ring-out; the band's tracks ring on."""
    clicks = _clips(built, "Click +CLICK")
    assert [max(e for s, e, *_ in clicks if a <= s < b) for a, b in ((20, 56), (56, 100), (100, 148), (148, 999))] == \
        [48, 96, 128, 188]                                  # each Ending's downbeat (the Sections above)
    # Morning Road rings 2 s past its section, over the next count-in: 4 beats of its own, 2 at the slower tempo there
    assert [e for _s, e, *_ in _clips(built, "Bass")][:2] == [56, 102]


def test_where_a_songs_click_stops(tmp_path):
    root = _tracks_folder(tmp_path / "Tracks")
    road = si.read_multitracks(next((root / "Library").glob("Morning Road*")))
    click = next(s for s in road.stems if s.name == "Click")

    def stops(song, stem, sequence=None):
        placed = arrange.place(song, sequence)[0] if sequence else si.straight_through(song)
        return si.regions_for(stem, placed, song)[-1].dst_end
    assert stops(road, click) == 40                                           # the song in full
    assert stops(road, click, ["Chorus", "Verse 1", "Ending"]) == 40          # an arrangement made in Bridgework
    assert stops(road, click, ["Verse 1", "Ending", "Ending"]) == 24          # it finishes on two: the first
    assert stops(road, click, ["Ending", "Chorus"]) == 28                     # an Ending in the middle is played through
    ending = {"name": "Ending", "bars": 2}
    for title, end, want in (("Plain", ending, 12), ("Kept", {**ending, "click": True}, 20)):    # songs without tracks
        f, _ = made.create(root / "Library", root / "Config", {"title": title, "key": "C", "bpm": 120, "numerator": 4,
                                                               "count_in": 1, "sections": [{"name": "Verse", "bars": 2}, end]})
        song = si.read_multitracks(f)
        assert stops(song, made.click_stem(song)) == want


def test_lyrics_land_where_they_were_tapped(built):
    words = [(s, n) for s, _e, n, *_ in _clips(built, "Lyrics Default +LYRICS") if n]
    assert words == [
        (24, "boats at rest"), (32, "lamps are low"), (40, "quiet harbor"),
        (63, "down the road"), (72, "past the mill"), (80, "morning comes"),        # tapped a beat early
        (104, "boats at rest"), (112, "lamps are low"), (120, "quiet harbor"),
        (156, "morning comes"), (171, "down the road"), (180, "past the mill")]     # the chorus first this time


def test_propresenter_plays_the_same_items_and_slides(built):
    xml = als.read_als(built)
    items = pro_playlist.items(built.with_suffix(".proplaylist"))
    assert [i.name for i in items] == ["Welcome", "Quiet Harbor", "Morning Road", "Quiet Harbor (2)", "Morning Road (2)"]
    # the set asks for playlist items by number: each number is that item's place in the playlist
    track = als.find_track(xml, "ProPresenter Items").body(xml)
    assert re.findall(r'<MidiNoteEvent [^>]* Velocity="(\d+)"', track) == ["1", "2", "3", "4", "5"]
    assert [n for *_, n, _p, _f in _clips(built, "ProPresenter Items")] == [
        "1 Welcome", "2 Quiet Harbor", "3 Morning Road", "4 Quiet Harbor", "5 Morning Road"]
    slides = [[s.text for s in parse_presentation(i.pro).slides_by_uuid(i.arrangement_uuid)] for i in items]
    assert slides == [[""],
                      ["", "boats at rest", "lamps are low", "quiet harbor", ""],
                      ["", "down the road", "past the mill", "morning comes", ""],
                      ["", "boats at rest", "lamps are low", "quiet harbor", ""],
                      ["", "morning comes", "down the road", "past the mill", ""]]


def test_the_set_is_whole(built):
    xml = als.read_als(built)
    ET.fromstring(xml)                                      # well-formed
    tracks = re.findall(r'<(?:Midi|Audio|Group|Return)Track Id="(\d+)"', xml)
    targets = re.findall(r'<[\w.]*(?:AutomationTarget|ModulationTarget|Pointee) Id="(\d+)"', xml)
    assert len(tracks) == len(set(tracks)) and len(targets) == len(set(targets))
    assert max(map(int, targets)) < int(re.search(r'<NextPointeeId Value="(\d+)"', xml).group(1))


def test_song_locators_carry_their_key_and_midi_note(built):
    found = [(loc.find("Name").get("Value"), loc.find("Mapping")) for loc in ET.fromstring(als.read_als(built)).iter("Locator")]
    songs = [(n, m) for n, m in found if "[nosong]" not in n]
    assert songs and all(m is None for n, m in found if "[nosong]" in n and "Call to Worship" not in n)
    for _, m in found:
        if m is not None:
            assert [c.tag for c in m] == ["PersistentKeyString", "IsNote", "Channel", "NoteOrController", "LowerRangeNote",
                                          "UpperRangeNote", "ControllerMapMode"]
    got = [(m.find("PersistentKeyString").get("Value"), m.find("Channel").get("Value"), m.find("NoteOrController").get("Value"))
           for _, m in songs]
    assert got == [(str(i), "9", str(n)) for i, n in zip(range(1, len(got) + 1), (40, 41, 42, 43))]


def test_the_set_is_made_for_the_controller_the_service_picked(tmp_path, monkeypatch):
    from bridgework import controllers
    from bridgework import layout as paths
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(libcache, "_mem", None)
    monkeypatch.setattr(songcache, "_facts", None)
    root = _tracks_folder(tmp_path / "Tracks")
    paths.write_settings(root, {**paths.read_settings(root), "controllers": {
        "list": [controllers.new("mpd218"), controllers.new("nanokontrol2")], "default": "mpd218"}})
    def sent(production):
        tree = ET.fromstring(als.read_als(_build(root, production)))
        said = lambda m: m is not None and tuple(m.find(t).get("Value") for t in ("IsNote", "Channel", "NoteOrController"))
        songs = [said(x.find("Mapping")) for x in tree.iter("Locator") if "[nosong]" not in x.find("Name").get("Value")]
        return songs, said(tree.find(".//StartKeyMidi")), said(tree.find(".//StopKeyMidi"))
    assert sent({"controller": "nanokontrol2"}) == ([("false", "0", str(n)) for n in (32, 33, 34, 35)], ("false", "0", "41"), ("false", "0", "42"))
    assert sent({}) == ([("true", "9", str(n)) for n in (40, 41, 42, 43)], ("true", "9", "48"), ("true", "9", "49"))
    assert sent({"controller": "none"}) == ([("true", "-1", "-1")] * 4, False, False)


def test_a_count_into_a_section_is_on_the_guide(tmp_path, monkeypatch):
    """Bar 1 of the verse and beat 3 of its bar 2, where the song also slows down into the verse."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(libcache, "_mem", None)
    monkeypatch.setattr(songcache, "_facts", None)
    root = _tracks_folder(tmp_path / "Tracks")
    for name in ("Chorus", "Verse 1", "Ending", "1", "2", "3", "4"):
        f = root / "Config" / "Guide" / made.DEFAULT_VOICE / f"English Female - {name}.wav"
        f.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(f), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(made.RATE), w.writeframes(b"\1\1" * 2000)
    verse = {"name": "Verse 1", "slow": {"by": 4, "bars": 1}, "count": {"at": [[1, 1], [2, 3]], "by": "full"}}
    out = _build(root, last=["Chorus", verse, "Ending"])
    at = [c for c in _clips(out, "Sections") if c[2].startswith("Verse 1")][-1][0]
    clips = [c for c in _clips(out, "Guide") if c[4] == made.CUE_WAV]
    guide = [(a - at, b - at) for a, b, _n, _k, f in _clips(out, "Guide +GUIDE") if f.endswith(made.CUE_WAV) and at - 5 < a < at + 6.5]
    assert guide == [(-4, 0), (0, 4), (4, 6), (6, 12)]            # Verse 1 2 3 4, 1 2 3 4, 1 2, and the song's own Guide again
