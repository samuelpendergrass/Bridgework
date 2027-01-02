"""What the chat changes in a service besides a song's sections (bridgework/in_service.py): what's shown, saved and undone."""
import json

import pytest

from bridgework import actions, addon, app, chat, commands, in_service
from bridgework import song_import as si
from test_actions import _state, root  # noqa: F401
from test_chat import HAIL, _say, model  # noqa: F401

ROAD = "Morning Road"


def _ask(root, name, text, song=HAIL, waiting=None, **args):  # noqa: F811
    use = {"song": song and chat.song_sections(root, song)["song"], "item": "", "text": text, "service": "", "waiting": None, "in_service": waiting, "before": []}
    return commands.run(root, use, name, args, text, [])


def _rows(said):
    return [(r["of"], r["label"], r["was"], r["now"]) for r in said["change"]["rows"]]


def _save(root, said):  # noqa: F811
    return chat.save(root, said["change"])


@pytest.mark.parametrize("text, key, now", [
    ("put it in D", "D", "D"), ("put it in b flat", "b flat", "Bb"), ("take it down a half step", "down a half step", "B"), ("up a step", "up 1 step", "D"),
    ("up 3", "up 3", "Eb"), ("down a whole step", "down a whole step", "Bb")])
def test_a_key(root, text, key, now):  # noqa: F811
    said, left = _ask(root, "change_song", text, key=key)
    assert _rows(said) == [("Hail", "Key", "C", now)] and left is None
    was = _state(root)
    _save(root, said)
    assert _state(root)["songs"]["b"]["key"] == now
    actions.undo(root)
    assert (_state(root).get("songs") or {}) == (was.get("songs") or {})


def test_a_key_nobody_gave_is_asked_for(root):  # noqa: F811
    said, left = _ask(root, "change_song", "hail is too high for the singer this week", key="A")
    assert "Which key" in said["text"] and "change" not in said
    said, left = chat.follow(root, left, "Down a whole step", [], True)
    assert _rows(said) == [("Hail", "Key", "C", "Bb")] and left is None


def test_a_key_somewhere_lower_asks_how_far(root):  # noqa: F811
    said, left = _ask(root, "change_song", "hail is too high for the singer", key="down a half step")
    assert "Which key" in said["text"]
    assert _rows(chat.follow(root, left, "A", [], True)[0]) == [("Hail", "Key", "C", "A")]


@pytest.mark.parametrize("text, tempo, now", [
    ("do it at 116", "116", "116 BPM"), ("4 bpm slower", "4 slower", "116 BPM"), ("bring it up 3 bpm", "3 faster", "123 BPM"), ("slow it down 5%", "5% slower", "114 BPM")])
def test_a_tempo(root, text, tempo, now):  # noqa: F811
    assert _rows(_ask(root, "change_song", text, tempo=tempo)[0]) == [("Hail", "Tempo", "120 BPM", now)]


def test_a_tempo_without_a_number_is_asked_for(root):  # noqa: F811
    said, left = _ask(root, "change_song", "hail feels fast, slow it down a bit", tempo="110")
    assert "How much slower" in said["text"] and [a["label"] for a in said["ask"]] == ["118 BPM", "116 BPM", "114 BPM"]
    assert _rows(chat.follow(root, left, "116 BPM", [], True)[0])[0][3] == "116 BPM"


def test_what_the_model_adds_and_nobody_said_is_left_out(root):  # noqa: F811
    assert [r[1] for r in _rows(_ask(root, "change_song", "put hail in D", key="D", tempo="120", lyrics_timing="1 beat earlier", mix="none")[0])] == ["Key"]


def test_another_change_adds_to_the_one_waiting(root):  # noqa: F811
    first = _ask(root, "change_song", "put hail in D", key="D")[0]["change"]
    both, _ = _ask(root, "section_switch", "and loop the bridge", waiting=first, sections=["Bridge"], loop="on")
    assert _rows(both) == [("Hail", "Key", "C", "D"), ("Hail", "Loops", "none", "Bridge")]
    _save(root, both)
    assert _state(root)["songs"]["b"]["key"] == "D" and len(_state(root)["production"]["loops"]["b"]) == 1
    actions.undo(root)
    assert "production" not in _state(root) and "songs" not in _state(root)


