"""How the Guide counts an x/8 bar in a Bridgework song: one count per group of eighths, not every eighth."""
from bridgework import made


def test_the_groupings_each_meter_offers_and_its_usual_one():
    assert made.guide_group_options(6, 8) == ["3+3", "2+2+2", "eighth"]
    assert made.default_guide_groups(6, 8) == "3+3"                    # "1, 2" on eighths 1 and 4
    assert made.default_guide_groups(12, 8) == "3+3+3+3"
    assert made.guide_group_options(7, 8) == ["2+2+3", "2+3+2", "3+2+2", "eighth"]
    assert made.guide_group_options(5, 8) == ["2+3", "3+2", "eighth"]
    assert made.guide_group_options(4, 4) == [] and made.default_guide_groups(4, 4) == ""


def test_where_the_counts_go():
    six = {"numerator": 6, "denominator": 8, "click_unit": "eighth", "guide_groups": "3+3"}
    assert made.guide_ticks(six, 3.0) == [0.0, 1.5]                    # 1 on eighth 1, 2 on eighth 4
    assert made.guide_ticks(dict(six, guide_groups="2+2+2"), 3.0) == [0.0, 1.0, 2.0]
    assert made.guide_ticks(dict(six, guide_groups="eighth"), 3.0) == [0.0, 0.5, 1.0, 1.5, 2.0, 2.5]
    seven = {"numerator": 7, "denominator": 8, "click_unit": "eighth", "guide_groups": "2+2+3"}
    assert made.guide_ticks(seven, 3.5) == [0.0, 1.0, 2.0]             # not 1 through 7
    assert made.guide_ticks(six, 1.0) == [0.0]                         # an odd short bar: the groups stop with it
    four = {"numerator": 4, "denominator": 4, "click_unit": "quarter"}
    assert made.guide_ticks(four, 4.0) == [0.0, 1.0, 2.0, 3.0]         # x/4 counts its beats, as before


def test_a_song_keeps_its_choice_and_gets_the_usual_one_when_it_has_none_or_a_wrong_one():
    base = {"title": "T", "bpm": 120, "meter": "6/8", "sections": [{"name": "Verse", "bars": 4}]}
    assert made.clean(base)["guide_groups"] == "3+3"
    assert made.clean(dict(base, guide_groups="2+2+2"))["guide_groups"] == "2+2+2"
    assert made.clean(dict(base, guide_groups="2+2+3"))["guide_groups"] == "3+3"     # not a 6/8 grouping
    assert "guide_groups" not in made.clean(dict(base, meter="4/4"))
