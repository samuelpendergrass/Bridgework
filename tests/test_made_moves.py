"""Moving a song-without-tracks' sections (drag and drop, ← →, the Arrangements tab): each section keeps an id, so
what points at a section by its place in the song follows it."""
from bridgework import custom_tracks as ct
from bridgework import editor, made
from bridgework import lyric_text as lt
from bridgework import song_import as si

SECS = [{"name": "Verse 1", "bars": 8}, {"name": "Chorus", "bars": 8}, {"name": "Bridge", "bars": 4},
        {"name": "Ending", "bars": 2}]


def _song(tmp_path, count_in=1):
    lib = tmp_path / "Library"
    lib.mkdir()
    f, _ = made.create(lib, tmp_path / "cfg", {"title": "Moves", "key": "G", "bpm": 120, "count_in": count_in,
                                               "sections": SECS})
    return f


def _move(f, tmp_path, fn):
    old, before = made.load(f), si.read_multitracks(f)
    new = dict(old, sections=[dict(s) for s in old["sections"]])
    fn(new["sections"])
    made.update(f, tmp_path / "cfg", new)
    moves = made.section_moves(old, made.load(f))
    return moves, (editor.follow_made_moves(f, moves, before) if moves else [])


def test_every_section_gets_an_id_that_stays(tmp_path):
    f = _song(tmp_path)
    ids = [s["id"] for s in made.load(f)["sections"]]
    assert ids == ["s1", "s2", "s3", "s4"] and ids == [s["id"] for s in made.load(f)["sections"]]


def test_an_older_made_json_without_ids_reads_the_same_each_time(tmp_path):
    spec = made.clean({"title": "Old", "bpm": 100, "sections": SECS})
    assert [s["id"] for s in spec["sections"]] == [s["id"] for s in made.clean(spec)["sections"]]


def test_a_copy_gets_its_own_id_and_a_new_section_the_next_free_one(tmp_path):
    spec = made.clean({"title": "T", "bpm": 100, "sections": [{"name": "A", "bars": 4, "id": "s2"},
                                                              {"name": "A", "bars": 4, "id": "s2"}, {"name": "B", "bars": 4}]})
    assert [s["id"] for s in spec["sections"]] == ["s2", "s1", "s3"]


def test_section_moves(tmp_path):
    old = made.clean({"title": "T", "bpm": 100, "count_in": 1, "sections": SECS})
    same = made.clean(dict(old, sections=[dict(s, bars=s["bars"] + 1) for s in old["sections"]]))
    assert made.section_moves(old, same) is None                    # lengths changed: nothing points elsewhere
    moved = made.clean(dict(old, sections=[old["sections"][i] for i in (0, 2, 1, 3)]))
    assert made.section_moves(old, moved) == {0: 0, 1: 1, 2: 3, 3: 2, 4: 4}      # the count-in is 0
    gone = made.clean(dict(old, sections=[old["sections"][i] for i in (0, 2, 3)]))
    assert made.section_moves(old, gone) == {0: 0, 1: 1, 3: 2, 4: 3}
    no_ci = made.clean(dict(old, count_in=0))
    assert made.section_moves(old, no_ci) == {1: 0, 2: 1, 3: 2, 4: 3}


def test_lyrics_and_their_timing_follow_a_moved_section(tmp_path):
    f = _song(tmp_path)
    s = si.read_multitracks(f)
    blocks = [lt.Block("VERSE 1", ["la la"], {"1 Line": ["la la"]}), lt.Block("CHORUS", ["oh oh"], {"1 Line": ["oh oh"]}),
              lt.Block("BRIDGE", ["hey"], {"1 Line": ["hey"]})]
    lt.save(s, lt.LyricText("test", blocks, {"1": "VERSE 1", "2": "CHORUS", "3": "BRIDGE", "4": None}, False,
                            {"blank": {"4": 1.0}, "slides": {"3": [0.5]}}))
    moves, _ = _move(f, tmp_path, lambda secs: secs.insert(1, secs.pop(2)))      # the Bridge before the Chorus
    assert moves == {0: 0, 1: 1, 2: 3, 3: 2, 4: 4}
    text = lt.load(si.read_multitracks(f))
    assert text.mapping == {"1": "VERSE 1", "2": "BRIDGE", "3": "CHORUS", "4": None}
    assert text.timing["slides"] == {"2": [0.5]} and text.timing["blank"] == {"4": 1.0}


def test_arrangement_parts_chosen_by_hand_follow_and_a_deleted_ones_go_back_to_its_name(tmp_path):
    f = _song(tmp_path)
    cur = si.load_settings(f)
    cur["arrangements"] = [{"name": "Short", "sequence": [{"name": "Verse 1", "audio": 1},
                                                          {"name": "Chorus", "audio": 2, "lyrics": 3},
                                                          {"name": "Bridge", "audio": 3, "cue": 3}, "Ending"]}]
    si.save_settings(f, cur)
    _move(f, tmp_path, lambda secs: secs.insert(0, secs.pop(1)))                  # the Chorus first
    seq = si.load_settings(f)["arrangements"][0]["sequence"]
    assert seq[0] == {"name": "Verse 1", "audio": 2} and seq[1] == {"name": "Chorus", "audio": 1, "lyrics": 3}
    _move(f, tmp_path, lambda secs: secs.pop(2))                                  # the Bridge deleted
    seq = si.load_settings(f)["arrangements"][0]["sequence"]
    assert seq[1] == {"name": "Chorus", "audio": 1} and seq[2] == {"name": "Bridge"}   # its words and audio by name


def test_a_file_lined_up_by_sections_moves_with_them(tmp_path):
    f = _song(tmp_path)
    # count-in 4 beats, Verse 4-36, Chorus 36-68, Bridge 68-84, Ending 84-92
    ref = {"file": "Bridgework/Reference/song.wav", "offset": 0.0,
           "map": [[4, 36, 0.0, 16.0], [36, 68, 16.0, 32.0], [68, 84, 32.0, 40.0]]}
    ct.set_reference(f, ref)
    _move(f, tmp_path, lambda secs: secs.insert(1, secs.pop(2)))                  # Verse, Bridge, Chorus, Ending
    m = ct.reference(f)["map"]
    assert m == [[4.0, 36.0, 0.0, 16.0], [36.0, 52.0, 32.0, 40.0], [52.0, 84.0, 16.0, 32.0]]
