from pathlib import Path

from bridgework import app


def test_song_still_copying_is_not_a_folder(tmp_path: Path):
    lib = tmp_path / "Library"
    (lib / "Victorville").mkdir(parents=True)                                   # a real organizing folder (empty)
    (lib / "Victorville" / "Center (Live)-Church Moments-Ab-66.00bpm").mkdir()  # just made by Finder, nothing in it yet
    half = lib / "Who Else"
    (half / "MultiTracks").mkdir(parents=True)                                  # stems arriving, no MultiTrack.als yet
    (lib / "Loose").mkdir()
    (lib / "Loose" / "Click Track.wav").write_bytes(b"")
    songs, folders = app._walk(lib)
    assert songs == []
    assert [f.relative_to(lib).as_posix() for f in folders] == ["Victorville"]


def test_finished_song_still_found(tmp_path: Path):
    lib = tmp_path / "Library"
    s = lib / "Victorville" / "Center (Live)-Church Moments-Ab-66.00bpm"
    (s / "MultiTracks").mkdir(parents=True)
    (s / "MultiTrack.als").write_bytes(b"")
    songs, folders = app._walk(lib)
    assert songs == [s] and folders == [lib / "Victorville"]
