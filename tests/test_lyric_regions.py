"""lyric_regions: AbleSet lyric regions for a service from its cue track and ProPresenter playlist."""
from pathlib import Path

import pytest

from bridgework import als, lyric_regions, pro_playlist
from bridgework.propresenter import parse_presentation


def msg(*fields) -> bytes:
    from bridgework.pro_write import encode
    out = []
    for num, val in fields:
        if isinstance(val, int):
            out.append((num, 0, val))
        else:
            out.append((num, 2, val.encode() if isinstance(val, str) else val))
    return encode(out)


def uid(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012d}"


def pro(base: int, name: str, groups, arrangements, selected: int = 0):
    """A .pro with groups [(name, [slide text])] and arrangements [(name, [group name])].
    Returns (bytes, [arrangement uuids])."""
    guid = {g: uid(base + i) for i, (g, _) in enumerate(groups)}
    cues, cue_ids = [], {}
    for gi, (g, texts) in enumerate(groups):
        cue_ids[g] = []
        for si, t in enumerate(texts):
            cid = uid(base + 100 + gi * 10 + si)
            cue_ids[g].append(cid)
            rtf = "{\\rtf1\\ansi{\\fonttbl\\f0 Font;}\\f0 \n" + t.replace("\n", "\\\n") + "}"
            cues.append((13, msg((1, msg((1, cid))), (5, msg((1, msg((3, rtf))))))))
    arr_ids = [uid(base + 200 + i) for i in range(len(arrangements))]
    out = [(3, name)]
    out.append((10, msg((1, arr_ids[selected]))))
    for aid, (an, gs) in zip(arr_ids, arrangements):
        out.append((11, msg((1, msg((1, aid))), (2, an), *[(3, msg((1, guid[g]))) for g in gs])))
    for g, _ in groups:
        out.append((12, msg((1, msg((1, msg((1, guid[g]))), (2, g))), *[(2, msg((1, c))) for c in cue_ids[g]])))
    out += cues
    return msg(*out), arr_ids


def clip(at, loop, end, notes, loop_end=None):
    """A MIDI clip whose notes are (time in the clip, key, velocity, enabled)."""
    keys = {}
    for t, k, v, *on in notes:
        enabled = "true" if (on[0] if on else True) else "false"
        keys.setdefault(k, []).append(
            f'<MidiNoteEvent Time="{t}" Duration="0.25" Velocity="{v}" IsEnabled="{enabled}" />')
    kts = "".join(f'<KeyTrack Id="{i}"><Notes>{"".join(n)}</Notes><MidiKey Value="{k}" /></KeyTrack>'
                  for i, (k, n) in enumerate(keys.items()))
    return (f'<MidiClip Id="0" Time="{at}"><CurrentStart Value="{at}" /><CurrentEnd Value="{end}" />'
            f'<Loop><LoopStart Value="{loop}" />{f"<LoopEnd Value=\"{loop_end}\" />" if loop_end is not None else ""}</Loop><Name Value="old" /><Disabled Value="false" />'
            f'<Notes><KeyTracks>{kts}</KeyTracks></Notes></MidiClip>')


def make_set(path: Path, clips, name="lyrics midi"):
    track = (f'<MidiTrack Id="1"><Name><EffectiveName Value="{name}" /><UserName Value="{name}" /></Name>'
             f'<DeviceChain><MainSequencer><ClipTimeable><ArrangerAutomation><Events>{"".join(clips)}</Events>'
             f'</ArrangerAutomation></ClipTimeable></MainSequencer></DeviceChain></MidiTrack>')
    other = '<MidiTrack Id="2"><Name><EffectiveName Value="Drums" /></Name></MidiTrack>'
    als.write_als(path, f'<Ableton><LiveSet><Tracks>{other}{track}</Tracks></LiveSet></Ableton>')


