"""A song changed for one service (weekend.py): the service keeps its own version and everything it makes plays that,
the song and the other services stay as they are, and the version keeps up when the song's sections change."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from bridgework import actions, app, cues, made, pro_playlist, shared, weekend
from bridgework import song_import as si
from bridgework.propresenter import parse_presentation
from test_actions import _day, _plan, _state, root  # noqa: F401  (root: a Library with Hail, and a service on Sunday)
from test_full_service import _clips

ROAD = "Morning Road-The Examples-C-120.00bpm"
HAIL = "Hail-The Examples-C-120.00bpm"


def _song(root, name):
    return si.read_multitracks(root / "Library" / name)


def _put(root, item, pick, kind="Sunday"):
    p = next((root / "Services" / kind).glob("*/service.json"))
    st = json.loads(p.read_text())
    st.setdefault("songs", {}).setdefault(item, {})["arrangement"] = pick
    p.write_text(json.dumps(st))
    return st["plan"]["id"]


def _changed(root, seq=("Verse 1", "Chorus", "Chorus", "Ending")):
    """Morning Road with its chorus twice, for Sunday only. Gives the plan's id."""
    v = weekend.begin(_song(root, ROAD), "Complete Multitracks", [], "whole", folder=ROAD)
    return _put(root, "a", dict(v, sequence=list(seq)))


def _row(root, plan, item):
    return next(r for r in app.plan_payload(root, "", plan)["items"] if r["id"] == item)


def test_it_starts_as_what_plays_now(root):
    v = weekend.begin(_song(root, ROAD), "Complete Multitracks", [], "whole")
    assert v["sequence"] == ["Verse 1", "Chorus", "Ending"] and v["name"] == "Complete Multitracks (changed)"
    assert "library" not in v                    # so an older Bridgework plays the parts that are in it
    # a part Planning Center has and the song doesn't is left out, as it is when the set is built; what it was is kept
    v = weekend.begin(_song(root, ROAD), "Sunday / AM", ["Verse 1", "Tag", "Chorus"], "plan")
    assert v["sequence"] == ["Verse 1", "Chorus"] and v["changed"]["from"]["sequence"] == ["Verse 1", "Tag", "Chorus"]
    assert v["name"] == "Sunday - AM (changed)"
    with pytest.raises(ValueError, match="Ableton set"):
        weekend.begin(_song(root, ROAD), "Live", [{"name": "Verse", "set": "Sets/x.als"}], "library")


def test_everything_the_service_makes_plays_it(root):
    cues.save_devices(root / "Library" / ROAD, [{"name": "Helix", "type": "midi"}])
    before = {f: f.read_bytes() for f in (root / "Library").rglob("*.json")}
    _plan(root, "Youth", [("a", "Morning Road", "C")])
    youth = f"made-up Youth {_day(2)}"
    plain = _row(root, youth, "a")
    plan = _changed(root)
    row = _row(root, plan, "a")
    assert row["arrangement"] == "Complete Multitracks (changed)" and row["version_drift"] == "" and row["version_lost"] == []
    assert row["seconds"] == plain["seconds"] + 8          # four more bars at 120
    heard = app.listen_songs(root, "", plan, ["a"])["songs"]["a"]
    assert heard["sequence"] == ["Verse 1", "Chorus", "Chorus", "Ending"]
    assert [t for _, t in heard["lyrics"]].count("morning comes") == 2
    assert app.rehearsal_set(root, "", plan)["songs"][0]["sequence"] == heard["sequence"]
    out = app.build_service(root, "", plan, 1.0, "Default")
    als_ = next((root / "Services" / "Sunday").glob("*")) / out["file"]
    assert [n for _s, _e, n, *_ in _clips(als_, "Sections")][:5] == ["Count In", "Verse 1", "Chorus", "Chorus", "Count In"]
    assert [n for _s, _e, n, *_ in _clips(als_, "Lyrics Default +LYRICS")].count("morning comes") == 2
    first = pro_playlist.items(als_.with_suffix(".proplaylist"))[0]
    assert [s.text for s in parse_presentation(first.pro).slides_by_uuid(first.arrangement_uuid)].count("morning comes") == 2
    for f, was in before.items():                          # the song itself isn't touched
        assert f.read_bytes() == was, f
    assert _row(root, youth, "a")["seconds"] == plain["seconds"]