def test_sections_that_loop_or_show_no_words(root):  # noqa: F811
    said, left = _ask(root, "section_switch", "hide the words on the chorus", sections=["Chorus"], lyrics="off")
    assert said["text"] == "Which chorus?" and said["ask"][-1]["label"] == "Every chorus"
    said, _ = chat.follow(root, left, "Every chorus", [], True)
    assert _rows(said)[0][3].count("Chorus") == 3
    _save(root, said)
    said, _ = _ask(root, "section_switch", "show the words on chorus 2 again", sections=["Chorus 2"], lyrics="on")
    assert "Chorus 2" not in _rows(said)[0][3]


def test_between_songs(root):  # noqa: F811
    said, _ = _ask(root, "between_songs", "stop after morning road", after=ROAD, play="stop")
    assert _rows(said) == [("Morning Road → Hail", "Playback", "plays through", "pauses")] and said["change"]["at"]["between"] == "a|b"
    _save(root, said)
    assert _state(root)["transitions"] == {"a|b": {"stop": True}}
    with pytest.raises(ValueError, match="no item"):
        _ask(root, "between_songs", "stop after nothing", after="Unheard Of", play="stop")
    assert "so there’s no time to set" in _ask(root, "between_songs", "make it 2 bars", after=ROAD, time="2 bars")[0]["text"]
    said, _ = _ask(root, "between_songs", "play straight through", after=ROAD, play="straight")
    _save(root, said)
    assert "transitions" not in _state(root)
    said, _ = _ask(root, "between_songs", "put a pad between every song", after="all", pad="on")
    assert len(said["change"]["rows"]) == 2
    _save(root, said)
    t = _state(root)["transitions"]
    assert t["a|b"]["pad"]["fade"] == "slow" and t["b|c"]["pad"]["fade"] == "short"       # the same key, and a change of key
    assert app.plan_payload(root, *_ids(root))["preview"]["joins"] is not None


def _ids(root):  # noqa: F811
    svc = actions._service(root, "")
    return svc["service_type_id"], svc["plan_id"]


def test_the_time_between_songs(root):  # noqa: F811
    said, left = _ask(root, "between_songs", "make the gap shorter", after=ROAD, time="shorter")
    assert "How much shorter" in said["text"] and left["slot"] == "time"
    said, _ = _ask(root, "between_songs", "2 bars between them", after=ROAD, before="Hail", time="2 bars")
    assert _rows(said)[0][1] == "Time between" and _rows(said)[0][3] == "2 bars"
    _save(root, said)
    land = _state(root)["transitions"]["a|b"]["land"]
    said, _ = _ask(root, "between_songs", "1 bar longer", after=ROAD, time="1 bar longer")
    assert _rows(said)[0][2:] == ("2 bars", "3 bars")
    _save(root, said)
    assert _state(root)["transitions"]["a|b"]["land"] == land * 1.5
    _save(root, _ask(root, "between_songs", "as close as possible", after=ROAD, time="as close as possible")[0])
    assert "transitions" not in _state(root)


def test_stopping_after_a_song_isnt_a_shorter_song(root):  # noqa: F811
    use = {"song": HAIL}
    assert commands.settled(root, use, "play_from", {"end": "Ending"}, "stop after hail so we can pray", []) == ("between_songs", {"after": "Hail", "play": "stop"})
    assert commands.settled(root, use, "play_from", {"end": "Chorus 2"}, "hail, stop after chorus 2", [])[0] == "play_from"


def test_leaving_a_section_out_isnt_leaving_the_song_out(root):  # noqa: F811
    use = {"song": HAIL}
    assert commands.settled(root, use, "skip_item", {"what": "Hail"}, "next week do hail with no bridge", []) == ("leave_out", {"song": HAIL, "sections": ["bridge"]})
    assert commands.settled(root, use, "skip_item", {"what": "Hail"}, "skip hail this week", [])[0] == "skip_item"


