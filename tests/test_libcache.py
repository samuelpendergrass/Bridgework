"""The Library's cache on this Mac: an unchanged song isn't read again after the app restarts (on Google Drive
that read is a download), a changed one is, and what changes moment to moment is always worked out fresh."""
import gzip
import os
import time
from pathlib import Path

from bridgework import app, libcache


def _library(tmp_path, monkeypatch):
    import sys
    sys.path.insert(0, str(Path(__file__).parent))
    from test_setsong import _project
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(libcache, "_mem", None)
    root = tmp_path / "Tracks"
    _project(root / "Library" / "Young Adults" / "Center", "(C) Center 66bpm")
    (root / "Services").mkdir(parents=True)
    return root


def _count_set_reads(monkeypatch):
    seen = []
    real = gzip.open
    monkeypatch.setattr(gzip, "open", lambda f, *a, **k: (seen.append(str(f)), real(f, *a, **k))[1])
    return seen


def _imports_done():
    for _ in range(250):
        if all(v[0] == "done" for v in app.IMPORTS.values()):
            return
        time.sleep(0.02)


def test_an_unchanged_song_isnt_read_again_after_a_restart(tmp_path, monkeypatch):
    root = _library(tmp_path, monkeypatch)
    app.library_payload(root)
    assert libcache.path().is_file()
    _imports_done()                                           # the background look for lyrics in its sets finishes
    first = app.library_payload(root)                         # (that look wrote to the folder: read again once)
    monkeypatch.setattr(libcache, "_mem", None)            # the app restarted: only the file on this Mac is left
    from bridgework import setaudio, scan
    setaudio._CACHE.clear()
    scan._PLAYED.clear() if hasattr(scan, "_PLAYED") else None
    seen = _count_set_reads(monkeypatch)
    again = app.library_payload(root)
    assert seen == []                                         # no set read (no download from Drive)
    a, b = first["songs"][0], again["songs"][0]
    assert {k: v for k, v in a.items() if k != "downloading"} == {k: v for k, v in b.items() if k != "downloading"}


def test_a_changed_song_is_read_again(tmp_path, monkeypatch):
    root = _library(tmp_path, monkeypatch)
    app.library_payload(root)
    _imports_done()                                           # the background look for lyrics may write to the folder
    app.library_payload(root)
    song = root / "Library" / "Young Adults" / "Center"
    als = next(song.rglob("*.als"))
    st = als.stat()
    os.utime(als, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))   # someone saved the set in Live
    monkeypatch.setattr(libcache, "_mem", None)
    seen = _count_set_reads(monkeypatch)
    app.library_payload(root)
    assert seen                                               # read again
    _imports_done()                                           # (and the lyrics look for the changed sets runs again)
    app.library_payload(root)
    monkeypatch.setattr(libcache, "_mem", None)
    seen.clear()
    app.library_payload(root)
    assert seen == []                                         # and kept again


def test_whats_on_this_mac_is_always_fresh(tmp_path, monkeypatch):
    root = _library(tmp_path, monkeypatch)
    app.library_payload(root)
    monkeypatch.setattr(libcache, "_mem", None)
    monkeypatch.setattr(app, "is_online_only", lambda st: True)          # Drive took the files off this Mac
    got = app.library_payload(root)["songs"][0]["files"]
    assert got["online"] == got["files"] > 0
