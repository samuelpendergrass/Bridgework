"""Sorting the Library: what past services played (plays.py), when a song was added, and the page's order."""
import json
import shutil
import subprocess

import pytest

from bridgework import app, past, planning_center as pc, plays
from bridgework import library as libids
from tests.test_library import _song


@pytest.fixture
def church(tmp_path, monkeypatch):
    """Weekends is a Planning Center folder with Sunday (type 1) in it; Youth (type 2) is in none of the Library's."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    root = tmp_path / "Tracks"
    lib = root / "Library"
    (lib / "Weekends" / "Old").mkdir(parents=True)
    (lib / "Loose").mkdir()
    libids.link_pco(lib / "Weekends", "77")
    for n in ("Hail-Band-A-70.00bpm", "Gratitude-Brandon Lake-B-72.00bpm", "Center (Live)-Church-Ab-66.00bpm", "Center-Other-G-68.00bpm"):
        _song(lib / "Weekends", n)

    class C:
        reads = []
        plans = {"1": [("s3", "2026-12-20", ["Hail", "Gratitude", "Hail"]), ("s2", "2026-12-13", []), ("s1", "2026-12-06", ["Hail", "Not Here"])],
                 "2": [("y1", "2026-12-16", ["Center"])]}
        refuse = None

    def songs(client, st, plan):
        C.reads.append(plan)
        if C.refuse:
            raise C.refuse
        return [{"song_id": "", "title": t, "item": t} for t in next(x[2] for x in C.plans[st] if x[0] == plan)]
    C.reads = []
    monkeypatch.setattr(pc, "service_types", lambda c: [pc.ServiceType("1", "Sunday", "78"), pc.ServiceType("2", "Youth", "")])
    monkeypatch.setattr(pc, "folders", lambda c, fresh=False: [pc.Folder("77", "Weekends", ""), pc.Folder("78", "Inner", "77")])
    monkeypatch.setattr(pc, "plans_before", lambda c, st, until: [pc.Plan(i, st, "", d, d + "T17:00:00Z") for i, d, _ in C.plans[st]])
    monkeypatch.setattr(pc, "plan_songs", songs)
    for m, k, v in ((past, "_READ", {}), (past, "_PLANS", {}), (plays, "_kept", None), (plays, "_match", {}), (plays, "_picks", {})):
        monkeypatch.setattr(m, k, v)
    C.root = root
    return C


W = "Weekends/"
HAIL, GRAT, CENTER, OTHER = W + "Hail-Band-A-70.00bpm", W + "Gratitude-Brandon Lake-B-72.00bpm", W + "Center (Live)-Church-Ab-66.00bpm", W + "Center-Other-G-68.00bpm"


def test_a_folder_goes_by_its_own_services(church):
    got = plays.services(church.root, "Weekends", client=object())
    assert got["of"] == "Weekends" and not got["more"]
    # once a service however often it's in it; a service with no songs isn't one; a song that isn't here leaves no mark
    assert [(s["date"][:10], s["songs"]) for s in got["services"]] == [("2026-12-20", [HAIL, GRAT]), ("2026-12-06", [HAIL])]
    assert plays.services(church.root, "Weekends/Old", client=object())["of"] == "Weekends"      # a folder in it: the same


def test_all_songs_and_folders_outside_planning_center_go_by_every_service(church):
    for rel in ("", "Loose"):
        got = plays.services(church.root, rel, client=object())
        assert got["of"] == "" and [s["date"][:10] for s in got["services"]] == ["2026-12-20", "2026-12-16", "2026-12-06"]
    assert sorted(got["services"][1]["songs"]) == sorted([CENTER, OTHER])        # two versions, and nothing says which


def test_the_saved_service_says_which_version(church):
    d = church.root / "Services" / "Youth" / "2026-12-16"
    d.mkdir(parents=True)
    (d / "service.json").write_text(json.dumps({"format": 1, "plan": {"id": "y1", "service_type_id": "2", "date": "2026-12-16"},
                                                "plan_items": [{"id": "9", "position": 1, "kind": "song", "title": "Center", "key": "G"}],
                                                "songs": {"9": {"folder": OTHER}}}))
    assert plays.services(church.root, "", client=object())["services"][1]["songs"] == [OTHER]


def test_back_to_the_start_of_a_year_however_many_there_are(church, monkeypatch):
    got = plays.services(church.root, "Weekends", "2026-12-10T00:00:00Z", client=object())
    assert [s["date"][:10] for s in got["services"]] == ["2026-12-20"] and "s1" not in church.reads and not got["more"]
    days = [f"2025-{m:02}-{d:02}" for m in range(1, 13) for d in range(1, 21)]
    church.plans["1"] = [(d, d, ["Hail"]) for d in reversed(days)]
    monkeypatch.setattr(past, "_PLANS", {})
    monkeypatch.setattr(pc, "plans_before", lambda c, st, until: [pc.Plan(i, st, "", d, d + "T17:00:00Z") for i, d, _ in church.plans[st] if d + "T17:00:00Z" <= until][:100])
    assert len(plays.services(church.root, "Weekends", "2025-01-01T00:00:00Z", client=object())["services"]) == 240
    assert len(plays.services(church.root, "Weekends", client=object())["services"]) == 100       # last played: a page of each kind


def test_none_are_read_twice(church, monkeypatch):
    plays.services(church.root, "", client=object())
    n = len(church.reads)
    monkeypatch.setattr(past, "_READ", {})
    monkeypatch.setattr(plays, "_kept", None)           # the app opened again: they're on this Mac
    assert len(plays.services(church.root, "", client=object())["services"]) == 3 and len(church.reads) == n


def test_it_stops_after_a_few_seconds_and_goes_on_when_asked_again(church, monkeypatch):
    monkeypatch.setattr(plays, "FOR", -1)
    got = plays.services(church.root, "Weekends", client=object())
    assert got["services"] == [] and got["more"]
    monkeypatch.setattr(plays, "FOR", 3)
    assert len(plays.services(church.root, "Weekends", client=object())["services"]) == 2


def test_a_failed_read_says_so_and_isnt_kept_as_nothing_played(church):
    church.refuse = ConnectionError("no network")
    with pytest.raises(ConnectionError):
        plays.services(church.root, "Weekends", client=object())
    church.refuse = None
    assert len(plays.services(church.root, "Weekends", client=object())["services"]) == 2


def test_when_a_song_was_added_is_read_every_time(church):
    for _ in range(2):                                  # the second is from this Mac's cache
        p = app.library_payload(church.root)
        assert all(s["added"] > 1.6e9 for s in p["songs"])
    assert libids.added(church.root / "gone") == 0


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_orders():
    page = app.PAGE_FILE.read_text(encoding="utf-8")
    js = page[page.index("const keyNum="):page.index("async function needPlays")]
    out = subprocess.run(["node", "-e", "const recall=(k,d)=>d;" + js + """
      const S=[["b","Zed","A#",70.5,30],["a","","Bb",120,10],["C","Abe","",null,0],["a2","Abe","Am",70,20]].map(([title,artist,key,bpm,added])=>({title,artist,key,bpm,added,folder:title}));
      const go=(by,flip,ago)=>{Object.assign(SORT,{by,flip,ago:ago||0});PLAYS.seen=null;return sortSongs(S.slice()).map(s=>s.title).join(" ")};
      const o={name:go("name"),back:go("name",true),artist:go("artist"),key:go("key"),bpm:go("bpm"),fast:go("bpm",true),added:go("added"),old:go("added",true),none:go("count")};
      const y=new Date().getFullYear(),on=(ago,day)=>(y-ago)+"-"+day+"T18:00:00Z";
      PLAYS.rows=[{date:on(0,"01-05"),songs:["b"]},{date:on(1,"12-13"),songs:["a","C"]},{date:on(1,"12-06"),songs:["a"]},{date:on(2,"12-06"),songs:["C"]}];
      Object.assign(o,{count:go("count"),least:go("count",true,1),year:go("count",false,1),last:go("last"),ago:go("last",true)});
      console.log(JSON.stringify(o))"""], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == {
        "name": "a a2 b C", "back": "C b a2 a", "artist": "a2 C b a", "key": "a2 b a C", "bpm": "a2 b a C", "fast": "a b a2 C",
        "added": "b a2 a C", "old": "a a2 b C", "none": "a a2 b C",
        "count": "b a a2 C", "least": "a2 b C a", "year": "a C a2 b", "last": "b a C a2", "ago": "a C b a2"}