@pytest.fixture
def service(tmp_path):
    one, one_arrs = pro(10, "Song One",
                        [("Blank", [""]), ("1L Verse", ["first line", "second line"]), ("1L Chorus", ["chorus line"])],
                        [("Main 1L", ["Blank", "1L Verse", "1L Chorus"])])
    two, two_arrs = pro(500, "Song Two",
                        [("Blank", [""]), ("2L Verse", ["a one\nb two", "c three\nd four"])],
                        [("Short 1L", ["Blank"]), ("Short 2L", ["Blank", "2L Verse"])], selected=0)
    playlist = tmp_path / "svc.proplaylist"
    pro_playlist.write(playlist, "Service", [
        pro_playlist.Item("Song One", "Song One.pro", one, one_arrs[0]),
        pro_playlist.Item("Song Two", "Song Two.pro", two, two_arrs[1]),   # not the selected arrangement
    ], "file:///Library")
    return tmp_path, playlist


def names(result):
    return [(r.note, r.velocity, r.name) for r in result.regions]


def test_playlist_items_are_read_with_their_arrangement(service):
    _, playlist = service
    items = pro_playlist.items(playlist)
    assert [(i.name, i.file_name) for i in items] == [("Song One", "Song One.pro"), ("Song Two", "Song Two.pro")]
    two = parse_presentation(items[1].pro)
    assert [a.name for a in two.arrangements if a.uuid == items[1].arrangement_uuid] == ["Short 2L"]
    # the playlist's arrangement, not the one selected in the file
    assert [s.text for s in two.slides_by_uuid(items[1].arrangement_uuid)] == ["", "a one\nb two", "c three\nd four"]
    assert [s.text for s in two.slides_by_uuid("nope")] == [""]          # unknown id: the selected one


def test_each_cue_is_named_from_its_items_slides(service):
    tmp, playlist = service
    # one long clip starting at beat 8, so note times are relative to it; the muted note must be ignored
    make_set(tmp / "svc.als", [clip(8, 0, 80, [
        (0, 18, 1), (4, 19, 1), (8, 19, "2"), (16, 19, 3), (20, 19, 4), (24, 19, 2, False),
        (32, 18, 2), (36, 19, 2), (44, 19, 3), (52, 19, 1),
    ])])
    r = lyric_regions.convert(tmp / "svc.als", playlist, tmp / "out.als")
    assert r.problems == []
    # note 18 clips stay unnamed (the last line clears); one-line items join a slide's lines with a space,
    # two-line items (Song Two plays "Short 2L") with " \\ " so AbleSet shows them as lines
    assert names(r) == [
        (18, "1", ""), (19, "1", ""), (19, "2", "first line"), (19, "3", "second line"), (19, "4", "chorus line"),
        (18, "2", ""), (19, "2", "a one \\ b two"), (19, "3", "c three \\ d four"), (19, "1", ""),
    ]
    assert [x.start for x in r.regions] == [8, 12, 16, 24, 28, 40, 44, 52, 60]
    assert [x.end for x in r.regions] == [12, 16, 24, 28, 40, 44, 52, 60, 80]     # each runs to the next cue
    assert r.named == 5                                                    # the blank slides have no words
    # the written set: one clip per cue, every note kept, the track flagged for AbleSet
    xml = als.read_als(r.out)
    t = als.find_track(xml, "lyrics midi +LYRICS", "MidiTrack").body(xml)
    assert t.count("<MidiClip ") == 9
    assert t.count('<MidiKey Value="18" />') == 2 and t.count('<MidiKey Value="19" />') == 7
    assert 'Name Value="first line"' in t and 'Name Value="old"' not in t
    assert als.find_track(xml, "Drums", "MidiTrack")                      # other tracks untouched


