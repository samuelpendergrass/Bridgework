"""What the Claude add-on can ask for (bridgework/addon.py): the chat's commands, its questions, and saving after a yes."""
import json

import pytest

from bridgework import actions, addon
from test_actions import root  # noqa: F401
from test_chat import HAIL, _weekend  # noqa: F401


def _arrangements(root):  # noqa: F811
    return [a["name"] for a in addon.run(root, "read_song", {"song": HAIL})["arrangements"]]


def _ask(root, name, said, **v):  # noqa: F811
    return addon.run(root, name, {"song": HAIL, "said": said, **v})


def test_a_change_is_shown_then_saved_then_undone(root):  # noqa: F811
    was = actions.read_service(root)["items"][1]["arrangement"]
    got = _ask(root, "play_from", "tag hail this week from ch2 on", start="Chorus 2", tag=True)
    assert got["plays"] == ["Chorus 2", "Instrumental", "Bridge", "Chorus 3", "Ending"] and got["saved"] is False and "Sunday" in got["service"]
    assert _arrangements(root) == ["Short"]                     # only shown
    done = addon.run(root, "save_change", {"change": got["change"]})
    assert got["arrangement"] in _arrangements(root) and got["arrangement"] in done["done"]
    assert actions.read_service(root)["items"][1]["arrangement"] == got["arrangement"]
    with pytest.raises(ValueError, match="saved already"):
        addon.run(root, "save_change", {"change": got["change"]})
    addon.run(root, "undo", {})                                 # both: the arrangement, and its use
    assert _arrangements(root) == ["Short"] and actions.read_service(root)["items"][1]["arrangement"] == was


def test_what_wasnt_said_is_asked(root):  # noqa: F811
    q = _ask(root, "new_intro", "give hail a bigger intro", made_from="Chorus 3")       # Claude filled in what nobody said
    assert "should the intro use" in q["ask"] and q["choices"] and "change" not in q
    picked = next(c for c in q["choices"] if c.startswith("Bridge"))
    got = addon.run(root, "answer", {"question": q["question"], "answer": picked})
    for _ in range(3):
        if "question" in got:
            got = addon.run(root, "answer", {"question": got["question"], "answer": got["choices"][-1]})
    assert got["plays"][0].startswith("Intro") and "Bridge" in got["what"]


def test_an_answer_that_isnt_one_keeps_the_question(root):  # noqa: F811
    q = _ask(root, "new_intro", "give hail a bigger intro")
    try:
        again = addon.run(root, "answer", {"question": q["question"], "answer": "the weather is nice"})
        assert "change" not in again
    except ValueError as e:
        assert "answer" in str(e)
    assert "After the intro" in addon.run(root, "answer", {"question": q["question"], "answer": "the bridge"})["ask"]
    with pytest.raises(ValueError, match="no question"):
        addon.run(root, "answer", {"question": 1, "answer": "bridge"})


def test_shorter_lists_what_could_go(root):  # noqa: F811
    q = _ask(root, "make_shorter", "hail is too long")
    n = next(x.split()[0] for x in q["sections"] if "Instrumental" in x)
    got = addon.run(root, "answer", {"question": q["question"], "answer": n})
    assert "Instrumental" not in got["plays"] and len(got["plays"]) == len(q["sections"]) - 1


def test_one_change_starts_from_another_only_when_told(root):  # noqa: F811
    _weekend(root, ["Verse 1", "Chorus", "Bridge", "Chorus", "Ending"])
    one = _ask(root, "play_from", "hail from the chorus on", start="Chorus 1")
    alone = _ask(root, "leave_out", "take the bridge out of hail", sections=["Bridge"])
    assert alone.get("question") or alone["plays"][0] == "Verse 1"
    on_top = _ask(root, "leave_out", "and take the bridge out", sections=["Bridge"], on_top_of=one["change"])
    if "question" in on_top:
        on_top = addon.run(root, "answer", {"question": on_top["question"], "answer": "New arrangement"})
    assert on_top["plays"][0] == "Chorus 1" and "Bridge" not in on_top["plays"]


def test_what_cant_be_done_is_said(root):  # noqa: F811
    for name, values, why in [
            ("play_from", {"song": HAIL}, "needs said"), ("play_from", {"song": "Nope At All", "said": "x", "start": "Bridge"}, "isn't in the Library"),
            ("leave_out", {"song": HAIL, "said": "no bridge", "sections": "Bridge"}, "a list of names"),
            ("leave_out", {"song": HAIL, "said": "no bridge", "sections": ["Bridge"], "service": "nothing like it"}, "no saved service"),
            ("save_change", {"change": 1}, "no change 1"), ("save_change", {"change": True}, "whole number"),
            ("add_section", {"song": HAIL, "said": "x", "kind": "Solo"}, "one of"), ("delete_song", {}, "no action"), ("undo", {"x": 1}, "doesn't take")]:
        with pytest.raises(ValueError, match=why):
            addon.run(root, name, values)


def test_every_command_is_there_and_says_it_saves_nothing():
    got = addon.listing()
    tools = {t["name"]: t for t in got["tools"]}
    assert {"leave_out", "use_arrangement", "answer", "save_change", "undo", "read_song"} <= set(tools) and "not_sure" not in tools
    assert [n for n, t in tools.items() if not t["annotations"]["readOnlyHint"]] == ["save_change", "undo"]
    assert all(set(t["inputSchema"]["required"]) <= set(t["inputSchema"]["properties"]) for t in tools.values()) and json.dumps(got)
