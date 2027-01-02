"""Who led a song, from what's written on it in Planning Center (bridgework/led.py)."""
import pytest

from bridgework import led, planning_center as pc

TEAM = [{"name": n, "position": p} for n, p in (("Robin Reed", "Vocals"), ("Mark Hill", "Vocals"), ("Ann Lee", "Vocals"), ("Nicole Fox", "Vocals"), ("Will Poe", "Vocals"), ("Bob Ray", "Drums"))]
REST = "\n\nDouble Chorus\nBridge Buildup\n\nListen to the click with The River. It's a tag but it flows right into Hail.\n\nI will create a big intro.\n\nIntro\n| E / / / | A / / C#m | E"


def test_a_part_to_a_line():
    text = "Lead: Robin\nAlto: Nikki (Below Robin)\nSoprano: Mark (Above Robin)\nTenor: Ann (Below Nikki)\nMelody: Izzy (Below Ann)"
    for team in (TEAM, []):
        got = led.read([("", text + REST)], team)
        assert got["who"] == ["Robin"] and got["sure"] and got["line"] == "Lead: Robin"
        assert got["parts"] == [["alto", ["Nikki"]], ["soprano", ["Mark"]], ["tenor", ["Ann"]], ["melody", ["Izzy"]]]
    assert led.read([("", REST)], TEAM)["who"] == []


@pytest.mark.parametrize("text, who, sure", [
    ("Robin lead, Mark & Ann bgv", ["Robin"], True), ("Robin (lead), Mark, Ann", ["Robin"], True), ("Lead: Robin, BGV: Mark, Ann", ["Robin"], True),
    ("Robin - lead\nMark - harmony", ["Robin"], True), ("Led by Robin with Mark and Ann", ["Robin"], True), ("Lead vocal Robin. Ann harmony", ["Robin"], True),
    ("Mark, Ann, Robin lead", ["Robin"], True), ("Robin and Mark lead", ["Robin", "Mark"], True), ("Lead: Robin (v1), Mark (v2)", ["Robin", "Mark"], True),
    ("LEAD: ROBIN\nALTO: ANN", ["Robin"], True), ("lead: robin", ["Robin"], True), ("Rob lead", ["Rob"], True), ("Lead: Nikki", ["Nikki"], True),
    ("Lead Vocals: Robin\nLead Guitar: Bob", ["Robin"], True), ("Robin leads, tag the chorus", ["Robin"], True), ("Robin", ["Robin"], True),
    ("V1 Robin, V2 Mark", ["Robin", "Mark"], False), ("Robin in E", ["Robin"], False), ("Alto: Ann\nMelody: Mark", ["Mark"], False),
    ("Robin/Mark/Ann", [], False), ("Lead: TBD", [], False), ("Guitar leads in", [], False), ("Ann harmony on the bridge", [], False), ("we will lead into prayer", [], False), ("", [], False)])
def test_said_other_ways(text, who, sure):
    got = led.read([("", text)], TEAM)
    assert (got["who"], got["sure"]) == (who, sure)


def test_a_category_that_says_so():
    assert led.read([("Leader", "Jo")], TEAM)["who"] == ["Jo"] and led.read([("Leader", "Jo")])["sure"]


def test_two_names_for_one_person():
    assert led.same("Nikki", "Nicole Fox") and led.same("Rob", "Robin Reed") and led.same("Robin R.", "Robin Reed")
    assert not led.same("Ann", "Mark Hill") and not led.same("Robin Hill", "Robin Reed")


def test_an_items_details_are_read_too():
    assert pc._plain_text("<p>Lead: Robin</p><p>Alto: Ann&nbsp;(Below Robin)<br>Big &amp; slow</p>") == "Lead: Robin\nAlto: Ann (Below Robin)\nBig & slow"
