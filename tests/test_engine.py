"""Tests that run on synthetic data only, so no song files or lyrics live in the repo."""
import gzip
from pathlib import Path

import pytest

from bridgework import als, lyrics
from bridgework import song_import as si
from bridgework.propresenter import Slide, read_presentation
from bridgework.protobuf import parse
from bridgework.rtf import rtf_to_text


# --- tiny protobuf encoder, just for building test files -------------------

def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def msg(*fields) -> bytes:
    """fields: (number, bytes|str|int)"""
    out = b""
    for num, val in fields:
        if isinstance(val, int):
            out += _varint(num << 3) + _varint(val)
        else:
            if isinstance(val, str):
                val = val.encode()
            out += _varint((num << 3) | 2) + _varint(len(val)) + val
    return out


def uuid(s: str) -> bytes:
    return msg((1, s))


def rtf(text: str) -> str:
    return "{\\rtf1\\ansi{\\fonttbl\\f0 Arial;}{\\colortbl;\\red255\\green255\\blue255;}\\f0 " + text + "}"


# --- tests -----------------------------------------------------------------

def test_protobuf_roundtrip():
    data = msg((1, "abc"), (2, 150))
    assert parse(data) == [(1, 2, b"abc"), (2, 0, 150)]


def test_rtf_text_and_line_breaks():
    assert rtf_to_text(rtf("First line\\\nSecond line")) == "First line\nSecond line"
    assert rtf_to_text(rtf("Caf\\'e9")) == "Café"


def test_clip_name_formats():
    assert lyrics.clip_name("one\ntwo", multiline=True) == "one \\ two"
    assert lyrics.clip_name("one\ntwo", multiline=False) == "one two"


def test_read_presentation_orders_slides_by_arrangement(tmp_path: Path):
    def cue(cid, text):
        return msg((1, uuid(cid)), (5, msg((1, msg((3, rtf(text)))))))

    pro = msg(
        (3, "Test Song"),
        (10, uuid("arr-b")),
        (11, msg((1, uuid("arr-a")), (2, "Short"), (3, uuid("g-v")))),
        (11, msg((1, uuid("arr-b")), (2, "Full"), (3, uuid("g-v")), (3, uuid("g-c")), (3, uuid("g-c")))),
        (12, msg((1, msg((1, uuid("g-v")), (2, "Verse 1"))), (2, uuid("c1")), (2, uuid("c2")))),
        (12, msg((1, msg((1, uuid("g-c")), (2, "Chorus"))), (2, uuid("c3")))),
        (13, cue("c1", "verse line one")),
        (13, cue("c2", "verse line two")),
        (13, cue("c3", "chorus line")),
    )
    path = tmp_path / "song.pro"
    path.write_bytes(pro)

    p = read_presentation(path)
    assert p.name == "Test Song"
    assert [s.text for s in p.slides()] == ["verse line one", "verse line two", "chorus line", "chorus line"]
    assert [s.group for s in p.slides("Short")] == ["Verse 1", "Verse 1"]


TRACK = """<MidiTrack Id="5">
<Name><EffectiveName Value="cues" /><UserName Value="cues" /></Name>
<ArrangerAutomation><Events>
<MidiClip Id="0" Time="0"><CurrentStart Value="0" /><CurrentEnd Value="16" /><Loop><LoopStart Value="0" /><LoopEnd Value="16" /><StartRelative Value="0" /><OutMarker Value="16" /><HiddenLoopStart Value="0" /><HiddenLoopEnd Value="16" /></Loop><Name Value="cues" /><Notes><KeyTracks><KeyTrack Id="0"><Notes><MidiNoteEvent Time="0" Duration="0.25" Velocity="1" OffVelocity="64" NoteId="1" /><MidiNoteEvent Time="8" Duration="0.25" Velocity="2" OffVelocity="64" NoteId="2" /></Notes><MidiKey Value="19" /></KeyTrack></KeyTracks><NoteIdGenerator><NextId Value="3" /></NoteIdGenerator></Notes></MidiClip>
</Events></ArrangerAutomation>
</MidiTrack>"""


def test_rebuild_track_splits_cues_into_named_clips():
    slides = [Slide("Verse", "line one"), Slide("Chorus", "line two\nline three")]
    body, n = lyrics.rebuild_track(TRACK, "Lyrics +LYRICS", slides, multiline=True, end_of_song=16)
    assert n == 2
    assert '<EffectiveName Value="Lyrics +LYRICS" />' in body
    assert '<Name Value="line one" />' in body
    assert '<Name Value="line two \\ line three" />' in body
    # second clip starts at the second cue and runs to the end of the song
    assert '<CurrentStart Value="8" /><CurrentEnd Value="16" />' in body
    # notes and velocities are untouched
    assert lyrics.read_cues(body) == [(0.0, "1"), (8.0, "2")]


def test_rebuild_track_rejects_velocity_past_arrangement():
    try:
        lyrics.rebuild_track(TRACK, "x", [Slide("Verse", "only one")], multiline=False, end_of_song=16)
    except ValueError as e:
        assert "velocity 2" in str(e)
    else:
        raise AssertionError("expected ValueError")


def test_als_roundtrip(tmp_path: Path):
    xml = "<Ableton><LiveSet><Tracks>" + TRACK + "</Tracks><Locators>\n<Locators />\n</Locators></LiveSet></Ableton>"
    path = tmp_path / "s.als"
    als.write_als(path, xml)
    assert gzip.open(path).read().decode() == xml
    assert als.read_als(path) == xml
    assert als.find_track(xml, "cues").kind == "MidiTrack"
    assert '<Name Value="Song" />' in als.add_locator(xml, 0, "Song")


def test_rebuild_arrangement_follows_cue_order(tmp_path: Path):
    """Cues that jump around (a blank borrowed from the end, a partial group)
    get a new arrangement that plays straight through, so Next slide is right."""
    def U(n):
        return f"00000000-0000-4000-8000-{n:012d}"

    def cue(n, text):
        return msg((1, uuid(U(n))), (5, msg((1, msg((3, rtf(text)))))))

    pro = msg(
        (3, "Test Song"),
        (10, uuid(U(100))),
        (11, msg((1, uuid(U(100))), (2, "Gateway"), (3, uuid(U(10))), (3, uuid(U(11))), (3, uuid(U(12))))),
        (12, msg((1, msg((1, uuid(U(10))), (2, "Verse"))), (2, uuid(U(1))), (2, uuid(U(2))))),
        (12, msg((1, msg((1, uuid(U(11))), (2, "Chorus"))), (2, uuid(U(3))), (2, uuid(U(4))))),
        (12, msg((1, msg((1, uuid(U(12))), (2, "Blank"))), (2, uuid(U(5))))),
        (13, cue(1, "v1")), (13, cue(2, "v2")), (13, cue(3, "c1")), (13, cue(4, "c2")), (13, cue(5, "")),
    )
    from bridgework import pro_write
    # verse, chorus, blank (borrowed from the end), last chorus line only, blank
    result = pro_write.rebuild_arrangement(pro, ["1", "2", "3", "4", "5.8", "4", "5"], "Full")
    assert [s[0] for s in result.sections] == ["Verse", "Chorus", "Blank", "Chorus (part)", "Blank"]
    path = tmp_path / "out.pro"
    path.write_bytes(result.pro)
    p = read_presentation(path)
    assert p.arrangement().name == "Full"
    assert [s.text for s in p.slides()] == ["v1", "v2", "c1", "c2", "", "c2", ""]
    assert len(p.arrangements) == 2  # the original is kept


def test_song_import_rules():
    from bridgework import song_import as si
    song = si.Song(Path("x"), "Song", "Ab", 70.0, 4,
                   [si.Stem(n, n + ".wav") for n in
                    ["Click Track", "Guide", "Drums (Live)", "Bass", "Synth Bass", "Ag Group", "EG 1",
                     "Keys 1", "Arps", "Piano", "Choir 2", "Perc", "Electric Piano"]],
                   [si.Section("Count Off", 0), si.Section("Intro", 8), si.Section("Verse 1", 24),
                    si.Section("", 40)], length=38)
    si.route(song, {"EG 1": "Rhythm Electric"})
    assert {s.name: s.aux for s in song.stems} == {
        "Click Track": "Click", "Guide": "Guide", "Drums (Live)": None, "Bass": None,
        "Synth Bass": "Bass Synth", "Ag Group": None, "EG 1": "Rhythm Electric", "Keys 1": "Pad Keys",
        "Arps": "Lead Keys", "Piano": "Piano", "Choir 2": "Background Vocals", "Perc": "Percussion",
        "Electric Piano": "Piano"}
    # Sections sit on the real downbeats: Count In up to the Intro, then each section
    assert si.sections_for_ableset(song) == [("Count In", 0, 8), ("Intro", 8, 24), ("Verse 1", 24, 40)]
    assert si._folder_info(Path("Center (Live)-Church Moments-Ab-66.00bpm")) == ("Center", "Ab", 66.0)


def test_ids_renumber_keeps_references():
    from bridgework.song_import import _Ids
    ids = _Ids('<AudioTrack Id="3"><NextPointeeId Value="100" />')
    out = ids.renumber('<AutomationTarget Id="7" /><Pointee Id="8" /><PointeeId Value="7" /><ControllerTargets.0 Id="9" />')
    assert out == ('<AutomationTarget Id="100" /><Pointee Id="101" /><PointeeId Value="100" />'
                   '<ControllerTargets.0 Id="102" />')
    assert ids.track() == 4


def test_planning_center_plan_items():
    import io
    import json as _json
    from bridgework import planning_center as pc
    pages = {
        "items": {
            "data": [
                {"type": "Item", "id": "1", "attributes": {"item_type": "header", "title": "Countdown", "length": 300}},
                {"type": "Item", "id": "2", "attributes": {"item_type": "song", "title": "Center", "key_name": "Bb"},
                 "relationships": {"song": {"data": {"type": "Song", "id": "s1"}},
                                   "arrangement": {"data": {"type": "Arrangement", "id": "a1"}},
                                   "key": {"data": {"type": "Key", "id": "k1"}}}},
            ],
            "included": [
                {"type": "Song", "id": "s1", "attributes": {"title": "Center"}},
                {"type": "Arrangement", "id": "a1", "attributes": {"name": "Gateway", "bpm": 66,
                                                                   "sequence": ["Intro", "Verse 1"]}},
                {"type": "Key", "id": "k1", "attributes": {"starting_key": "Ab"}},
            ],
            "links": {},
        }
    }
    seen = []

    def opener(req):
        seen.append(req)
        return io.BytesIO(_json.dumps(pages["items"]).encode())

    items = pc.plan_items(pc.Client(oauth={"access_token": "T", "expires_at": 4e9}, opener=opener), "10", "20")
    assert [i.title for i in items] == ["Countdown", "Center"]
    song = items[1]
    assert (song.arrangement, song.bpm, song.key, song.sequence) == ("Gateway", 66, "Bb", ["Intro", "Verse 1"])
    assert "/service_types/10/plans/20/items" in seen[0].full_url
    assert seen[0].get_header("Authorization") == "Bearer T"
    assert seen[0].get_header("User-agent")


def test_planning_center_is_read_only():
    import urllib.request
    import pytest
    from bridgework import planning_center as pc
    sent = []
    client = pc.Client(oauth={"access_token": "T", "expires_at": 4e9}, opener=lambda req: sent.append(req))
    for method in ("POST", "PATCH", "PUT", "DELETE"):
        req = urllib.request.Request("https://api.planningcenteronline.com/services/v2/x", method=method, data=b"{}")
        with pytest.raises(pc.WriteRefused):
            client._send(req)
    with pytest.raises(pc.WriteRefused):
        client._send(urllib.request.Request("https://example.com/"))
    assert sent == []
    assert not any(hasattr(client, m) for m in ("post", "patch", "put", "delete"))


def test_arrangement_matching_keeps_cuts_low():
    from bridgework import arrange
    from bridgework import song_import as si
    names = ["Verse 1", "Chorus", "Bridge", "Chorus", "Bridge", "Bridge", "Chorus", "Ending"]
    secs = [si.Section("Count Off", 0)] + [si.Section(n, 8 + 32 * i) for i, n in enumerate(names)]
    song = si.Song(Path("x"), "Song", "C", 70, 4, [], secs + [si.Section("", 8 + 32 * len(names))],
                   length=8 + 32 * len(names))
    placements, cuts = arrange.place(song, ["Verse 1", "Chorus", "Bridge", "Bridge", "Chorus 2", "Ending"])
    # Chorus 2 falls back to "Chorus"; one cut point (after the first bridge) is the minimum
    assert [(p.name, p.src_start) for p in placements] == [
        ("Count In", 0), ("Verse 1", 8), ("Chorus", 40), ("Bridge", 72), ("Bridge", 168),
        ("Chorus 2", 200), ("Ending", 232)]
    assert cuts == 1
    assert [p.dst_start for p in placements] == [0, 8, 40, 72, 104, 136, 168]
    regions = si.audio_regions(placements)
    assert [(r.src_start, r.src_end, r.dst_start) for r in regions] == [(0, 104, 0), (168, 264, 104)]
    guide = si.guide_regions(regions, 4)
    assert [(r.src_start, r.src_end, r.dst_start) for r in guide] == [(0, 100, 0), (164, 264, 100)]
    assert arrange.normalize("CH") == "chorus" and arrange.normalize("V1") == "verse 1"
    import pytest
    with pytest.raises(arrange.SectionNotFound):
        arrange.place(song, ["Tag"])


def test_service_layout_and_keys():
    from bridgework import service
    from bridgework import song_import as si
    assert service.transpose_steps("Ab", "C") == 4
    assert service.transpose_steps("Gb", "F") == -1
    assert service.transpose_steps("Ab", "A") == 1
    assert service.transpose_steps("C", "F#") == 6

    def fake_song(folder):
        secs = [si.Section("Count Off", 0), si.Section("Verse 1", 8), si.Section("", 40)]
        return si.Song(Path(folder), str(folder), "C", 70.0, 4, [], secs, length=40)

    import bridgework.service as svc
    real = svc.si.read_multitracks
    svc.si.read_multitracks = fake_song
    try:
        P = service.PlanItem
        layout = service.lay_out([P("item", "Video"), P("header", "WORSHIP"), P("song", "A", key="D"),
                                  P("song", "B", key="C"), P("header", "HOST"), P("song", "C")], lambda t: t)
    finally:
        svc.si.read_multitracks = real
    # video 4 bars + STOP; A at bar 6; B one bar after A; header before C -> STOP, then C
    assert layout.locators == [(0, "Video [nosong]"), (20, "A"), (64, "B"), (108, "C")]
    assert layout.pauses == [16, 104, 148]
    assert [s.transpose for s in layout.songs] == [2, 0, 0]

    # the song's audio rings on 2 bars past its end marker: spacing follows the end
    # marker, a STOP waits for the ring-out, and a negative gap overlaps the songs
    def ringing_song(folder):
        song = fake_song(folder)
        song.length = 48
        return song
    svc.si.read_multitracks = ringing_song
    try:
        layout = service.lay_out([P("song", "A"), P("song", "B")], lambda t: t, gap_before={"B": -2})
    finally:
        svc.si.read_multitracks = real
    assert layout.locators == [(0, "A"), (32, "B")]
    assert layout.pauses == [80]
    assert layout.songs[0].placements[-1].tail == 8


def test_song_lyrics_pickups_and_placement():
    from bridgework import song_import as si, song_lyrics as sl
    secs = [si.Section("Count Off", 0), si.Section("Verse 1", 8), si.Section("Chorus", 40),
            si.Section("Chorus", 72), si.Section("", 104)]
    song = si.Song(Path("x"), "Song", "C", 70, 4, [], secs, length=104)
    times = [6, 8, 24, 38, 50, 69, 80]
    groups = ["Blank", "Verse 1", "Verse 1", "Chorus", "Chorus", "Chorus", "Chorus"]
    firsts = [True, True, False, True, False, True, False]
    pairs = sl.assign(song, times, groups, firsts)
    # count-in blank -> first section; chorus pickup 2 beats early -> chorus;
    # a first chorus line 3 beats before the 2nd chorus belongs to the 2nd chorus
    assert pairs == [(1, -2), (1, 0), (1, 16), (2, -2), (2, 10), (3, -3), (3, 8)]

    v = sl.Version("Default", "x.pro", False,
                   cues=[sl.Cue(i, off, g, "u", 0, g) for (i, off), g in zip(pairs, groups)])
    placements, _ = __import__("bridgework.arrange", fromlist=["place"]).place(song, ["Verse 1", "Chorus"])
    placed = sl.place(song, placements, v)
    # Verse then a single Chorus (the later copy, so straight on is not possible -> its own cues)
    assert [round(p.time, 3) for p in placed][:3] == [6, 8, 24]
    assert len(placed) == 5


def test_existing_lyrics_import_from_cue_track(tmp_path: Path):
    from bridgework import song_import as si, song_lyrics as sl, existing_lyrics as ex

    def cue(cid, text):
        return msg((1, uuid(cid)), (5, msg((1, msg((3, rtf(text)))))))
    pro = tmp_path / "x.pro"
    pro.write_bytes(msg(
        (3, "x"), (10, uuid("arr")), (11, msg((1, uuid("arr")), (2, "Main"), (3, uuid("g-v")), (3, uuid("g-c")), (3, uuid("g-b")))),
        (12, msg((1, msg((1, uuid("g-v")), (2, "Verse 1"))), (2, uuid("v1")), (2, uuid("v2")))),
        (12, msg((1, msg((1, uuid("g-c")), (2, "Chorus"))), (2, uuid("c1")), (2, uuid("c2")))),
        (12, msg((1, msg((1, uuid("g-b")), (2, "Blank"))), (2, uuid("b1")))),
        (13, cue("v1", "verse one")), (13, cue("v2", "verse two\\\ncontinued")),
        (13, cue("c1", "chorus one")), (13, cue("c2", "chorus two")), (13, cue("b1", ""))))
    pres = read_presentation(pro)
    secs = [si.Section("Count Off", 0), si.Section("Verse 1", 8), si.Section("Chorus", 40),
            si.Section("Chorus", 72), si.Section("", 104)]
    song = si.Song(tmp_path, "Song", "C", 70, 4, [], secs, length=104)

    def version(second):
        c = lambda i, off, g, u, k: sl.Cue(i, off, g, u, k, "")
        cues = [c(1, 0, "Verse 1", "g-v", 0), c(1, 16, "Verse 1", "g-v", 1),
                c(2, -2, "Chorus", "g-c", 0), c(2, 6, "Chorus", "g-c", 1),
                c(2, 20, "Blank", "g-b", 0),
                c(3, -2 + second, "Chorus", "g-c", 0), c(3, 6, "Chorus", "g-c", 1)]
        return sl.Version("Lyrics", "x.pro", True, "set / track", cues)

    text = ex.text_from_version(song, version(0), pres, "test")
    assert [b.name for b in text.blocks] == ["VERSE 1", "CHORUS"]
    assert text.blocks[0].slides["Default"] == ["verse one", "verse two\ncontinued"]      # two lines stay one slide
    assert text.mapping == {"1": "VERSE 1", "2": "CHORUS", "3": "CHORUS"}
    assert text.timing["blocks"]["CHORUS"] == {"offsets": [-2.0, 6.0], "section": "2"}
    assert "slides" not in text.timing and text.edited
    # a repeat tapped differently keeps its own timing
    text = ex.text_from_version(song, version(1.0), pres, "test")
    assert text.timing["slides"] == {"3": [-1.0, 6.0]}
    # a lyric section never played in full keeps what was cued; the rest is listed to tap
    bad = version(0)
    bad.cues = bad.cues[:3]
    text, left = ex.text_and_left(song, bad, pres, "test")
    assert text.timing["blocks"]["VERSE 1"]["offsets"] == [0.0, 16.0]
    assert text.timing["blocks"]["CHORUS"]["offsets"] == [-2.0, None]
    assert any("CHORUS" in x for x in left)
    # nothing lining up at all is still "redo it"
    none = version(0)
    none.cues = [c for c in none.cues if c.group == "Blank"]
    with pytest.raises(ex.NotComplete):
        ex.text_from_version(song, none, pres, "test")


def test_sections_from_set_with_an_odd_guide_clip():
    from bridgework import arrange
    track = ('<MidiTrack Id="7"><Name><EffectiveName Value="Sections" /></Name><ArrangerAutomation><Events>'
             + "".join(f'<MidiClip Id="{i}" Time="{t}"><Name Value="{n}" /></MidiClip>'
                       for i, (t, n) in enumerate([(4, "Intro"), (24, "Verse 1"), (56, "Chorus 1")]))
             + '</Events></ArrangerAutomation></MidiTrack>')
    assert arrange._sections_track(f"<Ableton>{track}</Ableton>") == [(4.0, "Intro"), (24.0, "Verse 1"), (56.0, "Chorus 1")]


