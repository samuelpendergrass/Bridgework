"""The section bars in the Library's Arrangements panel (app.arrangement_sections)."""
import json
import urllib.parse
import urllib.request
import threading
from http.server import ThreadingHTTPServer

from bridgework import app
from bridgework import song_import as si
from test_actions import HAIL, root  # noqa: F401 (root is a fixture)


def _by_name(folder):
    got = app.arrangement_sections(folder)
    return {a["name"]: a for a in got["arrangements"]}


def test_each_arrangement_has_its_sections_in_bars(root):
    folder = next((root / "Library").glob("Hail-*"))
    got = _by_name(folder)
    whole = got[folder.name]
    assert whole["default"] and [n for n, _ in whole["sections"]] == [n for n, _ in HAIL if n and n != "Count Off"]
    assert whole["sections"][0] == ["Verse 1", 4]
    assert got["Short"]["sections"] == [["Verse 1", 4], ["Chorus", 4], ["Ending", 4]]


def test_a_shortened_part_is_its_own_length_and_one_bad_arrangement_says_why(root):
    folder = next((root / "Library").glob("Hail-*"))
    s = si.load_settings(folder)
    s["arrangements"] = [{"name": "Half", "sequence": [{"name": "Verse 1", "bars": 2}, "Bridge"]},
                         {"name": "Old", "sequence": ["Verse 1", "Vamp"]}, {"name": "New", "sequence": []}]
    si.save_settings(folder, s)
    got = _by_name(folder)
    assert got["Half"]["sections"] == [["Verse 1", 2], ["Bridge", 4]]
    assert "Vamp" in got["Old"]["error"] and got["Old"]["sections"] == []
    assert got["New"]["sections"] == [] and "error" not in got["New"]


def test_a_song_that_cant_be_read_says_so(root):
    folder = next((root / "Library").glob("Hail-*"))
    (folder / "MultiTrack.als").write_bytes(b"not a set")
    got = app.arrangement_sections(folder)
    assert got["error"] and got["arrangements"] == []


def test_the_page_can_ask_for_them(root):
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler({"root": root}))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        name = next((root / "Library").glob("Hail-*")).name
        with urllib.request.urlopen(f"http://127.0.0.1:{server.server_address[1]}/api/library/sections?folder="
                                    + urllib.parse.quote(name)) as r:
            assert [a["name"] for a in json.loads(r.read())["arrangements"]] == [name, "Short"]
    finally:
        server.shutdown()
