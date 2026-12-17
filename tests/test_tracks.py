"""The Tracks tab's one list: recorded tracks and added files, each with a role; the Reference is the
track with the Reference role (it used to be song.json's "reference")."""
from pathlib import Path

from bridgework import custom_tracks as ct
from bridgework import song_import as si


def _folder(tmp_path: Path) -> Path:
    f = tmp_path / "Song"
    (f / "Bridgework" / "Reference").mkdir(parents=True)
    for n in ("Album.wav", "Alto.mp3", "Live.wav"):
        (f / "Bridgework" / "Reference" / n).write_bytes(b"x")
    return f


def test_an_old_reference_moves_into_the_tracks_once(tmp_path):
    f = _folder(tmp_path)
    si.save_settings(f, {"routes": {"Bass": "Bass"}, "reference": {"file": "Bridgework/Reference/Album.wav", "offset": 1.5,
                                                                   "name": "Ref", "aux": None, "in_set": True, "key": "A"}})
    tracks = ct.load(f)["tracks"]
    assert [(t["id"], t["role"], t["name"], t["file"], t["offset"]) for t in tracks] == \
        [("ref", "reference", "Ref", "Bridgework/Reference/Album.wav", 1.5)]
    assert {k: v for k, v in si.load_settings(f).items() if k != "format"} == {"routes": {"Bass": "Bass"}}   # the rest kept
    assert ct.reference(f) == {"file": "Bridgework/Reference/Album.wav", "offset": 1.5, "in_set": True, "aux": None,
                               "name": "Ref", "key": "A"}
    # an older copy of the app wrote song.json again: what it wrote wins, the track keeps its id
    si.save_settings(f, {"reference": {"file": "Bridgework/Reference/Live.wav", "offset": 0}})
    assert ct.reference(f)["file"] == "Bridgework/Reference/Live.wav" and ct.load(f)["tracks"][0]["id"] == "ref"
    si.save_settings(f, {"reference": {}})                                # ... or removed it
    assert ct.reference(f) == {} and ct.load(f)["tracks"] == []


def test_one_reference_and_only_a_file_can_be_it(tmp_path):
    f = _folder(tmp_path)
    data = ct.save(f, {"tracks": [
        {"id": "a", "name": "Alto", "role": "harmony", "file": "Bridgework/Reference/Alto.mp3", "offset": 0.5},
        {"id": "b", "name": "House bass", "role": "reference", "takes": {}},             # recorded: can't be the reference
        {"id": "c", "name": "Album", "role": "reference", "file": "Bridgework/Reference/Album.wav"},
        {"id": "d", "name": "Live", "role": "reference", "file": "Bridgework/Reference/Live.wav"},   # a second one
        {"id": "e", "name": "Stem", "file": "MultiTracks/Bass.wav"}]})                 # a download stem is no added file
    got = {t["id"]: (t["role"], t.get("file")) for t in data["tracks"]}
    assert got["c"] == ("reference", "Bridgework/Reference/Album.wav")
    assert got["d"][0] == "instrument" and got["b"][0] == "instrument" and got["a"][0] == "harmony"
    assert got["e"] == ("instrument", None) and data["tracks"][0]["id"] == "c"          # the reference first
    assert [t["id"] for t in ct.recorded(data)] == ["b", "e"]
    # an added harmony file made the reference: it takes over, the old reference track goes
    ct.set_reference(f, {"file": "Bridgework/Reference/Alto.mp3", "offset": 0.5, "name": "Alto", "in_set": False})
    roles = {t["id"]: t["role"] for t in ct.load(f)["tracks"]}
    assert roles == {"a": "reference", "b": "instrument", "d": "instrument", "e": "instrument"}
    ct.set_reference(f, None)
    assert ct.reference(f) == {} and "a" not in {t["id"] for t in ct.load(f)["tracks"]}


def test_saving_recorded_tracks_keeps_the_files(tmp_path, monkeypatch):
    import json, threading, urllib.request
    from http.server import ThreadingHTTPServer
    from bridgework import editor
    from tests.test_engine import _detected_song
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    f = _detected_song(tmp_path)
    (f / "Bridgework" / "Reference").mkdir(parents=True)
    (f / "Bridgework" / "Reference" / "Album.wav").write_bytes(b"x")
    ct.set_reference(f, {"file": "Bridgework/Reference/Album.wav", "offset": 0, "name": "Reference"})
    server = ThreadingHTTPServer(("127.0.0.1", 0), editor.make_handler(f))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/api/custom", method="POST",
                                     data=json.dumps({"custom": {"tracks": [{"id": "t1", "name": "Harmony high", "takes": {}}]}}).encode(),
                                     headers={"Content-Type": "application/json", "X-Editor-Session": "t"})
        with urllib.request.urlopen(req) as r:
            sent = json.loads(r.read())["custom"]["tracks"]
    finally:
        server.shutdown()
    assert [t["id"] for t in sent] == ["t1"]                               # the page gets the recorded ones
    assert [(t["id"], t["role"]) for t in ct.load(f)["tracks"]] == [("ref", "reference"), ("t1", "harmony")]


def test_borrowing_brings_the_reference_and_added_files(tmp_path):
    from bridgework import library as lib
    a, b = _folder(tmp_path / "a"), tmp_path / "b" / "Song"
    b.mkdir(parents=True)
    ct.set_reference(a, {"file": "Bridgework/Reference/Album.wav", "offset": 2.0, "name": "Reference"})
    data = ct.load(a)
    ct.save(a, {"tracks": data["tracks"] + [{"id": "alto", "name": "Alto", "role": "harmony",
                                             "file": "Bridgework/Reference/Alto.mp3"}]})
    items = lib._contents(a)
    assert items["reference"]["name"] == "Album.wav" and set(k for k in items if k.startswith("custom:")) == {"custom:alto"}
    done = lib.bring(tmp_path, b, a, ["reference", "custom:alto"], snapshot=False)
    assert "reference" in done and (b / "Bridgework" / "Reference" / "Album.wav").is_file()
    assert (b / "Bridgework" / "Reference" / "Alto.mp3").is_file()
    assert ct.reference(b)["offset"] == 2.0
    assert [(t["id"], t["role"]) for t in ct.load(b)["tracks"]] == [("ref", "reference"), ("alto", "harmony")]