def test_set_arrangements_plan_and_names():
    from bridgework import set_arrangements as sa
    from pathlib import Path as P
    song = si.Song(P("x"), "Song (Live)", "C", 70, 4, [], [], length=0)
    assert sa.arrangement_name(P("Multitrack with Lyrics MIDI (Leader edit).als"), song) == "Leader edit"
    assert sa.arrangement_name(P("Multitrack with Lyrics MIDI.als"), song) == "Finished set"
    # sections of a song: Verse 1 (8 beats), Verse 2 (8), Chorus (8), Tag (4), Ending (8)
    body = [(i + 1, (n, a, a + L)) for i, (n, a, L) in enumerate(
        [("Verse 1", 8, 8), ("Verse 2", 16, 8), ("Chorus", 24, 8), ("Tag", 32, 4), ("Ending", 36, 8)])]
    # a clip that covers two sections, a shortened one, one that jumps back
    plan = sa._plan(["Verse 1", "Chorus", "Tag", "Chorus", "Ending"], [16, 4, 4, 8, None], [None] * 5, body, 4.0)
    assert plan == [(0, 2, None), (2, 1, 1), (3, 1, None), (2, 1, None), (4, 1, None)]
    # a length that fits nothing says so
    assert "plays" in sa._plan(["Chorus", "Ending"], [19, None], [None, None], body, 4.0)
    # the Guide is split early by whichever offset puts most clip starts on the song's sections
    assert sa._offset([0, 12, 28], [8, 16, 32], 4.0) == 4.0
    assert sa._offset([0, 15, 27], [6, 18, 30], 4.0) == 3.0


def test_playlist_roundtrip(tmp_path: Path):
    from bridgework import pro_playlist as pp
    from bridgework.protobuf import parse, first, all_of
    items = [pp.Item("Song A", "Song A.pro", b"\x1a\x01A", "11111111-1111-4111-8111-111111111111"),
             pp.Item("Host", "Host.pro", b"\x1a\x01H")]
    path = tmp_path / "x.proplaylist"
    pp.write(path, "Weekend", items, "file:///Users/me/Documents/ProPresenter/Libraries/Default")
    files = pp.read(path)
    assert set(files) == {"Song A.pro", "Host.pro", "data"}
    top = parse(files["data"])
    assert first(top, 1) == pp.APP_INFO
    playlist = parse(first(parse(first(parse(first(top, 3)), 12)), 1))
    assert first(playlist, 2) == b"Weekend"
    entries = [parse(e) for e in all_of(parse(first(playlist, 13)), 1)]
    assert [first(e, 2) for e in entries] == [b"Song A", b"Host"]
    pres = parse(first(entries[0], 4))
    assert first(parse(first(pres, 2)), 1) == b"11111111-1111-4111-8111-111111111111"
    doc = parse(first(pres, 1))
    assert first(doc, 1).endswith(b"/Song%20A.pro")
    assert first(parse(first(doc, 4)), 2) == b"Libraries/Default/Song A.pro"


def test_lyric_text_import_and_mapping():
    from bridgework import song_import as si, lyric_text as lt
    names = ["Intro", "Pre Chorus", "Pre Chorus", "Chorus 1", "Pre Chorus", "Refrain 1", "Bridge", "Ending"]
    secs = [si.Section("Count Off", 0)] + [si.Section(n, 8 + 32 * i) for i, n in enumerate(names)]
    song = si.Song(Path("x"), "Song", "C", 70, 4, [], secs, length=8 + 32 * len(names))
    text = "INTRO\n\nPRE-CHORUS 1\nA [G]one\nA two\nA three\nCHORUS 1:\nB one\nPRE-CHORUS 2\nC one\nREFRAIN\nD one\nBRIDGE\nE one\nE two\n"
    blocks = lt.parse_lyrics(text)
    assert [b.name for b in blocks] == ["PRE-CHORUS 1", "CHORUS 1", "PRE-CHORUS 2", "REFRAIN", "BRIDGE"]
    assert blocks[0].slides == {"Default": ["A one", "A two", "A three"]}
    m = lt.auto_map(song, blocks)
    got = {names[int(k) - 1] + "@" + k: v for k, v in m.items()}
    # first run of Pre Chorus -> 1, the later run -> 2; Refrain 1 -> REFRAIN; no lyrics -> blank
    assert got == {"Intro@1": None, "Pre Chorus@2": "PRE-CHORUS 1", "Pre Chorus@3": "PRE-CHORUS 1",
                   "Chorus 1@4": "CHORUS 1", "Pre Chorus@5": "PRE-CHORUS 2", "Refrain 1@6": "REFRAIN",
                   "Bridge@7": "BRIDGE", "Ending@8": None}


def test_lyrics_from_text_file_and_presentation():
    from bridgework import lyric_text as lt
    from bridgework.propresenter import Group, Presentation
    blocks = lt.parse_lyrics("[Verse 1]\na\nb\n\nc\nd\nChorus:\ne\nf\nVerse 2\nh\n")
    assert [b.name for b in blocks] == ["VERSE 1", "CHORUS", "VERSE 2"]
    assert blocks[0].slides == {"Default": ["a", "b", "c", "d"]}
    pres = Presentation("x", None, [], [Group("g1", "Verse 1", ["c1", "c2"]), Group("g2", "Blank", ["c3"]),
                                         Group("g3", "Chorus", ["c4"])],
                        {"c1": "one\ntwo", "c2": "three", "c3": "", "c4": "four"})
    got = lt.from_presentation(pres)
    assert [b.name for b in got] == ["VERSE 1", "CHORUS"]
    assert got[0].slides == {"Default": ["one\ntwo", "three"]}


def test_clean_chart_lines():
    from bridgework import lyric_text as lt
    saved = lt._WORDS
    try:
        lt._WORDS = {"one", "the", "only", "amazing", "grace", "a", "glory"}
        assert lt.clean_line("Ama[D]zing grace") == "Amazing grace"
        assert lt.clean_line("A - ma - zing  grace") == "Amazing grace"
        assert lt.clean_line("glo-  ry") == "glory"
        assert lt.clean_line("eterni \u2013 ty") == "eternity"
        assert lt.clean_line("eterni\u00a0\u2011\u00a0ty") == "eternity"
        assert lt.clean_line("the one - the only") == "the one - the only"   # a real dash between words
        assert lt.clean_line("G  D/F#  Em7 | C") == ""
        assert lt.clean_line("Ever-lasting") == "Ever-lasting"
    finally:
        lt._WORDS = saved


def test_build_presentation_with_both_versions(tmp_path: Path):
    from bridgework import pro_build, lyric_text as lt
    from bridgework.propresenter import read_presentation

    def U(n):
        return f"00000000-0000-4000-8000-{n:012d}"

    def style_rtf(text):
        return ("{\\rtf1\\ansi\\ansicpg1252\n{\\fonttbl\\f0\\fnil Font;}\n{\\colortbl;\\red255\\green255\\blue255;}\n"
                "\\pard\\qc\\partightenfactor0\n\n\\f0\\fs110 \\cf2 \n" + text + "}")

    def style(text):
        return msg((3, "Style"), (2, uuid(U(99))), (9, b"\x18\x01"),
                   (12, msg((1, msg((1, uuid(U(10))), (2, "Verse"))), (2, uuid(U(1))))),
                   (12, msg((1, msg((1, uuid(U(11))), (2, "Blank"))), (2, uuid(U(2))))),
                   (13, msg((1, uuid(U(1))), (5, msg((1, msg((3, style_rtf(text)))))))),
                   (13, msg((1, uuid(U(2))), (5, msg((1, msg((3, style_rtf("")))))))))

    text = lt.LyricText("t", [lt.Block("VERSE 1", ["a", "b", "c"], {"Default": ["a", "b", "c"], "2 Line": ["a\nb", "c"]}),
                              lt.Block("CHORUS", ["d"], {"Default": ["d ’"], "2 Line": ["d ’"]})], {})
    arr = pro_build.Arrangement("Main", [None, "VERSE 1", "CHORUS", "VERSE 1", None])
    data = pro_build.build("Song", text, [arr], style("one line"), style("line one\\\nline two"), "Main 2 Line")
    path = tmp_path / "s.pro"
    path.write_bytes(data)
    p = read_presentation(path)
    assert p.name == "Song"
    assert [a.name for a in p.arrangements] == ["Main Default", "Main 2 Line"]
    assert p.arrangement().name == "Main 2 Line"
    assert [s.text for s in p.slides("Main Default")] == ["", "a", "b", "c", "d ’", "a", "b", "c", ""]
    assert [s.text for s in p.slides("Main 2 Line")] == ["", "a\nb", "c", "d ’", "a\nb", "c", ""]
    assert [g.name for g in p.groups] == ["Blank", "Default Verse 1", "Default Chorus", "2 Line Verse 1", "2 Line Chorus"]

    # a half-length refrain: its own group with just the slides it plays, so ProPresenter's slide
    # numbers line up with the cue numbers in the set (one per step)
    from bridgework import song_import as si
    secs = [si.Section("Count Off", 0), si.Section("Chorus", 8), si.Section("Chorus", 40), si.Section("Bridge", 56),
            si.Section("", 72)]
    song = si.Song(Path("x"), "S", "C", 70, 4, [], secs, length=72)
    ch = lt.Block("CHORUS", list("efgh"), {"Default": list("efgh"), "2 Line": ["e\nf", "g\nh"]})
    br = lt.Block("BRIDGE", ["x"], {"Default": ["x"], "2 Line": ["x"]})
    t2 = lt.LyricText("t", [ch, br], {"1": "CHORUS", "2": "CHORUS", "3": "BRIDGE"}, True,
                      {"blocks": {"CHORUS": {"offsets": [0, 8, 16, 24], "section": "1"},
                                  "BRIDGE": {"offsets": [0], "section": "3"}}})
    arrs = pro_build.arrangements_for_song(song, t2, [("Main", si.straight_through(song))], [])
    assert arrs[0].sections == [None, "CHORUS", ("CHORUS", (0, 1)), "BRIDGE", None]
    path.write_bytes(pro_build.build("S", t2, arrs, style("one line"), style("line one\\\nline two"), "Main 1 Line"))
    p = read_presentation(path)
    steps = lt.steps(song, t2, si.straight_through(song), "Default")
    assert [s.text for s in p.slides("Main Default")] == [s.text for s in steps]
    assert "Default Chorus (slides 1–2)" in [g.name for g in p.groups]
    assert pro_build.group_color("Default Chorus (slides 1–2)") == pro_build.group_color("Default Chorus")


def test_group_colors():
    from bridgework import pro_build as pb
    assert pb.group_color("Verse 1 (slides 1-2)") == "#3375C6"
    assert pb.group_color("Chorus 2") == "#8C1A3C"
    assert pb.group_color("Pre-Chorus 1") == "#BC3988"
    assert pb.group_color("Verse 7") == "#3375C6"
    assert pb.group_color("Blank") == "#000000"
    assert pb.group_color("Something Else") is None


def test_text_attribute_ranges_follow_new_text():
    from bridgework import pro_build as pb
    from bridgework.protobuf import parse, first
    caps = msg((13, msg((1, msg((2, 5))), (2, 1))), (13, msg((1, msg((1, 2), (2, 4))), (2, 1))))
    fixed = pb._fix_ranges(caps, 5, 12)
    ranges = [parse(first(parse(v), 1)) for f, w, v in parse(fixed) if f == 13]
    assert first(ranges[0], 2) == 12          # whole-text range stretched to the new text
    assert first(ranges[1], 2) == 4           # a partial range is left alone


def test_tapped_steps_and_a_layout_follows():
    from bridgework import song_import as si, lyric_text as lt
    secs = [si.Section("Count Off", 0), si.Section("Intro", 8), si.Section("Verse 1", 24), si.Section("Chorus", 40),
            si.Section("", 56)]
    song = si.Song(Path("x"), "S", "C", 70, 4, [], secs, length=56)
    v = lt.Block("VERSE 1", ["a", "b", "c", "d"], {"Default": ["a", "b", "c", "d"], "2 Line": ["a\nb", "c\nd"]})
    c = lt.Block("CHORUS", ["e", "f"], {"Default": ["e", "f"], "2 Line": ["e\nf"]})
    text = lt.LyricText("t", [v, c], {"1": None, "2": "VERSE 1", "3": "CHORUS"}, True,
                        {"slides": {"2": [-1, 4, 8, 12], "3": [0, 8]}, "blank": {"1": 0}})
    pl = si.straight_through(song)
    one = lt.steps(song, text, pl, "Default")
    # the Intro needs no second blank: the song already starts on one
    assert [(s.time, s.text) for s in one] == [(0, ""), (23, "a"), (28, "b"), (32, "c"), (36, "d"),
                                              (40, "e"), (48, "f"), (56, "")]
    two = lt.steps(song, text, pl, "2 Line")
    assert [(s.time, s.text) for s in two] == [(0, ""), (23, "a\nb"), (32, "c\nd"), (40, "e\nf"), (56, "")]
    assert lt.arrangement_sections(one) == [None, "VERSE 1", "CHORUS", None]
    text.timing["slides"]["3"] = [0]          # slides changed since tapping -> not ready
    assert lt.steps(song, text, pl, "Default") is None


def test_core_section_taps_are_reused():
    from bridgework import song_import as si, lyric_text as lt
    secs = [si.Section("Count Off", 0), si.Section("Chorus", 8), si.Section("Chorus", 24), si.Section("", 40)]
    song = si.Song(Path("x"), "S", "C", 70, 4, [], secs, length=40)
    c = lt.Block("CHORUS", ["e", "f"], {"Default": ["e", "f"], "2 Line": ["e\nf"]})
    text = lt.LyricText("t", [c], {"1": "CHORUS", "2": "CHORUS"}, True,
                        {"blocks": {"CHORUS": {"offsets": [-1, 8], "section": "1"}}})
    got = [(s.time, s.text) for s in lt.steps(song, text, si.straight_through(song), "Default")]
    assert got == [(0, ""), (7, "e"), (16, "f"), (23, "e"), (32, "f"), (40, "")]


def test_read_ahead_moves_slides_early():
    from bridgework import song_import as si, lyric_text as lt
    secs = [si.Section("Count Off", 0), si.Section("Chorus", 8), si.Section("", 24)]
    song = si.Song(Path("x"), "S", "C", 70, 4, [], secs, length=24)
    c = lt.Block("CHORUS", ["e", "f"], {"Default": ["e", "f"], "2 Line": ["e\nf"]})
    text = lt.LyricText("t", [c], {"1": "CHORUS"}, True,
                        {"blocks": {"CHORUS": {"offsets": [0, 8], "section": "1"}}, "read_ahead": 1})
    got = [(s.time, s.text) for s in lt.steps(song, text, si.straight_through(song), "Default")]
    assert got == [(0, ""), (7, "e"), (15, "f"), (23, "")]


def test_saved_routing_overrides_rules(tmp_path: Path):
    from bridgework import song_import as si
    song = si.Song(tmp_path, "S", "C", 70, 4, [si.Stem("EG 1", "EG 1.wav"), si.Stem("Bass", "Bass.wav")], [])
    si.save_settings(tmp_path, {"routes": {"EG 1": "Rhythm Electric", "Bass": "Bass Synth"}})
    si.route(song)
    assert [(s.aux, s.check) for s in song.stems] == [("Rhythm Electric", False), ("Bass Synth", False)]
    si.route(song, {"EG 1": None})          # a command-line override still wins
    assert song.stems[0].aux is None


def _aiff(path: Path, frames: list, rate: int = 44100) -> None:
    """A tiny 16-bit mono AIFF (big-endian), written by hand."""
    import struct
    pcm = b"".join(struct.pack(">h", v) for v in frames)
    exp, mant = 16383 + 15, rate << 48          # rate as an 80-bit extended float
    while not mant >> 63:
        mant <<= 1
        exp -= 1
    comm = struct.pack(">hIh", 1, len(frames), 16) + struct.pack(">HQ", exp, mant)
    ssnd = struct.pack(">II", 0, 0) + pcm
    body = b"AIFF" + b"COMM" + struct.pack(">I", len(comm)) + comm + b"SSND" + struct.pack(">I", len(ssnd)) + ssnd
    path.write_bytes(b"FORM" + struct.pack(">I", len(body)) + body)


def test_aiff_reference_reads_and_plays_as_wav(tmp_path: Path):
    import io
    import wave
    from bridgework import editor
    path = tmp_path / "ref.aif"
    _aiff(path, [0, 1000, -1000, 32767], 48000)
    assert si.audio_info(path) == (4, 48000)
    with wave.open(io.BytesIO(editor.aiff_as_wav(path))) as w:
        assert (w.getnframes(), w.getframerate(), w.getsampwidth()) == (4, 48000, 2)
        assert w.readframes(4) == b"".join(v.to_bytes(2, "little", signed=True) for v in [0, 1000, -1000, 32767])


def test_uploaded_reference_never_overwrites(tmp_path: Path):
    from bridgework import editor
    a = editor.save_reference(tmp_path, "../My Song.wav", b"one")
    b = editor.save_reference(tmp_path, "My Song.wav", b"two")
    assert a.parent == b.parent == tmp_path / "Bridgework" / "Reference"
    assert (a.name, b.name, a.read_bytes()) == ("My Song.wav", "My Song 2.wav", b"one")
    with pytest.raises(ValueError):
        editor.save_reference(tmp_path, "notes.txt", b"x")


def test_reference_is_pitched_to_the_song_key(tmp_path: Path):
    song = si.Song(tmp_path, "X", "Ab", 120.0, 4, [], [])
    for key, want in [("Ab", 0), ("Bb", -2), ("Eb", 5), ("G", 1), ("", 0)]:
        si.save_settings(tmp_path, {"reference": {"file": "r.wav", "key": key}})
        assert si.reference_transpose(song) == want, key


def test_delete_reference_only_touches_tracks_builder_copies(tmp_path: Path, monkeypatch):
    from bridgework import editor
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    (tmp_path / "home" / ".Trash").mkdir(parents=True)
    mine = tmp_path / "Song Ref.wav"
    mine.write_bytes(b"x")
    copy = editor.save_reference(tmp_path, "Album.wav", b"y")
    rel = str(copy.relative_to(tmp_path))
    si.save_settings(tmp_path, {"reference": {"file": rel}})
    for bad in ("Song Ref.wav", "Bridgework/Reference/../../Song Ref.wav", "Bridgework/song.json"):
        with pytest.raises(ValueError):
            editor.delete_reference(tmp_path, bad)
    assert editor.delete_reference(tmp_path, rel) == "Album.wav moved to the Trash."
    assert mine.exists() and not copy.exists() and (tmp_path / "home" / ".Trash" / "Album.wav").exists()
    assert si.song_reference(tmp_path) == {} and "reference" not in si.load_settings(tmp_path)


def test_guide_clip_labels_name_sections():
    from bridgework import arrange
    # an unwarped clip's LoopStart is in seconds: 3.2432 s at 74 BPM is beat 4
    clip = '<IsWarped Value="false" /><LoopStart Value="3.2432432432432279" />'
    assert abs(arrange._source_beat(clip, 74.0) - 4.0) < 1e-6
    assert [arrange.pretty(x) for x in ["V1", "PreCH", "CH", "Turnaround", "Pre-Chorus 2"]] == \
        ["Verse 1", "Pre-Chorus", "Chorus", "Turnaround", "Pre-Chorus 2"]
    assert arrange.normalize("PreCH") == arrange.normalize("PRE CHORUS") == "pre chorus"


def test_taps_run_on_into_a_back_to_back_repeat():
    from bridgework import song_import as si, lyric_text as lt
    secs = [si.Section("Chorus", 0), si.Section("Chorus", 16), si.Section("Bridge", 32), si.Section("", 48)]
    song = si.Song(Path("x"), "S", "C", 70, 4, [], secs, length=48)
    c = lt.Block("CHORUS", list("abcd"), {"Default": list("abcd")})
    pl = si.straight_through(song)
    # four slides over 32 beats: they run on into the second Chorus, which doesn't repeat them
    long = lt.LyricText("t", [c], {"0": "CHORUS", "1": "CHORUS"}, True,
                        {"blocks": {"CHORUS": {"offsets": [0, 8, 16, 24], "section": "0"}}})
    assert [(s.time, s.text) for s in lt.steps(song, long, pl, "Default")][1:5] == [(0.25, "a"), (8, "b"), (16, "c"), (24, "d")]
    # four slides in 16 beats: the second Chorus reuses them
    short = lt.LyricText("t", [c], {"0": "CHORUS", "1": "CHORUS"}, True,
                         {"blocks": {"CHORUS": {"offsets": [0, 4, 8, 12], "section": "0"}}})
    assert [s.time for s in lt.steps(song, short, pl, "Default")][1:9] == [0.25, 4, 8, 12, 16, 20, 24, 28]


