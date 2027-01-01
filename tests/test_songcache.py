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


def test_an_app_update_reads_every_song_again(tmp_path, monkeypatch):
    f = tmp_path / "song"
    f.mkdir()
    (f / "x.als").write_text("x")
    songcache.read_multitracks(f, None, True, lambda: _song(f, "as the old version read it"))
    songcache.facts(f, lambda: {"lyrics": "old"})

    def restart(reader):
        monkeypatch.setattr(songcache, "READER", reader)
        songcache._songs.clear()
        songcache._facts = None
    restart(songcache.READER)                            # the same version: kept
    assert songcache.read_multitracks(f, None, True, lambda: _song(f, "new")).title == "as the old version read it"
    assert songcache.facts(f, lambda: {"lyrics": "new"}) == {"lyrics": "old"}
    restart("another version")                           # nothing in the song's folder changed, but the app did
    assert songcache.read_multitracks(f, None, True, lambda: _song(f, "new")).title == "new"
    assert songcache.facts(f, lambda: {"lyrics": "new"}) == {"lyrics": "new"}


def test_the_reader_follows_the_app_version(monkeypatch):
    assert songcache._reader() == songcache.READER
    monkeypatch.setattr(songcache, "__version__", "99.0.0")
    assert songcache._reader() != songcache.READER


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
        {"folder": "T/one", "date": "2126-12-20", "song_list": songs("A", "B", "Missing")},
        {"folder": "T/two", "date": "2126-12-27", "song_list": songs("B", "B", "C")},    # a song twice counts once
        {"folder": "T/past", "date": "2026-01-01", "song_list": songs("A")}])
    monkeypatch.setattr(app, "song_facts", lambda f: {"files": ["a.wav"]})
    here = {"A": {"online": 0, "online_bytes": 0}, "B": {"online": 2, "online_bytes": 500}, "C": {"online": 0, "online_bytes": 0}}
    monkeypatch.setattr(app, "local_files", lambda f, files=None: here[f.name])
    pinned = {"A"}
    unknown = set()
    monkeypatch.setattr(app.drive_pins, "pinned_ids", lambda: set())
    monkeypatch.setattr(app.drive_pins, "is_pinned", lambda f, pins: None if f.name in unknown else f.name in pinned)
    state = app.offline_state                                        # pin_paths asks for today's: the same day here, whenever this runs
    monkeypatch.setattr(app, "offline_state", lambda root, today="2026-12-17", **k: state(root, today, **k))
    st = app.offline_state(tmp_path, today="2026-12-17")
    assert set(st["services"]) == {"T/one", "T/two"}                 # past services aren't looked at
    one, two = st["services"]["T/one"], st["services"]["T/two"]
    assert one["songs"] == 2 and one["need"] == 1 and one["unpinned"] == 1 and one["unpinned_folders"] == ["W/B"]
    assert two["songs"] == 2 and two["unpinned"] == 2
    assert [p.name for p in app.pin_paths(tmp_path, "T/two")] == ["B", "C"]
    pinned.update({"B", "C"})
    assert app.offline_state(tmp_path, today="2026-12-17")["services"]["T/two"]["unpinned"] == 0
    unknown.update({"B", "C"})                                       # not known is never "not pinned"
    two = app.offline_state(tmp_path, today="2026-12-17")["services"]["T/two"]
    assert two["unknown"] == 2 and two["unpinned"] == 0
    with pytest.raises(ValueError):
        app.pin_paths(tmp_path, "T/two")
    with pytest.raises(ValueError):
        app.pin_paths(tmp_path, "T/nothing")


def test_show_to_pin_selects_the_songs_in_finder(tmp_path, monkeypatch):
    from bridgework import app
    calls = []
    monkeypatch.setattr(app, "open_on_mac", lambda *a: calls.append(a) or True)
    assert app.show_to_pin([]) == {"shown": 0} and not calls
    songs = [tmp_path / str(i) for i in range(app.PIN_SHOW + 5)]
    got = app.show_to_pin(songs)
    assert got["shown"] == app.PIN_SHOW and got["total"] == len(songs) and got["paths"] == []
    assert calls == [("-R", *[str(x) for x in songs[:app.PIN_SHOW]])]


def test_a_songs_pin_is_never_kept_in_the_cache(tmp_path, monkeypatch):
    from bridgework import app, libcache
    assert "pinned" in libcache.LIVE
    song = tmp_path / "Library" / "Song"
    song.mkdir(parents=True)
    monkeypatch.setattr(libcache, "get", lambda fid, fp: {"entry": {"title": "Song"}, "files": [], "info": {"borrowed": []}, "checked": True})
    monkeypatch.setattr(app.drive_pins, "is_pinned", lambda f, pins: f.name in pins)
    assert app.cached_entry(song, tmp_path / "Library", {}, pins={"Song"})["pinned"] is True
    assert app.cached_entry(song, tmp_path / "Library", {}, pins=set())["pinned"] is False
