"""What a past set had, asked for in the chat: answered from the records, with no model. Every name in here is made up."""
import json

import pytest

from bridgework import chat, last_set, past, planning_center as pc
from bridgework import song_import as si
from test_actions import _day, root  # noqa: F401
from test_chat import HAIL, _say, church, model  # noqa: F401


def _song(mix=("Full band", "default", {"Bass": {"db": -3}, "Drums": {"on": False}}), layout="2 Line", lines=2, title="Hail", folder=HAIL, **more):
    return {"title": title, "folder": folder, "arrangement": "Full", "bpm": 72.0, "key": "C", "mix": dict(zip(("name", "from", "tracks"), mix)),
            "lyrics": layout and {"layout": layout, "lines": lines}, **more}


def _rec(root, date, songs, kind="Sunday", built=None, controller="Pads", people=()):  # noqa: F811
    d = root / "Services" / kind / f"{date} {kind} - Example" / "Records"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{built or date} 10-00-00.json").write_text(json.dumps({
        "format": 2, "record": 1, "built_at": f"{built or date}T10:00:00.000-06:00", "service": {"date": date, "dates": date, "days": [date], "service_type": kind},
        "controller": {"name": controller} if controller else None, "songs": songs, "people": list(people)}))


@pytest.fixture
def played(root, model):  # noqa: F811
    _rec(root, _day(-7), [_song(title="Other", folder="Other"), _song()])
    _rec(root, _day(-7), [_song(mix=("Later", "picked", {}))], built=_day(-5))                     # rebuilt after the day: not what was used
    _rec(root, _day(-14), [_song(mix=("", "service", {"Bass": {"db": 2}}), layout="Default", lines=1)], controller="")
    _rec(root, _day(-3), [_song(mix=("", "none", {}), layout=None)], kind="Youth")
    _rec(root, _day(2), [_song(mix=("To come", "picked", {}))])
    model.says = []
    return chat.Chat(root)


def test_the_three_questions(root, model, played):  # noqa: F811
    on = {"song": HAIL, "service": f"Sunday/{_day(2)} Sunday - Example"}
    d = past.day(_day(-7), _day(-7))
    t = _say(played, "what mix did we use last time we did this song?", on)
    assert t["text"] == f"Last time, on {d}, Hail had the “Full band” mix (its default then). The song doesn’t have that mix any more."
    assert t["table"]["head"] == ["When", "Mix", "Lyrics", "Controller"] and t["table"]["note"] == "That mix: Bass −3 dB, Drums off."
    assert [r[1:] for r in t["table"]["rows"]] == [["Full band", "2 Line", "Pads"], ["Made for that service", "Default (1 line)", "Keyboard only"]]
    assert _say(played, "did we use one or two line lyrics last time we did hail?", on)["text"] == f"Last time, on {d}, Hail had 2 Line lyrics."
    assert _say(played, "what controller did we use last time?", on)["text"] == f"You used Pads last time, on {d}."
    assert not model.asked                                                                       # none of it is the model's to work out


def test_it_follows_on_and_says_when_a_mix_was_changed(root, played):  # noqa: F811
    on = {"song": HAIL, "service": f"Sunday/{_day(2)} Sunday - Example"}
    folder = root / "Library" / HAIL
    si.save_settings(folder, {**si.load_settings(folder), "mixes": [{"name": "Full band", "tracks": {"Bass": {"db": -9}}}]})
    assert _say(played, "what mix did we use last time we did hail?", on)["text"].endswith("That mix has been changed since.")
    t = _say(played, "and before that?", on)
    assert t["text"] == f"The time before that, on {past.day(_day(-14), _day(-14))}, Hail had a mix made just for that service."
    assert "I don’t have a record of a set with Hail" in _say(played, "and before that?", on)["text"]


def test_another_kind_of_service_is_said_and_none_is_said_plainly(root, model, played):  # noqa: F811
    assert "no mix" in _say(played, "what mix did we use last time we did hail in any service?", {"service": f"Sunday/{_day(2)} Sunday - Example"})["text"]
    got = last_set.answer(root, ["mix"], HAIL, "Hail", "Evening")
    assert got["text"].startswith("I don’t have a set with Hail in Evening. In your other services: Last time, on ") and "Hail had no mix" in got["text"] and "(Youth)" in got["text"]
    assert "I don’t have a record of a set with Road" in last_set.answer(root, ["mix"], "Road", "Road")["text"]


@pytest.mark.parametrize("text", ["make a mix with no drums", "use the mix from last time", "what mix is it using?", "what mix should we use this week?", "turn off the lyrics in the bridge",
                                  "who sang hail last time?", "what key did we do hail in last time", "who plays drums this sunday?"])
def test_what_isnt_about_a_past_set_is_left_alone(text):
    assert not last_set.wanted(text, {}) and not last_set.part_wanted(text, {})


def test_who_was_on_a_part(root, model, church):  # noqa: F811
    band = [("Pat Example", "Drums", "C"), ("Lee Example", "Bass", "C"), ("Kim Example", "Electric Guitar", "D"), ("Jo Example", "EG 1", "U")]
    church.plans["94"] = ("2026-11-29", "A", [("", "Lead: Robin")], band)
    church.plans["93"] = ("2026-11-22", "Bb", [], [("Ann Example", "Drums", "C")])
    c = chat.Chat(root)
    model.says = []
    t = _say(c, "who played drums last time we did hail?")
    assert t["text"] == "Pat Example was scheduled on drums the last time you played Hail (Live), on 2026-11-29."
    assert t["table"]["rows"][:2] == [["2026-11-29", "Pat Example"], ["2026-11-22", "Ann Example"]] and not model.asked
    assert _say(c, "what about electric?")["text"].startswith("Jo Example (not confirmed) was scheduled on electric guitar")            # Kim declined
    assert _say(c, "and before that?")["text"].startswith("Nobody was scheduled on electric guitar the time before that")
    t = _say(c, "who was in the band last time we did hail?")
    assert t["text"].startswith("3 people were scheduled the last time") and "Lee Example (Bass)" in t["table"]["rows"][0][1]
    assert _say(c, "who led hail last time?")["text"].startswith("Robin led Hail")                                       # as before


def test_the_record_says_who_when_planning_center_cant(root, model, monkeypatch):  # noqa: F811
    _rec(root, _day(-7), [_song()], people=[{"name": "Pat Example", "position": "Drums", "status": "confirmed", "person": "1", "team": "Band"},
                                            {"name": "Ann Example", "position": "Drums", "status": "unconfirmed", "person": "2", "team": "Band"}])

    def signed_out(*a, **k):
        raise pc.NotSignedIn("Sign in first.")
    monkeypatch.setattr(pc, "Client", signed_out)
    t = _say(chat.Chat(root), "who was on drums last time we did hail?")
    assert t["text"].startswith("Pat Example (Drums) and Ann Example (Drums, not confirmed) were scheduled on drums") and "when the set was built" in t["text"]


def test_a_singer_who_never_confirmed_is_said_to_be_so(root, model, church):  # noqa: F811
    church.plans = {"94": ("2026-11-29", "A", [], [("Robin Example", "Vocals", "U"), ("Mark Example", "Vocals", "D")])}
    assert "Robin (not confirmed) was scheduled for Vocals" in past.last_played("Hail", "Robin")
    assert "Mark" not in past.last_played("Hail", "Mark").replace("I didn’t find Mark", "")