def test_lines_option_and_track_choice(service):
    tmp, playlist = service
    make_set(tmp / "svc.als", [clip(0, 0, 40, [(0, 18, 2), (4, 19, 2)])], name="Lyrics +LYRICS")
    r = lyric_regions.convert(tmp / "svc.als", playlist, write=False, lines="1")
    assert r.track == "Lyrics +LYRICS" and r.out is None
    assert names(r)[1] == (19, "2", "a one b two")                          # forced one line
    assert r.xml.count("+LYRICS +LYRICS") == 0                             # already flagged: not flagged twice
    with pytest.raises(KeyError, match="no MIDI track called 'nope'"):
        lyric_regions.convert(tmp / "svc.als", playlist, track="nope", write=False)


def test_cues_that_dont_match_the_playlist_are_reported(service):
    tmp, playlist = service
    make_set(tmp / "svc.als", [clip(0, 0, 100, [
        (0, 18, 1), (4, 19, 2), (8, 19, 40),               # slide 40: Song One has 4
        (20, 18, 5),                                       # item 5: the playlist has 2
        (24, 19, 1),
    ])])
    r = lyric_regions.convert(tmp / "svc.als", playlist, write=False)
    text = "\n".join(r.problems)
    assert "slide 40 is past the end of 'Song One' (4 slides)" in text
    assert "playlist item 5 doesn't exist (the playlist has 2)" in text
    assert "'Song One': 2 slide(s) with words are never cued (3, 4)" in text
    assert "playlist item 2 'Song Two' has no note-18 cue" in text
    assert names(r)[2] == (19, "40", "")                      # still a clip, so the MIDI isn't lost


def test_a_track_without_item_cues_says_so(service):
    tmp, playlist = service
    make_set(tmp / "svc.als", [clip(0, 0, 40, [(0, 19, 1), (4, 19, 2)])])
    with pytest.raises(ValueError, match="no note-18 cues"):
        lyric_regions.convert(tmp / "svc.als", playlist, write=False)


def test_a_presentation_the_playlist_lacks_is_looked_for_in_a_folder(tmp_path):
    one, arrs = pro(10, "Song One", [("Blank", [""]), ("1L Verse", ["words"])],
                    [("Main 1L", ["Blank", "1L Verse"])])
    playlist = tmp_path / "p.proplaylist"
    pro_playlist.write(playlist, "S", [pro_playlist.Item("Song One", "Song One.pro", b"", arrs[0])], "file:///L")
    make_set(tmp_path / "s.als", [clip(0, 0, 16, [(0, 18, 1), (4, 19, 2)])])
    r = lyric_regions.convert(tmp_path / "s.als", playlist, write=False)
    assert "Song One.pro isn't in the playlist" in r.problems[0] and "--pro-dir" in r.problems[0]
    folder = tmp_path / "pro"
    folder.mkdir()
    (folder / "Song One.pro").write_bytes(one)
    r = lyric_regions.convert(tmp_path / "s.als", playlist, pro_dir=folder, write=False)
    assert r.problems == [] and names(r)[1] == (19, "2", "words")


def test_a_split_clip_counts_only_the_notes_that_play():
    """Live's Split keeps every note in both halves; only the part between the markers plays."""
    notes = [(8, 19, 1), (16, 19, 2), (24, 19, 3), (32, 19, 4)]
    first = clip(100, 8, 116, notes, loop_end=24)            # plays notes at 8 and 16
    second = clip(116, 24, 132, notes, loop_end=40)          # plays notes at 24 and 32
    xml = '<Tracks>' + first + second + '</Tracks>'
    cues, end = lyric_regions.read_cues(xml)
    assert [(c.beat, c.number) for c in cues] == [(100, 1), (108, 2), (116, 3), (124, 4)]


# ------------------------------------------------------------------------- one song
@pytest.fixture
def one_song(tmp_path):
    data, _ = pro(10, "Song One",
                  [("Blank", [""]), ("Verse", ["first line", "second line"]), ("Chorus", ["up\ndown"])],
                  [("Main", ["Blank", "Verse", "Chorus"]), ("Short 2L", ["Blank", "Chorus"])])
    path = tmp_path / "Song One.pro"
    path.write_bytes(data)
    return tmp_path, path


