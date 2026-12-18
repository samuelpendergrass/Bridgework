"""The kept song reads (songcache): reused while a song's folder is unchanged, read again when it changes."""
import dataclasses

import pytest

from bridgework import libcache, songcache
from bridgework import song_import as si


@pytest.fixture(autouse=True)
def box(tmp_path, monkeypatch):
    monkeypatch.setattr(libcache, "path", lambda: tmp_path / "support" / "library-cache.json")
    songcache.forget()
    yield
    songcache.forget()


def _song(folder, title="Center"):
    return si.Song(folder=folder, title=title, key="G", bpm=72.0, numerator=4, stems=[], sections=[])


def test_facts_kept_until_the_folder_changes(tmp_path):
    f = tmp_path / "song"
    f.mkdir()
    (f / "a.txt").write_text("one")
    calls = []

    def compute():
        calls.append(1)
        return {"n": len(calls)}

    assert songcache.facts(f, compute) == {"n": 1}
    assert songcache.facts(f, compute) == {"n": 1}       # unchanged: kept
    (f / "b.txt").write_text("two")
    assert songcache.facts(f, compute) == {"n": 2}       # a file was added: read again
    songcache._facts = None                              # as after a restart: read back from disk
    assert songcache.facts(f, compute) == {"n": 2}
    assert len(calls) == 2


def test_parsed_song_kept_and_copied(tmp_path):
    f = tmp_path / "song"
    f.mkdir()
    (f / "x.als").write_text("x")
    calls = []

    def read():
        calls.append(1)
        return _song(f)

    a = songcache.read_multitracks(f, None, True, read)
    a.title = "changed by a caller"
    b = songcache.read_multitracks(f, None, True, read)
    assert b.title == "Center" and len(calls) == 1       # the kept song isn't changed by what callers do
    songcache._songs.clear()                             # after a restart: from the file on disk
    c = songcache.read_multitracks(f, None, True, read)
    assert c.title == "Center" and len(calls) == 1
    (f / "x.als").write_text("xy")
    songcache.read_multitracks(f, None, True, read)
    assert len(calls) == 2


def test_other_set_names_are_kept_apart(tmp_path):
    f = tmp_path / "song"
    f.mkdir()
    (f / "x.als").write_text("x")
    names = []
    songcache.read_multitracks(f, None, True, lambda: names.append("main") or _song(f))
    songcache.read_multitracks(f, "Other.als", True, lambda: names.append("other") or _song(f))
    songcache.read_multitracks(f, None, False, lambda: names.append("plain") or _song(f))
    assert names == ["main", "other", "plain"]


def test_schema_follows_the_song_fields():
    assert songcache._schema() == songcache._schema()
    assert {f.name for f in dataclasses.fields(si.Song)}      # the fields it is built from exist


def test_upcoming_songs_only_from_today_and_once(tmp_path, monkeypatch):
    from bridgework import app
    (tmp_path / "Library" / "Weekends" / "Center").mkdir(parents=True)
    (tmp_path / "Library" / "Weekends" / "Old").mkdir(parents=True)
    songs = lambda *names: [{"folder": f"Weekends/{n}", "song_name": n} for n in names]
    monkeypatch.setattr(app, "saved_services", lambda root: [
        {"folder": "T/a", "date": "2026-12-20", "song_list": songs("Center", "Missing")},
        {"folder": "T/b", "date": "2026-12-27", "song_list": songs("Center")},   # same song again: once overall
        {"folder": "T/c", "date": "2026-11-01", "song_list": songs("Old")}])     # already happened
    monkeypatch.setattr(app, "song_facts", lambda f: {"files": ["a.wav"]})
    monkeypatch.setattr(app, "local_files", lambda f, files=None: {"online": 3, "online_bytes": 3000})
    got = app.upcoming_songs(tmp_path, today="2026-12-17")
    assert [x["title"] for x in got] == ["Center"] and got[0]["online"] == 3
    called = []
    monkeypatch.setattr(app, "download", lambda folders, lib: called.append([f.name for f in folders]))
    out = app.keep_upcoming(tmp_path, start=False)
    assert out["need"] == 1 and out["online_bytes"] == 3000 and not called
    out = app.keep_upcoming(tmp_path, start=True)
    assert out["started"] == 1 and called == [["Center"]]


def test_offline_state_per_service_and_one_service_download(tmp_path, monkeypatch):
    from bridgework import app
    for n in ("A", "B"):
        (tmp_path / "Library" / "W" / n).mkdir(parents=True)
    songs = lambda *names: [{"folder": f"W/{n}", "song_name": n} for n in names]
    monkeypatch.setattr(app, "saved_services", lambda root: [
        {"folder": "T/one", "date": "2026-12-20", "song_list": songs("A", "B")},
        {"folder": "T/two", "date": "2026-12-27", "song_list": songs("B")},
        {"folder": "T/past", "date": "2026-01-01", "song_list": songs("A")}])
    monkeypatch.setattr(app, "song_facts", lambda f: {"files": ["a.wav"]})
    here = {"A": {"online": 0, "online_bytes": 0}, "B": {"online": 2, "online_bytes": 500}}
    monkeypatch.setattr(app, "local_files", lambda f, files=None: here[f.name])
    st = app.offline_state(tmp_path, today="2026-12-17")
    assert set(st["services"]) == {"T/one", "T/two"}                # past services aren't looked at
    assert st["services"]["T/one"]["need"] == 1 and st["services"]["T/one"]["songs"] == 2
    assert st["services"]["T/one"]["folders"] == ["W/B"]
    here["B"] = {"online": 0, "online_bytes": 0}
    assert app.offline_state(tmp_path, today="2026-12-17")["services"]["T/two"]["need"] == 0
    here["B"] = {"online": 2, "online_bytes": 500}
    called = []
    monkeypatch.setattr(app, "download", lambda folders, lib: called.append([f.name for f in folders]))
    monkeypatch.setattr(app, "offline_state", lambda root, today=None: st)
    assert app.keep_upcoming(tmp_path, True, "T/two")["started"] == 1 and called == [["B"]]
    assert app.keep_upcoming(tmp_path, True, "T/nothing")["started"] == 0


def test_download_that_leaves_files_online_is_recorded(tmp_path, monkeypatch):
    from bridgework import app
    lib = tmp_path / "Library"
    song = lib / "W" / "Center"
    song.mkdir(parents=True)
    (song / "a.wav").write_bytes(b"x" * 10)
    monkeypatch.setattr(app, "song_files", lambda f: [song / "a.wav"])
    monkeypatch.setattr(app, "is_online_only", lambda st: True)            # Drive never fills it in
    from types import SimpleNamespace         # run the download's thread at once (only app's own threading is swapped)
    monkeypatch.setattr(app, "threading", SimpleNamespace(
        Thread=lambda target, daemon=True, **kw: type("T", (), {"start": lambda self: target()})()))
    app.DL_RESULT.clear()
    app.download([song], lib)
    assert app.DL_RESULT["W/Center"]["left"] == 1 and "W/Center" not in app.DOWNLOADS
    monkeypatch.setattr(app, "is_online_only", lambda st: False)           # next time it all came down
    app.download([song], lib)
    assert "W/Center" not in app.DL_RESULT
