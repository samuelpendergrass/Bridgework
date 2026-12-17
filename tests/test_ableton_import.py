"""Add song › Ableton song: an Ableton set made by hand comes into the Library with the audio it plays, nothing else."""
import pytest

from bridgework import ableton_import as ai
from bridgework import scan
from test_setaudio import _clip, _set, _track, _wav
from test_setsong import _project


def test_a_project_comes_in_as_an_ableton_song(tmp_path):
    proj = _project(tmp_path / "Elsewhere", "(C) Center 66bpm")
    (proj / "Backup").mkdir()
    (proj / "Backup" / "old.als").write_bytes(b"x")                 # not played: not copied
    lib = tmp_path / "Library"
    (lib / "Young Adults").mkdir(parents=True)
    c = ai.check(proj / "(C) Center 66bpm.als", lib)
    assert c["title"] == "Center" and c["files"] == 3 and not c["problem"] and not c["in_library"]
    assert "song.wav" in c["warning"]                                 # a turned-off track's missing recording: still comes in
    f = ai.add_song(lib, proj / "(C) Center 66bpm.als", "Center", "Young Adults")
    assert f == lib / "Young Adults" / "Center" and scan.classify(f).kind == "projects"
    copied = f / "(C) Center 66bpm Project"
    assert (copied / "(C) Center 66bpm.als").is_file() and (copied / "Samples/Processed/Freeze/Guide.wav").is_file()
    assert not (copied / "Backup").exists()
    assert (proj / "(C) Center 66bpm.als").is_file()                 # the original stays


def test_a_set_saved_loose_brings_only_what_it_plays(tmp_path):
    desk = tmp_path / "Desktop"
    for f in ("Click.wav", "Bass.wav", "Unrelated.wav"):
        _wav(desk / "Audio" / f)
    t, guide = 0, []
    for lab in ("Verse 1", "Chorus"):
        _wav(desk / "Audio" / "Guide.wav")
        guide.append(_clip(t, t + 32, t, lab.upper(), "Audio/Guide.wav"))
        t += 32
    _set(desk / "Holy.als", [_track("Click Track", [_clip(0, t, 0, file="Audio/Click.wav")]), _track("Guide", guide),
                             _track("Bass", [_clip(0, t, 0, file="Audio/Bass.wav")])], tempo=72)
    lib = tmp_path / "Library"
    lib.mkdir()
    f = ai.add_song(lib, desk / "Holy.als", "Holy", "")
    proj = f / "Holy Project"                                         # named as Live names a project
    assert sorted(p.name for p in (proj / "Audio").iterdir()) == ["Bass.wav", "Click.wav", "Guide.wav"]


def test_audio_outside_the_project_has_to_be_collected_first(tmp_path):
    _wav(tmp_path / "Shared" / "Bass.wav")
    _wav(tmp_path / "Song Project" / "Guide.wav")
    _set(tmp_path / "Song Project" / "Song.als", [
        _track("Guide", [_clip(0, 32, 0, "VERSE", "Guide.wav")]),
        _track("Bass", [_clip(0, 32, 0, file=str(tmp_path / "Shared" / "Bass.wav"))])], tempo=72)
    c = ai.check(tmp_path / "Song Project" / "Song.als", tmp_path / "Library")
    assert "Collect All and Save" in c["problem"]
    (tmp_path / "Library").mkdir()
    with pytest.raises(ValueError, match="Collect All"):
        ai.add_song(tmp_path / "Library", tmp_path / "Song Project" / "Song.als", "Song")
    assert not (tmp_path / "Library" / "Song").exists()


def test_a_set_already_in_the_library_or_a_taken_name_is_refused(tmp_path):
    lib = tmp_path / "Library"
    proj = _project(lib / "Center", "(C) Center 66bpm")
    assert ai.check(proj / "(C) Center 66bpm.als", lib)["in_library"]
    with pytest.raises(ValueError, match="already in the Library"):
        ai.add_song(lib, proj / "(C) Center 66bpm.als", "Center 2")
    other = _project(tmp_path / "Elsewhere", "(D) Center 66bpm")
    with pytest.raises(ValueError, match="already a folder"):
        ai.add_song(lib, other / "(D) Center 66bpm.als", "Center")
    with pytest.raises(ValueError, match="isn't an Ableton"):
        ai.check(tmp_path / "song.mp3", lib)


# ---- Arrangements › Add Ableton set ----

def _song(tmp_path):
    from test_setsong import _download
    d = tmp_path / "Library" / "Center-Album-C-66.00bpm"
    _download(d, 66)
    return d