def test_one_song_needs_a_pro_and_no_item_cues(one_song):
    tmp, path = one_song
    make_set(tmp / "s.als", [clip(0, 0, 20, [(4, 19, 1), (8, 19, "2.99999976"), (12, 19, 3), (16, 19, 4)])])
    entry = lyric_regions.pro_entry(path)
    r, = lyric_regions.convert_song(tmp / "s.als", [lyric_regions.Job(entry)])
    assert r.problems == [] and (r.cues, r.slides) == (4, 4)
    # a fractional velocity is cut, not rounded, as Live sends it; what's written is left as it was
    assert names(r) == [(19, "1", ""), (19, "2.99999976", "first line"), (19, "3", "second line"), (19, "4", "up down")]
    assert r.out == tmp / "s + AbleSet lyrics.als"
    xml = als.read_als(r.out)
    t = als.find_track(xml, "lyrics midi +LYRICS", "MidiTrack").body(xml)
    assert t.count("<MidiClip ") == 4 and '<MidiKey Value="18" />' not in t
    assert 'Name Value="old"' in als.read_als(tmp / "s.als")                 # the original is untouched


def test_one_song_takes_the_arrangement_asked_for(one_song):
    tmp, path = one_song
    make_set(tmp / "s.als", [clip(0, 0, 12, [(0, 19, 1), (4, 19, 2)])])
    r, = lyric_regions.convert_song(tmp / "s.als", [lyric_regions.Job(lyric_regions.pro_entry(path, "Short 2L"))],
                                    write=False)
    assert names(r)[1] == (19, "2", "up \\ down") and r.out is None and r.slides == 2
    with pytest.raises(KeyError, match="nope"):
        lyric_regions.pro_entry(path, "nope")


def two_songs(tmp):
    """Two songs on one track: the first already labelled (a clip each), the second one long clip."""
    done = [clip(0, 0, 4, [(0, 18, 1)]).replace('Value="old"', 'Value=""'),
            clip(4, 0, 8, [(0, 19, 2)]).replace('Value="old"', 'Value="keep &amp; hold"')]
    make_set(tmp / "s.als", done + [clip(16, 0, 40, [(0, 18, 2), (4, 19, 2), (8, 19, 3)])])


def test_one_song_in_a_set_with_several_leaves_the_others_as_they_were(one_song):
    tmp, path = one_song
    two_songs(tmp)
    r, = lyric_regions.convert_song(tmp / "s.als", [lyric_regions.Job(lyric_regions.pro_entry(path))],
                                    song=2, write=False)
    assert names(r) == [(18, "1", ""), (19, "2", "keep & hold"), (18, "2", ""),
                        (19, "2", "first line"), (19, "3", "second line")]
    assert r.cues == 2
    found = lyric_regions.scan(tmp / "s.als")
    assert [(s["song"], s["cues"]) for s in found["tracks"][0]["songs"]] == [(1, 1), (2, 2)]
    assert found["beats_per_bar"] == 4 and found["locators"] == []


def test_one_song_can_be_picked_by_where_it_is(one_song):
    tmp, path = one_song
    make_set(tmp / "s.als", [clip(0, 0, 40, [(0, 19, 1), (8, 19, 2), (16, 19, 3), (24, 19, 4)])])
    job = lyric_regions.Job(lyric_regions.pro_entry(path))
    r, = lyric_regions.convert_song(tmp / "s.als", [job], start=8, end=24, write=False)
    assert [x.name for x in r.regions] == ["", "first line", "second line", ""] and r.cues == 2
    with pytest.raises(ValueError, match="no slide cues"):
        lyric_regions.convert_song(tmp / "s.als", [job], start=100, write=False)
    with pytest.raises(ValueError, match="there's no song 1"):
        lyric_regions.convert_song(tmp / "s.als", [job], song=1, write=False)


