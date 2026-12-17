"""A section name's own colour (song.json "colors", picked on the Song tab) and putting a download's section edits
back as they were (undo)."""
import pytest

from bridgework import pro_build
from bridgework import song_import as si


def test_a_songs_own_colour_wins_for_that_name_and_its_numbers():
    own = {"chorus": "#123456", "prechorus": "#abcdef"}
    assert pro_build.group_color("1L Chorus", own) == "#123456"
    assert pro_build.group_color("2L Chorus 2 (slides 1-2)", own) == "#123456"      # Chorus 2 has no colour of its own
    assert pro_build.group_color("1L Pre-Chorus", own) == "#ABCDEF"
    assert pro_build.group_color("1L Verse 1", own) == "#3375C6"                     # the church's default
    assert pro_build.group_color("1L Chorus") == "#BB274F"
    assert pro_build.group_color("1L Chorus", {"chorus": "red"}) == "#BB274F"        # not a colour: the default


def _song(tmp_path):
    from test_engine import _detected_song
    return _detected_song(tmp_path)


def test_a_downloads_section_edits_can_be_put_back(tmp_path):
    d = _song(tmp_path)
    detected = [(x.name, x.time) for x in si.read_multitracks(d).sections]
    si.edit_sections(d, {"op": "rename", "i": 0, "name": "Opening"})
    was = si.load_settings(d)["sections"]
    si.edit_sections(d, {"op": "rename", "i": 1, "name": "Middle"})
    si.edit_sections(d, {"op": "restore", "sections": was})                 # undo the second
    assert si.load_settings(d)["sections"] == was
    si.edit_sections(d, {"op": "restore", "sections": None})                # undo the first: as detected
    assert "sections" not in si.load_settings(d)
    assert [(x.name, x.time) for x in si.read_multitracks(d).sections] == detected
    with pytest.raises(ValueError, match="can't be put back"):
        si.edit_sections(d, {"op": "restore", "sections": {"base": [], "rows": [{"name": "", "time": 0}]}})
