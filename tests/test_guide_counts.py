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
