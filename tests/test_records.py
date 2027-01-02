"""What's kept of every built set (records.py). Every name in here is made up."""
import json
import time

import pytest

from bridgework import app, libcache, planning_center as pc, records, songcache
from bridgework import song_import as si
from test_full_service import _build, _tracks_folder


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(libcache, "_mem", None)
    monkeypatch.setattr(songcache, "_facts", None)
    return _tracks_folder(tmp_path / "Tracks")


def _again(root, folder, **changes):
    state = json.loads((folder / "service.json").read_text())
    state.update(changes)
    (folder / "service.json").write_text(json.dumps(state))
    return app.build_service(root, "1", "made-up", 1.0, "Default")


def test_a_record_says_what_each_song_played_and_stays_that_way(root):
    folder = _build(root).parent
    first = records.load(folder)[0]
    assert [s["title"] for s in first["songs"]] == ["Quiet Harbor", "Morning Road", "Quiet Harbor", "Morning Road"]
    assert [s["key"] for s in first["songs"]] == ["F#", "C", "D", "Bb"]
    assert first["songs"][0]["mix"] == {"name": "", "from": "none", "tracks": {}}
    assert first["songs"][3]["arrangement"] == "Turned" and first["songs"][3]["sections"][1]["name"].lower() == "chorus"
    assert first["songs"][0]["lyrics"]["layout"] == "Default" and first["songs"][0]["lyrics"]["lines"] == 1
    assert first["controller"]["name"] and first["controller"]["picked"] is False
    assert first["planning_center"] is None and first["service"]["local"] and first["choices"]["plan"]["id"] == "made-up"

    song = root / "Library" / first["songs"][1]["folder"]
    si.save_settings(song, {**si.load_settings(song), "default_mix": "Full", "mixes": [
        {"name": "Full", "tracks": {"Bass": {"db": -6}}}, {"name": "No drums", "tracks": {"Drums": {"on": False}}}]})
    own = {"tracks": {"Bass": {"db": -3}}}
    out = _again(root, folder, songs={"b": {"mix": "No drums"}, "a": {"mix": own}}, production={"controller": "none"})
    assert "built" not in out and json.dumps(out)                   # nothing of it goes to the page
    si.save_settings(song, {**si.load_settings(song), "mixes": [], "default_mix": None})       # the song's mixes go, later
    new, old = records.load(folder)
    a, b, _, d = new["songs"]
    assert (b["mix"]["from"], b["mix"]["name"]) == ("picked", "No drums") and (d["mix"]["from"], d["mix"]["name"]) == ("default", "Full")
    assert a["mix"] == {"name": "", "from": "service", **own}
    assert {x["track"]: (x["on"], x["db"]) for x in b["levels"]}["Drums"] == (False, 0.0)
    assert {x["track"]: (x["on"], x["db"]) for x in d["levels"]}["Bass"] == (True, -6.0)
    assert new["controller"] is None and {k: v for k, v in old.items()} == first


def test_a_record_has_the_rest_of_the_set_too(root):
    (root / "Config" / "settings.json").write_text(json.dumps({"cue_devices": [{"id": "d1", "name": "Pedals", "kind": "midi"}]}))
    folder = _build(root).parent
    first = records.load(folder)[0]
    song = root / "Library" / first["songs"][0]["folder"]
    words = [w for _, w in first["songs"][0]["lyrics"]["slides"] if w.strip()]
    assert [w.lower() for w in words[:2]] == ["boats at rest", "lamps are low"]
    assert [i["title"] for i in first["flow"]["items"]] == ["Welcome", "Quiet Harbor", "Morning Road", "Quiet Harbor", "Morning Road"]
    assert first["flow"]["joins"]["a|b"]["hand"] == "gap" and first["flow"]["gap"] == 1.0 and first["flow"]["tempo"]
    assert first["cues"] == [] and first["loudness"] == [] and len(first["settings"]["template"]["sha256"]) == 64
    _again(root, folder, production={"lyric_shift": {"a": 2}, "loops": {"a": ["Chorus"]}})
    new = records.load(folder)[0]
    at = lambda r: [t for t, w in r["songs"][0]["lyrics"]["slides"] if w.strip()][0]
    assert at(new) == at(first) + 2                                  # when they were shown, not when they were timed
    assert new["production"]["loops"] == {"a": ["Chorus"]} and new["choices"]["production"]["loops"] == {"a": ["Chorus"]}
    assert str(root) not in json.dumps(new) and song.exists()        # nothing says where this computer keeps things


