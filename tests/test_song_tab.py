"""The Song tab: a key corrected for a song with tracks, and the tab names the app and the Library use."""
import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from bridgework import editor, made, song_import as si
from tests.test_engine import _detected_song


def _post(port, path, body):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "X-Editor-Session": "test"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _serve(folder):
    server = ThreadingHTTPServer(("127.0.0.1", 0), editor.make_handler(folder))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1]


def test_a_downloads_key_can_be_corrected_and_put_back(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    f = _detected_song(tmp_path)
    f = f.rename(f.with_name("Plain (Live)-Test Artist-C-120.00bpm"))     # the key comes from the folder name
    detected = si.read_multitracks(f).key
    assert detected == "C"
    server, port = _serve(f)
    try:
        code, got = _post(port, "/api/key", {"key": "Bb"})
        assert code == 200 and got["song"]["key"] == "Bb" and got["song"]["key_detected"] == detected
        song = si.read_multitracks(f)
        assert song.key == "Bb" and song.key_detected == detected and si.load_settings(f)["key"] == "Bb"
        assert si.read_multitracks(f, edits=False).key == detected        # the set as it came is untouched
        code, got = _post(port, "/api/key", {"key": "H#"})
        assert code == 400 and si.read_multitracks(f).key == "Bb"
        code, got = _post(port, "/api/key", {"key": "C"})                 # the folder's own key again: the correction goes
        assert code == 200 and "key" not in si.load_settings(f) and got["song"]["key"] == "C"
    finally:
        server.shutdown()


def test_a_song_without_tracks_keeps_its_key_with_its_sections(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    lib = tmp_path / "Library"
    lib.mkdir()
    f, _ = made.create(lib, tmp_path / "cfg", {"title": "Plain", "key": "G", "bpm": 72,
                                               "sections": [{"name": "Verse 1", "bars": 8}]})
    s = si.load_settings(f)
    s["key"] = "D"                       # a stray correction never overrides a song without tracks
    si.save_settings(f, s)
    assert si.read_multitracks(f).key == "G"
    server, port = _serve(f)
    try:
        code, got = _post(port, "/api/key", {"key": "A"})
        assert code == 400 and "Bridgework song" in got["error"]
    finally:
        server.shutdown()


def test_old_tab_names_open_tracks_and_the_library_points_at_the_new_tabs():
    page = editor.PAGE
    assert 'const TABS=[["song","Song"],["tracks","Tracks"],["stems","Stem Mix"],["lyrics","Lyrics"],["cues","Cues"],["arrange","Arrangements"]];' in page
    assert 'k={reference:"tracks",custom:"tracks"}[k]||k' in page
    app_src = (Path(editor.__file__).parent / "app.py").read_text()
    assert '"song:reference"' not in app_src and '"song:tracks"' in app_src
