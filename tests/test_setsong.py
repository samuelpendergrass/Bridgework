"""Songs made of Live projects (setsong): one leader's key copies, variants, naming, Add as arrangements."""
import json
from pathlib import Path

from bridgework import library as libids
from bridgework import service, setaudio, setsong
from bridgework import song_import as si
from test_setaudio import _clip, _set, _track, _wav


def _project(folder: Path, name: str, labels=("Intro", "Verse 1", "Chorus"), key_pitch=0):
    """A project like Landen's: one frozen clip per stem from bar 1, the Guide cut into sections."""
    proj = folder / f"{name} Project"
    for f in ("Click.wav", "Guide.wav", "Bass.wav"):
        _wav(proj / "Samples" / "Processed" / "Freeze" / f)
    t, guide = 0, []
    for lab in labels:
        guide.append(_clip(t, t + 32, t, lab.upper(), "Samples/Processed/Freeze/Guide.wav"))
        t += 32
    _set(proj / f"{name}.als", [
        _track("Click Track", [_clip(0, t, 0, file="Samples/Processed/Freeze/Click.wav")]),
        _track("Guide", guide),
        _track("Bass", [_clip(0, t, 0, file="Samples/Processed/Freeze/Bass.wav", pitch=key_pitch)]),
        _track("Song", [_clip(0, t, 0, file="Samples/song.wav")], on=False),
    ], tempo=66)
    return proj


def _center(lib: Path) -> Path:
    f = lib / "Young Adults" / "Center"
    for k in ("A", "C", "D"):
        _project(f, f"({k}) Center 66bpm")
    _project(f, "(C) Center (Short)", labels=("Intro", "Chorus"))
    return f


def test_a_folder_of_projects_is_a_song(tmp_path):
    lib = tmp_path / "Library"
    f = _center(lib)
    assert setsong.is_set_song(f) and si.is_song(f)
    assert not setsong.is_set_song(lib / "Young Adults")        # a folder of songs isn't one
    assert setsong.variant_of("(C) Holy Forever (Down Bridge) Project/(C) Holy Forever (Down Bridge).als", "Holy Forever") == "Down Bridge"
    assert setsong.variant_of("(A) Center Project/(A) Center 66bpm.als", "Center") == ""
    assert setsong.key_of("(Db) Center 66bpm Project/(Db) Center 66bpm.als") == "Db"
    ls = setsong.layouts(f)
    assert [k for _, k in ls[0]["sets"]] == ["A", "C", "D"] and ls[0]["variant"] == ""     # one arrangement, 3 keys
    assert ls[1]["variant"] == "Short" and len(ls[1]["sets"]) == 1
    song = si.read_multitracks(f)
    assert song.title == "Center" and song.key == "A" and song.bpm == 76 and song.set_path.startswith("(A)")
    assert [x.name for x in song.sections][:3] == ["Count In", "INTRO", "VERSE 1"]
    assert {s.name for s in song.stems} == {"Click Track", "Guide", "Bass"}                 # the muted recording isn't a stem
    # a service in D plays his (D) project as it is; in E, the one that needs the least transposing
    assert setsong.variant(f, song.set_path, "D").startswith("(D)")
    assert setsong.variant(f, song.set_path, "Db").startswith("(C)") or setsong.variant(f, song.set_path, "Db").startswith("(D)")
    lay = service.lay_out([service.PlanItem("song", "Center", "", "D", [], folder=f)], lambda t: f)
    assert lay.songs[0].song.key == "D" and lay.songs[0].transpose == 0


def test_layouts_become_arrangements_named_once(tmp_path):
    f = _center(tmp_path / "Library")
    assert setsong.sync(f)
    cur = si.load_settings(f)
    assert cur["base_name"] == "Young Adults"
    a = cur["arrangements"][0]
    assert a["name"] == "Short" and a["named"] is False and a["set"].startswith("(C) Center (Short)")
    assert not setsong.sync(f)                                   # not added twice
    n = setsong.naming(f)
    assert n["ask"] and n["base"]["keys"] == ["A", "C", "D"] and n["others"][0]["keys"] == ["C"]
    setsong.set_names(f, "YA", {a["set"]: "Short version"})
    n = setsong.naming(f)
    assert not n["ask"] and n["base"]["name"] == "YA" and n["others"][0]["name"] == "Short version"


def test_add_as_arrangements_moves_the_projects_into_the_kept_song(tmp_path):
    root = tmp_path / "Tracks"
    lib = root / "Library"
    sets = _center(lib)
    keep = lib / "Victorville" / "Center (Live)-Church Moments-A-66.00bpm"
    (keep / "MultiTracks").mkdir(parents=True)
    (keep / "MultiTrack.als").write_bytes(b"")
    songs = [sets, keep]
    dup = libids.duplicates(lib, songs, lambda f: {"title": "Center", "artist": "", "version": ""}
                            if f == sets else {"title": "Center", "artist": "Church Moments", "version": "Live"})
    assert dup == [{"copy": "Young Adults/Center", "of": keep.relative_to(lib).as_posix(), "why": "sets", "differs": True}]
    setsong.sync(sets)
    libids.remove_copies(root, lib, keep, [sets], loan_to=["Young Adults"], add_sets=[sets])
    assert not sets.exists() and (keep / "Sets" / "Center" / "(C) Center 66bpm Project").is_dir()
    arrs = si.load_settings(keep)["arrangements"]
    assert [a["name"] for a in arrs] == ["Young Adults", "Short"]
    assert arrs[0]["set"].startswith("Sets/Center/") and setsong.keys_of(keep, arrs[0]["set"]) == ["A", "C", "D"]
    assert libids.song_info(keep)["borrowed"]                    # Young Adults borrows it now


def test_a_folder_of_downloads_named_for_it_is_one_song(tmp_path):
    """Son Of Suffering holding its Passion and Homecoming downloads: one song, each recording an arrangement."""
    f = tmp_path / "Library" / "Young Adults" / "Son Of Suffering"
    for rec in ("Son of Suffering - Live from Passion 2022-Burn Bright-Db-67.50bpm", "Son of Suffering-Homecoming-Db-67.50bpm"):
        d = f / rec
        _wav(d / "MultiTracks" / "Guide.wav")
        _wav(d / "MultiTracks" / "Bass.wav")
        loc = "".join(f'<Locator><Time Value="{t}" /><Name Value="{n}" /></Locator>' for t, n in [(8, "Intro"), (40, "Verse 1"), (72, "Chorus")])
        import gzip
        xml = ('<Ableton><LiveSet><Tracks>'
               + _track("Guide", [_clip(0, 104, 0, "Guide", "MultiTracks/Guide.wav")])
               + _track("Bass", [_clip(0, 104, 0, file="MultiTracks/Bass.wav")])
               + f'</Tracks><MasterTrack><DeviceChain><Mixer><Tempo><Manual Value="67.5" /></Tempo></Mixer></DeviceChain></MasterTrack>'
               f'<Locators><Locators>{loc}</Locators></Locators></LiveSet></Ableton>')
        (d / "MultiTrack.als").write_bytes(gzip.compress(xml.encode()))
    assert setsong.is_set_song(f) and si.is_song(f)
    ls = setsong.layouts(f)
    assert sorted(g["variant"] for g in ls) == ["Burn Bright", "Homecoming"]
    assert [k for g in ls for _, k in g["sets"]] == ["Db", "Db"]
    song = si.read_multitracks(f)
    assert song.key == "Db" and [x.name for x in song.sections][:4] == ["Count In", "Intro", "Verse 1", "Chorus"]
