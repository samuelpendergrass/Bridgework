"""The files the chat can start making (bridgework/chat_files.py): what the page is told to make, and that nothing is made before its button."""
import shutil

import pytest

from bridgework import actions, addon, chat, chat_files, commands, rehearsal
from bridgework import song_import as si
from test_actions import _state, root  # noqa: F401
from test_chat import HAIL, _say, model  # noqa: F401
from test_in_service import ROAD, _ask


@pytest.fixture(autouse=True)
def tools(monkeypatch):
    monkeypatch.setattr(rehearsal, "_tool", lambda name: f"/opt/{name}")


def _tracks(root, text, song=HAIL, **args):  # noqa: F811
    return _ask(root, "rehearsal_tracks", text, song=song, **args)


def _facts(said):
    return " ".join(said["run"]["facts"])


def test_the_live_set_waits_for_its_button(root):  # noqa: F811
    before = sorted(p for p in root.rglob("*"))
    said, left = _ask(root, "build_set", "build the live set", song=None)
    r = said["run"]
    svc = actions._service(root, "")
    assert (r["what"], r["button"], r["st"], r["plan"]) == ("build", "Build Live set", svc["service_type_id"], svc["plan_id"]) and left is None
    assert ROAD in _facts(said) and "Hail" in _facts(said) and "History" not in _facts(said)
    assert sorted(p for p in root.rglob("*") if p in before) == before and not list(root.rglob("*.als.*")) and "change" not in said


def test_a_set_that_was_built_says_it_is_kept(root):  # noqa: F811
    from bridgework import app
    svc = actions._service(root, "")
    P = app.plan_payload(root, svc["service_type_id"], svc["plan_id"])
    (root / "Services" / svc["folder"] / P["file"]).write_text("x")
    assert "History" in _facts(_ask(root, "build_set", "build the set", song=None)[0])


def test_a_set_with_a_song_missing_cant_be_built(root):  # noqa: F811
    shutil.rmtree(next(p for p in (root / "Library").rglob("*Quiet Harbor*") if p.is_dir()))
    said, _ = _ask(root, "build_set", "build the live set", song=None)
    assert "run" not in said and "Quiet Harbor isn’t in the Library" in said["text"] and said["place"]


def test_building_one_song_says_where(root):  # noqa: F811
    assert "Hail on its own is Save & build" in _facts(_ask(root, "build_set", "build the live set for Hail")[0])


def test_one_song_plays_as_the_service_has_it(root):  # noqa: F811
    chat.save(root, _ask(root, "change_song", "put hail in D", key="D")[0]["change"])
    said, _ = _tracks(root, "export rehearsal tracks for Hail", song=HAIL)
    r = said["run"]
    assert (r["what"], r["key"], r["arrangement"], r["sequence"], r["parts"], r["kinds"], r["format"]) == ("song", "D", "", None, [], None, "")
    assert "The whole song in D" in _facts(said) and "every part" in _facts(said)


def test_one_song_in_a_saved_arrangement_and_in_the_services_own_order(root):  # noqa: F811
    folder = actions._song_folder(root, HAIL)
    have = si.load_settings(folder)["arrangements"][0]
    actions.use_arrangement(root, actions._service(root, "")["folder"], "b", have["name"])
    r = _tracks(root, "rehearsal tracks for Hail")[0]["run"]
    assert r["arrangement"] == have["name"] and r["sequence"] is None
    import json
    f = next((root / "Services" / "Sunday").glob("*/service.json"))
    d = json.loads(f.read_text())
    d["songs"]["b"]["arrangement"] = {"name": "Just this week", "sequence": have["sequence"][:2]}
    f.write_text(json.dumps(d))
    r = _tracks(root, "rehearsal tracks for Hail")[0]["run"]
    assert r["arrangement"] == "Just this week" and r["sequence"] == have["sequence"][:2]


def test_the_key_they_name(root):  # noqa: F811
    assert _tracks(root, "rehearsal tracks for Hail in Bb", key="Bb")[0]["run"]["key"] == "Bb"
    assert _tracks(root, "rehearsal tracks for Hail", key="Bb")[0]["run"]["key"] == "C"          # the model's own idea
    assert _state(root).get("songs") in (None, {})                                            # the service stays in C


