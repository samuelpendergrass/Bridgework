"""Songs made of Live projects (setsong): one leader's key copies, variants, naming, Add as arrangements."""
import json
from pathlib import Path

from bridgework import library as libids
from bridgework import service, setaudio, setsong
from bridgework import song_import as si
from test_setaudio import _clip, _set, _track, _wav


def _project(folder: Path, name: str, labels=("Intro", "Verse 1", "Chorus"), key_pitch=0, ref=True):
    """A project like a leader's hand-made one: one frozen clip per stem from bar 1, the Guide cut into sections."""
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
    ] + ([_track("Song", [_clip(0, t, 0, file="Samples/song.wav")], on=False)] if ref else []), tempo=66)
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


def _download(d: Path, bpm: float = 67.5):
    import gzip
    _wav(d / "MultiTracks" / "Guide.wav")
    _wav(d / "MultiTracks" / "Bass.wav")
    loc = "".join(f'<Locator><Time Value="{t}" /><Name Value="{n}" /></Locator>' for t, n in [(8, "Intro"), (40, "Verse 1"), (72, "Chorus")])
    xml = ('<Ableton><LiveSet><Tracks>'
           + _track("Guide", [_clip(0, 104, 0, "Guide", "MultiTracks/Guide.wav")])
           + _track("Bass", [_clip(0, 104, 0, file="MultiTracks/Bass.wav")])
           + f'</Tracks><MasterTrack><DeviceChain><Mixer><Tempo><Manual Value="{bpm}" /></Tempo></Mixer></DeviceChain></MasterTrack>'
           f'<Locators><Locators>{loc}</Locators></Locators></LiveSet></Ableton>')
    (d / "MultiTrack.als").write_bytes(gzip.compress(xml.encode()))


def test_a_folder_of_two_recordings_is_two_songs(tmp_path):
    """Son Of Suffering holding its Passion and Homecoming downloads: one song per recording."""
    from bridgework import app, scan
    lib = tmp_path / "Library"
    f = lib / "Young Adults" / "Son Of Suffering"
    recs = [f / "Son of Suffering - Live from Passion 2022-Burn Bright-Db-67.50bpm", f / "Son of Suffering-Homecoming-Db-67.50bpm"]
    for d in recs:
        _download(d)
    assert not si.is_song(f) and not setsong.is_set_song(f)
    assert scan.classify(f).reason == "holds downloads, each its own song"
    songs, folders = app._walk(lib)
    assert sorted(songs) == sorted(recs) and f in folders


def test_a_nested_download_at_another_tempo_is_its_own_song(tmp_path):
    """Lead Me To The Cross: the YA projects (66) and a Hillsong download (70) beside them. The download is
    another recording: a song of its own, not an arrangement of the projects."""
    from bridgework import app, scan
    lib = tmp_path / "Library"
    f = lib / "Young Adults" / "Lead Me To The Cross"
    for k in ("A", "G"):
        _project(f / "YA", f"({k}) Lead Me To The Cross 66bpm")
    hill = f / "Hillsong" / "Lead Me To The Cross-EIGHT-D-70.00bpm"
    _download(hill, 70)
    k = scan.classify(f)
    assert k.kind == "projects" and k.separate == [hill]
    assert all(not r.startswith("Hillsong") for r in setsong.projects(f))
    songs, _ = app._walk(lib)
    assert f in songs and hill in songs


def test_a_project_folder_is_a_song_even_with_a_multitracks_folder(tmp_path):
    """"So Will I (C) 64bpm Project" sitting in Young Adults, with the download's stems copied in."""
    from bridgework import scan
    lib = tmp_path / "Library"
    p = _project(lib / "Young Adults", "So Will I (C) 64bpm")
    _wav(p / "MultiTracks" / "Bass.wav")
    assert scan.classify(p).kind == "projects" and si.main_set(p) is None
    assert scan.classify(lib / "Young Adults").kind is None


