"""An existing Ableton version rebuilt from the raw multitracks (rebuild): found by its sound, checked stem by
stem, kept in place of the copy."""
import gzip
import json
import random
import struct
import time
import wave
from array import array
from pathlib import Path

import pytest

from bridgework import app, arrange, library, rebuild, setaudio, setsong
from bridgework import song_import as si

RATE, BPM, SPB = 4000, 120.0, 0.5
SECTIONS = [(8, "Intro"), (24, "Verse 1"), (40, "Chorus"), (56, "Bridge"), (72, "Ending"), (80, " ")]
NAME = "Song (Live)-Band-D-120.00bpm"


def _noise(seed, beats=80, level=6000):
    r = random.Random(seed)
    return array("h", [r.randint(-level, level) for _ in range(int(beats * SPB * RATE))])


RAW = {n: _noise(k) for k, n in enumerate(("Drums", "Bass", "Keys"))}


def _wav(p: Path, x):
    p.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE); w.writeframes(array("h", x).tobytes())


def _float_wav(p: Path, x):
    data = array("f", [v / 32768 for v in x]).tobytes()
    p.write_bytes(b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " +
                  struct.pack("<IHHIIHH", 16, 3, 1, RATE, RATE * 4, 4, 32) + b"data" + struct.pack("<I", len(data)) + data)


def _aiff24(p: Path, x):
    data = b"".join(struct.pack(">i", v << 8)[1:] for v in x)
    exp = 16383 + RATE.bit_length() - 1
    rate = struct.pack(">HQ", exp, RATE << (63 - (RATE.bit_length() - 1)))
    comm = struct.pack(">hIh", 1, len(x), 24) + rate
    ssnd = struct.pack(">II", 0, 0) + data
    body = b"AIFF" + b"COMM" + struct.pack(">I", len(comm)) + comm + b"SSND" + struct.pack(">I", len(ssnd)) + ssnd
    p.write_bytes(b"FORM" + struct.pack(">I", len(body)) + body)


def _clip(time_, end, start, file, name="", volume=1.0):
    return (f'<AudioClip Id="0" Time="{time_}"><CurrentStart Value="{time_}" /><CurrentEnd Value="{end}" />'
            f'<Loop><LoopStart Value="{start}" /></Loop><Name Value="{name}" /><IsWarped Value="true" />'
            f'<PitchCoarse Value="0" /><PitchFine Value="0" /><SampleVolume Value="{volume}" />'
            f'<Fades><FadeInLength Value="0" /><FadeOutLength Value="0" /></Fades>'
            f'<WarpMarkers><WarpMarker Id="0" SecTime="0" BeatTime="0" /><WarpMarker Id="1" SecTime="300" BeatTime="600" /></WarpMarkers>'
            f'<SampleRef><FileRef><RelativePath Value="{file}" /><Path Value="/Volumes/Gone/{file}" /></FileRef></SampleRef></AudioClip>')


def _track(name, clips):
    return (f'<AudioTrack Id="1"><Name><EffectiveName Value="{name}" /></Name><DeviceChain>'
            f'<Mixer><Speaker><Manual Value="true" /></Speaker><Volume><Manual Value="1" /></Volume></Mixer>'
            f'<MainSequencer><Sample><ArrangerAutomation><Events>{"".join(clips)}</Events></ArrangerAutomation></Sample>'
            f'</MainSequencer></DeviceChain></AudioTrack>')


def _set(path: Path, tracks, bpm=BPM):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress((
        f'<Ableton Creator="Ableton Live 11.3"><LiveSet><Tracks>{"".join(tracks)}</Tracks><MasterTrack><DeviceChain><Mixer>'
        f'<Tempo><Manual Value="{bpm}" /></Tempo><TimeSignature><Manual Value="201" /></TimeSignature></Mixer></DeviceChain>'
        f'</MasterTrack></LiveSet></Ableton>').encode()))


