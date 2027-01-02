"""How the Guide counts a bar in a Bridgework song: Full, or the bar in 1/2, 1/3 or 1/4 (one count each part), or
twos and threes for a meter that can't split evenly."""
from bridgework import made


def test_the_choices_each_meter_offers_and_its_usual_one():
    assert made.guide_group_options(6, 8) == ["3+3", "2+2+2", "full"]           # 1/2 (usual), 1/3, Full
    assert made.guide_group_options(9, 8) == ["3+3+3", "full"]
    assert made.guide_group_options(12, 8) == ["3+3+3+3", "6+6", "4+4+4", "full"]
    assert made.guide_group_options(7, 8) == ["2+2+3", "2+3+2", "3+2+2", "full"]
    assert made.guide_group_options(4, 4) == ["full", "2+2"]                    # Full (usual), 1/2
    assert made.guide_group_options(3, 4) == ["full"]
    assert made.guide_group_options(9, 4) == ["full", "3+3+3"]


def test_where_the_counts_go():
    six = {"numerator": 6, "denominator": 8}
    assert made.guide_ticks(six, 3.0) == [0.0, 1.5]                             # 1/2: "1, 2" on eighths 1 and 4
    assert made.guide_ticks(dict(six, guide_groups="2+2+2"), 3.0) == [0.0, 1.0, 2.0]
    assert made.guide_ticks(dict(six, guide_groups="full"), 3.0) == [0.0, 0.5, 1.0, 1.5, 2.0, 2.5]
    assert made.guide_ticks({"numerator": 7, "denominator": 8}, 3.5) == [0.0, 1.0, 2.0]    # not 1 through 7
    assert made.guide_ticks(six, 1.0) == [0.0]                                  # an odd short bar: its parts stop with it
    four = {"numerator": 4, "denominator": 4}
    assert made.guide_ticks(four, 4.0) == [0.0, 1.0, 2.0, 3.0]                  # Full, as before
    assert made.guide_ticks(dict(four, guide_groups="2+2"), 4.0) == [0.0, 2.0]  # 1/2: "1, 2" on beats 1 and 3


def test_a_song_keeps_its_choice_and_gets_the_usual_one_when_it_has_none_or_a_wrong_one():
    base = {"title": "T", "bpm": 120, "meter": "6/8", "sections": [{"name": "Verse", "bars": 4}]}
    assert made.clean(base)["guide_groups"] == "3+3"
    assert made.clean(dict(base, guide_groups="2+2+2"))["guide_groups"] == "2+2+2"
    assert made.clean(dict(base, guide_groups="2+2+3"))["guide_groups"] == "3+3"     # not a way to split 6/8
    assert made.clean(dict(base, meter="4/4"))["guide_groups"] == "full"
    assert made.clean(dict(base, meter="4/4", guide_groups="2+2"))["guide_groups"] == "2+2"


def test_a_new_meter_counts_the_guide_its_usual_way(tmp_path):
    lib = tmp_path / "Library"
    lib.mkdir()
    f, _ = made.create(lib, tmp_path / "cfg", {"title": "T", "bpm": 120, "meter": "4/4", "sections": [{"name": "Verse", "bars": 4}]})
    made.update(f, tmp_path / "cfg", dict(made.load(f), guide_groups="2+2"))
    assert made.load(f)["guide_groups"] == "2+2"
    spec = made.load(f)
    spec.pop("guide_groups")
    made.update(f, tmp_path / "cfg", dict(spec, numerator=12, denominator=8))
    assert made.load(f)["guide_groups"] == "3+3+3+3"                 # not the 4/4 song's choice
    made.update(f, tmp_path / "cfg", {"title": "T2"})                 # anything else keeps the choice
    assert made.load(f)["guide_groups"] == "3+3+3+3"


def test_a_full_count_past_the_recorded_numbers_is_said_in_groups():
    have = {str(k): None for k in range(1, 9)}
    say = lambda k, num, den, lib=have: " ".join(made.count_words(k, num, den, lib))
    assert say(9, 9, 8) == "1 2 3 2 2 3 3 2 3"
    assert say(12, 12, 8) == "1 2 3 2 2 3 3 2 3 4 2 3"
    assert say(8, 8, 8) == "1 2 3 4 5 6 7 8" and say(7, 7, 8) == "1 2 3 4 5 6 7"       # every number is there
    four = {str(k): None for k in range(1, 5)}
    assert say(7, 7, 8, four) == "1 2 2 2 3 2 3" and say(5, 5, 4, four) == "1 2 3 2 2"
    assert say(9, 9, 8, {"1": None, "2": None}) == "1 2 3 4 5 6 7 8 9"                  # can't be said either way


def test_the_song_tabs_full_count_says_the_groups_and_what_it_cant_say(tmp_path):
    import test_count_in as t
    spec = {"meter": "9/8", "guide_groups": "full", "full_count": True}
    (tmp_path / "a").mkdir()
    f, cfg = t._song(tmp_path / "a", {k: v for k, v in t.CUES.items() if k != "9"}, **spec)
    assert not [n for n in made.render(f, cfg) if "silent" in n]
    from bridgework import editor_song, song_import as si
    assert editor_song.song_payload(si.read_multitracks(f), write=False)["count_words"] == "2 3 2 2 3 3 2 3".split()
    (tmp_path / "b").mkdir()
    g, cfg = t._song(tmp_path / "b", {k: v for k, v in t.CUES.items() if k not in "39"}, **spec)
    assert any("has no “3”, “9”" in n for n in made.render(g, cfg))


def test_a_part_with_a_cue_of_its_own_is_counted_in_9_8_too(tmp_path):
    import test_count_in as t
    from bridgework import song_import as si
    f, cfg = t._song(tmp_path, meter="9/8")
    si.save_settings(f, dict(si.load_settings(f), guide_full_count=True))
    assert "couldn't" not in " ".join(made.ensure_cue_guide(si.read_multitracks(f), cfg, [["Intro", {"name": "Tag", "audio": "Chorus"}]]))