def test_the_build_that_counts_is_the_last_one_by_the_day(root):
    folder = _build(root).parent                                    # its day is 2026-11-22
    f = next((folder / "Records").glob("*.json"))
    rec = json.loads(f.read_text())
    f.unlink()
    for name, at in (("1", "2026-11-19T20:00:00.000-06:00"), ("2", "2026-11-22T07:30:00.000-06:00"), ("3", "2026-11-24T10:00:00.000-06:00")):
        (folder / "Records" / f"{name}.json").write_text(json.dumps({**rec, "built_at": at}))
    (folder / "Records" / "4.json").write_text("{broken")
    rel = folder.relative_to(root / "Services").as_posix()
    got = app.service_records(root, rel)["records"]
    assert [(r["id"], r["used"]) for r in got] == [("3.json", False), ("2.json", True), ("1.json", False)]
    got = app.remove_record(root, rel, "2.json")["records"]          # it was a test: the one before counts
    assert [(r["id"], r["used"]) for r in got] == [("3.json", False), ("1.json", True)]
    assert (folder / "Records" / "_Deleted" / "2.json").exists()
    for bad in ("2.json", "../service.json", "_Deleted/2.json"):
        with pytest.raises(ValueError):
            app.remove_record(root, rel, bad)
    (folder / "Records" / "1.json").unlink()
    assert records.used(records.load(folder)) is None                # only built afterwards: nothing says what was used


class Church:
    """Planning Center, with what's asked for in `down` not answering."""
    def __init__(self, down=(), slow=()):
        self.down, self.slow = down, slow

    def _ask(self, path):
        what = path.rpartition("/")[2]
        if what in self.slow:
            time.sleep(5)
        if what in self.down:
            raise ConnectionError("no answer")
        return what

    def get(self, path, **_):
        self._ask(path)
        return {"data": {"type": "Plan", "id": "55", "attributes": {"title": "Hope"}, "links": {"self": "x"}}}

    def all(self, path, **_):
        what = self._ask(path)
        note = {"type": "ItemNote", "id": "n1", "attributes": {"category_name": "Vocals", "content": "Lead: Robin"}}
        if what == "items":
            yield {"type": "Item", "id": "a", "attributes": {"title": "Quiet Harbor", "description": "Alto: Ann (Below Robin)"},
                   "relationships": {"song": {"data": {"type": "Song", "id": "s1"}}, "key": {"data": None}}}, {("ItemNote", "n1"): note}
        if what == "team_members":
            for name, status in (("Robin Example", "C"), ("Ann Example", "D")):
                yield {"type": "PlanPerson", "id": name, "attributes": {"name": name, "status": status, "decline_reason": "private", "team_position_name": "Vocals"}}, {}


def test_the_plan_is_kept_as_planning_center_has_it():
    got = records.read_plan(Church(), "1", "55")
    assert got["missing"] == [] and got["plan"]["attributes"]["title"] == "Hope" and "links" not in got["plan"]
    assert got["items"][0]["attributes"]["description"].startswith("Alto") and got["items"][0]["relationships"] == {"song": {"type": "Song", "id": "s1"}}
    assert got["included"][0]["attributes"]["content"] == "Lead: Robin"
    assert [r["attributes"] for r in got["team"]] == [{"name": "Robin Example", "status": "C", "team_position_name": "Vocals"}]


def test_a_part_planning_center_doesnt_give_is_left_out():
    got = records.read_plan(Church(down=("team_members",), slow=("notes",)), "1", "55", wait=0.3)
    assert sorted(got["missing"]) == ["notes", "team"] and got["team"] is None and got["items"]


@pytest.mark.parametrize("client", [lambda: Church(down=("made-up", "items", "notes", "plan_times", "team_members")), None])
def test_a_build_finishes_without_planning_center(root, monkeypatch, client):
    folder = _build(root).parent
    state = json.loads((folder / "service.json").read_text())
    state["plan"].pop("local")
    (folder / "service.json").write_text(json.dumps(state))

    def signed_out():
        raise pc.NotSignedIn("Sign in first.")
    monkeypatch.setattr(pc, "Client", client or signed_out)
    assert app.build_service(root, "1", "made-up", 1.0, "Default")["file"]
    rec = records.load(folder)[0]
    assert rec["planning_center"] is None and rec["service"]["link"].endswith("/plans/made-up") and len(rec["songs"]) == 4


def test_a_build_finishes_when_its_record_cant_be_kept(root, monkeypatch):
    def full(*a, **k):
        raise OSError("no space left")
    monkeypatch.setattr(records, "save", full)
    out = _build(root)
    assert out.exists() and not (out.parent / "Records").exists()
