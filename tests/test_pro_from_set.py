"""pro_from_set: ProPresenter files from a set's lyric regions, with the cues numbered again (words are made up)."""
import pytest

from bridgework import als, lyric_regions as lr, pro_from_set as pf, pro_playlist
from bridgework.propresenter import parse_presentation, read_presentation
from test_lyric_regions import clip, make_set, msg, uid


def style(text):
    rtf = lambda t: "{\\rtf1\\ansi{\\fonttbl\\f0 Font;}\\f0 \n" + t + "}"
    u = lambda n: msg((1, uid(n)))
    return msg((3, "Style"), (2, u(99)), (9, b"\x18\x01"),
               (12, msg((1, msg((1, u(10)), (2, "Verse"))), (2, u(1)))),
               (12, msg((1, msg((1, u(11)), (2, "Blank"))), (2, u(2)))),
               (13, msg((1, u(1)), (5, msg((1, msg((3, rtf(text)))))))),
               (13, msg((1, u(2)), (5, msg((1, msg((3, rtf("")))))))))


S1, S2 = style("one line"), style("line one\\\nline two")


def region(at, end, name, velocity=99, note=19):
    return clip(at, 0, end, [(0, note, velocity)]).replace('Value="old"', f'Value="{name}"')


def cues(path, track="lyrics +LYRICS"):
    xml = als.read_als(path)
    body = als.find_track(xml, track, "MidiTrack").body(xml)
    return [(c.beat, c.note, c.number) for c in lr.read_cues(body)[0]], body


def test_one_song_builds_a_pro_from_the_words_and_their_order(tmp_path):
    make_set(tmp_path / "Mine.als", [region(8, 12, "charlie", 3), region(0, 4, "alpha", 77), region(4, 8, ""),
                                     region(12, 16, "delta \\ echo", 1)], name="lyrics +LYRICS")
    p, (pro, new) = pf.build(tmp_path / "Mine.als", S1, S2)
    assert not p.playlist and p.problems == [] and pro.name == "Mine (from set).pro"
    pres = read_presentation(pro)
    assert [s.text for s in pres.slides()] == ["alpha", "", "charlie", "delta\necho"]
    assert pres.arrangement().name == "Mine 2L" and pres.name == "Mine"
    assert cues(new)[0] == [(0, 19, 1), (4, 19, 2), (8, 19, 3), (12, 19, 4)]      # numbered again, where they were
    assert [r.name for r in lr.convert_song(new, [lr.Job(lr.pro_entry(pro))], write=False)[0].regions] \
        == ["alpha", "", "charlie", "delta \\ echo"]                              # and it reads back the same


def test_a_set_with_song_starts_builds_a_playlist(tmp_path):
    make_set(tmp_path / "Sunday.als", [region(0, 2, "", 9, 18), region(4, 8, "alpha"), region(8, 12, "bravo"),
                                       region(16, 18, "", 9, 18), region(20, 24, "charlie")], name="lyrics +LYRICS")
    p, (playlist, new) = pf.build(tmp_path / "Sunday.als", S1, S2, names=["First", "Second"], library_url="file:///L")
    assert p.playlist and playlist.name == "Sunday (from set).proplaylist"
    items = pro_playlist.items(playlist)
    assert [i.name for i in items] == ["First", "Second"]
    assert [s.text for s in parse_presentation(items[0].pro).slides_by_uuid(items[0].arrangement_uuid)] == ["alpha", "bravo"]
    assert cues(new)[0] == [(0, 18, 1), (4, 19, 1), (8, 19, 2), (16, 18, 2), (20, 19, 1)]
    assert lr.convert(new, playlist, write=False).problems == []


def test_a_set_with_only_locators_gets_song_starts_added(tmp_path):
    make_set(tmp_path / "s.als", [region(0, 8, "alpha"), region(8, 16, "bravo"), region(16, 24, "charlie")],
             name="lyrics +LYRICS")
    loc = "".join(f'<Locator Id="{i}"><Time Value="{t}" /><Name Value="{n}" /></Locator>'
                  for i, (t, n) in enumerate([(0, "One"), (16, "Two")]))
    xml = als.read_als(tmp_path / "s.als").replace("</Tracks>", f"</Tracks><Locators>{loc}</Locators>")
    als.write_als(tmp_path / "s.als", xml)
    p, (_, new) = pf.build(tmp_path / "s.als", S1, S2, library_url="file:///L")
    assert [s.name for s in p.songs] == ["One", "Two"]
    # no gap before either song: a quarter beat is made for each start
    assert cues(new)[0] == [(0, 18, 1), (0.25, 19, 1), (8, 19, 2), (15.75, 18, 2), (16, 19, 1)]
    assert cues(new)[1].count("<MidiClip ") == 5
    one, (pro, _) = pf.build(tmp_path / "s.als", S1, S2, one_song=True)
    assert not one.playlist and len(read_presentation(pro).slides()) == 3


def test_song_starts_on_another_track_are_renumbered_and_old_slide_cues_reported(tmp_path):
    make_set(tmp_path / "s.als", [region(4, 8, "alpha"), region(20, 24, "bravo")], name="lyrics +LYRICS")
    xml = als.read_als(tmp_path / "s.als")
    words = als.find_track(xml, "lyrics +LYRICS", "MidiTrack")
    starts = words.body(xml).replace("lyrics +LYRICS", "starts")
    a = starts.index("<MidiClip ")
    b = starts.rindex("</MidiClip>") + len("</MidiClip>")
    starts = starts[:a] + region(0, 2, "", 7, 18) + region(16, 18, "", 7, 18) + region(30, 31, "", 5) + starts[b:]
    als.write_als(tmp_path / "s.als", xml[:words.end] + starts + xml[words.end:])
    p, (_, new) = pf.build(tmp_path / "s.als", S1, S2, library_url="file:///L")
    assert len(p.songs) == 2 and any("'starts' also sends slide cues" in x for x in p.problems)
    assert [c for c in cues(new, "starts")[0] if c[1] == 18] == [(0, 18, 1), (16, 18, 2)]
    assert cues(new)[0] == [(4, 19, 1), (20, 19, 1)]


def test_more_slides_than_midi_can_count_is_refused(tmp_path):
    make_set(tmp_path / "s.als", [region(i, i + 1, f"w{i}") for i in range(128)], name="lyrics +LYRICS")
    with pytest.raises(ValueError, match="can only count to 127"):
        pf.build(tmp_path / "s.als", S1, S2)
    assert not list(tmp_path.glob("*.pro"))
