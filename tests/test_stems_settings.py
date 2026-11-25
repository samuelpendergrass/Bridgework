import re

import pytest

from bridgeworks import als, app
from bridgeworks import song_import as si
from bridgeworks import song_lyrics


@pytest.fixture(autouse=True)
def defaults():
    yield
    si.configure({})
    song_lyrics.NOTES.update({"slide": 19, "item": 18})


def test_saved_auxes_and_rules_replace_the_built_in_ones():
    si.configure({"auxes": ["Drums", "Keys"], "aux_aliases": {"Percussion": "Drums"},
                  "stem_rules": [{"pattern": "kick", "aux": "Drums", "check": False}]})
    assert si.AUXES == ["Drums", "Keys"]
    assert si.canon_aux("Percussion") == "Drums" and si.canon_aux("Strings") is None
    assert si.RULES == [("kick", "Drums", False)]
    si.configure({})
    assert si.AUXES == si.DEFAULT_AUXES and si.canon_aux("Strings") == "Strings / Organ"


def test_bad_aux_and_rule_lists_are_refused():
    for bad in ([], ["A", "a"], ["A", " "], [str(i) for i in range(13)]):
        with pytest.raises(ValueError):
            si.clean_auxes(bad)
    with pytest.raises(ValueError):
        si.clean_rules([{"pattern": "("}], ["A"])
    with pytest.raises(ValueError):
        si.clean_rules([{"pattern": "x", "aux": "Nope"}], ["A"])


def test_renaming_an_aux_keeps_old_names_working():
    names, aliases, rules = app.clean_auxes_setting(
        [{"name": "Drums", "was": "Percussion"}, {"name": "Piano", "was": "Piano"}],
        [{"pattern": "perc", "aux": "Drums"}], [], {})
    assert names == ["Drums", "Piano"] and aliases == {"Percussion": "Drums"} and rules == [("perc", "Drums", False)]
    names, aliases, _ = app.clean_auxes_setting([{"name": "Beats", "was": "Drums"}, {"name": "Piano", "was": "Piano"}],
                                                [], [], aliases)
    assert aliases == {"Percussion": "Beats", "Drums": "Beats"}


def test_midi_notes_are_checked():
    assert app.clean_midi({"slide": "20", "item": 5}) == {"slide": 20, "item": 5}
    for bad in ({"slide": 128, "item": 1}, {"slide": "x", "item": 1}, {"slide": 3, "item": 3}):
        with pytest.raises(ValueError):
            app.clean_midi(bad)


def test_cue_clips_use_the_chosen_note():
    song_lyrics.NOTES["item"] = 33
    clip = song_lyrics.note_clip(0, 4, "x", song_lyrics.NOTES["item"], 2, 0)
    assert '<MidiKey Value="33" />' in clip


def test_sets_get_one_return_track_per_aux(tmp_path):
    import pathlib
    tpl = next(pathlib.Path(__file__).parent.glob("**/Template.als"), None)
    if tpl is None:
        pytest.skip("no template in the tests")
    xml = si.use_template(als.read_als(tpl))
    n = len([t for t in als.tracks(xml) if t.kind == "ReturnTrack"])
    si.AUXES[:] = si.DEFAULT_AUXES[:n - 2]
    ids = si._Ids(xml)
    small = ids.finish(si._rename_returns(xml, ids))
    tracks = list(als.tracks(small))
    assert len([t for t in tracks if t.kind == "ReturnTrack"]) == n - 2
    assert {len(re.findall("<TrackSendHolder ", t.body(small))) for t in tracks} == {n - 2}
    si.AUXES[:] = si.DEFAULT_AUXES[:n]
    ids = si._Ids(small)
    big = ids.finish(si._fit_returns(small, ids))
    tracks = list(als.tracks(big))
    assert len([t for t in tracks if t.kind == "ReturnTrack"]) == n
    assert {len(re.findall("<TrackSendHolder ", t.body(big))) for t in tracks} == {n}
    found = re.findall(r'<(?:AutomationTarget|ModulationTarget) Id="(\d+)"', big)
    assert len(found) == len(set(found))
