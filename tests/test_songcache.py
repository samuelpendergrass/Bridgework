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


def test_offline_state_per_service_and_pins(tmp_path, monkeypatch):
    from bridgework import app
    for n in ("A", "B", "C"):
        (tmp_path / "Library" / "W" / n).mkdir(parents=True)
    songs = lambda *names: [{"folder": f"W/{n}", "song_name": n} for n in names]
    monkeypatch.setattr(app, "saved_services", lambda root: [
        {"folder": "T/one", "date": "2026-12-20", "song_list": songs("A", "B", "Missing")},
        {"folder": "T/two", "date": "2026-12-27", "song_list": songs("B", "B", "C")},    # a song twice counts once
        {"folder": "T/past", "date": "2026-01-01", "song_list": songs("A")}])
    monkeypatch.setattr(app, "song_facts", lambda f: {"files": ["a.wav"]})
    here = {"A": {"online": 0, "online_bytes": 0}, "B": {"online": 2, "online_bytes": 500}, "C": {"online": 0, "online_bytes": 0}}
    monkeypatch.setattr(app, "local_files", lambda f, files=None: here[f.name])
    pinned = {"A"}
    monkeypatch.setattr(app, "is_pinned", lambda f, lib: f.name in pinned)
    st = app.offline_state(tmp_path, today="2026-12-17")
    assert set(st["services"]) == {"T/one", "T/two"}                 # past services aren't looked at
    one, two = st["services"]["T/one"], st["services"]["T/two"]
    assert one["songs"] == 2 and one["need"] == 1 and one["unpinned"] == 1 and one["unpinned_folders"] == ["W/B"]
    assert two["songs"] == 2 and two["unpinned"] == 2
    assert [p.name for p in app.pin_paths(tmp_path, "T/two")] == ["B", "C"]
    pinned.update({"B", "C"})
    assert app.offline_state(tmp_path, today="2026-12-17")["services"]["T/two"]["unpinned"] == 0
    with pytest.raises(ValueError):
        app.pin_paths(tmp_path, "T/nothing")


def test_pinned_when_the_folder_or_one_above_is(tmp_path, monkeypatch):
    from bridgework import app
    lib = tmp_path / "Library"
    song = lib / "Victorville" / "Center"
    song.mkdir(parents=True)
    seen = set()
    monkeypatch.setattr(app, "has_pin", lambda p: p in seen)
    assert app.is_pinned(song, lib) is False
    seen.add(lib / "Victorville")                                      # the whole folder was pinned
    assert app.is_pinned(song, lib) is True
    seen.clear(); seen.add(tmp_path)                                    # above the Library doesn't count
    assert app.is_pinned(song, lib) is False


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
