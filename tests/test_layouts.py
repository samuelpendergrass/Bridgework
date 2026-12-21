"""Slide layouts: Default is the chunks (tapped), others group its chunks and follow its timing."""
from bridgework import lyric_text as lt

ONE = ["a one", "b two", "c three", "d four"]


def _block(**layouts):
    return lt.Block("VERSE 1", ONE, {"Default": ONE, **layouts})


def test_a_layout_slide_shows_with_the_chunk_its_first_line_comes_from():
    b = _block(Mine=["a one\nb two", "c three\nd four"])
    assert lt.layout_offsets(b, [0.0, 4.0, 8.0, 12.0], "Mine") == [0.0, 8.0]
    b = _block(Mine=["a one", "b two\nc three", "d four"])
    assert lt.layout_offsets(b, [0.0, 4.0, 8.0, 12.0], "Mine") == [0.0, 4.0, 12.0]


def test_a_slide_that_does_not_start_at_a_chunk_has_no_time():
    b = _block(Mine=["a one\nb two", "words nobody tapped", "d four"])
    assert lt.layout_offsets(b, [0.0, 4.0, 8.0, 12.0], "Mine") == [0.0, None, 12.0]


def test_layout_names_and_fallback():
    b = _block(Mine=["a one"])
    t = lt.LyricText("x", [b, lt.Block("CHORUS", ["z"], {"Default": ["z"]})], {}, False)
    assert lt.layout_names(t) == ["Default", "Mine"]
    assert lt.layout_of(b, "Mine") == "Mine" and lt.layout_of(t.blocks[1], "Mine") == "Default"
    assert lt.layout_of(b, "Gone") == "Default"


def test_default_layout_falls_back_to_the_default_chunks():
    t = lt.LyricText("x", [_block(Mine=["a one"])], {}, False, {"default_layout": "Mine"})
    assert lt.default_layout(t) == "Mine"
    t.timing["default_layout"] = "Gone"
    assert lt.default_layout(t) == "Default"
    t.timing = {}
    assert lt.default_layout(t) == "Default"


# ---- builds: steps, Español and ProPresenter follow a made layout; a service asks for one by name -------------
from pathlib import Path

from bridgework import song_import as si, spanish_lyrics as sl


def _song():
    secs = [si.Section("Count Off", 0), si.Section("Intro", 8), si.Section("Verse 1", 24), si.Section("Chorus", 40),
            si.Section("", 56)]
    return si.Song(Path("x"), "S", "C", 70, 4, [], secs, length=56)


def _text(default=None):
    v = lt.Block("VERSE 1", ["a", "b", "c", "d"], {"Default": ["a", "b", "c", "d"], "2 Line": ["a\nb", "c\nd"],
                                                   "Mine": ["a\nb\nc", "d"]})
    c = lt.Block("CHORUS", ["e", "f"], {"Default": ["e", "f"], "2 Line": ["e\nf"]})          # no "Mine" of its own
    timing = {"slides": {"2": [-1, 4, 8, 12], "3": [0, 8]}, "blank": {"1": 0}}
    if default:
        timing["default_layout"] = default
    sp = {"slides": {"VERSE 1": [{"en": x, "es": x.upper(), "state": "published"} for x in "abcd"],
                     "CHORUS": [{"en": x, "es": x.upper(), "state": "published"} for x in "ef"]}}
    return lt.LyricText("t", [v, c], {"1": None, "2": "VERSE 1", "3": "CHORUS"}, True, timing, spanish=sp)


def test_steps_follow_a_made_layout_and_a_section_without_it_shows_its_chunks():
    song, text = _song(), _text()
    st = lt.steps(song, text, si.straight_through(song), "Mine")
    assert [s.text for s in st if s.block] == ["a\nb\nc", "d", "e", "f"]
    assert [s.time for s in st if s.block][:2] == [23, 36]      # the chunk each slide starts at: a (-1+24) and d


def test_a_service_pick_is_matched_per_song():
    text = _text(default="Mine")
    assert lt.resolve_layout(text, "Mine") == "Mine" and lt.resolve_layout(text, "2 Line") == "2 Line"
    assert lt.resolve_layout(text, "@default") == "Mine"            # each song's own default
    assert lt.resolve_layout(text, "Gone") == "Mine"                # a layout this song doesn't have: its default
    assert lt.resolve_layout(_text(), "Gone") == "Default"
    assert lt.valid_layout_choice("Mine") and lt.valid_layout_choice("@default") and not lt.valid_layout_choice("") \
        and not lt.valid_layout_choice(" x") and not lt.valid_layout_choice(None)