def _download(folder: Path) -> Path:
    loc = "".join(f'<Locator Id="{i}"><Time Value="{t}" /><Name Value="{n}" /></Locator>' for i, (t, n) in enumerate(SECTIONS))
    tracks = "".join(f'<AudioTrack Id="{i}"><Name><EffectiveName Value="{n}" /></Name>'
                     f'<FileRef><RelativePath Value="MultiTracks/{n}.wav" /></FileRef></AudioTrack>' for i, n in enumerate(("Guide", *RAW)))
    folder.mkdir(parents=True)
    (folder / "MultiTrack.als").write_bytes(gzip.compress(
        f'<Ableton><LiveSet><Tracks>{tracks}</Tracks><Locators><Locators>{loc}</Locators>\n</Locators><CurrentEnd Value="80" /></LiveSet></Ableton>'.encode()))
    for n, x in RAW.items():
        _wav(folder / "MultiTracks" / f"{n}.wav", x)
    _wav(folder / "MultiTracks" / "Guide.wav", array("h", [0]) * int(80 * SPB * RATE))
    return folder


def _cut(x, *parts):
    """The download's beats, spliced: [(from, to)]."""
    out = array("h")
    for a, b in parts:
        out += x[int(a * SPB * RATE):int(b * SPB * RATE)]
    return out


def _project(folder: Path, stems, labels=None, end=64):
    """A Live project whose stems were consolidated: {name: (samples, clip gain)}, one clip each from the start."""
    d = folder / "Song Project"
    tracks = []
    for n, (x, volume) in stems.items():
        _wav(d / "Samples" / f"{n}.wav", x)
        tracks.append(_track(n, [_clip(0, end, 0, f"Samples/{n}.wav", volume=volume)]))
    _wav(d / "Samples" / "Guide.wav", array("h", [0]) * int(end * SPB * RATE))
    labels = labels or [(0, "Count In"), (4, "Intro"), (20, "V1"), (36, "Bridge"), (52, "Ending"), (end, "")]     # each a bar early
    tracks.append(_track("Guide", [_clip(a, b, a, "Samples/Guide.wav", n) for (a, n), (b, _) in zip(labels, labels[1:])]))
    _set(d / "Song.als", tracks)
    return folder


EARLY = [(0, 38), (54, 80)]            # leaves Verse 1 two beats early, into the Bridge's last two beats of lead-in


def _look(keep, src):
    song = si.read_multitracks(keep)
    vs = rebuild.versions(src, bar=song.numerator)
    lows = {p: rebuild.Recording(p).low() for p in rebuild.needs(song, src, vs)}
    return song, [rebuild.look(song, src, v, lows) for v in vs]


# --- reading audio