def test_identical_lyric_sections_become_one():
    from bridgework import lyric_text as lt
    c1 = lt.Block("CHORUS 1", list("ab"), lt.default_slides(list("ab")))
    c2 = lt.Block("CHORUS 2", ["A!", "b"], lt.default_slides(["A!", "b"]))       # same words
    v = lt.Block("VERSE 1", list("xy"), lt.default_slides(list("xy")))
    t = lt.LyricText("pc", [c1, v, c2], {"1": "CHORUS 1", "2": "VERSE 1", "3": "CHORUS 2"}, True,
                     {"blocks": {"CHORUS 2": {"offsets": [0, 8], "section": "3"}}, "extend": {"CHORUS 2": 4}})
    assert lt.merge_identical(t)
    assert [b.name for b in t.blocks] == ["VERSE 1", "CHORUS"]
    assert t.mapping == {"1": "CHORUS", "2": "VERSE 1", "3": "CHORUS"}
    assert t.timing["blocks"] == {"CHORUS": {"offsets": [0, 8], "section": "3"}}     # the tapped one's taps kept
    assert t.timing["extend"] == {"CHORUS": 4}
    assert not lt.merge_identical(t)


def test_section_length_decides_which_slides_are_exported():
    from bridgework import song_import as si, lyric_text as lt
    secs = [si.Section("Bridge", 0), si.Section("Refrain", 16), si.Section("Ending", 24), si.Section("", 40)]
    song = si.Song(Path("x"), "S", "C", 70, 4, [], secs, length=40)
    br = lt.Block("BRIDGE", list("abcd"), {"Default": list("abcd")})
    pl = si.straight_through(song)
    timing = {"blocks": {"BRIDGE": {"offsets": [0, 8, 16, None], "section": "0"}}}     # 'd' never tapped
    text = lt.LyricText("t", [br], {"0": "BRIDGE"}, True, timing)
    assert [s.text for s in lt.steps(song, text, pl, "Default") if s.text] == ["a", "b"]       # 'c' is past the end
    timing["extend"] = {"BRIDGE": 4}                                                           # dragged a bar longer
    assert [s.text for s in lt.steps(song, text, pl, "Default") if s.text] == ["a", "b", "c"]


def test_a_layout_follows_position_when_a_line_repeats():
    from bridgework import lyric_text as lt
    one = ["Line one", "Line two", "Line one", "Line two", "Last line"]
    b = lt.Block("BRIDGE", one, {"Default": one, "2 Line": ["Line one\nLine two", "Line one\nLine two", "Last line"]})
    assert lt.layout_offsets(b, [0, 4, 8, 12, 16], "2 Line") == [0, 8, 16]


def test_a_stretch_stops_where_other_lyrics_start():
    from bridgework import song_import as si, lyric_text as lt
    # Bridge, Refrain (no lyrics), Chorus, Bridge again straight into the Chorus
    secs = [si.Section("Bridge", 0), si.Section("Refrain", 16), si.Section("Chorus", 24), si.Section("Bridge", 40),
            si.Section("Chorus", 56), si.Section("", 72)]
    song = si.Song(Path("x"), "S", "C", 70, 4, [], secs, length=72)
    br = lt.Block("BRIDGE", list("abc"), lt.default_slides(list("abc")))
    ch = lt.Block("CHORUS", ["x"], lt.default_slides(["x"]))
    text = lt.LyricText("t", [br, ch], {"0": "BRIDGE", "1": None, "2": "CHORUS", "3": "BRIDGE", "4": "CHORUS"}, True,
                        {"blocks": {"BRIDGE": {"offsets": [0, 8, 18], "section": "0"}, "CHORUS": {"offsets": [0], "section": "2"}},
                         "extend": {"BRIDGE": 8}})
    got = [(s.time, s.text) for s in lt.steps(song, text, si.straight_through(song), "Default") if s.text]
    assert got == [(0.25, "a"), (8, "b"), (18, "c"), (24, "x"), (40, "a"), (48, "b"), (56, "x")]   # no 'c' at the second Bridge


def _chorus_then(part, bars, extend=0, offsets=(0, 8)):
    """Slide changes of a Chorus (beats 8-24), a part with no lyrics, then a 4-bar Ending."""
    from bridgework import song_import as si, lyric_text as lt, pro_build
    z = 24 + bars * 4
    secs = [si.Section("Count In", 0), si.Section("Chorus", 8), si.Section(part, 24), si.Section("Ending", z), si.Section("", z + 16)]
    song = si.Song(Path("x"), "S", "C", 70, 4, [], secs, length=z + 16)
    text = lt.LyricText("t", [lt.Block("CHORUS", ["e", "f"], lt.default_slides(["e", "f"]))], {"1": "CHORUS"}, True,
                        {"blocks": {"CHORUS": {"offsets": list(offsets), "section": "1"}}, "extend": {"CHORUS": extend}})
    pl = si.straight_through(song)
    return [(s.time, s.text) for s in lt.steps(song, text, pl, "Default")][1:], pro_build.arrangement_for(song, text, pl, "A").sections


def test_a_part_of_up_to_two_bars_keeps_the_last_words_up():
    for part in ("Vamp", "Interlude"):
        got, order = _chorus_then(part, 2)
        assert got == [(8, "e"), (16, "f"), (32, "")]                      # cleared at the 4-bar Ending, not before
        assert order == [None, "CHORUS", None]
        assert _chorus_then(part, 3)[0][-1] == (24, "")                    # a longer one clears where it starts


def test_a_service_says_how_long_the_last_words_stay_up():
    from bridgework import song_import as si, lyric_text as lt, song_lyrics as sl
    secs = [si.Section("Count In", 0), si.Section("Chorus", 8), si.Section("Vamp", 24), si.Section("Interlude", 32),
            si.Section("Chorus", 48), si.Section("Ending", 64), si.Section("", 72)]
    song = si.Song(Path("x"), "S", "C", 70, 4, [], secs, length=72)
    text = lt.LyricText("t", [lt.Block("CHORUS", ["e", "f"], lt.default_slides(["e", "f"]))], {"1": "CHORUS", "4": "CHORUS"}, True,
                        {"blocks": {"CHORUS": {"offsets": [-4, 8], "section": "1"}}})
    pl = si.straight_through(song)

    def got(**k):
        return [(s.time, s.text) for s in lt.steps(song, text, pl, "Default", **k)][1:]
    assert got() == [(4, "e"), (16, "f"), (32, ""), (44, "e"), (56, "f"), (72, "")]
    assert got(hold={1: 0})[2] == (24, "") and got(hold={1: 12})[2] == (36, "")
    assert got(hold={1: 24}) == [(4, "e"), (16, "f"), (44, "e"), (56, "f"), (72, "")]      # right up to the next words
    assert got(hold={4: 0})[-1] == (64, "")
    assert got(off={4}) == [(4, "e"), (16, "f"), (32, "")]                                 # nothing's up: no second blank
    assert got(off={1}) == [(44, "e"), (56, "f"), (72, "")]
    assert got(off={2})[2] == (24, "")                                                     # an older service's way to clear at a part
    assert [round(x["hold"]) for x in lt.service_parts(song, lt.screen_map(
        {"blocks": [{"name": "CHORUS", "slides": {"Default": ["e", "f"]}}], "mapping": text.mapping, "timing": text.timing}), pl)] \
        == [0, 8, 0, 0, 8, 0]
    # a song on cues read from a finished set
    v = sl.Version("1 Line", "", False, "", [sl.Cue(0, 0, "B", "", 0, ""), sl.Cue(1, -4, "C", "", 0, "e"), sl.Cue(1, 8, "C", "", 1, "f"),
                                             sl.Cue(2, 0, "B", "", 0, ""), sl.Cue(4, 0, "C", "", 0, "e")])

    def cues(**k):
        return [(c.time, c.cue.text) for c in sl.place(song, pl, v, **k)]
    assert cues() == [(0, ""), (4, "e"), (16, "f"), (24, ""), (48, "e")]
    assert cues(hold={1: 12}) == [(0, ""), (4, "e"), (16, "f"), (36, ""), (48, "e")]
    assert cues(hold={1: 24}) == [(0, ""), (4, "e"), (16, "f"), (48, "e")]
    assert cues(off={1}) == [(0, ""), (24, ""), (48, "e")] or cues(off={1}) == [(0, ""), (48, "e")]


def test_a_stretched_section_stays_up_to_the_end_of_its_stretch():
    assert _chorus_then("Interlude", 3, extend=8)[0] == [(8, "e"), (16, "f"), (32, "")]
    assert _chorus_then("Interlude", 4, extend=8)[0] == [(8, "e"), (16, "f"), (32, "")]        # partway through the part
    assert _chorus_then("Interlude", 3, extend=8, offsets=(0, 20))[0] == [(8, "e"), (28, "f"), (32, "")]   # a slide in the stretch


def test_has_lyric_timing():
    from types import SimpleNamespace
    from bridgework import editor
    assert not editor.has_lyric_timing(None)
    assert not editor.has_lyric_timing(SimpleNamespace(timing={}))
    assert not editor.has_lyric_timing(SimpleNamespace(timing={"blocks": {"V1": {"offsets": [None, None]}}}))
    assert editor.has_lyric_timing(SimpleNamespace(timing={"blocks": {"V1": {"offsets": [None, 4.0]}}}))


def test_lyric_timing_written_into_the_newest_song_set_in_place(tmp_path: Path, monkeypatch):
    from bridgework import cli, song_lyrics as sl
    song = si.Song(tmp_path, "Song", "C", 70, 4, [], [si.Section("Verse 1", 0), si.Section("", 16)], length=16)
    monkeypatch.setattr(si, "read_multitracks", lambda folder, *a: song)
    monkeypatch.setattr(cli, "_lyric_clips", lambda s, p, arr, out, quiet=False: {
        "Default": [sl.note_clip(0, 4, "new a", 19, 1, 0), sl.note_clip(4, 16, "new b", 19, 2, 1)],
        "2 Line": [sl.note_clip(0, 16, "new ab", 19, 1, 0)]})

    def track(kind, tid, name, clip):
        return (f'<{kind} Id="{tid}"><Name><EffectiveName Value="{name}" /></Name>'
                f'<ArrangerAutomation><Events>{clip}</Events></ArrangerAutomation></{kind}>')
    xml = ("<Ableton><Tracks>"
           + track("AudioTrack", 1, "Drums", '<AudioClip Id="0" Time="0">kept</AudioClip>')
           + track("MidiTrack", 2, "Sections", '<MidiClip Id="0" Time="0"><Name Value="Verse 1" /></MidiClip>')
           + track("MidiTrack", 3, "Lyrics Default +LYRICS", '<MidiClip Id="0" Time="0"><Name Value="old" /></MidiClip>')
           + track("MidiTrack", 4, "Lyrics 2 Line +LYRICS", '<MidiClip Id="0" Time="0"><Name Value="old" /></MidiClip>')
           + "</Tracks></Ableton>")
    out = tmp_path / si.OUTPUT_FOLDER
    out.mkdir()
    for n in ("Song v1.als", "Song v2.als", "Song - Gateway v5.als"):
        als.write_als(out / n, xml)

    target, note = cli.update_song_lyrics(tmp_path)
    assert target.name == "Song v2.als" and "Default" in note and "2 Line" in note
    got = als.read_als(target)
    assert "new a" in got and "new b" in got and "new ab" in got and '"old"' not in got
    assert "kept" in got and 'Value="Verse 1"' in got           # the rest of the set is untouched
    assert als.read_als(out / "Song v1.als") == xml and als.read_als(out / "Song - Gateway v5.als") == xml
    assert not list(out.glob("*.tmp"))


def test_lyric_clips_match_the_sets_live_version(tmp_path: Path, monkeypatch):
    """Lyric clips used to be made before the template was read, so the first song build after
    launch put pre-Live 12 clips (<Name Value="Major" />) into a Live 12 set and Live refused it."""
    from bridgework import cli, song_lyrics as sl
    song = si.Song(tmp_path, "Song", "Am", 70, 4, [], [si.Section("Verse 1", 0)], length=16)
    monkeypatch.setattr(si, "read_multitracks", lambda folder, *a: song)
    monkeypatch.setattr(cli, "_lyric_clips", lambda s, p, arr, out, quiet=False: {
        "Default": [sl.note_clip(0, 16, "a", 19, 1, 0)]})
    xml = ('<Ableton><Tracks><MidiTrack Id="3"><Name><EffectiveName Value="Lyrics Default +LYRICS" /></Name>'
           '<ArrangerAutomation><Events /></ArrangerAutomation></MidiTrack></Tracks><MainTrack /></Ableton>')
    out = tmp_path / si.OUTPUT_FOLDER
    out.mkdir()
    als.write_als(out / "Song.als", xml)
    si.use_template("<Ableton><MasterTrack /></Ableton>")          # what an earlier build may have left
    try:
        target, _ = cli.update_song_lyrics(tmp_path)
        got = als.read_als(target)
        assert '<Name Value="Major" />' not in got and "<RootNote " not in got
        assert '<Root Value="0" />' in got
    finally:
        si.use_template("<Ableton><MasterTrack /></Ableton>")


def test_pro_arrangements_are_named_1l_and_2l():
    from bridgework import pro_build as pb
    assert pb.arrangement_label("Gateway", "Default") == "Gateway Default"
    assert pb.arrangement_label("Gateway 2 Line") == "Gateway 2 Line"
    assert pb.arrangement_label("Song Default") == "Song Default"


def test_arrangements_saved_with_the_song_are_cleaned_and_laid_out():
    from bridgework import editor
    got = editor.clean_arrangements([{"name": "  Gateway   edit ", "sequence": ["Intro", " ", "Chorus "]}])
    assert got == [{"name": "Gateway edit", "sequence": ["Intro", "Chorus"], "locked": False}]
    assert editor.clean_arrangements([{"name": "A", "locked": True}])[0]["locked"] is True
    folder = "Center (Live)-Church Moments-Ab-66.00bpm"
    for bad in ([{"name": ""}], [{"name": "a/b"}], [{"name": "X"}, {"name": "x"}]):
        with pytest.raises(ValueError):
            editor.clean_arrangements(bad, folder)
    with pytest.raises(ValueError):                       # the song as imported is named after its folder
        editor.clean_arrangements([{"name": "center (live)-church moments-ab-66.00bpm"}], folder)
    assert editor.clean_arrangements([{"name": "Song"}], folder)[0]["name"] == "Song"
    from bridgework import pro_build
    assert pro_build.imported_name(si.Song(Path("Library") / folder, "Center", "Ab", 66, 4, [], [])) == folder
    names = ["Intro", "Verse 1", "Chorus", "Bridge", "Chorus"]
    secs = [si.Section("Count In", 0)] + [si.Section(n, 8 + 32 * i) for i, n in enumerate(names)] + [si.Section("", 168)]
    song = si.Song(Path("x"), "S", "C", 120, 4, [], secs, length=176)
    lay = editor.arrangement_layout(song, ["Intro", "Chorus", "Chorus", "Bridge"])
    assert [b["name"] for b in lay["blocks"]] == ["Count In", "Intro", "Chorus", "Chorus", "Bridge"]
    assert lay["blocks"][0]["count_in"] and lay["beats"] == 8 + 4 * 32
    assert [b["index"] for b in lay["blocks"][1:]] == [1, 3, 3, 4]      # source sections used
    assert lay["cuts"] == 2
    assert editor.arrangement_layout(song, []) == {"blocks": [], "cuts": 0, "beats": 0.0}


def test_arrangement_blocks_can_take_audio_from_one_section_and_lyrics_from_another():
    from bridgework import editor, arrange
    names = ["Intro", "Verse 1", "Chorus", "Verse 2", "Chorus"]
    secs = [si.Section("Count In", 0)] + [si.Section(n, 8 + 32 * i) for i, n in enumerate(names)] + [si.Section("", 168)]
    song = si.Song(Path("x"), "S", "C", 120, 4, [], secs, length=176)
    # Verse 1's slot plays Verse 2's audio (section 4) but keeps Verse 1's lyrics (section 2);
    # the second Chorus is copied to the front as an intro without lyrics
    seq = [{"name": "Intro", "audio": 5, "lyrics": -1}, {"name": "Verse 1", "audio": 4, "lyrics": 2}, "Chorus"]
    lay = editor.arrangement_layout(song, seq)
    assert [b["name"] for b in lay["blocks"]] == ["Count In", "Intro", "Verse 1", "Chorus"]
    assert [b["index"] for b in lay["blocks"][1:]] == [5, 4, 5]          # the audio sections used
    assert [b["lyrics"] for b in lay["blocks"][1:]] == [-1, 2, 5]       # none / Verse 1's / the Chorus's own
    pl, _ = arrange.place(song, seq)
    starts = {round(a, 6): i for i, (_, a, _) in enumerate(si.source_sections(song))}
    assert [si.lyric_section(p, starts) for p in pl[1:]] == [None, 2, 5]
    assert [p.name for p in pl[1:]] == ["Intro", "Verse 1", "Chorus"]
    clean = editor.clean_arrangements([{"name": "A", "sequence": [{"name": "Chorus", "audio": 5, "lyrics": -1, "x": 1},
                                                                   {"name": "Verse 1", "audio": True}, "Bridge"]}])
    assert clean[0]["sequence"] == [{"name": "Chorus", "audio": 5, "lyrics": -1}, "Verse 1", "Bridge"]


def test_replaced_audio_keeps_its_own_guide_and_no_lyrics_silences_vocals():
    from bridgework import arrange
    names = ["Intro", "Verse 1", "Chorus", "Verse 2", "Chorus"]
    secs = [si.Section("Count In", 0)] + [si.Section(n, 8 + 32 * i) for i, n in enumerate(names)] + [si.Section("", 168)]
    song = si.Song(Path("x"), "S", "C", 120, 4, [], secs, length=176)
    # Verse 1's slot plays Verse 2's audio (section 4)
    pl, _ = arrange.place(song, ["Intro", {"name": "Verse 1", "audio": 4, "lyrics": -1}, "Chorus"])
    v = pl[2]
    assert (v.src_start, v.guide) == (8 + 32 * 3, (8 + 32 * 1, 8 + 32 * 2))      # Verse 2's audio, Verse 1's Guide
    g = si.stem_regions("Guide", pl, 4)
    assert not any(8 + 32 * 3 - 4 <= r.src_start < 8 + 32 * 4 for r in g)         # Verse 2's Guide isn't used there
    assert g[0].src_end >= 8 + 32 * 2                                              # Verse 1's runs straight on from the Intro
    assert si.stem_regions("Click", pl, 4)[1].src_start == 8 + 32 * 3
    assert all(r.dst_start != v.dst_start for r in si.stem_regions("Lead Vocal", pl, 4))   # silent there
    pl2, _ = arrange.place(song, ["Intro", {"name": "Verse 1", "audio": 4, "guide": True}, "Chorus"])
    assert pl2[2].guide is None                                                    # overwritten: the audio's own Guide
    from bridgework import editor
    assert editor.clean_arrangements([{"name": "A", "sequence": [{"name": "V", "audio": 4, "guide": True}, {"name": "W", "guide": True}]}])[0]["sequence"] == \
        [{"name": "V", "audio": 4, "guide": True}, "W"]


def test_vocal_tracks_are_silent_where_a_block_says_so():
    """Verse 1 on Verse 2's audio: they'd sing Verse 2's words. Saved without a word about it, they play as they always did."""
    from bridgework import arrange, custom_tracks, editor
    names = ["Intro", "Verse 1", "Chorus", "Verse 2"]
    secs = [si.Section("Count In", 0)] + [si.Section(n, 8 + 32 * i) for i, n in enumerate(names)] + [si.Section("", 136)]
    song = si.Song(Path("x"), "S", "C", 120, 4, [], secs, length=144)
    block = {"name": "Verse 1", "audio": 4, "lyrics": 2}
    plays = lambda seq, stem: [r.dst_start for r in si.stem_regions(stem, arrange.place(song, seq)[0], 4)]
    off, on = ["Intro", dict(block, vocals=False), "Chorus"], ["Intro", block, "Chorus"]
    assert 40 in plays(on, "BGVs") and 40 not in plays(off, "BGVs") and plays(off, "Bass") == plays(on, "Bass")
    take = {"name": "Harmony", "role": "harmony", "skip": [], "takes": {}, "pickup": 0, "full": {"file": "a.wav", "start": 0, "end": 136}}
    at = lambda seq, role: [r.dst_start for _, r in custom_tracks.clip_regions(song, dict(take, role=role), arrange.place(song, seq)[0], {n: n for n in names})]
    assert at(on, "harmony") == at(off, "instrument") and set(at(on, "harmony")) - set(at(off, "harmony")) == {40}
    L = editor.arrangement_layout(song, off)
    assert L["blocks"][2]["no_vocals"] and not any(r["d0"] <= 40 < r["d1"] for r in L["regions"]["vocal"])
    assert editor.clean_arrangements([{"name": "A", "sequence": [off[1], {"name": "W", "vocals": False}]}])[0]["sequence"] == [off[1], {"name": "W", "vocals": False}]