def test_a_song_can_pick_its_own_layout_in_a_service():
    from bridgework import service
    plain, own = service.PlanItem("song", "A", "", "G", []), service.PlanItem("song", "B", "", "G", [], layout="Mine")
    assert service.pick_for(plain, "Default") == "Default" and service.pick_for(own, "Default") == "Mine"
    assert service.pick_for(service.PlanItem("song", "C", "", "G", [], layout=" "), "2 Line") == "2 Line"


def test_spanish_follows_a_made_layout():
    song, text = _song(), _text()
    st = lt.steps(song, text, si.straight_through(song), "Mine")
    assert sl.texts_for_steps(song, text, st, "Mine") == ["", "A\nB\nC", "D", "E", "F", ""]
    assert lt.layout_groups(text.blocks[0], "Mine") == [[0, 1, 2], [3]]


def test_propresenter_gets_a_group_and_an_arrangement_per_layout():
    from bridgework import pro_build
    text = _text()
    song = _song()
    arrs = pro_build.arrangements_for_song(song, text, [("Song", si.straight_through(song))], [])
    assert [a.name for a in arrs] == ["Song Default", "Song 2 Line", "Song Mine"]
    assert pro_build.arrangement_label("Song", "Mine") == "Song Mine" and pro_build.arrangement_label("Song Mine", "Mine") == "Song Mine"


def test_a_section_keeps_cues_of_its_own_in_a_layout_when_its_slides_dont_start_at_chunks():
    song, text = _song(), _text()
    text.blocks[0].slides["Mine"] = ["a", "b and more", "c\nd"]               # the second slide starts mid-chunk
    assert not lt.layout_aligned(text.blocks[0], "Mine") and lt.layout_aligned(text.blocks[1], "Mine")
    st = lt.steps(song, text, si.straight_through(song), "Mine")
    assert [s.text for s in st if s.block == "VERSE 1"] == ["a", "c\nd"]       # the chunk-timed slide only; the other has no time
    text.timing["own"] = {"Mine": {"VERSE 1": {"offsets": [0.0, 5.0, 9.0], "section": "2"}}}
    st = lt.steps(song, text, si.straight_through(song), "Mine")
    assert [(s.text, s.time) for s in st if s.block == "VERSE 1"] == [("a", 24), ("b and more", 29), ("c\nd", 33)]
    assert [s.text for s in st if s.block == "CHORUS"] == ["e", "f"]            # other sections still follow the chunks
    text.timing["own"]["Mine"]["VERSE 1"]["offsets"] = [0.0, 5.0]               # the layout changed since: not used
    assert lt.own_offsets(text, "Mine", "VERSE 1", 3) is None


def test_files_saved_with_the_old_layout_names_are_upgraded(tmp_path):
    import json
    from bridgework import shared
    f = tmp_path / "lyrics.json"
    f.write_text(json.dumps({"format": 1, "text": {"blocks": [{"name": "V", "lines": ["a"], "slides": {"1 Line": ["a"], "2 Line": ["a"]}}],
                                                   "timing": {"default_layout": "1 Line",
                                                              "blocks": {"V": {"offsets": [0], "two": {"0": 1}}}}}}))
    t = shared.upgrade(f, json.loads(f.read_text()))["text"]
    assert t["blocks"][0]["slides"] == {"Default": ["a"], "2 Line": ["a"]}
    assert "default_layout" not in t["timing"] and "two" not in t["timing"]["blocks"]["V"]


def test_a_2_line_track_comes_in_as_a_layout_where_it_holds_the_chunks_lines(monkeypatch):
    import types
    from bridgework import existing_lyrics as ex
    one = lt.LyricText("x", [lt.Block("VERSE", ["a", "b", "c"], {"Default": ["a", "b", "c"]}),
                             lt.Block("CHORUS", ["d", "e"], {"Default": ["d", "e"]})], {}, False)
    two = lt.LyricText("x", [lt.Block("2L VERSE", ["a", "b", "c"], {"Default": ["a\nb", "c"]}),
                             lt.Block("2L CHORUS", ["d", "x"], {"Default": ["d\nx"]})], {}, False)
    monkeypatch.setattr(ex, "text_and_left", lambda *a: (two, []))
    monkeypatch.setattr(ex, "read_presentation", lambda p: None)
    ex._add_layout(si.Song(Path("x"), "x", "C", 70.0, 4, [], [], length=8), one, types.SimpleNamespace(pro="x.pro", source="s"), "2 Line")
    assert one.blocks[0].slides["2 Line"] == ["a\nb", "c"]
    assert "2 Line" not in one.blocks[1].slides                 # different words: left to the chunks
    assert lt.layout_names(one) == ["Default", "2 Line"]