def test_a_set_becomes_one_of_the_songs_arrangements(tmp_path):
    from bridgework import song_import as si
    song = _song(tmp_path)
    proj = _project(tmp_path / "Elsewhere", "(C) Center 66bpm", labels=("Intro", "Chorus", "Bridge"))
    c = ai.check_set(song, proj / "(C) Center 66bpm.als")
    assert not c["problem"] and c["files"] == 3
    r = ai.add_set(song, proj / "(C) Center 66bpm.als", "Down Bridge")
    assert r == {"set": "Sets/(C) Center 66bpm Project/(C) Center 66bpm.als", "arrangement": "Down Bridge", "joined": False}
    arr = next(a for a in si.load_settings(song)["arrangements"] if a["name"] == "Down Bridge")
    assert arr["set"] == r["set"] and arr["locked"]
    assert (song / r["set"]).is_file() and (song / "Sets/(C) Center 66bpm Project/Samples/Processed/Freeze/Bass.wav").is_file()
    # the same layout in another key joins it
    other = _project(tmp_path / "Elsewhere2", "(D) Center 66bpm", labels=("Intro", "Chorus", "Bridge"), key_pitch=2)
    r2 = ai.add_set(song, other / "(D) Center 66bpm.als", "ignored")
    assert r2["arrangement"] == "Down Bridge" and r2["joined"]
    assert [a["name"] for a in si.load_settings(song)["arrangements"]].count("Down Bridge") == 1


def test_a_set_already_in_the_song_or_without_sections_is_refused(tmp_path):
    song = _song(tmp_path)
    inside = _project(song / "Sets", "(C) Center 66bpm")
    assert "already in this song" in ai.check_set(song, inside / "(C) Center 66bpm.als")["problem"]
    _wav(tmp_path / "Loose Project" / "Bass.wav")
    _set(tmp_path / "Loose Project" / "Loose.als", [_track("Bass", [_clip(0, 64, 0, file="Bass.wav")])], tempo=66)
    with pytest.raises(ValueError, match="sections"):
        ai.add_set(song, tmp_path / "Loose Project" / "Loose.als", "Loose")
    assert not (song / "Sets" / "Loose Project").exists()             # nothing left behind
    assert (tmp_path / "Loose Project" / "Loose.als").is_file()
# ---- a MultiTracks download: the whole folder, under its own name ----

def _dl(d):
    from test_setsong import _download
    _download(d, 66)
    (d / "Artwork.jpg").write_bytes(b"\xff\xd8xx")
    return d


def test_a_multitracks_download_comes_in_whole_under_its_own_name(tmp_path):
    src = _dl(tmp_path / "Downloads" / "Center-Album-C-66.00bpm")
    lib = tmp_path / "Library"
    (lib / "Sunday").mkdir(parents=True)
    c = ai.check(src / "MultiTrack.als", lib)
    assert c["kind"] == "download" and c["folder"] == "Center-Album-C-66.00bpm" and not c["problem"]
    f = ai.add_song(lib, src / "MultiTrack.als", "ignored", "Sunday")
    assert f == lib / "Sunday" / "Center-Album-C-66.00bpm" and scan.classify(f).kind == "download"
    assert (f / "Artwork.jpg").is_file() and (f / "MultiTracks" / "Bass.wav").is_file()
    assert (src / "MultiTrack.als").is_file()                         # the original stays
    with pytest.raises(ValueError, match="already a folder"):
        ai.add_song(lib, src / "MultiTrack.als", "", "Sunday")


def test_a_multitracks_zip_is_unzipped_into_the_library(tmp_path):
    import zipfile
    src = _dl(tmp_path / "x" / "Center-Album-C-66.00bpm")
    zp = tmp_path / "Center.zip"
    with zipfile.ZipFile(zp, "w") as z:
        for f in src.rglob("*"):
            if f.is_file():
                z.write(f, f.relative_to(src.parent).as_posix())
        z.writestr("__MACOSX/Center-Album-C-66.00bpm/._MultiTrack.als", b"junk")
        z.writestr("../evil.txt", b"no")                                 # never written outside
    lib = tmp_path / "Library"
    lib.mkdir()
    c = ai.check(zp, lib)
    assert c["kind"] == "zip" and c["folder"] == "Center-Album-C-66.00bpm" and not c["problem"]
    f = ai.add_song(lib, zp, "", "")
    assert f == lib / "Center-Album-C-66.00bpm" and scan.classify(f).kind == "download"
    assert not (f / "__MACOSX").exists() and not (tmp_path / "evil.txt").exists()
    assert not any(p.name.startswith(".") for p in lib.iterdir())       # no half-made folder left


def test_a_zip_without_a_multitrack_set_is_refused(tmp_path):
    import zipfile
    zp = tmp_path / "photos.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("a.jpg", b"x")
    assert "isn't a MultiTracks download" in ai.check(zp, tmp_path / "Library")["problem"]
    (tmp_path / "Library").mkdir()
    with pytest.raises(ValueError, match="MultiTrack.als"):
        ai.add_song(tmp_path / "Library", zp, "", "")