def test_a_stray_file_does_not_hide_a_folder_of_songs(tmp_path):
    from bridgework import app
    lib = tmp_path / "Library"
    f = _center(lib)
    (lib / "Young Adults" / "stray.mp3").write_bytes(b"")
    songs, folders = app._walk(lib)
    assert songs == [f] and folders == [lib / "Young Adults"]


def test_found_lists_each_set_and_ignore_sticks(tmp_path):
    """The song's Library panel lists every set with what it became; Ignore keeps a set out of the lyrics,
    sections and arrangements, and is undone by Use."""
    from bridgework import scan, song_lyrics
    f = _center(tmp_path / "Library")
    found = scan.found(f)
    assert found["kind"] == "projects" and len(found["sets"]) == 4
    rel = next(x["file"] for x in found["sets"] if "Short" in x["file"])
    scan.set_ignored(f, rel, True)
    assert rel not in scan.song_sets(f) and rel not in song_lyrics.song_sets(f)
    assert all(len(g["sets"]) for g in setsong.layouts(f)) and not any(r == rel for g in setsong.layouts(f) for r, _ in g["sets"])
    assert next(x for x in scan.found(f)["sets"] if x["file"] == rel)["ignored"]
    scan.set_ignored(f, rel, False)
    assert rel in scan.song_sets(f) and "ignore_sets" not in si.load_settings(f)


def test_audio_tempo_is_weighted_by_how_long_clips_play():
    """Hundreds of short chopped clips with their own warp markers don't outvote stems that run the whole song
    (Desperate for Jesus read as 122 BPM; its audio is 72.5)."""
    from bridgework.setaudio import SetClip, audio_tempo
    def clip(t, length, bpm):
        return SetClip(t, t + length, 0, True, [(0.0, 0.0), (bpm / 60 * 10, 10.0)], 0, 0, 0, "", "x.wav")
    clips = [clip(i * 0.25, 0.2, 122) for i in range(700)] + [clip(0, 400, 72.5) for _ in range(20)]
    assert audio_tempo(clips, 72.5) == 72.5
    assert audio_tempo([], 129) == 129


def test_custom_sets_play_only_their_own_reference(tmp_path):
    """A custom .als plays its own reference track (never the song's main one): a key copy without one plays none,
    and that's what the service's check and the Reference tab say."""
    from types import SimpleNamespace as NS
    from bridgework import app, editor_song
    f = tmp_path / "Library" / "Young Adults" / "Center"
    for k in ("A", "C"):
        _project(f, f"({k}) Center 66bpm")
    _project(f, "(D) Center 66bpm", ref=False)
    assert app.played_set(f, [], "C").startswith("(C)") and app.played_set(f, [], "D").startswith("(D)")
    assert setaudio.reference_name(f, app.played_set(f, [], "C")) == "Song"
    assert setaudio.reference_name(f, app.played_set(f, [], "D")) == ""
    it = NS(is_song=True, id="a", arrangement="", sequence=[], length=0)
    row = {"files": {"stems": 3, "online": 0}, "lyrics": True, "timed": True, "mixes": ["Full"], "default_mix": "Full"}
    checks = lambda key: [c["what"] for c in app.item_checks(tmp_path, it, NS(sequence=[], key=key), row, {}, None, f)]
    assert checks("C") == []                    # no main reference chosen: the (C) set's own counts
    assert checks("D") == ["reference"]         # (D) has none, so none plays
    refs = editor_song._set_refs(f, {})
    assert [(r["key"], r["reference"]) for r in refs] == [("A", "Song"), ("C", "Song"), ("D", "")]
    assert app.played_set(tmp_path / "nothing", [], "C") == ""


