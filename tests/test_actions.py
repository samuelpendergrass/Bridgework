"""What an AI can ask for (bridgework/actions.py), and the add-on that passes Claude's calls on (connect/claude). The
example is Sam's: "tag Hail this week after Speak, starting from ch2, through the bridge and ending with a down ch",
where the song already ends that way, so the answer is the song from the second chorus on."""
import array
import datetime
import importlib.util
import json
import shutil
import subprocess
import threading
import time
import wave
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from bridgework import __version__, actions, app, libcache, shared, songcache
from bridgework import song_import as si
from test_full_service import _tracks_folder, _write_set

ADDON = Path(__file__).parents[1] / "connect" / "claude"
# at 120, a bar is 2 seconds; every chorus has the same name, as downloads often have it
HAIL = [("Count Off", 0), ("Verse 1", 4), ("Chorus", 20), ("Verse 2", 36), ("Chorus", 52), ("Instrumental", 68), ("Bridge", 84),
        ("Chorus", 100), ("Ending", 116), ("", 132)]
DOWN = (100, 116)            # no drums in the last chorus, and the piano comes down
STEMS = {"Click": None, "Guide": None, "Drums": 0.0, "Piano": 0.3}      # what's left of each in the down chorus


def _hail(lib: Path) -> Path:
    folder = lib / "Hail-The Examples-C-120.00bpm"
    (folder / "MultiTracks").mkdir(parents=True)
    for name, down in STEMS.items():
        loud = lambda beat: 0 if beat < 4 else 20000 * (down if down is not None and DOWN[0] <= beat < DOWN[1] else 1)
        with wave.open(str(folder / "MultiTracks" / f"{name}.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(1000)
            w.writeframes(array.array("h", [int(loud(i / 500)) * (1 if i % 2 else -1) for i in range(132 * 500)]).tobytes())
    _write_set(folder / "MultiTrack.als", "".join(
        f'<AudioTrack Id="{i}"><Name><EffectiveName Value="{s}" /></Name><Color Value="3" />'
        f'<RelativePath Value="MultiTracks/{s}.wav" /></AudioTrack>' for i, s in enumerate(STEMS, 1)), 120, HAIL)
    si.save_settings(folder, {"arrangements": [{"name": "Short", "sequence": ["Verse 1", "Chorus", "Ending"], "locked": True}],
                              "routes": {"Piano": "Piano"}})
    return folder


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(libcache, "_mem", None)
    monkeypatch.setattr(songcache, "_facts", None)
    root = _tracks_folder(tmp_path / "Tracks")
    _hail(root / "Library")
    _plan(root, "Sunday", [("a", "Morning Road", "C"), ("b", "Hail", "C"), ("c", "Quiet Harbor", "E")])
    return root


def _day(n):
    return (datetime.date.today() + datetime.timedelta(days=n)).isoformat()


def _plan(root, kind, songs, date=None, dates=""):
    date = date or _day(2)
    folder = root / "Services" / kind / f"{date} {kind} - Example"
    folder.mkdir(parents=True)
    (folder / "service.json").write_text(json.dumps(
        {"plan": {"id": f"made-up {kind} {date}", "local": True, "service_type": kind, "title": "Example", "date": date, "dates": dates},
         "plan_items": [{"id": i, "position": n, "kind": "song", "title": t, "key": k} for n, (i, t, k) in enumerate(songs, 1)]}))
    return folder


def _state(root):
    return json.loads(next((root / "Services" / "Sunday").glob("*/service.json")).read_text())


def test_the_tag_is_the_song_from_chorus_2_on(root):
    svc = actions.run(root, "read_service", {})
    item = next(x for x in svc["items"] if x["title"] == "Hail")
    assert item["comes_after"] == "Morning Road" and item["how"].startswith("straight after")
    song = actions.run(root, "read_song", {"song": item["song"]})
    secs = song["sections"]
    assert [x["name"] for x in secs] == ["Verse 1", "Chorus", "Verse 2", "Chorus", "Instrumental", "Bridge", "Chorus", "Ending"]
    assert secs[6]["out"] == ["Drums"] and secs[6]["light"] == ["Piano"] and secs[6]["fullness"] < 30    # its own down chorus
    assert secs[3]["fullness"] == 100 and "out" not in secs[3]
    tag = {"song": item["song"], "sections": [4, 5, 6, 7, 8]}
    got = actions.run(root, "try_arrangement", tag)
    assert got["what"] == "This is the song as recorded, from Chorus to its own ending. Nothing is moved or repeated."
    assert got["seconds"] == 40 and got["saved"] is False
    folder = root / "Library" / item["song"]
    before = si.load_settings(folder)
    actions.run(root, "add_arrangement", {**tag, "name": "Tag"})
    after = si.load_settings(folder)
    assert after["arrangements"][:1] == before["arrangements"] and after["routes"] == before["routes"]     # the rest is untouched
    from bridgework import arrange
    placed = [p.src_start for p in arrange.place(si.read_multitracks(folder), after["arrangements"][1]["sequence"])[0]]
    assert placed == [0, 52, 68, 84, 100, 116]           # the second chorus, not the first, after the count-in
    used = actions.run(root, "use_arrangement", {"service": svc["service"], "item": "b", "arrangement": "tag", "stop_before": True})
    assert used["now"]["arrangement"] == "Tag" and used["now"]["how"] == "playback pauses before it"
    assert _state(root)["songs"]["b"]["arrangement"]["library"] is True
    assert "what it did before" in actions.run(root, "undo", {})["done"]
    assert "arrangement" not in (_state(root).get("songs") or {}).get("b", {}) and not _state(root).get("transitions")
    actions.run(root, "undo", {})
    assert si.load_settings(folder)["arrangements"] == before["arrangements"]
    with pytest.raises(ValueError, match="nothing to undo"):
        actions.run(root, "undo", {})


def test_the_first_of_two_choruses_is_not_the_second(root):
    s = si.read_multitracks(next((root / "Library").glob("Hail*")))
    from bridgework import arrange
    for sections in ([4], [2], [7, 8], [4, 6, 4, 8], [2, 7], [8, 1]):
        placed = [p.src_start for p in arrange.place(s, actions._sequence(s, sections))[0]][1:]
        assert placed == [HAIL[n][1] for n in sections]


def test_what_the_arrangement_is_said_to_be(root):
    say = lambda *n: actions.run(root, "try_arrangement", {"song": "Hail", "sections": list(n)})["what"]
    assert say(*range(1, 9)) == "This is the whole song as recorded."
    assert "one unbroken stretch" in say(4, 5, 6) and "before the song's own ending" in say(4, 5, 6)
    assert "Bridge to Bridge" in say(6, 6, 7, 8) and "own ending" not in say(6, 6, 7, 8)


def test_what_cant_be_done_is_said_and_nothing_changes(root):
    folder = next((root / "Library").glob("Hail*"))
    was = si.load_settings(folder)
    for name, values, why in (
            ("add_arrangement", {"song": "Hail", "name": "short", "sections": [1]}, "already has"),
            ("add_arrangement", {"song": "Hail", "name": "A/B", "sections": [1]}, "can't contain"),
            ("add_arrangement", {"song": "Hail", "name": "x", "sections": [9]}, "no section 9"),
            ("add_arrangement", {"song": "Hail", "name": "x", "sections": []}, "section numbers"),
            ("add_arrangement", {"song": "Nowhere At All", "name": "x", "sections": [1]}, "isn't in the Library"),
            ("add_arrangement", {"song": "../../Services", "name": "x", "sections": [1]}, "isn't in the Library"),
            ("add_arrangement", {"song": "Hail", "sections": [1]}, "needs name"),
            ("read_service", {"service": "../Library"}, "no saved service"),
            ("read_song", {"song": "Hail", "extra": 1}, "doesn't take"),
            ("delete_everything", {}, "no action")):
        with pytest.raises(ValueError, match=why):
            actions.run(root, name, values)
    lock = shared.Locks(folder / si.OUTPUT_FOLDER)
    lock.acquire("a page")
    with pytest.raises(ValueError, match="open in the Song editor"):
        actions.run(root, "add_arrangement", {"song": "Hail", "name": "x", "sections": [1]})
    assert lock.current()["session"] == "a page" and si.load_settings(folder) == was


def test_undo_leaves_what_someone_changed_since(root):
    svc = actions.run(root, "read_service", {})["service"]
    actions.run(root, "use_arrangement", {"service": svc, "item": "b", "arrangement": "Short"})
    state = _state(root)
    state["songs"]["b"]["arrangement"] = {"name": "Mine", "sequence": ["Chorus"]}
    app.save_state(root, svc, state, shared.revision(root / "Services" / svc / "service.json"))
    with pytest.raises(ValueError, match="changed in Bridgework since"):
        actions.run(root, "undo", {})
    assert _state(root)["songs"]["b"]["arrangement"]["name"] == "Mine"


def test_two_services_on_one_day_have_to_be_told_apart(root):
    _plan(root, "Youth", [("z", "Hail", "C")])
    with pytest.raises(ValueError, match="2 services fit"):
        actions.run(root, "read_service", {})
    assert actions.run(root, "read_service", {"service": "youth"})["service"].startswith("Youth/")


def test_the_next_service_unless_another_is_named(root):
    _plan(root, "Youth", [("z", "Hail", "C")], _day(5))
    _plan(root, "Sunday", [("y", "Hail", "C")], _day(9))
    _plan(root, "Sunday", [("x", "Hail", "C")], _day(-5))
    read = lambda **v: actions.run(root, "read_service", v)
    got = read()
    assert got["service"] == f"Sunday/{_day(2)} Sunday - Example" and "none was named" in got["picked"]
    d = datetime.date.today() + datetime.timedelta(days=2)
    assert got["called"].startswith("Sunday · Example (") and f"{d:%A}, {d:%B} {d.day}" in got["called"]
    assert [x["service"][:6] for x in got["also_coming_up"]] == ["Youth/", "Sunday"]       # soonest first, none that's past
    assert read(service="Youth")["items"][0]["item"] == "z"
    assert read(service=_day(9))["items"][0]["item"] == "y" and read(service=_day(-5))["items"][0]["item"] == "x"
    assert read(service="sunday")["service"] == got["service"]                             # the next of several
    with pytest.raises(ValueError, match="Add from Planning Center"):
        read(service=_day(30))
    with pytest.raises(ValueError, match="Use the folder"):                                 # saving takes no guesses
        actions.run(root, "use_arrangement", {"service": "youth", "item": "z", "arrangement": "Short"})
    done = actions.run(root, "use_arrangement", {"service": read(service="youth")["service"], "item": "z", "arrangement": "Short"})
    assert "in Youth · Example (" in done["done"]


def test_a_weekend_service_is_still_the_next_one_on_its_second_day(root):
    a, b = (datetime.date.today() + datetime.timedelta(days=n) for n in (-1, 0))
    _plan(root, "Weekend", [("w", "Hail", "C")], a.isoformat(), f"{a:%B} {a.day} & {b:%B} {b.day}, {b.year}")
    assert actions.run(root, "read_service", {})["service"].startswith("Weekend/")


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_add_on_talks_to_bridgework(root, tmp_path):
    spec = importlib.util.spec_from_file_location("pack", ADDON / "pack.py")
    pack = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pack)
    with zipfile.ZipFile(pack.pack(tmp_path / "out")) as z:
        assert sorted(z.namelist()) == ["manifest.json", "server.js", "tools.json"]
        z.extractall(tmp_path / "addon")
        assert json.loads(z.read("manifest.json"))["version"] == __version__       # the release's, not one of its own
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler({"root": root}))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]

    def talk(*messages):
        got = subprocess.run(["node", str(tmp_path / "addon" / "server.js")], capture_output=True, text=True, timeout=60, check=True,
                             input="".join(json.dumps({"jsonrpc": "2.0", **m}) + "\n" for m in messages), env={
                                 "PATH": str(Path(shutil.which("node")).parent), "BRIDGEWORK_PORT": str(port)}).stdout
        return {x["id"]: x for x in map(json.loads, got.splitlines())}
    ask = ({"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}, {"method": "notifications/initialized"},
           {"id": 2, "method": "tools/list"}, {"id": 3, "method": "tools/call", "params": {"name": "read_song", "arguments": {"song": "Hail"}}},
           {"id": 4, "method": "tools/call", "params": {"name": "read_song", "arguments": {"song": "Nope At All"}}}, {"id": 5, "method": "x"})
    try:
        got = talk(*ask)
    finally:
        server.shutdown()
        server.server_close()
    assert got[1]["result"]["protocolVersion"] == "2025-06-18" and "try_arrangement" in got[1]["result"]["instructions"]
    assert [t["name"] for t in got[2]["result"]["tools"]] == list(actions.ACTIONS)
    assert json.loads(got[3]["result"]["content"][0]["text"])["title"] == "Hail"
    assert got[4]["result"]["isError"] and "isn't in the Library" in got[4]["result"]["content"][0]["text"]
    assert got[5]["error"]["code"] == -32601 and len(got) == 5
    closed = talk(*ask)                       # Bridgework isn't open: the actions are still listed, and a call says so
    assert closed[2] == got[2] and "isn't open" in closed[3]["result"]["content"][0]["text"]