def test_it_says_when_what_it_came_from_changed_and_merges_nothing(root):
    f = root / "Library" / HAIL
    short = app.saved_arrangements(f)[0]
    v = weekend.begin(_song(root, HAIL), "Short", short["sequence"], "library", folder=HAIL)
    v["sequence"] = ["Verse 1", "Chorus", "Bridge", "Ending"]
    plan = _put(root, "b", v)
    assert _row(root, plan, "b")["version_drift"] == ""
    cur = si.load_settings(f)
    cur["arrangements"][0]["sequence"] = ["Verse 2", "Ending"]
    si.save_settings(f, cur)
    row = _row(root, plan, "b")
    assert row["version_drift"] == "Short was changed in the song since." and row["sequence"] == v["sequence"]
    cur["arrangements"] = []
    si.save_settings(f, cur)
    assert "any more" in _row(root, plan, "b")["version_drift"]


def test_its_tempo_comes_with_it_and_the_services_own_wins(root):
    v = dict(weekend.begin(_song(root, ROAD), "Slow", ["Verse 1", "Ending"], "library", 100), sequence=["Chorus"])
    plan = _put(root, "a", v)
    assert _row(root, plan, "a")["arrangement_bpm"] == 100 and _row(root, plan, "a")["bpm_override"] == 100
    p = next((root / "Services" / "Sunday").glob("*/service.json"))
    st = json.loads(p.read_text())
    st["songs"]["a"]["bpm"] = 90
    p.write_text(json.dumps(st))
    assert _row(root, plan, "a")["bpm_override"] == 90


def test_parts_follow_the_songs_sections():
    was = [["Count Off", 0, ""], ["Verse", 8, ""], ["Chorus", 24, ""], ["Ending", 40, ""]]
    seq = ["Verse", {"name": "Down", "audio": 2, "lyrics": -1, "slow": {"by": 2, "bars": 2}},
           {"name": "Chorus", "swap": [{"at": 0, "bars": 1, "audio": 2, "from": 2}]}, {"name": "Ending", "cue": 3}]
    assert weekend.refit(seq, was, was, 4) == (seq, [])
    # a download: a name corrected, and the chorus cut in two. The audio stays where it was
    now = [["Count Off", 0, ""], ["Verse 1", 8, ""], ["Chorus", 24, ""], ["Chorus end", 32, ""], ["Ending", 40, ""]]
    got, lost = weekend.refit(seq, was, now, 4)
    assert got == ["Verse 1", {"name": "Down", "audio": 2, "lyrics": -1, "slow": {"by": 2, "bars": 2}},
                   {"name": "Chorus", "swap": [{"at": 0, "bars": 1, "audio": 3, "from": 0}]}, {"name": "Ending", "cue": 4}]
    assert lost == []
    # the chorus is gone (merged into the verse): what pointed at it is said, and nothing points at the wrong section
    got, lost = weekend.refit([{"name": "Down", "audio": 2}], was, [was[0], was[1], was[3]], 4)
    assert got == [{"name": "Down"}] and lost == ["Down"]


def test_a_bridgework_songs_sections_are_followed_when_they_move(tmp_path):
    f, _ = made.create(tmp_path / "Library", tmp_path / "Config", {"title": "Plain", "key": "C", "bpm": 120, "numerator": 4, "count_in": 1,
                       "sections": [{"name": "Verse", "bars": 2}, {"name": "Chorus", "bars": 4}, {"name": "Ending", "bars": 1}]})
    v = weekend.begin(si.read_multitracks(f), "Plain", [], "whole")
    v["sequence"] = [{"name": "Down", "audio": 2}, "Ending"]
    secs = made.load(f)["sections"]
    made.update(f, tmp_path / "Config", {"sections": [secs[1], secs[0], secs[2]]})
    got, lost = weekend.fit(v, si.read_multitracks(f))
    assert got["sequence"] == [{"name": "Down", "audio": 1}, "Ending"] and lost == []


def test_saved_to_the_song_and_found_from_another_week(root):
    plan = _changed(root)
    f = root / "Library" / ROAD
    kept = weekend.save_to_song(root, f, " Two choruses ", ["Verse 1", "Chorus", "Chorus"], 100)
    assert kept == {"name": "Two choruses", "sequence": ["Verse 1", "Chorus", "Chorus"], "bpm": 100}
    assert [a["name"] for a in app.saved_arrangements(f)] == ["Two choruses"]
    with pytest.raises(ValueError, match="already has"):
        weekend.save_to_song(root, f, "two choruses", ["Chorus"])
    shared.Locks(f / si.OUTPUT_FOLDER).acquire("someone")
    with pytest.raises(ValueError, match="Song editor"):
        weekend.save_to_song(root, f, "Other", ["Chorus"])
    here = next((root / "Services" / "Sunday").glob("*")).relative_to(root / "Services").as_posix()
    assert [x["service"] for x in weekend.elsewhere(root, ROAD)] == ["Sunday"]
    assert weekend.elsewhere(root, ROAD, here) == [] and weekend.elsewhere(root, HAIL) == []
    assert plan