def test_every_kind_of_recording_reads_the_same(tmp_path):
    x = RAW["Drums"][:RATE * 2]
    _wav(tmp_path / "a.wav", x), _float_wav(tmp_path / "b.wav", x), _aiff24(tmp_path / "c.aif", x)
    recs = [rebuild.Recording(tmp_path / f) for f in ("a.wav", "b.wav", "c.aif")]
    assert [(r.rate, r.frames) for r in recs] == [(RATE, len(x))] * 3
    lows = [r.low() for r in recs]
    assert len(lows[0]) == 2 * rebuild.LOW
    for l in lows[1:]:
        assert max(abs(a - b) for a, b in zip(lows[0], l)) < 1e-4
    for r in recs:                                                    # a stretch, for the browser: always 16-bit WAV
        (tmp_path / "cut.wav").write_bytes(r.stretch(0.5, 1.0))
        with wave.open(str(tmp_path / "cut.wav")) as w:
            got = array("h", w.readframes(w.getnframes()))
        assert w.getsampwidth() == 2 and max(abs(a - b) for a, b in zip(got, x[RATE // 2:RATE])) <= 1 and len(got) == RATE // 2
    assert len(recs[0].stretch(99, 100)) > 44                         # past the end: silence, not an empty file
    (tmp_path / "d.wav").write_bytes(b"not audio at all")
    with pytest.raises(ValueError):
        rebuild.Recording(tmp_path / "d.wav")


# --- finding it

def test_a_version_cut_early_is_found_and_its_levels_kept(tmp_path):
    keep = _download(tmp_path / NAME)
    loud = array("h", [v * 4 for v in _cut(RAW["Bass"], *EARLY)])     # consolidated: normalized, the clip turned down
    src = _project(tmp_path / "Song", {"Drums": (_cut(RAW["Drums"], *EARLY), 1), "Bass": (loud, 0.25),
                                      "Keys": (_cut(RAW["Keys"], *EARLY), 0.5)})
    song, (v,) = _look(keep, src)
    assert v["state"] == "rebuilt", v["why"]
    assert v["sequence"] == ["Intro", "Verse 1", {"name": "Bridge", "bleed": -2, "hard": True}, "Ending"]
    assert [b["state"] for b in v["blocks"]] == ["done"] * 4
    assert v["mix"] == {"Keys": {"db": -6.0}}                         # his balance; the Bass is as loud as the download's
    assert v["only"] == [] and v["missing"] == []
    # both sides to see: his own labels over the rebuilt sections, and waveforms that are alike all along
    assert [(n, a) for n, a, _ in v["labels"]] == [("Intro", 8), ("Verse 1", 24), ("Bridge", 40), ("Ending", 56)]
    a, b = v["waves"]["yours"], v["waves"]["rebuilt"]
    assert len(a) == len(b) == rebuild.WAVE and min(a) > 0.03
    assert all(abs(x - y) < 0.1 * x for x, y in zip(a, b))
    # both sides to hear: the rebuilt one plays the download, cut two beats early
    drums = next(s for s in v["play"]["rebuilt"] if s["name"] == "Drums")["clips"]
    assert [(c["file"], c["at"], c["src"], c["len"]) for c in drums] == [
        ("MultiTracks/Drums.wav", 0, 0, 19), ("MultiTracks/Drums.wav", 19, 27, 13)]
    assert next(s for s in v["play"]["yours"] if s["name"] == "Bass")["clips"][0]["gain"] == pytest.approx(-12.04, abs=0.01)


def test_the_song_straight_through_is_the_download(tmp_path):
    keep = _download(tmp_path / NAME)
    labels = [(0, "Count In")] + [(t - 4, n) for t, n in SECTIONS[:-1]] + [(80, "")]
    src = _project(tmp_path / "Song", {n: (x, 1) for n, x in RAW.items()}, labels, 80)
    _, (v,) = _look(keep, src)
    assert v["state"] == "same" and v["mix"] == {}


def test_what_doesnt_match_is_said(tmp_path):
    keep = _download(tmp_path / NAME)
    keys = _cut(RAW["Keys"], *EARLY)
    a, b = int(28 * SPB * RATE), int(36 * SPB * RATE)
    keys[a:b] = array("h", [0]) * (b - a)                             # the Keys drop out in Verse 1
    src = _project(tmp_path / "Song", {"Drums": (_cut(RAW["Drums"], *EARLY), 1), "Keys": (keys, 1), "Loop": (_noise(9, 64), 1)})
    _, (v,) = _look(keep, src)
    assert v["state"] == "rebuilt"
    assert [(x["name"], x["why"]) for x in v["blocks"] if x["state"] == "check"] == [("Verse 1", "Keys drops out in your version")]
    a, b = (v["waves"][k][round(32 / 64 * rebuild.WAVE)] for k in ("yours", "rebuilt"))
    assert abs(a - b) > 0.01                                          # and it shows in the waveforms
    assert v["only"] == ["Loop"] and v["missing"] == ["Bass"] and v["mix"] == {"Bass": {"on": False}}


def test_another_recording_or_tempo_cant_be_rebuilt(tmp_path):
    keep = _download(tmp_path / NAME)
    src = _project(tmp_path / "Song", {n: (_noise(20 + k, 64), 1) for k, n in enumerate(RAW)})
    _, (v,) = _look(keep, src)
    assert v["state"] == "cant" and "isn't in the multitracks" in v["why"]
    # one part of its own: says which
    mine = {n: (_cut(x, (0, 40)) + _noise(40 + k, 16) + _cut(x, (72, 80)), 1) for k, (n, x) in enumerate(RAW.items())}
    _, (v,) = _look(keep, _project(tmp_path / "2" / "Song", mine))
    assert v["state"] == "cant" and v["why"].startswith("its Bridge plays something")


# --- hard cuts and clip gain in what gets built

def test_a_hard_cut_moves_the_cut_and_a_crossfade_still_crosses(tmp_path):
    song = si.read_multitracks(_download(tmp_path / NAME))
    drums = next(s for s in song.stems if s.name == "Drums")

    def clips(more):
        pl, _ = arrange.place(song, ["Intro", {"name": "Bridge", **more}, "Ending"])
        return [(r.dst_start, r.src_start, r.src_end, r.xin, r.xout) for r in si.regions_for(drums, pl, song)]
    assert clips({"bleed": -2, "hard": True}) == [(0, 0, 22, 0, 0), (22, 54, 80, 0, 0)]
    pl, _ = arrange.place(song, [{"name": "Intro", "bleed": 2, "hard": True}, "Bridge", "Ending"])
    assert [(r.dst_start, r.src_start, r.src_end) for r in si.regions_for(drums, pl, song)] == [(0, 0, 26), (26, 58, 80)]
    assert any(x[3] or x[4] for x in clips({"bleed": -2}))


def test_a_clips_own_gain_is_played_and_built(tmp_path):
    src = _project(tmp_path / "Song", {"Drums": (_cut(RAW["Drums"], (0, 64)), 0.25)})
    sa = setaudio.load(src, "Song Project/Song.als", 4, loose=True)
    drums = next(t for t in sa.tracks if t.name == "Drums")
    assert drums.clips[0].gain == pytest.approx(-12.04, abs=0.01) and drums.db == 0
    song = si.read_multitracks(_download(tmp_path / NAME))
    stem = next(s for s in song.stems if s.name == "Drums")
    r = si.Placement("", 0, 8, 0, gain=drums.clips[0].gain)
    assert '<SampleVolume Value="0.25' in si._audio_clip(stem, song, 1, r)
    assert '<SampleVolume Value="1" />' in si._audio_clip(stem, song, 1, si.Placement("", 0, 8, 0))


def test_turn_around_is_a_turnaround():
    assert arrange.normalize("TURN AROUND") == arrange.normalize("Turnaround")


# --- keeping it

def _library(tmp_path):
    root = tmp_path / "Tracks"
    lib = root / "Library"
    keep = _download(lib / "Main" / NAME)
    src = _project(lib / "Students" / "Song", {n: (_cut(x, *EARLY), 1) for n, x in RAW.items()})
    return root, lib, keep, src


def test_keeping_the_rebuilt_version_leaves_one_song(tmp_path):
    root, lib, keep, src = _library(tmp_path)
    audio = {p.name: p.read_bytes() for p in (keep / "MultiTracks").iterdir()}
    assert rebuild.before(keep, src)["files"] == 6
    job = rebuild.start(keep, src)
    for _ in range(600):
        job = rebuild.state(job["id"])
        if job["versions"] is not None or job["error"]:
            break
        time.sleep(0.05)
    assert not job["error"] and job["versions"][0]["state"] == "rebuilt"
    v = json.loads(json.dumps(job["versions"][0]))                    # as the window sends it back
    app.resolve_copies(root, f"Main/{NAME}", ["Students/Song"], rebuilt=[{"name": "Students", "sequence": v["sequence"], "mix": v["mix"]}])
    assert not src.exists() and list((root / "_Deleted Songs").iterdir())
    cur = si.load_settings(keep)
    (a,) = cur["arrangements"]
    assert a["name"] == "Students" and a["locked"] is False
    assert a["sequence"][2] == {"name": "Bridge", "bleed": -2, "hard": True}      # the cut survives being saved
    assert {p.name: p.read_bytes() for p in (keep / "MultiTracks").iterdir()} == audio


def test_an_arrangement_that_played_a_set_is_replaced_once(tmp_path):
    keep = _download(tmp_path / NAME)
    _project(keep, {n: (_cut(x, *EARLY), 1) for n, x in RAW.items()})
    rel = "Song Project/Song.als"
    cur = si.load_settings(keep)
    cur["arrangements"] = [{"name": "Students", "set": rel, "locked": True, "sequence": [{"name": "Intro", "set": rel}]}]
    si.save_settings(keep, cur)
    song, (v,) = _look(keep, keep)
    assert v["name"] == "Students" and v["state"] == "rebuilt"
    assert rebuild.save(keep, [dict(v, mix={"Keys": {"db": -3.0}})], replace=True) == ["Students"]
    setsong.sync(keep)                                                # its set is still there: not brought back
    cur = si.load_settings(keep)
    assert [(a["name"], a.get("set")) for a in cur["arrangements"]] == [("Students", None)]
    assert cur["mixes"][0]["name"] == "Students" and (keep / rel).exists()
    assert rebuild.save(keep, [v]) == ["Students 2"]                  # without replace a taken name gets a number
    with pytest.raises(ValueError):
        rebuild.save(keep, [{"name": "x", "sequence": []}])


def test_only_a_songs_own_audio_can_be_heard(tmp_path):
    keep = _download(tmp_path / NAME)
    _wav(tmp_path / "private.wav", RAW["Drums"][:100])
    assert rebuild.clip(keep, "MultiTracks/Drums.wav", 0, 1)[:4] == b"RIFF"
    for bad in ("../private.wav", str(tmp_path / "private.wav"), "MultiTrack.als", "MultiTracks/Gone.wav"):
        with pytest.raises(ValueError):
            rebuild.clip(keep, bad, 0, 1)


def test_compare_says_what_an_arrangement_needs(tmp_path):
    lib = tmp_path / "Library"
    a, b = _download(lib / "A" / NAME), _download(lib / "B" / NAME)
    cur = si.load_settings(b)
    whole = [n for _, n in SECTIONS[:-1]]
    cur["arrangements"] = [{"name": "All", "sequence": whole}, {"name": "Short", "sequence": ["INTRO", "CHORUS"]},
                           {"name": "Pinned", "sequence": ["Intro", {"name": "Chorus", "audio": 4}]}]
    si.save_settings(b, cur)
    (_, y) = library.compare_many(lib, [a, b])["songs"]
    rows = {r["name"]: r for r in y["items"] if r["kind"] == "arrangement"}
    assert [rows[n]["whole"] for n in ("All", "Short", "Pinned")] == [True, False, False]
    assert [rows[n]["pinned"] for n in ("All", "Short", "Pinned")] == [False, False, True]
    if y["has"] is not None:                                          # only when the copies' sections differ
        assert set(rows["Short"]["needs"]) <= set(y["has"])
    library.bring(tmp_path, a, b, ["arr:Short"])
    assert si.load_settings(a)["arrangements"][0]["sequence"] == ["Intro", "Chorus"]


# --- the same as the download, and what the set holds besides its audio

def _plain_set(folder: Path, guide="MultiTracks/Guide.wav", bass_at=0):
    """A set beside the download that plays its own files straight through (the Guide can be another recording)."""
    _wav(folder / "Samples" / "Guide.wav", [0] * 4000)
    _set(folder / "Finished.als", [_track(n, [_clip(0, 80, bass_at if n == "Bass" else 0, f"MultiTracks/{n}.wav")]) for n in RAW]
         + [_track("+GUIDE", [_clip(0, 80, 0, guide, volume=0.5)])])
    cur = si.load_settings(folder)
    cur["arrangements"] = [{"name": "Finished set", "set": "Finished.als", "locked": True, "sequence": [{"name": "Intro", "set": "Finished.als"}]}]
    si.save_settings(folder, cur)


def test_a_set_that_plays_the_downloads_files_is_known_without_listening(tmp_path):
    keep = _download(tmp_path / NAME)
    _plain_set(keep, guide="Samples/Guide.wav")
    assert rebuild.before(keep, keep)["files"] == 0
    _, (v,) = _look(keep, keep)
    assert v["state"] == "same" and v["guide"] is True                # his Guide is another recording: said, not decided
    _plain_set(keep)
    assert _look(keep, keep)[1][0]["guide"] is False
    _plain_set(keep, bass_at=8)                                       # one stem moved: it has to be heard
    assert rebuild.before(keep, keep)["files"] == 3


def test_one_found_to_be_the_download_stops_offering_until_its_set_changes(tmp_path):
    keep = _download(tmp_path / NAME)
    _plain_set(keep)
    same = lambda: app.arrangements(keep, "Song")[1].get("same")
    assert not same()
    rebuild.settle(keep, "Finished.als")
    assert same() is True
    _plain_set(keep, bass_at=8)                                       # saved again in Live, and now it plays something else
    import os
    os.utime(keep / "Finished.als", (1, 1))
    assert not same()


def _lyrics(folder: Path, blocks, mapping, timing):
    from bridgework import lyric_text as lt
    lt.save(si.read_multitracks(folder), lt.LyricText("test", [lt.Block(n, list(l), {lt.DEFAULT: list(l)}) for n, l in blocks],
                                                      mapping, True, {"blocks": timing}))


def _read(folder: Path):
    from bridgework import lyric_text as lt
    return lt.load(si.read_multitracks(folder))


VERSE, BRIDGE = ("VERSE 1", ["one two", "three four"]), ("BRIDGE", ["five six"])


def test_a_copys_lyrics_go_into_the_kept_song_by_section(tmp_path):
    root, lib, keep, src = _library(tmp_path)
    # the copy goes Intro, Verse 1, Bridge, Ending; the download has a Chorus between them
    _lyrics(src, [VERSE, BRIDGE], {"1": None, "2": "VERSE 1", "3": "BRIDGE", "4": None},
            {"VERSE 1": {"offsets": [0.0, 8.0], "section": "2"}, "BRIDGE": {"offsets": [-1.0], "section": "3"}})
    r = app.resolve_copies(root, f"Main/{NAME}", ["Students/Song"])
    t = _read(keep)
    assert t.mapping == {"1": None, "2": "VERSE 1", "3": None, "4": "BRIDGE", "5": None}
    assert t.timing["blocks"] == {"VERSE 1": {"offsets": [0.0, 8.0], "section": "2"}, "BRIDGE": {"offsets": [-1.0], "section": "4"}}
    assert "lyrics" in r["brought"]


def test_a_copys_lyrics_fill_in_and_ask_but_never_overwrite(tmp_path):
    from bridgework import set_lyrics
    root, lib, keep, src = _library(tmp_path)
    _lyrics(src, [VERSE, BRIDGE], {"1": None, "2": "VERSE 1", "3": "BRIDGE", "4": None},
            {"VERSE 1": {"offsets": [0.0, 8.0], "section": "2"}, "BRIDGE": {"offsets": [0.0], "section": "3"}})
    # the kept one has the verse without timing, and other words, all timed, in the bridge
    _lyrics(keep, [VERSE, ("BRIDGE", ["seven eight"])], {"1": None, "2": "VERSE 1", "3": None, "4": "BRIDGE", "5": None},
            {"BRIDGE": {"offsets": [2.0], "section": "4"}})
    set_lyrics.bring_over(keep, src)
    t = _read(keep)
    assert t.timing["blocks"]["VERSE 1"]["offsets"] == [0.0, 8.0]
    assert t.timing["blocks"]["BRIDGE"]["offsets"] == [2.0]
    assert next(b for b in t.blocks if b.name == "BRIDGE").slides["Default"] == ["seven eight"]


def test_the_sets_own_guide_can_play_in_place_of_the_downloads(tmp_path):
    from bridgework import guide_choice
    keep = _download(tmp_path / NAME)
    asis = (keep / "MultiTracks" / "Guide.wav").read_bytes()
    _plain_set(keep)
    info = lambda: guide_choice.info(si.read_multitracks(keep))
    assert info() is None                                             # its Guide is the download's: nothing to pick
    _plain_set(keep, guide="Samples/Guide.aif")
    cue = [int(9000 * (-1) ** k) for k in range(RATE)]
    _aiff24(keep / "Samples" / "Guide.aif", [0] * (4 * RATE) + cue + [0] * (35 * RATE))
    _wav(keep / "Samples" / "Added.wav", [0] * RATE + [6000] * RATE)
    _set(keep / "Finished.als", [_track(n, [_clip(0, 80, 0, f"MultiTracks/{n}.wav", volume=0.8)]) for n in RAW]      # (its levels don't matter)
         + [_track("+GUIDE", [_clip(0, 40, 0, "Samples/Guide.aif", volume=0.5), _clip(40, 42, 2, "Samples/Added.wav"),
                              _clip(42, 80, 42, "Samples/Guide.aif", volume=0.5)])])
    assert info() == {"sets": [{"set": "Finished.als", "name": "Finished set"}], "from": ""}
    guide_choice.choose(keep, "Finished.als")
    guide = next(s for s in si.read_multitracks(keep).stems if s.name == "Guide")
    assert guide.file == "../Bridgework/Your guide.wav" and info()["from"] == "Finished.als"
    with wave.open(str(keep / "Bridgework" / "Your guide.wav")) as w:
        x = array("h", w.readframes(w.getnframes()))
    assert abs(len(x) - 41 * RATE) <= 1
    assert abs(x[4 * RATE] - 4500) < 5 and x[4 * RATE - 1] == 0         # at its clip's level, where it plays
    assert list(x[20 * RATE:21 * RATE]) == [6000] * RATE and x[21 * RATE] == 0      # the cue that was added
    assert rebuild.own_guide(si.read_multitracks(keep), keep, setaudio.load(keep, "Finished.als", 4, loose=True))
    (keep / "Finished.als").unlink()                                  # the Ableton version goes: its Guide stays
    cur = si.load_settings(keep)
    cur["arrangements"] = []
    si.save_settings(keep, cur)
    assert info()["from"] == "Finished.als"
    guide_choice.choose(keep, "")
    assert next(s for s in si.read_multitracks(keep).stems if s.name == "Guide").file == "Guide.wav"
    assert info()["from"] == "" and info()["sets"]                     # and can be picked again
    guide_choice.choose(keep, "Finished.als")
    assert info()["from"] == "Finished.als"
    assert (keep / "MultiTracks" / "Guide.wav").read_bytes() == asis


def test_a_set_cut_another_way_offers_no_guide(tmp_path):
    from bridgework import guide_choice
    keep = _download(tmp_path / NAME)
    _plain_set(keep, guide="Samples/Guide.wav", bass_at=8)
    assert guide_choice.info(si.read_multitracks(keep)) is None
    with pytest.raises(ValueError):
        guide_choice.choose(keep, "Finished.als")
    assert "guide_from" not in si.load_settings(keep)