def test_less_time_after_a_song_isnt_a_shorter_song(root):  # noqa: F811
    use = {"song": HAIL}
    assert commands.settled(root, use, "make_shorter", {"song": HAIL}, "there's too much time after hail, tighten it up", []) == ("between_songs", {"after": "Hail", "time": "shorter"})
    assert commands.settled(root, use, "make_shorter", {"song": HAIL}, "hail takes too much time", [])[0] == "make_shorter"


@pytest.mark.parametrize("name, args", [("between_songs", {"before": "Hail", "play": "stop"}), ("play_from", {"song": HAIL, "start": "Intro"})])
def test_an_arrangement_and_a_stop_are_one_change(root, name, args):  # noqa: F811
    assert commands.settled(root, {"song": HAIL}, name, args, "use short for hail and stop before it so the pastor can talk", []) == (
        "use_arrangement", {"song": HAIL, "arrangement": "Short", "stop_before": True})


def test_every_song_is_every_song(root):  # noqa: F811
    assert len(_ask(root, "between_songs", "can we get pads between all the songs", song="", pad="on")[0]["change"]["rows"]) == 2
    said, _ = _ask(root, "between_songs", "stop before all hail", song="", before="All Hail King Jesus", play="stop")
    assert [r[0] for r in _rows(said)] == ["Morning Road → Hail"]           # a song called All something isn't all of them


def test_no_song_named_asks_which(root):  # noqa: F811
    said, left = _ask(root, "between_songs", "put a pad between the songs", song="", pad="on")
    assert said["text"] == "Between which songs?" and said["ask"][-1]["label"] == "Every song"
    assert _rows(chat.follow(root, left, said["ask"][0]["label"], [], True)[0])[0][0] == "Morning Road → Hail"


def test_a_song_that_slows_down(root):  # noqa: F811
    said, left = _ask(root, "slow_down", "slow down into the last chorus", section="Chorus 3", by="10")
    assert "How much slower" in said["text"]                    # the 10 was made up
    said, _ = chat.follow(root, left, "5 BPM slower", [], True)
    c = said["change"]
    assert "slows down to 115 BPM by Chorus 3" in said["text"] and not c.get("kind")
    chat.save(root, c)
    block = next(x for x in si.load_settings(root / "Library" / HAIL)["arrangements"][-1]["sequence"] if isinstance(x, dict) and x.get("slow"))
    assert block["slow"] == {"by": 5, "bars": 2}


def test_slowing_down_with_no_section_named_is_the_whole_song(root):  # noqa: F811
    use = {"song": HAIL}
    assert commands.settled(root, use, "slow_down", {"section": "Verse 1", "by": "4"}, "slow hail down by 4 bpm", []) == ("change_song", {"tempo": "4 slower"})
    assert commands.settled(root, use, "slow_down", {"section": "Chorus 3"}, "slow down into the last chorus", [])[0] == "slow_down"


def test_answers_about_the_service(root):  # noqa: F811
    rows = lambda about: _ask(root, "check_service", "tell me", song="", about=about)[0]["table"]["rows"]
    assert ["Hail", "C", "120 BPM"] in rows("keys")
    assert ":" in dict(rows("length"))["Hail"]
    assert ["Hail", "C"] in rows("songs")                                  # Planning Center can't be asked here, so no leaders
    assert "change" not in _ask(root, "check_service", "what's left to do", song="", about="ready")[0]


def test_a_services_songs_say_who_leads(root, monkeypatch):  # noqa: F811
    real = in_service.Service.__init__

    def planned(self, *a):                                                # as if it came from Planning Center
        real(self, *a)
        self.svc = dict(self.svc, plan_id="5", service_type_id="7")
    monkeypatch.setattr(in_service.Service, "__init__", planned)
    monkeypatch.setattr(in_service.pc, "Client", lambda: None)
    monkeypatch.setattr(in_service.pc, "plan_songs", lambda *a: [{"id": "b", "notes": [("Leader", "Robin")]}])
    monkeypatch.setattr(in_service.pc, "plan_team", lambda *a: [])
    t = _ask(root, "check_service", "what are we doing", song="", about="songs")[0]
    assert t["table"]["head"] == ["Song", "Key", "Led by"] and ["Hail", "C", "Robin"] in t["table"]["rows"]
    assert all(r[2] == "Not noted" for r in t["table"]["rows"] if r[0] != "Hail")
    assert "Hail, key C, led by Robin" in addon.command(root, "check_service", "what are we doing", about="songs")["said"]


