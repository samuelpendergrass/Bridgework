import json
from pathlib import Path

from tracksbuilder import app, service
from tracksbuilder import song_import as si


def _song(lib: Path, folder: str, arrangements: list) -> Path:
    f = lib / folder
    (f / si.OUTPUT_FOLDER).mkdir(parents=True)
    (f / "MultiTrack.als").write_bytes(b"")
    (f / si.OUTPUT_FOLDER / si.SETTINGS).write_text(json.dumps({"arrangements": arrangements}), encoding="utf-8")
    return f


class _Raw:
    def __init__(self, id, title, arrangement="Default", sequence=("Verse 1", "Chorus")):
        self.id, self.title, self.arrangement, self.sequence = id, title, arrangement, list(sequence)
        self.kind, self.key = "song", "G"


def test_a_saved_arrangement_picked_in_the_service_plays_its_current_order(tmp_path: Path):
    lib = tmp_path / "Library"
    _song(lib, "Center (Live)-Church Moments-G-66.00bpm",
          [{"name": "Short", "sequence": ["Intro", "Chorus", "Tag"]}])
    raw = [_Raw("1", "Center")]
    # picked when Short was still Intro, Chorus; the song's own copy wins
    state = {"songs": {"1": {"arrangement": {"name": "Short", "sequence": ["Intro", "Chorus"], "library": True}}}}
    items, _ = app.apply_state(raw, state)
    app.use_library_arrangements(lib, raw, items, state)
    assert items[0].arrangement == "Short"
    assert items[0].sequence == ["Intro", "Chorus", "Tag"]


def test_planning_center_arrangements_are_left_alone(tmp_path: Path):
    lib = tmp_path / "Library"
    _song(lib, "Center (Live)-Church Moments-G-66.00bpm", [{"name": "Default", "sequence": ["Tag"]}])
    raw = [_Raw("1", "Center")]
    items, _ = app.apply_state(raw, {})
    app.use_library_arrangements(lib, raw, items, {})
    assert items[0].sequence == ["Verse 1", "Chorus"]


def test_the_whole_song_is_called_complete_multitracks(tmp_path: Path):
    f = _song(tmp_path / "Library", "Center (Live)-Church Moments-G-66.00bpm", [])
    arrs = app.arrangements(f, "Center")
    assert arrs[0]["default"] and arrs[0]["label"] == "Center [Complete Multitracks]"
    assert arrs[0]["name"] == f.name          # the .pro and builds still use the folder name


def test_organ_goes_to_strings_and_organ_and_old_saved_routes_still_work(tmp_path: Path):
    f = _song(tmp_path / "Library", "Center (Live)-Church Moments-G-66.00bpm", [])
    s = json.loads((f / si.OUTPUT_FOLDER / si.SETTINGS).read_text())
    s["routes"] = {"Violins": "Strings"}                 # saved before the aux was renamed
    (f / si.OUTPUT_FOLDER / si.SETTINGS).write_text(json.dumps(s))
    song = si.Song(f, "Center", "G", 66.0, 4, [si.Stem("Organ", "Organ.wav"), si.Stem("Violins", "Violins.wav"),
                                                si.Stem("Keys", "Keys.wav")], [])
    si.route(song)
    assert [x.aux for x in song.stems] == ["Strings / Organ", "Strings / Organ", "Pad Keys"]
    assert si.canon_aux("Strings") == "Strings / Organ" and si.canon_aux("Nope") is None


def test_arrangement_labels():
    assert app.arrangement_label("Center", "Short") == "Center [Short]"
    for old in ("", "Straight through", "Complete Multitracks", "Center Complete Multitracks"):
        assert app.arrangement_label("Center", old) == "Center [Complete Multitracks]"


def test_song_sets_are_named_song_and_arrangement_and_older_vn_builds_still_count(tmp_path: Path):
    from tracksbuilder import cli
    f = _song(tmp_path / "Library", "Center (Live)-Church Moments-G-66.00bpm", [])
    tb = f / si.OUTPUT_FOLDER
    for n in ("Center v2.als", "Center v3.als", "Center - Short v1.als"):
        (tb / n).write_bytes(b"x")
    assert cli.song_set_name("Center") == "Center [Complete Multitracks]"
    assert cli.song_set_name("Center", "Short") == "Center [Short]"
    assert cli.find_song_build(f, "Center").name == "Center v3.als"              # before the change
    assert cli.find_song_build(f, "Center", "Short").name == "Center - Short v1.als"
    (tb / "Center [Complete Multitracks].als").write_bytes(b"x")
    (tb / "Center [Short].als").write_bytes(b"x")
    assert cli.find_song_build(f, "Center").name == "Center [Complete Multitracks].als"
    assert cli.find_song_build(f, "Center", "Short").name == "Center [Short].als"
    assert cli.find_song_build(f, "Center", "Long") is None