def test_an_ai_picking_an_arrangement_sets_it_aside(root):
    v = dict(weekend.begin(_song(root, HAIL), "Short", ["Verse 1", "Chorus", "Ending"], "library"), sequence=["Chorus"])
    _put(root, "b", v)
    svc = actions.read_service(root)
    actions.use_arrangement(root, svc["service"], "b", "Short")
    assert _state(root)["songs"]["b"]["kept"] == v and _state(root)["songs"]["b"]["arrangement"]["library"]
    actions.undo(root)
    assert _state(root)["songs"]["b"] == {"arrangement": v}


def test_an_action_reads_changes_and_undoes_it_with_no_page_open(root):
    svc = actions.read_service(root)["service"]
    clean = _state(root)
    library = {f: f.read_bytes() for f in (root / "Library").rglob("*.json")}
    now = actions.service_arrangement(root, svc, "a")
    assert now["sequence"] == ["Verse 1", "Chorus", "Ending"] and not now["changed"]
    assert _state(root) == clean                                 # reading starts nothing
    down = ["Verse 1", "Chorus", {"name": "Down", "audio": 2, "lyrics": -1}, "Ending"]
    got = actions.change_for_service(root, svc, "a", now["sequence"], down)
    assert got["changed"] and got["sequence"] == down and got["from"] == "Complete Multitracks"
    more = actions.change_for_service(root, svc, "a", down, down[1:])
    assert more["sequence"] == down[1:] and _state(root)["songs"]["a"]["arrangement"]["changed"]["from"]["kind"] == "plan"
    with pytest.raises(ValueError, match="since"):               # worked out from what it was before
        actions.change_for_service(root, svc, "a", down, ["Chorus"])
    with pytest.raises(ValueError):
        actions.change_for_service(root, svc, "a", down[1:], ["Nowhere"])
    actions.undo(root)
    assert actions.service_arrangement(root, svc, "a")["sequence"] == down
    actions.undo(root)
    assert "a" not in (_state(root).get("songs") or {})
    for f, was in library.items():
        assert f.read_bytes() == was, f


def test_an_actions_change_starts_from_the_pick_and_undo_brings_back_what_was_set_aside(root):
    svc = actions.read_service(root)["service"]
    actions.use_arrangement(root, svc, "b", "Short")
    now = actions.service_arrangement(root, svc, "b")
    assert now["from"] == "Short"
    actions.change_for_service(root, svc, "b", now["sequence"], ["Chorus", "Ending"])
    assert _state(root)["songs"]["b"]["arrangement"]["changed"]["from"]["kind"] == "library"
    actions.use_arrangement(root, svc, "b", "Short")             # sets it aside
    before = _state(root)["songs"]["b"]
    actions.change_for_service(root, svc, "b", now["sequence"], ["Bridge", "Ending"])
    assert "kept" not in _state(root)["songs"]["b"]
    actions.undo(root)
    assert _state(root)["songs"]["b"] == before and before["kept"]["sequence"] == ["Chorus", "Ending"]


def test_the_page_asks_for_it(root):
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler({"root": root}))
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def ask(path, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}{path}", json.dumps(body).encode() if body else None,
                                     {"Content-Type": "application/json"})
        try:
            return json.loads(urllib.request.urlopen(req).read())
        except urllib.error.HTTPError as e:
            return json.loads(e.read())
    try:
        v = ask("/api/service/version", {"song": ROAD, "name": "Full", "sequence": [], "kind": "plan"})["version"]
        assert v["sequence"] == ["Verse 1", "Chorus", "Ending"] and v["changed"]["song"] == ROAD
        assert ask("/api/service/version", {"song": ROAD, "version": v})["version"] == v
        assert "error" in ask("/api/service/version", {"song": ROAD, "name": "Full", "kind": "nonsense"})
        kept = ask("/api/service/version/save", {"song": ROAD, "name": "Kept", "sequence": ["Chorus"]})
        assert kept["arrangement"]["name"] == "Kept" and kept["song"]["folder"] == ROAD
        assert ask("/api/service/versions?song=Hail") == {"versions": []}
    finally:
        server.shutdown()


def test_its_window_has_the_mix_windows_buttons_and_keeps_nothing_by_itself():
    page = app.PAGE_FILE.read_text(encoding="utf-8")
    assert 'hereBtns(w,{what:"arrangement"' in page and 'hereBtns(w,{what:"mix"' in page
    told = page.split("function hear(e)", 1)[1].split("window.addEventListener", 1)[0]       # each change in the window
    assert "versionChanged" in told and "verPut" not in told and "svEdit" not in told
