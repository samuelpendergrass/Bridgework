"""The list of commands the chat's model fills in (commands.py), with a stand-in for the model."""
from bridgework import add_section, alt_intro, borrow, chat, commands, dynamics, instrumental, versions
from test_actions import _day, _plan, root  # noqa: F401
from test_chat import HAIL, _plays, _say, _weekend, model  # noqa: F401

import pytest

SONG = {"song": HAIL}


@pytest.fixture
def unheard(monkeypatch):
    """No wording the phrase steps know, so what's said gets to the model."""
    for m in (add_section, alt_intro, borrow, dynamics, instrumental):
        monkeypatch.setattr(m, "wanted", lambda *a: False)
    monkeypatch.setattr(versions, "wanted", lambda *a: "")


def _asks(t):
    return [a["label"] for a in t.get("ask", [])]


def test_each_command_says_what_it_does_and_its_blanks():
    for c in commands.COMMANDS:
        p = c["parameters"]
        assert c["title"] and c["description"] and set(p["required"]) <= set(p["properties"])
        assert all(x.get("description") or x.get("enum") for x in p["properties"].values()), c["name"]
    assert len(commands.BY) == len(commands.COMMANDS)


def test_a_command_makes_the_change(root, model, unheard):  # noqa: F811
    c = chat.Chat(root)
    for said, name, blanks, plays in (
            ("hail, finish after ch2", "play_from", {"end": "Chorus 2"}, [1, 2, 3, 4]),
            ("hail from the bridge", "play_from", {"start": "Bridge"}, [6, 7, 8]),
            ("hail bridge twice", "repeat_section", {"section": "Bridge"}, [1, 2, 3, 4, 5, 6, 6, 7, 8]),
            ("hail without verse 2", "leave_out", {"sections": ["3 Verse 2"]}, [1, 2, 4, 5, 6, 7, 8]),
            ("hail from ch1 to the bridge", "leave_out", {"jump_from": "Chorus 1", "jump_to": "Bridge"}, [1, 2, 6, 7, 8]),
            ("hail v1 bridge bridge ending", "set_order", {"sections": ["Verse 1", "Bridge", "Bridge", "Ending"]}, [1, 6, 6, 8]),
            ("hail as a tag from the bridge", "play_from", {"tag": True, "start": "Bridge"}, [6, 7, 8])):
        model.says = [(name, {**SONG, **blanks})]
        t = _say(c, said)
        assert t["change"]["sections"] == plays, (said, t)
        c.clear()


def test_a_blank_nobody_said_is_asked_for(root, model, unheard):  # noqa: F811
    c = chat.Chat(root)
    model.says = [("add_section", {**SONG, "kind": "Turnaround", "after": "Chorus 2", "made_from": "Instrumental", "bars": "first 2"})]
    t = _say(c, "a turnaround once we finish ch2 on hail")              # the model made up where its music is from
    assert t["text"].startswith("Which section should the turnaround after Chorus 2 use?") and "Bridge" in _asks(t)
    model.says = []
    assert "only some of its bars" in _say(c, "Bridge")["text"]           # and the rest is asked without it
    c.clear()
    model.says = [("new_intro", {**SONG, "made_from": "Bridge"})]
    assert _say(c, "hail should come in huge")["text"].startswith("Which part of Hail should the intro use?")
    c.clear()
    model.says = [("play_from", {**SONG, "tag": True, "start": "Verse 1", "end": "Verse 1"})]
    assert _say(c, "only tag hail")["text"].startswith("Where should the Hail tag start?")
    c.clear()
    model.says = [("make_shorter", {**SONG, "length": "1 minute"})]
    t = _say(c, "hail in a minute")
    assert t["cut"] and "change" not in t


def test_when_it_could_be_two_things_it_asks(root, model, unheard):  # noqa: F811
    c = chat.Chat(root)
    model.says = [("not_sure", {"question": "What should be bigger?", "choices": ["Add a big intro", "Use Chorus 1 dynamics for Verse 1"]})]
    t = _say(c, "make hail bigger")
    assert t["text"] == "What should be bigger?" and _asks(t) == ["Add a big intro", "Use Chorus 1 dynamics for Verse 1"] and "change" not in t


def test_a_section_picked_from_the_list_is_that_one_whatever_its_called_now(root, model, unheard):  # noqa: F811
    _weekend(root, ["Verse 1", {"name": "Chorus", "audio": 7}, "Bridge", "Ending"])     # its only chorus is the song's third
    c = chat.Chat(root)
    model.says = [("leave_out", {**SONG, "sections": ["Chorus 3"]})]
    t = _say(c, [{"text": "take "}, {"section": 7, "name": "Chorus 3", "song": HAIL}, {"text": " out"}])
    assert _plays(t["change"]) == ["Verse 1", "Bridge", "Ending"]


