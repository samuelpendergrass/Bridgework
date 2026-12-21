"""The Español layout: Spanish slides grouped or timed on their own, and the Spanish track built from them."""
import re
from pathlib import Path
from types import SimpleNamespace

from bridgework import lyric_text as lt, service, song_import as si, spanish_lyrics as sl


def _song(tmp=None):
    secs = [si.Section("Count Off", 0), si.Section("Intro", 8), si.Section("Verse 1", 24), si.Section("Chorus", 40),
            si.Section("", 56)]
    return si.Song(Path(tmp or "x"), "S", "C", 70, 4, [], secs, length=56)


def _text(es_slides=None, own=None, default_layout=None, words=("A", "B", "C", "D")):
    v = lt.Block("VERSE 1", ["a", "b", "c", "d"], {"Default": ["a", "b", "c", "d"], "2 Line": ["a\nb", "c\nd"]})
    c = lt.Block("CHORUS", ["e", "f"], {"Default": ["e", "f"], "2 Line": ["e\nf"]})
    if es_slides is not None:
        v.slides[lt.ES] = es_slides
    timing = {"slides": {"2": [-1, 4, 8, 12], "3": [0, 8]}, "blank": {"1": 0}}
    if own:
        timing["own"] = {lt.ES: own}
    if default_layout:
        timing["default_layout"] = default_layout
    sp = {"slides": {"VERSE 1": [{"en": t, "es": w, "state": "published"} for t, w in zip("abcd", words)],
                     "CHORUS": [{"en": "e", "es": "E", "state": "published"}, {"en": "f", "es": "F", "state": "published"}]}}
    return lt.LyricText("t", [v, c], {"1": None, "2": "VERSE 1", "3": "CHORUS"}, True, timing, spanish=sp)


def _clips(song, text):
    out = sl.song_clips(song, text, si.straight_through(song), "Default", 56)
    return [(float(re.search(r'<CurrentStart Value="([^"]*)"', c).group(1)),
             re.search(r'<Name Value="([^"]*)"', c).group(1)) for c in out]


def test_a_song_without_changes_to_its_spanish_slides_has_no_layout_of_its_own():
    text = _text()
    assert not sl.has_layout(text)
    assert lt.ES not in lt.layout_names(_text(["A\nB", "C", "D"]))             # not one to pick for the English


def test_grouped_spanish_slides_show_when_their_first_chunk_does():
    song, text = _song(), _text(["A\nB", "C", "D"])
    assert sl.has_layout(text)
    # Verse 1's chunks start at 23, 28, 32, 36; the Chorus (not changed) follows its Default
    assert _clips(song, text) == [(23, "A \\ B"), (32, "C"), (36, "D"), (40, "E"), (48, "F")]


def test_unchanged_sections_follow_the_songs_default_layout():
    text = _text(["A", "B", "C", "D"], default_layout="2 Line")
    view = sl.layout_text(text)
    chorus = next(b for b in view.blocks if b.name == "CHORUS")
    assert chorus.slides[lt.ES] == ["E\nF"]                                   # made from the Spanish of the 2 Line slide


def test_a_slide_that_starts_mid_chunk_has_no_time_until_it_is_tapped():
    song = _song()
    text = _text(["A", "x\nB", "C", "D"])
    assert _clips(song, text) == [(23, "A"), (32, "C"), (36, "D"), (40, "E"), (48, "F")]       # "x B" isn't on until timed
    text = _text(["A", "x\nB", "C", "D"], own={"VERSE 1": {"offsets": [-1.0, 5.0, 8.0, 12.0], "section": "2"}})
    assert _clips(song, text) == [(23, "A"), (29, "x \\ B"), (32, "C"), (36, "D"), (40, "E"), (48, "F")]


def test_own_cues_move_the_spanish_slides_alone():
    song = _song()
    text = _text(["A\nB", "C", "D"], own={"VERSE 1": {"offsets": [0.0, 10.0, 14.0], "section": "2"}})
    assert _clips(song, text)[:3] == [(24, "A \\ B"), (34, "C"), (38, "D")]


def test_slides_without_spanish_show_nothing():
    song = _song()
    text = _text(["A\nB", "", "D"], words=("A", "B", "", "D"))
    assert [n for _t, n in _clips(song, text)][:2] == ["A \\ B", "D"]


def test_the_service_builds_the_spanish_track_from_the_spanish_slides(tmp_path):
    song = _song(tmp_path)
    lt.save(song, _text(["A\nB", "C", "D"]))
    ps = SimpleNamespace(song=song, placements=si.straight_through(song), start=100.0)
    lay = SimpleNamespace(songs=[ps])
    st = lt.steps(song, lt.load(song), ps.placements, "Default")
    per_song = [lt.as_cues(st, "Default")]
    clips = service.spanish_for(lay, "Default", per_song, {0: 156.0})
    got = [(float(re.search(r'<CurrentStart Value="([^"]*)"', c).group(1)), re.search(r'<Name Value="([^"]*)"', c).group(1))
           for c in clips]
    assert got == [(123, "A \\ B"), (132, "C"), (136, "D"), (140, "E"), (148, "F")]


def test_new_spanish_words_reach_slides_that_were_whole_chunks(tmp_path):
    song = _song(tmp_path)
    lt.save(song, _text(["A\nB", "C", "D"]))
    text = lt.load(song)
    text.spanish["slides"]["VERSE 1"][2]["es"] = "CC"                          # e.g. a review sheet was read
    lt.save(song, text)
    assert lt.load(song).blocks[0].slides[lt.ES] == ["A\nB", "CC", "D"]
    text = lt.load(song)
    text.blocks[0].slides[lt.ES][1] = "typed by hand"                          # reworded: stays as typed
    text.spanish["slides"]["VERSE 1"][2]["es"] = "CCC"
    lt.save(song, text)
    assert lt.load(song).blocks[0].slides[lt.ES][1] == "typed by hand"