def test_a_sets_reference_can_be_picked_from_its_own_tracks(tmp_path):
    """No muted Song/MP3/Reference track: pick one of the set's tracks on the Song tab. It becomes the set's
    reference (not a stem), the service check stops asking, and clearing the pick finds it by name again."""
    from types import SimpleNamespace as NS
    from bridgework import app, editor_song
    f = tmp_path / "Library" / "Young Adults" / "Center"
    _project(f, "(C) Center 66bpm")
    proj = _project(f, "(D) Center 66bpm", ref=False)
    t = 96
    _wav(proj / "Samples" / "album.wav")
    _set(proj / "(D) Center 66bpm.als", [                       # its recording sits on a track named "Album take"
        _track("Click Track", [_clip(0, t, 0, file="Samples/Processed/Freeze/Click.wav")]),
        _track("Guide", [_clip(i * 32, i * 32 + 32, i * 32, lab, "Samples/Processed/Freeze/Guide.wav")
                         for i, lab in enumerate(("INTRO", "VERSE 1", "CHORUS"))]),
        _track("Bass", [_clip(0, t, 0, file="Samples/Processed/Freeze/Bass.wav")]),
        _track("Album take", [_clip(0, t, 0, file="Samples/album.wav")], on=False)], tempo=66)
    d = app.played_set(f, [], "D")
    assert setaudio.reference_name(f, d) == ""
    assert setaudio.audio_track_names(f, d) == ["Bass", "Album take"]
    it = NS(is_song=True, id="a", arrangement="", sequence=[], length=0)
    row = {"files": {"stems": 3, "online": 0}, "lyrics": True, "timed": True, "mixes": ["Full"], "default_mix": "Full"}
    checks = lambda key: [c["what"] for c in app.item_checks(tmp_path, it, NS(sequence=[], key=key), row, {}, None, f)]
    assert checks("D") == ["reference"]
    s = si.load_settings(f)
    s["set_reference"] = {d: "Album take"}
    si.save_settings(f, s)
    assert setaudio.reference_name(f, d) == "Album take"
    assert "Album take" not in [x.name for x in setaudio.load(f, d, loose=True).tracks]     # not a stem any more
    assert checks("D") == []
    refs = {r["key"]: r for r in editor_song._set_refs(f, si.load_settings(f))}
    assert refs["D"]["reference"] == "Album take" and refs["D"]["picked"] == "Album take"
    assert refs["C"]["reference"] == "Song" and refs["C"]["picked"] == ""
    s.pop("set_reference")
    si.save_settings(f, s)
    assert setaudio.reference_name(f, d) == ""                    # back to finding it by name


def test_a_set_arrangement_gives_the_browser_its_clips_to_cut_together():
    from bridgework import setaudio
    from bridgework import song_import as si
    a = si.Stem("Keys", "../Proj/Keys.wav")
    a.clips = [si.Placement("Keys", 0.0, 16.0, 0.0, fade=2.0, src_stem=a),                              # unwarped: beats at the song's tempo
               si.Placement("Keys", 4.0, 12.0, 16.0, warp=[(4.0, 3.0), (12.0, 9.0)], pitch=2, src_stem=a)]
    mute = si.Stem("Pad", "../Proj/Pad.wav", on=False)
    mute.clips = [si.Placement("Pad", 0.0, 8.0, 0.0, src_stem=mute)]
    song = si.Song(Path("/x"), "S", "G", 120.0, 4, [a, mute, si.Stem("Empty", "e.wav")], [])
    plan = setaudio.play_plan(song)
    assert [t["name"] for t in plan["tracks"]] == ["Keys", "Pad"] and plan["tracks"][1]["on"] is False
    c0, c1 = plan["tracks"][0]["clips"]
    assert c0["file"] == "set:../Proj/Keys.wav" and c0["at"] == 0 and c0["src"] == 0 and c0["len"] == 16 and c0["fout"] == 2
    assert c1["at"] == 16 and c1["src"] == 6.0 and c1["len"] == 8       # 3 s into the file is 6 beats at 120 BPM
    assert any("Keys" in n and "pitch" in n for n in plan["notes"])