def test_an_order_keeps_what_was_set_up_unless_they_want_a_whole_new_one(root, model, unheard):  # noqa: F811
    _weekend(root, [{"name": "Verse 1", "audio": 3, "lyrics": 1}, "Chorus", "Bridge", "Ending"])
    c = chat.Chat(root)
    model.says = [("set_order", {**SONG, "sections": ["Verse 1", "Chorus 1", "Ending"]}), ("leave_out", {**SONG, "sections": ["Bridge"]})]
    t = _say(c, "hail without the bridge")
    assert t["change"]["sequence"][0]["lyrics"] == 1 and len(t["change"]["sequence"]) == 3


def test_a_day_names_the_next_service_on_it(root):  # noqa: F811
    _plan(root, "Youth", [("z", "Hail", "C")], _day(4))
    import datetime
    day = lambda n: f"{datetime.date.fromisoformat(_day(n)):%A}"
    look = lambda text: chat.look_up(root, text, {}, [], "", lambda *a, **k: None)[1]["service"]
    assert look(f"short hail {day(4)}").startswith("Youth/") and look(f"short hail {day(2)}").startswith("Sunday/")


def test_a_blank_that_says_the_opposite_of_the_message_is_put_right(root):  # noqa: F811
    for text, name, args, want in [
            ("finish on chorus 2", "play_from", {"start": "Chorus 2", "end": "Chorus 2", "tag": True}, ("play_from", {"end": "Chorus 2"})),
            ("be done once we've sung the bridge", "play_from", {"start": "Bridge", "end": "Ending"}, ("play_from", {"end": "Bridge"})),
            ("start at verse 2 and end on chorus 2", "play_from", {"start": "Verse 2", "end": "Chorus 2"}, None),
            ("pick it up at the bridge", "play_from", {"start": "Bridge"}, None),
            ("use chorus 2 as a tag and end on it", "play_from", {"start": "Chorus 2", "tag": True}, None),
            ("walk in on the vamp and then everything else like normal", "play_from", {"start": "Vamp"}, ("new_intro", {"made_from": "Vamp"})),
            ("a turnaround leading into the bridge", "add_section", {"kind": "Turnaround", "after": "Bridge"}, ("add_section", {"kind": "Turnaround", "before": "Bridge"})),
            ("a turnaround after the bridge, into chorus 4", "add_section", {"kind": "Turnaround", "after": "Bridge"}, None)]:
        assert commands.settled(root, {}, name, args, text, []) == (want or (name, args)), text


def test_the_order_of_the_songs_isnt_a_songs_order(root, model, unheard):  # noqa: F811
    c = chat.Chat(root)
    model.says = [("set_order", {**SONG, "sections": [HAIL]})]
    t = _say(c, [{"text": "move all hail to the top"}])
    assert t["text"] == chat.CANT["order"] and not t.get("change")


def test_a_section_that_repeats_isnt_one_stretch(root, model, unheard):  # noqa: F811
    c = chat.Chat(root)
    model.says = [("play_from", {**SONG, "start": "Bridge"}), ("set_order", {**SONG, "sections": ["Bridge", "Bridge", "Ending"]})]
    assert _plays(_say(c, [{"text": "all hail king jesus from the bridge, bridge again, and out"}])["change"]) == ["Bridge", "Bridge", "Ending"]


def test_only_the_first_bridge_keeps_it(root):  # noqa: F811
    _weekend(root, ["Verse 1", "Chorus", "Bridge", "Chorus", "Ending"])
    got = chat.missed(root, {"song": HAIL}, "no ending and only the first chorus", part=["Ending"], song=HAIL)
    assert "keep Chorus 1" in got and '["Chorus 3", "Ending"]' in got, got


def test_where_an_intro_goes_isnt_what_its_made_of(root, model, unheard):  # noqa: F811
    c = chat.Chat(root)
    model.says = [("new_intro", {**SONG, "made_from": "Verse 1"})]
    t = _say(c, [{"text": "I'd love hail to kick off huge before verse 1"}])
    assert not t.get("change") and "should the intro use" in t["text"]


def test_borrowed_bars_can_go_on_the_end(root, model, unheard):  # noqa: F811
    c = chat.Chat(root)
    model.says = [("borrow_bars", {**SONG, "made_from": "Bridge", "bars": "last 2", "into": "Verse 1", "place": "end"})]
    t = _say(c, [{"text": "drop the last two bars of the bridge on the end of verse 1 in hail"}])
    assert "in the last 2 bars" in t["change"]["what"], t["change"]["what"]


def test_repeating_one_of_several_asks_which(root, model, unheard):  # noqa: F811
    _weekend(root, ["Verse 1", "Chorus", "Bridge", "Chorus", "Ending"])
    c = chat.Chat(root)
    model.says = [("repeat_section", {**SONG, "section": "Chorus 1"}), ("repeat_section", {**SONG, "section": "Chorus 3"})]
    t = _say(c, [{"text": "hail, do the chorus one more time"}])
    assert not t.get("change") and len(t["ask"]) == 2
    assert _plays(_say(c, t["ask"][1]["send"])["change"]) == ["Verse 1", "Chorus 1", "Bridge", "Chorus 3", "Chorus 3", "Ending"]


def test_play_them_like_that_is_for_the_model():
    assert not dynamics.wanted("verses 1 and 2 feel thin, have the band play them how they play verse 3")
    assert dynamics.wanted("play verse 1 with verse 3's feel")
