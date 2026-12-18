"""Opening a service quickly: one Library walk shared by the Service editor's reads, each song's folder
listed once per request, and a log line saying where a slow open spent its time."""
import gzip
import logging
import time

from bridgework import app, libcache, songcache, timing


def _song(lib, name):
    s = lib / name
    (s / "MultiTracks").mkdir(parents=True)
    (s / "MultiTrack.als").write_bytes(gzip.compress(b"<Ableton/>"))
    (s / "MultiTracks" / "Click.wav").write_bytes(b"RIFF" + b"\0" * 100)
    return s


def _counting(monkeypatch):
    n = [0]
    real = app._walk_now

    def walk(lib):
        n[0] += 1
        return real(lib)
    monkeypatch.setattr(app, "_walk_now", walk)
    return n


def test_the_service_editors_reads_share_a_recent_walk(tmp_path, monkeypatch):
    lib = tmp_path / "Library"
    _song(lib, "Center (Live)-Church Moments-Ab-66.00bpm")
    app.forget_walks()
    n = _counting(monkeypatch)
    with app.one_walk(60):
        assert len(app.song_folders(lib)) == 1
        app.song_folders(lib)                          # the same request: never walked twice
    with app.one_walk(60):
        assert len(app.song_folders(lib)) == 1         # another request soon after: the same walk
    assert n[0] == 1
    with app.one_walk():                               # the Library always looks again
        app.song_folders(lib)
    assert n[0] == 2
    _song(lib, "Gratitude-Brandon Lake-B-72.00bpm")
    app.forget_walks()                                 # a change made in the app
    with app.one_walk(60):
        assert len(app.song_folders(lib)) == 2
    assert n[0] == 3
    app.forget_walks()


def test_an_old_walk_isnt_reused(tmp_path, monkeypatch):
    lib = tmp_path / "Library"
    _song(lib, "Center (Live)-Church Moments-Ab-66.00bpm")
    app.forget_walks()
    n = _counting(monkeypatch)
    with app.one_walk(60):
        app.song_folders(lib)
    key = str(lib)
    t, res = app._SHARED_WALKS[key]
    app._SHARED_WALKS[key] = (t - 120, res)            # walked two minutes ago
    with app.one_walk(60):
        app.song_folders(lib)
    assert n[0] == 2
    app.forget_walks()


def test_a_walk_made_while_the_library_changed_isnt_kept(tmp_path, monkeypatch):
    lib = tmp_path / "Library"
    _song(lib, "Center (Live)-Church Moments-Ab-66.00bpm")
    app.forget_walks()
    real = app._walk_now

    def walk(lib):
        out = real(lib)
        app.forget_walks()                              # a move finished while this walk was going
        return out
    monkeypatch.setattr(app, "_walk_now", walk)
    with app.one_walk(60):
        app.song_folders(lib)
    assert str(lib) not in app._SHARED_WALKS


def test_a_songs_folder_is_listed_once_per_request(tmp_path, monkeypatch):
    s = _song(tmp_path / "Library", "Center (Live)-Church Moments-Ab-66.00bpm")
    n = [0]
    real = libcache.fingerprint

    def fp(folder):
        n[0] += 1
        return real(folder)
    monkeypatch.setattr(libcache, "fingerprint", fp)
    with app.one_walk():
        a, b = songcache.fingerprint(s), songcache.fingerprint(s)
    assert a == b and n[0] == 1
    songcache.fingerprint(s)                            # outside a request: looked at again
    assert n[0] == 2


def test_a_slow_request_logs_its_phases(caplog):
    with caplog.at_level(logging.INFO, logger="bridgework"):
        with timing.timed("Opened Sunday", slow=0.0) as t:
            with timing.phase("plan"):
                pass
            timing.add("songs", 1.5)
            timing.add("songs", 1.0)
            timing.note("library walk reused")
        with timing.timed("Quick", slow=60.0):
            timing.add("plan", 0.01)
    lines = [r.getMessage() for r in caplog.records]
    assert len(lines) == 1 and lines[0].startswith("Opened Sunday in ")
    assert "plan 0.0 s · songs 2.5 s (library walk reused)" in lines[0]
    timing.add("nothing", 1.0)                          # outside a timed request: ignored