def test_a_key_change_this_mac_cant_make_is_said_first(root, monkeypatch):  # noqa: F811
    monkeypatch.setattr(rehearsal, "_tool", lambda name: None)
    assert "transposer" in _facts(_tracks(root, "rehearsal tracks for Hail in D", key="D")[0])
    assert "transposer" not in _facts(_tracks(root, "rehearsal tracks for Hail")[0])


@pytest.mark.parametrize("text", ["export rehearsal tracks for the whole set", "practice tracks for sunday", "make mp3s of every song for the band", "rehearsal tracks for all the songs", "export rehearsal tracks for this week's set"])
def test_the_whole_set(root, text):  # noqa: F811
    r = _tracks(root, text)[0]["run"]
    assert r["what"] == "set" and r["songs"] == []


def test_two_songs_are_the_set_without_the_others(root):  # noqa: F811
    r = _tracks(root, "rehearsal tracks for Hail and Morning Road")[0]["run"]
    assert r["what"] == "set" and sorted(r["songs"]) == ["a", "b"]


def test_with_a_song_open_it_asks_which(root):  # noqa: F811
    said, left = _tracks(root, "export rehearsal tracks")
    assert [a["label"] for a in said["ask"]] == ["Hail", "The whole set"]
    assert chat.follow(root, left, "The whole set", [], True)[0]["run"]["what"] == "set"
    assert chat.follow(root, left, "Hail", [], True)[0]["run"]["song"] == chat.song_sections(root, HAIL)["song"]
    assert _tracks(root, "export rehearsal tracks for this song")[0]["run"]["what"] == "song"
    assert _tracks(root, "export rehearsal tracks", song=None)[0]["run"]["what"] == "set"


def test_only_what_was_said_is_filled_in(root):  # noqa: F811
    r = _tracks(root, "export rehearsal tracks for Hail", files="practice", format="m4a", leave_out=["click"])[0]["run"]
    assert (r["kinds"], r["format"], r["leave_out"]) == (None, "", [])
    r = _tracks(root, "just the focus files of Hail for the drums, as m4a without the click", parts=["the drums"], files="focus", format="m4a", leave_out=["click"])[0]["run"]
    assert (r["kinds"], r["format"], r["leave_out"], r["parts"]) == (["focus"], "m4a", ["click"], ["Drums"])


def test_a_part_the_song_doesnt_have(root):  # noqa: F811
    said, _ = _tracks(root, "rehearsal tracks for Hail for the tenor", parts=["tenor"])
    assert "run" not in said and "no tenor part in Hail" in said["text"] and "Drums" in said["text"]


def test_parts_by_what_people_call_them():
    have = ["Drums", "Bass", "Piano", "Acoustic", "Electric", "Lead vocal", "Alto", "Tenor"]
    for said, meant in (("the electrics", ["Electric"]), ("guitars", ["Acoustic", "Electric"]), ("keys", ["Piano"]), ("vocals", ["Lead vocal", "Alto", "Tenor"]), ("BGVs", ["Alto", "Tenor"]), ("altos", ["Alto"]), ("bass", ["Bass"])):
        assert chat_files.parts_meant([said], have) == (meant, []), said
    assert chat_files.parts_meant(["kazoo"], have) == ([], ["kazoo"])


def test_stems_and_lyrics_are_still_somewhere_else(root):  # noqa: F811
    for text in ("export the stems for Hail", "export the lyrics for propresenter"):
        said, _ = _tracks(root, text)
        assert "run" not in said and "can’t do that" in said["text"] and said["place"]


def test_in_the_conversation(root, model):  # noqa: F811
    model.says = [("build_set", {})]
    c = chat.Chat(root)
    t = _say(c, "build the live set")
    assert t["run"]["what"] == "build" and "change" not in t
    asked = len(model.asked)
    again = _say(c, "go ahead")
    assert again["run"] == t["run"] and "Press Build Live set" in again["text"] and len(model.asked) == asked      # only its button starts it


def test_the_add_on_says_where_instead():
    assert not set(commands.IN_PAGE) & set(addon.ACTIONS) and "Build Live set" in addon.INSTRUCTIONS


def test_files_in_the_original_key_arent_the_regular_arrangement(root):  # noqa: F811
    use, text = {"song": chat.song_sections(root, HAIL)["song"]}, "rehearsal tracks for Hail in the original key"
    assert commands.settled(root, use, "rehearsal_tracks", {"key": "original"}, text, [])[0] == "rehearsal_tracks"