def test_one_song_names_a_one_line_and_a_two_line_track_together(one_song):
    tmp, path = one_song
    make_set(tmp / "s.als", [clip(0, 0, 12, [(0, 19, 4)])])
    xml = als.read_als(tmp / "s.als")
    first = als.find_track(xml, "lyrics midi", "MidiTrack")
    second = first.body(xml).replace("lyrics midi", "lyrics 2L")
    als.write_als(tmp / "s.als", xml[:first.end] + second + xml[first.end:])
    jobs = [lyric_regions.Job(lyric_regions.pro_entry(path), "lyrics midi"),
            lyric_regions.Job(lyric_regions.pro_entry(path, lines="2"), "lyrics 2L")]
    a, b = lyric_regions.convert_song(tmp / "s.als", jobs)
    assert (a.regions[0].name, b.regions[0].name) == ("up down", "up \\ down")
    out = als.read_als(a.out)
    assert als.find_track(out, "lyrics midi +LYRICS") and als.find_track(out, "lyrics 2L +LYRICS")
    with pytest.raises(ValueError, match="picked twice"):
        lyric_regions.convert_song(tmp / "s.als", [jobs[0], jobs[0]], write=False)


def test_one_song_from_a_playlist_item_and_the_original_is_never_replaced(service):
    tmp, playlist = service
    make_set(tmp / "s.als", [clip(0, 0, 12, [(0, 19, 2), (4, 19, 9)])])
    job = lyric_regions.Job(lyric_regions.item_entry(playlist, 2))
    r, = lyric_regions.convert_song(tmp / "s.als", [job], write=False)
    assert r.regions[0].name == "a one \\ b two" and "past the end" in r.problems[0]
    with pytest.raises(ValueError, match="doesn't exist"):
        lyric_regions.item_entry(playlist, 3)
    with pytest.raises(ValueError, match="can't replace the original"):
        lyric_regions.convert_song(tmp / "s.als", [job], out=tmp / "s.als")


def test_notes_that_arent_cues_are_reported(one_song):
    tmp, path = one_song
    make_set(tmp / "s.als", [clip(0, 0, 12, [(0, 19, 2), (4, 19, 3, False), (6, 60, 100)])])
    r, = lyric_regions.convert_song(tmp / "s.als", [lyric_regions.Job(lyric_regions.pro_entry(path))], write=False)
    assert any("1 note(s) that aren't ProPresenter cues" in p for p in r.problems)


def test_the_tools_tab_reads_previews_and_writes(one_song):
    from bridgework import tools
    tmp, path = one_song
    make_set(tmp / "s.als", [clip(0, 0, 12, [(0, 19, 2), (4, 19, 3)])])
    found = tools.read_set({"path": f"'{tmp / 's.als'}'"})                # a quoted path, as Terminal gives it
    assert [(t["name"], t["cues"]) for t in found["tracks"]] == [("lyrics midi", 2)]
    assert [a["name"] for a in tools.read_source({"path": str(path)})["arrangements"]] == ["Main", "Short 2L"]
    body = {"set": found["path"], "source": str(path), "scope": "one", "tracks": [{"track": "lyrics midi"}]}
    seen = tools.preview(body)
    assert not seen["exists"] and not Path(seen["out"]).exists()
    assert [r["text"] for r in seen["tracks"][0]["rows"]] == ["first line", "second line"]
    assert Path(tools.write(body)["wrote"]).is_file() and tools.preview(body)["exists"]
    with pytest.raises(ValueError, match="needs its .proplaylist"):
        tools.preview(dict(body, scope="set"))
    with pytest.raises(ValueError, match="isn't a .als"):
        tools.read_set({"path": str(path)})
    (tmp / "bad.pro").write_bytes(b"\xff\xff\xff")
    with pytest.raises(ValueError):
        tools.read_source({"path": str(tmp / "bad.pro")})