def test_the_vocals_can_be_muted_on_a_block_with_its_own_audio():
    from bridgework import arrange, editor
    secs = [si.Section("Count In", 0), si.Section("Intro", 8), si.Section("Verse 1", 40), si.Section("Chorus", 72), si.Section("", 104)]
    song = si.Song(Path("x"), "S", "C", 120, 4, [], secs, length=112)
    plays = lambda stem, **x: [(r.dst_start, r.dst_end) for r in si.stem_regions(stem, arrange.place(song, ["Intro", {"name": "Verse 1", **x}, "Chorus"])[0], 4)]
    sings = lambda at, **x: any(a <= at < b for a, b in plays("BGVs", **x))
    assert sings(50) and not sings(50, vocals=False) and sings(20, vocals=False) and sings(80, vocals=False)
    assert plays("Bass", vocals=False) == plays("Bass")
    assert not sings(50, lyrics=-1, vocals=False) and sings(50, lyrics=2)
    L = editor.arrangement_layout(song, ["Intro", {"name": "Verse 1", "vocals": False}, "Chorus"])
    assert L["blocks"][2]["no_vocals"] and not L["blocks"][2]["no_lyrics"]


def test_a_block_can_play_only_its_first_bars():
    from bridgework import arrange, editor
    names = ["Intro", "Verse 1", "Chorus"]
    secs = [si.Section("Count In", 0)] + [si.Section(n, 8 + 32 * i) for i, n in enumerate(names)] + [si.Section("", 104)]
    song = si.Song(Path("x"), "S", "C", 120, 4, [], secs, length=112)
    pl, cuts = arrange.place(song, ["Intro", {"name": "Verse 1", "bars": 4}, "Chorus"])
    assert [(p.name, p.src_start, p.src_end, p.dst_start) for p in pl[1:]] == [
        ("Intro", 8, 40, 8), ("Verse 1", 40, 56, 40), ("Chorus", 72, 104, 56)]
    assert cuts == 1
    assert editor.clean_arrangements([{"name": "A", "sequence": [{"name": "V", "bars": 4}, {"name": "W", "bars": 0}]}])[0]["sequence"] == \
        [{"name": "V", "bars": 4}, "W"]


def _wav(path: Path, seconds: float = 1.0, rate: int = 8000):
    import wave
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(3); w.setframerate(rate)
        w.writeframes(b"\0\0\0" * int(seconds * rate))
    return path.read_bytes()


def test_custom_track_cores_follow_the_lyrics_and_skip_sections(tmp_path: Path):
    from bridgework import custom_tracks as ct
    names = ["Intro", "Verse 1", "Chorus", "Verse 2", "Chorus", "Intro"]
    secs = [si.Section("Count In", 0)] + [si.Section(n, 8 + 16 * i) for i, n in enumerate(names)] + [si.Section("", 104)]
    song = si.Song(tmp_path, "S", "Ab", 60, 4, [], secs, length=110)
    mapping = {"2": "VERSE 1", "3": "CHORUS", "4": "VERSE 2", "5": "CHORUS"}
    assert ct.cores(song, mapping) == [("Intro", [1, 6]), ("VERSE 1", [2]), ("CHORUS", [3, 5]), ("VERSE 2", [4])]

    take = _wav(tmp_path / "x.wav")
    rel = ct.save_take(tmp_path, "t1", "CHORUS", take)
    data = ct.save(tmp_path, {"tracks": [{"id": "t1", "name": " Harmony  high ", "key": "G", "pickup": 1,
                                          "skip": ["VERSE 1"], "aux": "nope",
                                          "takes": {"CHORUS": {"file": rel, "start": 39.5, "section": 3},
                                                    "VERSE 1": {"file": "../../evil.wav", "start": 0, "section": 2}}}]})
    t = data["tracks"][0]
    assert t["name"] == "Harmony high" and t["aux"] is None and t["pickup"] == 1.0
    assert list(t["takes"]) == ["CHORUS"]                                     # paths outside Custom/ are dropped
    # every Chorus plays the one take; the pickup is cut to what the take has (it starts at 39.5)
    got = [(r.src_start, r.src_end, r.dst_start) for _, r in ct.clip_regions(song, t, si.straight_through(song), mapping)]
    assert got == [(39.5, 56, 39.5), (39.5, 56, 71.5)]
    # an arrangement: Chorus right after the count-in, then again
    pl = [si.Placement("Count In", 0, 8, 0), si.Placement("Chorus", 40, 56, 8), si.Placement("Chorus", 72, 88, 24)]
    got = [(r.src_start, r.src_end, r.dst_start) for _, r in ct.clip_regions(song, t, pl, mapping)]
    assert got == [(39.5, 56, 7.5), (40, 56, 24)]             # no room for a pickup straight after the first

    # files no track uses are cleared out
    stray = ct.folder(tmp_path) / "t1" / "old.wav"
    _wav(stray)
    ct.save(tmp_path, data)
    assert not stray.exists() and (ct.folder(tmp_path) / rel).exists()
    with pytest.raises(ValueError):
        ct.save_take(tmp_path, "t1", "x", b"not a wav")


def test_custom_tracks_go_into_the_set_with_their_takes(tmp_path: Path, monkeypatch):
    from bridgework import custom_tracks as ct, lyric_text as lt
    monkeypatch.setattr(lt, "load", lambda song: None)
    secs = [si.Section("Intro", 0), si.Section("Chorus", 16), si.Section("", 32)]
    song = si.Song(tmp_path, "S", "Ab", 60, 4, [], secs, length=32)
    rel = ct.save_take(tmp_path, "t1", "Chorus", _wav(tmp_path / "x.wav", 4))
    ct.save(tmp_path, {"tracks": [
        {"id": "t1", "name": "Bass (house)", "key": "G", "aux": si.AUXES[0], "takes": {"Chorus": {"file": rel, "start": 15.0, "section": 1}}},
        {"id": "t2", "name": "Rehearsal only", "in_set": False}]})
    got = si.custom_tracks_for_set(song, si.straight_through(song))
    assert [t["name"] for t, _ in got] == ["Bass (house)"]
    (stem, path, region, transpose, audio_offset, warp), = got[0][1]
    assert path == "Bridgework/Custom/t1/Chorus.wav" and transpose == 1 and stem.frames == 32000 and warp is None
    assert audio_offset == -15.0 * 60 / song.bpm          # the take starts 15 beats into the song
    clip = si._audio_clip(stem, song, 0, region, transpose=transpose, location=si.FileLocation(path),
                          audio_offset=audio_offset)
    assert 'RelativePath Value="Bridgework/Custom/t1/Chorus.wav"' in clip and '<PitchCoarse Value="1" />' in clip
    assert '<WarpMarker Id="0" SecTime="-15" BeatTime="-16" />' in clip    # beat 0 is 15 s before the file starts


def test_complete_take_plays_every_repeat_as_played_and_quick_takes_patch_it(tmp_path: Path):
    from bridgework import custom_tracks as ct
    names = ["Verse 1", "Chorus", "Chorus"]
    secs = [si.Section(n, 16 * i) for i, n in enumerate(names)] + [si.Section("", 48)]
    song = si.Song(tmp_path, "S", "C", 60, 4, [], secs, length=48)
    mapping = {"0": "VERSE 1", "1": "CHORUS", "2": "CHORUS"}
    full = ct.save_take(tmp_path, "t1", "Complete", _wav(tmp_path / "a.wav"))
    quick = ct.save_take(tmp_path, "t1", "CHORUS", _wav(tmp_path / "b.wav"))
    t = ct.save(tmp_path, {"tracks": [{"id": "t1", "skip": ["VERSE 1"], "full": {"file": full, "start": -2, "end": 48}}]})["tracks"][0]
    got = [(tk["file"], r.src_start, r.dst_start) for tk, r in ct.clip_regions(song, t, si.straight_through(song), mapping)]
    assert got == [(full, 16, 16), (full, 32, 32)]            # each chorus as it was played; Verse 1 sat out
    t["takes"]["CHORUS"] = {"file": quick, "start": 14, "section": 1}
    got = [(tk["file"], r.src_start, r.dst_start) for tk, r in ct.clip_regions(song, t, si.straight_through(song), mapping)]
    assert got == [(quick, 16, 16), (quick, 16, 32)]          # a Quick take of the chorus wins
    assert ct.save(tmp_path, {"tracks": [t]})["tracks"][0]["full"]["file"] == full


# --- the app (Library, Song editor, Services, Settings) ---------------------------

def _app_library(tmp_path):
    root = tmp_path / "Tracks"
    lib = root / "Library"
    song = lib / "Center (Live)-Church Moments-Ab-66.00bpm"
    (song / "MultiTracks").mkdir(parents=True)
    (song / "MultiTrack.als").write_bytes(gzip.compress(b"<Ableton/>"))
    (song / "MultiTracks" / "Click.wav").write_bytes(b"RIFF" + b"\0" * 100)
    (lib / "Not a song").mkdir()
    return root, song


def test_app_library_entries(tmp_path):
    from bridgework import app
    root, song = _app_library(tmp_path)
    p = app.folder_parts(song.name)
    assert (p["title"], p["artist"], p["version"], p["key"], p["bpm"]) == ("Center", "Church Moments", "Live", "Ab", 66.0)
    assert app.folder_parts("Gratitude-Brandon Lake-B-72.00bpm")["version"] == ""

    lib = app.library_payload(root)
    assert [s["folder"] for s in lib["songs"]] == [song.name]          # folders without MultiTrack.als are skipped
    s = lib["songs"][0]
    assert s["files"]["stems"] == 1 and s["files"]["online"] == 0
    assert s["setup"] == {"state": "todo", "text": "Lyrics not started", "tab": "lyrics"}
    assert [a["label"] for a in s["arrangements"]] == [s["title"] + " [Complete Multitracks]"]

    tb = song / "Bridgework"
    tb.mkdir(exist_ok=True)                  # reading the library gave the song its id (Bridgework/library.json)
    (tb / "lyrics.json").write_text('{"text": {"blocks": [{"name": "V"}], "timing": {"blocks": {"V": {"offsets": [0]}}}}}')
    si.save_settings(song, {"arrangements": [{"name": "Short", "sequence": ["Intro"], "locked": True}]})
    for n in ("Center.als", "Center v3.als", "Center v2.als", "Center - Short v1.als", "Center - Shorter v1.als"):
        (tb / n).write_bytes(b"x")
    assert app.newest_build(song, "Center").name == "Center v3.als"
    s = app.song_entry(song)
    assert s["setup"]["state"] == "done"
    assert [(a["label"], a["locked"], a["build"]) for a in s["arrangements"]] == \
        [("Center [Complete Multitracks]", True, "Center v3.als"), ("Center [Short]", True, "Center - Short v1.als")]


def test_app_library_folders(tmp_path):
    from bridgework import app, cli, editor
    root, song = _app_library(tmp_path)
    lib = root / "Library"
    sub = app.make_folder(lib, "", "Sunday")
    inner = app.make_folder(lib, "Sunday", "Fast")
    with pytest.raises(ValueError):
        app.make_folder(lib, "", "Sunday")
    with pytest.raises(ValueError):
        app.make_folder(lib, "", "a/b")
    assert app.move_songs(lib, [song.name], inner) == {song.name: "Sunday/Fast/" + song.name}
    payload = app.library_payload(root)
    s = payload["songs"][0]
    assert s["folder"] == "Sunday/Fast/" + song.name and s["group"] == "Sunday/Fast"
    assert [f["path"] for f in payload["folders"]] == ["Not a song", "Sunday", "Sunday/Fast"]   # any folder without a MultiTrack.als organizes
    # a service build still finds the song and the template, however deep the folder
    assert cli.find_song_folder(lib, "Center").name == song.name
    assert editor.template_for(lib / s["folder"]) == lib.parent / "Config" / "Template" / "Template.als"
    (lib.parent / "Template").mkdir()                 # an older Tracks folder keeps working until it's migrated
    assert editor.template_for(lib / s["folder"]) == lib.parent / "Template" / "Template.als"
    # renaming a folder moves what's inside; a folder can't go inside itself
    assert app.rename_folder(lib, "Sunday", "Weekend") == {"Sunday": "Weekend"}
    assert app.library_payload(root)["songs"][0]["folder"] == "Weekend/Fast/" + song.name
    with pytest.raises(ValueError):
        app.move_songs(lib, ["Weekend"], "Weekend/Fast")
    assert app.move_songs(lib, ["Weekend/Fast/" + song.name], "") == {"Weekend/Fast/" + song.name: song.name}


def test_app_server_routes_songs_to_the_editor(tmp_path, monkeypatch):
    import json
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer
    from bridgework import app
    root, song = _app_library(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))

    def fake(folder, als_name="MultiTrack.als"):
        secs = [si.Section("Intro", 0), si.Section("Verse 1", 16), si.Section("", 48)]
        return si.Song(Path(folder), "Center", "Ab", 66.0, 4, [si.Stem("Click", "Click.wav")], secs, length=48)
    monkeypatch.setattr(si, "read_multitracks", fake)
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler({"root": root}))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    q = urllib.request.quote(song.name)

    def call(path, body=None):
        req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
    try:
        code, page = call(f"/song/{q}/?embed=1")
        assert code == 200 and b'fetch("api/song")' in page                # the editor, with relative requests
        code, data = call(f"/song/{q}/api/song")
        assert code == 200 and json.loads(data)["title"] == "Center"
        assert call("/song/..%2F..%2Fetc/api/song")[0] == 404                # only songs in the library
        code, data = call("/api/library/duplicate", {"folder": song.name, "default": True})
        assert json.loads(data)["created"] == "Original"
        assert si.load_settings(song)["arrangements"][0]["sequence"] == ["Intro", "Verse 1"]
        code, data = call("/api/library/lock", {"folder": song.name, "name": "Original", "locked": True})
        assert code == 200 and si.load_settings(song)["arrangements"][0]["locked"] is True
        assert call("/api/library/lock", {"folder": song.name, "name": song.name, "locked": False})[0] == 400
        code, data = call("/api/app/settings", {"gap": 2, "propresenter_library": "/Users/x/ProPresenter"})
        got = json.loads(data)
        assert got["gap"] == 2 and got["propresenter_library"] == "file:///Users/x/ProPresenter"
    finally:
        server.shutdown()


def test_app_download_progress_follows_the_files(tmp_path, monkeypatch):
    from types import SimpleNamespace as NS
    from bridgework import app
    assert app.is_online_only(NS(st_size=10, st_blocks=0, st_flags=0))
    assert app.is_online_only(NS(st_size=10, st_blocks=8, st_flags=app.SF_DATALESS))
    assert not app.is_online_only(NS(st_size=10, st_blocks=8, st_flags=0))

    clock = [1000.0]
    monkeypatch.setattr(app.time, "time", lambda: clock[0])
    files = {"files": 4, "online": 3, "bytes": 400, "online_bytes": 300}
    assert app.download_state("Song", files) is None                    # first look: nothing moving yet
    files = dict(files, online=2, online_bytes=200)                      # Drive brought one more file down
    d = app.download_state("Song", files)
    assert (d["done_files"], d["done_bytes"], d["total_bytes"]) == (2, 200, 400)
    clock[0] += app.ACTIVE_FOR + 1
    assert app.download_state("Song", files) is None                    # nothing new for a while: stalled
    files = dict(files, online=0, online_bytes=0)
    assert app.download_state("Song", files) is None                    # all here


# --- several Macs on the shared drive -------------------------------------------------

def test_safe_write_replaces_in_one_step(tmp_path):
    from bridgework import shared
    p = tmp_path / "a" / "song.json"
    shared.write_json(p, {"x": 1})
    shared.write_json(p, {"x": 2})
    assert json_load(p) == {"format": shared.FORMAT, "x": 2}
    assert [f.name for f in p.parent.iterdir()] == ["song.json"]        # no temporary files left behind
    xml = "<Ableton>" + "x" * 1000 + "</Ableton>"
    als.write_als(tmp_path / "s.als", xml)
    assert als.read_als(tmp_path / "s.als") == xml


def json_load(p):
    import json
    return json.loads(Path(p).read_text())


def test_editing_lock_hold_refresh_stale_and_take_over(tmp_path, monkeypatch):
    from bridgework import shared
    clock = [1000.0]
    monkeypatch.setattr(shared.time, "time", lambda: clock[0])
    monkeypatch.setattr(shared, "same_mac", lambda lock: False)      # as if on two Macs
    a, b = shared.Locks(tmp_path), shared.Locks(tmp_path)           # two Macs
    assert a.acquire("A")["ok"] and a.current()["session"] == "A"
    got = b.acquire("B")
    assert not got["ok"] and got["lock"]["session"] == "A" and b.other("B") and not b.other("A")
    clock[0] += shared.STALE - 5
    assert a.refresh("A")["ok"]                                        # A is still there
    clock[0] += shared.STALE - 5
    assert not b.acquire("B")["ok"]
    clock[0] += shared.STALE + 1                                       # A's Mac went to sleep
    assert b.current() is None and b.acquire("B")["ok"]
    got = a.refresh("A")
    assert not got["ok"] and got["lock"]["session"] == "B"             # A sees B has it now
    got = a.acquire("A", force=True)                                   # take over
    assert got["ok"] and got["took_over"]["session"] == "B"
    b.release("B")                                                     # not B's any more: left alone
    assert a.current()["session"] == "A"
    a.release("A")
    assert a.current() is None and not (tmp_path / shared.LOCK_FILE).exists()
    assert "on " in shared.holder(got["lock"]) and "since" in shared.holder(got["lock"])


