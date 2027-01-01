"""The chat: "the regular version" of a song (usual.py), and staying on the song that was named."""
import datetime
import json

from bridgework import actions, app, chat, past
from bridgework import planning_center as pc
from test_actions import _plan, _state, root  # noqa: F401
from test_chat import HAIL, _hail, _say, church, model  # noqa: F401


def _other(root):  # noqa: F811
    return next(i["song"] for i in actions.read_service(root)["items"] if i["title"] == "Morning Road")


def _theirs(root, name="Default"):  # noqa: F811
    """Planning Center's arrangement for Hail in the service."""
    f = next((root / "Services" / "Sunday").glob("*/service.json"))
    d = json.loads(f.read_text())
    next(i for i in d["plan_items"] if i["title"] == "Hail").update(arrangement=name, sequence=["Verse 1", "Chorus", "Ending"])
    f.write_text(json.dumps(d))


def _before(root, n, pick):  # noqa: F811
    """A service n weeks ago, saved in Bridgework, where Hail played this."""
    d = (datetime.date.today() - datetime.timedelta(weeks=n)).isoformat()
    folder = _plan(root, "Sunday", [("b", "Hail", "C")], date=d)
    f = folder / "service.json"
    f.write_text(json.dumps(dict(json.loads(f.read_text()), songs={"b": {"arrangement": pick}})))


def _pick(root):  # noqa: F811
    return (_state(root).get("songs", {}).get("b") or {}).get("arrangement")


def test_the_regular_version_is_asked_about_and_the_chat_stays_on_that_song(root, model, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pc, "load_oauth", lambda: None)
    _hail(root, ["Verse 1", "Chorus"])
    _theirs(root)
    c, other = chat.Chat(root), _other(root)
    was = _pick(root)
    # the model takes it for a new order, and another song is open
    model.says = [("set_order", {"sections": ["Verse 1", "Chorus", "Verse 2"], "name": "Regular"})]
    t = _say(c, "use the regular version of hail", {"song": other, "screen": other})
    assert t["text"].startswith("For Hail, do you mean “Default”, the arrangement Planning Center has for ") and [a["label"] for a in t["ask"]] == ["Use Default"]
    about = c.state()["about"]
    assert (about["song"], about["title"], about["screen"]) == (HAIL, "Hail", other)
    t = _say(c, "the planning center one", {"song": other, "screen": other})
    assert t["change"]["song"] == HAIL and t["change"]["name"] == "Default" and [x[0] for x in t["change"]["then"]] == ["Verse 1", "Chorus 1", "Ending"]
    c.apply(t["id"])
    assert _pick(root) is None and _pick(root) != was
    c.undo(t["id"])
    assert _pick(root) == was
    # the page then gives Hail as the song, with the other still open
    model.says = [("use_regular", {})]
    assert _say(c, "go back to planning center's arrangement", {"song": HAIL, "screen": other})["change"]["name"] == "Default"
    assert c.state()["about"]["song"] == HAIL
    c.cancel(c.state()["turns"][-1]["id"])
    model.says = ["It’s in C."]
    _say(c, "what key is it in", {"song": other, "screen": other})             # they took the label off, or opened another
    assert c.state()["about"] == {}


def test_the_one_usually_played_comes_from_past_services(root, model, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pc, "load_oauth", lambda: None)
    _theirs(root)
    _hail(root, ["Verse 1", "Chorus"])
    full = {"name": "Weekend", "library": True, "sequence": []}
    for n, pick in ((1, {"name": app.WHOLE, "sequence": []}), (2, full), (3, dict(full, name="Weekend (changed)"))):
        _before(root, n, pick)
    s = next((root / "Services" / "Sunday").glob(f"{actions.read_service(root)['service'].split('/')[1]}/service.json"))
    d = json.loads(s.read_text())
    d.pop("songs", None)
    s.write_text(json.dumps(d))
    c = chat.Chat(root)
    model.says = [("use_regular", {})]
    t = _say(c, "play hail the normal way, the usual arrangement")
    assert t["text"].startswith("For Hail, do you mean “Weekend”? You played it 2 of the last 3 times in Sunday. Planning Center has “Default” for ")
    assert [a["label"] for a in t["ask"]] == ["Use Weekend", "Use Default"]
    t = _say(c, "yes")
    assert t["change"]["name"] == "Weekend" and t["change"]["pick"]["library"]
    c.apply(t["id"])
    now = json.loads(s.read_text())["songs"]["b"]["arrangement"]
    assert now["name"] == "Weekend" and now["sequence"] == ["Verse 1", "Chorus"]
    c.undo(t["id"])
    assert "b" not in json.loads(s.read_text()).get("songs", {})


def test_it_looks_through_planning_center_only_when_asked_to(root, model, church, monkeypatch):  # noqa: F811
    _theirs(root)
    for p in (root / "Services" / "Sunday").glob("*/service.json"):
        d = json.loads(p.read_text())
        d["plan"]["service_type_id"] = "7"
        next(i for i in d["plan_items"] if i["title"] == "Hail")["song_id"] = "1"
        p.write_text(json.dumps(d))
    real = pc.plan_songs
    monkeypatch.setattr(pc, "plan_songs", lambda *a: [dict(x, arrangement="Full Band") for x in real(*a)])
    monkeypatch.setattr(pc, "song_arrangements", lambda client, song: [{"name": "Full Band", "sequence": ["Verse 1", "Ending"]}])
    monkeypatch.setattr(past, "_OLD", {"songs": set(), "team": set()})
    c = chat.Chat(root)
    model.says = [("use_regular", {})]
    t = _say(c, "use the regular version of hail")
    assert [a["label"] for a in t["ask"]] == ["Use Default", "Look through past services"], t
    assert not any(u.endswith("/items") for u in church.asked)
    t = _say(c, t["ask"][1]["send"])
    assert "“Full Band”? You played it 4 of the last 4 times in Sunday." in t["text"], t
    model.says = [("use_regular", {})]
    church.asked.clear()
    assert _say(c, "what about the regular version of hail") and not any(u.endswith("/items") for u in church.asked)


def test_what_asks_for_the_regular_one():
    from bridgework import usual
    for t in ("use the regular version of all hail", "go back to the original arrangement", "the planning center one", "do our usual arrangement", "can we use the version we usually do", "switch it to the normal version", "use the arrangement from planning center"):
        assert usual.wanted(t), t
    for t in ("then everything like normal", "make a new version", "use the regular version but without the bridge", "add a turnaround to the regular version", "what's the original key", "why isn't it using the regular version"):
        assert not usual.wanted(t), t