def test_what_cant_be_says_why(root):  # noqa: F811
    assert "no countdown" in _ask(root, "service_start", "start with a call to worship", song="", how="hold")[0]["text"]
    assert "Delete item" in _ask(root, "skip_item", "skip hail", song="", what="Hail")[0]["text"]
    assert "already like that" in _ask(root, "change_song", "put it in C", key="C")[0]["text"]


def test_someone_elses_change_isnt_written_over(root):  # noqa: F811
    first, second = (_ask(root, "change_song", f"put hail in {k}", key=k)[0] for k in "DE")
    _save(root, first)
    with pytest.raises(ValueError, match="changed since"):
        _save(root, second)
    f = next((root / "Services").rglob("service.json"))
    state = json.loads(f.read_text())
    state["songs"]["b"]["key"] = "F"
    f.write_text(json.dumps(state))
    with pytest.raises(ValueError, match="left as it is"):
        actions.undo(root)
    assert _state(root)["songs"]["b"]["key"] == "F"


def test_values_come_out_with_what_held_only_them():
    state = {"a": {"b": {"c": 1}}, "d": 1}
    in_service.put(state, ["a", "b", "c"], None)
    assert state == {"d": 1}
    in_service.put(state, ["a", "b", "c"], None)
    assert state == {"d": 1}


def test_in_the_chat_it_waits_beside_a_songs_change(root, model):  # noqa: F811
    c = chat.Chat(root)
    model.says = [("leave_out", {"song": HAIL, "sections": ["Bridge"]}), ("change_song", {"song": HAIL, "key": "D"}), ("change_song", {"song": HAIL, "tempo": "116"})]
    song = _say(c, "play hail without the bridge")
    key = _say(c, "and put hail in D")
    both = _say(c, "at 116 bpm")
    status = {t["id"]: t["change"]["status"] for t in c.state()["turns"] if t.get("change")}
    assert (status[song["id"]], status[key["id"]], status[both["id"]]) == ("new", "replaced", "new")
    assert [r["now"] for r in both["change"]["rows"]] == ["D", "116 BPM"]
    c.apply(song["id"])
    c.apply(both["id"])
    s = _state(root)["songs"]["b"]
    assert (s["key"], s["bpm"]) == ("D", 116) and s["arrangement"]
    c.undo(both["id"])
    c.undo(song["id"])
    assert not _state(root).get("songs")


def test_what_the_chat_cant_do_says_where(root, model):  # noqa: F811
    model.says = [("cant_do", {"about": "other", "place": "export rehearsal tracks"})]
    t = _say(chat.Chat(root), "export rehearsal tracks for hail")
    assert t["place"] == "export rehearsal tracks" and "can’t do that from the chat yet" in t["text"]


def test_a_no_in_the_models_own_words_says_where_too(root, model):  # noqa: F811
    model.says = ["I can't build the Live set for you. That's done in Planning Center."]
    t = _say(chat.Chat(root), "build the live set")
    assert t["place"] == "build the live set" and "Planning Center" not in t["text"]


def test_from_claude(root):  # noqa: F811
    got = addon.run(root, "change_song", {"song": HAIL, "said": "put hail in D", "key": "D"})
    assert got["changes"] == [{"of": "Hail", "what": "Key", "was": "C", "would_be": "D"}] and not got["saved"]
    got = addon.run(root, "between_songs", {"said": "stop after morning road", "after": ROAD, "play": "stop", "on_top_of": got["change"]})
    assert len(got["changes"]) == 2
    assert "Hail" in addon.run(root, "save_change", {"change": got["change"]})["done"]
    assert _state(root)["songs"]["b"]["key"] == "D" and _state(root)["transitions"]
    addon.run(root, "undo", {})
    assert "songs" not in _state(root)
