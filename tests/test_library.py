"""Song and folder ids, borrowing songs into other folders, and catching copies."""
import gzip
import shutil
import time

import pytest

from bridgework import app
from bridgework import library as libids


def _song(lib, name):
    s = lib / name
    (s / "MultiTracks").mkdir(parents=True)
    (s / "MultiTrack.als").write_bytes(gzip.compress(b"<Ableton/>"))
    (s / "MultiTracks" / "Click.wav").write_bytes(b"RIFF" + b"\0" * 100)
    return s


@pytest.fixture
def lib3(tmp_path):
    root = tmp_path / "Tracks"
    lib = root / "Library"
    for f in ("Weekends", "Students", "Young Adults"):
        (lib / f).mkdir(parents=True)
    a = _song(lib / "Weekends", "Center (Live)-Church Moments-Ab-66.00bpm")
    b = _song(lib / "Students", "Gratitude-Brandon Lake-B-72.00bpm")
    return root, lib, a, b


def _by_title(payload):
    return {s["title"]: s for s in payload["songs"]}


def test_ids_are_made_once_and_follow_moves(lib3):
    root, lib, a, b = lib3
    p = app.library_payload(root)
    ids = {s["title"]: s["id"] for s in p["songs"]}
    assert all(ids.values()) and len(set(ids.values())) == 2
    assert (a / "Bridgework" / "library.json").is_file()
    assert all(f["id"] for f in p["folders"])
    assert (lib / "Students" / ".bridgework-folder.json").is_file()
    app.move_songs(lib, ["Weekends/" + a.name], "Young Adults")
    again = _by_title(app.library_payload(root))
    assert again["Center"]["id"] == ids["Center"] and again["Center"]["group"] == "Young Adults"


def test_new_folders_get_an_id(lib3):
    root, lib, a, b = lib3
    app.make_folder(lib, "", "North Campus")
    assert (lib / "North Campus" / ".bridgework-folder.json").is_file()


def test_borrow_shows_in_both_and_survives_a_rename(lib3):
    root, lib, a, b = lib3
    app.library_payload(root)
    assert app.borrow_songs(lib, ["Weekends/" + a.name], "Students") == ["Weekends/" + a.name]
    assert app.borrow_songs(lib, ["Weekends/" + a.name], "Students") == []         # already there
    assert app.borrow_songs(lib, ["Weekends/" + a.name], "Weekends") == []         # it lives there
    with pytest.raises(ValueError):
        app.borrow_songs(lib, ["Weekends/" + a.name], "")                           # not into Unsorted
    s = _by_title(app.library_payload(root))["Center"]
    assert s["group"] == "Weekends" and s["borrowed"] == ["Students"]
    assert a.is_dir() and not (lib / "Students" / a.name).exists()                  # nothing copied

    app.rename_folder(lib, "Students", "Student Ministry")
    s = _by_title(app.library_payload(root))["Center"]
    assert s["borrowed"] == ["Student Ministry"]

    app.return_song(lib, "Weekends/" + a.name, "Student Ministry")
    assert _by_title(app.library_payload(root))["Center"]["borrowed"] == []
    with pytest.raises(ValueError):
        app.return_song(lib, "Weekends/" + a.name, "Student Ministry")


def test_moving_into_a_borrowed_folder_drops_the_borrow(lib3):
    root, lib, a, b = lib3
    app.library_payload(root)
    app.borrow_songs(lib, ["Weekends/" + a.name], "Students")
    app.borrow_songs(lib, ["Weekends/" + a.name], "Young Adults")
    app.move_songs(lib, ["Weekends/" + a.name], "Students")
    s = _by_title(app.library_payload(root))["Center"]
    assert s["group"] == "Students" and s["borrowed"] == ["Young Adults"]


def test_borrowed_folder_that_is_gone_is_left_out(lib3):
    root, lib, a, b = lib3
    app.library_payload(root)
    app.borrow_songs(lib, ["Weekends/" + a.name], "Young Adults")
    shutil.rmtree(lib / "Young Adults")
    assert _by_title(app.library_payload(root))["Center"]["borrowed"] == []


def test_a_finder_copy_is_caught_and_resolved(lib3):
    root, lib, a, b = lib3
    app.library_payload(root)                               # gives Center its id
    time.sleep(0.01)
    shutil.copytree(a, lib / "Students" / a.name)           # someone copies it in Finder: same id
    p = app.library_payload(root)
    assert p["duplicates"] == [{"copy": "Students/" + a.name, "of": "Weekends/" + a.name, "why": "copy", "differs": False}]

    (lib / "Students" / a.name / "Bridgework" / "lyrics.json").write_text("{}")   # the copy got edits of its own
    assert app.library_payload(root)["duplicates"][0]["differs"] is True

    r = app.resolve_copy(root, "Weekends/" + a.name, "Students/" + a.name)
    assert r["folder"] == "Weekends/" + a.name
    assert not (lib / "Students" / a.name).exists()
    assert (root / "_Deleted Songs" / a.name / "Bridgework" / "lyrics.json").is_file()   # nothing lost
    p = app.library_payload(root)
    assert p["duplicates"] == []
    assert _by_title(p)["Center"]["borrowed"] == ["Students"]


def test_the_same_song_downloaded_twice(lib3):
    root, lib, a, b = lib3
    app.library_payload(root)
    time.sleep(0.01)
    _song(lib / "Young Adults", "Center (Live)-Church Moments-A-66.00bpm")         # a new download, another key
    d = app.library_payload(root)["duplicates"]
    assert [(x["copy"], x["of"], x["why"]) for x in d] == \
        [("Young Adults/Center (Live)-Church Moments-A-66.00bpm", "Weekends/" + a.name, "same")]


def test_songs_marked_different_are_left_alone(lib3):
    root, lib, a, b = lib3
    other = _song(lib / "Young Adults", "Center (Live)-Church Moments-A-66.00bpm")
    app.library_payload(root)
    libids.mark_distinct(a, other)
    assert app.library_payload(root)["duplicates"] == []
    third = _song(lib, "Center (Live)-Church Moments-G-66.00bpm")             # a third one is still caught
    d = app.library_payload(root)["duplicates"]
    assert [x["copy"] for x in d] == [third.name]


def test_a_real_copy_cant_be_marked_different(lib3):
    root, lib, a, b = lib3
    app.library_payload(root)
    c = lib / "Students" / a.name
    shutil.copytree(a, c)
    with pytest.raises(ValueError):
        libids.mark_distinct(a, c)


def test_no_id_beside_an_older_apps_folder(tmp_path):
    s = _song(tmp_path, "Center (Live)-Church Moments-Ab-66.00bpm")
    (s / "StemBridge").mkdir()
    assert libids.song_id(s) == ""
    assert not (s / "Bridgework").exists()


def test_the_copy_is_told_apart_by_where_the_song_was_seen(lib3, monkeypatch):
    root, lib, a, b = lib3
    app.library_payload(root)
    c = lib / "Students" / a.name
    shutil.copytree(a, c)
    monkeypatch.setattr(libids, "_born", lambda f: 0 if f == c else 1)      # Finder kept (or faked) an older date on the copy
    d = app.library_payload(root)["duplicates"]
    assert (d[0]["copy"], d[0]["of"]) == ("Students/" + a.name, "Weekends/" + a.name)