def test_song_editor_refuses_saves_from_others_and_over_newer_files(tmp_path, monkeypatch):
    from bridgework import shared as _sh
    monkeypatch.setattr(_sh, "same_mac", lambda lock: False)   # as if on two Macs
    import json
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer
    from bridgework import app, shared
    root, song = _app_library(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))

    def fake(folder, als_name="MultiTrack.als"):
        secs = [si.Section("Intro", 0), si.Section("Verse 1", 16), si.Section("", 48)]
        return si.Song(Path(folder), "Center", "Ab", 66.0, 4, [si.Stem("Click", "Click.wav")], secs, length=48)
    monkeypatch.setattr(si, "read_multitracks", fake)
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler({"root": root}))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}/song/{urllib.request.quote(song.name)}/"

    def call(sid, path, body=None, revs=None):
        h = {"Content-Type": "application/json", "X-Editor-Session": sid}
        if revs is not None:
            h["X-Revs"] = json.dumps(revs)
        req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(), headers=h)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read() or b"null"), r.headers.get("X-Revs")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null"), None
    settings = {"routes": {}, "reference": {}}
    try:
        assert call("A", "api/song")[0] == 200
        assert call("A", "api/lock", {})[1]["ok"]
        code, j, _ = call("B", "api/lock", {})
        assert code == 200 and not j["ok"] and "since" in j["holder"]     # B gets a read-only view
        code, j, _ = call("B", "api/song")
        assert code == 200 and j["editing"]
        assert call("B", "api/settings", settings)[0] == 423               # B can't change anything
        assert call("B", "api/arrangement/layout", {"sequence": ["Intro"]})[0] == 200   # looking is fine
        code, _, revs = call("A", "api/settings", settings)
        assert code == 200 and json.loads(revs)["settings"]                # A saves; its page learns the revision
        assert call("A", "api/settings", dict(settings, routes={"Click": None}))[0] == 200   # again: still fine
        call("A", "api/settings", dict(settings, click_unit="quarter"))
        cur = si.load_settings(song)
        if "click_unit" not in cur:       # (the page's save doesn't carry it: put one in as the click picker did)
            shared.write_json(song / si.OUTPUT_FOLDER / si.SETTINGS, dict(cur, click_unit="quarter"))
            call("A", "api/song")
        code, _, revs = call("A", "api/click-unit", {"unit": ""})       # unlisted write: its own window isn't "another Mac"
        assert code == 200, code
        code, j, _ = call("A", "api/settings", dict(settings, routes={"Click": None}))
        assert code == 200, j
        assert not call("A", "api/lock", {})[1].get("changed")

        # someone else's save reaches this Mac (a lock that synced too late): A's save is refused
        cur = si.load_settings(song)
        shared.write_json(song / si.OUTPUT_FOLDER / si.SETTINGS, dict(cur, arrangements=[{"name": "Jess", "sequence": ["Intro"]}]))
        code, j, _ = call("A", "api/settings", settings)
        assert code == 409 and j["conflict"] == "settings" and "Reload" in j["error"]
        assert si.load_settings(song)["arrangements"][0]["name"] == "Jess"        # their work is kept
        assert call("A", "api/custom", {"custom": {"tracks": []}})[0] == 200      # other files are unaffected
        assert call("A", "api/song")[0] == 200                                    # reloading takes their version
        assert call("A", "api/settings", dict(settings, routes={"Click": None}))[0] == 200

        # after the app restarts, the page's own record of what it loaded is used
        app_editors_reset = app.make_handler({"root": root})               # (a fresh server has no memory)
        server2 = ThreadingHTTPServer(("127.0.0.1", 0), app_editors_reset)
        threading.Thread(target=server2.serve_forever, daemon=True).start()
        base2 = f"http://127.0.0.1:{server2.server_address[1]}/song/{urllib.request.quote(song.name)}/"
        old = {"settings": "000000000000", "lyrics": "", "custom": ""}
        req = urllib.request.Request(base2 + "api/settings", data=json.dumps(settings).encode(),
                                     headers={"Content-Type": "application/json", "X-Editor-Session": "A",
                                              "X-Revs": json.dumps(old)})
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req)
        assert e.value.code == 409
        server2.shutdown()

        # B can't just take over while A is there: it asks, and A hands the song over
        assert call("B", "api/lock", {"force": True})[0] == 409
        assert call("B", "api/lock", {"ask": True})[1]["ok"]
        req = call("A", "api/lock", {"check": True})[1]["request"]
        assert req["session"] == "B"
        assert call("A", "api/lock", {"handover": "B"})[1]["ok"]
        j = call("B", "api/lock", {"check": True})[1]
        assert j["ok"] and j["handed_revs"]                 # B waits for these files before loading
        assert call("A", "api/lock", {"refresh": True})[1]["ok"] is False
        assert call("A", "api/settings", settings)[0] == 423
        assert call("B", "api/lock", {"refresh": True})[1]["ok"]
        call("B", "api/lock/release", {})
        assert shared.Locks(song / si.OUTPUT_FOLDER).current() is None
    finally:
        server.shutdown()


def test_library_changes_wait_for_someone_editing_on_another_mac(tmp_path, monkeypatch):
    from bridgework import app, shared
    root, song = _app_library(tmp_path)
    lib = root / "Library"
    other = dict(shared.whoami("Jess"), mac_id="another-mac", session="x", app="another-mac", since=shared.time.time(),
                 beat=shared.time.time(), what="")
    shared.write_json(song / si.OUTPUT_FOLDER / shared.LOCK_FILE, other)
    (lib / "Weekend").mkdir()
    with pytest.raises(shared.Busy) as e:
        app.move_songs(lib, [song.name], "Weekend")
    assert "Jess" in str(e.value)
    assert app.song_entry(song, lib)["editing"].startswith("Jess")
    with pytest.raises(shared.Busy):
        app.check_not_editing([song])
    mine = dict(other, app=shared.APP_ID)                               # this app's own editor window: fine
    shared.write_json(song / si.OUTPUT_FOLDER / shared.LOCK_FILE, mine)
    app.check_not_editing([song])
    assert app.song_entry(song, lib)["editing"] is None


def test_planning_center_folders():
    import io
    import json as _json
    from bridgework import planning_center as pc
    pages = {
        "/folders": {"data": [
            {"type": "Folder", "id": "f1", "attributes": {"name": "Campus"}},
            {"type": "Folder", "id": "f2", "attributes": {"name": "Weekend"},
             "relationships": {"parent": {"data": {"type": "Folder", "id": "f1"}}}}], "links": {}},
        "/service_types": {"data": [
            {"type": "ServiceType", "id": "10", "attributes": {"name": "Weekend"},
             "relationships": {"parent": {"data": {"type": "Folder", "id": "f2"}}}},
            {"type": "ServiceType", "id": "11", "attributes": {"name": "Students"}}], "links": {}},
    }

    def opener(req):
        path = req.full_url.split("/services/v2")[1].split("?")[0]
        return io.BytesIO(_json.dumps(pages[path]).encode())

    client = pc.Client(oauth={"access_token": "T", "expires_at": 4e9}, opener=opener)
    paths = pc.folder_paths(pc.folders(client))
    assert paths == {"f1": "Campus", "f2": "Campus / Weekend"}
    types = pc.service_types(client)
    assert [(t.name, paths.get(t.folder_id, "")) for t in types] == [("Weekend", "Campus / Weekend"), ("Students", "")]


def test_preview_segments():
    from types import SimpleNamespace as NS
    from bridgework.app import preview_segments
    rows = [{"kind": "media", "song": False, "title": "Countdown"},
            {"kind": "song", "song": True, "title": "Center"},
            {"kind": "header", "song": False, "title": "Message"},
            {"kind": "item", "song": False, "title": "Sermon"},
            {"kind": "song", "song": True, "title": "Response"}]
    def placed(start, end, bpm):
        return NS(start=start, end=end, audio_end=end + 2, transpose=-1, bpm=bpm, end_bpm=bpm, pulse=1.0, song=NS(bpm=bpm, numerator=4, set_path=""),
                  seconds=lambda a, b: (b - a) * 60 / bpm, placements=[NS(name="Chorus", dst_start=0, dst_end=8), NS(name="Chorus", dst_start=8, dst_end=16)])
    center, response = placed(20, 120, 60), placed(148, 248, 75)
    item = lambda a, b: NS(song=None, start=a, end=b)
    layout = NS(songs=[center, response],
                segments=[item(0, 16), NS(song=center, start=20, end=120), item(128, 144), NS(song=response, start=148, end=248)],
                items=[(0, 1, "Countdown"), (20, 2, "Center"), (128, 3, "Sermon"), (148, 4, "Response")],
                locators=[(0, "Countdown [nosong]"), (20, "Center"), (128, "Sermon [nosong]"), (148, "Response")],
                pauses=[16, 124, 144, 252])
    segs = preview_segments(rows, layout)
    assert [s["row"] for s in segs] == [0, 1, 3, 4]
    assert [s["kind"] for s in segs] == ["item", "song", "item", "song"]
    assert segs[1]["start"] == 6 and segs[1]["end"] == 31            # bars from 1
    assert [s["stop"] for s in segs] == [5, 32, 37, 64]
    assert rows[1]["seconds"] == 100 and rows[4]["seconds"] == 80
    assert [(x["key"], x["start"]) for x in segs[1]["sections"]] == [("Chorus#1", 6), ("Chorus#2", 8)]


def test_service_state_overrides():
    from bridgework import planning_center as pc
    from bridgework.app import apply_state
    raw = [pc.Item("1", 1, "song", "Center", arrangement="Gateway", sequence=["V1"], key="G", bpm=66),
           pc.Item("2", 2, "song", "Who Else", arrangement="Default", sequence=["V1", "C"], key="E"),
           pc.Item("3", 3, "header", "Message"),
           pc.Item("4", 4, "song", "Stories", key="C")]
    state = {"songs": {"1": {"key": "A", "bpm": 70, "arrangement": {"name": "Short", "sequence": ["C"]}}},
             "transitions": {"1|2": {"gap": 2.5, "stop": True}, "2|4": {"gap": 4}}}
    items = apply_state(raw, state)
    assert (items[0].key, items[0].bpm, items[0].arrangement, items[0].sequence) == ("A", 70.0, "Short", ["C"])
    assert (items[1].key, items[1].bpm, items[1].sequence) == ("E", None, ["V1", "C"])
    assert items[1].stop_before and not items[3].stop_before
    assert [i.gap_before for i in items] == [None, 2.5, None, 4.0]     # a header between songs still counts as their transition


def test_tracks_folder_layout(tmp_path):
    import json
    from bridgework import layout
    root = tmp_path / "Tracks"
    (root / "Library").mkdir(parents=True)
    (root / "Template").mkdir()
    (root / "Template" / "Template.als").write_text("t")
    (root / "Samples").mkdir()
    sv = root / "Services"
    sv.mkdir()
    (sv / "2026-01-04 Sunday - Hope v1.als").write_text("old")
    (sv / "2026-01-04 Sunday - Hope v1.proplaylist").write_text("old")
    (sv / "2026-01-04 Sunday - Hope v1 ProPresenter").mkdir()
    (sv / "Sunday" / "2026-11-22 Sunday - New").mkdir(parents=True)
    (sv / "Sunday" / "2026-11-22 Sunday - New" / "service.json").write_text("{}")
    (sv / ".building x.json").write_text("{}")
    assert layout.template_als(root) == root / "Template" / "Template.als"       # not migrated yet
    plan = layout.migration_plan(root)
    assert sorted(b.relative_to(root).as_posix() for _, b in plan) == [
        "Config/Samples", "Config/Template", "Services/Old/2026-01-04 Sunday - Hope v1 ProPresenter",
        "Services/Old/2026-01-04 Sunday - Hope v1.als", "Services/Old/2026-01-04 Sunday - Hope v1.proplaylist"]
    assert layout.migrate(root, dry_run=True) == plan and (root / "Template").exists()
    layout.migrate(root, defaults={"gap": 2})
    assert layout.template_als(root) == root / "Config" / "Template" / "Template.als"
    assert (root / "Config" / "Template" / "Template.als").read_text() == "t"
    assert (sv / "Old" / "2026-01-04 Sunday - Hope v1.als").read_text() == "old"
    assert (sv / "Sunday" / "2026-11-22 Sunday - New" / "service.json").exists()    # new-style services stay
    assert (sv / ".building x.json").exists()
    assert layout.read_settings(root) == {"gap": 2}
    assert layout.migrate(root) == []                                                # nothing left to move
    # a service is found by its plan id, whatever the folder is called now
    folder = layout.service_folder(root, "Sunday", "777", "2026-11-29", "Joy")
    assert folder == sv / "Sunday" / "2026-11-29 Sunday - Joy"
    folder.mkdir(parents=True)
    (folder / "service.json").write_text(json.dumps({"plan": {"id": "777"}}))
    assert layout.service_folder(root, "Sunday", "777", "2026-11-29", "Renamed") == folder
    assert layout.set_file(folder, "Sunday", "2026-11-29", ".als").name == "Sunday 2026-11-29.als"
    # snapshots keep what a build is about to replace, and the log says so
    (folder / "Sunday 2026-11-29.als").write_text("v1")
    kept = layout.snapshot(folder, [folder / "Sunday 2026-11-29.als", folder / "missing.proplaylist"])
    assert [f.name for f in kept.iterdir()] == ["Sunday 2026-11-29.als"] and kept.parent.name == "History"
    layout.log(folder, "built it", who="Alex")
    assert json.loads((folder / "history.jsonl").read_text())["what"] == "built it"


def test_build_service_writes_into_the_service_folder(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace as NS
    from bridgework import app, cli, planning_center as pc
    root, _ = _app_library(tmp_path)
    (root / "Config" / "Template").mkdir(parents=True)
    (root / "Config" / "Template" / "Template.als").write_text("t")
    plan = NS(id="55", title="Hope", dates="Nov 22", sort_date="2026-11-22T09:00:00")
    monkeypatch.setattr(pc, "Client", lambda *a, **k: object())
    monkeypatch.setattr(pc, "plan_info", lambda c, st, p: ("Sunday", plan))
    monkeypatch.setattr(pc, "plan_items", lambda c, st, p: [pc.Item("1", 1, "song", "Center", key="G")])
    seen = {}

    def fake(items, library, template, services, name, **kw):
        seen.update(template=template, **kw)
        kw["finish"]("", kw["out"], [])              # as the real one does, just before it writes
        kw["out"].write_text("set")
        return kw["out"]
    monkeypatch.setattr(cli, "build_service", fake)
    r1 = app.build_service(root, "1", "55", 1.0, "Default")
    folder = root / "Services" / "Sunday" / "2026-11-22 Sunday - Hope"
    assert r1["file"] == "Sunday 2026-11-22.als" and (folder / "Sunday 2026-11-22.als").read_text() == "set"
    assert seen["template"] == root / "Config" / "Template" / "Template.als"
    assert seen["pro_dir"] == folder / "ProPresenter"
    assert not (folder / "History").exists()                       # nothing was there to keep
    app.build_service(root, "1", "55", 1.0, "Default")
    assert len(list((folder / "History").iterdir())) == 1          # the first build was kept
    assert len((folder / "history.jsonl").read_text().splitlines()) == 2
    assert not any(p.suffix == ".als" for p in (root / "Services").iterdir() if p.is_file())
    saved = json.loads((folder / "service.json").read_text())           # the plan the set was built from
    assert saved["plan"]["id"] == "55" and [i["title"] for i in saved["plan_items"]] == ["Center"]
    assert seen["lyrics_version"] == "Default"
    saved["lyrics"] = "2 Line"                                          # the service's Lyrics panel picks 2 Line
    (folder / "service.json").write_text(json.dumps(saved))
    app.build_service(root, "1", "55", 1.0, "Default")
    assert seen["lyrics_version"] == "2 Line"


def test_planning_center_refresh_review():
    from bridgework import planning_center as pc, refresh
    I = pc.Item
    base = [I("1", 1, "song", "Center", 300, arrangement="Gateway", sequence=["V1", "C"], key="G"),
            I("2", 2, "header", "Message", 600),
            I("3", 3, "song", "Who Else", 280, arrangement="Default", sequence=["V1"], key="E"),
            I("4", 4, "item", "Offering", 120)]
    live = [I("1", 1, "song", "Center", 300, arrangement="Gateway", sequence=["V1", "C"], key="A"),
            I("5", 2, "song", "Gratitude", 250, key="B"),
            I("3", 3, "song", "Who Else", 280, arrangement="Short", sequence=["C"], key="E"),
            I("2", 4, "header", "Message", 900)]
    ch = refresh.diff(base, live)
    assert [c["id"] for c in ch] == ["key:1", "added:5", "removed:4", "arrangement:3", "length:2", "order"]
    assert (ch[0]["from"], ch[0]["to"]) == ("G", "A") and ch[1]["after"] == "Center"
    assert refresh.diff(base, base) == []
    assert refresh.from_snapshot(refresh.to_snapshot(base))[0].sequence == ["V1", "C"]
    # nothing ticked changes nothing
    assert [(i.title, i.key) for i in refresh.apply(base, live, [])] == [(i.title, i.key) for i in base]
    # only the ticked changes are taken
    got = refresh.apply(base, live, ["key:1", "added:5", "removed:4"])
    assert [(i.title, i.key, i.position) for i in got] == [("Center", "A", 1), ("Gratitude", "B", 2),
                                                           ("Message", "", 3), ("Who Else", "E", 4)]
    assert got[3].arrangement == "Default"                      # the arrangement change wasn't ticked
    got = refresh.apply(base, live, [c["id"] for c in ch])
    assert [i.title for i in got] == ["Center", "Gratitude", "Who Else", "Message"]
    assert got[2].sequence == ["C"] and got[3].length == 900
    # a key change says what it does to the set
    from bridgework import app
    eff = app.review_effects(Path("/nonexistent"), [c for c in ch if c["kind"] == "key"], base, {"songs": {}})
    assert eff[0]["effect"] == ""                                # no library here, first song: nothing to say
    base[2].key = "G"
    c3 = [{"id": "key:3", "kind": "key", "item": "3", "title": "Who Else", "song": True, "from": "G", "to": "B"}]
    base2 = [base[0], base[2]]
    assert "key-change pad" in app.review_effects(Path("/nonexistent"), c3, base2, {"songs": {}})[0]["effect"]
    c3[0]["to"] = "G"
    assert "same-key" not in app.review_effects(Path("/nonexistent"), c3, base2, {"songs": {}})[0]["effect"]


def test_saved_service_opens_without_planning_center(tmp_path, monkeypatch):
    import json
    from bridgework import app, planning_center as pc, refresh
    root, song = _app_library(tmp_path)
    d = root / "Services" / "Sunday" / "2026-11-22 Sunday - Hope"
    d.mkdir(parents=True)
    items = [pc.Item("1", 1, "song", "Center", 300, arrangement="Gateway", sequence=["V1"], key="G"),
             pc.Item("2", 2, "song", "Who Else", 280, key="E")]
    (d / "service.json").write_text(json.dumps({
        "plan": {"id": "55", "service_type_id": "9", "service_type": "Sunday", "title": "Hope",
                 "dates": "Nov 21-22", "date": "2026-11-22"},
        "plan_items": refresh.to_snapshot(items), "songs": {"2": {"key": "F"}},
        "saved_at": "2026-11-21T22:00:00", "saved_by": "Alex"}))
    (d / "history.jsonl").write_text(json.dumps({"at": "2026-11-21T22:00:00", "who": "Alex", "what": "built it"}) + "\n")

    def asked(*a, **k):
        raise AssertionError("Planning Center was asked")
    monkeypatch.setattr(pc, "Client", asked)
    (x,) = app.saved_services(root)
    assert (x["plan_id"], x["service_type_id"], x["dates"], x["songs"], x["saved_by"]) == ("55", "9", "Nov 21–22", 2, "Alex")
    assert [(s["title"], s["key"], s["in_library"]) for s in x["song_list"]] == [("Center", "G", True), ("Who Else", "F", False)]
    assert x["history"][0]["what"] == "built it" and x["built"] is None
    p = app.plan_payload(root, "9", "55")                          # opens from the Drive, no Planning Center
    assert [r["title"] for r in p["items"]] == ["Center", "Who Else"] and p["plan"]["dates"] == "Nov 21–22"
    assert p["review"] == {"changes": [], "saved_plan": True, "live": False, "checked": None}
    assert p["folder"] == "Sunday/2026-11-22 Sunday - Hope" and p["items"][1]["key"] == "F"


def test_saved_service_counts_items_typed_as_songs(tmp_path):
    """An item Planning Center doesn't tag as a song counts as one once the service attaches a Library song
    to it, or types it as a Song (then it's not ready until it's linked)."""
    import json
    from bridgework import app, planning_center as pc, refresh
    root, song = _app_library(tmp_path)
    d = root / "Services" / "Sunday" / "2026-11-22 Sunday - Hope"
    d.mkdir(parents=True)
    items = [pc.Item("1", 1, "song", "Center", 300, key="G"),
             pc.Item("2", 2, "item", "Custom Song", 240),
             pc.Item("3", 3, "item", "Another One", 200),
             pc.Item("4", 4, "item", "Welcome", 60)]
    state = {"plan": {"id": "55", "service_type_id": "9", "service_type": "Sunday", "title": "Hope",
                      "dates": "Nov 21-22", "date": "2026-11-22"},
             "plan_items": refresh.to_snapshot(items), "item_types": {"3": "song"}}
    (d / "service.json").write_text(json.dumps(state))
    (x,) = app.saved_services(root)
    assert x["songs"] == 2 and [(s["title"], s["in_library"], s.get("unlinked", False)) for s in x["song_list"]] == \
        [("Center", True, False), ("Another One", False, True)]
    state["attached"] = {"2": song.name}
    (d / "service.json").write_text(json.dumps(state))
    (x,) = app.saved_services(root)
    assert x["songs"] == 3 and sum(s["in_library"] for s in x["song_list"]) == 2


def test_create_service_from_planning_center(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace as NS
    from bridgework import app, planning_center as pc
    root, _ = _app_library(tmp_path)
    plan = NS(id="77", title="Hope", dates="Dec 5-6", sort_date="2026-12-06T09:00:00")
    monkeypatch.setattr(pc, "Client", lambda *a, **k: object())
    monkeypatch.setattr(pc, "plan_info", lambda c, st, p: ("Sunday", plan))
    monkeypatch.setattr(pc, "plan_items", lambda c, st, p: [pc.Item("1", 1, "song", "Center", key="G")])
    r = app.create_service(root, "9", "77")
    assert r == {"created": True, "folder": "Sunday/2026-12-06 Sunday - Hope", "name": "Dec 5–6"}
    saved = json.loads((root / "Services" / r["folder"] / "service.json").read_text())
    assert saved["plan"]["id"] == "77" and [i["title"] for i in saved["plan_items"]] == ["Center"]
    assert [x["plan_id"] for x in app.saved_services(root)] == ["77"]      # shows in the Library right away
    monkeypatch.setattr(pc, "Client", lambda *a, **k: (_ for _ in ()).throw(AssertionError("asked again")))
    assert app.create_service(root, "9", "77")["created"] is False          # already saved: Planning Center isn't asked


def test_short_dates_and_service_order(tmp_path, monkeypatch):
    import json
    from bridgework import app, planning_center as pc
    sd = pc.short_dates
    assert sd("November 21 & 22, 2026") == "Nov 21–22"
    assert sd("Nov 21–22") == "Nov 21–22" and sd("Sat Nov 21") == "Nov 21" and sd("Wed Nov 25, 2026") == "Nov 25"
    assert sd("November 21, 22 and 23, 2026") == "Nov 21–23"
    assert sd("December 5 & 19, 2026") == "Dec 5, 19"
    assert sd("November 30 & December 1, 2026") == "Nov 30–Dec 1"
    assert sd("", "2026-12-24T09:00:00") == "Dec 24" and sd("Christmas", "") == "Christmas"
    root, _ = _app_library(tmp_path)
    today = __import__("time").strftime("%Y-%m-%d")
    y = int(today[:4])
    for pid, date in [("a", f"{y + 1}-03-01"), ("b", f"{y - 1}-01-02"), ("c", f"{y - 1}-01-05"), ("d", f"{y + 1}-01-10"), ("e", today)]:
        d = root / "Services" / "Weekend" / date
        d.mkdir(parents=True)
        (d / "service.json").write_text(json.dumps({"plan": {"id": pid, "service_type": "Weekend", "dates": "November 21 & 22, 2026", "date": date}}))
    # nearest first (today, then later), then the past with the most recent first
    assert [x["plan_id"] for x in app.saved_services(root)] == ["e", "d", "a", "c", "b"]
    assert app.saved_services(root)[0]["dates"] == "Nov 21–22"


def test_a_slide_that_would_flash_before_a_shortened_section_ends_is_left_out():
    from bridgework import song_import as si, lyric_text as lt
    # a full Chorus (8 bars), then a half-length one straight into the Bridge
    secs = [si.Section("Count Off", 0), si.Section("Chorus", 8), si.Section("Chorus", 40), si.Section("Bridge", 56),
            si.Section("", 72)]
    song = si.Song(Path("x"), "S", "C", 70, 4, [], secs, length=72)
    c = lt.Block("CHORUS", list("efgh"), {"Default": list("efgh"), "2 Line": ["e\nf", "g\nh"]})
    b = lt.Block("BRIDGE", ["x"], {"Default": ["x"], "2 Line": ["x"]})

    def got(g, bridge_pickup):
        text = lt.LyricText("t", [c, b], {"1": "CHORUS", "2": "CHORUS", "3": "BRIDGE"}, True,
                            {"blocks": {"CHORUS": {"offsets": [0, 8, g, 24], "section": "1"},
                                        "BRIDGE": {"offsets": [bridge_pickup], "section": "3"}}})
        return [(s.time, s.text) for s in lt.steps(song, text, si.straight_through(song), "Default")]

    # g half a beat before the Bridge: left out in the half Chorus, kept in the full one
    assert got(15.5, 0) == [(0, ""), (8, "e"), (16, "f"), (23.5, "g"), (32, "h"), (40, "e"), (48, "f"),
                            (56, "x"), (72, "")]
    # at 70 bpm the minimum is 1.4 beats: a quarter note (Center's case) is left out, half a bar is kept
    assert (55, "g") not in got(15, 0)
    assert (54, "g") in got(14, 0)
    # the Bridge's pickup comes before g would have: g is left out, the pickup fires
    assert got(15.5, -1)[6:8] == [(48, "f"), (55, "x")]


def test_gap_after_an_item_is_chosen_by_hand():
    from bridgework import service
    from bridgework import song_import as si
    import bridgework.service as svc

    def fake_song(folder):
        secs = [si.Section("Count Off", 0), si.Section("Verse 1", 8), si.Section("", 40)]
        return si.Song(Path(folder), str(folder), "C", 70.0, 4, [], secs, length=40)
    real = svc.si.read_multitracks
    svc.si.read_multitracks = fake_song
    try:
        P = service.PlanItem
        base = service.lay_out([P("item", "Video"), P("song", "A")], lambda t: t)
        wide = service.lay_out([P("item", "Video", gap_after=30), P("song", "A")], lambda t: t)
        tight = service.lay_out([P("item", "Video", gap_after=0), P("song", "A")], lambda t: t)
    finally:
        svc.si.read_multitracks = real
    a = lambda lay: lay.locators[1][0]
    assert a(wide) - a(base) == 29 * service.BAR and a(base) - a(tight) == service.BAR


def test_pasted_songselect_text_links_itself():
    from bridgework import song_import as si, lyric_text as lt
    names = ["Intro", "Verse 1", "Chorus", "Verse 2", "Chorus", "Refrain", "Bridge", "Tag", "Ending"]
    secs = [si.Section("Count Off", 0)] + [si.Section(n, 8 + 32 * i) for i, n in enumerate(names)]
    song = si.Song(Path("x"), "S", "C", 70, 4, [], secs, length=8 + 32 * len(names))
    text = ("My Song\n\nVerse 1\na\nb\n\nChorus 1\nc\nd\nChorus x2\n\nVerse 2\ne\nf\n\nBridge\ng\n\n"
            "Ending\nh\n\nCCLI Song # 1\nAn Author\n(c) 2020 Pub\n")
    blocks = lt.parse_lyrics(text)
    # the title line and the footer are gone; "Chorus x2" is a heading, not a lyric line
    assert [(b.name, b.lines) for b in blocks] == [("VERSE 1", ["a", "b"]), ("CHORUS 1", ["c", "d"]),
                                                    ("VERSE 2", ["e", "f"]), ("BRIDGE", ["g"]), ("ENDING", ["h"])]
    t = lt.import_blocks(song, blocks, "x", True)
    got = {names[int(k) - 1]: v for k, v in t.mapping.items() if int(k) > 0}
    assert got["Chorus"] == "CHORUS 1" and got["Verse 2"] == "VERSE 2" and got["Ending"] == "ENDING"
    assert got["Refrain"] is None and got["Tag"] is None              # not in the text: left without lyrics
    assert "No lyrics yet: Refrain, Tag." in lt.link_report(song, t)


def test_custom_song_meter_rename_and_set_name(tmp_path):
    from bridgework import made, cli
    spec = made.clean({"title": "My Tag", "key": "G", "bpm": 90, "numerator": 3, "sections": [{"name": "Verse 1", "bars": 8}]})
    assert spec["numerator"] == 3
    try:
        made.clean({"title": "X", "key": "G", "bpm": 90, "numerator": 16, "sections": [{"name": "V", "bars": 8}]})
        assert False
    except ValueError:
        pass
    folder = tmp_path / made.folder_name(spec)
    (folder / "Bridgework").mkdir(parents=True)
    made.shared.write_json(made.path(folder), spec)
    out = folder / "Bridgework"
    for n in ("My Tag [Custom Song].als", "My Tag.pro", "Other [x].als"):
        (out / n).write_text("x")
    assert cli.song_set_name("My Tag", None, folder) == "My Tag [Custom Song]"
    assert cli.find_song_build(folder, "My Tag").name == "My Tag [Custom Song].als"
    new = made.rename(folder, "Your Tag")
    assert new.name == "Your Tag-No Tracks-G-90.00bpm" and not folder.exists()
    assert sorted(p.name for p in (new / "Bridgework").iterdir() if p.suffix != ".json") == \
        ["Other [x].als", "Your Tag [Custom Song].als", "Your Tag.pro"]
    assert made.load(new)["title"] == "Your Tag"


def test_time_signature_values_and_bar_length():
    from bridgework import song_import as si
    assert si.signature_parts(201) == (4, 4) and si.signature_parts(200) == (3, 4) and si.signature_parts(302) == (6, 8)
    assert si.signature_value("4/4") == 201 and si.signature_value("6/8") == 302 and si.signature_value("6/4") == 203
    song = si.Song(Path("x"), "Blessed Assurance", "C", 65, 3, [], [], meter="6/8")
    si.check_meter(song)                                   # 6/8 is a bar of 3 quarter-note beats
    assert si.meter_label(song) == "6/8"
    si.check_meter(si.Song(Path("x"), "What a Miracle", "C", 65, 4.5, [], [], meter="9/8"))   # bars of 4.5 beats


def test_a_9_8_song_lays_out_in_a_service():
    from bridgework import service, song_import as si
    import bridgework.service as svc
    def nine_eight(folder):    # 9/8: a bar is 4.5 quarter-note beats; 2 bars count-off, 4 bars verse, ending mid-4/4-bar
        secs = [si.Section("Count Off", 0), si.Section("Verse 1", 9), si.Section("", 27)]
        return si.Song(Path(folder), str(folder), "C", 70.0, 4.5, [], secs, length=27, meter="9/8")
    real = svc.si.read_multitracks
    svc.si.read_multitracks = nine_eight
    try:
        P = service.PlanItem
        layout = service.lay_out([P("song", "What a Miracle"), P("song", "B")], lambda t: t)
    finally:
        svc.si.read_multitracks = real
    a, b = layout.songs
    assert a.start == 0 and a.end == 27
    # a bar after the Ending at least, and its first downbeat lands on one of A's beats (a 9/8 beat is 1.5)
    assert b.start >= 31 and (b.start + b.count_in - a.end) % 1.5 == 0
    # the set's 4/4 ruler gets a short bar, so B still starts on a bar line
    (t, short), (back, full) = layout.meters
    n, d = (int(x) for x in short.split("/"))
    assert t % 4 == 0 and t + n * 4 / d == b.start == back and full == "4/4"


def test_service_item_attached_to_a_library_song(tmp_path):
    from bridgework import app, made, planning_center as pc
    lib = tmp_path / "Library"
    lib.mkdir()
    f, _ = made.create(lib, tmp_path / "cfg", {"title": "Nothing but the Blood", "key": "F", "bpm": 68,
                                                "sections": [{"name": "Verse 1", "bars": 8}]})
    raw = [pc.Item("7", 1, "item", "Special Music"), pc.Item("8", 2, "header", "Welcome"), pc.Item("9", 3, "item", "Other")]
    state = {"attached": {"7": f.name}}
    out = app.attach_items(raw, state)
    assert [i.kind for i in out] == ["song", "header", "item"] and raw[0].kind == "item"     # a copy; the plan is untouched
    assert app.resolve_song(lib, out[0], state) == (lib / f.name, [lib / f.name])
    assert app.resolve_song(lib, out[0], {"attached": {"7": "Gone"}}) == (None, [])
    assert app.attach_items(raw, {}) is raw


def test_service_lays_out_a_6_8_song():
    from bridgework import song_import as si, service as svc
    def six_eight(folder):
        secs = [si.Section("Count Off", 0), si.Section("Verse 1", 6), si.Section("", 54)]
        return si.Song(Path(folder), str(folder), "C", 65.0, 3, [], secs, length=54, meter="6/8")
    real = svc.si.read_multitracks
    svc.si.read_multitracks = six_eight
    try:
        layout = svc.lay_out([svc.PlanItem("song", "Blessed Assurance"), svc.PlanItem("song", "Another")], lambda t: t)
    finally:
        svc.si.read_multitracks = real
    assert [s.song.meter for s in layout.songs] == ["6/8", "6/8"] and layout.songs[1].start > layout.songs[0].end


def test_reference_alignment_map_and_warp_markers():
    from bridgework import song_import as si
    assert si.clean_marks([[8, 20], [0, 5]]) == [(0.0, 5.0), (8.0, 20.0)]            # sorted by beat
    assert si.clean_marks([[0, 5], [8, 4]]) == [] and si.clean_marks("x") == []     # the file can't run backwards
    at, marks = si.reference_map({"offset": 3.0}, 120)                              # no marks: song tempo from the offset
    assert marks == [] and at(0) == 3.0 and abs(at(8) - 7.0) < 1e-9
    at, _ = si.reference_map({"marks": [[16, 40.0]], "offset": 99}, 120)            # one mark: the same line through it
    assert abs(at(0) - 32.0) < 1e-9
    at, marks = si.reference_map({"marks": [[0, 10.0], [16, 20.0], [32, 40.0]]}, 120)   # own tempo between marks
    assert at(8) == 15.0 and at(24) == 30.0 and at(40) == 50.0 and at(-4) == 7.5
    song = si.Song(Path("x"), "S", "C", 120, 4, [si.Stem("Reference", "r.wav", 44100 * 60, 44100, 1000, None)], [], length=40)
    xml = si._audio_clip(song.stems[0], song, 1, None, warp_points=[(0.0, 10.0), (16.0, 20.0), (40.0, 50.0)])
    import re
    assert re.findall(r'SecTime="([\d.]+)" BeatTime="([\d.]+)"', xml) == [("10", "0"), ("20", "16"), ("50", "40")]


def test_convert_mp3_reference_to_wav(tmp_path):
    import shutil, subprocess, wave
    if not shutil.which("ffmpeg"):
        return
    from bridgework import editor, song_import as si
    folder = tmp_path / "Song-C-70.00bpm"
    ref = folder / "Bridgework" / "Reference"
    ref.mkdir(parents=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
                    str(ref / "live.mp3")], check=True)
    si.save_settings(folder, {"reference": {"file": "Bridgework/Reference/live.mp3", "offset": 2.5, "name": "Live", "aux": None,
                                            "in_set": False, "marks": [[0, 2.5], [8, 6.0]]}})
    msg = editor.convert_reference(folder, "Bridgework/Reference/live.mp3")
    cur = si.song_reference(folder)
    assert cur["file"] == "Bridgework/Reference/live.wav" and cur["in_set"] is True and cur["offset"] == 2.5 and cur["marks"] == [[0, 2.5], [8, 6.0]]
    with wave.open(str(folder / cur["file"])) as w:
        assert w.getnframes() > 40000
    assert "Converted to live.wav" in msg and not (ref / "live.mp3").exists()


def test_custom_guide_counts_in_like_a_band(tmp_path):
    import array, wave
    from bridgework import made
    cfg = tmp_path / "cfg"
    voice = cfg / made.GUIDE / made.DEFAULT_VOICE
    voice.mkdir(parents=True)
    for name, amp in {"Chorus": 1000, "1": 2000, "2": 3000, "3": 4000, "4": 5000}.items():
        with wave.open(str(voice / f"V - {name}.wav"), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(made.RATE)
            w.writeframes(array.array("h", [amp] * 400).tobytes())
    lib = tmp_path / "Library"; lib.mkdir()
    folder, _ = made.create(lib, cfg, {"title": "Count", "key": "G", "bpm": 120, "numerator": 4, "count_in": 2,
                                       "sections": [{"name": "Chorus", "bars": 4}, {"name": "Chorus", "bars": 4}]})
    made.render(folder, cfg)
    g = made.read_mono(folder / "MultiTracks" / "Guide.wav")
    at = lambda beat: round(g[int(beat * 0.5 * made.RATE) + 100] * 32768 / 1000)
    # a 2-bar count-in: 1, 2 (beat 3), chorus, 2, 3, 4; the next chorus is just its name a bar early
    assert [at(b) for b in range(8)] == [2, 0, 3, 0, 1, 3, 4, 5]
    assert [at(b) for b in range(20, 24)] == [1, 0, 0, 0]
    made.update(folder, cfg, {**made.load(folder), "full_count": True})     # the option: a full bar, chorus, 2, 3, 4
    g = made.read_mono(folder / "MultiTracks" / "Guide.wav")
    assert [at(b) for b in range(20, 24)] == [1, 3, 4, 5]


def test_custom_song_editor_length_is_its_sections_not_the_spare_bar(tmp_path):
    """A song without tracks keeps a bar of room in its audio, but the editor (reference lanes, playhead) shows
    only the count-in and the sections: 1 + 8 bars, not 10."""
    from bridgework import made, editor
    lib = tmp_path / "Library"
    lib.mkdir()
    f, _ = made.create(lib, tmp_path / "cfg", {"title": "Eight", "key": "G", "bpm": 120, "count_in": 1,
                                                "sections": [{"name": "Verse", "bars": 8}]})
    s = made.song(f)
    assert s.length == 40.0                                  # the audio keeps its spare bar
    p = editor.song_payload(s, write=False)
    assert p["length"] == 36.0 and p["sections"][0]["bars"] == 8


def test_custom_song_fades_reach_reference_and_custom_tracks_but_never_click_or_guide(tmp_path):
    from bridgework import made, song_import as si, custom_tracks as ct
    lib = tmp_path / "Library"
    lib.mkdir()
    secs = [{"name": "Verse", "bars": 8, "fadein": 2, "fade": 1}, {"name": "Chorus", "bars": 8, "fade": "all"}]
    f, _ = made.create(lib, tmp_path / "cfg", {"title": "Fades", "key": "G", "bpm": 120, "count_in": 1, "sections": secs})
    assert made.load(f)["sections"][0]["fadein"] == 2 and made.load(f)["sections"][1]["fade"] == "all"
    s = made.song(f)
    pl = si.straight_through(s)
    v, c = pl[1], pl[2]
    assert (v.fade_in, v.fade, c.fade) == (8.0, 4.0, 32.0)               # beats
    assert pl[-1].tail == 0                                              # a faded last part ends silent
    for name in ("Click Track", "Guide"):                                # never fade, and nothing is cut for them
        assert not any(r.fade or r.fade_in for r in si.stem_regions(name, pl, s.numerator))
    ref = si.stem_regions("Reference", pl, s.numerator)                  # follows the arrangement: cut where fades are
    assert [(r.src_start, r.fade_in, r.fade) for r in ref] == [(0.0, 0.0, 0.0), (4.0, 8.0, 4.0), (36.0, 0.0, 32.0)]
    track = {"name": "Pad", "skip": [], "pickup": 0.0, "full": None,
             "takes": {"Verse": {"file": "a.wav", "start": 4.0, "section": 1}, "Chorus": {"file": "b.wav", "start": 36.0, "section": 2}}}
    got = ct.clip_regions(s, track, pl, mapping={})
    assert [(r.fade_in, r.fade) for _, r in got] == [(8.0, 4.0), (0.0, 32.0)]
    track["pickup"] = 4.0                                                # recorded pickup: a plain fade-in starts on the downbeat
    assert ct.clip_regions(s, track, pl, mapping={})[0][1].src_start == 4.0
    # a pre-fade starts the take a bar early (here, the Chorus take was recorded from its count-in)
    secs[1] = {"name": "Chorus", "bars": 8, "fadein": "pre"}
    made.update(f, tmp_path / "cfg", {"sections": secs})
    track["takes"]["Chorus"]["start"] = 32.0
    r = ct.clip_regions(s, track, si.straight_through(made.song(f)), mapping={})[1][1]
    assert (r.src_start, r.fade_in) == (32.0, 4.0)


def test_items_left_out_of_a_service_are_dropped_but_stay_in_the_saved_plan():
    from bridgework import app, planning_center as pc
    raw = [pc.Item("1", 1, "song", "A"), pc.Item("2", 2, "item", "Announcements"), pc.Item("3", 3, "song", "B")]
    assert app.drop_left_out(raw, {}) is raw
    assert [i.title for i in app.drop_left_out(raw, {"left_out": ["2"]})] == ["A", "B"]
    assert [i.title for i in app.drop_left_out(raw, {"left_out": [2]})] == ["A", "B"]      # ids may be saved as numbers
    assert len(raw) == 3


def test_a_resaved_set_whose_clips_were_consolidated_still_finds_its_stems_by_track_name(tmp_path):
    import gzip
    from bridgework import song_import as si
    folder = tmp_path / "Always On Time-F-68bpm"
    (folder / "MultiTracks").mkdir(parents=True)
    for n in ("Click Track", "Bass"):
        (folder / "MultiTracks" / f"{n}.wav").write_bytes(b"")
    trk = lambda i, name, clip: (f'<AudioTrack Id="{i}"><Name><EffectiveName Value="{name}" /></Name>'
                                 f'<RelativePath Value="{clip}" /></AudioTrack>')
    xml = ("<Ableton><LiveSet><Tracks>" + trk(1, "MP3", "Samples/Processed/Consolidate/Song  [x].aif")
           + trk(2, "Click Track", "Samples/Processed/Consolidate/CLICK  [x].aif")
           + trk(3, "Bass", "Samples/Processed/Consolidate/Bass  [x].aif") + "</Tracks></LiveSet></Ableton>")
    with gzip.open(folder / "Multitracks.als", "wb") as f:
        f.write(xml.encode())
    song = si.read_multitracks(folder)
    assert [s.file for s in song.stems] == ["Click Track.wav", "Bass.wav"]


def test_the_sets_mp3_track_is_the_reference_and_loads_into_it(tmp_path):
    import gzip
    import wave
    from bridgework import editor as ed, song_import as si
    folder = tmp_path / "Always On Time-F-68bpm"
    (folder / "MultiTracks").mkdir(parents=True)
    (folder / "MP3's").mkdir()
    with wave.open(str(folder / "MP3's" / "Always On Time (F).wav"), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(b"\0\0" * 800)
    xml = ('<Ableton><LiveSet><Tracks><AudioTrack Id="1"><Name><EffectiveName Value="MP3" /></Name>'
           '<RelativePath Value="Samples/Processed/Consolidate/Always On Time (F)  [2025-04-30 094013].aif" />'
           '</AudioTrack></Tracks></LiveSet></Ableton>')
    with gzip.open(folder / "Multitracks.als", "wb") as f:
        f.write(xml.encode())
    assert si.mp3_track_source(folder) == "MP3's/Always On Time (F).wav"
    assert "Loaded" in ed.use_set_mp3(folder)
    ref = si.song_reference(folder)
    assert ref["file"] == "Bridgework/Reference/Always On Time (F).wav" and ref["in_set"] and ref["offset"] == 0
    assert (folder / "MP3's" / "Always On Time (F).wav").is_file()     # the original is left alone


def test_item_types_are_guessed_and_the_service_can_override_them():
    from bridgework import app, planning_center as pc
    mk = lambda i, kind, title: pc.Item(str(i), i, kind, title)
    st = {}
    assert app.item_type(mk(1, "song", "Holy"), st) == ("song", True)
    assert app.item_type(mk(2, "header", "Worship"), st) == ("header", True)
    assert app.item_type(mk(3, "item", "Pre-Service Countdown"), st, True) == ("countdown", True)
    for title in ("Video", "Video - Baptism", "Video | Announcements", "video: Missions"):
        assert app.item_type(mk(5, "item", title), st) == ("video", True), title
    assert app.item_type(mk(6, "media", "Opening clip"), st) == ("video", True)
    assert app.item_type(mk(7, "item", "Transition to message"), st) == ("other", True)
    from bridgework import production as pr
    assert pr.is_countdown("Pre Service Video") and pr.is_countdown("Countdown Video") and pr.is_countdown("Walk-in")
    assert not pr.is_countdown("Video | Baptism") and not pr.is_countdown("Video")
    assert pr.countdown_id("", [("1", "Video - Baptism"), ("2", "Pre Service Video")]) == "2"
    assert app.item_type(mk(8, "item", "Welcome"), st) == ("other", True)
    st = {"item_types": {"8": "header", "4": "other"}}
    assert app.item_type(mk(8, "item", "Welcome"), st) == ("header", False)
    assert app.item_type(mk(4, "item", "Welcome"), {"item_types": {"4": "video"}}) == ("video", False)
    out = app.apply_types([mk(8, "item", "Welcome"), mk(9, "item", "Offering")], st)
    assert [i.kind for i in out] == ["header", "item"]


def test_a_service_made_from_scratch_never_asks_planning_center_and_keeps_its_own_items(tmp_path):
    from bridgework import app, shared
    (tmp_path / "Library").mkdir()
    (tmp_path / "Services").mkdir()
    made = app.create_local_service(tmp_path, "Easter", "2026-11-29", "")
    pid = made["plan_id"]
    assert pid.startswith("local-") and made["folder"].startswith("Custom/")
    again = app.create_local_service(tmp_path, "Easter", "2026-11-29", "")       # same name and day: its own folder
    assert again["folder"] != made["folder"]
    p = app.plan_payload(tmp_path, "", pid)         # no Planning Center client is made for it
    assert p["local"] is True and p["items"] == [] and p["plan"]["id"] == pid
    folder = tmp_path / "Services" / made["folder"]
    state = app.load_state(folder)
    state["plan_items"] = [{"id": "a", "position": 1, "kind": "item", "title": "Welcome", "length": 90},
                           {"id": "b", "position": 2, "kind": "item", "title": "Offering", "length": 0}]
    app.save_state(tmp_path, made["folder"], state, shared.revision(folder / "service.json"))
    p = app.plan_payload(tmp_path, "", pid)
    assert [r["title"] for r in p["items"]] == ["Welcome", "Offering"] and p["items"][0]["length"] == 90
    assert {s["plan_id"] for s in app.saved_services(tmp_path)} == {pid, again["plan_id"]}


def test_song_length_is_where_the_sets_clips_end_when_the_files_are_padded_longer(tmp_path):
    import gzip
    import wave
    from bridgework import song_import as si
    folder = tmp_path / "Padded Song"
    (folder / "MultiTracks").mkdir(parents=True)
    with wave.open(str(folder / "MultiTracks" / "Bass.wav"), "wb") as w:      # 30 s = 60 beats of file at 120 bpm
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(b"\0\0" * 8000 * 30)
    def xml(end):
        return ('<Ableton><LiveSet><Tracks><AudioTrack Id="1"><Name><EffectiveName Value="Bass" /></Name>'
                '<AudioClip Id="0" Time="0"><CurrentStart Value="0" /><CurrentEnd Value="%s" />'
                '<RelativePath Value="Samples/Bass.aif" /></AudioClip></AudioTrack></Tracks></LiveSet></Ableton>' % end)
    for end, want in (("20", 20.0), ("60.0001", 60.0)):       # a trimmed set ends the song early; a plain one keeps the file
        with gzip.open(folder / "Multitracks.als", "wb") as f:
            f.write(xml(end).encode())
        song = si.read_multitracks(folder)
        assert song.bpm == 120 and abs(song.length - want) < 0.01


def test_a_reference_longer_than_the_sections_sets_the_editors_length(tmp_path):
    """A custom song may not have all its sections yet: the reference recording, lined up, shows the whole song."""
    import wave
    from bridgework import made, editor, song_import as si
    lib = tmp_path / "Library"
    lib.mkdir()
    f, _ = made.create(lib, tmp_path / "cfg", {"title": "Eight", "key": "G", "bpm": 120, "count_in": 1,
                                                "sections": [{"name": "Verse", "bars": 8}]})
    with wave.open(str(f / "ref.wav"), "wb") as w:              # 60 s = 120 beats at 120 bpm
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(b"\0\0" * 8000 * 60)
    st = si.load_settings(f)
    st["reference"] = {"file": "ref.wav", "offset": 0, "in_set": True, "name": "Reference"}
    si.save_settings(f, st)
    assert abs(si.reference_end_beats(f, 120.0) - 120.0) < 0.01
    assert editor.song_payload(made.song(f), write=False)["length"] == pytest_approx(120.0)
    st["reference"]["offset"] = 2.0                             # the song starts 2 s (4 beats) into the file
    si.save_settings(f, st)
    assert editor.song_payload(made.song(f), write=False)["length"] == pytest_approx(116.0)
    st["reference"]["offset"] = 50.0                            # a short tail: the sections are longer again
    si.save_settings(f, st)
    assert editor.song_payload(made.song(f), write=False)["length"] == 36.0


def pytest_approx(x):
    import pytest
    return pytest.approx(x, abs=0.01)


def test_sections_come_from_the_sections_track_by_time_not_by_counting_clips(tmp_path):
    """A Guide cue for a breakdown the Sections track folds into its section left one more guide clip than
    Sections clips; pairing by count shifted every name after the first one clip late."""
    import gzip
    from bridgework import arrange, song_import as si
    folder = tmp_path / "Song"
    folder.mkdir()
    guide = [(0, "INTRO  "), (20, "VERSE 1"), (52, "CHORUS"), (66, "BREAKDOWN"), (72, "ENDING")]    # cues a bar early
    clips = "".join('<AudioClip Id="%d" Time="%s"><LoopStart Value="%s" /><IsWarped Value="false" /><Name Value="%s" />'
                    '<CurrentEnd Value="%s" /></AudioClip>' % (i, t, t / 2, n, t + 8) for i, (t, n) in enumerate(guide))
    midi = "".join('<MidiClip Id="%d" Time="%s"><CurrentEnd Value="%s" /><Name Value="%s" /></MidiClip>' % (i, t, t + 8, n)
                   for i, (t, n) in enumerate([(4, "Intro"), (24, "Verse 1"), (56, "Chorus"), (76, "Ending")]))
    xml = ('<Ableton><LiveSet><Tracks><AudioTrack Id="1"><Name><EffectiveName Value="Guide" /></Name>' + clips +
           '</AudioTrack><MidiTrack Id="2"><Name><EffectiveName Value="Sections" /></Name>' + midi +
           '</MidiTrack></Tracks><Tempo><Manual Value="120" /></Tempo></LiveSet></Ableton>')
    with gzip.open(folder / "Song.als", "wb") as f:
        f.write(xml.encode())
    secs, source = arrange.sections_from_sets(folder)
    assert [(s.name, s.time) for s in secs] == [("Count Off", 0.0), ("Intro", 4.0), ("Verse 1", 24.0), ("Chorus", 56.0), ("Ending", 76.0)]


def _detected_song(tmp_path):
    import gzip
    import wave
    folder = tmp_path / "Song"
    (folder / "MultiTracks").mkdir(parents=True)
    with wave.open(str(folder / "MultiTracks" / "Bass.wav"), "wb") as w:        # 60 s = 120 beats at 120 bpm
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(b"\0\0" * 8000 * 60)
    guide = [(0, "INTRO"), (20, "VERSE 1"), (52, "CHORUS"), (66, "BREAKDOWN"), (72, "ENDING")]
    clips = "".join('<AudioClip Id="%d" Time="%s"><LoopStart Value="%s" /><IsWarped Value="false" /><Name Value="%s" />'
                    '<CurrentEnd Value="%s" /></AudioClip>' % (i, t, t / 2, n, t + 8) for i, (t, n) in enumerate(guide))
    midi = "".join('<MidiClip Id="%d" Time="%s"><CurrentEnd Value="%s" /><Name Value="%s" /></MidiClip>' % (i, t, t + 8, n)
                   for i, (t, n) in enumerate([(4, "Intro"), (24, "Verse 1"), (56, "Chorus"), (76, "Ending")]))
    xml = ('<Ableton><LiveSet><Tracks><AudioTrack Id="1"><Name><EffectiveName Value="Guide" /></Name>' + clips +
           '</AudioTrack><AudioTrack Id="3"><Name><EffectiveName Value="Bass" /></Name><AudioClip Id="9" Time="0">'
           '<LoopStart Value="0" /><IsWarped Value="false" /><Name Value="Bass" /><CurrentEnd Value="120" />'
           '<RelativePath Value="MultiTracks/Bass.wav" /></AudioClip></AudioTrack>'
           '<MidiTrack Id="2"><Name><EffectiveName Value="Sections" /></Name>' + midi +
           '</MidiTrack></Tracks><Tempo><Manual Value="120" /></Tempo></LiveSet></Ableton>')
    with gzip.open(folder / "Multitracks.als", "wb") as f:
        f.write(xml.encode())
    return folder


def test_a_detected_songs_sections_can_be_renamed_resized_merged_and_reset(tmp_path):
    from bridgework import song_import as si
    f = _detected_song(tmp_path)
    names = lambda: [(s.name, s.time) for s in si.read_multitracks(f).sections]
    base = names()
    assert [n for n, _ in base] == ["Count Off", "Intro", "Verse 1", "Chorus", "Ending"]
    si.edit_sections(f, {"op": "rename", "i": 0, "name": "Intro A"})
    assert names()[1] == ("Intro A", 4.0)
    res = si.edit_sections(f, {"op": "resize", "i": 0, "bars": 6})          # Verse 1 now starts 6 bars after Intro A
    assert names()[2] == ("Verse 1", 28.0)
    res = si.edit_sections(f, {"op": "merge", "i": 1})                      # Chorus folds into Verse 1
    assert [n for n, _ in names()] == ["Count Off", "Intro A", "Verse 1", "Ending"]
    assert res["renamed"] == {"Chorus": "Verse 1"} and res["map"] == {1: 1, 2: 2, 3: 2, 4: 3}
    assert si.read_multitracks(f).sections[3].time == 76.0
    for bad in ({"op": "merge", "i": 2}, {"op": "resize", "i": 2, "bars": 2}, {"op": "rename", "i": 0, "name": " "}):
        try:
            si.edit_sections(f, bad)
            assert False, bad
        except ValueError:
            pass
    si.edit_sections(f, {"op": "reset", "i": 0})
    assert names() == base
    # edits made against one detection are ignored when the set detects something else
    si.edit_sections(f, {"op": "rename", "i": 0, "name": "Intro A"})
    st = si.load_settings(f)
    st["sections"]["base"][0] += 8
    si.save_settings(f, st)
    again = si.read_multitracks(f)
    assert [s.name for s in again.sections][1] == "Intro" and any("ignored" in n for n in again.notes)


def test_merging_sections_updates_arrangements_and_takes_that_pointed_at_them(tmp_path):
    from bridgework import editor, song_import as si
    f = _detected_song(tmp_path)
    st = si.load_settings(f)
    st["arrangements"] = [{"name": "Short", "sequence": ["Intro", "Verse 1", {"name": "Chorus", "audio": 3}, "Ending"]}]
    si.save_settings(f, st)
    res = si.edit_sections(f, {"op": "merge", "i": 1})                      # Verse 1 and Chorus
    broken = editor.fix_section_references(f, res)
    seq = si.load_settings(f)["arrangements"][0]["sequence"]
    assert broken == [] and seq[2] == {"name": "Verse 1", "audio": 2}


def test_parts_keep_to_their_sections_through_a_merge_a_split_and_their_undo(tmp_path):
    """The audio, lyrics and Guide cue chosen for a part: all are kept as a section's number."""
    from bridgework import editor, song_import as si
    f = _detected_song(tmp_path)                            # 1 Intro, 2 Verse 1, 3 Chorus, 4 Ending
    st = si.load_settings(f)
    st["arrangements"] = [{"name": "Short", "sequence": ["Intro", {"name": "Intro", "audio": 4, "lyrics": 3, "cue": 4},
                                                         {"name": "Ending", "audio": 1, "lyrics": -1, "cue": -1}]}]
    si.save_settings(f, st)

    def after(edit):
        before = si.read_multitracks(f)
        assert editor.fix_section_references(f, si.edit_sections(f, edit), before) == []
        seq = si.load_settings(f)["arrangements"][0]["sequence"]
        assert seq[2] == {"name": "Ending", "audio": 1, "lyrics": -1, "cue": -1}
        names = [n for n, *_ in si.source_sections(si.read_multitracks(f))]
        return [names[seq[1][k]] for k in ("audio", "lyrics", "cue")]
    assert after({"op": "merge", "i": 0}) == ["Ending", "Chorus", "Ending"]
    assert after({"op": "restore", "sections": None}) == ["Ending", "Chorus", "Ending"]
    assert after({"op": "add", "i": 1, "name": "Tag", "bars": 2}) == ["Ending", "Chorus", "Ending"]
    assert after({"op": "reset", "i": 0}) == ["Ending", "Chorus", "Ending"]


def test_adding_a_section_to_a_detected_song_carves_it_from_the_end_of_one(tmp_path):
    from bridgework import editor, song_import as si
    f = _detected_song(tmp_path)
    st = si.load_settings(f)
    st["arrangements"] = [{"name": "Short", "sequence": ["Intro", {"name": "Verse 1", "fade": "all"}, "Chorus", "Ending"]}]
    si.save_settings(f, st)
    res = si.edit_sections(f, {"op": "add", "i": 1, "name": "Tag", "bars": 2})        # Verse 1 (24-56) gives its last 2 bars
    secs = [(s.name, s.time) for s in si.read_multitracks(f).sections]
    assert secs == [("Count Off", 0.0), ("Intro", 4.0), ("Verse 1", 24.0), ("Tag", 48.0), ("Chorus", 56.0), ("Ending", 76.0)]
    assert res["map"] == {1: 1, 2: 2, 3: 4, 4: 5} and res["split"]["unique"] is True
    assert editor.fix_section_references(f, res) == []
    seq = si.load_settings(f)["arrangements"][0]["sequence"]
    assert seq == ["Intro", {"name": "Verse 1"}, {"name": "Tag", "fade": "all"}, "Chorus", "Ending"]      # the fade-out moves to the end
    for bad in ({"op": "add", "i": 1, "name": "Tag", "bars": 8}, {"op": "add", "i": 1, "name": "", "bars": 1}):
        try:
            si.edit_sections(f, bad)
            assert False, bad
        except ValueError:
            pass


def test_a_resaved_set_uses_the_consolidated_audio_it_points_at_not_the_same_named_download(tmp_path):
    import gzip
    import struct
    import wave
    from bridgework import song_import as si
    folder = tmp_path / "Always On Time-F-68bpm"
    (folder / "MultiTracks").mkdir(parents=True)
    (folder / "Samples" / "Processed" / "Consolidate").mkdir(parents=True)
    with wave.open(str(folder / "MultiTracks" / "Bass.wav"), "wb") as w:        # the download: the long, unedited song
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(b"\0\0" * 8000)
    pcm = b"\0\0" * 4000                                                         # the set's edited audio: half as long
    rate = b"\x40\x0b\xfa\x00" + b"\0" * 6                                       # 8000 Hz as an 80-bit extended float
    comm = struct.pack(">hIh", 1, 4000, 16) + rate
    body = b"AIFF" + b"COMM" + struct.pack(">I", len(comm)) + comm + b"SSND" + struct.pack(">I", len(pcm) + 8) + b"\0" * 8 + pcm
    (folder / "Samples" / "Processed" / "Consolidate" / "Bass  [x].aif").write_bytes(b"FORM" + struct.pack(">I", len(body)) + body)
    xml = ('<Ableton><LiveSet><Tracks><AudioTrack Id="1"><Name><EffectiveName Value="Bass" /></Name>'
           '<RelativePath Value="Samples/Processed/Consolidate/Bass  [x].aif" /></AudioTrack></Tracks></LiveSet></Ableton>')
    with gzip.open(folder / "Multitracks.als", "wb") as f:
        f.write(xml.encode())
    song = si.read_multitracks(folder)
    assert [s.file for s in song.stems] == ["../Samples/Processed/Consolidate/Bass  [x].aif"]
    assert (song.stems[0].frames, song.stems[0].rate) == (4000, 8000)


def test_a_corrected_detected_song_gets_a_guide_made_from_the_cue_folder(tmp_path):
    import array
    import wave
    from bridgework import made, song_import as si
    f = _detected_song(tmp_path)
    with wave.open(str(f / "MultiTracks" / "Guide.wav"), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(b"\0\0" * 8000 * 60)
    cfg = tmp_path / "Config"
    voice = cfg / "Guide" / made.DEFAULT_VOICE
    voice.mkdir(parents=True)
    for name in ("Intro", "Verse 1", "Chorus", "Ending", "Bridge", "2", "3", "4"):
        with wave.open(str(voice / f"English Female - {name}.wav"), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(made.RATE)
            w.writeframes(array.array("h", [8000] * 2000).tobytes())
    assert made.render_set_guide(f, cfg) == []                       # nothing corrected: the set's own Guide stands
    assert si.read_multitracks(f).stems[0].file == "Guide.wav"
    si.edit_sections(f, {"op": "rename", "i": 1, "name": "Bridge"})   # Chorus -> ... (second music section)
    assert made.render_set_guide(f, cfg) == []
    song = si.read_multitracks(f)
    guide = next(s for s in song.stems if s.name == "Guide")
    assert guide.file == "../Bridgework/Guide.wav" and any("made from the guide cues" in n for n in song.notes)
    assert guide.frames == int(song.length * 0.5 * made.RATE)
    with wave.open(str(f / si.OUTPUT_FOLDER / "Guide.wav")) as w:
        samples = array.array("h", w.readframes(w.getnframes()))
    at = int((24 - 4) * 0.5 * made.RATE)                              # the renamed section starts at beat 24: its cue is a bar before
    assert abs(samples[at + 100] - 8000) < 5
    si.edit_sections(f, {"op": "reset", "i": 0})                      # back to the set's own Guide
    assert si.read_multitracks(f).stems[0].file == "Guide.wav"


def test_lyric_text_rules_break_at_a_lone_comma_and_drop_chosen_punctuation(tmp_path):
    from bridgework import lyric_text as lt
    r = lt.clean_rules({"comma_break": True, "strip": "? !"})
    assert r == {"comma_break": True, "strip": "?!"}
    assert lt.apply_rule("Jesus, You are my God", r) == "Jesus\nYou are my God"
    assert lt.apply_rule("Who is like You?", r) == "Who is like You"
    assert lt.apply_rule("One, two, three", r) == "One, two, three"            # more than one comma: left alone
    assert lt.apply_rule("Already\nTwo, lines", r) == "Already\nTwo, lines"
    assert lt.apply_rule("Come, ", r) == "Come,"                                # nothing after the comma: no break
    text = lt.LyricText("x", [lt.Block("VERSE 1", ["Hello, world?"], {"Default": ["Hello, world?"], "2 Line": ["Hello, world?"]})], {})
    out = lt.with_rules(text, r)
    assert out.blocks[0].slides["Default"] == ["Hello\nworld"] and text.blocks[0].slides["Default"] == ["Hello, world?"]
    assert lt.with_rules(text, lt.clean_rules({})) is text
    from bridgework import layout
    layout.write_settings(tmp_path, {"lyric_rules": {"comma_break": True, "strip": "? "}})
    assert lt.load_rules(layout.config_dir(tmp_path)) == {"comma_break": True, "strip": "?"}


def test_lyric_editor_snap_default_comes_from_the_shared_settings(tmp_path):
    from bridgework import layout, lyric_text as lt
    cfg = layout.config_dir(tmp_path)
    assert lt.load_snap(cfg) == 0.5
    layout.write_settings(tmp_path, {"lyric_snap": 0.25})
    assert lt.load_snap(cfg) == 0.25
    assert lt.clean_snap("1") == 1.0 and lt.clean_snap(0.3) == 0.5 and lt.clean_snap(None) == 0.5


def test_an_arrangement_part_renamed_to_a_cue_the_song_lacks_gets_it_from_the_cue_folder(tmp_path):
    import array
    import wave
    from bridgework import arrange, made, song_import as si
    f = _detected_song(tmp_path)
    with wave.open(str(f / "MultiTracks" / "Guide.wav"), "wb") as w:         # stereo 24-bit at 48 kHz, 60 s
        w.setnchannels(2), w.setsampwidth(3), w.setframerate(48000), w.writeframes(b"\0" * 6 * 48000 * 60)
    cfg = tmp_path / "Config"
    voice = cfg / "Guide" / made.DEFAULT_VOICE
    voice.mkdir(parents=True)
    for name in ("Tag", "Chorus"):
        with wave.open(str(voice / f"English Female - {name}.wav"), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(made.RATE)
            w.writeframes(array.array("h", [8000] * 2000).tobytes())
    song = si.read_multitracks(f)
    chorus = next(i for i, (n, _, _) in enumerate(si.source_sections(song)) if n == "Chorus")
    seq = ["Intro", "Chorus", {"name": "Tag", "audio": chorus}, {"name": "Vamp", "audio": chorus}]
    notes = made.ensure_cue_guide(song, cfg, [seq])
    assert any("Tag" in n and "comes from" in n for n in notes) and any("no cue for Vamp" in n for n in notes)
    song = si.read_multitracks(f)
    g = made.guide_stem(song)
    assert g.file == "../Bridgework/Guide cues.wav" and song.length == 120      # the song itself is unchanged
    assert set(song.cue_slots) == {"tag"}
    a, b = song.cue_slots["tag"]
    assert a > song.length and b - a == 2 * song.numerator
    ps, _ = arrange.place(song, seq)
    tag = next(p for p in ps if p.name == "Tag")
    vamp = next(p for p in ps if p.name == "Vamp")
    assert tag.guide == (a, b) and tag.guide_lib == "Tag"
    assert not vamp.guide_lib                                     # no cue anywhere: still the audio's own
    regions = si.stem_regions("Guide", ps, song.numerator)
    r = next(r for r in regions if r.src_start >= song.length)
    assert r.src_start == a - song.numerator and r.dst_start == tag.dst_start - song.numerator   # called a bar early
    with wave.open(str(f / si.OUTPUT_FOLDER / "Guide cues.wav")) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (2, 3, 48000)
        at = int(round((a - song.numerator) * 0.5 * 48000))
        w.setpos(at + 100)
        fr = w.readframes(1)
        assert abs(int.from_bytes(fr[:3], "little", signed=True) - int(8000 / 32768 * 8388607)) < 2000
    # a second part that already has a slot writes nothing; a new one is added after the first, which stays put
    assert made.ensure_cue_guide(si.read_multitracks(f), cfg, [seq]) == ["Guide: no cue for Vamp in Config/Guide/English - Female."]
    (voice / "English Female - Vamp.wav").write_bytes((voice / "English Female - Tag.wav").read_bytes())
    made.ensure_cue_guide(si.read_multitracks(f), cfg, [seq])
    song = si.read_multitracks(f)
    assert song.cue_slots["tag"] == (a, b) and song.cue_slots["vamp"][0] > b
    # a cue chosen by hand, or a name the song has, never uses the cue folder
    assert made.wanted_cues(song, [[{"name": "Tag", "audio": chorus, "cue": -1}, "Chorus"]]) == []
    # the clip past the song's end is written inside the file
    from bridgework.song_import import _audio_clip
    import re
    c = _audio_clip(g, song, 0, r)
    assert float(re.search(r'<OutMarker Value="([\d.]+)"', c).group(1)) >= r.src_end - r.src_start


def test_style_is_found_for_a_song_in_an_organizing_folder(tmp_path):
    # Song builds pass the song's parent folder; a song filed in Library/<folder>/ must still
    # find the styles in Tracks/Config/Template.
    from bridgework import pro_build
    template = tmp_path / "Config" / "Template"
    template.mkdir(parents=True)
    for n in ("1", "2"):
        (template / f"ProPresenter Style ({n} Line).pro").write_bytes(b"x")
    folder = tmp_path / "Library" / "Victorville Campus"
    (folder / "AMAZING!-WASHED-Gb-145.00bpm").mkdir(parents=True)
    want = (template / "ProPresenter Style (1 Line).pro", template / "ProPresenter Style (2 Line).pro")
    assert pro_build.find_style(folder) == want
    assert pro_build.find_style(tmp_path / "Library") == want


def test_style_is_never_borrowed_from_a_song_folder(tmp_path):
    from bridgework import pro_build
    song = tmp_path / "Library" / "Center (Live)-Church Moments-Ab-66.00bpm"
    song.mkdir(parents=True)
    for n in ("1", "2"):
        (song / f"Center ({n} Line)(MIDI Cues).pro").write_bytes(b"x")
    (tmp_path / "Config" / "Template").mkdir(parents=True)
    (tmp_path / "Config" / "Template" / "ProPresenter Style (1 Line).pro").write_bytes(b"x")
    with pytest.raises(FileNotFoundError, match=r"'ProPresenter Style \(2 Line\)\.pro' to .*Template"):
        pro_build.find_style(tmp_path / "Library")


def test_a_presentation_with_an_unnamed_group_or_arrangement_is_read(tmp_path):
    # ProPresenter leaves an empty name out of the file; a style saved that way must still load.
    from bridgework.pro_write import _uuid_msg, encode
    from bridgework.propresenter import parse_presentation
    g, a, c = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222", "33333333-3333-3333-3333-333333333333"
    group = encode([(1, 2, encode([(1, 2, _uuid_msg(g))])), (2, 2, _uuid_msg(c))])
    arrangement = encode([(1, 2, _uuid_msg(a)), (3, 2, _uuid_msg(g))])
    p = parse_presentation(encode([(11, 2, arrangement), (12, 2, group)]))
    assert p.name == "" and [x.name for x in p.groups] == [""] and [x.name for x in p.arrangements] == [""]
    assert p.groups[0].cue_uuids == [c]


def test_a_style_whose_group_has_no_name_builds_named_groups(tmp_path):
    # The saved style files have one unnamed group and no Blank group.
    from bridgework import pro_build, lyric_text as lt
    from bridgework.propresenter import parse_presentation

    def U(n):
        return f"00000000-0000-4000-8000-{n:012d}"

    def style(text):
        rtf = ("{\\rtf1\\ansi\\ansicpg1252\n{\\fonttbl\\f0\\fnil Font;}\n{\\colortbl;\\red255\\green255\\blue255;}\n"
               "\\pard\\qc\\partightenfactor0\n\n\\f0\\fs110 \\cf2 \n" + text + "}")
        return msg((3, "Style"), (2, uuid(U(99))), (9, b"\x18\x01"),
                   (12, msg((1, msg((1, uuid(U(10))))), (2, uuid(U(1))))),
                   (13, msg((1, uuid(U(1))), (5, msg((1, msg((3, rtf))))))))

    text = lt.LyricText("t", [lt.Block("VERSE 1", ["a", "b"], {"Default": ["a", "b"], "2 Line": ["a\nb"]})], {})
    data = pro_build.build("Song", text, [pro_build.Arrangement("Main", [None, "VERSE 1", None])],
                           style("one line"), style("line one\\\nline two"), "Main 1 Line")
    p = parse_presentation(data)
    assert [g.name for g in p.groups] == ["Blank", "Default Verse 1", "2 Line Verse 1"]
    assert [a.name for a in p.arrangements] == ["Main Default", "Main 2 Line"]


def test_crossfades_are_built_the_way_live_does_them():
    from bridgework import arrange, song_import as si
    secs = [si.Section("Count Off", 0), si.Section("Verse 1", 8), si.Section("Chorus", 40), si.Section("Bridge", 72),
            si.Section("", 104)]
    song = si.Song(Path("x"), "S", "C", 70.0, 4, [], secs, length=110)
    assert arrange.item_bleed({"name": "Chorus", "bleed": -6}, 4) == -6 and arrange.item_bleed("Chorus", 4) == 0
    assert arrange.item_bleed({"name": "Chorus", "bleed": 1}, 4) == 1                 # quarter bars
    # Bridge, then Chorus crossfading 1½ bars (6 beats) to the left: the cut stays put; the Bridge fades out over
    # its last 6 beats while the Chorus (its partner) fades in over them with its own audio from before it
    ps, _ = arrange.place(song, ["Bridge", {"name": "Chorus", "bleed": -6}])
    r = si.stem_regions("Keys", ps, 4)
    assert (r[1].dst_start, r[1].dst_end, r[1].xout, r[1].xin) == (8, 40, 6, 0)
    assert (r[2].src_start, r[2].dst_start, r[2].fade_in, r[2].xin) == (40, 40, 0, 6)
    # Chorus ringing on 1 bar (4 beats) to the right into the Verse: as a piano part in Blessed Assurance, the Chorus
    # runs 4 beats past the cut fading out, and the Verse's clip starts there, its partner, from 4 beats in
    ps, _ = arrange.place(song, [{"name": "Chorus", "bleed": 4}, "Verse 1"])
    r = si.stem_regions("Keys", ps, 4)
    assert (r[1].src_end, r[1].dst_end, r[1].xout) == (76, 44, 4)       # (r[0] is the count-in)
    assert (r[2].src_start, r[2].dst_start, r[2].xin) == (12, 44, 4)
    # in the Live set: the fade-out on the first clip, CrossfadeInState 1 on its partner
    st = si.Stem("Keys", "Keys.wav", 48000 * 200, 48000, 1000)
    a, b = si._audio_clip(st, song, 1, r[1]), si._audio_clip(st, song, 2, r[2])
    assert '<FadeOutLength Value="4" />' in a and '<CrossfadeInState Value="0" />' in a
    assert '<CrossfadeInState Value="1" />' in b and '<FadeInLength Value="0" />' in b
    # its start marker 4 beats in, beat 0 on the Verse's downbeat (source beat 8): as Live wrote that piano part
    assert '<LoopStart Value="4" />' in b and '<LoopEnd Value="32" />' in b and '<HiddenLoopStart Value="-8" />' in b
    # both ways at once: the cut moves right, and the crossfade covers both
    both, _ = arrange.place(song, [{"name": "Chorus", "bleed": 4}, {"name": "Verse 1", "bleed": -2}])
    r = si.stem_regions("Keys", both, 4)
    assert (r[1].dst_end, r[1].xout, r[2].dst_start) == (44, 6, 44)
    # with a gap after it, a crossfade to the right just rings on, and to the left with nothing before it pre-fades
    gap, _ = arrange.place(song, [{"name": "Chorus", "bleed": 4}])
    assert si.stem_regions("Keys", gap, 4)[-1].xout == 0
    # Click and Guide never bleed
    assert [(x.dst_start, x.dst_end) for x in si.stem_regions("Click", ps, 4)] == [(0, 8), (8, 40), (40, 72)]


def test_a_lock_left_by_another_window_on_this_mac_is_taken_over(tmp_path: Path, monkeypatch):
    from bridgework import shared
    monkeypatch.setattr(shared, "mac_id", lambda: "mac-a")
    locks = shared.Locks(tmp_path)
    assert locks.acquire("old-tab")["ok"]                 # a page that was reloaded or closed
    res = locks.acquire("new-tab")
    assert res["ok"] and not res.get("took_over")
    assert locks.refresh("old-tab")["ok"] is False        # the old window goes read only
    # another Mac still has to ask
    monkeypatch.setattr(shared, "mac_id", lambda: "mac-b")
    assert locks.acquire("other-mac")["ok"] is False


def test_candidates_prefer_the_songs_own_name():
    from bridgework import arrange
    names = ["Intro", "Verse", "Chorus", "Outro", "Ending"]
    assert arrange.candidates("Outro", names) == [3]          # not the Ending, though they normalize alike
    assert arrange.candidates("Ending", names) == [4]
    assert arrange.candidates("End", names) == [3, 4]         # Planning Center shorthand still matches both
    assert arrange.match(["Chorus", "Outro"], names) == [2, 3]


def test_peaks_seconds_covers_what_peaks_draws(tmp_path):
    import wave
    from bridgework import editor
    f = tmp_path / "MultiTracks" / "Click.wav"
    f.parent.mkdir()
    with wave.open(str(f), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(1000)
        w.writeframes(b"\0\0" * 10_050)
    assert len(editor.peaks(f)) == 400
    assert editor.peaks_seconds(f) == 10.0                    # 400 buckets of 25 frames; the last 50 frames aren't drawn
    assert len(editor.peaks(f, 2000)) == 2000 and len(editor.peaks(f)) == 400      # a finer one is kept beside it


def test_one_walk_reuses_the_library_walk(tmp_path, monkeypatch):
    """Inside one request the Library is walked once, however many plan items look up their song."""
    import json
    from bridgework import app, planning_center as pc, refresh
    root, song = _app_library(tmp_path)
    d = root / "Services" / "Sunday" / "2026-11-22 Sunday - Hope"
    d.mkdir(parents=True)
    items = [pc.Item(str(n), n, "song", t, 300) for n, t in enumerate(["Center", "Who Else", "Center", "Gratitude"], 1)]
    (d / "service.json").write_text(json.dumps({"plan": {"id": "55", "service_type_id": "9", "service_type": "Sunday",
                                                         "title": "Hope", "dates": "Nov 22", "date": "2026-11-22"},
                                                "plan_items": refresh.to_snapshot(items)}))
    walks = []
    real = app._walk_now
    monkeypatch.setattr(app, "_walk_now", lambda lib: walks.append(lib) or real(lib))
    app.saved_services(root)
    assert len(walks) == 4                      # outside a request: one per song, as before
    walks.clear()
    with app.one_walk():
        (x,) = app.saved_services(root)
        with app.one_walk():                    # nested blocks share the outer one
            app.saved_services(root)
    assert len(walks) == 1 and x["songs"] == 4 and x["song_list"][0]["in_library"]
    app.saved_services(root)
    assert len(walks) == 5                      # the block's cache is gone afterwards: one per song again


def test_stems_counted_in_folders_and_live_projects(tmp_path):
    """Stems in a folder inside MultiTracks count, and a song made of Live projects (no MultiTracks
    folder) counts the audio its projects play, so neither shows "No stems"."""
    from bridgework import app
    dl = tmp_path / "Download"
    (dl / "MultiTracks" / "Stems").mkdir(parents=True)
    files = [dl / "MultiTrack.als", dl / "MultiTracks" / "Click.wav", dl / "MultiTracks" / "Stems" / "Bass.wav"]
    for f in files:
        f.write_bytes(b"x")
    assert app.local_files(dl, files)["stems"] == 2
    lp = tmp_path / "Projects"
    (lp / "Song Project").mkdir(parents=True)
    files = [lp / "Song Project" / "Song.als", lp / "Song Project" / "Samples" / "Keys.wav"]
    assert app.local_files(lp, files)["stems"] == 1


def test_build_presentation_with_a_layout_made_in_the_editor(tmp_path: Path):
    """A made layout gets its own groups ("<layout> Verse 1") and arrangement ("<name> <layout>")."""
    from bridgework import pro_build, lyric_text as lt

    def U(n):
        return f"00000000-0000-4000-8000-{n:012d}"

    def rtf_(text):
        return ("{\\rtf1\\ansi\\ansicpg1252\n{\\fonttbl\\f0\\fnil Font;}\n{\\colortbl;\\red255\\green255\\blue255;}\n"
                "\\pard\\qc\\partightenfactor0\n\n\\f0\\fs110 \\cf2 \n" + text + "}")

    def style(text):
        return msg((3, "Style"), (2, uuid(U(99))), (9, b"\x18\x01"),
                   (12, msg((1, msg((1, uuid(U(10))), (2, "Verse"))), (2, uuid(U(1))))),
                   (12, msg((1, msg((1, uuid(U(11))), (2, "Blank"))), (2, uuid(U(2))))),
                   (13, msg((1, uuid(U(1))), (5, msg((1, msg((3, rtf_(text)))))))),
                   (13, msg((1, uuid(U(2))), (5, msg((1, msg((3, rtf_("")))))))))

    text = lt.LyricText("t", [lt.Block("VERSE 1", ["a", "b", "c"], {"Default": ["a", "b", "c"], "2 Line": ["a\nb", "c"],
                                                                     "Mine": ["a\nb\nc"]})], {})
    arr = pro_build.Arrangement("Main Mine", [None, "VERSE 1", None])
    data = pro_build.build("Song", text, [arr], style("one line"), style("line one\\\nline two"), "Main Mine")
    path = tmp_path / "m.pro"
    path.write_bytes(data)
    p = read_presentation(path)
    assert [a.name for a in p.arrangements] == ["Main Mine"]
    assert [s.text for s in p.slides("Main Mine")] == ["", "a\nb\nc", ""]
    assert "Mine Verse 1" in [g.name for g in p.groups] and "Default Verse 1" in [g.name for g in p.groups]


def test_song_shortcuts_go_by_the_song_number_and_stop_at_nine(monkeypatch):
    from bridgework import controllers, service
    from bridgework.build_notes import describe
    secs = [si.Section("Count Off", 0), si.Section("Verse 1", 8), si.Section("", 40)]
    monkeypatch.setattr(service.si, "read_multitracks", lambda f: si.Song(Path(f), str(f), "C", 70.0, 4, [], secs, length=40))
    P = service.PlanItem
    song = lambda n: P("song", f"Song {n}", id=str(n))
    pad = controllers.new("mpd218")
    sends = lambda lay: [m and (m[0], m[1]["number"]) for m in service.locator_mappings(lay, pad)]
    plan = [P("item", "Video", id="v"), song(1), P("header", "HOST"), P("item", "Host", id="h"), song(2), song(2)]
    lay = service.lay_out(plan, lambda t: t)
    by = list(zip([n for _, n in lay.locators], sends(lay)))
    assert by == [("Video [nosong]", None), ("Song 1", ("1", 40)), ("Host [nosong]", None), ("Song 2", ("2", 41)), ("Song 2", ("3", 42))]
    nine = service.lay_out([song(n) for n in range(1, 10)], lambda t: t)
    assert sends(nine) == [(str(n), note) for n, note in zip(range(1, 10), (40, 41, 42, 43, 36, 37, 38, 39, 44))]
    assert not any(getattr(n, "kind", "") == "no-shortcut" for n in nine.notes)
    more = service.lay_out([song(n) for n in range(1, 12)], lambda t: t)
    assert sends(more)[9:] == [None, None]
    said = [d for d in describe(more.notes, more) if d["title"] == "More than 9 songs"]
    assert [(d["level"], d["item"]) for d in said] == [("check", "10")] and "10. Song 10, 11. Song 11" in said[0]["line"]


def test_locators_keep_the_templates_keys_for_next_and_previous():
    from bridgework import service
    after = '<NextLocatorMapping><PersistentKeyString Value="." /></NextLocatorMapping></Locators><After />'
    for inner in ("<Locators />", '<Locators><Locator Id="0"><Name Value="old" /></Locator></Locators>'):
        xml = service._set_locators(f"<Set><Locators>{inner}{after}</Set>", [(0, "New")], [("1", None)])
        assert xml.endswith(after + "</Set>") and "old" not in xml and xml.count('Name Value="New"') == 1
